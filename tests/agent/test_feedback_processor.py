"""Phase 8 operational feedback processor classification, precedence, isolation, and idempotency tests."""

from __future__ import annotations

import inspect
from pathlib import Path
import pytest

from agent.feedback import (
    FeedbackCategory,
    FeedbackInput,
    FeedbackProcessor,
    FeedbackSource,
    OrchestrationAction,
)
from agent.mock_contracts import (
    ExecutionOutcomeStatus,
    MockJudgeFeedback,
    MockJudgeVerdict,
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    SyntheticRuntimeFacts,
)
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.optimization.trial_models import TrialLifecycleState
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.registry import CampaignRegistry
from agent.registry_models import AttemptState, PersistentExecutionResult
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.schemas import ErrorCode, ErrorStage, StructuredError


def _setup_processor(tmp_path: Path, cfg, *, cid: str = "camp-p8-fb-001"):
    backend = SqliteCampaignRegistry(tmp_path / "registry.sqlite3")
    reg = CampaignRegistry(backend)
    reg.initialize_campaign(
        cfg,
        campaign_id=cid,
        run_id="run-p8-init",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg = OptunaTrialRegistry(reg)
    proc = FeedbackProcessor(reg, trial_registry=treg)
    return reg, treg, proc, cid


def test_phase8_valid_development_result_continue_and_replay_idempotency(
    tmp_path: Path, valid_agent_config
) -> None:
    reg, _, proc, cid = _setup_processor(tmp_path, valid_agent_config)
    req = build_synthetic_experiment_request(
        campaign_id=cid,
        run_id="run-p8-1",
        experiment_id="exp-p8-lr-001",
        attempt=1,
        model_type="logistic_regression",
    )
    trainer = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS)
    cand = trainer.train_candidate(req)
    prov = trainer.get_last_provenance(req)

    fb_in = FeedbackInput(
        campaign_id=cid,
        source=FeedbackSource.PERSISTENT_EXECUTION,
        evidence_key="exec:res-001:SUCCESS",
        request=req,
        candidate_result=cand,
        provenance=prov,
        runtime_facts=SyntheticRuntimeFacts(trusted_n_jobs=2),
    )
    d1 = proc.process(fb_in)
    assert d1.feedback_category == FeedbackCategory.TERMINAL_VALID_DEVELOPMENT_RESULT
    assert d1.action == OrchestrationAction.CONTINUE_OPTIMIZATION
    assert d1.scientific_proposal_permitted is True
    assert d1.retry_permitted is False
    assert d1.replayed is False

    # Identical evidence_key + payload -> idempotent replay NO_ACTION_ALREADY_PROCESSED
    d2 = proc.process(fb_in)
    assert d2.action == OrchestrationAction.NO_ACTION_ALREADY_PROCESSED
    assert d2.replayed is True

    # Conflicting payload under same evidence_key -> integrity block
    tampered_in = fb_in.model_copy(update={"attempt": 2})
    d3 = proc.process(tampered_in)
    assert d3.feedback_category == FeedbackCategory.INTEGRITY_INCIDENT
    assert d3.action == OrchestrationAction.BLOCK_INTEGRITY_FAILURE
    assert reg.get_campaign(cid).blocked_integrity is True


@pytest.mark.parametrize(
    ("field_name", "payload"),
    [
        ("source_external", {"some": "payload"}),
        ("judge_verdict_dict", {"judge_verdict": "PASS", "final_evaluation": True}),
        ("restricted_metrics_dict", {"restricted_metrics": {"auroc": 0.99}}),
        ("mock_judge_model", MockJudgeFeedback(
            campaign_id="camp-p8-iso",
            experiment_id="exp-p8-iso",
            attempt=1,
            artifact_id="art-001",
            candidate_result_reference="ref-001",
            verdict=MockJudgeVerdict.PASS,
            mock_feedback_codes=("MOCK_OK",),
            message="Simulated mock verdict",
        )),
    ],
)
def test_phase8_unauthorized_empirical_and_restricted_feedback_blocked(
    tmp_path: Path, valid_agent_config, field_name: str, payload
) -> None:
    cid = "camp-p8-iso"
    reg, _, proc, _ = _setup_processor(tmp_path, valid_agent_config, cid=cid)
    source = (
        FeedbackSource.EXTERNAL_EVALUATION_FEEDBACK
        if field_name == "source_external"
        else FeedbackSource.REGISTRY_STATE
    )
    decision = proc.process(
        FeedbackInput(
            campaign_id=cid,
            source=source,
            evidence_key=f"unauth-{field_name}",
            external_payload=payload,
        )
    )
    assert decision.feedback_category == FeedbackCategory.UNAUTHORIZED_EVALUATION_FEEDBACK
    assert decision.action == OrchestrationAction.BLOCK_INTEGRITY_FAILURE
    assert decision.scientific_proposal_permitted is False
    assert decision.operator_intervention_required is True
    assert reg.get_campaign(cid).blocked_integrity is True


def test_phase8_validation_metrics_inside_candidate_blocked(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p8-valmetrics"
    reg, _, proc, _ = _setup_processor(tmp_path, valid_agent_config, cid=cid)
    req = build_synthetic_experiment_request(
        campaign_id=cid,
        run_id="run-p8-vm",
        experiment_id="exp-p8-vm",
        attempt=1,
        model_type="logistic_regression",
    )
    cand = MockTrainer(trusted_n_jobs=2, scenario=MockScenario.PASS).train_candidate(req)
    assert cand.cv_metrics is not None
    # Inject validation_metrics payload onto CandidateResult
    from shared.schemas import EvaluationScope

    val_report = cand.cv_metrics.model_copy(
        update={"evaluation_scope": EvaluationScope.OFFICIAL_VALIDATION_HOLDOUT}
    )
    tampered_cand = cand.model_copy(update={"validation_metrics": val_report})

    decision = proc.process(
        FeedbackInput(
            campaign_id=cid,
            source=FeedbackSource.PERSISTENT_EXECUTION,
            evidence_key="vm-block",
            request=req,
            candidate_result=tampered_cand,
        )
    )
    assert decision.feedback_category == FeedbackCategory.UNAUTHORIZED_EVALUATION_FEEDBACK
    assert decision.action == OrchestrationAction.BLOCK_INTEGRITY_FAILURE
    assert reg.get_campaign(cid).blocked_integrity is True


def test_phase8_tracking_uncertainty_and_retry_classification(
    tmp_path: Path, valid_agent_config
) -> None:
    reg, _, proc, cid = _setup_processor(tmp_path, valid_agent_config, cid="camp-p8-retry")

    # Tracking failure -> HALT_FOR_RECONCILIATION, retry_permitted=False
    tracking_err = StructuredError(
        error_code=ErrorCode.TRACKING_FAILED,
        stage=ErrorStage.MLFLOW_TRACKING,
        message="MLflow log failed after fit",
        retryable=True,
        safe_context={"error_detail_code": "MOCK_TRACKING_FAILURE"},
    )
    d_track = proc.process(
        FeedbackInput(
            campaign_id=cid,
            source=FeedbackSource.PERSISTENT_EXECUTION,
            evidence_key="track-uncertain",
            experiment_id="exp-t1",
            attempt=1,
            execution_result=PersistentExecutionResult(
                campaign_id=cid,
                experiment_id="exp-t1",
                attempt=1,
                run_id="run-1",
                reservation_id="res-1",
                execution_status=ExecutionOutcomeStatus.TRAINER_FAILED,
                trainer_invocation_count=1,
                judge_invocation_count=0,
                reconciliation_required=True,
                error_details=tracking_err,
            ),
        )
    )
    assert d_track.feedback_category == FeedbackCategory.TRACKING_UNCERTAINTY
    assert d_track.action == OrchestrationAction.HALT_FOR_RECONCILIATION
    assert d_track.retry_permitted is False
    assert d_track.scientific_proposal_permitted is False

    # Approved transient error -> SCHEDULE_AUTHORIZED_RETRY
    trans_err = StructuredError(
        error_code=ErrorCode.TRAINING_FAILED,
        stage=ErrorStage.TRAINING,
        message="Transient failure",
        retryable=True,
        safe_context={"error_detail_code": "MOCK_TRANSIENT_TRAINING_FAILURE"},
    )
    d_retry = proc.process(
        FeedbackInput(
            campaign_id=cid,
            source=FeedbackSource.PERSISTENT_EXECUTION,
            evidence_key="trans-retry",
            experiment_id="exp-t2",
            attempt=1,
            execution_result=PersistentExecutionResult(
                campaign_id=cid,
                experiment_id="exp-t2",
                attempt=1,
                run_id="run-1",
                reservation_id="res-2",
                execution_status=ExecutionOutcomeStatus.TRAINER_FAILED,
                trainer_invocation_count=1,
                judge_invocation_count=0,
                reconciliation_required=False,
                error_details=trans_err,
            ),
        )
    )
    assert d_retry.feedback_category == FeedbackCategory.RETRYABLE_TRANSIENT_FAILURE
    assert d_retry.action == OrchestrationAction.SCHEDULE_AUTHORIZED_RETRY
    assert d_retry.retry_permitted is True

    # Config / invalid error -> CONFIGURATION_OR_CONTRACT_FAILURE, non-retryable
    cfg_err = StructuredError(
        error_code=ErrorCode.INVALID_HYPERPARAMETERS,
        stage=ErrorStage.REQUEST_VALIDATION,
        message="Invalid HP",
        retryable=True,
        safe_context={"error_detail_code": "MOCK_HP_ERR"},
    )
    d_cfg = proc.process(
        FeedbackInput(
            campaign_id=cid,
            source=FeedbackSource.PERSISTENT_EXECUTION,
            evidence_key="cfg-fail",
            experiment_id="exp-t3",
            attempt=1,
            execution_result=PersistentExecutionResult(
                campaign_id=cid,
                experiment_id="exp-t3",
                attempt=1,
                run_id="run-1",
                reservation_id="res-3",
                execution_status=ExecutionOutcomeStatus.TRAINER_FAILED,
                trainer_invocation_count=0,
                judge_invocation_count=0,
                reconciliation_required=False,
                error_details=cfg_err,
            ),
        )
    )
    assert d_cfg.feedback_category == FeedbackCategory.CONFIGURATION_OR_CONTRACT_FAILURE
    assert d_cfg.action == OrchestrationAction.CONTINUE_OPTIMIZATION
    assert d_cfg.retry_permitted is False


def test_phase8_precedence_matrix_and_no_trainer_coupling(
    tmp_path: Path, valid_agent_config
) -> None:
    sig_params = inspect.signature(FeedbackProcessor.__init__).parameters
    assert "trainer" not in sig_params
    assert "judge" not in sig_params

    cid = "camp-p8-prec"
    reg, treg, proc, _ = _setup_processor(tmp_path, valid_agent_config, cid=cid)
    treg.register_or_verify_study(
        campaign_id=cid,
        study_name="ckd_v2_camp_p8_prec",
        sampler_seed=42,
        startup_trials=5,
        search_space_digest="a" * 64,
    )
    treg.record_asked_trial(
        campaign_id=cid,
        study_name="ckd_v2_camp_p8_prec",
        optuna_trial_number=0,
        proposed_experiment_id="exp-pend-001",
    )
    treg.update_binding(
        campaign_id=cid,
        study_name="ckd_v2_camp_p8_prec",
        optuna_trial_number=0,
        lifecycle_state=TrialLifecycleState.TELL_PENDING,
        intended_optuna_state="COMPLETE",
        intended_objective_value=0.77,
    )

    # Pending tell sync preempts normal pause signal or triggers SYNC_PENDING_OPTUNA_TELL (Level 4 beats Level 6 PAUSE)
    d_tell = proc.process(
        FeedbackInput(
            campaign_id=cid,
            source=FeedbackSource.OPERATOR_SIGNAL,
            evidence_key="prec-tell-beats-pause",
            operator_signal="PAUSE",
        )
    )
    assert d_tell.feedback_category == FeedbackCategory.PENDING_OPTUNA_TELL_SYNC
    assert d_tell.action == OrchestrationAction.SYNC_PENDING_OPTUNA_TELL

    # Mark pending tell as synchronized -> now closed optimization + pause beats Level 6 PAUSE
    treg.update_binding(
        campaign_id=cid,
        study_name="ckd_v2_camp_p8_prec",
        optuna_trial_number=0,
        lifecycle_state=TrialLifecycleState.TOLD,
        told_optuna_state="COMPLETE",
        told_objective_value=0.77,
    )
    treg.close_optimization(cid, reason="Closed early")
    d_closed = proc.process(
        FeedbackInput(
            campaign_id=cid,
            source=FeedbackSource.OPERATOR_SIGNAL,
            evidence_key="prec-closed",
            operator_signal="PAUSE",
        )
    )
    assert d_closed.action == OrchestrationAction.CLOSE_OPTIMIZATION_BUDGET
    assert d_closed.scientific_proposal_permitted is False

    # Unknown hint fails closed as INTEGRITY_INCIDENT (Level 2)
    d_unk = proc.process(
        FeedbackInput(
            campaign_id=cid,
            source=FeedbackSource.REGISTRY_STATE,
            evidence_key="prec-unknown",
            unknown_category_hint="CUSTOM_WEIRD_STATUS",
        )
    )
    assert d_unk.action == OrchestrationAction.BLOCK_INTEGRITY_FAILURE
    assert reg.get_campaign(cid).blocked_integrity is True
