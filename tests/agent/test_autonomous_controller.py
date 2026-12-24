"""Phase 9 autonomous campaign controller, lifecycle, isolation, and handover verification tests."""

from __future__ import annotations

from pathlib import Path
import optuna
import pytest

from agent.config import ExecutionMode
from agent.errors import (
    BudgetExhaustedError,
    IntegrityIncidentError,
    PersistenceError,
    ProductionModeUnsupportedError,
)
from agent.feedback import FeedbackInput, FeedbackSource
from agent.mock_contracts import (
    MockJudgeFeedback,
    MockJudgeVerdict,
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    SyntheticRuntimeFacts,
)
from agent.mocks.trainer import MockTrainer
from agent.orchestration import (
    AutonomousCampaignController,
    AutonomousLifecycleState,
    validate_lifecycle_transition,
)
from agent.registry import CampaignRegistry
from agent.registry_models import ExperimentCategory, LogicalExperimentState
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.schemas import CandidateExecutionStatus, ErrorCode, ErrorStage, StructuredError


class _CountingMockJudge:
    def __init__(self) -> None:
        self.calls = 0

    def evaluate_candidate(self, request):
        self.calls += 1
        raise AssertionError("Empirical MockJudge must NEVER be called during Phase 9 optimization!")


class _FirstFailThenPassTrainer(MockTrainer):
    """Fails once on first attempt (either transient or permanent), then delegates to PASS."""

    def __init__(self, *, transient: bool = True) -> None:
        super().__init__(trusted_n_jobs=2, scenario=MockScenario.PASS)
        self.transient = transient
        self.calls = 0

    def train_candidate(self, request):
        self.calls += 1
        if self.calls == 1 and request.attempt == 1:
            t = MockTrainer(
                trusted_n_jobs=2,
                scenario=(
                    MockScenario.TRANSIENT_TRAINING_FAILURE
                    if self.transient
                    else MockScenario.TRAINER_FAILURE
                ),
            )
            return t.train_candidate(request)
        return super().train_candidate(request)


class _DuplicateProposingTrainer(MockTrainer):
    """Wrapper unused; duplicate loop tested directly via Optuna or controller."""


def _make_controller(
    tmp_path: Path,
    cfg,
    *,
    cid: str = "camp-p9-001",
    run_id: str = "run-p9-001",
    trainer: MockTrainer | None = None,
    judge=None,
) -> AutonomousCampaignController:
    backend = SqliteCampaignRegistry(tmp_path / "registry.sqlite3")
    reg = CampaignRegistry(backend)
    tr = trainer or MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS)
    facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
    return AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=tr,
        judge=judge,
        provenance_provider=tr if isinstance(tr, MockTrainer) else None,
        runtime_facts=facts,
        optuna_storage_path=tmp_path / "optuna.sqlite3",
        campaign_id=cid,
        run_id=run_id,
    )


def test_phase9_production_mode_always_fails_closed(tmp_path: Path, valid_agent_config) -> None:
    prod_cfg = valid_agent_config.model_copy(
        update={
            "project": valid_agent_config.project.model_copy(
                update={"execution_mode": ExecutionMode.PRODUCTION}
            )
        }
    )
    with pytest.raises(ProductionModeUnsupportedError):
        _make_controller(tmp_path, prod_cfg)


def test_phase9_full_bounded_autonomous_run_closure_and_verified_handover(
    tmp_path: Path, valid_agent_config
) -> None:
    judge = _CountingMockJudge()
    ctrl = _make_controller(tmp_path, valid_agent_config, cid="camp-p9-full", judge=judge)
    try:
        res = ctrl.run_campaign(max_steps=30)
        assert res.final_lifecycle_state == AutonomousLifecycleState.OPTIMIZATION_CLOSED
        assert res.closure_record is not None
        assert res.summary.optimization_closed is True
        assert res.summary.baseline_status == "SUCCEEDED"
        assert res.summary.budget_snapshot.baseline_used == 1
        assert res.summary.budget_snapshot.optimized_used == 12
        assert res.summary.budget_snapshot.total_reservations_used == 13
        assert res.summary.handover_ready is True
        assert res.summary.best_observed_oof_auroc is not None
        assert judge.calls == 0

        # Closed optimization cannot reopen and running another step is a blocked no-op
        after = ctrl.run_step()
        assert after.step_executed is False
        assert after.lifecycle_state == AutonomousLifecycleState.OPTIMIZATION_CLOSED
        with pytest.raises(IntegrityIncidentError, match="Forbidden autonomous lifecycle transition"):
            validate_lifecycle_transition(
                AutonomousLifecycleState.OPTIMIZATION_CLOSED,
                AutonomousLifecycleState.OPTIMIZING,
            )

        # Build verified handover package
        pkg = ctrl.build_development_handover()
        assert pkg.campaign_id == "camp-p9-full"
        assert pkg.production_approved is False
        assert pkg.champion_frozen is False
        assert pkg.official_validation_performed is False
        assert pkg.final_evaluation_authorized is False
        assert pkg.final_evaluation_performed is False
        assert pkg.verified_unresolved_attempts == 0
        assert pkg.verified_pending_tells == 0
        assert pkg.verified_blocked_integrity is False
        assert pkg.baseline_summary.category == ExperimentCategory.BASELINE
        assert pkg.baseline_summary.logical_state == LogicalExperimentState.SUCCEEDED
        assert len(pkg.succeeded_optimized_candidates) == res.closure_record.succeeded_experiments - 1
        assert len(pkg.handover_digest) == 64

        summary_after = ctrl.inspect_campaign()
        assert summary_after.lifecycle_state == AutonomousLifecycleState.DEVELOPMENT_EVIDENCE_READY
    finally:
        ctrl.close()


def test_phase9_baseline_terminal_failure_closes_without_study_ask_and_blocks_handover(
    tmp_path: Path, valid_agent_config
) -> None:
    trainer = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.TRAINER_FAILURE)
    ctrl = _make_controller(tmp_path, valid_agent_config, cid="camp-p9-basefail", trainer=trainer)
    try:
        res = ctrl.run_campaign(max_steps=10)
        assert res.final_lifecycle_state == AutonomousLifecycleState.OPTIMIZATION_CLOSED
        assert res.closure_record is not None
        assert res.closure_record.baseline_status == "FAILED"
        assert res.summary.budget_snapshot.optimized_used == 0
        assert len(ctrl.trial_registry.list_trial_bindings("camp-p9-basefail")) == 0
        assert res.summary.handover_ready is False

        # Incomplete closed campaign handover must be rejected
        with pytest.raises(PersistenceError, match="Dummy prior baseline must have SUCCEEDED"):
            ctrl.build_development_handover()
    finally:
        ctrl.close()


def test_phase9_baseline_transient_failure_retries_and_continues(
    tmp_path: Path, valid_agent_config
) -> None:
    trainer = _FirstFailThenPassTrainer(transient=True)
    ctrl = _make_controller(tmp_path, valid_agent_config, cid="camp-p9-baseretry", trainer=trainer)
    try:
        s1 = ctrl.run_step()
        assert s1.lifecycle_state == AutonomousLifecycleState.RETRY_PENDING
        assert s1.optimization_step.status == "RETRY_PENDING"

        s2 = ctrl.run_step()
        assert s2.optimization_step.status == "RETRY_COMPLETED"
        assert s2.summary.baseline_status == "SUCCEEDED"
        assert s2.summary.budget_snapshot.retries_used == 1
    finally:
        ctrl.close()


def test_phase9_pause_restart_resume_and_permanent_stop(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p9-pause"
    ctrl1 = _make_controller(tmp_path, valid_agent_config, cid=cid, run_id="run-part1")
    try:
        ctrl1.initialize_campaign()
        s1 = ctrl1.run_step()
        assert s1.optimization_step.status == "BASELINE_COMPLETED"
        paused_sum = ctrl1.request_pause(reason="Operator scheduled maintenance")
        assert paused_sum.lifecycle_state == AutonomousLifecycleState.PAUSED

        blocked = ctrl1.run_step()
        assert blocked.step_executed is False
        assert blocked.lifecycle_state == AutonomousLifecycleState.PAUSED
    finally:
        ctrl1.close()

    # Restart a fresh controller instance pointing to the same SQLite DBs
    ctrl2 = _make_controller(tmp_path, valid_agent_config, cid=cid, run_id="run-part2")
    try:
        assert ctrl2.inspect_campaign().lifecycle_state == AutonomousLifecycleState.PAUSED
        # Calling run_campaign before resume must not execute steps
        halt_res = ctrl2.run_campaign(max_steps=5)
        assert halt_res.steps_executed == 0
        assert halt_res.final_lifecycle_state == AutonomousLifecycleState.PAUSED

        resumed = ctrl2.resume_campaign(run_id="run-part2")
        assert resumed.lifecycle_state == AutonomousLifecycleState.OPTIMIZING

        s2 = ctrl2.run_step()
        assert s2.step_executed is True
        assert s2.optimization_step.status == "TRIAL_COMPLETED"

        # Request permanent stop mid-campaign -> irreversible
        closure = ctrl2.request_permanent_stop(reason="Operator concluded study early")
        assert closure.succeeded_experiments == 2
        with pytest.raises(BudgetExhaustedError):
            ctrl2.resume_campaign()
    finally:
        ctrl2.close()


def test_phase9_consecutive_failures_and_max_steps_bounds(
    tmp_path: Path, valid_agent_config
) -> None:
    # Fail after baseline succeeds (trials 1, 2, 3 all fail deterministically -> closes at 3 failures)
    class _PassBaselineThenFailTrials(MockTrainer):
        def train_candidate(self, request):
            if request.model_type.value == "dummy_prior":
                return super().train_candidate(request)
            return MockTrainer(trusted_n_jobs=2, scenario=MockScenario.TRAINER_FAILURE).train_candidate(request)

    ctrl = _make_controller(
        tmp_path,
        valid_agent_config,
        cid="camp-p9-3fail",
        trainer=_PassBaselineThenFailTrials(trusted_n_jobs=2, scenario=MockScenario.PASS),
    )
    try:
        res = ctrl.run_campaign(max_steps=15)
        assert res.final_lifecycle_state == AutonomousLifecycleState.OPTIMIZATION_CLOSED
        assert res.summary.budget_snapshot.baseline_used == 1
        assert res.summary.budget_snapshot.optimized_used == 3
        assert res.summary.budget_snapshot.consecutive_failed_experiments == 3
    finally:
        ctrl.close()

    # Second check: max_steps=3 stops strictly at 3 steps even with remaining budget
    ctrl_b = _make_controller(tmp_path / "b", valid_agent_config, cid="camp-p9-max3")
    try:
        res_b = ctrl_b.run_campaign(max_steps=3)
        assert res_b.steps_executed == 3
        assert res_b.final_lifecycle_state == AutonomousLifecycleState.OPTIMIZING
        assert res_b.terminated_reason == "MAX_STEPS_BOUND_REACHED"
    finally:
        ctrl_b.close()


def test_phase9_crashing_unresolved_reservation_blocks_until_reconciled(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p9-recover"
    ctrl = _make_controller(tmp_path, valid_agent_config, cid=cid)
    try:
        ctrl.initialize_campaign()
        ctrl.run_step()  # baseline completes

        # Simulate crash leaving an unresolved RESERVED attempt in SQLite
        exps = ctrl.campaign_registry.list_logical_experiments(cid)
        from agent.mocks.trainer import build_synthetic_experiment_request

        unfin_req = build_synthetic_experiment_request(
            campaign_id=cid,
            run_id="run-p9-001",
            experiment_id="exp-crashed-001",
            attempt=1,
            model_type="logistic_regression",
        )
        ctrl.campaign_registry.reserve_execution(unfin_req)

        blocked = ctrl.run_campaign(max_steps=5)
        assert blocked.final_lifecycle_state == AutonomousLifecycleState.RECONCILIATION_REQUIRED
        assert blocked.steps_executed == 0

        # Handover blocked while unresolved
        with pytest.raises(Exception):
            ctrl.build_development_handover()

        # Reconcile without confirming inactive must fail
        with pytest.raises(Exception):
            ctrl.reconcile_campaign(confirm_prior_executor_inactive=False)

        report = ctrl.reconcile_campaign(
            confirm_prior_executor_inactive=True,
            resolution_notes="Confirmed crashed process exited cleanly",
        )
        assert report.safe_to_continue is True

        # Now optimization resumes cleanly to completion
        final_run = ctrl.run_campaign(max_steps=25)
        assert final_run.final_lifecycle_state == AutonomousLifecycleState.OPTIMIZATION_CLOSED
    finally:
        ctrl.close()


def test_phase9_scientific_isolation_optuna_objectives_match_pooled_oof_auroc_only(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p9-iso"
    ctrl = _make_controller(tmp_path, valid_agent_config, cid=cid)
    try:
        res = ctrl.run_campaign(max_steps=5)
        assert res.steps_executed == 5
        study = optuna.load_study(
            study_name=f"ckd_v2_{cid}",
            storage=f"sqlite:///{(tmp_path / 'optuna.sqlite3').as_posix()}",
        )
        bindings = ctrl.trial_registry.list_trial_bindings(cid)
        attempts = {
            a.reservation_id: a
            for a in ctrl.campaign_registry.list_execution_attempts(cid)
        }
        assert len(bindings) == 4
        for b in bindings:
            t = next(tr for tr in study.trials if tr.number == b.optuna_trial_number)
            att = attempts[b.last_reservation_id]
            assert t.value == pytest.approx(att.objective_value, abs=1e-9)

        # Attempting to inject empirical Judge verdict into feedback blocks campaign integrity
        dec = ctrl.process_external_feedback(
            FeedbackInput(
                campaign_id=cid,
                source=FeedbackSource.EXTERNAL_EVALUATION_FEEDBACK,
                evidence_key="bad-judge-inject",
                external_payload=MockJudgeFeedback(
                    campaign_id=cid,
                    experiment_id="exp-x",
                    attempt=1,
                    artifact_id="art-x",
                    candidate_result_reference="ref-x",
                    verdict=MockJudgeVerdict.PASS,
                    mock_feedback_codes=("MOCK_OK",),
                    message="Should be blocked",
                ),
            )
        )
        assert dec.action.value == "BLOCK_INTEGRITY_FAILURE"
        assert ctrl.inspect_campaign().lifecycle_state == AutonomousLifecycleState.BLOCKED_INTEGRITY
    finally:
        ctrl.close()
