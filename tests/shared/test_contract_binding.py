"""Tests for cross-contract identity, hyperparameter, and runtime binding."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from shared.constants import (
    EVALUATION_PROTOCOL_VERSION,
    TRAINING_PROTOCOL_VERSION,
)
from shared.schemas import (
    ArtifactProvenance,
    CandidateResult,
    ExperimentRequest,
    validate_complete_candidate_lineage,
    validate_production_candidate_acceptance,
    validate_request_result_binding,
)
from tests.shared.conftest import (
    make_artifact_provenance_payload,
    make_experiment_request_payload,
    make_failed_candidate_result_payload,
    make_metrics_payload,
    make_success_candidate_result_payload,
)


@dataclass(frozen=True)
class _MockRuntimePolicy:
    allow_validation_holdout_scoring: bool = False
    max_allowed_n_jobs: int = 8
    supported_evaluation_protocol_versions: tuple[str, ...] = (
        EVALUATION_PROTOCOL_VERSION,
    )
    supported_training_protocol_versions: tuple[str, ...] = (
        TRAINING_PROTOCOL_VERSION,
    )


def test_valid_full_contract_binding(
    request_payload, success_result_payload, provenance_payload
):
    req = ExperimentRequest.model_validate(request_payload)
    res = CandidateResult.model_validate(success_result_payload)
    prov = ArtifactProvenance.model_validate(provenance_payload)
    validate_request_result_binding(
        req,
        res,
        provenance=prov,
        runtime_context=_MockRuntimePolicy(),
    )


def test_valid_failed_result_binding(request_payload, failed_result_payload):
    req = ExperimentRequest.model_validate(request_payload)
    fail = CandidateResult.model_validate(failed_result_payload)
    validate_request_result_binding(req, fail)


@pytest.mark.parametrize(
    "field,mismatch_val",
    [
        ("campaign_id", "campaign-other-999"),
        ("run_id", "run-other-999"),
        ("experiment_id", "exp-other-999"),
        ("attempt", 2),
        ("split_manifest_id", "f" * 64),
        ("dataset_fingerprint", "f" * 64),
        ("optuna_trial_number", 99),
        ("parent_mlflow_run_id", "other_parent_run"),
    ],
)
def test_cross_identity_mismatches_rejected_for_success_and_failed(field, mismatch_val):
    req = ExperimentRequest.model_validate(make_experiment_request_payload())

    # On FAILED result
    fail_payload = make_failed_candidate_result_payload()
    fail_payload[field] = mismatch_val
    fail = CandidateResult.model_validate(fail_payload)
    with pytest.raises(ValueError, match=field):
        validate_request_result_binding(req, fail)

    # On SUCCESS result (updating manifest when manifest shares the field)
    succ_payload = make_success_candidate_result_payload()
    succ_payload[field] = mismatch_val
    if field in succ_payload["artifact_manifest"]:
        succ_payload["artifact_manifest"][field] = mismatch_val
        c_id = succ_payload["campaign_id"]
        e_id = succ_payload["experiment_id"]
        att = succ_payload["attempt"]
        succ_payload["artifact_manifest"]["artifact_uri"] = (
            f"{c_id}/{e_id}/attempt_{att:03d}/pipeline.joblib"
        )
        succ_payload["artifact_manifest"]["manifest_uri"] = (
            f"{c_id}/{e_id}/attempt_{att:03d}/manifest.json"
        )
        succ_payload["artifact_manifest"]["provenance_uri"] = (
            f"{c_id}/{e_id}/attempt_{att:03d}/provenance.json"
        )
    succ = CandidateResult.model_validate(succ_payload)
    with pytest.raises(ValueError, match=field):
        validate_request_result_binding(req, succ)


def test_type_aware_hyperparameter_equality_prevents_bool_int_and_int_float_aliasing():
    req = ExperimentRequest.model_validate(
        make_experiment_request_payload(
            model_type="random_forest",
            hyperparameters={"max_depth": 1},
        )
    )
    # Force a type-aliased resolved value (True == 1 in Python) via model_construct
    res = CandidateResult.model_validate(
        make_success_candidate_result_payload(
            model_type="random_forest",
            hyperparameters={"max_depth": 1},
            resolved_hyperparameters={"max_depth": 1, "n_jobs": 2},
        )
    )
    bad_res = res.model_copy(
        update={"resolved_hyperparameters": {"max_depth": True, "n_jobs": 2}}
    )
    with pytest.raises(ValidationError):
        validate_request_result_binding(req, bad_res)

    # Also test int vs float aliasing (C=1 vs C=1.0)
    req_int_c = ExperimentRequest.model_validate(
        make_experiment_request_payload(hyperparameters={"C": 1, "penalty": "l2"})
    )
    res_float_c = CandidateResult.model_validate(
        make_success_candidate_result_payload(
            hyperparameters={"C": 1.0, "penalty": "l2"},
            resolved_hyperparameters={
                "C": 1.0,
                "penalty": "l2",
                "solver": "liblinear",
                "max_iter": 2000,
            },
        )
    )
    with pytest.raises(ValueError, match="hyperparameters"):
        validate_request_result_binding(req_int_c, res_float_c)


def test_runtime_holdout_scoring_and_n_jobs_ceiling_enforced():
    req = ExperimentRequest.model_validate(
        make_experiment_request_payload(
            model_type="random_forest",
            hyperparameters={"n_estimators": 100},
        )
    )
    res_holdout = CandidateResult.model_validate(
        make_success_candidate_result_payload(
            model_type="random_forest",
            hyperparameters={"n_estimators": 100},
            resolved_hyperparameters={"n_estimators": 100, "n_jobs": 4},
            validation_metrics=make_metrics_payload(scope="official_validation_holdout"),
        )
    )
    # Disabled by default
    with pytest.raises(ValueError, match="holdout"):
        validate_request_result_binding(req, res_holdout)

    # Allowed only when trusted runtime explicitly authorizes it
    validate_request_result_binding(
        req,
        res_holdout,
        runtime_context=_MockRuntimePolicy(allow_validation_holdout_scoring=True),
    )

    # Runtime n_jobs ceiling enforced on resolved_hyperparameters
    with pytest.raises(ValueError, match="above maximum"):
        validate_request_result_binding(
            req,
            res_holdout,
            runtime_context=_MockRuntimePolicy(
                allow_validation_holdout_scoring=True,
                max_allowed_n_jobs=2,
            ),
        )


def test_provenance_random_seed_and_hyperparameter_mismatch_rejected():
    req = ExperimentRequest.model_validate(make_experiment_request_payload())
    res = CandidateResult.model_validate(make_success_candidate_result_payload())
    prov = ArtifactProvenance.model_validate(make_artifact_provenance_payload())

    bad_prov = prov.model_copy(update={"random_seed": 99})
    with pytest.raises(ValidationError):
        validate_request_result_binding(req, res, provenance=bad_prov)

    bad_prov_hp = ArtifactProvenance.model_validate(
        make_artifact_provenance_payload(
            resolved_hyperparameters={
                "C": 1.0,
                "penalty": "l2",
                "solver": "lbfgs",
                "max_iter": 1000,
            }
        )
    )
    with pytest.raises(ValueError, match="resolved_hyperparameters"):
        validate_request_result_binding(req, res, provenance=bad_prov_hp)


def test_binding_rejects_bypassed_mutated_request_instance():
    req = ExperimentRequest.model_validate(make_experiment_request_payload())
    res = CandidateResult.model_validate(make_success_candidate_result_payload())

    mutated_req = req.model_copy(update={"hyperparameters": {"n_jobs": 2}})
    with pytest.raises(ValidationError):
        validate_request_result_binding(mutated_req, res)


def test_docs_synthetic_examples_validate_and_bind():
    examples_dir = Path(__file__).resolve().parents[2] / "docs" / "shared" / "examples"
    req = ExperimentRequest.model_validate_json(
        (examples_dir / "experiment_request.json").read_text(encoding="utf-8")
    )
    prov_text = (examples_dir / "artifact_provenance.json").read_text(encoding="utf-8")
    prov = ArtifactProvenance.model_validate_json(prov_text)
    succ = CandidateResult.model_validate_json(
        (examples_dir / "candidate_success.json").read_text(encoding="utf-8")
    )
    fail = CandidateResult.model_validate_json(
        (examples_dir / "candidate_failure.json").read_text(encoding="utf-8")
    )
    assert succ.artifact_manifest is not None
    assert (
        hashlib.sha256(prov_text.strip().encode("utf-8")).hexdigest()
        == succ.artifact_manifest.provenance_sha256
    )
    assert fail.status.value == "FAILED"
    validate_request_result_binding(req, succ, provenance=prov)
    validate_complete_candidate_lineage(req, succ, provenance=prov)
    validate_production_candidate_acceptance(
        req,
        succ,
        provenance=prov,
        trusted_n_jobs=2,
        trusted_development_patient_count=250,
    )


@pytest.mark.parametrize(
    "ceiling,valid_jobs,bad_jobs",
    [
        (2, 2, 3),
        (8, 8, 9),
        (16, 16, 17),
        (32, 32, 33),
    ],
)
def test_runtime_n_jobs_ceilings_and_violations(ceiling, valid_jobs, bad_jobs):
    req = ExperimentRequest.model_validate(
        make_experiment_request_payload(
            model_type="random_forest",
            hyperparameters={"n_estimators": 100},
        )
    )
    prov_ok = ArtifactProvenance.model_validate(
        make_artifact_provenance_payload(
            model_type="random_forest",
            requested_hyperparameters={"n_estimators": 100},
            resolved_hyperparameters={"n_estimators": 100, "n_jobs": valid_jobs},
        )
    )
    res_ok = CandidateResult.model_validate(
        make_success_candidate_result_payload(
            model_type="random_forest",
            hyperparameters={"n_estimators": 100},
            resolved_hyperparameters={"n_estimators": 100, "n_jobs": valid_jobs},
        )
    )
    validate_complete_candidate_lineage(
        req,
        res_ok,
        provenance=prov_ok,
        runtime_context=_MockRuntimePolicy(max_allowed_n_jobs=ceiling),
    )

    if bad_jobs <= 32:
        res_bad = CandidateResult.model_validate(
            make_success_candidate_result_payload(
                model_type="random_forest",
                hyperparameters={"n_estimators": 100},
                resolved_hyperparameters={"n_estimators": 100, "n_jobs": bad_jobs},
            )
        )
        with pytest.raises(ValueError, match="above maximum"):
            validate_request_result_binding(
                req,
                res_bad,
                runtime_context=_MockRuntimePolicy(max_allowed_n_jobs=ceiling),
            )
    else:
        with pytest.raises(ValidationError):
            CandidateResult.model_validate(
                make_success_candidate_result_payload(
                    model_type="random_forest",
                    hyperparameters={"n_estimators": 100},
                    resolved_hyperparameters={"n_estimators": 100, "n_jobs": bad_jobs},
                )
            )


def test_complete_lineage_requires_provenance_for_success_and_allows_none_for_failed(
    request_payload, success_result_payload, failed_result_payload, provenance_payload
):
    req = ExperimentRequest.model_validate(request_payload)
    succ = CandidateResult.model_validate(success_result_payload)
    fail = CandidateResult.model_validate(failed_result_payload)
    prov = ArtifactProvenance.model_validate(provenance_payload)

    # Partial binding permits provenance=None
    validate_request_result_binding(req, succ, provenance=None)

    # Complete lineage boundary refuses provenance=None for SUCCESS
    with pytest.raises(ValueError, match="Complete lineage verification"):
        validate_complete_candidate_lineage(req, succ, provenance=None)

    # Complete lineage succeeds when valid provenance is supplied
    validate_complete_candidate_lineage(req, succ, provenance=prov)

    # Legitimate FAILED result passes with provenance=None and rejects non-None provenance
    validate_complete_candidate_lineage(req, fail, provenance=None)
    with pytest.raises(ValueError, match="FAILED"):
        validate_complete_candidate_lineage(req, fail, provenance=prov)


def test_resolved_random_state_bound_to_request_random_seed():
    req = ExperimentRequest.model_validate(
        make_experiment_request_payload(
            model_type="xgboost",
            hyperparameters={"n_estimators": 100},
        )
    )
    res_bad_seed = CandidateResult.model_validate(
        make_success_candidate_result_payload(
            model_type="xgboost",
            hyperparameters={"n_estimators": 100},
            resolved_hyperparameters={
                "n_estimators": 100,
                "random_state": 99,
                "tree_method": "hist",
                "eval_metric": "logloss",
            },
        )
    )
    with pytest.raises(ValueError, match="random_state"):
        validate_request_result_binding(req, res_bad_seed)
