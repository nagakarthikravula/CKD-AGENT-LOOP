import pytest

from app.core.config import load_settings, resolve_database_url
from app.research_model.evaluator import (
    EXPECTED_PUBLISHED_BUNDLE_SHA256,
    get_bundle_health,
)


def test_production_requires_explicit_secret_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "")
    with pytest.raises(ValueError, match="SECRET_KEY"):
        load_settings()


def test_production_defaults_secure_cookies_and_allows_samesite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "test-cloud-secret-value-at-least-32-chars")
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.setenv("COOKIE_SAMESITE", "none")

    cfg = load_settings()
    assert cfg.app_env == "production"
    assert cfg.cookie_secure is True
    assert cfg.cookie_samesite == "none"
    assert cfg.prediction_enabled is False


def test_production_still_blocks_clinical_prediction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "test-cloud-secret-value-at-least-32-chars")
    monkeypatch.setenv("PREDICTION_ENABLED", "true")
    with pytest.raises(ValueError, match="Prediction activation is not authorized"):
        load_settings()


def test_embedded_model_bundle_checksum_matches_expected() -> None:
    health = get_bundle_health()
    assert health["published_bundle_available"] is True
    assert health["published_bundle_sha256"] == EXPECTED_PUBLISHED_BUNDLE_SHA256
    assert health["feature_count"] == 23


def test_resolve_database_url_normalizes_postgres_schemes() -> None:
    assert (
        resolve_database_url("postgres://user:pass@host:5432/db?sslmode=require")
        == "postgresql+psycopg://user:pass@host:5432/db?sslmode=require"
    )
    assert (
        resolve_database_url("postgresql://user:pass@host:5432/db")
        == "postgresql+psycopg://user:pass@host:5432/db"
    )
