# acad_learning_record（学院 v1 · 学习记录表）

会员空间平台「学院 v1」的学习记录模型与数据库迁移。一条**会员报名**对应一条学习记录，
用于写入会员档案与小程序「我的学习」；**非会员报名不生成学习记录**（服务层守卫）。
训练营在 v1 只记录录取后的开营签到，多次课的逐次出勤明细不在本期。

- 表名：`acad_learning_record`
- 技术栈：Python 3.11+ / SQLAlchemy 2 / Alembic / PostgreSQL 16（pgvector）；测试同样跑在 PostgreSQL 16 上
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
  pg_env.py                      DATABASE_URL 屏蔽辅助（让夹具钉住的库地址生效）
  conftest.py                    PostgreSQL 16 临时库夹具（库表由 alembic upgrade head 建出）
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
| psycopg | 3.1+ | PostgreSQL 驱动，运行时与测试共用 |

### 测试库

约束测试跑在真实 PostgreSQL 16 上，库表由 `migrations/versions/0001_create_acad_learning_record.py`
通过 `alembic upgrade head` 建出，不使用 `Base.metadata.create_all`——测试验证的就是迁移脚本装到
库里的唯一约束与 CHECK 约束，而不是模型类上的声明。

每次运行会新建一个 `acad_test_<随机后缀>` 的临时库，跑完即删：

```bash
export TEST_DATABASE_URL="postgresql+psycopg://postgres@127.0.0.1:5432/postgres"
python -m pytest -v
```

`TEST_DATABASE_URL` 只用来做 `CREATE DATABASE` / `DROP DATABASE`，指向维护库即可（默认连 `postgres`）。
未设置该变量时 pytest 直接以退出码 2 报错退出，不会悄悄退回 SQLite。
`test_server_is_postgresql_16` 会先核对服务端主版本号为 16，版本不符则用例失败。

### 不需要

- 不需要真实 S2-CRM：使用 `acad/services/crm_stub.py` 的内存桩。
- 不需要任何密钥或账号：数据库地址只从环境变量读取（`DATABASE_URL` 供迁移与运行时，
  `TEST_DATABASE_URL` 供测试）。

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

以下命令都在仓库根目录执行，前置条件只有一条：`TEST_DATABASE_URL` 指向可连的 PostgreSQL 16。

```bash
export TEST_DATABASE_URL="postgresql+psycopg://postgres@127.0.0.1:5432/postgres"
```

### AC1 同一 enrollment_id 第二条学习记录插入失败

```bash
python -m pytest -q -k ac1
```

应看到 `3 passed, 29 deselected`。三条用例分别证明：服务层第二次创建抛 `EnrollmentAlreadyHasLearningRecordError`；
绕过服务层直接插两行触发 `IntegrityError`（唯一约束 `uq_acad_learning_record_enrollment_id`）；
该唯一约束的名字能在 `pg_constraint` 里查到。
证据：`docs/checks/pytest-postgres.log`、`evidence/ac1-test-output.txt`。

### AC2 status 只能取 4 个枚举值，非法值被拒绝

```bash
python -m pytest -q -k ac2
```

应看到 `5 passed, 27 deselected`。`enrolled / completed / absent / cancelled` 四个值各一条用例写入成功；
`status='graduate'` 触发 `IntegrityError`（CheckConstraint `ck_acad_learning_record_status`）。
同族的 `test_source_only_accepts_two_values` 用 `source='imported'` 验证 `ck_acad_learning_record_source` 同样生效。
证据：`docs/checks/pytest-postgres.log`、`evidence/ac2-test-output.txt`。

### AC3 README 写明每个状态的进入条件与写入方

见上表「状态：进入条件与写入方」。`test_ac3_readme_documents_each_status` 断言本 README
同时出现四个状态名与「进入条件」「写入方」两个段落。

### 迁移脚本

```bash
export DATABASE_URL="postgresql+psycopg://<user>:<password>@<host>:5432/<database>"
python -m alembic upgrade head
python -m alembic downgrade -1
python -m alembic upgrade head
```

应看到 `Running upgrade  -> 0001_acad_learning_record`、`Running downgrade 0001_acad_learning_record ->`，
三步退出码都是 0。`migrations/env.py` 优先读环境变量 `DATABASE_URL`，没有该变量时回退到 `alembic.ini`。

迁移装到库里的对象（`pg_constraint` / `pg_indexes` 原文）：

```
uq_acad_learning_record_enrollment_id | u | UNIQUE (enrollment_id)
ck_acad_learning_record_status | c | CHECK (status = ANY (ARRAY['enrolled','completed','absent','cancelled']))
ck_acad_learning_record_source | c | CHECK (source = ANY (ARRAY['checkin','manual']))
ck_acad_learning_record_duration_min_non_negative | c | CHECK (duration_min >= 0)
ck_acad_learning_record_correction_note_len | c | CHECK (correction_note IS NULL OR length(correction_note) <= 200)
ix_acad_learning_record_contact_id_status | (contact_id, status)
ix_acad_learning_record_company_id | (company_id)
ix_acad_learning_record_session_id | (session_id)
```

证据：`docs/checks/alembic-upgrade.log`、`docs/checks/alembic-downgrade.log`、`docs/checks/schema-postgres.log`。

一条命令重跑全部取证（临时库、跑完即删）：

```bash
python scripts/pg_evidence.py --database-url "postgresql+psycopg://postgres@127.0.0.1:5432/postgres"
```

## 实测数字

| 指标 | 值 | 来源 |
| --- | --- | --- |
| 数据库服务端 | PostgreSQL 16.2 | docs/checks/alembic-upgrade.log 第 2 行 |
| 测试文件 | 2 个（conftest.py 之外的 test_acad_learning_record.py、pg_env.py 辅助） | tests/ 目录 |
| pytest 收集用例 | 32 个 | docs/checks/pytest-postgres.log |
| 测试用例 | 32 个通过、0 失败 | docs/checks/pytest-postgres.log 末行 |
| pytest 退出码 | 0 | docs/checks/pytest-postgres.log |
| 建表列数 | 20 | docs/checks/schema-postgres.log |
| 索引 | 3 个业务索引 + 主键/唯一索引 | docs/checks/schema-postgres.log |
| CHECK 约束 | 4 个 | docs/checks/schema-postgres.log |
| 唯一约束 | 1 个（uq_acad_learning_record_enrollment_id） | docs/checks/schema-postgres.log |
| UUID 列类型 | 原生 uuid（PostgreSQL 16） | docs/checks/schema-postgres.log |
| alembic upgrade / downgrade | 均退出码 0 | docs/checks/alembic-upgrade.log、alembic-downgrade.log |

## 完整测试

```bash
python -m pytest -q
```

预期与实测输出见 `docs/checks/pytest-postgres.log`。

## 证据文件

| 验收 / 项目 | 证据文件 |
| --- | --- |
| AC1 唯一性 | `evidence/ac1-test-output.txt`（pytest -k ac1） |
| AC2 状态枚举 | `evidence/ac2-test-output.txt`（pytest -k ac2） |
| AC3 README 状态说明 | `evidence/ac3-test-output.txt`（pytest -k ac3） |
| 全量测试（PostgreSQL 16） | `docs/checks/pytest-postgres.log` |
| 干净克隆全量测试 | `docs/checks/clean-clone-pytest.log` |
| 迁移 upgrade 原始输出 | `docs/checks/alembic-upgrade.log` |
| 迁移 downgrade 原始输出 | `docs/checks/alembic-downgrade.log` |
| 迁移后表结构（列/约束/索引） | `docs/checks/schema-postgres.log` |
| 密钥扫描 | `docs/checks/secret-scan.txt` |
