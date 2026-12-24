"""package5_worklists_and_settings

Revision ID: a1b2c3d4e5f6
Revises: 7ca67947a9bd
Create Date: 2026-12-23 13:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "7ca67947a9bd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add user_settings table and worklist_items operational fields."""
    op.create_table(
        "user_settings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "worklist_capacity",
            sa.Integer(),
            server_default="100",
            nullable=False,
        ),
        sa.Column(
            "default_page_size",
            sa.Integer(),
            server_default="20",
            nullable=False,
        ),
        sa.Column(
            "compact_density",
            sa.Boolean(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "worklist_capacity IN (100, 200, 300)",
            name="valid_user_worklist_capacity",
        ),
        sa.CheckConstraint(
            "default_page_size IN (10, 20, 50)",
            name="valid_user_default_page_size",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    with op.batch_alter_table("user_settings", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_user_settings_user_id"), ["user_id"], unique=True
        )

    with op.batch_alter_table("worklist_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("notes", sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column("is_active", sa.Boolean(), server_default="1", nullable=False)
        )
        batch_op.create_index(
            "uq_worklist_active_owner_patient",
            ["assigned_to_user_id", "patient_id"],
            unique=True,
            sqlite_where=sa.text("is_active = 1"),
            postgresql_where=sa.text("is_active = true"),
        )


def downgrade() -> None:
    """Revert package5 worklists and user_settings schema additions."""
    with op.batch_alter_table("worklist_items", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_worklist_active_owner_patient",
            sqlite_where=sa.text("is_active = 1"),
            postgresql_where=sa.text("is_active = true"),
        )
        batch_op.drop_column("is_active")
        batch_op.drop_column("notes")

    with op.batch_alter_table("user_settings", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_user_settings_user_id"))
    op.drop_table("user_settings")
