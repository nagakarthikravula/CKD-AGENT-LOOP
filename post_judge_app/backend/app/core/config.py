import os
from pathlib import Path

from dotenv import dotenv_values
from pydantic import BaseModel, field_validator


APP_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATABASE_PATH = APP_ROOT / "data" / "jatayuu_ckd.db"
DEFAULT_DATABASE_URL = f"sqlite:///{DEFAULT_DATABASE_PATH.as_posix()}"


def resolve_sqlite_url(raw_url: str) -> str:
    """Validate that the URL uses SQLite and resolve relative paths against APP_ROOT."""
    value = raw_url.strip()
    if not value.startswith("sqlite:///"):
        raise ValueError("Only SQLite database URLs are supported.")

    sqlite_target = value[len("sqlite:///"):]
    if not sqlite_target:
        raise ValueError("SQLite database path must not be empty.")

    if sqlite_target == ":memory:" or sqlite_target.startswith("file::memory:"):
        return value

    # Preserve query parameters if present, while resolving relative file paths.
    path_part, sep, query_part = sqlite_target.partition("?")
    candidate = Path(path_part)
    if not candidate.is_absolute():
        candidate = (APP_ROOT / candidate).resolve()

    resolved = f"sqlite:///{candidate.as_posix()}"
    if sep:
        resolved = f"{resolved}?{query_part}"
    return resolved


class Settings(BaseModel):
    app_name: str = "Jatayuu - CKD"
    app_version: str = "0.1.0"
    app_env: str = "development"
    prediction_enabled: bool = False
    database_url: str = DEFAULT_DATABASE_URL
    database_echo: bool = False

    @field_validator("app_env")
    @classmethod
    def validate_environment(cls, value: str) -> str:
        if value != "development":
            raise ValueError(
                "Only development mode is supported."
            )
        return value

    @field_validator("prediction_enabled")
    @classmethod
    def validate_prediction_boundary(cls, value: bool) -> bool:
        if value:
            raise ValueError(
                "Prediction activation is not authorized."
            )
        return value

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        return resolve_sqlite_url(value)


def load_settings() -> Settings:
    env_file = APP_ROOT / ".env"

    file_values = (
        dotenv_values(env_file, interpolate=False)
        if env_file.is_file()
        else {}
    )

    values = {**file_values, **os.environ}

    return Settings(
        app_name=values.get(
            "APP_NAME", "Jatayuu - CKD"
        ),
        app_version=values.get(
            "APP_VERSION", "0.1.0"
        ),
        app_env=values.get(
            "APP_ENV", "development"
        ),
        prediction_enabled=values.get(
            "PREDICTION_ENABLED", "false"
        ),
        database_url=values.get(
            "DATABASE_URL", DEFAULT_DATABASE_URL
        ),
        database_echo=values.get(
            "DATABASE_ECHO", "false"
        ),
    )


settings = load_settings()
