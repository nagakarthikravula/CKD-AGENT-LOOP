"""Independent synthetic final operator for Phase 11 mock authorization & revocation.

NOTE: Local Python class/module separation simulates role boundaries and does NOT
establish production authentication or OS/network access control.
"""

from __future__ import annotations

from datetime import datetime
import hashlib

from agent.config import AgentConfig, ensure_execution_mode_supported
from agent.final_approval.authorization import build_mock_final_authorization
from agent.final_approval.models import (
    MockFinalAuthorization,
    MockFinalExecutionClaim,
    SYNTHETIC_FINAL_POLICY_VERSION,
    SYNTHETIC_FINAL_PROTOCOL_VERSION,
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
    SyntheticHoldoutSpec,
)
from agent.final_approval.repository import FinalApprovalRepository
from agent.mock_contracts import SYNTHETIC_DATASET_SHA256
from agent.orchestration.models import DevelopmentHandoverPackage
from agent.registry import CampaignRegistry
from shared.validators import validate_identifier


class MockIndependentOperator:
    """Explicitly separate synthetic operator authority (never exposed on FinalApprovalService)."""

    def __init__(
        self,
        *,
        config: AgentConfig,
        campaign_registry: CampaignRegistry,
        operator_id: str = "mock-operator-m3-001",
    ) -> None:
        ensure_execution_mode_supported(config)
        self.config = AgentConfig.model_validate(config.model_dump())
        self.campaign_registry = campaign_registry
        self.repository = FinalApprovalRepository(campaign_registry)
        self.operator_id = validate_identifier(operator_id)

    def register_synthetic_holdout(
        self,
        *,
        canonical_holdout_id: str,
        synthetic_dataset_lineage: str | None = None,
        expected_dataset_fingerprint: str = SYNTHETIC_DATASET_SHA256,
        aliases: tuple[str, ...] = (),
    ) -> tuple[SyntheticHoldoutSpec, bool]:
        """Operator-only trusted registration of an immutable synthetic holdout identity."""

        ensure_execution_mode_supported(self.config)
        canon_id = validate_identifier(canonical_holdout_id)
        lineage = synthetic_dataset_lineage or hashlib.sha256(
            f"synthetic-holdout-lineage:{canon_id}".encode("utf-8")
        ).hexdigest()
        return self.repository.register_synthetic_holdout_atomically(
            operator_id=self.operator_id,
            canonical_holdout_id=canon_id,
            synthetic_dataset_lineage=lineage,
            expected_dataset_fingerprint=expected_dataset_fingerprint,
            aliases=aliases,
        )

    def register_holdout_alias(
        self,
        *,
        canonical_holdout_id: str,
        alias_label: str,
    ) -> SyntheticHoldoutSpec:
        """Operator-only registration of an additional label sharing the canonical holdout allowance."""

        ensure_execution_mode_supported(self.config)
        return self.repository.register_holdout_alias_atomically(
            operator_id=self.operator_id,
            canonical_holdout_id=canonical_holdout_id,
            alias_label=alias_label,
        )

    def confirm_execution_inactivity(
        self,
        *,
        campaign_id: str,
        reason: str,
        evaluation_op_id: str | None = None,
        verified_worker_inactive: bool = False,
        now_utc: datetime | None = None,
    ) -> MockFinalExecutionClaim:
        """Operator-only inactivity attestation fencing active/stale RUNNING worker prior to reconciliation."""

        ensure_execution_mode_supported(self.config)
        return self.repository.confirm_execution_inactivity_atomically(
            operator_id=self.operator_id,
            campaign_id=campaign_id,
            reason=reason,
            evaluation_op_id=evaluation_op_id,
            verified_worker_inactive=verified_worker_inactive,
            now_utc=now_utc,
        )

    def issue_authorization(
        self,
        *,
        campaign_id: str,
        handover: DevelopmentHandoverPackage | None = None,
        synthetic_holdout_id: str = SYNTHETIC_HOLDOUT_ID_DEFAULT,
        synthetic_final_protocol_version: str = SYNTHETIC_FINAL_PROTOCOL_VERSION,
        synthetic_final_policy_version: str = SYNTHETIC_FINAL_POLICY_VERSION,
    ) -> tuple[MockFinalAuthorization, bool]:
        """Independently verify all 12 preconditions & persist durable MockFinalAuthorization."""

        ensure_execution_mode_supported(self.config)
        cid = validate_identifier(campaign_id)
        hid = validate_identifier(synthetic_holdout_id)

        return self.repository.persist_authorization_atomically(
            config=self.config,
            campaign_id=cid,
            synthetic_holdout_id=hid,
            synthetic_final_protocol_version=synthetic_final_protocol_version,
            synthetic_final_policy_version=synthetic_final_policy_version,
            handover=handover,
            build_auth_fn=lambda freeze, revision, canon_id, lineage: build_mock_final_authorization(
                freeze=freeze,
                operator_id=self.operator_id,
                synthetic_holdout_id=hid,
                canonical_holdout_id=canon_id,
                synthetic_dataset_lineage=lineage,
                synthetic_final_protocol_version=synthetic_final_protocol_version,
                synthetic_final_policy_version=synthetic_final_policy_version,
                revision=revision,
            ),
        )

    def revoke_authorization(
        self,
        *,
        campaign_id: str,
        authorization_id: str,
        reason: str,
    ) -> MockFinalAuthorization:
        """Revoke an unused authorization strictly prior to allowance reservation."""

        ensure_execution_mode_supported(self.config)
        return self.repository.revoke_authorization_atomically(
            campaign_id=campaign_id,
            authorization_id=authorization_id,
            reason=reason,
        )
