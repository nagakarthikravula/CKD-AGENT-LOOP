"""Deterministic independent Mock Judge implementing MockJudgePort for Phase 4."""

from __future__ import annotations

from agent.mock_contracts import (
    MockJudgeFeedback,
    MockJudgeRequest,
    MockJudgeVerdict,
    MockScenario,
)


class MockJudge:
    """Deterministic mock-only Judge separated from MockTrainer and Member 3 policies."""

    def __init__(
        self,
        *,
        scenario: MockScenario = MockScenario.PASS,
    ) -> None:
        self.scenario = scenario

    def evaluate_candidate(self, request: MockJudgeRequest) -> MockJudgeFeedback:
        """Evaluate synthetic candidate evidence and emit mock-only verdict."""

        request = MockJudgeRequest.model_validate(request.model_dump())

        if self.scenario == MockScenario.UNEXPECTED_EXCEPTION:
            raise RuntimeError("Synthetic Judge failure referencing \\\\internal\\share\\restricted.csv")

        ref = f"{request.campaign_id}/{request.experiment_id}/attempt_{request.attempt:03d}"
        exp_id = (
            f"{request.experiment_id}-judge-mismatch"
            if self.scenario == MockScenario.INVALID_IDENTITY
            else request.experiment_id
        )

        if request.optimization_score is None:
            verdict = MockJudgeVerdict.INCONCLUSIVE
            codes = ("MOCK_UNDEFINED_PRIMARY_OBJECTIVE", "MOCK_SCENARIO_INCONCLUSIVE")
            msg = (
                "Mock-only verdict INCONCLUSIVE: primary objective (cv_metrics.auroc) is undefined; "
                "no production approval or final evaluation performed."
            )
        elif self.scenario == MockScenario.FAIL:
            verdict = MockJudgeVerdict.FAIL
            codes = ("MOCK_SCENARIO_FAIL",)
            msg = (
                "Mock-only verdict FAIL for synthetic demonstration; "
                "not an authoritative clinical or Member 3 acceptance decision."
            )
        elif self.scenario in (MockScenario.INCONCLUSIVE, MockScenario.UNDEFINED_AUROC):
            verdict = MockJudgeVerdict.INCONCLUSIVE
            codes = ("MOCK_SCENARIO_INCONCLUSIVE",)
            msg = (
                "Mock-only verdict INCONCLUSIVE for synthetic demonstration; "
                "no production approval or final evaluation performed."
            )
        else:
            verdict = MockJudgeVerdict.PASS
            codes = ("MOCK_SCENARIO_PASS",)
            msg = (
                "Mock-only verdict PASS for synthetic demonstration only; "
                "independent_production_approval=False and final_evaluation_performed=False."
            )

        return MockJudgeFeedback(
            execution_mode="mock",
            synthetic=True,
            independent_production_approval=False,
            final_evaluation_performed=False,
            campaign_id=request.campaign_id,
            experiment_id=exp_id,
            attempt=request.attempt,
            artifact_id=request.artifact_id,
            candidate_result_reference=ref,
            verdict=verdict,
            mock_feedback_codes=codes,
            message=msg,
        )
