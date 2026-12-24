"""Adversarial remediation tests for M2-P10-002, M2-P10-003, and M2-P10-004 (Sections 16, 21, 25)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import threading

import pytest

from agent.errors import (
    ChampionFreezeConflictError,
    ChampionFreezeIntegrityError,
    IntegrityIncidentError,
    PersistenceError,
    SelectionEvidenceError,
)
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.registry import CampaignRegistry
from agent.selection.models import (
    FrozenChampionRecord,
    ImmutableFreezeIntent,
    SelectionOutcomeStatus,
    canonical_json_sha256,
    compute_freeze_digest,
    compute_freeze_intent_digest,
)
from agent.selection.service import SelectionService
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase10_helpers import make_closed_handover_env, sha256_hex


def _prepare_complete_evidence(tmp_path: Path, cfg, cid: str, steps: int = 4):
    env = make_closed_handover_env(tmp_path, cfg, campaign_id=cid, steps=steps)
    svc, ho, judge = env["service"], env["handover"], env["judge"]
    snap = svc.build_selection_snapshot(ho)
    plan, _ = svc.create_evaluation_plan(ho)
    for idx, cand in enumerate(snap.optimized_candidates):
        fb = judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass", eval_suffix=f"rf{idx}")
        svc.ingest_synthetic_feedback(ho, fb)
    svc.close_synthetic_evidence_set(ho)
    return env


# ---------------------------------------------------------------------------
# M2-P10-002 — Transactional Selection Persistence & Concurrency (Section 16)
# ---------------------------------------------------------------------------


def test_p10_002_campaign_blocked_before_selection_and_after_calculation_in_race(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-002-race"
    env = _prepare_complete_evidence(tmp_path, valid_agent_config, cid)
    ctrl, reg_db, study_db, ho, svc = env["controller"], env["reg_db"], env["study_db"], env["handover"], env["service"]

    # Deterministic 2-thread race: Worker A calculates selection, pauses at barrier -> Worker B commits integrity block ->
    # Worker A resumes into BEGIN IMMEDIATE tx and MUST NOT persist selection!
    calc_ready = threading.Event()
    block_committed = threading.Event()
    worker_a_error: list[Exception] = []

    def _worker_a_hook() -> None:
        calc_ready.set()
        assert block_committed.wait(timeout=10)

    def _worker_b() -> None:
        assert calc_ready.wait(timeout=10)
        reg_b = CampaignRegistry(SqliteCampaignRegistry(reg_db))
        reg_b.record_integrity_incident(cid, reason="Worker B concurrent integrity block")
        block_committed.set()

    t_b = threading.Thread(target=_worker_b)
    t_b.start()
    try:
        svc.select_champion(ho, _pre_tx_hook=_worker_a_hook)
    except IntegrityIncidentError as exc:
        worker_a_error.append(exc)
    t_b.join(timeout=10)

    assert len(worker_a_error) == 1
    assert svc.repository.get_selection_decision(cid) is None
    with pytest.raises((IntegrityIncidentError, ChampionFreezeConflictError)):
        svc.freeze_champion(ho)

    # Blocked before selection also rejects selection & leaves no freeze
    with pytest.raises(IntegrityIncidentError):
        svc.select_champion(ho)
    assert svc.repository.get_frozen_champion(cid) is None
    ctrl.close()


def test_p10_002_changed_plan_or_evidence_digest_before_persistence_rejected(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-002-chg"
    env = _prepare_complete_evidence(tmp_path, valid_agent_config, cid)
    ctrl, reg_db, ho, svc = env["controller"], env["reg_db"], env["handover"], env["service"]
    try:
        # Simulate evidence set digest changing inside SQLite right before selection tx starts
        def _tamper_es_digest() -> None:
            es = svc.repository.get_evidence_set(cid)
            assert es is not None
            altered = es.model_copy(update={"evidence_set_digest": sha256_hex("changed-es")})
            conn = sqlite3.connect(reg_db)
            conn.execute(
                "UPDATE selection_evidence_sets SET record_json = ? WHERE campaign_id = ?;",
                (altered.model_dump_json(), cid),
            )
            conn.commit()
            conn.close()

        with pytest.raises(IntegrityIncidentError, match="changed"):
            svc.select_champion(ho, _pre_tx_hook=_tamper_es_digest)
        assert svc.repository.get_selection_decision(cid) is None
    finally:
        ctrl.close()


def test_p10_002_reverse_ordering_preserves_valid_history_but_blocks_freeze(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-002-rev"
    env = _prepare_complete_evidence(tmp_path, valid_agent_config, cid)
    ctrl, reg, ho, svc = env["controller"], env["registry"], env["handover"], env["service"]
    try:
        dec = svc.select_champion(ho)
        assert dec.selection_outcome == SelectionOutcomeStatus.CHAMPION_SELECTED

        # Subsequent integrity incident occurs AFTER valid selection persisted
        reg.record_integrity_incident(cid, reason="Later post-selection integrity incident")

        # Historical decision remains intact for audit/diagnostics, while new selection replay & freeze block fail closed!
        assert svc.repository.get_selection_decision(cid) == dec
        with pytest.raises(IntegrityIncidentError):
            svc.select_champion(ho)
        with pytest.raises(IntegrityIncidentError):
            svc.freeze_champion(ho)
    finally:
        ctrl.close()


def test_p10_002_concurrent_identical_selection_idempotent(tmp_path: Path, valid_agent_config) -> None:
    cid = "camp-p10-002-conc-ok"
    env = _prepare_complete_evidence(tmp_path, valid_agent_config, cid)
    reg_db, study_db, ho = env["reg_db"], env["study_db"], env["handover"]
    env["controller"].close()

    barrier = threading.Barrier(2)
    digests: list[str] = []

    def _worker() -> None:
        reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
        tr2 = OptunaTrialRegistry(reg2)
        sm2 = OptunaStudyManager(valid_agent_config, study_db, tr2)
        svc2 = SelectionService(config=valid_agent_config, campaign_registry=reg2, trial_registry=tr2, study_manager=sm2)
        try:
            d = svc2.select_champion(ho, _pre_tx_hook=lambda: barrier.wait(timeout=10))
            digests.append(d.selection_digest)
        finally:
            sm2.close()

    t1 = threading.Thread(target=_worker)
    t2 = threading.Thread(target=_worker)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert len(digests) == 2
    assert digests[0] == digests[1]


# ---------------------------------------------------------------------------
# M2-P10-003 — Complete Immutable Freeze Intent & Replay Mutation (Section 21)
# ---------------------------------------------------------------------------


def test_p10_003_complete_freeze_intent_mutating_every_immutable_field_rejected_as_conflict(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-003-mut"
    env = _prepare_complete_evidence(tmp_path, valid_agent_config, cid)
    ctrl, ho, svc = env["controller"], env["handover"], env["service"]
    try:
        freeze1, created1 = svc.freeze_champion(ho)
        assert created1 is True
        assert svc.verify_freeze(freeze1) == freeze1

        # Identical replay differing ONLY in timestamp metadata returns prior idempotently
        diff_ts_replay, created_ts = svc.repository.persist_freeze_atomically(
            campaign_id=cid,
            build_freeze_fn=lambda _conn: FrozenChampionRecord.model_validate({
                **{k: v for k, v in freeze1.model_dump(mode="json").items() if k != "freeze_digest"},
                "frozen_at_utc": "2027-01-01T00:00:00+00:00",
                "freeze_digest": compute_freeze_digest({
                    **{k: v for k, v in freeze1.model_dump(mode="json").items() if k != "freeze_digest"},
                    "frozen_at_utc": "2027-01-01T00:00:00+00:00",
                }),
            }),
        )
        assert created_ts is False
        assert diff_ts_replay == freeze1

        # Mutate every single scientific & lineage field covered by ImmutableFreezeIntent
        intent_mutations = {
            "selected_experiment_id": "exp-mut-champ",
            "selected_model_type": "xgboost" if freeze1.selected_model_type != "xgboost" else "random_forest",
            "selected_attempt": freeze1.selected_attempt + 1,
            "selected_experiment_signature": sha256_hex("mut-csig"),
            "selected_artifact_id": "art-mut-champ",
            "artifact_sha256": sha256_hex("mut-csha"),
            "provenance_sha256": sha256_hex("mut-cprov"),
            "baseline_experiment_id": "exp-mut-base",
            "baseline_attempt": freeze1.baseline_attempt + 1,
            "baseline_experiment_signature": sha256_hex("mut-bsig"),
            "baseline_artifact_id": "art-mut-base",
            "baseline_artifact_sha256": sha256_hex("mut-bsha"),
            "baseline_provenance_sha256": sha256_hex("mut-bprov"),
            "dataset_fingerprint": sha256_hex("mut-ds"),
            "split_manifest_id": sha256_hex("mut-split"),
            "handover_digest": sha256_hex("mut-ho"),
            "closure_id": "cls-mut-001",
            "plan_digest": sha256_hex("mut-plan"),
            "evidence_set_digest": sha256_hex("mut-evset"),
            "selection_digest": sha256_hex("mut-sel"),
            "selection_policy_version": "phase10-selection-policy-9.9",
            "synthetic_validation_policy_version": "phase10-mock-validation-policy-9.9",
            "evaluation_protocol_version": "v2-sgkf5-dev-9.9",
            "training_protocol_version": "v2-train-pipeline-9.9",
        }
        base_dict = freeze1.model_dump(mode="json")
        for field_name, new_val in intent_mutations.items():
            mut = dict(base_dict)
            mut[field_name] = new_val
            mut["freeze_intent_digest"] = compute_freeze_intent_digest(mut)
            mut["freeze_id"] = f"freeze-{mut['freeze_intent_digest'][:16]}"
            mut["freeze_digest"] = compute_freeze_digest(mut)
            candidate_mut = FrozenChampionRecord.model_validate(mut)
            with pytest.raises(ChampionFreezeConflictError):
                svc.repository.persist_freeze_atomically(
                    campaign_id=cid,
                    build_freeze_fn=lambda _conn, c=candidate_mut: c,
                )

        # Persisted freeze row remains completely unaltered!
        assert svc.repository.get_frozen_champion(cid) == freeze1
    finally:
        ctrl.close()


def test_p10_003_corrupted_stored_freeze_record_never_returned_as_valid_replay(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-003-corrupt"
    env = _prepare_complete_evidence(tmp_path, valid_agent_config, cid)
    ctrl, reg_db, ho, svc = env["controller"], env["reg_db"], env["handover"], env["service"]
    try:
        freeze1, _ = svc.freeze_champion(ho)
        corrupted = freeze1.model_copy(update={"freeze_digest": sha256_hex("corrupt-stored-digest")})
        conn = sqlite3.connect(reg_db)
        conn.execute(
            "UPDATE frozen_champions SET record_json = ? WHERE campaign_id = ?;",
            (corrupted.model_dump_json(), cid),
        )
        conn.commit()
        conn.close()

        with pytest.raises(ChampionFreezeIntegrityError, match="corrupted"):
            svc.freeze_champion(ho)
    finally:
        ctrl.close()


# ---------------------------------------------------------------------------
# M2-P10-004 — Durable Conflicting Selection Handling & Persistence Uncertainty (Section 25)
# ---------------------------------------------------------------------------


def test_p10_004_conflicting_selection_commits_integrity_block_and_preserves_original_decision(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-004-conf"
    env = _prepare_complete_evidence(tmp_path, valid_agent_config, cid)
    ctrl, reg, reg_db, study_db, ho, svc = (
        env["controller"],
        env["registry"],
        env["reg_db"],
        env["study_db"],
        env["handover"],
        env["service"],
    )
    res_before = reg.get_budget_snapshot(cid).total_reservations_used
    orig_dec = svc.select_champion(ho)
    conflicting_dec = orig_dec.model_copy(update={"selection_digest": sha256_hex("conflicting-sel-digest")})

    with pytest.raises(IntegrityIncidentError, match="Conflicting SelectionDecisionRecord"):
        svc.repository.persist_selection_decision_idempotently(conflicting_dec)

    # Original decision preserved untouched, integrity block committed durably, incident event persisted!
    assert svc.repository.get_selection_decision(cid) == orig_dec
    assert reg.get_campaign(cid).blocked_integrity is True
    assert any(e.event_type == "SELECTION_CONFLICT_INTEGRITY_BLOCK" for e in reg.list_events(cid))
    assert reg.get_budget_snapshot(cid).total_reservations_used == res_before
    ctrl.close()

    # Restart across fresh connection confirms block persists and freeze stays refused
    reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    tr2 = OptunaTrialRegistry(reg2)
    sm2 = OptunaStudyManager(valid_agent_config, study_db, tr2)
    try:
        svc2 = SelectionService(config=valid_agent_config, campaign_registry=reg2, trial_registry=tr2, study_manager=sm2)
        assert reg2.get_campaign(cid).blocked_integrity is True
        assert svc2.repository.get_selection_decision(cid) == orig_dec
        with pytest.raises(IntegrityIncidentError):
            svc2.freeze_champion(ho)
        with pytest.raises(IntegrityIncidentError):
            svc2.repository.persist_selection_decision_idempotently(conflicting_dec)
        assert reg2.get_budget_snapshot(cid).total_reservations_used == res_before
    finally:
        sm2.close()


def test_p10_004_persistence_uncertainty_fails_closed_without_clearing_or_continuing(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-004-uncert"
    env = _prepare_complete_evidence(tmp_path, valid_agent_config, cid)
    ctrl, svc, ho = env["controller"], env["service"], env["handover"]
    try:
        dec = svc.select_champion(ho)

        def _db_drop_hook() -> None:
            raise sqlite3.OperationalError("Simulated disk I/O error during conflict persistence")

        orig_write_tx = svc.repository.backend.write_transaction

        def _failing_write_tx():
            _db_drop_hook()

        svc.repository.backend.write_transaction = _failing_write_tx  # type: ignore[method-assign]
        try:
            with pytest.raises(PersistenceError, match="reconciliation required"):
                svc.repository.persist_selection_decision_idempotently(
                    dec.model_copy(update={"selection_digest": sha256_hex("fail-persist")})
                )
        finally:
            svc.repository.backend.write_transaction = orig_write_tx  # type: ignore[method-assign]
    finally:
        ctrl.close()
