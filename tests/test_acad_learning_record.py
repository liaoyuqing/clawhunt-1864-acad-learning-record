"""约束测试：逐条覆盖验收标准与本单范围。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.exc import DataError, IntegrityError

from tests.pg_env import database_url_pinned
from acad.models.acad_learning_record import (
    CORRECTION_NOTE_MAX_LENGTH,
    STATUS_ENTRY_CONDITIONS,
    STATUS_WRITERS,
    AcadLearningRecord,
    LearningRecordStatus,
)
from acad.services.crm_stub import InMemoryCrmClient
from acad.services.learning_record_service import (
    CorrectionNoteTooLongError,
    EnrollmentAlreadyHasLearningRecordError,
    InvalidStatusTransitionError,
    apply_manual_correction,
    create_learning_record,
    mark_absent,
    mark_cancelled,
    mark_completed,
    mark_profile_synced,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
REQUIRED_POSTGRES_MAJOR = 16
REQUIRED_INDEXES = {
    "ix_acad_learning_record_contact_id_status",
    "ix_acad_learning_record_company_id",
    "ix_acad_learning_record_session_id",
}
REQUIRED_COLUMNS = {
    "id",
    "org_id",
    "site_id",
    "created_at",
    "created_by",
    "updated_at",
    "deleted_at",
    "contact_id",
    "company_id",
    "course_id",
    "session_id",
    "enrollment_id",
    "status",
    "checked_in_at",
    "duration_min",
    "source",
    "corrected_by",
    "correction_note",
    "corrected_at",
    "profile_synced_at",
}


def _count(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(AcadLearningRecord))


def _create(db_session, ids, crm, course_session, enrollment, duration_min=None):
    return create_learning_record(
        db_session,
        enrollment=enrollment,
        course_session=course_session,
        crm=crm,
        created_by=ids["employee_id"],
        org_id=ids["org_id"],
        site_id=ids["site_id"],
        duration_min=duration_min,
    )


def _row(ids, **overrides):
    payload = dict(
        org_id=ids["org_id"],
        site_id=ids["site_id"],
        contact_id=ids["contact_id"],
        company_id=ids["company_id"],
        course_id=ids["course_id"],
        session_id=ids["session_id"],
        enrollment_id=ids["enrollment_id"],
        status="enrolled",
        source="checkin",
        duration_min=90,
    )
    payload.update(overrides)
    return AcadLearningRecord(**payload)


# ---------------------------------------------------------------------------
# AC1: 同一 enrollment_id 第二条学习记录插入失败
# ---------------------------------------------------------------------------
def test_ac1_second_record_same_enrollment_rejected_by_service(
    db_session, ids, crm, course_session, enrollment
):
    assert _create(db_session, ids, crm, course_session, enrollment) is not None
    with pytest.raises(EnrollmentAlreadyHasLearningRecordError):
        _create(db_session, ids, crm, course_session, enrollment)
    assert _count(db_session) == 1


def test_ac1_duplicate_enrollment_id_violates_unique_constraint(db_session, ids):
    db_session.add(_row(ids))
    db_session.flush()
    db_session.add(_row(ids))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_ac1_unique_constraint_is_named(engine):
    names = {
        constraint["name"]
        for constraint in sa.inspect(engine).get_unique_constraints(
            "acad_learning_record"
        )
    }
    assert "uq_acad_learning_record_enrollment_id" in names


# ---------------------------------------------------------------------------
# AC2: status 只能取 4 个枚举值，非法值被拒绝
# ---------------------------------------------------------------------------
def test_ac2_invalid_status_rejected_by_database(db_session, ids):
    db_session.add(_row(ids, status="graduate"))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


@pytest.mark.parametrize(
    "status", ["enrolled", "completed", "absent", "cancelled"]
)
def test_ac2_four_status_values_accepted(db_session, ids, status):
    db_session.add(_row(ids, status=status))
    db_session.flush()
    assert db_session.scalar(select(AcadLearningRecord.status)) == status
    db_session.rollback()


def test_source_only_accepts_two_values(db_session, ids):
    db_session.add(_row(ids, source="imported"))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


# ---------------------------------------------------------------------------
# AC3: README 写明每个状态的进入条件与写入方
# ---------------------------------------------------------------------------
def test_ac3_readme_documents_each_status():
    # 代码里的状态映射与枚举必须一一对应
    enum_values = {status.value for status in LearningRecordStatus}
    assert set(STATUS_ENTRY_CONDITIONS) == enum_values
    assert set(STATUS_WRITERS) == enum_values
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for status in sorted(enum_values):
        assert status in readme, f"README 缺少状态 {status} 的说明"
        assert STATUS_WRITERS[status] in readme, (
            f"README 缺少状态 {status} 的写入方 {STATUS_WRITERS[status]}"
        )
    for word in ("进入条件", "写入方"):
        assert word in readme, f"README 缺少 {word} 段落"


# ---------------------------------------------------------------------------
# 本单范围：服务层守卫、默认学时、补录、纠正说明长度
# ---------------------------------------------------------------------------
def test_non_member_enrollment_creates_no_record(
    db_session, ids, course_session, enrollment
):
    crm = InMemoryCrmClient()  # 没有任何会员
    record = _create(db_session, ids, crm, course_session, enrollment)
    assert record is None
    assert _count(db_session) == 0


def test_member_enrollment_creates_exactly_one_record(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    assert record is not None
    assert record.status == "enrolled"
    assert record.source == "checkin"
    assert _count(db_session) == 1


def test_duration_min_defaults_to_course_session_duration(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    assert record.duration_min == 90


def test_duration_min_can_be_overridden_at_creation(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(
        db_session, ids, crm, course_session, enrollment, duration_min=45
    )
    assert record.duration_min == 45


def test_manual_correction_overrides_duration(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    corrected = apply_manual_correction(
        db_session,
        record,
        corrected_by=ids["employee_id"],
        correction_note="员工补录：实际学时 120 分钟",
        duration_min=120,
    )
    assert corrected.duration_min == 120
    assert corrected.source == "manual"
    assert corrected.corrected_by == ids["employee_id"]
    assert corrected.correction_note == "员工补录：实际学时 120 分钟"
    assert corrected.corrected_at is not None


def test_manual_correction_without_duration_keeps_existing_value(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    corrected = apply_manual_correction(
        db_session,
        record,
        corrected_by=ids["employee_id"],
        correction_note="员工补录：仅更正签到时间",
    )
    assert corrected.duration_min == course_session.duration_min


def test_direct_insert_without_duration_min_is_rejected(db_session, ids):
    record = _row(ids, duration_min=None)
    with pytest.raises(IntegrityError):
        db_session.add(record)
        db_session.commit()
    db_session.rollback()


def test_correction_note_at_200_chars_accepted(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    note = "补" * CORRECTION_NOTE_MAX_LENGTH
    apply_manual_correction(
        db_session, record, corrected_by=ids["employee_id"], correction_note=note
    )
    assert len(record.correction_note) == CORRECTION_NOTE_MAX_LENGTH


def test_correction_note_over_200_chars_rejected_by_service(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    note = "补" * (CORRECTION_NOTE_MAX_LENGTH + 1)
    with pytest.raises(CorrectionNoteTooLongError):
        apply_manual_correction(
            db_session, record, corrected_by=ids["employee_id"], correction_note=note
        )


def test_correction_note_over_200_chars_rejected_by_database(db_session, ids):
    """PostgreSQL 先用 varchar(200) 截断报 DataError，SQLite 则由 CHECK 报 IntegrityError。"""
    db_session.add(_row(ids, correction_note="补" * 201))
    with pytest.raises((IntegrityError, DataError)):
        db_session.flush()
    db_session.rollback()


# ---------------------------------------------------------------------------
# 状态流转 / 档案同步 / 软删除
# ---------------------------------------------------------------------------
def test_checkin_completes_record(db_session, ids, crm, course_session, enrollment):
    record = _create(db_session, ids, crm, course_session, enrollment)
    checked_in_at = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    mark_completed(db_session, record, checked_in_at)
    assert record.status == "completed"
    assert record.checked_in_at == checked_in_at


def test_absent_and_cancelled_transitions(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    mark_absent(db_session, record)
    assert record.status == "absent"


def test_cancelled_transition(db_session, ids, crm, course_session, enrollment):
    record = _create(db_session, ids, crm, course_session, enrollment)
    mark_cancelled(db_session, record)
    assert record.status == "cancelled"


def test_terminal_status_cannot_transition_again(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    mark_completed(
        db_session, record, datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    )
    with pytest.raises(InvalidStatusTransitionError):
        mark_absent(db_session, record)


def test_profile_synced_at_is_null_until_synced(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    assert record.profile_synced_at is None
    mark_profile_synced(db_session, record)
    assert record.profile_synced_at is not None


def test_soft_delete_columns_default_to_null(
    db_session, ids, crm, course_session, enrollment
):
    record = _create(db_session, ids, crm, course_session, enrollment)
    assert record.deleted_at is None
    assert record.is_deleted is False


# ---------------------------------------------------------------------------
# 结构：公共列与三个索引
# ---------------------------------------------------------------------------
def test_common_columns_present(engine):
    columns = {
        column["name"]
        for column in sa.inspect(engine).get_columns("acad_learning_record")
    }
    missing = REQUIRED_COLUMNS - columns
    assert not missing, f"缺少列: {sorted(missing)}"


def test_required_indexes_exist(engine):
    names = {
        index["name"]
        for index in sa.inspect(engine).get_indexes("acad_learning_record")
    }
    assert REQUIRED_INDEXES <= names, f"缺少索引: {sorted(REQUIRED_INDEXES - names)}"


# ---------------------------------------------------------------------------
# 迁移链：在 PostgreSQL 16 上真实执行 upgrade head 与 downgrade -1
# ---------------------------------------------------------------------------
def test_server_is_postgresql_16(server_version):
    assert server_version == REQUIRED_POSTGRES_MAJOR, (
        f"这些用例要求 PostgreSQL {REQUIRED_POSTGRES_MAJOR}，当前服务端为 {server_version}"
    )


def test_alembic_migration_creates_table_and_indexes(engine):
    """migrated_url 夹具已用 alembic upgrade head 建库，这里核对迁移产出的对象。"""
    inspector = sa.inspect(engine)
    assert "acad_learning_record" in inspector.get_table_names()
    names = {index["name"] for index in inspector.get_indexes("acad_learning_record")}
    assert REQUIRED_INDEXES <= names, f"缺少索引: {sorted(REQUIRED_INDEXES - names)}"
    unique_names = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("acad_learning_record")
    }
    assert "uq_acad_learning_record_enrollment_id" in unique_names
    check_names = {
        constraint["name"]
        for constraint in inspector.get_check_constraints("acad_learning_record")
    }
    assert "ck_acad_learning_record_status" in check_names
    assert "ck_acad_learning_record_source" in check_names


def test_migration_downgrade_drops_table_and_upgrade_restores_it(base_url):
    """upgrade head → downgrade -1 → upgrade head 在 PostgreSQL 16 上全程可跑。"""
    from alembic import command
    from alembic.config import Config

    scratch = "acad_mig_" + uuid.uuid4().hex[:10]
    admin = sa.create_engine(base_url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(sa.text(f'CREATE DATABASE "{scratch}"'))
        url = base_url.set(database=scratch)
        config = Config(str(REPO_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        config.set_main_option(
            "sqlalchemy.url", url.render_as_string(hide_password=False)
        )
        with database_url_pinned():
            command.upgrade(config, "head")
            command.downgrade(config, "-1")

        probe = sa.create_engine(url)
        try:
            tables_after_downgrade = sa.inspect(probe).get_table_names()
        finally:
            probe.dispose()
        assert "acad_learning_record" not in tables_after_downgrade

        with database_url_pinned():
            command.upgrade(config, "head")
        probe = sa.create_engine(url)
        try:
            tables_after_upgrade = sa.inspect(probe).get_table_names()
        finally:
            probe.dispose()
        assert "acad_learning_record" in tables_after_upgrade
    finally:
        with admin.connect() as connection:
            connection.execute(sa.text(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)'))
        admin.dispose()


def test_uuid_columns_are_native_uuid_on_postgresql(engine):
    """PostgreSQL 16 上 Uuid 落为原生 uuid 类型，不是文本或整数。"""
    columns = {
        column["name"]: column
        for column in sa.inspect(engine).get_columns("acad_learning_record")
    }
    for column_name in (
        "id",
        "contact_id",
        "company_id",
        "course_id",
        "session_id",
        "enrollment_id",
    ):
        rendered = str(columns[column_name]["type"]).upper()
        assert rendered == "UUID", f"{column_name} 期望 UUID，实际 {rendered}"
