"""Phase 9 bounded autonomous campaign orchestration package."""

from __future__ import annotations

from agent.orchestration.controller import AutonomousCampaignController
from agent.orchestration.handover import (
    TERMINAL_EXPERIMENT_STATES,
    build_verified_development_handover,
    evaluate_handover_readiness,
    verify_development_handover_integrity,
)
from agent.orchestration.lifecycle import (
    derive_lifecycle_state,
    load_closure_record,
    persist_closure_record,
    validate_lifecycle_transition,
)
from agent.orchestration.models import (
    ALLOWED_AUTONOMOUS_TRANSITIONS,
    HANDOVER_DIGEST_ALGORITHM,
    HANDOVER_DIGEST_SCOPE,
    HANDOVER_SCHEMA_VERSION,
    AutonomousCampaignSummary,
    AutonomousLifecycleState,
    AutonomousRunResult,
    AutonomousStepOutcome,
    DevelopmentCandidateSummary,
    DevelopmentHandoverPackage,
    HandoverTrialBindingSummary,
    OptimizationClosureRecord,
    compute_handover_package_digest,
    compute_handover_package_preimage,
)

__all__ = [
    "ALLOWED_AUTONOMOUS_TRANSITIONS",
    "AutonomousCampaignController",
    "AutonomousCampaignSummary",
    "AutonomousLifecycleState",
    "AutonomousRunResult",
    "AutonomousStepOutcome",
    "DevelopmentCandidateSummary",
    "DevelopmentHandoverPackage",
    "HANDOVER_DIGEST_ALGORITHM",
    "HANDOVER_DIGEST_SCOPE",
    "HANDOVER_SCHEMA_VERSION",
    "HandoverTrialBindingSummary",
    "OptimizationClosureRecord",
    "TERMINAL_EXPERIMENT_STATES",
    "build_verified_development_handover",
    "compute_handover_package_digest",
    "compute_handover_package_preimage",
    "derive_lifecycle_state",
    "evaluate_handover_readiness",
    "load_closure_record",
    "persist_closure_record",
    "validate_lifecycle_transition",
    "verify_development_handover_integrity",
]
