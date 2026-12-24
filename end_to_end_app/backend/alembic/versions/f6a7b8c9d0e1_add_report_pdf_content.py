"""Add durable pdf_content column to assessment_reports for cloud/ephemeral storage.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-24 21:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable pdf_content column to assessment_reports."""
    op.add_column(
        "assessment_reports",
        sa.Column("pdf_content", sa.LargeBinary(), nullable=True),
    )


def downgrade() -> None:
    """Remove pdf_content column from assessment_reports."""
    op.drop_column("assessment_reports", "pdf_content")
