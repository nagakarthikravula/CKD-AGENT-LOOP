from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root_endpoint():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["application"] == "Jatayuu - CKD"


def test_health_endpoint():
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_prediction_disabled():
    response = client.get("/api/health")

    assert response.json()["prediction_enabled"] is False


def test_approved_model_unavailable():
    response = client.get("/api/health")

    assert response.json()["model_status"] == "unavailable"


def test_synthetic_only_mode():
    response = client.get("/api/health")

    assert response.json()["synthetic_only"] is True


def test_allowed_frontend_origin():
    response = client.get(
        "/api/health",
        headers={"Origin": "http://localhost:5173"},
    )

    assert response.headers.get(
        "access-control-allow-origin"
    ) == "http://localhost:5173"


def test_unapproved_origin_not_allowed():
    response = client.get(
        "/api/health",
        headers={"Origin": "https://example.com"},
    )

    assert "access-control-allow-origin" not in response.headers
