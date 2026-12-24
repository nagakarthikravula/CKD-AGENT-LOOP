"""primary_model_risk_band_persistence

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-24 18:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add single primary model & risk-band columns to research_predictions."""
    op.add_column(
        "research_predictions",
        sa.Column(
            "primary_model_identity",
            sa.String(length=160),
            nullable=False,
            server_default="GradientBoostingClassifier (55 trees, published POC)",
        ),
    )
    op.add_column(
        "research_predictions",
        sa.Column(
            "primary_model_probability",
            sa.Float(),
            nullable=False,
            server_default="0.0",
        ),
    )
    op.add_column(
        "research_predictions",
        sa.Column(
            "prediction_score_percent",
            sa.Float(),
            nullable=False,
            server_default="0.0",
        ),
    )
    op.add_column(
        "research_predictions",
        sa.Column(
            "risk_category",
            sa.String(length=32),
            nullable=False,
            server_default="Low Risk",
        ),
    )
    op.add_column(
        "research_predictions",
        sa.Column(
            "risk_band_version",
            sa.String(length=64),
            nullable=False,
            server_default="demo-bands-v1",
        ),
    )

    # Backfill any existing persisted rows from full-precision gradient_boosting_probability
    op.execute(
        """
        UPDATE research_predictions
        SET primary_model_probability = gradient_boosting_probability,
            prediction_score_percent = ROUND(CAST(gradient_boosting_probability * 100.0 AS NUMERIC), 6),
            risk_category = CASE
                WHEN gradient_boosting_probability < 0.30 THEN 'Low Risk'
                WHEN gradient_boosting_probability < 0.70 THEN 'Moderate Risk'
                ELSE 'High Risk'
            END
        """
    )


def downgrade() -> None:
    """Remove single primary model & risk-band columns from research_predictions."""
    op.drop_column("research_predictions", "risk_band_version")
    op.drop_column("research_predictions", "risk_category")
    op.drop_column("research_predictions", "prediction_score_percent")
    op.drop_column("research_predictions", "primary_model_probability")
    op.drop_column("research_predictions", "primary_model_identity")
