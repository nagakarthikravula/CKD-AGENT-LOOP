"""package3_clinical_workflows

Revision ID: 05464d525cfc
Revises: e10a1b8e3d44
Create Date: 2026-12-23 11:49:32.888563

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '05464d525cfc'
down_revision: Union[str, Sequence[str], None] = 'e10a1b8e3d44'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    is_sqlite = op.get_bind().dialect.name == "sqlite"
    if is_sqlite:
        op.execute("PRAGMA foreign_keys=OFF")
        op.execute("DROP TABLE IF EXISTS _alembic_tmp_assessments")
        op.execute("DROP TABLE IF EXISTS _alembic_tmp_clinical_observations")
        op.execute("DROP TABLE IF EXISTS _alembic_tmp_patients")
    try:
        with op.batch_alter_table('assessments', schema=None) as batch_op:
            batch_op.drop_constraint('valid_assessment_status', type_='check')
            batch_op.add_column(sa.Column('prediction_status', sa.String(length=32), server_default='UNAVAILABLE', nullable=False))
            batch_op.add_column(sa.Column('clinical_notes', sa.Text(), nullable=True))
            batch_op.add_column(sa.Column('selected_observation_ids_json', sa.Text(), nullable=True))
            batch_op.add_column(sa.Column('input_snapshot_json', sa.Text(), nullable=True))
            batch_op.add_column(sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True))
            batch_op.add_column(sa.Column('submitted_by_user_id', sa.String(length=36), nullable=True))
            batch_op.add_column(sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True))
            batch_op.create_foreign_key(batch_op.f('fk_assessments_submitted_by_user_id_users'), 'users', ['submitted_by_user_id'], ['id'], ondelete='SET NULL')
            batch_op.create_check_constraint(
                'valid_assessment_status',
                "assessment_status IN ('DRAFT', 'VALIDATED', 'SUBMITTED_AWAITING_MODEL', 'CANCELLED', 'UNAVAILABLE', 'READY_FOR_MODEL', 'COMPLETED')",
            )
            batch_op.create_check_constraint(
                'valid_prediction_status',
                "prediction_status IN ('UNAVAILABLE', 'NOT_EXECUTED')",
            )

        with op.batch_alter_table('clinical_observations', schema=None) as batch_op:
            batch_op.add_column(sa.Column('recorded_by_user_id', sa.String(length=36), nullable=True))
            batch_op.create_foreign_key(batch_op.f('fk_clinical_observations_recorded_by_user_id_users'), 'users', ['recorded_by_user_id'], ['id'], ondelete='SET NULL')

        with op.batch_alter_table('patients', schema=None) as batch_op:
            batch_op.add_column(sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True))
            batch_op.add_column(sa.Column('archived_by_user_id', sa.String(length=36), nullable=True))
            batch_op.create_foreign_key(batch_op.f('fk_patients_archived_by_user_id_users'), 'users', ['archived_by_user_id'], ['id'], ondelete='SET NULL')
    finally:
        if is_sqlite:
            op.execute("PRAGMA foreign_keys=ON")


def downgrade() -> None:
    """Downgrade schema."""
    is_sqlite = op.get_bind().dialect.name == "sqlite"
    if is_sqlite:
        op.execute("PRAGMA foreign_keys=OFF")
        op.execute("DROP TABLE IF EXISTS _alembic_tmp_assessments")
        op.execute("DROP TABLE IF EXISTS _alembic_tmp_clinical_observations")
        op.execute("DROP TABLE IF EXISTS _alembic_tmp_patients")
    try:
        with op.batch_alter_table('patients', schema=None) as batch_op:
            batch_op.drop_constraint(batch_op.f('fk_patients_archived_by_user_id_users'), type_='foreignkey')
            batch_op.drop_column('archived_by_user_id')
            batch_op.drop_column('archived_at')

        with op.batch_alter_table('clinical_observations', schema=None) as batch_op:
            batch_op.drop_constraint(batch_op.f('fk_clinical_observations_recorded_by_user_id_users'), type_='foreignkey')
            batch_op.drop_column('recorded_by_user_id')

        with op.batch_alter_table('assessments', schema=None) as batch_op:
            batch_op.drop_constraint('valid_prediction_status', type_='check')
            batch_op.drop_constraint('valid_assessment_status', type_='check')
            batch_op.drop_constraint(batch_op.f('fk_assessments_submitted_by_user_id_users'), type_='foreignkey')
            batch_op.drop_column('cancelled_at')
            batch_op.drop_column('submitted_by_user_id')
            batch_op.drop_column('submitted_at')
            batch_op.drop_column('input_snapshot_json')
            batch_op.drop_column('selected_observation_ids_json')
            batch_op.drop_column('clinical_notes')
            batch_op.drop_column('prediction_status')
            batch_op.create_check_constraint(
                'valid_assessment_status',
                "assessment_status IN ('DRAFT', 'UNAVAILABLE', 'READY_FOR_MODEL', 'COMPLETED')",
            )
    finally:
        if is_sqlite:
            op.execute("PRAGMA foreign_keys=ON")
