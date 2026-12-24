"""Phase 10 immutable synthetic champion freeze & field-tampering tests (Section 50)."""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError
import pytest

from agent.errors import ChampionFreezeConflictError, ChampionFreezeIntegrityError
from agent.selection.models import SelectionOutcomeStatus
from tests.agent.phase10_helpers import make_closed_handover_env, sha256_hex


def _prepare_selectable_env(tmp_path: Path, valid_agent_config, cid: str = "camp-p10-frz"):
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=4)
    svc = env["service"]
    handover = env["handover"]
    judge = env["judge"]
    snap = svc.build_selection_snapshot(handover)
    svc.create_evaluation_plan(handover)
    for idx, cand in enumerate(snap.optimized_candidates):
        fb = judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass", eval_suffix=f"f{idx}")
        svc.ingest_synthetic_feedback(handover, fb)
    svc.close_synthetic_evidence_set(handover)
    return env


def test_freeze_rejects_missing_evidence_or_no_eligible_champion(tmp_path: Path, valid_agent_config) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p10-nofrz", steps=4)
    ctrl = env["controller"]
    svc = env["service"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        # Pending evidence -> cannot freeze
        with pytest.raises(ChampionFreezeConflictError):
            svc.freeze_champion(handover)

        # All FAIL -> NO_ELIGIBLE_CHAMPION -> cannot freeze
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        for idx, cand in enumerate(snap.optimized_candidates):
            fb = judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario="fail", eval_suffix=f"nf{idx}")
            svc.ingest_synthetic_feedback(handover, fb)
        svc.close_synthetic_evidence_set(handover)

        with pytest.raises(ChampionFreezeConflictError):
            svc.freeze_champion(handover)
    finally:
        ctrl.close()


def test_freeze_persists_atomically_is_idempotent_and_rejects_conflicting_overwrite(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-freeze-ok"
    env = _prepare_selectable_env(tmp_path, valid_agent_config, cid=cid)
    ctrl = env["controller"]
    svc = env["service"]
    reg = env["registry"]
    handover = env["handover"]
    try:
        freeze1, created1 = svc.freeze_champion(handover)
        assert created1 is True
        assert freeze1.synthetic is True
        assert freeze1.production_approved is False
        assert freeze1.clinical_approved is False
        assert freeze1.final_evaluation_performed is False
        assert freeze1.final_evaluation_authorized is False

        # Repeat identical freeze returns exact same record idempotently
        freeze2, created2 = svc.freeze_champion(handover)
        assert created2 is False
        assert freeze2 == freeze1
        assert svc.verify_freeze(freeze1) == freeze1

        # Select status now reports CHAMPION_ALREADY_FROZEN
        assert svc.select_champion(handover).selection_outcome == SelectionOutcomeStatus.CHAMPION_ALREADY_FROZEN

        # Attempt conflicting freeze (e.g. different experiment/selection/digest) via repository cannot overwrite DB
        from agent.selection.models import (
            FrozenChampionRecord,
            compute_freeze_digest,
            compute_freeze_intent_digest,
        )

        alt_dict = freeze1.model_dump(mode="json")
        alt_dict["selected_experiment_id"] = "exp-other-candidate"
        alt_dict["freeze_id"] = "freeze-conflict-999"
        alt_dict["freeze_intent_digest"] = compute_freeze_intent_digest(alt_dict)
        alt_dict["freeze_digest"] = compute_freeze_digest(alt_dict)
        alt_freeze = FrozenChampionRecord.model_validate(alt_dict)

        with pytest.raises(ChampionFreezeConflictError):
            svc.repository.persist_freeze_atomically(
                campaign_id=cid,
                build_freeze_fn=lambda _conn: alt_freeze,
            )

        # DB row remains completely unchanged
        assert svc.repository.get_frozen_champion(cid) == freeze1
        assert any(e.event_type == "CONFLICTING_FREEZE_ATTEMPTED" for e in reg.list_events(cid))
    finally:
        ctrl.close()


def test_freeze_integrity_rejects_mutating_every_field_and_malformed_digests(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-tamper"
    env = _prepare_selectable_env(tmp_path, valid_agent_config, cid=cid)
    ctrl = env["controller"]
    svc = env["service"]
    handover = env["handover"]
    try:
        freeze, _ = svc.freeze_champion(handover)
        verified = svc.verify_freeze(freeze)
        assert verified == freeze

        # Mutate every single field on FrozenChampionRecord and assert verify_freeze rejects tampering!
        mutations = {
            "freeze_id": "freeze-tampered-id",
            "campaign_id": "camp-tampered",
            "selected_experiment_id": "exp-tampered",
            "selected_model_type": (
                "logistic_regression" if freeze.selected_model_type != "logistic_regression" else "random_forest"
            ),
            "selected_attempt": freeze.selected_attempt + 1,
            "selected_artifact_id": "art-tampered",
            "artifact_sha256": sha256_hex("tamper-art"),
            "provenance_sha256": sha256_hex("tamper-prov"),
            "dataset_fingerprint": sha256_hex("tamper-ds"),
            "split_manifest_id": sha256_hex("tamper-split"),
            "evaluation_protocol_version": "v2-sgkf5-dev-9.9",
            "training_protocol_version": "v2-train-pipeline-9.9",
            "handover_package_id": "handover-tampered",
            "handover_digest": sha256_hex("tamper-ho"),
            "selection_id": "sel-tampered",
            "selection_policy_version": "phase10-selection-policy-9.9",
            "validation_eval_id": "eval-tampered",
            "feedback_evidence_digest": sha256_hex("tamper-fb"),
            "synthetic_validation_policy_version": "phase10-mock-validation-policy-9.9",
            "rationale_digest": sha256_hex("tamper-rat"),
            "baseline_experiment_id": "exp-base-tampered",
            "baseline_experiment_signature": sha256_hex("tamper-bsig"),
            "baseline_provenance_sha256": sha256_hex("tamper-bprov"),
            "frozen_at_utc": "2099-01-01T00:00:00+00:00",
            "freeze_digest": sha256_hex("tamper-digest"),
        }
        for field_name, bad_val in mutations.items():
            tampered = freeze.model_copy(update={field_name: bad_val})
            with pytest.raises(ChampionFreezeIntegrityError, match="digest|mismatch"):
                svc.verify_freeze(tampered)

        # DB-comparison mismatch (valid self-signed tampered record that disagrees with DB freeze row)
        wrong_freeze = svc.verify_freeze.__self__.repository.get_frozen_champion(cid)
        assert wrong_freeze is not None
        alt_dict = freeze.model_dump(mode="json")
        alt_dict["freeze_id"] = "freeze-rogue-resigned"
        from agent.selection.models import FrozenChampionRecord, compute_freeze_digest

        alt_dict["freeze_digest"] = compute_freeze_digest(alt_dict)
        rogue = FrozenChampionRecord.model_validate(alt_dict)
        with pytest.raises(ChampionFreezeIntegrityError):
            svc.verify_freeze(rogue)

        # Unsupported freeze_schema_version / missing freeze_digest rejected at validation
        raw_bad_ver = freeze.model_dump(mode="json")
        raw_bad_ver["freeze_schema_version"] = "2.0.0"
        with pytest.raises(ValidationError):
            FrozenChampionRecord.model_validate(raw_bad_ver)

        raw_bad_sha = freeze.model_dump(mode="json")
        raw_bad_sha["freeze_digest"] = "not-a-sha256"
        with pytest.raises(ValidationError):
            FrozenChampionRecord.model_validate(raw_bad_sha)
    finally:
        ctrl.close()
