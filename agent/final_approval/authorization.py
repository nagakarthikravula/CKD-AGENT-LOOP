"""Phase 11 independent synthetic authorization preconditions and record builder."""

from __future__ import annotations

import json
import sqlite3

from agent.config import AgentConfig, ExecutionMode, ensure_execution_mode_supported
from agent.errors import FinalAuthorizationError, FinalHoldoutRegistryError, IntegrityIncidentError
from agent.final_approval.holdout_registry import resolve_trusted_holdout_in_tx
from agent.final_approval.models import (
    FINAL_AUTHORIZATION_SCHEMA_VERSION,
    FinalAuthorizationState,
    MockFinalAuthorization,
    SYNTHETIC_FINAL_CONTRACT_VERSION,
    SYNTHETIC_FINAL_POLICY_VERSION,
    SYNTHETIC_FINAL_PROTOCOL_VERSION,
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
    SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT,
    compute_allowance_namespace_digest,
    compute_authorization_digest,
    compute_authorization_intent_digest,
    compute_holdout_allowance_key,
)
from agent.orchestration.handover import (
    evaluate_handover_readiness,
    verify_development_handover_integrity,
)
from agent.orchestration.models import DevelopmentHandoverPackage
from agent.registry import CampaignRegistry, utc_now_iso
from agent.registry_models import UNRESOLVED_ATTEMPT_STATES
from agent.selection.models import (
    ExpectedEvaluationPlan,
    FrozenChampionRecord,
    SelectionDecisionRecord,
    SelectionOutcomeStatus,
    SyntheticEvidenceSetRecord,
)
from agent.selection.verification import verify_freeze_integrity
from shared.validators import validate_identifier


def verify_authorization_preconditions_in_tx(
    conn: sqlite3.Connection,
    *,
    config: AgentConfig,
    campaign_registry: CampaignRegistry,
    campaign_id: str,
    synthetic_holdout_id: str = SYNTHETIC_HOLDOUT_ID_DEFAULT,
    synthetic_final_protocol_version: str = SYNTHETIC_FINAL_PROTOCOL_VERSION,
    synthetic_final_policy_version: str = SYNTHETIC_FINAL_POLICY_VERSION,
    handover: DevelopmentHandoverPackage | None = None,
    ignore_existing_active_auth_id: str | None = None,
) -> tuple[FrozenChampionRecord, str, str, str, str]:
    """Verify all Section 11 preconditions inside SQLite transaction.

    Returns `(freeze, canonical_holdout_id, synthetic_dataset_lineage, allowance_key, ns_digest)`.
    """

    # Precondition 11: Synthetic execution mode
    ensure_execution_mode_supported(config)
    if config.project.execution_mode != ExecutionMode.MOCK:
        raise FinalAuthorizationError("Final authorization requires execution_mode == MOCK")

    cid = validate_identifier(campaign_id)
    hid = validate_identifier(synthetic_holdout_id)

    # Preconditions 1-4: Existing campaign, permanent closure, no unresolved Trainer execution, no integrity block
    camp_row = conn.execute(
        "SELECT * FROM campaigns WHERE campaign_id = ?;",
        (cid,),
    ).fetchone()
    if camp_row is None:
        raise FinalAuthorizationError(f"Campaign {cid!r} does not exist")
    camp = campaign_registry.backend.row_to_campaign(camp_row)
    if camp.blocked_integrity:
        raise IntegrityIncidentError(
            f"Campaign {cid!r} has an active integrity block preventing final authorization"
        )
    if not camp.optimization_closed:
        raise FinalAuthorizationError(f"Campaign {cid!r} optimization is not permanently closed")

    attempt_rows = conn.execute(
        "SELECT * FROM execution_attempts WHERE campaign_id = ?;",
        (cid,),
    ).fetchall()
    for arow in attempt_rows:
        att = campaign_registry.backend.row_to_attempt(arow)
        if att.attempt_state in UNRESOLVED_ATTEMPT_STATES:
            raise FinalAuthorizationError(
                f"Campaign {cid!r} has unresolved Trainer execution {att.reservation_id!r}"
            )

    # Preconditions 5-10: Handover, plan, closed evidence set, eligible selection decision, freeze & freeze integrity
    cls_row = conn.execute(
        "SELECT record_json FROM closure_records WHERE campaign_id = ?;",
        (cid,),
    ).fetchone()
    if cls_row is None:
        raise FinalAuthorizationError(f"Campaign {cid!r} lacks OptimizationClosureRecord")

    plan_row = conn.execute(
        "SELECT record_json FROM expected_evaluation_plans WHERE campaign_id = ?;",
        (cid,),
    ).fetchone()
    if plan_row is None:
        raise FinalAuthorizationError(f"Campaign {cid!r} lacks ExpectedEvaluationPlan")
    plan = ExpectedEvaluationPlan.model_validate_json(plan_row["record_json"])

    es_row = conn.execute(
        "SELECT record_json FROM selection_evidence_sets WHERE campaign_id = ?;",
        (cid,),
    ).fetchone()
    if es_row is None:
        raise FinalAuthorizationError(f"Campaign {cid!r} lacks SyntheticEvidenceSetRecord")
    es = SyntheticEvidenceSetRecord.model_validate_json(es_row["record_json"])
    if not es.is_closed or es.plan_digest != plan.plan_digest:
        raise FinalAuthorizationError(
            f"Campaign {cid!r} evidence set is incomplete or not closed against expected evaluation plan"
        )

    sel_row = conn.execute(
        """
        SELECT record_json FROM selection_decisions
        WHERE campaign_id = ? AND evidence_set_id = ? AND handover_digest = ?
        ORDER BY rowid DESC LIMIT 1;
        """,
        (cid, es.evidence_set_id, es.handover_digest),
    ).fetchone()
    if sel_row is None:
        raise FinalAuthorizationError(f"Campaign {cid!r} lacks SelectionDecisionRecord")
    sel = SelectionDecisionRecord.model_validate_json(sel_row["record_json"])
    if sel.selection_outcome not in (
        SelectionOutcomeStatus.CHAMPION_SELECTED,
        SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN,
    ) or sel.selected_experiment_id is None:
        raise FinalAuthorizationError(
            f"Campaign {cid!r} has no eligible champion (outcome={sel.selection_outcome.value}); authorization denied"
        )

    freeze_row = conn.execute(
        "SELECT record_json FROM frozen_champions WHERE campaign_id = ?;",
        (cid,),
    ).fetchone()
    if freeze_row is None:
        raise FinalAuthorizationError(
            f"Campaign {cid!r} has no immutable FrozenChampionRecord; authorization denied"
        )
    try:
        freeze = FrozenChampionRecord.model_validate_json(freeze_row["record_json"])
        freeze = verify_freeze_integrity(freeze, campaign_registry=campaign_registry)
    except Exception as exc:
        raise FinalAuthorizationError(
            f"FrozenChampionRecord integrity verification failed for {cid!r}: {exc}"
        ) from exc

    if handover is not None:
        verified_ho = verify_development_handover_integrity(
            handover,
            campaign_registry=campaign_registry,
        )
        if verified_ho.handover_digest != freeze.handover_digest:
            raise FinalAuthorizationError(
                "DevelopmentHandoverPackage handover_digest disagrees with FrozenChampionRecord"
            )
    else:
        from agent.optimization.trial_registry import OptunaTrialRegistry

        ready, reason = evaluate_handover_readiness(
            campaign_registry,
            OptunaTrialRegistry(campaign_registry),
            cid,
        )
        if not ready:
            raise FinalAuthorizationError(
                f"Campaign {cid!r} development handover readiness check failed: {reason}"
            )

    # Precondition 12: Trusted synthetic holdout resolution & no prior allowance
    resolved_spec = resolve_trusted_holdout_in_tx(
        conn,
        requested_holdout_id=hid,
        dataset_fingerprint=freeze.dataset_fingerprint,
    )
    canon_id = resolved_spec.canonical_holdout_id
    lineage = resolved_spec.synthetic_dataset_lineage
    allowance_key = compute_holdout_allowance_key(
        canon_id,
        synthetic_dataset_lineage=lineage,
    )
    ns_digest = compute_allowance_namespace_digest(
        synthetic_holdout_id=hid,
        canonical_holdout_id=canon_id,
        synthetic_dataset_lineage=lineage,
        dataset_fingerprint=freeze.dataset_fingerprint,
        split_manifest_id=freeze.split_manifest_id,
        synthetic_final_protocol_version=synthetic_final_protocol_version,
        synthetic_final_policy_version=synthetic_final_policy_version,
    )
    allow_row = conn.execute(
        """
        SELECT campaign_id, allowance_status, authorization_id, synthetic_holdout_id, historical_unverified
        FROM synthetic_holdout_allowances
        WHERE allowance_key = ?
           OR canonical_holdout_id = ?
           OR synthetic_dataset_lineage = ?
           OR LOWER(synthetic_holdout_id) IN (?, ?);
        """,
        (allowance_key, canon_id, lineage, hid.casefold(), canon_id.casefold()),
    ).fetchone()
    if allow_row is not None and allow_row["authorization_id"] != ignore_existing_active_auth_id:
        raise FinalAuthorizationError(
            f"Protected synthetic holdout {canon_id!r} (requested={hid!r}) allowance is already "
            f"{allow_row['allowance_status']} (campaign={allow_row['campaign_id']!r}); authorization denied"
        )

    return freeze, canon_id, lineage, allowance_key, ns_digest


def build_mock_final_authorization(
    *,
    freeze: FrozenChampionRecord,
    operator_id: str,
    synthetic_holdout_id: str = SYNTHETIC_HOLDOUT_ID_DEFAULT,
    canonical_holdout_id: str | None = None,
    synthetic_dataset_lineage: str = SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT,
    synthetic_final_protocol_version: str = SYNTHETIC_FINAL_PROTOCOL_VERSION,
    synthetic_final_policy_version: str = SYNTHETIC_FINAL_POLICY_VERSION,
    revision: int = 1,
    authorized_at_utc: str | None = None,
) -> MockFinalAuthorization:
    """Build immutable operator-signed MockFinalAuthorization bound to verified freeze & allowance."""

    op_id = validate_identifier(operator_id)
    hid = validate_identifier(synthetic_holdout_id)
    canon_id = validate_identifier(canonical_holdout_id or hid)
    allowance_key = compute_holdout_allowance_key(
        canon_id,
        synthetic_dataset_lineage=synthetic_dataset_lineage,
    )
    ns_digest = compute_allowance_namespace_digest(
        synthetic_holdout_id=hid,
        canonical_holdout_id=canon_id,
        synthetic_dataset_lineage=synthetic_dataset_lineage,
        dataset_fingerprint=freeze.dataset_fingerprint,
        split_manifest_id=freeze.split_manifest_id,
        synthetic_final_protocol_version=synthetic_final_protocol_version,
        synthetic_final_policy_version=synthetic_final_policy_version,
    )
    ts = authorized_at_utc or utc_now_iso()
    intent_fields = {
        "synthetic_contract_version": SYNTHETIC_FINAL_CONTRACT_VERSION,
        "authorization_schema_version": FINAL_AUTHORIZATION_SCHEMA_VERSION,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_authorized": False,
        "final_evaluation_performed": False,
        "synthetic_final_authorized": True,
        "campaign_id": freeze.campaign_id,
        "freeze_id": freeze.freeze_id,
        "freeze_digest": freeze.freeze_digest,
        "freeze_intent_digest": freeze.freeze_intent_digest,
        "selected_experiment_id": freeze.selected_experiment_id,
        "selected_model_type": freeze.selected_model_type,
        "selected_attempt": freeze.selected_attempt,
        "selected_experiment_signature": freeze.selected_experiment_signature,
        "selected_artifact_id": freeze.selected_artifact_id,
        "artifact_sha256": freeze.artifact_sha256,
        "provenance_sha256": freeze.provenance_sha256,
        "baseline_experiment_id": freeze.baseline_experiment_id,
        "baseline_model_type": freeze.baseline_model_type,
        "baseline_attempt": freeze.baseline_attempt,
        "baseline_experiment_signature": freeze.baseline_experiment_signature,
        "baseline_artifact_id": freeze.baseline_artifact_id,
        "baseline_artifact_sha256": freeze.baseline_artifact_sha256,
        "baseline_provenance_sha256": freeze.baseline_provenance_sha256,
        "dataset_fingerprint": freeze.dataset_fingerprint,
        "split_manifest_id": freeze.split_manifest_id,
        "handover_package_id": freeze.handover_package_id,
        "handover_digest": freeze.handover_digest,
        "closure_id": freeze.closure_id,
        "evaluation_plan_id": freeze.evaluation_plan_id,
        "plan_digest": freeze.plan_digest,
        "evidence_set_id": freeze.evidence_set_id,
        "evidence_set_digest": freeze.evidence_set_digest,
        "selection_id": freeze.selection_id,
        "selection_digest": freeze.selection_digest,
        "canonical_holdout_id": canon_id,
        "synthetic_dataset_lineage": synthetic_dataset_lineage,
        "synthetic_holdout_id": hid,
        "allowance_key": allowance_key,
        "allowance_namespace_digest": ns_digest,
        "synthetic_final_protocol_version": synthetic_final_protocol_version,
        "synthetic_final_policy_version": synthetic_final_policy_version,
        "operator_id": op_id,
    }
    intent_digest = compute_authorization_intent_digest(intent_fields)
    auth_id = (
        f"fauth-{intent_digest[:16]}"
        if revision <= 1
        else f"fauth-{intent_digest[:12]}-r{revision}"
    )
    pre_hash = {
        **intent_fields,
        "authorization_id": auth_id,
        "authorized_at_utc": ts,
        "authorization_intent_digest": intent_digest,
        "authorization_state": FinalAuthorizationState.ISSUED.value,
        "revoked_at_utc": None,
        "revocation_reason": None,
    }
    auth_digest = compute_authorization_digest(pre_hash)
    return MockFinalAuthorization.model_validate(
        {**pre_hash, "authorization_digest": auth_digest}
    )
