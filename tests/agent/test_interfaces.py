"""Stage B4-B6: Port protocols, mock contract safeguards, and final eval rejection."""

from __future__ import annotations

from pydantic import ValidationError
import pytest

from agent.errors import ProductionModeUnsupportedError
from agent.interfaces import (
    MockJudgePort,
    TrainerPort,
    reject_production_final_evaluation,
)
from agent.mock_contracts import MockJudgeFeedback, MockJudgeRequest, MockJudgeVerdict
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer
from shared.constants import EVALUATION_PROTOCOL_VERSION


def test_port_protocol_conformance_and_final_eval_rejection():
    trainer = MockTrainer()
    judge = MockJudge()
    assert isinstance(trainer, TrainerPort)
    assert isinstance(judge, MockJudgePort)

    with pytest.raises(ProductionModeUnsupportedError, match="final evaluation"):
        reject_production_final_evaluation("camp-mock-ckd-001")


def test_mock_judge_feedback_requires_mock_prefix_and_isolation_flags():
    valid = MockJudgeFeedback(
        campaign_id="camp-mock-ckd-001",
        experiment_id="exp-mock-001",
        attempt=1,
        artifact_id="art-mock-001",
        candidate_result_reference="camp-mock-ckd-001/exp-mock-001/attempt_001",
        verdict=MockJudgeVerdict.PASS,
        mock_feedback_codes=("MOCK_SCENARIO_PASS",),
        message="Mock only.",
    )
    assert valid.synthetic is True
    assert valid.independent_production_approval is False
    assert valid.final_evaluation_performed is False

    # Non-MOCK prefix rejected
    with pytest.raises(ValidationError, match="MOCK_"):
        MockJudgeFeedback(
            campaign_id="camp-mock-ckd-001",
            experiment_id="exp-mock-001",
            attempt=1,
            artifact_id="art-mock-001",
            candidate_result_reference="camp-mock-ckd-001/exp-mock-001/attempt_001",
            verdict=MockJudgeVerdict.PASS,
            mock_feedback_codes=("APPROVED_FOR_PRODUCTION",),
            message="Bad code.",
        )

    # Cannot flip production approval or final evaluation flags on mock contracts
    with pytest.raises(ValidationError):
        MockJudgeFeedback.model_validate({
            **valid.model_dump(mode="json"),
            "independent_production_approval": True,
        })
    with pytest.raises(ValidationError):
        MockJudgeFeedback.model_validate({
            **valid.model_dump(mode="json"),
            "final_evaluation_performed": True,
        })


def test_mock_judge_request_forbids_production_override():
    trainer = MockTrainer()
    from agent.mocks.trainer import build_synthetic_experiment_request

    req = build_synthetic_experiment_request()
    res = trainer.train_candidate(req)
    assert res.cv_metrics is not None
    assert res.cv_summary is not None
    assert res.artifact_manifest is not None

    jr = MockJudgeRequest(
        campaign_id=res.campaign_id,
        experiment_id=res.experiment_id,
        attempt=res.attempt,
        artifact_id=res.artifact_manifest.artifact_id,
        model_type=res.model_type,
        optimization_score=res.optimization_score,
        cv_metrics=res.cv_metrics,
        cv_summary=res.cv_summary,
        artifact_uri=res.artifact_manifest.artifact_uri,
        provenance_sha256=res.artifact_manifest.provenance_sha256,
        warnings=res.warnings,
    )
    assert jr.execution_mode == "mock"
    assert jr.evaluation_protocol_version if hasattr(jr, "evaluation_protocol_version") else jr.cv_metrics.evaluation_protocol_version == EVALUATION_PROTOCOL_VERSION

    with pytest.raises(ValidationError):
        MockJudgeRequest.model_validate({
            **jr.model_dump(mode="json"),
            "final_evaluation_requested": True,
        })
