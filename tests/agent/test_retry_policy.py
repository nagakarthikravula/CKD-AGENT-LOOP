"""Stage I5: Conservative retry eligibility, nonretryable failures, and Judge FAIL separation tests."""

from __future__ import annotations

import pytest

from agent.controller import AgentController
from agent.errors import BudgetExhaustedError, RetryNotEligibleError
from agent.mock_contracts import (
    MockJudgeVerdict,
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
)
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.persistent_controller import PersistentAgentController
from agent.registry import CampaignRegistry
from agent.registry_models import (
    AttemptState,
    CampaignState,
    LogicalExperimentState,
    RetryClassification,
)
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.schemas import (
    CandidateExecutionStatus,
    CandidateResult,
    ErrorCode,
    ErrorStage,
    StructuredError,
)


def test_retry_eligibility_rules_and_judge_fail_separation(tmp_path, valid_agent_config):
    db = tmp_path / "retry.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-retry-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    # 1. Retryable first failure (TRAINING_FAILED, retryable=True)
    req1 = build_synthetic_experiment_request(
        campaign_id="camp-retry-01",
        run_id="run-01",
        experiment_id="exp-r1",
        attempt=1,
        hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
    )
    ctrl_fail = AgentController(
        valid_agent_config,
        MockTrainer(scenario=MockScenario.TRANSIENT_TRAINING_FAILURE),
        MockJudge(),
    )
    PersistentAgentController(valid_agent_config, reg, ctrl_fail).execute(req1)

    # Reject altered hyperparameter on attempt 2
    req1_altered = build_synthetic_experiment_request(
        campaign_id="camp-retry-01",
        run_id="run-01",
        experiment_id="exp-r1",
        attempt=2,
        hyperparameters={"C": 2.0, "penalty": "l2", "class_weight": None},
    )
    with pytest.raises(RetryNotEligibleError, match="scientific experiment signature"):
        reg.reserve_execution(req1_altered, run_id="run-01")

    # Reject skipped attempt=3
    req1_skip = build_synthetic_experiment_request(
        campaign_id="camp-retry-01",
        run_id="run-01",
        experiment_id="exp-r1",
        attempt=3,
        hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
    )
    with pytest.raises(RetryNotEligibleError):
        reg.reserve_execution(req1_skip, run_id="run-01")

    # Authorized attempt=2 succeeds
    req1_retry = build_synthetic_experiment_request(
        campaign_id="camp-retry-01",
        run_id="run-01",
        experiment_id="exp-r1",
        attempt=2,
        hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
    )
    ctrl_ok = AgentController(valid_agent_config, MockTrainer(), MockJudge())
    out2 = PersistentAgentController(valid_agent_config, reg, ctrl_ok).execute(req1_retry)
    assert out2.execution_status.value == "SYNTHETIC_EVALUATION_COMPLETED"
    assert reg.get_budget_snapshot("camp-retry-01").retries_used == 1

    # Retry after SUCCESS rejected
    req1_att3 = req1.model_copy(update={"attempt": 3})
    with pytest.raises(BudgetExhaustedError):
        reg.reserve_execution(req1_att3, run_id="run-01")

    # 2. Mock Judge FAIL does NOT allow Trainer retry and does NOT increment failure streak
    req_jf = build_synthetic_experiment_request(
        campaign_id="camp-retry-01",
        run_id="run-01",
        experiment_id="exp-judge-fail",
        attempt=1,
        hyperparameters={"C": 3.0, "penalty": "l2", "class_weight": None},
    )
    ctrl_jf = AgentController(
        valid_agent_config,
        MockTrainer(scenario=MockScenario.FAIL),
        MockJudge(scenario=MockScenario.FAIL),
    )
    out_jf = PersistentAgentController(valid_agent_config, reg, ctrl_jf).execute(req_jf)
    assert out_jf.mock_judge_verdict == MockJudgeVerdict.FAIL
    assert reg.get_budget_snapshot("camp-retry-01").consecutive_failed_experiments == 0
    with pytest.raises(RetryNotEligibleError):
        reg.reserve_execution(req_jf.model_copy(update={"attempt": 2}), run_id="run-01")

    # 3. Nonretryable Trainer error code (DATA_VALIDATION_FAILED) rejected for retry
    class _NonRetryTrainer:
        def train_candidate(self, request):
            return CandidateResult.model_validate({
                **MockTrainer(scenario=MockScenario.TRAINER_FAILURE).train_candidate(request).model_dump(mode="json"),
                "error_details": StructuredError(
                    error_code=ErrorCode.DATA_VALIDATION_FAILED,
                    stage=ErrorStage.DATA_VALIDATION,
                    message="Dataset schema failed non-retryably.",
                    retryable=True,  # even if flag were True, code is NOT in conservative allowlist!
                    safe_context={},
                ).model_dump(mode="json"),
            })

    req_nr = build_synthetic_experiment_request(
        campaign_id="camp-retry-01",
        run_id="run-01",
        experiment_id="exp-nonretry",
        attempt=1,
        hyperparameters={"C": 4.0, "penalty": "l2", "class_weight": None},
    )
    PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, _NonRetryTrainer(), MockJudge()),
    ).execute(req_nr)
    with pytest.raises(RetryNotEligibleError):
        reg.reserve_execution(req_nr.model_copy(update={"attempt": 2}), run_id="run-01")


def test_m2_p5_001_tracking_failed_not_retryable_and_requires_reconciliation(
    tmp_path, valid_agent_config
):
    db = tmp_path / "tracking_fail.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-track-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    class _TrackingFailTrainer:
        def train_candidate(self, request):
            return CandidateResult.model_validate({
                **MockTrainer(scenario=MockScenario.TRAINER_FAILURE).train_candidate(request).model_dump(mode="json"),
                "error_details": StructuredError(
                    error_code=ErrorCode.TRACKING_FAILED,
                    stage=ErrorStage.MLFLOW_TRACKING,
                    message="Simulated MLflow tracking failure after training step.",
                    retryable=True,
                    safe_context={"error_detail_code": "MOCK_MLFLOW_LOG_FAILED"},
                ).model_dump(mode="json"),
            })

    req = build_synthetic_experiment_request(
        campaign_id="camp-track-01",
        run_id="run-01",
        experiment_id="exp-track-01",
        attempt=1,
        hyperparameters={"C": 0.5, "penalty": "l2", "class_weight": None},
    )
    out = PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, _TrackingFailTrainer(), MockJudge()),
    ).execute(req)

    # Preserves consumed slot & evidence, triggers reconciliation without retrain/reeval
    assert out.reconciliation_required is True
    assert out.trainer_invocation_count == 1
    assert out.judge_invocation_count == 0
    snap = reg.get_budget_snapshot("camp-track-01")
    assert snap.total_reservations_used == 1
    assert snap.campaign_state == CampaignState.BLOCKED_RECONCILIATION

    att = reg.list_execution_attempts("camp-track-01")[0]
    assert att.attempt_state == AttemptState.RECONCILIATION_REQUIRED
    assert att.retry_classification == RetryClassification.UNCERTAIN
    assert reg.load_persisted_outcome(att.reservation_id) is not None

    # After explicit operator reconciliation, slot remains consumed and retry is still rejected
    reg.reconcile_unresolved_attempt(
        "camp-track-01",
        att.reservation_id,
        reason="Verified prior tracking process inactive; preserving consumed slot.",
        confirm_prior_executor_inactive=True,
    )
    assert reg.get_budget_snapshot("camp-track-01").total_reservations_used == 1
    with pytest.raises(RetryNotEligibleError):
        reg.reserve_execution(req.model_copy(update={"attempt": 2}), run_id="run-01")


@pytest.mark.parametrize(
    "error_code,stage,retryable,detail_code",
    [
        (ErrorCode.TRAINING_FAILED, ErrorStage.TRAINING, True, "DETERMINISTIC_CONFIG_ERROR"),
        (ErrorCode.TRAINING_FAILED, ErrorStage.TRAINING, True, "UNKNOWN_TRAINING_ERROR"),
        (ErrorCode.TRAINING_FAILED, ErrorStage.TRAINING, True, "MOCK_TRAINING_FAILURE"),
        (ErrorCode.TRAINING_FAILED, ErrorStage.TRAINING, False, "MOCK_TRANSIENT_TRAINING_FAILURE"),
        (ErrorCode.TRAINING_FAILED, ErrorStage.MODEL_CONSTRUCTION, True, "MOCK_TRANSIENT_TRAINING_FAILURE"),
        (ErrorCode.ARTIFACT_FAILED, ErrorStage.ARTIFACT_SERIALIZATION, True, "MOCK_TRANSIENT_TRAINING_FAILURE"),
        (ErrorCode.INTERNAL_ERROR, ErrorStage.INTERNAL, True, "MOCK_TRANSIENT_TRAINING_FAILURE"),
    ],
)
def test_m2_p5_002_non_transient_or_unclassified_training_failures_not_retryable(
    tmp_path,
    valid_agent_config,
    error_code,
    stage,
    retryable,
    detail_code,
):
    db = tmp_path / f"nontrans_{error_code.value}_{stage.value}_{detail_code}_{retryable}.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-nontrans",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    class _CustomFailTrainer:
        def train_candidate(self, request):
            return CandidateResult.model_validate({
                **MockTrainer(scenario=MockScenario.TRAINER_FAILURE).train_candidate(request).model_dump(mode="json"),
                "error_details": StructuredError(
                    error_code=error_code,
                    stage=stage,
                    message="Simulated unclassified failure.",
                    retryable=retryable,
                    safe_context={"error_detail_code": detail_code},
                ).model_dump(mode="json"),
            })

    req = build_synthetic_experiment_request(
        campaign_id="camp-nontrans",
        run_id="run-01",
        experiment_id="exp-nt-01",
        attempt=1,
        hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
    )
    PersistentAgentController(
        valid_agent_config,
        reg,
        AgentController(valid_agent_config, _CustomFailTrainer(), MockJudge()),
    ).execute(req)

    exps = reg.list_logical_experiments("camp-nontrans")
    assert exps[0].logical_state == LogicalExperimentState.FAILED
    with pytest.raises(RetryNotEligibleError):
        reg.reserve_execution(req.model_copy(update={"attempt": 2}), run_id="run-01")
