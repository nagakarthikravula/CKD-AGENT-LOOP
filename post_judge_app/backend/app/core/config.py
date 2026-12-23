import os
from pathlib import Path

from dotenv import dotenv_values
from pydantic import BaseModel, field_validator


APP_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseModel):
    app_name: str = "Jatayuu - CKD"
    app_version: str = "0.1.0"
    app_env: str = "development"
    prediction_enabled: bool = False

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
    )


settings = load_settings()
