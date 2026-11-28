"""create acad_learning_record

Revision ID: 0001_acad_learning_record
Revises:
Create Date: 2026-11-28

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_acad_learning_record"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "acad_learning_record",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("enrollment_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("checked_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_min", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("corrected_by", sa.Uuid(), nullable=True),
        sa.Column("correction_note", sa.String(length=200), nullable=True),
        sa.Column("corrected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("profile_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_acad_learning_record"),
        sa.UniqueConstraint(
            "enrollment_id", name="uq_acad_learning_record_enrollment_id"
        ),
        sa.CheckConstraint(
            "status IN ('enrolled', 'completed', 'absent', 'cancelled')",
            name="ck_acad_learning_record_status",
        ),
        sa.CheckConstraint(
            "source IN ('checkin', 'manual')",
            name="ck_acad_learning_record_source",
        ),
        sa.CheckConstraint(
            "duration_min >= 0",
            name="ck_acad_learning_record_duration_min_non_negative",
        ),
        sa.CheckConstraint(
            "correction_note IS NULL OR length(correction_note) <= 200",
            name="ck_acad_learning_record_correction_note_len",
        ),
    )
    op.create_index(
        "ix_acad_learning_record_contact_id_status",
        "acad_learning_record",
        ["contact_id", "status"],
    )
    op.create_index(
        "ix_acad_learning_record_company_id",
        "acad_learning_record",
        ["company_id"],
    )
    op.create_index(
        "ix_acad_learning_record_session_id",
        "acad_learning_record",
        ["session_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_acad_learning_record_session_id", table_name="acad_learning_record"
    )
    op.drop_index(
        "ix_acad_learning_record_company_id", table_name="acad_learning_record"
    )
    op.drop_index(
        "ix_acad_learning_record_contact_id_status", table_name="acad_learning_record"
    )
    op.drop_table("acad_learning_record")
