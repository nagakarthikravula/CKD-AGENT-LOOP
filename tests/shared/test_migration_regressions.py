"""Regression tests preserving all 8 Member 1 adversarial defect categories (A1-E)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from shared.hyperparameters import validate_model_hyperparameters
from shared.schemas import (
    ArtifactManifest,
    CandidateResult,
    ExperimentRequest,
    MetricsReport,
)
from tests.shared.conftest import (
    make_artifact_manifest_payload,
    make_experiment_request_payload,
    make_metrics_payload,
    make_success_candidate_result_payload,
)


def test_regression_a1_solver_penalty_and_elasticnet_compatibility():
    with pytest.raises(ValueError, match="l1_ratio"):
        validate_model_hyperparameters(
            "logistic_regression",
            {"penalty": "elasticnet", "solver": "saga"},
        )
    with pytest.raises(ValueError, match="l1_ratio"):
        validate_model_hyperparameters(
            "logistic_regression",
            {"penalty": "elasticnet", "solver": "saga", "l1_ratio": None},
        )
    with pytest.raises(ValueError, match="Incompatible"):
        validate_model_hyperparameters(
            "logistic_regression",
            {"penalty": None, "solver": "liblinear"},
        )
    assert (
        validate_model_hyperparameters(
            "logistic_regression",
            {"penalty": "elasticnet", "solver": "saga", "l1_ratio": 0.5},
        )["l1_ratio"]
        == 0.5
    )


@pytest.mark.parametrize("model_type", ["random_forest", "xgboost"])
@pytest.mark.parametrize("bad_n_jobs", ["bad", True, 1.5, 0, -1, -2, 64, None])
def test_regression_a2_invalid_n_jobs_rejected_in_general_and_agent_layers(
    model_type, bad_n_jobs
):
    with pytest.raises(ValueError):
        validate_model_hyperparameters(
            model_type,
            {"n_estimators": 100, "n_jobs": bad_n_jobs},
        )

    req_payload = make_experiment_request_payload(
        model_type=model_type,
        hyperparameters={"n_estimators": 100, "n_jobs": bad_n_jobs},
    )
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(req_payload)


@pytest.mark.parametrize(
    "bad_id",
    [
        "valid-id\n",
        "valid-id\r",
        "valid-id\t",
        "valid-id ",
        " valid-id",
        "valid\nid",
        "valid-id.",
    ],
)
def test_regression_b1_identifier_whitespace_newline_trailing_dot_rejected(bad_id):
    payload = make_experiment_request_payload(experiment_id=bad_id)
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


@pytest.mark.parametrize(
    "bad_digest",
    [
        ("a" * 64) + "\n",
        ("a" * 64) + "\r\n",
        ("a" * 64) + " ",
        "\t" + ("a" * 64),
        ("a" * 63) + "g",
    ],
)
def test_regression_b2_sha256_whitespace_and_newline_rejected(bad_digest):
    payload = make_experiment_request_payload()
    payload["dataset_fingerprint"] = bad_digest
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate(payload)


def test_regression_c_unsupported_protocol_versions_rejected():
    req = make_experiment_request_payload()
    req["evaluation_protocol_version"] = "unknown"
    with pytest.raises(ValidationError, match="evaluation_protocol_version"):
        ExperimentRequest.model_validate(req)

    met = make_metrics_payload()
    met["evaluation_protocol_version"] = "unknown"
    with pytest.raises(ValidationError, match="evaluation_protocol_version"):
        MetricsReport.model_validate(met)

    man = make_artifact_manifest_payload()
    man["evaluation_protocol_version"] = "unknown"
    with pytest.raises(ValidationError, match="evaluation_protocol_version"):
        ArtifactManifest.model_validate(man)


def test_regression_d1_d2_artifact_uri_authority_and_cross_identity_rejected():
    # D1: mlflow-artifacts:// authority rejected
    man_d1 = make_artifact_manifest_payload()
    man_d1["artifact_uri"] = "mlflow-artifacts://etc/exp-logreg-0001/pipeline.joblib"
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(man_d1)

    # D2: cross-campaign/cross-run/cross-attempt references rejected
    man_d2 = make_artifact_manifest_payload()
    man_d2["artifact_uri"] = "wrong-campaign/exp-logreg-0001/attempt_001/pipeline.joblib"
    with pytest.raises(ValidationError):
        ArtifactManifest.model_validate(man_d2)

    cand_d2 = make_success_candidate_result_payload()
    cand_d2["artifact_manifest"]["run_id"] = "wrong-run"
    with pytest.raises(ValidationError, match="run_id"):
        CandidateResult.model_validate(cand_d2)


def test_regression_e_metric_mathematical_consistency_and_undefined_checks():
    bad_acc = make_metrics_payload(tn=11672, fp=4023, fn=1857, tp=3448)
    bad_acc["accuracy"] = 1.0
    with pytest.raises(ValidationError, match="accuracy="):
        MetricsReport.model_validate(bad_acc)

    for field, wrong in (
        ("precision", 0.90),
        ("recall", 0.10),
        ("specificity", 0.99),
        ("f1", 0.95),
    ):
        bad = make_metrics_payload(tn=11672, fp=4023, fn=1857, tp=3448)
        bad[field] = wrong
        with pytest.raises(ValidationError, match=f"{field}="):
            MetricsReport.model_validate(bad)
