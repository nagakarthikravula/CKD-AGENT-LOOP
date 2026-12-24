"""Boundary ports separating Agent orchestration from synthetic operator and final evaluator."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from agent.final_approval.models import (
    MockFinalAuthorization,
    MockFinalEvaluationRequest,
    MockFinalEvaluationReservation,
    MockPrivateFinalEvaluationRecord,
    MockPublicFinalEvaluationResult,
)
from agent.orchestration.models import DevelopmentHandoverPackage


@runtime_checkable
class SyntheticFinalOperatorPort(Protocol):
    """Explicitly separate independent mock operator boundary for final authorization & revocation."""

    operator_id: str

    def issue_authorization(
        self,
        *,
        campaign_id: str,
        handover: DevelopmentHandoverPackage | None = None,
        synthetic_holdout_id: str = ...,
        synthetic_final_protocol_version: str = ...,
        synthetic_final_policy_version: str = ...,
    ) -> MockFinalAuthorization:
        """Issue and durably persist independent synthetic final evaluation authorization."""
        ...

    def revoke_authorization(
        self,
        *,
        campaign_id: str,
        authorization_id: str,
        reason: str,
    ) -> MockFinalAuthorization:
        """Revoke an unused authorization strictly prior to allowance reservation."""
        ...


@runtime_checkable
class SyntheticFinalEvaluatorPort(Protocol):
    """Narrow isolated mock evaluator port accepting only a durably reserved synthetic request."""

    invocation_count: int

    def evaluate_reserved(
        self,
        *,
        request: MockFinalEvaluationRequest,
        reservation: MockFinalEvaluationReservation,
    ) -> MockPrivateFinalEvaluationRecord:
        """Execute isolated synthetic final evaluation returning private evidence only."""
        ...


@runtime_checkable
class PublicFinalResultPort(Protocol):
    """Public Agent-facing read projection port (never exposes private metrics)."""

    def get_public_result(self, campaign_id: str) -> MockPublicFinalEvaluationResult | None:
        ...
