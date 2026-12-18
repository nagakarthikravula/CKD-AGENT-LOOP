"""Phase 10 SQLite schema v1.3.0 migration & crash-window recovery tests (Sections 39 & 42)."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from agent.errors import PersistenceError
from agent.registry import CampaignRegistry
from agent.registry_models import REGISTRY_SCHEMA_VERSION
from agent.selection.models import SelectionOutcomeStatus
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase10_helpers import make_closed_handover_env


class _InjectedCrash(RuntimeError):
    """Deterministic simulated crash before transaction entry."""


def _create_legacy_db_with_version(db_path: Path, schema_version: str) -> None:
    backend = SqliteCampaignRegistry(db_path)
    backend.initialize()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "UPDATE schema_metadata SET value = ? WHERE key = 'schema_version';",
            (schema_version,),
        )
        for tbl in (
            "expected_evaluation_plans",
            "frozen_champions",
            "selection_decisions",
            "synthetic_validation_feedback",
            "selection_evidence_sets",
        ):
            conn.execute(f"DROP TABLE IF EXISTS {tbl};")
        if schema_version == "1.3.0":
            # Restore v1.3 tables without v1.4 expected_evaluation_plans
            for ddl in SqliteCampaignRegistry._v1_3_ddl_statements():
                conn.execute(ddl)
        if schema_version in ("1.0.0", "1.1.0"):
            conn.execute("DROP TABLE IF EXISTS controller_leases;")
            conn.execute("DROP TABLE IF EXISTS feedback_decisions;")
            conn.execute("DROP TABLE IF EXISTS closure_records;")
        if schema_version == "1.0.0":
            conn.execute("DROP TABLE IF EXISTS optuna_studies;")
            conn.execute("DROP TABLE IF EXISTS optuna_trial_bindings;")
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize("prior_version", ["1.0.0", "1.1.0", "1.2.0", "1.3.0"])
def test_migration_to_v1_4_preserves_existing_records_and_supports_rollback(
    tmp_path: Path, prior_version: str
) -> None:
    db_path = tmp_path / f"legacy_{prior_version}.sqlite3"
    _create_legacy_db_with_version(db_path, prior_version)

    # First verify injected failure rolls back cleanly without half-migrating schema_version
    failing_backend = SqliteCampaignRegistry(db_path)

    def _fail_hook(conn: sqlite3.Connection) -> None:
        raise RuntimeError("Simulated mid-migration power loss")

    with pytest.raises((PersistenceError, RuntimeError)):
        failing_backend.initialize(_migration_hook=_fail_hook)

    conn = sqlite3.connect(db_path)
    try:
        ver_after_rollback = conn.execute(
            "SELECT value FROM schema_metadata WHERE key = 'schema_version';"
        ).fetchone()[0]
        assert ver_after_rollback == prior_version
    finally:
        conn.close()

    # Now perform clean migration and repeated initialize idempotence
    clean_backend = SqliteCampaignRegistry(db_path)
    clean_backend.initialize()
    clean_backend.initialize()
    with clean_backend.read_connection() as rconn:
        ver_final = rconn.execute(
            "SELECT value FROM schema_metadata WHERE key = 'schema_version';"
        ).fetchone()[0]
        assert ver_final == REGISTRY_SCHEMA_VERSION
        tables = {
            row["name"]
            for row in rconn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
        }
        assert {
            "expected_evaluation_plans",
            "selection_evidence_sets",
            "synthetic_validation_feedback",
            "selection_decisions",
            "frozen_champions",
        }.issubset(tables)


def test_historical_v1_3_phase10_records_do_not_fabricate_plan_and_fail_closed(
    tmp_path: Path, valid_agent_config
) -> None:
    import json

    from agent.errors import ChampionFreezeIntegrityError, SelectionEvidenceError
    from tests.agent.phase10_helpers import make_evidence_set_for_snapshot, make_plan_for_snapshot

    cid = "camp-hist-v13"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=3)
    ctrl = env["controller"]
    reg_db = env["reg_db"]
    handover = env["handover"]
    snap = env["service"].build_selection_snapshot(handover)
    es = make_evidence_set_for_snapshot(snap)
    ctrl.close()

    # Simulate legacy v1.3.0 DB containing historical evidence_set row without expected_evaluation_plans
    conn = sqlite3.connect(reg_db)
    try:
        conn.execute(
            "INSERT INTO selection_evidence_sets(campaign_id, evidence_set_id, handover_package_id, handover_digest, closure_id, expected_experiment_ids_json, is_closed, closed_at_utc, record_json, created_at_utc, updated_at_utc) VALUES (?, ?, ?, ?, ?, ?, 1, '2026-12-17T00:00:00Z', ?, '2026-12-17T00:00:00Z', '2026-12-17T00:00:00Z');",
            (cid, es.evidence_set_id, es.handover_package_id, es.handover_digest, es.closure_id, json.dumps(list(es.expected_experiment_ids)), es.model_dump_json()),
        )
        conn.execute("DROP TABLE expected_evaluation_plans;")
        conn.execute("UPDATE schema_metadata SET value = '1.3.0' WHERE key = 'schema_version';")
        conn.commit()
    finally:
        conn.close()

    # Migrate cleanly to 1.4.0: historical row preserved, zero plan fabricated, certification refused!
    from agent.selection.service import SelectionService

    reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    reg2.initialize_storage()
    svc2 = SelectionService(config=valid_agent_config, campaign_registry=reg2)
    assert svc2.repository.get_evaluation_plan(cid) is None
    assert svc2.repository.get_evidence_set(cid) is not None
    with pytest.raises(SelectionEvidenceError, match="Historical pre-plan|pre-v1.4.0"):
        svc2.create_evaluation_plan(handover)
    with pytest.raises(SelectionEvidenceError, match="pre-v1.4.0"):
        svc2.select_champion(handover)


def test_unsupported_future_schema_version_fails_closed(tmp_path: Path) -> None:
    db_path = tmp_path / "future_v2.sqlite3"
    backend = SqliteCampaignRegistry(db_path)
    backend.initialize()

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "UPDATE schema_metadata SET value = '2.0.0' WHERE key = 'schema_version';"
        )
        conn.commit()
    finally:
        conn.close()

    bad = SqliteCampaignRegistry(db_path)
    with pytest.raises(PersistenceError, match="Unsupported registry schema_version"):
        bad.initialize()


def test_recovery_across_all_phase10_crash_windows(tmp_path: Path, valid_agent_config) -> None:
    cid = "camp-p10-crash"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=4)
    ctrl = env["controller"]
    svc = env["service"]
    reg = env["registry"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        snap = svc.build_selection_snapshot(handover)
        fbs = [
            judge.evaluate_candidate(snapshot=snap, candidate=c, scenario="eligible_pass", eval_suffix=f"r{i}")
            for i, c in enumerate(snap.optimized_candidates)
        ]

        def _crash() -> None:
            raise _InjectedCrash("Crash before tx commit")

        # Window 0: crash before plan creation -> no plan persisted, clean retry succeeds
        with pytest.raises(_InjectedCrash):
            svc.create_evaluation_plan(handover, _pre_tx_hook=_crash)
        assert svc.repository.get_evaluation_plan(cid) is None
        svc.create_evaluation_plan(handover)

        # Window 1: crash before feedback ingestion -> no partial feedback persisted, clean retry succeeds
        with pytest.raises(_InjectedCrash):
            svc.ingest_synthetic_feedback(handover, fbs[0], _pre_tx_hook=_crash)
        assert svc.repository.list_feedback(cid) == ()

        for fb in fbs:
            svc.ingest_synthetic_feedback(handover, fb)

        # Window 2: crash before evidence set closure -> set not closed yet, retry succeeds
        with pytest.raises(_InjectedCrash):
            svc.close_synthetic_evidence_set(handover, _pre_tx_hook=_crash)
        assert svc.repository.get_evidence_set(cid) is None
        svc.close_synthetic_evidence_set(handover)

        # Window 3: crash before selection persistence -> retry persists identical decision
        with pytest.raises(_InjectedCrash):
            svc.select_champion(handover, _pre_tx_hook=_crash)
        assert svc.repository.get_selection_decision(cid) is None
        dec = svc.select_champion(handover)
        assert dec.selection_outcome == SelectionOutcomeStatus.CHAMPION_SELECTED

        # Window 4: crash before freeze persistence -> retry freezes cleanly
        with pytest.raises(_InjectedCrash):
            svc.freeze_champion(handover, _pre_tx_hook=_crash)
        assert svc.repository.get_frozen_champion(cid) is None
        freeze_rec, created = svc.freeze_champion(handover)
        assert created is True
        assert svc.verify_freeze(freeze_rec) == freeze_rec

        # Ambiguous integrity incident is never auto-repaired across status/select calls
        reg.record_integrity_incident(cid, reason="Ambiguous recovery test block")
        status = svc.inspect_status(handover)
        assert status.blocked_integrity is True
        assert status.selection_state == SelectionOutcomeStatus.BLOCKED_INTEGRITY
    finally:
        ctrl.close()
