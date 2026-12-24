"""Targeted complete handover digest & mutation rejection tests for M2-P9-004."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from pydantic import ValidationError
import pytest

from agent.errors import IntegrityIncidentError
from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
from agent.mocks.trainer import MockTrainer
from agent.orchestration import (
    DevelopmentHandoverPackage,
    HANDOVER_DIGEST_ALGORITHM,
    HANDOVER_DIGEST_SCOPE,
    HANDOVER_SCHEMA_VERSION,
    AutonomousCampaignController,
    compute_handover_package_digest,
    verify_development_handover_integrity,
)
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry


def _produce_closed_handover(tmp_path: Path, cfg, *, cid: str = "camp-p9004"):
    backend = SqliteCampaignRegistry(tmp_path / "registry.sqlite3")
    reg = CampaignRegistry(backend)
    trainer = MockTrainer(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs, scenario=MockScenario.PASS)
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs),
        optuna_storage_path=tmp_path / "optuna.sqlite3",
        campaign_id=cid,
        run_id="run-p9004",
    )
    ctrl.initialize_campaign()
    res = ctrl.run_campaign(max_steps=4)
    assert res.steps_executed == 4
    ctrl.request_permanent_stop(reason="Closed cleanly for handover digest suite")
    pkg = ctrl.build_development_handover()
    return ctrl, pkg


def test_m2_p9_004_complete_digest_verification_roundtrip_and_repeat_export(
    tmp_path: Path, valid_agent_config
) -> None:
    ctrl, pkg1 = _produce_closed_handover(tmp_path, valid_agent_config)
    try:
        assert pkg1.handover_schema_version == HANDOVER_SCHEMA_VERSION == "1.1.0"
        assert pkg1.handover_digest_algorithm == HANDOVER_DIGEST_ALGORITHM == "sha256"
        assert pkg1.handover_digest_scope == HANDOVER_DIGEST_SCOPE

        verified = verify_development_handover_integrity(
            pkg1,
            campaign_registry=ctrl.campaign_registry,
            trial_registry=ctrl.trial_registry,
            study_manager=ctrl.study_manager,
        )
        assert verified == pkg1

        # JSON serialize / deserialize round-trip & permuted key ordering preserve identical digest
        raw_dict = json.loads(pkg1.model_dump_json())
        reversed_keys_dict = {k: raw_dict[k] for k in reversed(list(raw_dict.keys()))}
        roundtrip = DevelopmentHandoverPackage.model_validate(reversed_keys_dict)
        assert verify_development_handover_integrity(roundtrip).handover_digest == pkg1.handover_digest

        # Repeat export from unchanged closed DB state emits identical package & digest
        pkg2 = ctrl.build_development_handover()
        assert pkg2 == pkg1
        assert pkg2.handover_digest == pkg1.handover_digest

        # No circular digest dependency: changing recorded digest doesn't change computed preimage digest
        tampered_digest_only = pkg1.model_copy(update={"handover_digest": "0" * 64})
        assert compute_handover_package_digest(tampered_digest_only) == pkg1.handover_digest
        with pytest.raises(IntegrityIncidentError, match="digest mismatch"):
            verify_development_handover_integrity(tampered_digest_only)
    finally:
        ctrl.close()


def _flip_hex_char(h: str) -> str:
    return ("1" if h[0] != "1" else "2") + h[1:]


@pytest.mark.parametrize(
    "mutation_name",
    [
        "campaign_id",
        "policy_sha256",
        "dataset_fingerprint",
        "split_manifest_id",
        "closure_close_reason",
        "closure_id",
        "baseline_experiment_id",
        "baseline_oof_auroc",
        "candidate_experiment_id",
        "candidate_oof_auroc",
        "candidate_provenance_sha256",
        "candidate_artifact_id",
        "budget_total_reservations_used",
        "budget_retries_used",
        "budget_duplicate_proposals",
        "trial_lifecycle_state",
        "synthetic_flag",
        "production_approved_flag",
        "champion_frozen_flag",
        "official_validation_performed_flag",
        "final_evaluation_authorized_flag",
        "final_evaluation_performed_flag",
        "feedback_decisions_count",
        "unused_waiting_startup_trials",
    ],
)
def test_m2_p9_004_every_single_field_mutation_rejected(
    tmp_path: Path, valid_agent_config, mutation_name: str
) -> None:
    ctrl, pkg = _produce_closed_handover(tmp_path, valid_agent_config, cid="camp-p9004-mut")
    try:
        data = json.loads(pkg.model_dump_json())
        orig_digest = data["handover_digest"]
        mut = copy.deepcopy(data)

        if mutation_name == "campaign_id":
            mut["campaign_id"] = "camp-mutated-999"
        elif mutation_name == "policy_sha256":
            mut["policy_sha256"] = _flip_hex_char(mut["policy_sha256"])
        elif mutation_name == "dataset_fingerprint":
            mut["dataset_fingerprint"] = _flip_hex_char(mut["dataset_fingerprint"])
        elif mutation_name == "split_manifest_id":
            mut["split_manifest_id"] = _flip_hex_char(mut["split_manifest_id"])
        elif mutation_name == "closure_close_reason":
            mut["closure_record"]["close_reason"] = "Tampered close reason"
        elif mutation_name == "closure_id":
            mut["closure_record"]["closure_id"] = "cls-tampered00001"
        elif mutation_name == "baseline_experiment_id":
            mut["baseline_summary"]["experiment_id"] = "exp-baseline-tampered"
        elif mutation_name == "baseline_oof_auroc":
            mut["baseline_summary"]["oof_auroc"] = 0.55
        elif mutation_name == "candidate_experiment_id":
            mut["succeeded_optimized_candidates"][0]["experiment_id"] = "exp-opt-tampered"
        elif mutation_name == "candidate_oof_auroc":
            mut["succeeded_optimized_candidates"][0]["oof_auroc"] = round(
                max(0.1, float(mut["succeeded_optimized_candidates"][0]["oof_auroc"]) - 0.05), 4
            )
        elif mutation_name == "candidate_provenance_sha256":
            mut["succeeded_optimized_candidates"][0]["provenance_sha256"] = _flip_hex_char(
                mut["succeeded_optimized_candidates"][0]["provenance_sha256"]
            )
        elif mutation_name == "candidate_artifact_id":
            mut["succeeded_optimized_candidates"][0]["artifact_id"] = "mock-art-tampered"
        elif mutation_name == "budget_total_reservations_used":
            mut["budget_snapshot"]["total_reservations_used"] += 1
        elif mutation_name == "budget_retries_used":
            mut["budget_snapshot"]["retries_used"] = 1
        elif mutation_name == "budget_duplicate_proposals":
            mut["budget_snapshot"]["duplicate_proposals"] = 3
        elif mutation_name == "trial_lifecycle_state":
            mut["trial_bindings_summary"][0]["lifecycle_state"] = "FAILED"
        elif mutation_name == "synthetic_flag":
            mut["synthetic"] = False
        elif mutation_name == "production_approved_flag":
            mut["production_approved"] = True
        elif mutation_name == "champion_frozen_flag":
            mut["champion_frozen"] = True
        elif mutation_name == "official_validation_performed_flag":
            mut["official_validation_performed"] = True
        elif mutation_name == "final_evaluation_authorized_flag":
            mut["final_evaluation_authorized"] = True
        elif mutation_name == "final_evaluation_performed_flag":
            mut["final_evaluation_performed"] = True
        elif mutation_name == "feedback_decisions_count":
            mut["feedback_decisions_count"] += 1
        elif mutation_name == "unused_waiting_startup_trials":
            mut["unused_waiting_startup_trials"] = [99]

        assert mut["handover_digest"] == orig_digest
        with pytest.raises((IntegrityIncidentError, ValidationError)):
            verify_development_handover_integrity(mut)
    finally:
        ctrl.close()


def test_m2_p9_004_malformed_legacy_and_missing_fields_rejected(
    tmp_path: Path, valid_agent_config
) -> None:
    ctrl, pkg = _produce_closed_handover(tmp_path, valid_agent_config, cid="camp-p9004-bad")
    try:
        base = json.loads(pkg.model_dump_json())

        # Legacy 1.0.0 schema rejected cleanly
        legacy = copy.deepcopy(base)
        legacy["handover_schema_version"] = "1.0.0"
        with pytest.raises(IntegrityIncidentError):
            verify_development_handover_integrity(legacy)

        # Malformed digest rejected cleanly
        bad_hex = copy.deepcopy(base)
        bad_hex["handover_digest"] = "NOT-A-VALID-SHA256"
        with pytest.raises(IntegrityIncidentError):
            verify_development_handover_integrity(bad_hex)

        # Missing required fields rejected
        for req_key in ("handover_digest", "closure_record", "baseline_summary"):
            missing = copy.deepcopy(base)
            missing.pop(req_key)
            with pytest.raises(IntegrityIncidentError):
                verify_development_handover_integrity(missing)
    finally:
        ctrl.close()
