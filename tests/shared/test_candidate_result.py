"""Tests for CandidateResult and StructuredError contracts."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from shared.schemas import (
    ArtifactManifest,
    ArtifactProvenance,
    CVSummary,
    CalibrationSummary,
    CandidateExecutionStatus,
    CandidateResult,
    ConfusionMatrix,
    ExperimentRequest,
    FoldMetrics,
    MetricsReport,
    StructuredError,
    TransformedFeatureMetadata,
    revalidate_candidate_result,
)
from tests.shared.conftest import (
    make_artifact_manifest_payload,
    make_artifact_provenance_payload,
    make_experiment_request_payload,
    make_failed_candidate_result_payload,
    make_five_fold_and_pooled_payloads,
    make_metrics_payload,
    make_success_candidate_result_payload,
)


def test_valid_success_and_failed_candidate_results(
    success_result_payload, failed_result_payload
):
    succ = CandidateResult.model_validate(success_result_payload)
    assert succ.status == CandidateExecutionStatus.SUCCESS
    assert succ.has_usable_optimization_score is True
    assert succ.optimization_score == pytest.approx(0.785)
    assert succ.logical_identity == ("campaign-ckd-001", "exp-logreg-0001")
    assert succ.execution_identity == ("campaign-ckd-001", "exp-logreg-0001", 1)

    fail = CandidateResult.model_validate(failed_result_payload)
    assert fail.status == CandidateExecutionStatus.FAILED
    assert fail.has_usable_optimization_score is False
    assert fail.optimization_score is None


def test_success_missing_required_evidence_rejected(success_result_payload):
    for field in (
        "cv_metrics",
        "fold_metrics",
        "cv_summary",
        "artifact_manifest",
        "mlflow_run_id",
        "resolved_hyperparameters",
    ):
        bad = dict(success_result_payload)
        bad[field] = None
        with pytest.raises(ValidationError):
            CandidateResult.model_validate(bad)


def test_failed_result_with_fabricated_evidence_or_missing_error_rejected(
    failed_result_payload, success_result_payload
):
    missing_err = dict(failed_result_payload)
    missing_err["error_details"] = None
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(missing_err)

    for fab_field in (
        "cv_metrics",
        "fold_metrics",
        "cv_summary",
        "artifact_manifest",
    ):
        bad = dict(failed_result_payload)
        bad[fab_field] = success_result_payload[fab_field]
        with pytest.raises(ValidationError):
            CandidateResult.model_validate(bad)

    bad_val = dict(failed_result_payload)
    bad_val["validation_metrics"] = make_metrics_payload(scope="official_validation_holdout")
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(bad_val)


def test_fold_metrics_count_duplicate_and_aggregation_invariants(success_result_payload):
    # Missing fold (4 folds instead of 5)
    bad_4 = dict(success_result_payload)
    bad_4["fold_metrics"] = success_result_payload["fold_metrics"][:4]
    with pytest.raises(ValidationError, match="5 folds"):
        CandidateResult.model_validate(bad_4)

    # Duplicate fold index
    bad_dup = dict(success_result_payload)
    folds = list(success_result_payload["fold_metrics"])
    folds[4] = dict(folds[0])
    bad_dup["fold_metrics"] = folds
    with pytest.raises(ValidationError, match="unique fold indices"):
        CandidateResult.model_validate(bad_dup)

    # Pooled confusion matrix mismatch vs fold sum
    bad_cm = dict(success_result_payload)
    bad_cm["cv_metrics"] = make_metrics_payload(
        tn=100, fp=10, fn=10, tp=10, scope="development_cv_oof"
    )
    with pytest.raises(ValidationError, match="cv_metrics"):
        CandidateResult.model_validate(bad_cm)


def test_cv_summary_wrong_ddof_std_or_mean_rejected(success_result_payload):
    bad_std = dict(success_result_payload)
    bad_std["cv_summary"] = dict(success_result_payload["cv_summary"])
    bad_std["cv_summary"]["auroc_std"] = bad_std["cv_summary"]["auroc_std"] + 0.01
    with pytest.raises(ValidationError, match="auroc_std"):
        CandidateResult.model_validate(bad_std)

    bad_mean = dict(success_result_payload)
    bad_mean["cv_summary"] = dict(success_result_payload["cv_summary"])
    bad_mean["cv_summary"]["auroc_mean"] = bad_mean["cv_summary"]["auroc_mean"] + 0.01
    with pytest.raises(ValidationError, match="auroc_mean"):
        CandidateResult.model_validate(bad_mean)


def test_undefined_primary_auroc_never_becomes_numeric_score(success_result_payload):
    cms = [
        (50, 0, 0, 0),
        (50, 0, 0, 0),
        (50, 0, 0, 0),
        (50, 0, 0, 0),
        (50, 0, 0, 0),
    ]
    cv_metrics, fold_metrics, cv_summary = make_five_fold_and_pooled_payloads(
        fold_cms=cms,
        fold_aurocs=[None] * 5,
        fold_aps=[None] * 5,
        fold_briers=[0.02] * 5,
        pooled_auroc=None,
        pooled_ap=None,
        pooled_brier=0.02,
    )
    payload = dict(success_result_payload)
    payload["cv_metrics"] = cv_metrics
    payload["fold_metrics"] = fold_metrics
    payload["cv_summary"] = cv_summary

    res = CandidateResult.model_validate(payload)
    assert res.cv_metrics is not None
    assert res.cv_metrics.auroc is None
    assert res.has_usable_optimization_score is False
    assert res.optimization_score is None


def test_restricted_final_evaluation_scope_rejected_everywhere(success_result_payload):
    p_cv = dict(success_result_payload)
    p_cv["cv_metrics"] = make_metrics_payload(scope="restricted_final_evaluation")
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(p_cv)

    p_val = dict(success_result_payload)
    p_val["validation_metrics"] = make_metrics_payload(scope="restricted_final_evaluation")
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(p_val)


@pytest.mark.parametrize(
    "bad_context",
    [
        {"patient_id": "P-001"},
        {"landmark_id": "L-001"},
        {"raw_records": "data"},
        {"restricted_data": "secret"},
        {"password": "pw"},
        {"api_key": "xyz"},
        {"secret": "abc"},
        {"token": "tok"},
        {"traceback": "stack"},
        {"dataset_path": "C:\\private\\data.csv"},
        {"arbitrary_unlisted_key": "value"},
        {"expected_version": "C:\\Users\\admin\\secret.txt"},
        {"expected_version": "api_key=12345"},
        {"expected_count": 10**13},
    ],
)
def test_structured_error_allowlist_and_privacy_enforcement(bad_context):
    with pytest.raises(ValidationError):
        StructuredError.model_validate(
            {
                "error_code": "DATA_VALIDATION_FAILED",
                "stage": "data_validation",
                "message": "Safe summary message.",
                "retryable": False,
                "safe_context": bad_context,
            }
        )


@pytest.mark.parametrize(
    "bad_message",
    [
        "   ",
        "Traceback (most recent call last): boom",
        'File "ml/trainer.py", line 42, in train_candidate',
        "Failed with password=supersecret",
        "Cannot read C:\\secret\\restricted.csv",
        "Cannot open /etc/shadow",
    ],
)
def test_structured_error_message_safety_guards(bad_message):
    with pytest.raises(ValidationError):
        StructuredError.model_validate(
            {
                "error_code": "INTERNAL_ERROR",
                "stage": "training",
                "message": bad_message,
                "retryable": False,
                "safe_context": {},
            }
        )


def test_candidate_result_round_trip_and_boundary_revalidation(success_result_payload):
    res = CandidateResult.model_validate(success_result_payload)
    reloaded = CandidateResult.model_validate_json(res.model_dump_json())
    assert reloaded == res
    assert revalidate_candidate_result(res) == res

    bypassed = res.model_copy(update={"status": "FAILED"})
    with pytest.raises(ValidationError):
        revalidate_candidate_result(bypassed)


def test_invalid_candidate_status_and_restricted_fold_scope_rejected(
    success_result_payload,
):
    bad_status = dict(success_result_payload)
    bad_status["status"] = "PARTIAL"
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(bad_status)

    bad_fold = dict(success_result_payload)
    bad_fold["fold_metrics"] = [dict(f) for f in success_result_payload["fold_metrics"]]
    bad_fold["fold_metrics"][0]["metrics"] = make_metrics_payload(
        scope="restricted_final_evaluation",
        fold_index=None,
    )
    with pytest.raises(ValidationError):
        CandidateResult.model_validate(bad_fold)


def test_extra_fields_rejected_across_all_contract_models(
    request_payload, success_result_payload, provenance_payload
):
    cv_m = success_result_payload["cv_metrics"]
    samples = [
        (ExperimentRequest, request_payload),
        (ConfusionMatrix, cv_m["confusion_matrix"]),
        (CalibrationSummary, cv_m["calibration_summary"]),
        (MetricsReport, cv_m),
        (FoldMetrics, success_result_payload["fold_metrics"][0]),
        (CVSummary, success_result_payload["cv_summary"]),
        (TransformedFeatureMetadata, provenance_payload["transformed_feature_metadata"]),
        (ArtifactManifest, make_artifact_manifest_payload()),
        (ArtifactProvenance, provenance_payload),
        (StructuredError, make_failed_candidate_result_payload()["error_details"]),
        (CandidateResult, success_result_payload),
    ]
    for model_cls, payload in samples:
        bad = dict(payload)
        bad["unexpected_extra_field"] = "forbidden"
        with pytest.raises(ValidationError):
            model_cls.model_validate(bad)


def test_validation_metrics_calibration_mismatch_rejected(success_result_payload):
    val_m = make_metrics_payload(
        scope="official_validation_holdout",
        include_calibration=True,
    )
    val_m["calibration_summary"]["method"] = "isotonic"
    bad = dict(success_result_payload)
    bad["validation_metrics"] = val_m
    with pytest.raises(ValidationError, match="calibration_summary.method"):
        CandidateResult.model_validate(bad)

    # Also caught during boundary revalidation on tampered instances
    valid_val_m = make_metrics_payload(
        scope="official_validation_holdout",
        include_calibration=True,
    )
    ok_res = CandidateResult.model_validate(
        {**success_result_payload, "validation_metrics": valid_val_m}
    )
    tampered_val = ok_res.validation_metrics.model_copy(
        update={
            "calibration_summary": ok_res.validation_metrics.calibration_summary.model_copy(
                update={"method": "sigmoid"}
            )
        }
    )
    tampered_res = ok_res.model_copy(update={"validation_metrics": tampered_val})
    with pytest.raises(ValidationError, match="calibration_summary.method"):
        revalidate_candidate_result(tampered_res)


def test_fold_partition_sample_and_patient_consistency_enforced(success_result_payload):
    bad_sample_sum = dict(success_result_payload)
    bad_sample_sum["fold_metrics"] = [
        dict(f) for f in success_result_payload["fold_metrics"]
    ]
    bad_sample_sum["fold_metrics"][0]["train_sample_count"] = 200
    with pytest.raises(ValidationError, match="train_sample_count \\+ eval_sample_count"):
        CandidateResult.model_validate(bad_sample_sum)

    bad_patient_sum = dict(success_result_payload)
    bad_patient_sum["fold_metrics"] = [
        dict(f) for f in success_result_payload["fold_metrics"]
    ]
    bad_patient_sum["fold_metrics"][1]["train_patient_count"] = 199
    with pytest.raises(ValidationError, match="Total reported patient count"):
        CandidateResult.model_validate(bad_patient_sum)


@pytest.mark.parametrize("n_jobs_val", [2, 8, 16, 32])
def test_resolved_n_jobs_up_to_32_and_runtime_pinned_keys_accepted(n_jobs_val):
    res = CandidateResult.model_validate(
        make_success_candidate_result_payload(
            model_type="xgboost",
            hyperparameters={"n_estimators": 100},
            resolved_hyperparameters={
                "n_estimators": 100,
                "random_state": 42,
                "tree_method": "hist",
                "eval_metric": "logloss",
                "n_jobs": n_jobs_val,
            },
        )
    )
    assert res.resolved_hyperparameters["n_jobs"] == n_jobs_val

    prov = ArtifactProvenance.model_validate(
        make_artifact_provenance_payload(
            model_type="xgboost",
            requested_hyperparameters={"n_estimators": 100},
            resolved_hyperparameters={
                "n_estimators": 100,
                "random_state": 42,
                "tree_method": "hist",
                "eval_metric": "logloss",
                "n_jobs": n_jobs_val,
            },
        )
    )
    assert prov.resolved_hyperparameters["n_jobs"] == n_jobs_val


@pytest.mark.parametrize(
    "bad_msg",
    [
        "Failed opening \\\\fileserver\\restricted\\eval.csv",
        "Failed opening //fileserver/restricted/eval.csv",
        "Auth failed with password: synthetic_pw",
        "Key leak api_key: synthetic_key",
        "Row error patient_id=SYNTH_P001",
        "Row error landmark_id: SYNTH_L001",
        "Cannot access /root/.ssh/id_rsa",
        "Cannot access /mnt/restricted/eval.csv",
    ],
)
def test_structured_error_rejects_unc_colon_secrets_and_embedded_ids(bad_msg):
    with pytest.raises(ValidationError):
        StructuredError.model_validate(
            {
                "error_code": "DATA_VALIDATION_FAILED",
                "stage": "data_validation",
                "message": bad_msg,
                "retryable": False,
                "safe_context": {},
            }
        )


@pytest.mark.parametrize(
    "bad_context",
    [
        {"attempt": "1"},
        {"attempt": True},
        {"fingerprint_matched": "false"},
        {"fingerprint_matched": 0},
        {"duration_seconds": True},
        {"duration_seconds": -0.5},
        {"column_name": 123},
        {"column_name": "patient_id=SYNTH_P999"},
    ],
)
def test_structured_error_per_key_scalar_types_enforced(bad_context):
    with pytest.raises(ValidationError):
        StructuredError.model_validate(
            {
                "error_code": "DATA_VALIDATION_FAILED",
                "stage": "data_validation",
                "message": "Safe summary message.",
                "retryable": False,
                "safe_context": bad_context,
            }
        )
