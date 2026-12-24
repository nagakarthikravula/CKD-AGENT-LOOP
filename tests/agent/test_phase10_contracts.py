"""Phase 10 contract, handover intake, and non-production safeguard tests."""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError
import pytest

from agent.config import ExecutionMode
from agent.errors import (
    IntegrityIncidentError,
    ProductionModeUnsupportedError,
    SelectionHandoverError,
)
from agent.mocks.selection_judge import make_synthetic_validation_feedback
from agent.orchestration.models import (
    AutonomousLifecycleState,
    DevelopmentHandoverPackage,
    OptimizationClosureRecord,
)
from agent.registry_models import ExperimentCategory, LogicalExperimentState
from agent.selection.models import (
    FREEZE_INTENT_SCHEMA_VERSION,
    FREEZE_SCHEMA_VERSION,
    FrozenChampionRecord,
    SyntheticEvaluationStatus,
    SyntheticFeedbackAdapter,
    SyntheticValidationFeedback,
    SyntheticValidationVerdict,
    compute_freeze_digest,
    compute_freeze_intent_digest,
)
from agent.selection.service import SelectionService
from agent.selection.verification import verify_freeze_integrity
from tests.agent.phase10_helpers import (
    make_candidate_evidence,
    make_closed_handover_env,
    make_evidence_set_for_snapshot,
    make_plan_for_snapshot,
    make_synthetic_snapshot,
    sha256_hex,
    sign_feedback_with_overrides,
)


def _fix_handover_digest(pkg: DevelopmentHandoverPackage) -> DevelopmentHandoverPackage:
    from agent.orchestration.handover import compute_handover_package_digest

    digest = compute_handover_package_digest(pkg)
    return pkg.model_copy(update={"handover_digest": digest})


def test_handover_intake_rejects_unclosed_campaign(tmp_path: Path, valid_agent_config) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p10-unclosed", steps=3)
    ctrl = env["controller"]
    reg = env["registry"]
    svc = env["service"]
    handover = env["handover"]
    try:
        # Simulate non-closed handover / registry mismatch without closure record
        tampered_closure = handover.closure_record.model_copy(update={"closure_id": "cls-other-id"})
        tampered = _fix_handover_digest(handover.model_copy(update={"closure_record": tampered_closure}))
        with pytest.raises((IntegrityIncidentError, SelectionHandoverError, ValueError)):
            svc.build_selection_snapshot(tampered)

        # Also reject non-ready handover
        not_ready = _fix_handover_digest(handover.model_copy(update={"handover_ready_verified": False}))
        with pytest.raises((IntegrityIncidentError, SelectionHandoverError, ValidationError)):
            svc.build_selection_snapshot(not_ready)
    finally:
        ctrl.close()


def test_handover_intake_rejects_unsupported_schema_and_tampered_digest(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p10-schema", steps=3)
    ctrl = env["controller"]
    svc = env["service"]
    handover = env["handover"]
    try:
        bad_schema = handover.model_copy(update={"handover_schema_version": "2.0.0"})
        with pytest.raises((SelectionHandoverError, IntegrityIncidentError, ValidationError, ValueError)):
            svc.build_selection_snapshot(bad_schema)

        bad_digest = handover.model_copy(update={"handover_digest": sha256_hex("tampered")})
        with pytest.raises(IntegrityIncidentError):
            svc.build_selection_snapshot(bad_digest)
    finally:
        ctrl.close()


def test_handover_intake_rejects_missing_baseline_or_integrity_block_or_non_synthetic(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p10-base", steps=3)
    ctrl = env["controller"]
    reg = env["registry"]
    svc = env["service"]
    handover = env["handover"]
    try:
        # Non-synthetic handover marker rejected at model validation OR intake
        with pytest.raises(ValidationError):
            DevelopmentHandoverPackage.model_validate(
                {**handover.model_dump(mode="json"), "synthetic": False}
            )
        with pytest.raises(ValidationError):
            DevelopmentHandoverPackage.model_validate(
                {**handover.model_dump(mode="json"), "execution_mode": "production"}
            )

        # Failed baseline rejected even if digest re-signed
        bad_base = handover.baseline_summary.model_copy(
            update={"logical_state": LogicalExperimentState.FAILED}
        )
        failed_base_pkg = _fix_handover_digest(handover.model_copy(update={"baseline_summary": bad_base}))
        with pytest.raises((SelectionHandoverError, IntegrityIncidentError)):
            svc.build_selection_snapshot(failed_base_pkg)

        # Integrity blocked campaign rejected fail-closed
        reg.record_integrity_incident("camp-p10-base", reason="Injected integrity block")
        with pytest.raises(IntegrityIncidentError):
            svc.build_selection_snapshot(handover)
    finally:
        ctrl.close()


def test_synthetic_feedback_contract_strict_bounds_and_non_prod_markers() -> None:
    snap = make_synthetic_snapshot()
    cand = snap.optimized_candidates[0]
    fb = make_synthetic_validation_feedback(snapshot=snap, candidate=cand, validation_eval_id="eval-unit-001")

    assert fb.synthetic is True
    assert fb.production_approved is False
    assert fb.final_evaluation_performed is False
    assert fb.execution_mode == "mock"

    # Reject production approval / non-synthetic / final eval flags or unknown fields
    for field, val in (
        ("synthetic", False),
        ("production_approved", True),
        ("final_evaluation_performed", True),
        ("execution_mode", "production"),
        ("synthetic_contract_version", "2.0.0"),
        ("unexpected_extra", "x"),
    ):
        raw = fb.model_dump(mode="json")
        raw[field] = val
        with pytest.raises(ValidationError):
            SyntheticValidationFeedback.model_validate(raw)

    # Boolean masquerading as attempt integer rejected
    raw_bool = fb.model_dump(mode="json")
    raw_bool["attempt"] = True
    with pytest.raises(ValidationError):
        SyntheticValidationFeedback.model_validate(raw_bool)

    # Tampered digest fails adapter normalization's synthetic integrity flag
    tampered = fb.model_copy(update={"feedback_evidence_digest": sha256_hex("bad-fb-digest")})
    norm = SyntheticFeedbackAdapter().normalize(tampered)
    assert norm.synthetic is False


def test_frozen_champion_contract_rejects_production_or_clinical_approval_and_wrong_threshold() -> None:
    snap = make_synthetic_snapshot()
    plan = make_plan_for_snapshot(snap)
    ev_set = make_evidence_set_for_snapshot(snap, plan=plan)
    cand = snap.optimized_candidates[0]
    base = snap.baseline_candidate
    raw = {
        "freeze_schema_version": FREEZE_SCHEMA_VERSION,
        "freeze_intent_schema_version": FREEZE_INTENT_SCHEMA_VERSION,
        "freeze_digest_algorithm": "sha256",
        "freeze_digest_scope": "complete_canonical_freeze_excluding_freeze_digest",
        "freeze_id": "freeze-unit-001",
        "campaign_id": snap.campaign_id,
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "clinical_approved": False,
        "final_evaluation_performed": False,
        "final_evaluation_authorized": False,
        "selected_experiment_id": cand.experiment_id,
        "selected_model_type": cand.model_type,
        "selected_attempt": cand.attempt,
        "selected_experiment_signature": cand.experiment_signature,
        "selected_artifact_id": cand.artifact_id,
        "artifact_sha256": cand.artifact_sha256,
        "provenance_sha256": cand.provenance_sha256,
        "dataset_fingerprint": snap.dataset_fingerprint,
        "split_manifest_id": snap.split_manifest_id,
        "closure_id": snap.closure_id,
        "handover_package_id": snap.handover_package_id,
        "handover_digest": snap.handover_digest,
        "evaluation_plan_id": plan.plan_id,
        "plan_digest": plan.plan_digest,
        "evidence_set_id": ev_set.evidence_set_id,
        "evidence_set_digest": ev_set.evidence_set_digest,
        "selection_id": "sel-unit-001",
        "selection_digest": sha256_hex("sel-001"),
        "selection_policy_version": "phase10-selection-policy-1.0",
        "validation_eval_id": "eval-unit-001",
        "feedback_evidence_digest": sha256_hex("fb-001"),
        "synthetic_validation_policy_version": "phase10-mock-validation-policy-1.0",
        "rationale_digest": sha256_hex("rat-001"),
        "baseline_experiment_id": base.experiment_id,
        "baseline_model_type": base.model_type,
        "baseline_attempt": base.attempt,
        "baseline_experiment_signature": base.experiment_signature,
        "baseline_artifact_id": base.artifact_id,
        "baseline_artifact_sha256": base.artifact_sha256,
        "baseline_provenance_sha256": base.provenance_sha256,
        "evaluation_protocol_version": snap.evaluation_protocol_version,
        "training_protocol_version": snap.training_protocol_version,
        "decision_threshold": 0.5,
        "frozen_at_utc": "2026-12-17T00:00:00+00:00",
    }
    raw["freeze_intent_digest"] = compute_freeze_intent_digest(raw)
    digest = compute_freeze_digest(raw)
    record = FrozenChampionRecord.model_validate({**raw, "freeze_digest": digest})
    assert verify_freeze_integrity(record) == record

    for key, bad_val in (
        ("synthetic", False),
        ("production_approved", True),
        ("clinical_approved", True),
        ("final_evaluation_performed", True),
        ("final_evaluation_authorized", True),
        ("execution_mode", "production"),
        ("freeze_schema_version", "2.0.0"),
        ("decision_threshold", 0.6),
    ):
        bad = dict(raw)
        bad[key] = bad_val
        bad["freeze_digest"] = digest
        with pytest.raises(ValidationError):
            FrozenChampionRecord.model_validate(bad)


def test_selection_service_fails_closed_in_production_mode(tmp_path: Path, valid_agent_config) -> None:
    from agent.registry import CampaignRegistry
    from agent.storage.sqlite_registry import SqliteCampaignRegistry

    prod_project = valid_agent_config.project.model_copy(update={"execution_mode": ExecutionMode.PRODUCTION})
    prod_cfg = valid_agent_config.model_copy(update={"project": prod_project})
    reg = CampaignRegistry(SqliteCampaignRegistry(tmp_path / "prod_selection.sqlite3"))
    reg.initialize_storage()
    with pytest.raises(ProductionModeUnsupportedError):
        SelectionService(config=prod_cfg, campaign_registry=reg)


def test_phase10_synthetic_validation_feedback_helper_supports_all_verdicts() -> None:
    snap = make_synthetic_snapshot()
    cand = snap.optimized_candidates[1]
    fb_inconclusive = make_synthetic_validation_feedback(
        snapshot=snap,
        candidate=cand,
        validation_eval_id="eval-unit-inc",
        evaluation_status=SyntheticEvaluationStatus.COMPLETED,
        verdict=SyntheticValidationVerdict.INCONCLUSIVE,
    )
    assert fb_inconclusive.verdict == SyntheticValidationVerdict.INCONCLUSIVE
    assert fb_inconclusive.eligible_indication is False
    norm = SyntheticFeedbackAdapter().normalize(fb_inconclusive)
    assert norm.synthetic is True
    assert norm.validation_eval_id == "eval-unit-inc"
