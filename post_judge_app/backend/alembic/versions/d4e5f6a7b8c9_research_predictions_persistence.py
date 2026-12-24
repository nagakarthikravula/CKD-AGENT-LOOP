"""research_predictions_persistence

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-24 12:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create segregated research_predictions table for published-model synthetic inference."""
    op.create_table(
        "research_predictions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("assessment_id", sa.String(length=36), nullable=False),
        sa.Column("patient_id", sa.String(length=36), nullable=False),
        sa.Column("executed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("model_bundle_identity", sa.String(length=160), nullable=False),
        sa.Column("model_bundle_sha256", sa.String(length=64), nullable=False),
        sa.Column("model_family", sa.String(length=160), nullable=False),
        sa.Column("feature_contract_version", sa.String(length=64), nullable=False),
        sa.Column("feature_snapshot_json", sa.Text(), nullable=False),
        sa.Column("derived_features_json", sa.Text(), nullable=False),
        sa.Column("source_observation_ids_json", sa.Text(), nullable=False),
        sa.Column("source_digest", sa.String(length=64), nullable=False),
        sa.Column("gradient_boosting_probability", sa.Float(), nullable=False),
        sa.Column("gradient_boosting_class", sa.Integer(), nullable=False),
        sa.Column("logistic_regression_probability", sa.Float(), nullable=False),
        sa.Column("logistic_regression_class", sa.Integer(), nullable=False),
        sa.Column("prediction_target", sa.String(length=100), nullable=False),
        sa.Column("prediction_horizon_months", sa.Integer(), nullable=False),
        sa.Column("classification", sa.String(length=64), nullable=False),
        sa.Column("limitations", sa.Text(), nullable=False),
        sa.Column("assessment_cutoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "classification = 'SYNTHETIC_RESEARCH_INFERENCE_ONLY'",
            name="ck_research_predictions_valid_research_classification",
        ),
        sa.CheckConstraint(
            "gradient_boosting_probability >= 0.0 AND gradient_boosting_probability <= 1.0",
            name="ck_research_predictions_valid_gb_prob",
        ),
        sa.CheckConstraint(
            "logistic_regression_probability >= 0.0 AND logistic_regression_probability <= 1.0",
            name="ck_research_predictions_valid_lr_prob",
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id"],
            ["assessments.id"],
            name="fk_research_predictions_assessment_id_assessments",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["executed_by_user_id"],
            ["users.id"],
            name="fk_research_predictions_executed_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patients.id"],
            name="fk_research_predictions_patient_id_patients",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_research_predictions"),
        sa.UniqueConstraint(
            "assessment_id",
            "source_digest",
            "model_bundle_sha256",
            name="uq_research_pred_assessment_digest_bundle",
        ),
    )
    op.create_index(
        "ix_research_predictions_assessment_id",
        "research_predictions",
        ["assessment_id"],
        unique=False,
    )
    op.create_index(
        "ix_research_predictions_patient_id",
        "research_predictions",
        ["patient_id"],
        unique=False,
    )
    op.create_index(
        "ix_research_predictions_source_digest",
        "research_predictions",
        ["source_digest"],
        unique=False,
    )


def downgrade() -> None:
    """Drop segregated research_predictions table."""
    op.drop_index("ix_research_predictions_source_digest", table_name="research_predictions")
    op.drop_index("ix_research_predictions_patient_id", table_name="research_predictions")
    op.drop_index("ix_research_predictions_assessment_id", table_name="research_predictions")
    op.drop_table("research_predictions")
