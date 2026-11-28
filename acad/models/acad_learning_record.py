"""acad_learning_record model.

一条会员报名（enrollment）对应一条学习记录：写入会员档案、供小程序「我的学习」展示。
非会员报名不生成学习记录，该约束由服务层
(acad.services.learning_record_service.create_learning_record) 保证。

状态语义：
    enrolled   已报名（会员报名成功后创建）
    completed  已完成（线下签到即完成）
    absent     缺席（课期结束未签到）
    cancelled  已取消（报名被取消）
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from acad.db.base import AuditMixin, Base


class LearningRecordStatus(str, Enum):
    ENROLLED = "enrolled"
    COMPLETED = "completed"
    ABSENT = "absent"
    CANCELLED = "cancelled"


class LearningRecordSource(str, Enum):
    CHECKIN = "checkin"
    MANUAL = "manual"


CORRECTION_NOTE_MAX_LENGTH = 200


class AcadLearningRecord(AuditMixin, Base):
    __tablename__ = "acad_learning_record"

    contact_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    company_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    course_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    enrollment_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=LearningRecordStatus.ENROLLED.value
    )
    checked_in_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    duration_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(
        String(16), nullable=False, default=LearningRecordSource.CHECKIN.value
    )
    corrected_by: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    correction_note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    corrected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    profile_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "enrollment_id", name="uq_acad_learning_record_enrollment_id"
        ),
        CheckConstraint(
            "status IN ('enrolled', 'completed', 'absent', 'cancelled')",
            name="ck_acad_learning_record_status",
        ),
        CheckConstraint(
            "source IN ('checkin', 'manual')",
            name="ck_acad_learning_record_source",
        ),
        CheckConstraint(
            "correction_note IS NULL OR length(correction_note) <= 200",
            name="ck_acad_learning_record_correction_note_len",
        ),
        Index(
            "ix_acad_learning_record_contact_id_status",
            "contact_id",
            "status",
        ),
        Index("ix_acad_learning_record_company_id", "company_id"),
        Index("ix_acad_learning_record_session_id", "session_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return (
            f"<AcadLearningRecord enrollment_id={self.enrollment_id} "
            f"status={self.status} source={self.source}>"
        )
