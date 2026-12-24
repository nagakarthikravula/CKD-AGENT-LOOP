"""Stage D4: AgentController tests using injected test doubles."""

from __future__ import annotations

import pytest

from agent.controller import AgentController
from agent.mock_contracts import (
    AgentEventType,
    ExecutionOutcomeStatus,
    MockJudgeFeedback,
    MockJudgeVerdict,
    MockScenario,
)
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request


class _SpyTrainer:
    def __init__(self, inner: MockTrainer) -> None:
        self.inner = inner
        self.calls: list[object] = []

    def train_candidate(self, request):
        self.calls.append(request)
        return self.inner.train_candidate(request)

    def get_last_provenance(self, request):
        return self.inner.get_last_provenance(request)


class _SpyJudge:
    def __init__(self, inner: MockJudge) -> None:
        self.inner = inner
        self.calls: list[object] = []

    def evaluate_candidate(self, request):
        self.calls.append(request)
        return self.inner.evaluate_candidate(request)


def test_controller_happy_path_invocation_counts_and_event_ordering(valid_agent_config, make_request):
    trainer = _SpyTrainer(MockTrainer(scenario=MockScenario.PASS))
    judge = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    ctrl = AgentController(valid_agent_config, trainer, judge)

    req = make_request("logistic_regression")
    outcome = ctrl.run_single_candidate(req)

    assert outcome.execution_status == ExecutionOutcomeStatus.SYNTHETIC_EVALUATION_COMPLETED
    assert outcome.synthetic is True
    assert outcome.production_approved is False
    assert outcome.final_evaluation_performed is False
    assert outcome.trainer_invocation_count == 1
    assert outcome.judge_invocation_count == 1
    assert len(trainer.calls) == 1
    assert len(judge.calls) == 1
    assert outcome.mock_judge_feedback is not None
    assert outcome.mock_judge_feedback.verdict == MockJudgeVerdict.PASS
    assert [e.event_type for e in outcome.events] == [
        AgentEventType.REQUEST_VALIDATED,
        AgentEventType.TRAINER_STARTED,
        AgentEventType.TRAINER_COMPLETED,
        AgentEventType.CANDIDATE_VALIDATED,
        AgentEventType.MOCK_JUDGE_STARTED,
        AgentEventType.MOCK_JUDGE_COMPLETED,
        AgentEventType.EXECUTION_COMPLETED,
    ]


def test_controller_rejects_out_of_policy_request_before_trainer(valid_agent_config):
    from tests.shared.conftest import make_experiment_request_payload

    trainer = _SpyTrainer(MockTrainer(scenario=MockScenario.PASS))
    judge = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    ctrl = AgentController(valid_agent_config, trainer, judge)

    # Attempt 3 rejected before Trainer
    req_att3 = build_synthetic_experiment_request(attempt=3)
    out3 = ctrl.run_single_candidate(req_att3)
    assert out3.execution_status == ExecutionOutcomeStatus.INVALID_REQUEST
    assert out3.trainer_invocation_count == 0
    assert out3.judge_invocation_count == 0
    assert len(trainer.calls) == 0

    # Wide RF n_estimators=1000 valid in ExperimentRequest, rejected at active search gate
    from shared import ExperimentRequest

    req_wide = ExperimentRequest.model_validate(
        make_experiment_request_payload(
            model_type="random_forest",
            hyperparameters={"n_estimators": 1000},
        )
    )
    out_wide = ctrl.run_single_candidate(req_wide)
    assert out_wide.execution_status == ExecutionOutcomeStatus.INVALID_REQUEST
    assert len(trainer.calls) == 0


def test_controller_stops_on_trainer_failure_without_calling_judge(valid_agent_config, make_request):
    trainer = _SpyTrainer(MockTrainer(scenario=MockScenario.TRAINER_FAILURE))
    judge = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    ctrl = AgentController(valid_agent_config, trainer, judge)

    outcome = ctrl.run_single_candidate(make_request("logistic_regression"))
    assert outcome.execution_status == ExecutionOutcomeStatus.TRAINER_FAILED
    assert outcome.trainer_invocation_count == 1
    assert outcome.judge_invocation_count == 0
    assert len(judge.calls) == 0
    assert outcome.mock_judge_feedback is None
    assert outcome.error_details is not None


def test_controller_catches_invalid_trainer_identity_and_skips_judge(valid_agent_config, make_request):
    trainer = _SpyTrainer(MockTrainer(scenario=MockScenario.INVALID_IDENTITY))
    judge = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    ctrl = AgentController(valid_agent_config, trainer, judge)

    outcome = ctrl.run_single_candidate(make_request("logistic_regression"))
    assert outcome.execution_status == ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE
    assert outcome.trainer_invocation_count == 1
    assert outcome.judge_invocation_count == 0
    assert len(judge.calls) == 0


def test_controller_catches_invalid_judge_identity(valid_agent_config, make_request):
    trainer = _SpyTrainer(MockTrainer(scenario=MockScenario.PASS))
    judge = _SpyJudge(MockJudge(scenario=MockScenario.INVALID_IDENTITY))
    ctrl = AgentController(valid_agent_config, trainer, judge)

    outcome = ctrl.run_single_candidate(make_request("logistic_regression"))
    assert outcome.execution_status == ExecutionOutcomeStatus.INVALID_JUDGE_RESPONSE
    assert outcome.trainer_invocation_count == 1
    assert outcome.judge_invocation_count == 1
    assert outcome.mock_judge_feedback is None


def test_controller_catches_unexpected_exceptions_without_leaking_paths(valid_agent_config, make_request):
    # Trainer unexpected crash
    t_crash = _SpyTrainer(MockTrainer(scenario=MockScenario.UNEXPECTED_EXCEPTION))
    j_ok = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    out_t = AgentController(valid_agent_config, t_crash, j_ok).run_single_candidate(
        make_request("xgboost")
    )
    assert out_t.execution_status == ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE
    assert out_t.judge_invocation_count == 0
    assert out_t.error_details is not None
    assert "restricted_eval.csv" not in out_t.error_details.message
    assert "C:\\" not in out_t.error_details.message

    # Judge unexpected crash
    t_ok = _SpyTrainer(MockTrainer(scenario=MockScenario.PASS))
    j_crash = _SpyJudge(MockJudge(scenario=MockScenario.UNEXPECTED_EXCEPTION))
    out_j = AgentController(valid_agent_config, t_ok, j_crash).run_single_candidate(
        make_request("xgboost")
    )
    assert out_j.execution_status == ExecutionOutcomeStatus.JUDGE_FAILED
    assert out_j.judge_invocation_count == 1
    assert out_j.error_details is not None
    assert "\\\\" not in out_j.error_details.message


def test_controller_handles_undefined_primary_objective_safely(valid_agent_config, make_request):
    trainer = _SpyTrainer(MockTrainer(scenario=MockScenario.UNDEFINED_AUROC))
    judge = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    outcome = AgentController(valid_agent_config, trainer, judge).run_single_candidate(
        make_request("random_forest")
    )
    assert outcome.execution_status == ExecutionOutcomeStatus.SYNTHETIC_EVALUATION_COMPLETED
    assert outcome.objective_value is None
    assert outcome.mock_judge_feedback is not None
    assert outcome.mock_judge_feedback.verdict == MockJudgeVerdict.INCONCLUSIVE
    assert outcome.production_approved is False


def test_controller_rejects_trainer_missing_provenance(valid_agent_config, make_request):
    class _NoProvTrainer:
        def __init__(self) -> None:
            self._inner = MockTrainer(scenario=MockScenario.PASS)

        def train_candidate(self, request):
            return self._inner.train_candidate(request)

    judge = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    outcome = AgentController(
        valid_agent_config, _NoProvTrainer(), judge
    ).run_single_candidate(make_request("logistic_regression"))
    assert outcome.execution_status == ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE
    assert outcome.judge_invocation_count == 0


def test_controller_m2_fnd_001_rejects_candidate_contradicting_independent_runtime_facts(
    valid_agent_config, make_request
):
    from agent.mock_contracts import SyntheticRuntimeFacts

    # MockTrainer yields internally consistent 250 patients; independent facts say 7000
    facts_7000 = SyntheticRuntimeFacts(expected_development_patient_count=7000)
    trainer = _SpyTrainer(MockTrainer(scenario=MockScenario.PASS))
    judge = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    ctrl = AgentController(
        valid_agent_config,
        trainer,
        judge,
        runtime_facts=facts_7000,
    )
    outcome = ctrl.run_single_candidate(make_request("logistic_regression"))
    assert outcome.execution_status == ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE
    assert outcome.trainer_invocation_count == 1
    assert outcome.judge_invocation_count == 0
    assert len(judge.calls) == 0


def test_controller_m2_fnd_002_provenance_provider_exceptions_and_tampering_safe(
    valid_agent_config, make_request
):
    from shared import ArtifactProvenance

    req = make_request("logistic_regression")

    # 1. Provider raises exception referencing host path
    class _CrashProvTrainer(_SpyTrainer):
        def get_last_provenance(self, request):
            raise RuntimeError("Disk error at C:\\secret\\prov.json")

    j1 = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    out1 = AgentController(
        valid_agent_config,
        _CrashProvTrainer(MockTrainer(scenario=MockScenario.PASS)),
        j1,
    ).run_single_candidate(req)
    assert out1.execution_status == ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE
    assert out1.judge_invocation_count == 0
    assert len(j1.calls) == 0
    assert out1.error_details is not None
    assert "C:\\" not in out1.error_details.message

    # 2. Provider returns invalid type / None / digest mismatch
    class _BadProvTrainer(_SpyTrainer):
        def __init__(self, inner, mode: str) -> None:
            super().__init__(inner)
            self.mode = mode

        def get_last_provenance(self, request):
            real_prov = super().get_last_provenance(request)
            if self.mode == "none":
                return None
            if self.mode == "wrong_type":
                return {"not": "provenance"}
            if self.mode == "tampered_digest" and isinstance(real_prov, ArtifactProvenance):
                return real_prov.model_copy(update={"git_commit": "0000000"})
            return real_prov

    for mode in ("none", "wrong_type", "tampered_digest"):
        j = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
        out = AgentController(
            valid_agent_config,
            _BadProvTrainer(MockTrainer(scenario=MockScenario.PASS), mode),
            j,
        ).run_single_candidate(req)
        assert out.execution_status == ExecutionOutcomeStatus.INVALID_TRAINER_RESPONSE
        assert out.judge_invocation_count == 0
        assert len(j.calls) == 0


def test_controller_m2_fnd_003_invalid_request_safe_error_construction(
    valid_agent_config, make_request
):
    from shared import ExperimentRequest

    trainer = _SpyTrainer(MockTrainer(scenario=MockScenario.PASS))
    judge = _SpyJudge(MockJudge(scenario=MockScenario.PASS))
    ctrl = AgentController(valid_agent_config, trainer, judge)

    valid_req = make_request("logistic_regression")
    tampered_cases = [
        valid_req.model_copy(update={"campaign_id": "bad campaign with spaces"}),
        valid_req.model_copy(update={"experiment_id": "../bad"}),
        valid_req.model_copy(update={"attempt": -5}),
        ExperimentRequest.model_construct(
            campaign_id="camp-valid-001",
            experiment_id="CON.txt",
            attempt=1,
        ),
        "not-an-experiment-request",
        None,
    ]

    for bad_req in tampered_cases:
        outcome = ctrl.run_single_candidate(bad_req)  # type: ignore[arg-type]
        assert outcome.execution_status == ExecutionOutcomeStatus.INVALID_REQUEST
        assert outcome.validated_identity is False
        assert outcome.trainer_invocation_count == 0
        assert outcome.judge_invocation_count == 0
        assert outcome.error_details is not None
        if bad_req is tampered_cases[3]:
            # Valid campaign_id preserved while invalid experiment_id set to None
            assert outcome.campaign_id == "camp-valid-001"
            assert outcome.experiment_id is None
    assert len(trainer.calls) == 0
    assert len(judge.calls) == 0
