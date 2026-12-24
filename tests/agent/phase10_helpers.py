"""Shared test helpers for Phase 10 synthetic champion selection & freeze tests."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from agent.config import AgentConfig
from agent.mock_contracts import (
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    MockScenario,
    SyntheticRuntimeFacts,
)
from agent.mocks.selection_judge import MockSelectionJudge, make_synthetic_validation_feedback
from agent.mocks.trainer import MockTrainer
from agent.orchestration.controller import AutonomousCampaignController
from agent.orchestration.models import DevelopmentHandoverPackage
from agent.registry import CampaignRegistry
from agent.registry_models import ExperimentCategory, LogicalExperimentState
from agent.selection.models import (
    ExpectedEvaluationPlan,
    FrozenChampionRecord,
    PlannedCandidateBinding,
    SelectionCandidateEvidence,
    SelectionInputSnapshot,
    SelectionMetricEvidence,
    SyntheticEvaluationStatus,
    SyntheticEvidenceSetRecord,
    SyntheticFeedbackAdapter,
    SyntheticValidationFeedback,
    SyntheticValidationVerdict,
    canonical_json_sha256,
    compute_evaluation_plan_digest,
    compute_evaluation_plan_intent_digest,
    compute_synthetic_feedback_digest,
)
from agent.selection.service import SelectionService
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from shared.constants import EVALUATION_PROTOCOL_VERSION, TRAINING_PROTOCOL_VERSION


def sha256_hex(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def make_candidate_evidence(
    experiment_id: str,
    *,
    model_type: str = "random_forest",
    category: ExperimentCategory = ExperimentCategory.OPTIMIZED,
    logical_state: LogicalExperimentState = LogicalExperimentState.SUCCEEDED,
    attempt: int = 1,
    oof_auroc: float = 0.85,
    average_precision: float | None = 0.82,
    brier_score: float | None = 0.14,
    recall: float | None = 0.80,
    fold_auroc_std: float | None = 0.02,
    include_metrics: bool = True,
) -> SelectionCandidateEvidence:
    metrics = (
        SelectionMetricEvidence(
            oof_auroc=oof_auroc,
            average_precision=average_precision,
            brier_score=brier_score,
            recall=recall,
            fold_auroc_std=fold_auroc_std,
        )
        if include_metrics and logical_state == LogicalExperimentState.SUCCEEDED
        else None
    )
    return SelectionCandidateEvidence(
        experiment_id=experiment_id,
        model_type=model_type,
        category=category,
        logical_state=logical_state,
        attempt=attempt,
        artifact_id=f"art-{experiment_id}",
        artifact_uri=f"artifacts/mock/{experiment_id}/model.joblib",
        artifact_sha256=sha256_hex(f"artsha-{experiment_id}-{attempt}"),
        provenance_sha256=sha256_hex(f"provsha-{experiment_id}-{attempt}"),
        experiment_signature=sha256_hex(f"sig-{experiment_id}"),
        metrics=metrics,
    )


def make_synthetic_snapshot(
    campaign_id: str = "camp-p10-unit-001",
    *,
    candidates: tuple[SelectionCandidateEvidence, ...] | None = None,
    baseline: SelectionCandidateEvidence | None = None,
) -> SelectionInputSnapshot:
    base = baseline or make_candidate_evidence(
        f"exp-{campaign_id}-baseline",
        model_type="dummy_prior",
        category=ExperimentCategory.BASELINE,
        oof_auroc=0.50,
    )
    opts = candidates or (
        make_candidate_evidence(f"exp-{campaign_id}-opt-1", model_type="logistic_regression", oof_auroc=0.81),
        make_candidate_evidence(f"exp-{campaign_id}-opt-2", model_type="random_forest", oof_auroc=0.86),
    )
    raw = {
        "snapshot_id": f"snap-{campaign_id}",
        "campaign_id": campaign_id,
        "execution_mode": "mock",
        "synthetic": True,
        "handover_package_id": f"handover-{campaign_id}",
        "handover_schema_version": "1.1.0",
        "handover_digest": sha256_hex(f"handover-{campaign_id}"),
        "closure_id": f"cls-{campaign_id}",
        "policy_sha256": sha256_hex(f"policy-{campaign_id}"),
        "dataset_fingerprint": SYNTHETIC_DATASET_SHA256,
        "split_manifest_id": SYNTHETIC_SPLIT_MANIFEST_SHA256,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "training_protocol_version": TRAINING_PROTOCOL_VERSION,
        "baseline_candidate": base.model_dump(mode="json"),
        "optimized_candidates": [c.model_dump(mode="json") for c in opts],
    }
    ev_digest = canonical_json_sha256(raw)
    return SelectionInputSnapshot.model_validate({**raw, "selection_evidence_digest": ev_digest})


def make_plan_for_snapshot(
    snapshot: SelectionInputSnapshot,
    *,
    expected_ids: tuple[str, ...] | None = None,
    require_baseline_validation_feedback: bool = False,
) -> ExpectedEvaluationPlan:
    opts = tuple(
        sorted(
            (
                c
                for c in snapshot.optimized_candidates
                if expected_ids is None or c.experiment_id in expected_ids
            ),
            key=lambda c: c.experiment_id,
        )
    )
    base = snapshot.baseline_candidate
    base_b = PlannedCandidateBinding(
        experiment_id=base.experiment_id,
        model_type=base.model_type,
        category=base.category,
        attempt=base.attempt,
        artifact_id=base.artifact_id,
        artifact_uri=base.artifact_uri,
        artifact_sha256=base.artifact_sha256,
        provenance_sha256=base.provenance_sha256,
        experiment_signature=base.experiment_signature,
        oof_auroc=base.metrics.oof_auroc if base.metrics else 0.5,
    )
    cand_bs = tuple(
        PlannedCandidateBinding(
            experiment_id=c.experiment_id,
            model_type=c.model_type,
            category=c.category,
            attempt=c.attempt,
            artifact_id=c.artifact_id,
            artifact_uri=c.artifact_uri,
            artifact_sha256=c.artifact_sha256,
            provenance_sha256=c.provenance_sha256,
            experiment_signature=c.experiment_signature,
            oof_auroc=c.metrics.oof_auroc if c.metrics else 0.5,
        )
        for c in opts
    )
    exp_ids = tuple(b.experiment_id for b in cand_bs)
    core = {
        "plan_schema_version": "1.0.0",
        "plan_id": f"plan-{snapshot.closure_id}",
        "campaign_id": snapshot.campaign_id,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "handover_package_id": snapshot.handover_package_id,
        "handover_digest": snapshot.handover_digest,
        "closure_id": snapshot.closure_id,
        "policy_sha256": snapshot.policy_sha256,
        "dataset_fingerprint": snapshot.dataset_fingerprint,
        "split_manifest_id": snapshot.split_manifest_id,
        "evaluation_protocol_version": snapshot.evaluation_protocol_version,
        "training_protocol_version": snapshot.training_protocol_version,
        "selection_policy_version": snapshot.selection_policy_version,
        "synthetic_validation_policy_version": snapshot.synthetic_validation_policy_version,
        "evaluation_membership_policy_version": "phase10-mock-eval-membership-1.0",
        "candidate_limit": None,
        "require_baseline_validation_feedback": require_baseline_validation_feedback,
        "baseline_binding": base_b.model_dump(mode="json"),
        "expected_candidates": [b.model_dump(mode="json") for b in cand_bs],
        "expected_experiment_ids": list(exp_ids),
    }
    intent_digest = compute_evaluation_plan_intent_digest(core)
    pre_d = {**core, "plan_intent_digest": intent_digest, "created_at_utc": "2026-12-17T00:00:00+00:00"}
    return ExpectedEvaluationPlan.model_validate({**pre_d, "plan_digest": compute_evaluation_plan_digest(pre_d)})


def make_evidence_set_for_snapshot(
    snapshot: SelectionInputSnapshot,
    *,
    plan: ExpectedEvaluationPlan | None = None,
    expected_ids: tuple[str, ...] | None = None,
    is_closed: bool = True,
    evidence_set_id: str | None = None,
) -> SyntheticEvidenceSetRecord:
    eff_plan = plan or make_plan_for_snapshot(snapshot, expected_ids=expected_ids)
    ids = eff_plan.expected_experiment_ids
    es_id = evidence_set_id or f"evset-{snapshot.closure_id}"
    raw = {
        "evidence_set_id": es_id,
        "campaign_id": snapshot.campaign_id,
        "evaluation_plan_id": eff_plan.plan_id,
        "plan_digest": eff_plan.plan_digest,
        "handover_package_id": snapshot.handover_package_id,
        "handover_digest": snapshot.handover_digest,
        "closure_id": snapshot.closure_id,
        "expected_experiment_ids": list(ids),
        "is_closed": is_closed,
        "closed_at_utc": "2026-12-17T00:00:00+00:00" if is_closed else None,
        "synthetic": True,
        "created_at_utc": "2026-12-17T00:00:00+00:00",
    }
    digest = canonical_json_sha256(raw)
    return SyntheticEvidenceSetRecord.model_validate({**raw, "evidence_set_digest": digest})


def make_closed_handover_env(
    tmp_path: Path,
    cfg: AgentConfig,
    *,
    campaign_id: str = "camp-p10-int-001",
    steps: int = 4,
    scenario: MockScenario = MockScenario.PASS,
) -> dict[str, Any]:
    """Create a complete persisted, permanently closed Phase 9 campaign + SelectionService."""

    reg_db = tmp_path / "campaigns.sqlite3"
    study_db = tmp_path / "optuna_studies.sqlite3"
    backend = SqliteCampaignRegistry(reg_db)
    reg = CampaignRegistry(backend)
    facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
    trainer = MockTrainer(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs, scenario=scenario)
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=facts,
        optuna_storage_path=study_db,
        campaign_id=campaign_id,
        run_id="run-p10-int-opt",
    )
    ctrl.initialize_campaign()
    ctrl.run_campaign(max_steps=steps, max_no_progress_streak=5)
    ctrl.request_permanent_stop(reason="Closed for Phase 10 selection test")
    handover = ctrl.build_development_handover()
    svc = SelectionService(
        config=cfg,
        campaign_registry=reg,
        trial_registry=ctrl.trial_registry,
        study_manager=ctrl.study_manager,
    )
    return {
        "reg_db": reg_db,
        "study_db": study_db,
        "backend": backend,
        "registry": reg,
        "controller": ctrl,
        "handover": handover,
        "service": svc,
        "judge": MockSelectionJudge(),
    }


def sign_feedback_with_overrides(
    fb: SyntheticValidationFeedback,
    **updates: Any,
) -> SyntheticValidationFeedback:
    data = fb.model_dump(mode="json")
    data.update(updates)
    data["feedback_evidence_digest"] = compute_synthetic_feedback_digest(data)
    return SyntheticValidationFeedback.model_validate(data)
