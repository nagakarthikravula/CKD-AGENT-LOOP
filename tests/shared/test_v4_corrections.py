"""Phase V4 targeted regression tests covering M1-V3-001 through M1-V3-004."""

from __future__ import annotations

from dataclasses import dataclass
import math

from pydantic import ValidationError
import pytest

from shared import (
    ArtifactManifest,
    ArtifactProvenance,
    CandidateResult,
    ExperimentRequest,
    StructuredError,
    validate_complete_candidate_lineage,
    validate_initial_agent_search_parameters,
    validate_production_candidate_acceptance,
    validate_request_result_binding,
)
from shared.constants import TRAINING_PROTOCOL_VERSION
from shared.hyperparameters import (
    INITIAL_AGENT_SEARCH_SPACE,
    validate_agent_hyperparameters,
    validate_model_hyperparameters,
)
from tests.shared.conftest import (
    SYNTHETIC_SHA256_A,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    make_artifact_manifest_payload,
    make_artifact_provenance_payload,
    make_experiment_request_payload,
    make_failed_candidate_result_payload,
    make_initial_active_request_hyperparameters,
    make_metrics_payload,
    make_production_resolved_hyperparameters,
    make_success_candidate_result_payload,
)


@dataclass(frozen=True)
class _RuntimeCtx:
    trusted_n_jobs: int = 2
    trusted_development_patient_count: int = 250
    allow_validation_holdout_scoring: bool = False


def _bundle(
    model_type: str = "logistic_regression",
    requested_hp: dict[str, object] | None = None,
    *,
    trusted_n_jobs: int = 2,
    attempt: int = 1,
    validation_metrics: dict[str, object] | None = None,
    split_manifest_id: str = SYNTHETIC_SPLIT_MANIFEST_SHA256,
) -> tuple[ExperimentRequest, CandidateResult, ArtifactProvenance]:
    req_hp = (
        make_initial_active_request_hyperparameters(model_type)
        if requested_hp is None
        else requested_hp
    )
    res_hp = make_production_resolved_hyperparameters(
        model_type,
        trusted_n_jobs=trusted_n_jobs,
        requested_hp=req_hp,
    )
    req_p = make_experiment_request_payload(
        attempt=attempt,
        model_type=model_type,
        hyperparameters=req_hp,
    )
    req_p["split_manifest_id"] = split_manifest_id
    req = ExperimentRequest.model_validate(req_p)

    res_p = make_success_candidate_result_payload(
        attempt=attempt,
        model_type=model_type,
        hyperparameters=req_hp,
        resolved_hyperparameters=res_hp,
        validation_metrics=validation_metrics,
    )
    res_p["split_manifest_id"] = split_manifest_id
    res_p["artifact_manifest"]["split_manifest_id"] = split_manifest_id
    res = CandidateResult.model_validate(res_p)

    prov_p = make_artifact_provenance_payload(
        attempt=attempt,
        model_type=model_type,
        requested_hyperparameters=req_hp,
        resolved_hyperparameters=res_hp,
    )
    prov_p["split_manifest_id"] = split_manifest_id
    prov = ArtifactProvenance.model_validate(prov_p)
    return req, res, prov


# ---------------------------------------------------------------------------
# M1-V3-001: Authoritative Trusted Runtime Consistency
# ---------------------------------------------------------------------------


def test_v4_m1_v3_001_conflicting_explicit_runtime_args_rejected():
    """Exact Member 1 reproduction: conflicting explicit overrides vs runtime_context fail."""

    req, res, prov = _bundle(trusted_n_jobs=2)
    ctx = _RuntimeCtx(trusted_n_jobs=2, trusted_development_patient_count=250)

    # Matching explicit args alongside matching runtime_context are accepted
    validate_production_candidate_acceptance(
        req,
        res,
        provenance=prov,
        trusted_n_jobs=2,
        trusted_development_patient_count=250,
        runtime_context=ctx,
        allow_validation_holdout_scoring=False,
    )

    # Contradictory trusted_n_jobs (8 vs 2)
    with pytest.raises(ValueError, match="Conflicting runtime policy"):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            trusted_n_jobs=8,
            trusted_development_patient_count=250,
            runtime_context=ctx,
        )

    # Contradictory patient count (250 vs 7000)
    with pytest.raises(ValueError, match="Conflicting runtime policy"):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
            runtime_context=_RuntimeCtx(
                trusted_n_jobs=2,
                trusted_development_patient_count=7000,
            ),
        )

    # Contradictory allow_validation_holdout_scoring (True vs False and False vs True)
    with pytest.raises(ValueError, match="Conflicting runtime policy"):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            runtime_context=ctx,
            allow_validation_holdout_scoring=True,
        )

    req_h, res_h, prov_h = _bundle(
        trusted_n_jobs=2,
        validation_metrics=make_metrics_payload(scope="official_validation_holdout"),
    )
    with pytest.raises(ValueError, match="Conflicting runtime policy"):
        validate_production_candidate_acceptance(
            req_h,
            res_h,
            provenance=prov_h,
            runtime_context=_RuntimeCtx(allow_validation_holdout_scoring=True),
            allow_validation_holdout_scoring=False,
        )


def test_v4_m1_v3_001_malformed_runtime_context_and_no_bool_coercion():
    req, res, prov = _bundle(trusted_n_jobs=2)

    class _MissingPatientCtx:
        trusted_n_jobs = 2

    with pytest.raises(ValueError, match="trusted_development_patient_count"):
        validate_production_candidate_acceptance(
            req, res, provenance=prov, runtime_context=_MissingPatientCtx()
        )

    class _BoolCoercionCtx:
        trusted_n_jobs = 2
        trusted_development_patient_count = 250
        allow_validation_holdout_scoring = "false"  # bool("false") would be True!

    with pytest.raises(ValueError, match="strict bool"):
        validate_production_candidate_acceptance(
            req, res, provenance=prov, runtime_context=_BoolCoercionCtx()
        )
    with pytest.raises(ValueError, match="strict bool"):
        validate_request_result_binding(req, res, runtime_context=_BoolCoercionCtx())

    for bad_jobs, bad_patients in ((True, 250), ("2", 250), (2, True), (2, "250")):
        class _BadTypesCtx:
            trusted_n_jobs = bad_jobs
            trusted_development_patient_count = bad_patients

        with pytest.raises(ValueError):
            validate_production_candidate_acceptance(
                req, res, provenance=prov, runtime_context=_BadTypesCtx()
            )

    with pytest.raises(ValueError, match="strict bool"):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
            allow_validation_holdout_scoring=1,  # type: ignore[arg-type]
        )


def test_v4_m1_v3_001_optional_runtime_identity_protocol_and_sample_bindings():
    req, res, prov = _bundle(trusted_n_jobs=2)

    class _FullCtx:
        trusted_n_jobs = 2
        trusted_development_patient_count = 250
        allow_validation_holdout_scoring = False
        dataset_version = "V2"
        dataset_fingerprint = SYNTHETIC_SHA256_A
        split_manifest_id = SYNTHETIC_SPLIT_MANIFEST_SHA256
        training_protocol_version = TRAINING_PROTOCOL_VERSION
        trusted_development_sample_count = 500

    validate_production_candidate_acceptance(req, res, provenance=prov, runtime_context=_FullCtx())

    class _BadSplitCtx(_FullCtx):
        split_manifest_id = "e" * 64

    with pytest.raises(ValueError, match="split_manifest_id"):
        validate_production_candidate_acceptance(req, res, provenance=prov, runtime_context=_BadSplitCtx())

    class _BadSampleCtx(_FullCtx):
        trusted_development_sample_count = 999

    with pytest.raises(ValueError, match="sample_count"):
        validate_production_candidate_acceptance(req, res, provenance=prov, runtime_context=_BadSampleCtx())


# ---------------------------------------------------------------------------
# M1-V3-002: Initial Campaign Attempt Policy Cannot Be Relaxed
# ---------------------------------------------------------------------------


def test_v4_m1_v3_002_active_attempt_policy_cannot_be_relaxed():
    for ok_attempt in (1, 2):
        req, res, prov = _bundle(attempt=ok_attempt)
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )

    req_3, res_3, prov_3 = _bundle(attempt=3)
    # General schema + general lineage still support up to 10_000
    validate_complete_candidate_lineage(req_3, res_3, provenance=prov_3)

    # Attempt 3 rejected at production acceptance even if caller tries max_active_attempt=3
    with pytest.raises(ValueError, match="active campaign limit"):
        validate_production_candidate_acceptance(
            req_3,
            res_3,
            provenance=prov_3,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )
    with pytest.raises(ValueError, match="cannot relax"):
        validate_production_candidate_acceptance(
            req_3,
            res_3,
            provenance=prov_3,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
            max_active_attempt=3,
        )

    # Invalid policy arg types rejected
    req_1, res_1, prov_1 = _bundle(attempt=1)
    for bad_policy in (True, "2", 2.0, 0, -1, 10**100):
        with pytest.raises(ValueError):
            validate_production_candidate_acceptance(
                req_1,
                res_1,
                provenance=prov_1,
                trusted_n_jobs=2,
                trusted_development_patient_count=250,
                max_active_attempt=bad_policy,  # type: ignore[arg-type]
            )


# ---------------------------------------------------------------------------
# M1-V3-003: Active Search-Domain Enforcement
# ---------------------------------------------------------------------------


def test_v4_m1_v3_003_member1_rf_n_estimators_1000_reproduction():
    """Exact Member 1 case: RF n_estimators=1000 valid generally, rejected in initial campaign."""

    wide_rf = {
        "n_estimators": 1000,
        "max_depth": 8,
        "min_samples_split": 4,
        "min_samples_leaf": 2,
        "max_features": "sqrt",
        "class_weight": None,
    }
    assert validate_model_hyperparameters("random_forest", wide_rf)["n_estimators"] == 1000
    assert validate_agent_hyperparameters("random_forest", wide_rf)["n_estimators"] == 1000

    with pytest.raises(ValueError):
        validate_initial_agent_search_parameters("random_forest", wide_rf)

    req, res, prov = _bundle("random_forest", wide_rf)
    validate_complete_candidate_lineage(req, res, provenance=prov)
    with pytest.raises(ValueError):
        validate_production_candidate_acceptance(
            req,
            res,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )


def test_v4_m1_v3_003_active_search_validator_complete_partial_and_log_metadata():
    for model_type in ("dummy_prior", "logistic_regression", "random_forest", "xgboost"):
        hp = make_initial_active_request_hyperparameters(model_type)
        original_copy = dict(hp)
        assert validate_initial_agent_search_parameters(model_type, hp) == hp
        assert hp == original_copy

    # Incomplete proposals rejected when require_complete=True, permitted when False
    with pytest.raises(ValueError, match="Incomplete"):
        validate_initial_agent_search_parameters(
            "logistic_regression",
            {"C": 1.0, "penalty": "l2"},
            require_complete=True,
        )
    assert (
        validate_initial_agent_search_parameters(
            "logistic_regression",
            {"C": 1.0, "penalty": "l2"},
            require_complete=False,
        )["C"]
        == 1.0
    )

    # Logarithmic metadata preserved for C, learning_rate, and reg_lambda
    assert INITIAL_AGENT_SEARCH_SPACE["logistic_regression"]["C"]["log"] is True
    assert INITIAL_AGENT_SEARCH_SPACE["xgboost"]["learning_rate"]["log"] is True
    assert INITIAL_AGENT_SEARCH_SPACE["xgboost"]["reg_lambda"]["log"] is True

    # Reject wrong steps, bounds, fixed params, coercions, nonfinite
    for model_type, bad_hp in (
        ("unknown_model", {}),
        ("dummy_prior", {"strategy": "stratified"}),
        ("logistic_regression", {"C": 11.0, "penalty": "l2", "class_weight": None}),
        ("logistic_regression", {"C": 0.005, "penalty": "l2", "class_weight": None}),
        ("logistic_regression", {"C": True, "penalty": "l2", "class_weight": None}),
        ("logistic_regression", {"C": "1.0", "penalty": "l2", "class_weight": None}),
        ("logistic_regression", {"C": math.nan, "penalty": "l2", "class_weight": None}),
        ("logistic_regression", {"C": 1.0, "penalty": "elasticnet", "class_weight": None}),
        ("random_forest", {**make_initial_active_request_hyperparameters("random_forest"), "n_estimators": 125}),
        ("random_forest", {**make_initial_active_request_hyperparameters("random_forest"), "max_depth": 6}),
        ("random_forest", {**make_initial_active_request_hyperparameters("random_forest"), "min_samples_split": 13}),
        ("random_forest", {**make_initial_active_request_hyperparameters("random_forest"), "min_samples_leaf": 6}),
        ("random_forest", {**make_initial_active_request_hyperparameters("random_forest"), "max_features": "log2"}),
        ("random_forest", {**make_initial_active_request_hyperparameters("random_forest"), "bootstrap": True}),
        ("xgboost", {**make_initial_active_request_hyperparameters("xgboost"), "n_estimators": 175}),
        ("xgboost", {**make_initial_active_request_hyperparameters("xgboost"), "max_depth": 6}),
        ("xgboost", {**make_initial_active_request_hyperparameters("xgboost"), "learning_rate": 0.25}),
        ("xgboost", {**make_initial_active_request_hyperparameters("xgboost"), "subsample": 0.65}),
        ("xgboost", {**make_initial_active_request_hyperparameters("xgboost"), "colsample_bytree": 0.69}),
        ("xgboost", {**make_initial_active_request_hyperparameters("xgboost"), "min_child_weight": 6}),
        ("xgboost", {**make_initial_active_request_hyperparameters("xgboost"), "reg_lambda": 5.5}),
        ("xgboost", {**make_initial_active_request_hyperparameters("xgboost"), "scale_pos_weight": 4}),
        ("xgboost", {**make_initial_active_request_hyperparameters("xgboost"), "gamma": 0}),
    ):
        with pytest.raises(ValueError):
            validate_initial_agent_search_parameters(model_type, bad_hp, require_complete=True)


# ---------------------------------------------------------------------------
# M1-V3-004: Canonical split_manifest_id SHA-256 Validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_split_digest",
    [
        "split-sgkf5-v2-seed42",
        "a" * 63,
        "a" * 65,
        "A" * 64,
        "g" * 64,
        "a" * 64 + "\n",
        None,
    ],
)
def test_v4_m1_v3_004_split_manifest_id_sha256_enforced_across_all_contracts(bad_split_digest):
    for factory in (
        make_experiment_request_payload,
        make_artifact_provenance_payload,
        make_artifact_manifest_payload,
        make_failed_candidate_result_payload,
        make_success_candidate_result_payload,
    ):
        payload = factory()
        payload["split_manifest_id"] = bad_split_digest
        model_cls = {
            make_experiment_request_payload: ExperimentRequest,
            make_artifact_provenance_payload: ArtifactProvenance,
            make_artifact_manifest_payload: ArtifactManifest,
            make_failed_candidate_result_payload: CandidateResult,
            make_success_candidate_result_payload: CandidateResult,
        }[factory]
        with pytest.raises(ValidationError):
            model_cls.model_validate(payload)

    if bad_split_digest is not None:
        with pytest.raises(ValidationError):
            StructuredError.model_validate(
                {
                    "error_code": "DATA_VALIDATION_FAILED",
                    "stage": "data_validation",
                    "message": "Invalid split digest test.",
                    "retryable": False,
                    "safe_context": {"split_manifest_id": bad_split_digest},
                }
            )


def test_v4_m1_v3_004_split_manifest_mismatch_and_tamper_revalidation():
    req, res, prov = _bundle(split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256)
    other_digest = "e" * 64

    bad_res = res.model_copy(update={"split_manifest_id": other_digest})
    with pytest.raises(ValueError, match="split_manifest_id"):
        validate_production_candidate_acceptance(
            req,
            bad_res,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )

    tampered_req = req.model_copy(update={"split_manifest_id": "split-sgkf5-v2-seed42"})
    with pytest.raises(ValidationError):
        validate_production_candidate_acceptance(
            tampered_req,
            res,
            provenance=prov,
            trusted_n_jobs=2,
            trusted_development_patient_count=250,
        )
