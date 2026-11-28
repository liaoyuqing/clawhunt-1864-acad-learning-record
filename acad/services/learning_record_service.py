"""acad_learning_record 服务层。

职责：
1. 一条会员报名对应一条学习记录；非会员报名不生成学习记录（服务层守卫）。
2. duration_min 默认取课期时长，可被员工补录覆盖。
3. 状态流转与来源标记（签到自动 / 员工补录）。
4. 纠正记录（corrected_by / correction_note <= 200 字 / corrected_at）。
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from acad.models.acad_learning_record import (
    CORRECTION_NOTE_MAX_LENGTH,
    AcadLearningRecord,
    LearningRecordSource,
    LearningRecordStatus,
)
from acad.services.crm_stub import CrmClient
from acad.services.enrollment_stub import CourseSession, Enrollment


class EnrollmentAlreadyHasLearningRecordError(Exception):
    """同一 enrollment_id 已存在学习记录。"""


class InvalidStatusTransitionError(Exception):
    """非法的状态流转。"""


class CorrectionNoteTooLongError(ValueError):
    """correction_note 超过 200 字。"""


#: 允许的状态流转：已完成 / 缺席 / 已取消都是终态。
ALLOWED_TRANSITIONS: dict[LearningRecordStatus, set[LearningRecordStatus]] = {
    LearningRecordStatus.ENROLLED: {
        LearningRecordStatus.COMPLETED,
        LearningRecordStatus.ABSENT,
        LearningRecordStatus.CANCELLED,
    },
    LearningRecordStatus.COMPLETED: set(),
    LearningRecordStatus.ABSENT: set(),
    LearningRecordStatus.CANCELLED: set(),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_learning_record(
    session: Session,
    *,
    enrollment: Enrollment,
    course_session: CourseSession,
    crm: CrmClient,
    created_by: UUID | None,
    org_id: UUID,
    site_id: UUID,
    duration_min: int | None = None,
) -> AcadLearningRecord | None:
    """为一条报名创建学习记录。

    非会员报名直接返回 None，不写入任何行（服务层守卫）。
    会员报名若该 enrollment_id 已有学习记录，则抛
    EnrollmentAlreadyHasLearningRecordError。
    """
    if not crm.is_member(enrollment.contact_id):
        # 非会员报名不生成学习记录。
        return None

    existing = session.scalar(
        select(AcadLearningRecord).where(
            AcadLearningRecord.enrollment_id == enrollment.id,
            AcadLearningRecord.deleted_at.is_(None),
        )
    )
    if existing is not None:
        raise EnrollmentAlreadyHasLearningRecordError(enrollment.id)

    record = AcadLearningRecord(
        org_id=org_id,
        site_id=site_id,
        contact_id=enrollment.contact_id,
        company_id=enrollment.company_id,
        course_id=enrollment.course_id,
        session_id=enrollment.session_id,
        enrollment_id=enrollment.id,
        status=LearningRecordStatus.ENROLLED.value,
        source=LearningRecordSource.CHECKIN.value,
        duration_min=(
            course_session.duration_min if duration_min is None else duration_min
        ),
        created_by=created_by,
    )
    session.add(record)
    session.flush()
    return record


def transition_status(
    session: Session,
    record: AcadLearningRecord,
    new_status: LearningRecordStatus,
    *,
    checked_in_at: datetime | None = None,
) -> AcadLearningRecord:
    current = LearningRecordStatus(record.status)
    if new_status not in ALLOWED_TRANSITIONS[current]:
        raise InvalidStatusTransitionError(
            f"非法状态流转：{current.value} -> {new_status.value}"
        )
    record.status = new_status.value
    if new_status is LearningRecordStatus.COMPLETED and checked_in_at is not None:
        record.checked_in_at = checked_in_at
    if new_status is LearningRecordStatus.COMPLETED:
        record.source = LearningRecordSource.CHECKIN.value
    record.updated_at = _now()
    session.flush()
    return record


def mark_completed(
    session: Session, record: AcadLearningRecord, checked_in_at: datetime
) -> AcadLearningRecord:
    """线下签到即完成。"""
    return transition_status(
        session, record, LearningRecordStatus.COMPLETED, checked_in_at=checked_in_at
    )


def mark_absent(session: Session, record: AcadLearningRecord) -> AcadLearningRecord:
    """课期结束未签到。"""
    return transition_status(session, record, LearningRecordStatus.ABSENT)


def mark_cancelled(session: Session, record: AcadLearningRecord) -> AcadLearningRecord:
    """报名被取消。"""
    return transition_status(session, record, LearningRecordStatus.CANCELLED)


def apply_manual_correction(
    session: Session,
    record: AcadLearningRecord,
    *,
    corrected_by: UUID,
    correction_note: str | None = None,
    duration_min: int | None = None,
) -> AcadLearningRecord:
    """员工补录：覆盖学时、记录纠正人与纠正说明。"""
    if correction_note is not None and len(correction_note) > CORRECTION_NOTE_MAX_LENGTH:
        raise CorrectionNoteTooLongError(
            f"correction_note 长度 {len(correction_note)} 超过 "
            f"{CORRECTION_NOTE_MAX_LENGTH} 字上限"
        )
    record.corrected_by = corrected_by
    record.correction_note = correction_note
    record.corrected_at = _now()
    if duration_min is not None:
        record.duration_min = duration_min
    record.source = LearningRecordSource.MANUAL.value
    record.updated_at = _now()
    session.flush()
    return record


def mark_profile_synced(
    session: Session,
    record: AcadLearningRecord,
    synced_at: datetime | None = None,
) -> AcadLearningRecord:
    """标记学习记录已写入会员档案（profile_synced_at 为空表示尚未同步）。"""
    record.profile_synced_at = synced_at or _now()
    record.updated_at = _now()
    session.flush()
    return record
