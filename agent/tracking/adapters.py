"""Stage 12.1 tracking adapters: NoOpTrackingAdapter and InMemoryFakeTrackingAdapter only.

Zero MLflow imports, zero SQLite connections, zero filesystem I/O, zero network calls.
"""

from __future__ import annotations

from pydantic import ValidationError

from agent.tracking.errors import (
    TrackingErrorCode,
    TrackingOutcome,
    TrackingSeverity,
    build_safe_diagnostic,
    sanitize_unexpected_error,
)
from agent.tracking.models import (
    AttemptTrackingPayload,
    CampaignMetadataProjection,
    TrackingOperationResult,
)


class NoOpTrackingAdapter:
    """Default disabled tracking adapter performing zero I/O and returning NOT_SUBMITTED."""

    def record_campaign_metadata(
        self,
        metadata: CampaignMetadataProjection,
    ) -> TrackingOperationResult:
        return TrackingOperationResult(
            outcome=TrackingOutcome.NOT_SUBMITTED,
            synthetic=True,
            disabled=True,
            recorded_count=0,
            diagnostic=None,
        )

    def record_attempt_payload(
        self,
        payload: AttemptTrackingPayload,
    ) -> TrackingOperationResult:
        return TrackingOperationResult(
            outcome=TrackingOutcome.NOT_SUBMITTED,
            synthetic=True,
            disabled=True,
            recorded_count=0,
            diagnostic=None,
        )


class InMemoryFakeTrackingAdapter:
    """Test-only in-memory fake TrackingPort (NOT a real MLflow or durable backend).

    Stores defensive frozen copies of strictly validated projection DTOs in instance memory.
    Zero global mutable state, zero retries, zero durable run mappings.
    """

    def __init__(
        self,
        *,
        injected_outcome: TrackingOutcome | None = None,
        injected_error_code: TrackingErrorCode | None = None,
        raise_unexpected: bool = False,
    ) -> None:
        self._campaigns: list[CampaignMetadataProjection] = []
        self._attempts: list[AttemptTrackingPayload] = []
        self._injected_outcome = injected_outcome
        self._injected_error_code = injected_error_code
        self._raise_unexpected = raise_unexpected

    @property
    def recorded_campaigns(self) -> tuple[CampaignMetadataProjection, ...]:
        """Return an immutable snapshot of defensive campaign metadata copies."""

        return tuple(
            CampaignMetadataProjection.model_validate(item.model_dump(mode="python"))
            for item in self._campaigns
        )

    @property
    def recorded_attempts(self) -> tuple[AttemptTrackingPayload, ...]:
        """Return an immutable snapshot of defensive attempt payload copies."""

        return tuple(
            AttemptTrackingPayload.model_validate(item.model_dump(mode="python"))
            for item in self._attempts
        )

    def _maybe_fault(self) -> TrackingOperationResult | None:
        if self._raise_unexpected:
            return TrackingOperationResult(
                outcome=TrackingOutcome.UNKNOWN_OUTCOME,
                synthetic=True,
                disabled=False,
                recorded_count=0,
                diagnostic=sanitize_unexpected_error(retry_class=TrackingOutcome.UNKNOWN_OUTCOME),
            )
        if self._injected_outcome is not None and self._injected_outcome != TrackingOutcome.CONFIRMED_SUCCESS:
            code = self._injected_error_code or (
                TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS
                if self._injected_outcome == TrackingOutcome.UNKNOWN_OUTCOME
                else TrackingErrorCode.TRK_IDENTITY_CONFLICT
                if self._injected_outcome == TrackingOutcome.CONFLICT
                else TrackingErrorCode.TRK_BACKEND_UNAVAILABLE
            )
            return TrackingOperationResult(
                outcome=self._injected_outcome,
                synthetic=True,
                disabled=False,
                recorded_count=0,
                diagnostic=build_safe_diagnostic(
                    code,
                    severity=TrackingSeverity.WARNING if self._injected_outcome == TrackingOutcome.UNKNOWN_OUTCOME else TrackingSeverity.ERROR,
                    retry_class=self._injected_outcome,
                ),
            )
        return None

    def record_campaign_metadata(
        self,
        metadata: CampaignMetadataProjection,
    ) -> TrackingOperationResult:
        if type(metadata) is not CampaignMetadataProjection:
            return TrackingOperationResult(
                outcome=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
                synthetic=True,
                disabled=False,
                recorded_count=0,
                diagnostic=build_safe_diagnostic(
                    TrackingErrorCode.TRK_PRIVACY_REJECTED,
                    severity=TrackingSeverity.ERROR,
                    retry_class=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
                ),
            )
        try:
            checked = CampaignMetadataProjection.model_validate(metadata.model_dump(mode="python"))
        except (ValidationError, ValueError, TypeError):
            return TrackingOperationResult(
                outcome=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
                synthetic=True,
                disabled=False,
                recorded_count=0,
                diagnostic=build_safe_diagnostic(
                    TrackingErrorCode.TRK_PRIVACY_REJECTED,
                    severity=TrackingSeverity.ERROR,
                    retry_class=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
                ),
            )
        fault = self._maybe_fault()
        if fault is not None:
            return fault
        self._campaigns.append(checked)
        return TrackingOperationResult(
            outcome=TrackingOutcome.CONFIRMED_SUCCESS,
            synthetic=True,
            disabled=False,
            recorded_count=1,
            diagnostic=None,
        )

    def record_attempt_payload(
        self,
        payload: AttemptTrackingPayload,
    ) -> TrackingOperationResult:
        if type(payload) is not AttemptTrackingPayload:
            return TrackingOperationResult(
                outcome=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
                synthetic=True,
                disabled=False,
                recorded_count=0,
                diagnostic=build_safe_diagnostic(
                    TrackingErrorCode.TRK_PRIVACY_REJECTED,
                    severity=TrackingSeverity.ERROR,
                    retry_class=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
                ),
            )
        try:
            checked = AttemptTrackingPayload.model_validate(payload.model_dump(mode="python"))
        except (ValidationError, ValueError, TypeError):
            return TrackingOperationResult(
                outcome=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
                synthetic=True,
                disabled=False,
                recorded_count=0,
                diagnostic=build_safe_diagnostic(
                    TrackingErrorCode.TRK_PRIVACY_REJECTED,
                    severity=TrackingSeverity.ERROR,
                    retry_class=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
                ),
            )
        fault = self._maybe_fault()
        if fault is not None:
            return fault
        self._attempts.append(checked)
        return TrackingOperationResult(
            outcome=TrackingOutcome.CONFIRMED_SUCCESS,
            synthetic=True,
            disabled=False,
            recorded_count=1,
            diagnostic=None,
        )
