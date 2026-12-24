from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import resolve_database_url, settings


def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()


def ensure_sqlite_parent_dir(database_url: str) -> None:
    """Create the parent directory for a file-backed SQLite URL if needed."""
    url = make_url(database_url)
    if url.database and url.database != ":memory:" and not url.database.startswith("file::memory:"):
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(
    database_url: Optional[str] = None,
    *,
    echo: Optional[bool] = None,
    create_parent_dir: bool = True,
) -> Engine:
    """Create a SQLAlchemy engine for SQLite (with FK enforcement) or PostgreSQL."""
    target_url = resolve_database_url(database_url or settings.database_url)
    url = make_url(target_url)
    is_sqlite = url.drivername.startswith("sqlite")

    if is_sqlite:
        if create_parent_dir:
            ensure_sqlite_parent_dir(target_url)
        engine = create_engine(
            target_url,
            echo=settings.database_echo if echo is None else echo,
            connect_args={"check_same_thread": False, "timeout": 5.0},
            future=True,
        )
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
        return engine

    return create_engine(
        target_url,
        echo=settings.database_echo if echo is None else echo,
        pool_pre_ping=True,
        future=True,
    )


def create_session_factory(target_engine: Engine) -> sessionmaker[Session]:
    """Create a synchronous SQLAlchemy session factory bound to the given engine."""
    return sessionmaker(
        bind=target_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )


_engine: Optional[Engine] = None
_SessionLocal: Optional[sessionmaker[Session]] = None


def get_engine() -> Engine:
    """Return the lazily initialized application database engine."""
    global _engine, _SessionLocal
    if _engine is None:
        _engine = create_db_engine()
        _SessionLocal = create_session_factory(_engine)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the lazily initialized session factory."""
    global _SessionLocal
    if _SessionLocal is None:
        get_engine()
    assert _SessionLocal is not None
    return _SessionLocal


def dispose_engine() -> None:
    """Dispose the active application engine and reset cached session factory."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
        _engine = None
    _SessionLocal = None


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a synchronous database session with rollback on error."""
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope(
    session_factory: Optional[sessionmaker[Session]] = None,
) -> Generator[Session, None, None]:
    """Context manager providing an explicit commit/rollback transaction boundary."""
    factory = session_factory or get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
