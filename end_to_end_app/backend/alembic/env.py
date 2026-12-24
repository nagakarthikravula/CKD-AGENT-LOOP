from logging.config import fileConfig

from alembic import context

from app.core.config import resolve_database_url, settings
from app.database.base import Base
from app.database.session import create_db_engine
import app.models  # noqa: F401  # Ensure all ORM models are registered on Base.metadata


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> str:
    x_args = context.get_x_argument(as_dictionary=True)
    if "database_url" in x_args and x_args["database_url"]:
        return resolve_database_url(x_args["database_url"])

    configured_url = config.get_main_option("sqlalchemy.url")
    if configured_url:
        return resolve_database_url(configured_url)

    return settings.database_url


def run_migrations_offline() -> None:
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_db_engine(get_database_url())

    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=(connection.dialect.name == "sqlite"),
                compare_type=True,
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
