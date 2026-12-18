"""Phase 7 objective validation, Judge isolation, TPE progression, and bounded driver tests."""

from __future__ import annotations

from optuna.trial import TrialState
import pytest

from agent.controller import AgentController
from agent.mock_contracts import (
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.optimization.optimizer import MockOptimizationDriver
from agent.optimization.reconciliation import extract_valid_oof_auroc
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_models import TrialLifecycleState
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.persistent_controller import PersistentAgentController
from agent.planner import ExperimentPlanner
from agent.registry import CampaignRegistry
from agent.registry_models import CampaignState
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.schemas import CandidateResult


def _build_driver(tmp_path, cfg, *, cid="camp-opt-01", scenario=MockScenario.PASS, judge=None, name="opt"):
    reg_db = tmp_path / f"{name}_camp.sqlite3"
    study_db = tmp_path / f"{name}_study.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    reg.initialize_campaign(
        cfg,
        campaign_id=cid,
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg = OptunaTrialRegistry(reg)
    sm = OptunaStudyManager(cfg, study_db, treg)
    planner = ExperimentPlanner(cfg, reg)
    trainer = MockTrainer(scenario=scenario)
    ctrl = AgentController(cfg, trainer, judge=judge)
    pctrl = PersistentAgentController(cfg, reg, ctrl)
    driver = MockOptimizationDriver(
        config=cfg,
        campaign_registry=reg,
        trial_registry=treg,
        study_manager=sm,
        planner=planner,
        persistent_controller=pctrl,
        campaign_id=cid,
        run_id="run-01",
    )
    return reg_db, study_db, reg, treg, sm, driver


def test_objective_extraction_rejects_undefined_wrong_scope_and_validation_substitute():
    req = build_synthetic_experiment_request(model_type="logistic_regression")
    trainer_ok = MockTrainer(scenario=MockScenario.PASS)
    cand_ok = trainer_ok.train_candidate(req)
    ext_ok = extract_valid_oof_auroc(cand_ok, expected_request=req)
    assert ext_ok.valid is True
    assert ext_ok.terminal_optuna_state == "COMPLETE"
    assert ext_ok.objective_value == cand_ok.cv_metrics.auroc

    # Undefined AUROC must become FAIL without fabricated 0.0
    cand_undef = MockTrainer(scenario=MockScenario.UNDEFINED_AUROC).train_candidate(req)
    ext_undef = extract_valid_oof_auroc(cand_undef, expected_request=req)
    assert ext_undef.valid is False
    assert ext_undef.objective_value is None
    assert ext_undef.terminal_optuna_state == "FAIL"
    assert ext_undef.reason == "undefined_primary_auroc"

    # Candidate identity mismatch rejected
    other_req = req.model_copy(update={"experiment_id": "exp-different-01"})
    ext_mismatch = extract_valid_oof_auroc(cand_ok, expected_request=other_req)
    assert ext_mismatch.valid is False
    assert ext_mismatch.terminal_optuna_state == "FAIL"

    # Tampered scope or NaN / wrong AUROC fails cleanly
    payload_bad = cand_ok.model_dump(mode="json")
    payload_bad["validation_metrics"] = {
        **payload_bad["cv_metrics"],
        "evaluation_scope": "validation",
        "auroc": 0.9999,
    }
    payload_bad["cv_metrics"]["auroc"] = None
    payload_bad["cv_metrics"]["undefined_metric_reasons"]["auroc"] = "Simulated missing primary AUROC"
    tampered_cand = CandidateResult.model_construct(**payload_bad)
    ext_tampered = extract_valid_oof_auroc(tampered_cand, expected_request=req)
    assert ext_tampered.valid is False
    assert ext_tampered.objective_value is None
    assert ext_tampered.terminal_optuna_state == "FAIL"


def test_mock_judge_verdict_never_influences_optimization_trajectory(tmp_path, valid_agent_config):
    class _SpyJudge:
        def __init__(self, verdict_mode):
            self.calls = 0
            self._inner = MockJudge(scenario=verdict_mode)

        def evaluate_candidate(self, request):
            self.calls += 1
            return self._inner.evaluate_candidate(request)

    spy_pass = _SpyJudge(MockScenario.PASS)
    spy_fail = _SpyJudge(MockScenario.FAIL)

    _, _, _, treg_p, _, drv_p = _build_driver(
        tmp_path, valid_agent_config, cid="camp-iso-p", judge=spy_pass, name="p"
    )
    _, _, _, treg_f, _, drv_f = _build_driver(
        tmp_path, valid_agent_config, cid="camp-iso-f", judge=spy_fail, name="f"
    )

    sum_p = drv_p.run_bounded(max_steps=8)
    sum_f = drv_f.run_bounded(max_steps=8)

    assert spy_pass.calls == 0
    assert spy_fail.calls == 0
    assert sum_p.best_observed_auroc == sum_f.best_observed_auroc
    b_p = [(b.model_type, b.requested_hyperparameters, b.told_objective_value) for b in treg_p.list_trial_bindings("camp-iso-p")]
    b_f = [(b.model_type, b.requested_hyperparameters, b.told_objective_value) for b in treg_f.list_trial_bindings("camp-iso-f")]
    assert b_p == b_f


def test_bounded_optimization_startup_coverage_tpe_progression_and_closure(
    tmp_path, valid_agent_config
):
    _, _, reg, treg, sm, drv = _build_driver(
        tmp_path, valid_agent_config, cid="camp-tpe-01", name="tpe"
    )
    summary = drv.run_bounded(max_steps=20)
    assert summary.baseline_executed is True
    assert summary.optimization_closed is True
    assert summary.budget_snapshot.baseline_used == 1
    assert summary.budget_snapshot.optimized_used == 12
    assert summary.budget_snapshot.total_reservations_used == 13
    assert summary.trials_completed == 12

    bindings = treg.list_trial_bindings("camp-tpe-01")
    # First 3 trials are startup coverage across the 3 optimized families
    assert [b.model_type for b in bindings[:3]] == [
        "logistic_regression",
        "random_forest",
        "xgboost",
    ]
    assert all(b.proposal_source.value == "startup_coverage" for b in bindings[:3])
    # Subsequent trials transition to TPESampler (n_startup_trials=5 overall; trials 5+ use TPE model)
    assert all(b.proposal_source.value == "optuna_tpe" for b in bindings[3:])
    # Varying objective values (not flat trivial constant)
    distinct_objs = {round(float(b.told_objective_value), 6) for b in bindings if b.told_objective_value is not None}
    assert len(distinct_objs) >= 3

    # Additional step after closure rejects new proposals without calling ask()
    study, _ = sm.load_existing_study("camp-tpe-01")
    n_trials_before = len(study.get_trials(deepcopy=False))
    step_after = drv.run_step()
    assert step_after.status == "OPTIMIZATION_CLOSED"
    assert len(study.get_trials(deepcopy=False)) == n_trials_before


def test_duplicate_proposal_from_optuna_fails_trial_without_consuming_slot(
    tmp_path, valid_agent_config
):
    _, _, reg, treg, sm, drv = _build_driver(
        tmp_path, valid_agent_config, cid="camp-dup-opt", name="dup"
    )
    drv.run_step()  # baseline
    drv.run_step()  # trial 0 startup LR (C=1.0, penalty='l2', class_weight=None)

    # Enqueue identical startup LR config manually into Optuna study so ask() yields duplicate
    study, _ = sm.load_existing_study("camp-dup-opt")
    # Exhaust remaining 2 queued startup trials first so next enqueued fires immediately
    drv.run_step()  # startup RF (trial 1)
    drv.run_step()  # startup XGB (trial 2)

    study.enqueue_trial(
        {
            "model_type": "logistic_regression",
            "lr_C": 1.0,
            "lr_penalty": "l2",
            "lr_class_weight": None,
        }
    )
    dup_res = drv.run_step()
    assert dup_res.status == "DUPLICATE_REJECTED"
    assert dup_res.trainer_invocation_count == 0
    assert dup_res.optuna_trial_state == "FAIL"
    assert dup_res.budget_snapshot.optimized_used == 3
    assert dup_res.budget_snapshot.duplicate_proposals == 1

    b_dup = treg.get_binding_by_trial("camp-dup-opt", dup_res.optuna_trial_number)
    assert b_dup is not None
    assert b_dup.lifecycle_state == TrialLifecycleState.DUPLICATE_REJECTED
    assert b_dup.bound_experiment_id is None
    assert sm.get_trial(study, dup_res.optuna_trial_number).state == TrialState.FAIL


def test_undefined_auroc_candidate_tells_fail_without_fabricated_zero(tmp_path, valid_agent_config):
    _, _, _, treg, sm, drv = _build_driver(
        tmp_path, valid_agent_config, cid="camp-undef", scenario=MockScenario.UNDEFINED_AUROC, name="undef"
    )
    drv.run_step()  # baseline
    res = drv.run_step()  # trial 0 undefined AUROC
    assert res.status == "TRIAL_FAILED"
    assert res.objective_value is None
    assert res.optuna_trial_state == "FAIL"
    study, _ = sm.load_existing_study("camp-undef")
    t0 = sm.get_trial(study, 0)
    assert t0.state == TrialState.FAIL
    assert t0.value is None
    b0 = treg.get_binding_by_trial("camp-undef", 0)
    assert b0.told_optuna_state == "FAIL"
    assert b0.told_objective_value is None
