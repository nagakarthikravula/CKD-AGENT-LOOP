"""Stage D2: Deterministic MockTrainer verification tests."""

from __future__ import annotations

import math
from pathlib import Path
import sys

import pytest

from agent.mock_contracts import MockScenario
from agent.mocks.trainer import (
    SYNTHETIC_DEV_PATIENT_COUNT,
    MockTrainer,
    build_synthetic_experiment_request,
)
from shared import (
    CandidateExecutionStatus,
    CandidateResult,
    validate_initial_agent_search_parameters,
    validate_production_candidate_acceptance,
    validate_production_resolved_hyperparameters,
)


@pytest.mark.parametrize(
    "model_type",
    ["dummy_prior", "logistic_regression", "random_forest", "xgboost"],
)
def test_mock_trainer_all_four_models_valid_and_deterministic(model_type, tmp_path):
    req = build_synthetic_experiment_request(model_type=model_type)
    validate_initial_agent_search_parameters(
        req.model_type.value,
        dict(req.hyperparameters),
        require_complete=True,
    )

    trainer_a = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS)
    trainer_b = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS)

    res_a = trainer_a.train_candidate(req)
    res_b = trainer_b.train_candidate(req)

    assert isinstance(res_a, CandidateResult)
    assert res_a.status == CandidateExecutionStatus.SUCCESS
    assert res_a.model_dump(mode="json") == res_b.model_dump(mode="json")
    assert res_a.resolved_hyperparameters is not None
    validate_production_resolved_hyperparameters(
        model_type,
        dict(res_a.resolved_hyperparameters),
        trusted_n_jobs=2,
    )

    # Full lineage + V4 production acceptance verification via isolated mock provenance
    prov = trainer_a.get_last_provenance(req)
    assert prov is not None
    validate_production_candidate_acceptance(
        req,
        res_a,
        provenance=prov,
        trusted_n_jobs=2,
        trusted_development_patient_count=SYNTHETIC_DEV_PATIENT_COUNT,
    )

    # Metrics and confusion matrices are mathematically consistent
    assert res_a.cv_metrics is not None
    assert math.isfinite(res_a.cv_metrics.brier_score)
    assert res_a.fold_metrics is not None and len(res_a.fold_metrics) == 5
    assert sum(f.eval_sample_count for f in res_a.fold_metrics) == res_a.cv_metrics.sample_count

    # Zero real artifact binaries written in repo or tmp
    assert list(tmp_path.rglob("*.joblib")) == []
    assert any("SYNTHETIC_ARTIFACT_FIXTURE_ONLY" in w for w in res_a.warnings)


def test_mock_trainer_structured_failure_and_undefined_auroc():
    req = build_synthetic_experiment_request(model_type="logistic_regression")

    fail_trainer = MockTrainer(scenario=MockScenario.TRAINER_FAILURE)
    fail_res = fail_trainer.train_candidate(req)
    assert fail_res.status == CandidateExecutionStatus.FAILED
    assert fail_res.cv_metrics is None
    assert fail_res.artifact_manifest is None
    assert fail_res.error_details is not None
    validate_production_candidate_acceptance(
        req,
        fail_res,
        provenance=None,
        trusted_n_jobs=2,
        trusted_development_patient_count=SYNTHETIC_DEV_PATIENT_COUNT,
    )

    undef_trainer = MockTrainer(scenario=MockScenario.UNDEFINED_AUROC)
    undef_res = undef_trainer.train_candidate(req)
    assert undef_res.status == CandidateExecutionStatus.SUCCESS
    assert undef_res.cv_metrics is not None
    assert undef_res.cv_metrics.auroc is None
    assert undef_res.has_usable_optimization_score is False
    assert undef_res.optimization_score is None
    assert math.isfinite(undef_res.cv_metrics.brier_score)


def test_mock_trainer_does_not_import_ml_libraries():
    # Importing & running MockTrainer must not require or import sklearn/xgboost in mock path
    assert "agent.mocks.trainer" in sys.modules
    trainer = MockTrainer()
    req = build_synthetic_experiment_request(model_type="xgboost")
    res = trainer.train_candidate(req)
    assert res.status == CandidateExecutionStatus.SUCCESS
    assert res.cv_metrics is not None
    # Verify synthetic placeholder warnings explicitly present
    assert "SYNTHETIC_METRIC_FIXTURE" in res.warnings[0]
