"""Phase 7 persistent Optuna study management, reconciliation, and bounded driver."""

from agent.optimization.optimizer import MockOptimizationDriver
from agent.optimization.reconciliation import (
    extract_valid_oof_auroc,
    reconcile_campaign_and_study,
)
from agent.optimization.study_manager import OptunaStudyManager, make_study_name
from agent.optimization.trial_models import (
    ObjectiveExtractionResult,
    OptimizationReconciliationReport,
    OptimizationRunSummary,
    OptimizationStepResult,
    OptunaStudyRecord,
    OptunaTrialBindingRecord,
    TERMINAL_BINDING_STATES,
    TrialLifecycleState,
)
from agent.optimization.trial_registry import OptunaTrialRegistry

__all__ = [
    "MockOptimizationDriver",
    "ObjectiveExtractionResult",
    "OptimizationReconciliationReport",
    "OptimizationRunSummary",
    "OptimizationStepResult",
    "OptunaStudyManager",
    "OptunaStudyRecord",
    "OptunaTrialBindingRecord",
    "OptunaTrialRegistry",
    "TERMINAL_BINDING_STATES",
    "TrialLifecycleState",
    "extract_valid_oof_auroc",
    "make_study_name",
    "reconcile_campaign_and_study",
]
