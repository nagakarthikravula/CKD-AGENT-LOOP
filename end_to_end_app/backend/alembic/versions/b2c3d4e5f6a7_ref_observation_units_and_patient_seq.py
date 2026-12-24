"""ref_observation_units_and_patient_seq

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-23 16:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add observation unit conversion provenance and patient_sequences table."""
    op.create_table(
        "patient_sequences",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("next_number", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("name"),
    )

    with op.batch_alter_table("clinical_observations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("original_value", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column("original_unit", sa.String(length=32), nullable=True)
        )
        batch_op.add_column(
            sa.Column("conversion_rule_version", sa.String(length=32), nullable=True)
        )


def downgrade() -> None:
    """Revert observation provenance columns and patient_sequences table."""
    with op.batch_alter_table("clinical_observations", schema=None) as batch_op:
        batch_op.drop_column("conversion_rule_version")
        batch_op.drop_column("original_unit")
        batch_op.drop_column("original_value")

    op.drop_table("patient_sequences")
