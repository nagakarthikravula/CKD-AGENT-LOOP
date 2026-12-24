"""Tests for ArtifactManifest, ArtifactProvenance, and canonical URI safety."""

from __future__ import annotations

import hashlib
import json

import pytest
from pydantic import ValidationError

from shared.constants import AUTHORIZED_V2_PREDICTORS
from shared.schemas import (
    ArtifactManifest,
    ArtifactProvenance,
    revalidate_artifact_manifest,
    revalidate_artifact_provenance,
    validate_manifest_provenance_binding,
)
from tests.shared.conftest import (
    make_artifact_manifest_payload,
    make_artifact_provenance_payload,
)


def test_valid_artifact_manifest_and_provenance(provenance_payload):
    prov = ArtifactProvenance.model_validate(provenance_payload)
    manifest = ArtifactManifest.model_validate(make_artifact_manifest_payload())
    assert manifest.artifact_uri == (
        "campaign-ckd-001/exp-logreg-0001/attempt_001/pipeline.joblib"
    )
    assert manifest.manifest_uri == (
        "campaign-ckd-001/exp-logreg-0001/attempt_001/manifest.json"
    )
    assert manifest.provenance_uri == (
        "campaign-ckd-001/exp-logreg-0001/attempt_001/provenance.json"
    )
    assert len(prov.authorized_feature_names) == 37
    validate_manifest_provenance_binding(manifest, prov)


def test_attempt_formatting_minimum_three_digits():
    manifest = ArtifactManifest.model_validate(make_artifact_manifest_payload(attempt=1000))
    assert manifest.artifact_uri == (
        "campaign-ckd-001/exp-logreg-0001/attempt_1000/pipeline.joblib"
    )


@pytest.mark.parametrize(
    "uri_field,bad_uri",
    [
        ("artifact_uri", "artifacts/campaign-ckd-001/exp-logreg-0001/attempt_001/pipeline.joblib"),
        ("artifact_uri", "/etc/passwd"),
        ("artifact_uri", "C:\\artifacts\\pipeline.joblib"),
        ("artifact_uri", "file:///C:/artifacts/pipeline.joblib"),
        ("artifact_uri", "mlflow-artifacts://etc/exp-logreg-0001/pipeline.joblib"),
        ("artifact_uri", "mlflow-artifacts:/campaign-ckd-001/exp-logreg-0001/pipeline.joblib"),
        ("artifact_uri", "campaign-ckd-001/exp-logreg-0001/attempt_001/%2e%2e/pipeline.joblib"),
        ("artifact_uri", "campaign-ckd-001\\exp-logreg-0001\\attempt_001\\pipeline.joblib"),
        ("artifact_uri", "campaign-ckd-001/exp-logreg-0001/attempt_001/wrong.pkl"),
        ("artifact_uri", "other-campaign/exp-logreg-0001/attempt_001/pipeline.joblib"),
        ("artifact_uri", "campaign-ckd-001/other-exp/attempt_001/pipeline.joblib"),
        ("artifact_uri", "campaign-ckd-001/exp-logreg-0001/attempt_002/pipeline.joblib"),
        ("manifest_uri", "campaign-ckd-001/exp-logreg-0001/attempt_001/pipeline.joblib"),
        ("provenance_uri", "campaign-ckd-001/exp-logreg-0001/attempt_001/manifest.json"),
    ],
)
def test_noncanonical_and_unsafe_uris_rejected(uri_field, bad_uri):
    payload = make_artifact_manifest_payload()
    payload[uri_field] = bad_uri
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(payload)


@pytest.mark.parametrize(
    "unauthorized_col",
    [
        "patient_id",
        "landmark_id",
        "prediction_month",
        "split",
        "simulated_decline_5pct_12m",
        "simulated_decline_10pct_12m",
        "future_egfr_change_12m",
        "unknown_column",
    ],
)
def test_unauthorized_features_rejected_in_provenance(provenance_payload, unauthorized_col):
    bad = dict(provenance_payload)
    features = list(AUTHORIZED_V2_PREDICTORS)
    features[0] = unauthorized_col
    bad["authorized_feature_names"] = features
    with pytest.raises(ValidationError):
        ArtifactProvenance.model_validate(bad)


def test_duplicate_or_reordered_features_rejected(provenance_payload):
    bad_dup = dict(provenance_payload)
    features = list(AUTHORIZED_V2_PREDICTORS)
    features[1] = features[0]
    bad_dup["authorized_feature_names"] = features
    with pytest.raises(ValidationError):
        ArtifactProvenance.model_validate(bad_dup)

    bad_order = dict(provenance_payload)
    bad_order["authorized_feature_names"] = list(reversed(AUTHORIZED_V2_PREDICTORS))
    with pytest.raises(ValidationError):
        ArtifactProvenance.model_validate(bad_order)


def test_provenance_missing_dependency_or_bad_timestamp_or_git_commit(provenance_payload):
    bad_dep = dict(provenance_payload)
    bad_dep["dependency_versions"] = {"python": "3.11.9"}
    with pytest.raises(ValidationError):
        ArtifactProvenance.model_validate(bad_dep)

    bad_ts = dict(provenance_payload)
    bad_ts["created_at_utc"] = "2026-12-16T06:00:00"
    with pytest.raises(ValidationError):
        ArtifactProvenance.model_validate(bad_ts)

    bad_unix = dict(provenance_payload)
    bad_unix["created_at_utc"] = 1797400000
    with pytest.raises(ValidationError):
        ArtifactProvenance.model_validate(bad_unix)

    bad_git = dict(provenance_payload)
    bad_git["git_commit"] = "NOTHEX!"
    with pytest.raises(ValidationError):
        ArtifactProvenance.model_validate(bad_git)


def test_provenance_requested_vs_resolved_hyperparameter_binding(provenance_payload):
    # Cannot alter requested hyperparameter value in resolved_hyperparameters
    bad = dict(provenance_payload)
    bad["resolved_hyperparameters"] = {
        "C": 2.0,
        "penalty": "l2",
        "solver": "liblinear",
        "max_iter": 2000,
    }
    with pytest.raises(ValidationError):
        ArtifactProvenance.model_validate(bad)

    # Requested hyperparameters cannot smuggle protected solver
    bad_req = dict(provenance_payload)
    bad_req["requested_hyperparameters"] = {"C": 1.0, "solver": "liblinear"}
    with pytest.raises(ValidationError):
        ArtifactProvenance.model_validate(bad_req)


def test_synthetic_file_integrity_hash_verification(tmp_path, provenance_payload):
    attempt_dir = tmp_path / "campaign-ckd-001" / "exp-logreg-0001" / "attempt_001"
    attempt_dir.mkdir(parents=True)

    # Synthetic byte payload (no joblib/pickle deserialization performed)
    artifact_bytes = b"SYNTHETIC_PIPELINE_BYTES_ONLY"
    artifact_file = attempt_dir / "pipeline.joblib"
    artifact_file.write_bytes(artifact_bytes)

    prov = ArtifactProvenance.model_validate(provenance_payload)
    prov_bytes = prov.model_dump_json(indent=2).encode("utf-8")
    prov_file = attempt_dir / "provenance.json"
    prov_file.write_bytes(prov_bytes)

    manifest = ArtifactManifest.model_validate(
        make_artifact_manifest_payload(
            artifact_sha256=hashlib.sha256(artifact_bytes).hexdigest(),
            provenance_sha256=hashlib.sha256(prov_bytes).hexdigest(),
            artifact_size_bytes=len(artifact_bytes),
        )
    )
    manifest_file = attempt_dir / "manifest.json"
    manifest_file.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    # Verify byte hashes and reloaded JSON provenance/manifest integrity
    assert hashlib.sha256(artifact_file.read_bytes()).hexdigest() == manifest.artifact_sha256
    assert artifact_file.stat().st_size == manifest.artifact_size_bytes
    assert hashlib.sha256(prov_file.read_bytes()).hexdigest() == manifest.provenance_sha256
    loaded_manifest = ArtifactManifest.model_validate_json(manifest_file.read_text(encoding="utf-8"))
    loaded_prov = ArtifactProvenance.model_validate_json(prov_file.read_text(encoding="utf-8"))
    validate_manifest_provenance_binding(loaded_manifest, loaded_prov)
    assert revalidate_artifact_manifest(loaded_manifest) == manifest
    assert revalidate_artifact_provenance(loaded_prov) == prov
    assert json.loads(prov_file.read_text(encoding="utf-8"))["attempt"] == 1
