# acad_learning_record（学院 v1 · 学习记录表）

会员空间平台「学院 v1」的学习记录模型与数据库迁移。一条**会员报名**对应一条学习记录，
用于写入会员档案与小程序「我的学习」；**非会员报名不生成学习记录**（服务层守卫）。
训练营在 v1 只记录录取后的开营签到，多次课的逐次出勤明细不在本期。

- 表名：`acad_learning_record`
- 技术栈：Python 3.11+ / SQLAlchemy 2 / Alembic / PostgreSQL 16（pgvector）；测试用 SQLite
- 交付物：模型、迁移脚本、约束测试、本 README 状态说明

## 目录结构

```
acad/
  db/base.py                     SQLAlchemy Base 与公共列（id/org_id/site_id/created_at/created_by/updated_at/deleted_at）
  models/acad_learning_record.py 模型、状态/来源枚举、CheckConstraint、三个索引
  services/crm_stub.py           S2-CRM 接口桩（判断联系人是否会员）
  services/enrollment_stub.py    报名与课期数据结构（虚构数据）
  services/learning_record_service.py  服务层：创建守卫、状态流转、补录、档案同步
migrations/
  env.py                         Alembic 环境（读 DATABASE_URL）
  versions/0001_create_acad_learning_record.py  建表 + 索引
tests/
  conftest.py                    内存 SQLite 与虚构对象夹具
  test_acad_learning_record.py   逐条覆盖验收标准的约束测试
alembic.ini
requirements.txt
pytest.ini
```

## 依赖与运行环境

### 需要

| 依赖 | 版本 | 用途 |
| --- | --- | --- |
| Python | 3.11+（实测 3.11.9） | 运行时 |
| SQLAlchemy | 2.0+ | ORM |
| Alembic | 1.13+ | 迁移 |
| pytest | 8.0+ | 约束测试 |
| psycopg | 3.1+ | 生产环境 PostgreSQL 驱动（测试不需要） |

### 不需要

- 不需要 PostgreSQL 也能跑全部约束测试：测试使用内存 SQLite（`sqlite://` + StaticPool）。
- 不需要真实 S2-CRM：使用 `acad/services/crm_stub.py` 的内存桩。
- 不需要任何密钥或账号：数据库地址只从环境变量 `DATABASE_URL` 读取。

### 安装与运行

```bash
python -m pip install -r requirements.txt
```

## 数据模型

```
acad_learning_record
├─ id(UUID)                 主键
├─ org_id, site_id          租户 / 站点
├─ contact_id, company_id   联系人 / 企业
├─ course_id, session_id    课程 / 课期
├─ enrollment_id(UUID)      报名，UNIQUE
├─ status                   枚举：enrolled / completed / absent / cancelled（CheckConstraint）
├─ checked_in_at            签到时间（线下签到即完成）
├─ duration_min             学时分钟数（NOT NULL，>=0），默认取课期时长，可被员工补录覆盖
├─ source                   枚举：checkin（签到自动）/ manual（员工补录）
├─ corrected_by             补录员工
├─ correction_note          纠正说明，≤200 字（数据库 CheckConstraint + 服务层校验）
├─ corrected_at             补录时间
├─ profile_synced_at        写入会员档案时间；为空表示尚未同步
├─ created_at, created_by, updated_at
└─ deleted_at               软删除；非空即已删除
```

### 索引

| 索引名 | 列 | 说明 |
| --- | --- | --- |
| `ix_acad_learning_record_contact_id_status` | (contact_id, status) | 会员维度按状态查询 |
| `ix_acad_learning_record_company_id` | (company_id) | 企业维度查询 |
| `ix_acad_learning_record_session_id` | (session_id) | 课期维度查询 |

## 状态：进入条件与写入方（AC3）

| status | 含义 | 进入条件 | 写入方 |
| --- | --- | --- | --- |
| `enrolled` | 已报名 | 会员报名成功后创建学习记录；非会员报名不创建 | 报名服务 `create_learning_record` |
| `completed` | 已完成 | 线下签到后写入 `checked_in_at`，签到即完成 | 签到服务 `mark_completed` |
| `absent` | 缺席 | 课期结束仍无签到 | 课期结束作业 `mark_absent` |
| `cancelled` | 已取消 | 报名被取消 | 报名服务 `mark_cancelled` |

`completed` / `absent` / `cancelled` 为终态，不能再流转（`ALLOWED_TRANSITIONS`）。

## S2-CRM 对接点

本单依赖 S2-CRM 的「联系人是否会员」能力，先用接口桩：

- 契约：`acad/services/crm_stub.py` 的 `CrmClient.is_member(contact_id: UUID) -> bool`
- 桩实现：`InMemoryCrmClient`（测试与本地联调）
- 传入位置：`create_learning_record(session, *, enrollment, course_session, crm, ...)` 的 `crm` 参数
- 对接真实 S2-CRM 时：实现一个满足 `CrmClient` 协议的 HTTP 客户端（只调用 CRM 的会员查询接口），
  在应用装配处替换 `InMemoryCrmClient` 即可，业务代码无需改动。

## 逐条复现步骤（验收标准对照）

### AC1 同一 enrollment_id 第二条学习记录插入失败

```bash
python -m pytest -q tests/test_acad_learning_record.py -k ac1
```

应看到：服务层第二次创建抛 `EnrollmentAlreadyHasLearningRecordError`；
绕过服务层直接插两行触发 `IntegrityError`（唯一约束 `uq_acad_learning_record_enrollment_id`）。
证据：`docs/checks/pytest.log`。

### AC2 status 只能取 4 个枚举值，非法值被拒绝

```bash
python -m pytest -q tests/test_acad_learning_record.py -k ac2
```

应看到：`enrolled / completed / absent / cancelled` 四个值均可写入；
`status='graduate'` 触发 `IntegrityError`（CheckConstraint `ck_acad_learning_record_status`）。
证据：`docs/checks/pytest.log`。

### AC3 README 写明每个状态的进入条件与写入方

见上表「状态：进入条件与写入方」。`test_ac3_readme_documents_each_status` 断言本 README
同时出现四个状态名与「进入条件」「写入方」两个段落。

### 迁移脚本

```bash
# 生产（PostgreSQL 16）：
# export DATABASE_URL='postgresql+psycopg://<user>:<password>@localhost:5432/<database>'
# alembic upgrade head

# 本机验证（无需 PostgreSQL，用临时 SQLite）：
python -m pytest -q tests/test_acad_learning_record.py -k alembic
```

应看到：`acad_learning_record` 表与三个索引被创建。
证据：`docs/checks/alembic-upgrade.log`（真实执行 `alembic upgrade head` 的原始输出）。

## 实测数字

| 指标 | 值 | 来源 |
| --- | --- | --- |
| 测试文件 | 1 个（test_acad_learning_record.py） | tests/ 目录 |
| 测试函数 | 25 个 | grep -c def_test_ |
| pytest 收集用例 | 28 个（25 个函数中 test_ac2_four_status_values_accepted 参数化展开为 4 组） | docs/checks/test-list.txt |
| 测试用例 | 28 个通过、0 失败 | docs/checks/pytest.log 末行 |
| UUID 列的 SQLite 类型 | CHAR(32)（SQLAlchemy 2 Uuid 编译结果，不是 INTEGER 亲和） | docs/checks/schema.txt |
| pytest 退出码 | 0 | docs/checks/pytest.log |
| 迁移 revision | 1 个 | migrations/versions/ |
| 建表列数 | 20 | docs/checks/schema.txt |
| 索引 | 3 个 | docs/checks/schema.txt |
| 唯一约束 | 1 个 | docs/checks/schema.txt |
| alembic upgrade | 成功（退出码 0） | docs/checks/alembic-upgrade.log |
## 完整测试

```bash
python -m pytest -q
```

预期与实测输出见 `docs/checks/pytest.log`。

## 证据文件

| 验收 / 项目 | 证据文件 |
| --- | --- |
| AC1 唯一性 | `evidence/ac1-test-output.txt`（pytest -k ac1） |
| AC2 状态枚举 | `evidence/ac2-test-output.txt`（pytest -k ac2） |
| AC3 README 状态说明 | `evidence/ac3-test-output.txt`（pytest -k ac3） |
| 全量测试 | `docs/checks/pytest.log` |
| 用例清单（含参数化展开） | docs/checks/test-list.txt |
| 干净克隆全量测试 | `docs/checks/clean-clone-pytest.log` |
| 迁移执行原始输出 | `docs/checks/alembic-upgrade.log` |
| 迁移后表结构 | `docs/checks/schema.txt` |
| 密钥扫描 | `docs/checks/secret-scan.txt` |
