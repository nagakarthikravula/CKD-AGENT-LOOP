from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.database.base import Base
from app.schemas.database import DatabaseReadinessResponse


def check_database_readiness(
    session: Session,
) -> tuple[DatabaseReadinessResponse, int]:
    """Verify database connectivity and schema initialization without exposing paths."""
    try:
        session.execute(text("SELECT 1"))
        inspector = inspect(session.get_bind())
        existing_tables = set(inspector.get_table_names())
    except SQLAlchemyError:
        return (
            DatabaseReadinessResponse(
                status="unavailable",
                database="unavailable",
                schema_ready=False,
                detail="Database is unavailable.",
            ),
            503,
        )

    expected_tables = set(Base.metadata.tables.keys())
    has_alembic = "alembic_version" in existing_tables
    has_all_tables = expected_tables.issubset(existing_tables)

    if not (has_alembic and has_all_tables):
        return (
            DatabaseReadinessResponse(
                status="unavailable",
                database="connected",
                schema_ready=False,
                detail="Database schema is not initialized.",
            ),
            503,
        )

    return (
        DatabaseReadinessResponse(
            status="ready",
            database="connected",
            schema_ready=True,
            detail="Database connection and schema are ready.",
        ),
        200,
    )
