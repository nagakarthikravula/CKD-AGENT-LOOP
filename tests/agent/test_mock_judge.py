"""Stage D3: Independent MockJudge verification tests."""

from __future__ import annotations

from pydantic import ValidationError
import pytest

from agent.mock_contracts import MockJudgeRequest, MockJudgeVerdict, MockScenario
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request


def _make_judge_req(*, score: float | None = 0.85, exp_id: str = "exp-mock-judge-01") -> MockJudgeRequest:
    trainer = MockTrainer(scenario=MockScenario.PASS)
    req = build_synthetic_experiment_request(experiment_id=exp_id)
    res = trainer.train_candidate(req)
    assert res.cv_metrics is not None
    assert res.cv_summary is not None
    assert res.artifact_manifest is not None
    return MockJudgeRequest(
        campaign_id=res.campaign_id,
        experiment_id=res.experiment_id,
        attempt=res.attempt,
        artifact_id=res.artifact_manifest.artifact_id,
        model_type=res.model_type,
        optimization_score=score,
        cv_metrics=res.cv_metrics,
        cv_summary=res.cv_summary,
        artifact_uri=res.artifact_manifest.artifact_uri,
        provenance_sha256=res.artifact_manifest.provenance_sha256,
        warnings=res.warnings,
    )


@pytest.mark.parametrize(
    "scenario,expected_verdict,expected_code",
    [
        (MockScenario.PASS, MockJudgeVerdict.PASS, "MOCK_SCENARIO_PASS"),
        (MockScenario.FAIL, MockJudgeVerdict.FAIL, "MOCK_SCENARIO_FAIL"),
        (MockScenario.INCONCLUSIVE, MockJudgeVerdict.INCONCLUSIVE, "MOCK_SCENARIO_INCONCLUSIVE"),
    ],
)
def test_mock_judge_scenarios_and_safeguards(scenario, expected_verdict, expected_code):
    jr = _make_judge_req()
    feedback = MockJudge(scenario=scenario).evaluate_candidate(jr)
    assert feedback.verdict == expected_verdict
    assert expected_code in feedback.mock_feedback_codes
    assert feedback.execution_mode == "mock"
    assert feedback.synthetic is True
    assert feedback.independent_production_approval is False
    assert feedback.final_evaluation_performed is False
    assert feedback.campaign_id == jr.campaign_id
    assert feedback.experiment_id == jr.experiment_id
    assert feedback.attempt == jr.attempt


def test_mock_judge_undefined_objective_returns_inconclusive_even_on_pass():
    jr = _make_judge_req(score=None)
    feedback = MockJudge(scenario=MockScenario.PASS).evaluate_candidate(jr)
    assert feedback.verdict == MockJudgeVerdict.INCONCLUSIVE
    assert "MOCK_UNDEFINED_PRIMARY_OBJECTIVE" in feedback.mock_feedback_codes


def test_mock_judge_rejects_failed_or_missing_evidence_payloads():
    jr = _make_judge_req()
    bad_status = jr.model_dump(mode="json")
    bad_status["candidate_status"] = "FAILED"
    with pytest.raises(ValidationError):
        MockJudgeRequest.model_validate(bad_status)

    missing_summary = jr.model_dump(mode="json")
    del missing_summary["cv_summary"]
    with pytest.raises(ValidationError):
        MockJudgeRequest.model_validate(missing_summary)
