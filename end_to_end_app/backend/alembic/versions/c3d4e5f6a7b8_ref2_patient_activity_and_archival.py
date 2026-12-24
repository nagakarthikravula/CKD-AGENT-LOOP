"""ref2_patient_activity_and_archival

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-23 18:15:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add patient activity/completeness, assessment/report archival, staff ARCHIVED status, and system_settings."""
    conn = op.get_bind()
    is_sqlite = conn.dialect.name == "sqlite"
    if is_sqlite:
        conn.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        op.create_table(
            "system_settings",
            sa.Column("key", sa.String(length=64), nullable=False),
            sa.Column("value", sa.String(length=255), nullable=False),
            sa.Column("updated_by_user_id", sa.String(length=36), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["updated_by_user_id"],
                ["users.id"],
                name="fk_system_settings_updated_by_user_id_users",
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("key"),
        )
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            sa.text(
                "INSERT INTO system_settings (key, value, updated_at) VALUES (:k, :v, :t)"
            ),
            {"k": "patient_inactivity_review_days", "v": "90", "t": now_iso},
        )

        with op.batch_alter_table("users", schema=None) as batch_op:
            batch_op.drop_constraint("valid_account_status", type_="check")
            batch_op.create_check_constraint(
                "valid_account_status",
                "account_status IN ('PENDING', 'APPROVED', 'REJECTED', 'DISABLED', 'ARCHIVED')",
            )

        with op.batch_alter_table("patients", schema=None) as batch_op:
            batch_op.add_column(
                sa.Column(
                    "registration_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default="COMPLETE",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "diabetes_history",
                    sa.String(length=16),
                    nullable=False,
                    server_default="UNKNOWN",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "hypertension_history",
                    sa.String(length=16),
                    nullable=False,
                    server_default="UNKNOWN",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "operational_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default="ACTIVE",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "status_source",
                    sa.String(length=16),
                    nullable=False,
                    server_default="SYSTEM",
                )
            )
            batch_op.add_column(sa.Column("status_reason", sa.Text(), nullable=True))
            batch_op.add_column(
                sa.Column("status_changed_by_user_id", sa.String(length=36), nullable=True)
            )
            batch_op.add_column(
                sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True)
            )
            batch_op.add_column(
                sa.Column(
                    "last_meaningful_activity_at",
                    sa.DateTime(timezone=True),
                    nullable=True,
                )
            )
            batch_op.add_column(
                sa.Column(
                    "inactivity_reviewed_at",
                    sa.DateTime(timezone=True),
                    nullable=True,
                )
            )
            batch_op.add_column(
                sa.Column(
                    "inactivity_reviewed_by_user_id",
                    sa.String(length=36),
                    nullable=True,
                )
            )
            batch_op.create_index(
                batch_op.f("ix_patients_operational_status"),
                ["operational_status"],
                unique=False,
            )
            batch_op.create_index(
                batch_op.f("ix_patients_last_meaningful_activity_at"),
                ["last_meaningful_activity_at"],
                unique=False,
            )
            batch_op.create_foreign_key(
                "fk_patients_status_changed_by_user_id_users",
                "users",
                ["status_changed_by_user_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.create_foreign_key(
                "fk_patients_inactivity_reviewed_by_user_id_users",
                "users",
                ["inactivity_reviewed_by_user_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.create_check_constraint(
                "valid_registration_status",
                "registration_status IN ('COMPLETE', 'INCOMPLETE')",
            )
            batch_op.create_check_constraint(
                "valid_diabetes_history",
                "diabetes_history IN ('YES', 'NO', 'UNKNOWN')",
            )
            batch_op.create_check_constraint(
                "valid_hypertension_history",
                "hypertension_history IN ('YES', 'NO', 'UNKNOWN')",
            )
            batch_op.create_check_constraint(
                "valid_operational_status",
                "operational_status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')",
            )
            batch_op.create_check_constraint(
                "valid_status_source",
                "status_source IN ('SYSTEM', 'MANUAL')",
            )

        conn.execute(
            sa.text(
                "UPDATE patients SET operational_status = 'ARCHIVED' WHERE is_active = false"
            )
        )
        conn.execute(
            sa.text(
                "UPDATE patients SET last_meaningful_activity_at = created_at WHERE last_meaningful_activity_at IS NULL"
            )
        )

        with op.batch_alter_table("assessments", schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)
            )
            batch_op.add_column(
                sa.Column("archived_by_user_id", sa.String(length=36), nullable=True)
            )
            batch_op.create_index(
                batch_op.f("ix_assessments_archived_at"), ["archived_at"], unique=False
            )
            batch_op.create_foreign_key(
                "fk_assessments_archived_by_user_id_users",
                "users",
                ["archived_by_user_id"],
                ["id"],
                ondelete="SET NULL",
            )

        with op.batch_alter_table("assessment_reports", schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)
            )
            batch_op.add_column(
                sa.Column("archived_by_user_id", sa.String(length=36), nullable=True)
            )
            batch_op.create_index(
                batch_op.f("ix_assessment_reports_archived_at"),
                ["archived_at"],
                unique=False,
            )
            batch_op.create_foreign_key(
                "fk_assessment_reports_archived_by_user_id_users",
                "users",
                ["archived_by_user_id"],
                ["id"],
                ondelete="SET NULL",
            )
    finally:
        if is_sqlite:
            conn.execute(sa.text("PRAGMA foreign_keys=ON"))


def downgrade() -> None:
    """Revert REF2 schema additions."""
    conn = op.get_bind()
    is_sqlite = conn.dialect.name == "sqlite"
    if is_sqlite:
        conn.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        with op.batch_alter_table("assessment_reports", schema=None) as batch_op:
            batch_op.drop_constraint(
                "fk_assessment_reports_archived_by_user_id_users", type_="foreignkey"
            )
            batch_op.drop_index(batch_op.f("ix_assessment_reports_archived_at"))
            batch_op.drop_column("archived_by_user_id")
            batch_op.drop_column("archived_at")

        with op.batch_alter_table("assessments", schema=None) as batch_op:
            batch_op.drop_constraint(
                "fk_assessments_archived_by_user_id_users", type_="foreignkey"
            )
            batch_op.drop_index(batch_op.f("ix_assessments_archived_at"))
            batch_op.drop_column("archived_by_user_id")
            batch_op.drop_column("archived_at")

        with op.batch_alter_table("patients", schema=None) as batch_op:
            batch_op.drop_constraint("valid_status_source", type_="check")
            batch_op.drop_constraint("valid_operational_status", type_="check")
            batch_op.drop_constraint("valid_hypertension_history", type_="check")
            batch_op.drop_constraint("valid_diabetes_history", type_="check")
            batch_op.drop_constraint("valid_registration_status", type_="check")
            batch_op.drop_constraint(
                "fk_patients_inactivity_reviewed_by_user_id_users", type_="foreignkey"
            )
            batch_op.drop_constraint(
                "fk_patients_status_changed_by_user_id_users", type_="foreignkey"
            )
            batch_op.drop_index(batch_op.f("ix_patients_last_meaningful_activity_at"))
            batch_op.drop_index(batch_op.f("ix_patients_operational_status"))
            batch_op.drop_column("inactivity_reviewed_by_user_id")
            batch_op.drop_column("inactivity_reviewed_at")
            batch_op.drop_column("last_meaningful_activity_at")
            batch_op.drop_column("status_changed_at")
            batch_op.drop_column("status_changed_by_user_id")
            batch_op.drop_column("status_reason")
            batch_op.drop_column("status_source")
            batch_op.drop_column("operational_status")
            batch_op.drop_column("hypertension_history")
            batch_op.drop_column("diabetes_history")
            batch_op.drop_column("registration_status")

        with op.batch_alter_table("users", schema=None) as batch_op:
            batch_op.drop_constraint("valid_account_status", type_="check")
            batch_op.create_check_constraint(
                "valid_account_status",
                "account_status IN ('PENDING', 'APPROVED', 'REJECTED', 'DISABLED')",
            )

        op.drop_table("system_settings")
    finally:
        if is_sqlite:
            conn.execute(sa.text("PRAGMA foreign_keys=ON"))
