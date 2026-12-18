"""Port abstractions separating Agent orchestration from Trainer and Judge implementations.

Production adapters (`agent.adapters`) are deferred until Member 1 and Member 3
integration phases; mock execution never imports production Trainer/Judge modules.
"""

from __future__ import annotations

from typing import NoReturn, Protocol, runtime_checkable

from agent.errors import ProductionModeUnsupportedError
from agent.mock_contracts import MockJudgeFeedback, MockJudgeRequest
from shared.schemas import CandidateResult, ExperimentRequest


@runtime_checkable
class TrainerPort(Protocol):
    """Boundary port through which the Agent invokes candidate training."""

    def train_candidate(
        self,
        request: ExperimentRequest,
    ) -> CandidateResult:
        """Execute a validated ExperimentRequest and return a CandidateResult."""
        ...


@runtime_checkable
class MockJudgePort(Protocol):
    """Replaceable mock-facing Judge boundary isolated from shared authoritative schemas."""

    def evaluate_candidate(
        self,
        request: MockJudgeRequest,
    ) -> MockJudgeFeedback:
        """Evaluate synthetic candidate evidence and return mock-only feedback."""
        ...


def reject_production_final_evaluation(*_args: object, **_kwargs: object) -> NoReturn:
    """Explicitly reject any attempt to invoke final evaluation in Phase 3-4."""

    raise ProductionModeUnsupportedError(
        "Production final evaluation authorization and Member 3 Judge adapter are not implemented in Phase 3-4."
    )
