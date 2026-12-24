"""Backend-independent Stage 12.1 TrackingPort protocol (no MLflow, SQLite, or network)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from agent.tracking.models import (
    AttemptTrackingPayload,
    CampaignMetadataProjection,
    TrackingOperationResult,
)


@runtime_checkable
class TrackingPort(Protocol):
    """Central observational tracking interface accepting strictly pre-projected DTOs.

    Does NOT accept arbitrary dicts, raw source models, binary files, or deferred Stage 12.4
    public terminal observations. Confers zero training, validation, or final-eval authority.
    """

    def record_campaign_metadata(
        self,
        metadata: CampaignMetadataProjection,
    ) -> TrackingOperationResult:
        """Record projected campaign-level synthetic metadata."""

    def record_attempt_payload(
        self,
        payload: AttemptTrackingPayload,
    ) -> TrackingOperationResult:
        """Record projected attempt-level metadata, hyperparameters, dev metrics, and refs."""
