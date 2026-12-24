import os
import secrets
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import BaseModel, field_validator


APP_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATABASE_PATH = APP_ROOT / "data" / "jatayuu_ckd.db"
DEFAULT_DATABASE_URL = f"sqlite:///{DEFAULT_DATABASE_PATH.as_posix()}"
DEFAULT_REPORT_STORAGE_DIR = APP_ROOT / "data" / "reports"
_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(32)


def resolve_database_url(raw_url: str) -> str:
    """Validate SQLite or PostgreSQL database URLs and normalize paths/drivers."""
    value = raw_url.strip()
    if not value:
        raise ValueError("Database URL must not be empty.")

    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value[len("postgres://"):]
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value[len("postgresql://"):]
    if value.startswith("postgresql+psycopg://"):
        return value

    if not value.startswith("sqlite:///"):
        raise ValueError("Only SQLite and PostgreSQL database URLs are supported.")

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


resolve_sqlite_url = resolve_database_url


def resolve_storage_dir(raw_path: str) -> str:
    """Resolve relative storage paths against APP_ROOT while preserving absolute paths."""
    candidate = Path(raw_path.strip())
    if not candidate.is_absolute():
        candidate = (APP_ROOT / candidate).resolve()
    return str(candidate)


class Settings(BaseModel):
    app_name: str = "Jatayuu - CKD"
    app_version: str = "0.1.0"
    app_env: str = "development"
    prediction_enabled: bool = False
    research_inference_enabled: bool = True
    research_inference_url: str = "embedded://published-bundle"
    database_url: str = DEFAULT_DATABASE_URL
    database_echo: bool = False
    secret_key: str = _EPHEMERAL_DEV_SECRET
    access_token_expire_minutes: int = 60
    auth_cookie_name: str = "jatayuu_access_token"
    csrf_cookie_name: str = "jatayuu_csrf_token"
    csrf_header_name: str = "X-CSRF-Token"
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_rate_limit_max_attempts: int = 30
    auth_rate_limit_window_seconds: int = 60
    allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    report_storage_dir: str = str(DEFAULT_REPORT_STORAGE_DIR)
    max_report_bytes: int = 5 * 1024 * 1024

    @field_validator("app_env")
    @classmethod
    def validate_environment(cls, value: str) -> str:
        if value not in ("development", "production"):
            raise ValueError(
                "Only development and production modes are supported."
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
        return resolve_database_url(value)

    @field_validator("report_storage_dir")
    @classmethod
    def validate_report_storage_dir(cls, value: str) -> str:
        return resolve_storage_dir(value)


def load_settings() -> Settings:
    env_file = APP_ROOT / ".env"

    file_values = (
        dotenv_values(env_file, interpolate=False)
        if env_file.is_file()
        else {}
    )

    values = {**file_values, **os.environ}
    app_env = values.get("APP_ENV", "development").strip()
    secret_key = values.get("SECRET_KEY", "").strip()
    if app_env == "production" and not secret_key:
        raise ValueError("SECRET_KEY must be explicitly configured when APP_ENV=production.")

    default_cookie_secure = "true" if app_env == "production" else "false"
    cookie_samesite = values.get("COOKIE_SAMESITE", "lax").strip().lower()

    return Settings(
        app_name=values.get(
            "APP_NAME", "Jatayuu - CKD"
        ),
        app_version=values.get(
            "APP_VERSION", "0.1.0"
        ),
        app_env=app_env,
        prediction_enabled=values.get(
            "PREDICTION_ENABLED", "false"
        ),
        database_url=values.get(
            "DATABASE_URL", DEFAULT_DATABASE_URL
        ),
        database_echo=values.get(
            "DATABASE_ECHO", "false"
        ),
        secret_key=secret_key or _EPHEMERAL_DEV_SECRET,
        access_token_expire_minutes=values.get(
            "ACCESS_TOKEN_EXPIRE_MINUTES", 60
        ),
        cookie_secure=values.get(
            "COOKIE_SECURE", default_cookie_secure
        ),
        cookie_samesite=cookie_samesite,
        allowed_origins=[
            o.strip()
            for o in values.get(
                "ALLOWED_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173",
            ).split(",")
            if o.strip()
        ],
        report_storage_dir=values.get(
            "REPORT_STORAGE_DIR", str(DEFAULT_REPORT_STORAGE_DIR)
        ),
    )


settings = load_settings()
