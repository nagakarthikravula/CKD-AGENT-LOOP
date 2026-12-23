from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import app


client = TestClient(app)


def test_default_settings():
    settings = Settings()

    assert settings.app_env == "development"
    assert settings.prediction_enabled is False


def test_prediction_activation_rejected():
    with pytest.raises(ValidationError):
        Settings(prediction_enabled=True)


def test_unsupported_environment_rejected():
    with pytest.raises(ValidationError):
        Settings(app_env="production")


def test_versioned_health_endpoint():
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_existing_health_endpoint_preserved():
    original = client.get("/api/health")
    versioned = client.get("/api/v1/health")

    assert original.status_code == 200
    assert original.json() == versioned.json()


def test_request_id_present():
    response = client.get("/api/v1/health")

    request_id = response.headers["X-Request-ID"]

    assert str(UUID(request_id)) == request_id


def test_request_ids_are_unique():
    first = client.get("/api/v1/health")
    second = client.get("/api/v1/health")

    assert (
        first.headers["X-Request-ID"]
        != second.headers["X-Request-ID"]
    )


def test_approved_model_unavailable():
    response = client.get("/api/v1/models/approved")

    assert response.status_code == 503
    assert (
        response.json()["error"]["code"]
        == "MODEL_UNAVAILABLE"
    )


def test_error_request_id_matches_header():
    response = client.get("/api/v1/models/approved")

    assert (
        response.json()["error"]["request_id"]
        == response.headers["X-Request-ID"]
    )


def test_legacy_model_endpoint_unavailable():
    response = client.get("/api/models/approved")

    assert response.status_code == 503


def test_prediction_remains_disabled():
    response = client.get("/api/v1/health")

    assert response.json()["prediction_enabled"] is False
    assert response.json()["model_status"] == "unavailable"


def test_application_lifecycle():
    with TestClient(app) as lifecycle_client:
        response = lifecycle_client.get("/api/v1/health")

        assert response.status_code == 200
