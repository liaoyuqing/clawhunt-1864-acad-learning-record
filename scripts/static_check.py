"""离线自检：不需要数据库、不需要网络，验证模型与迁移脚本声明的约束一致。

用法： python scripts/static_check.py
成功时每个检查项输出一行 OK，末行 SELF-CHECK PASSED，退出码 0；任一不符输出 FAIL 并以退出码 1 结束。
"""
from __future__ import annotations

import pathlib
import re
import sys

from sqlalchemy.schema import CreateTable
from sqlalchemy.dialects import postgresql

ROOT = pathlib.Path(__file__).resolve().parents[1]

REQUIRED = {
    "uq_acad_learning_record_enrollment_id": "UNIQUE",
    "ck_acad_learning_record_status": "status",
    "ck_acad_learning_record_source": "source",
    "ck_acad_learning_record_duration_min_non_negative": "duration_min",
    "ck_acad_learning_record_correction_note_len": "correction_note",
}
INDEXES = [
    "ix_acad_learning_record_contact_id_status",
    "ix_acad_learning_record_company_id",
    "ix_acad_learning_record_session_id",
]
EXPECTED_COLUMNS = 20
STATUS_VALUES = ("enrolled", "completed", "absent", "cancelled")


def model_table():
    sys.path.insert(0, str(ROOT))
    from acad.db.base import Base
    from acad.models.acad_learning_record import AcadLearningRecord  # noqa: F401

    return Base.metadata.tables["acad_learning_record"]


def model_ddl() -> str:
    return str(CreateTable(model_table()).compile(dialect=postgresql.dialect()))


def migration_source() -> str:
    path = ROOT / "migrations" / "versions" / "0001_create_acad_learning_record.py"
    return path.read_text(encoding="utf-8")


def report(label: str, ok: bool, extra: str, failures: list[str]) -> None:
    mark = "OK  " if ok else "FAIL"
    print(mark + " " + label + " " + extra)
    if not ok:
        failures.append(label)


def main() -> int:
    failures: list[str] = []
    ddl = model_ddl()
    migration = migration_source()

    columns = len(re.findall(r"^\s+(\w+)\s+(?:UUID|VARCHAR|INTEGER|TIMESTAMP|BOOLEAN)", ddl, re.M))
    report("columns", columns == EXPECTED_COLUMNS, "model DDL declares %d, expected %d" % (columns, EXPECTED_COLUMNS), failures)

    for name, needle in REQUIRED.items():
        in_model = name in ddl
        in_migration = name in migration
        hint = in_model and needle in ddl
        report(name, in_model and in_migration, "model=%s migration=%s body=%s" % (in_model, in_migration, hint), failures)

    model_index_names = {index.name for index in model_table().indexes}
    for name in INDEXES:
        in_model = name in model_index_names
        in_migration = name in migration
        report(name, in_model and in_migration, "model=%s migration=%s" % (in_model, in_migration), failures)

    for value in STATUS_VALUES:
        quoted = "'" + value + "'"
        report("status value " + value, quoted in ddl and quoted in migration, "", failures)

    if failures:
        print("SELF-CHECK FAILED")
        for item in failures:
            print("  - " + item)
        return 1
    print("SELF-CHECK PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())