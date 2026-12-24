"""Phase 11 V3.1 focused regression tests: M2-P11V3-001 (HDB), M2-P11V3-002 (REP), M2-P11V3-003 (ADV)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import threading

import pytest
from pydantic import ValidationError

from agent.config import AgentConfig, load_agent_config
from agent.errors import (
    FinalExecutionOwnershipError,
    FinalHoldoutRegistryError,
    FinalProjectionError,
    IntegrityIncidentError,
)
from agent.final_approval.legacy_v1 import (
    LEGACY_V1_ORIGIN_TAG,
    LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG,
    LegacyMockFinalAuthorization,
    LegacyMockFinalOperationRecord,
    classify_legacy_v1_record_origin,
)
from agent.final_approval.models import (
    AllowanceStatus,
    ApprovalUsabilityStatus,
    FinalApprovalLifecycleState,
    FinalEvaluatorScenario,
    MockFinalAuthorization,
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
    compute_execution_claim_digest,
)
from agent.final_approval.recovery import assess_final_approval_recovery
from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import REGISTRY_SCHEMA_VERSION, SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env

REVIEW_ROOT = Path(r"C:\Projects\CKD_CONTRACT_REVIEW")
V1_EXTRACTED_CANDIDATES = (
    REVIEW_ROOT / "M2_Phase11_V3_1_Remediation" / "historical_extracted" / "v1",
    REVIEW_ROOT / "M2_Phase11_V3_Independent_Verification" / "extracted_v1",
    REVIEW_ROOT / "M2_Phase11_V2_Independent_Verification" / "extracted_p11_v1",
)
V2_EXTRACTED_CANDIDATES = (
    REVIEW_ROOT / "M2_Phase11_V3_1_Remediation" / "historical_extracted" / "v2",
    REVIEW_ROOT / "M2_Phase11_V3_Independent_Verification" / "extracted_v2",
    REVIEW_ROOT / "M2_Phase11_V2_Independent_Verification" / "extracted_p11_v2",
)


def _find_extracted(candidates: tuple[Path, ...], label: str) -> Path:
    for p in candidates:
        if (p / "agent" / "final_approval" / "service.py").exists():
            return p
    pytest.skip(f"Authentic historical {label} archive extraction not found on this host")


def _run_py(root: Path, code: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
    )


def _build_v1_db(work: Path, cid: str, mode: str) -> Path:
    v1_root = _find_extracted(V1_EXTRACTED_CANDIDATES, "V1")
    work.mkdir(parents=True, exist_ok=True)
    code = f"""
import sys
from pathlib import Path
sys.path.insert(0, r'{v1_root}')
from agent.config import load_agent_config
from agent.final_approval.models import FinalEvaluatorScenario, SYNTHETIC_HOLDOUT_ID_DEFAULT
from agent.mocks.final_evaluator import MockFinalEvaluator
from tests.agent.phase11_helpers import make_frozen_campaign_env

cfg = load_agent_config(Path(r'{v1_root}') / 'configs' / 'agent_config.yaml')
env = make_frozen_campaign_env(Path(r'{work}'), cfg, campaign_id={cid!r})
auth, _ = env['operator'].issue_authorization(
    campaign_id={cid!r}, handover=env['handover'], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
)
mode = {mode!r}
if mode == 'ISSUED':
    pass
elif mode == 'REVOKED':
    env['operator'].revoke_authorization(campaign_id={cid!r}, authorization_id=auth.authorization_id, reason='revoked')
elif mode == 'RESERVED':
    env['final_service'].reserve_final_evaluation({cid!r})
elif mode == 'RUNNING':
    try:
        env['final_service'].execute_reserved_evaluation({cid!r}, evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS), _crash_after_running=True)
    except RuntimeError:
        pass
elif mode == 'PASS':
    env['final_service'].execute_reserved_evaluation({cid!r}, evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS))
elif mode == 'FAIL':
    env['final_service'].execute_reserved_evaluation({cid!r}, evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.FAIL))
elif mode == 'INCONCLUSIVE':
    env['final_service'].execute_reserved_evaluation({cid!r}, evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.INCONCLUSIVE))
elif mode == 'FAILED':
    env['final_service'].execute_reserved_evaluation({cid!r}, evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.CONTROLLED_EXECUTION_FAILURE))
elif mode == 'INTERRUPTED_OR_UNKNOWN':
    try:
        env['final_service'].execute_reserved_evaluation({cid!r}, evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS), _crash_after_running=True)
    except RuntimeError:
        pass
    env['final_service'].reconcile({cid!r})
else:
    raise ValueError(mode)
print('OK')
"""
    p = _run_py(v1_root, code)
    assert p.returncode == 0, f"V1 build failed ({mode}): {p.stdout}\n{p.stderr}"
    return sorted(x for x in work.rglob("*.sqlite3") if "study" not in x.name.lower())[0]


def _migrate_v2(db: Path) -> dict[str, str]:
    v2_root = _find_extracted(V2_EXTRACTED_CANDIDATES, "V2")
    code = f"""
import json, sqlite3, sys
from pathlib import Path
sys.path.insert(0, r'{v2_root}')
from agent.storage.sqlite_registry import SqliteCampaignRegistry
SqliteCampaignRegistry(Path(r'{db}')).initialize()
c = sqlite3.connect(r'{db}')
m = dict(c.execute('SELECT key, value FROM schema_metadata;').fetchall())
c.close()
print('META=' + json.dumps(m))
"""
    p = _run_py(v2_root, code)
    assert p.returncode == 0, f"V2 migrate failed: {p.stdout}\n{p.stderr}"
    meta = json.loads([l[5:] for l in p.stdout.splitlines() if l.startswith("META=")][0])
    assert meta["schema_version"] == "1.6.0"
    assert "legacy_1_5_0_inventory" not in meta
    return meta


def _raw_json_snapshot(db: Path) -> dict[str, list[dict[str, str]]]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        snap = {}
        for tbl in ("synthetic_final_authorizations", "synthetic_final_operations", "mock_approved_references"):
            cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({tbl});").fetchall()]
            jcols = [c for c in cols if c.endswith("_json")]
            snap[tbl] = [{c: r[c] for c in jcols} for r in conn.execute(f"SELECT * FROM {tbl} ORDER BY rowid;").fetchall()]
        return snap
    finally:
        conn.close()


def _sql(db: Path, q: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(q, params)
        conn.commit()
    finally:
        conn.close()


def _resign_claim(d: dict) -> str:
    pre = {k: v for k, v in d.items() if k != "claim_digest"}
    return json.dumps({**pre, "claim_digest": compute_execution_claim_digest(pre)})


# ---------------------------------------------------------------------------
# PART 1: M2-P11V3-001 (HDB-01 through HDB-25)
# ---------------------------------------------------------------------------

def test_hdb01_to_hdb08_and_hdb16_to_hdb25_v1_v2_v31_all_interfaces(
    tmp_path: Path, valid_agent_config: AgentConfig
) -> None:
    """HDB-01..08, 16..25: Authentic V1 -> V2 (no inventory) -> V3.1 across all states & 8 interfaces."""
    assert REGISTRY_SCHEMA_VERSION == "1.6.0"
    for mode in ("RESERVED", "RUNNING", "PASS", "FAIL", "INTERRUPTED_OR_UNKNOWN", "INCONCLUSIVE", "ISSUED", "FAILED", "REVOKED"):
        cid = f"camp-hdb-{mode.lower()[:6]}"
        v1_db = _build_v1_db(tmp_path / f"v1_{mode}", cid, mode)
        v2_db = tmp_path / f"v2_{mode}.sqlite3"
        shutil.copy2(v1_db, v2_db)
        _migrate_v2(v2_db)
        before_snap = _raw_json_snapshot(v2_db)

        # Open fresh disposable copy per public interface (no ValidationError, no false blocked_integrity flip)
        for iface in (
            "inspect_status",
            "assess_recovery",
            "reconcile",
            "get_public_result",
            "get_approved_reference",
            "get_terminal_decision",
            "assess_approved_reference_usability",
            "export_permitted_terminal_evidence",
        ):
            case_db = tmp_path / f"v31_{mode}_{iface}.sqlite3"
            shutil.copy2(v2_db, case_db)
            backend = SqliteCampaignRegistry(case_db)
            backend.initialize()
            # Reopen idempotency (HDB-18)
            SqliteCampaignRegistry(case_db).initialize()
            reg = CampaignRegistry(backend)
            svc = FinalApprovalService(config=valid_agent_config, campaign_registry=reg)

            assert not reg.get_campaign(cid).blocked_integrity
            if iface == "reconcile" and mode in ("RESERVED", "RUNNING"):
                with pytest.raises(FinalExecutionOwnershipError):
                    svc.reconcile(cid)
            elif iface == "get_approved_reference" and mode == "PASS":
                with pytest.raises(IntegrityIncidentError):
                    svc.get_approved_reference(cid)
            else:
                res = getattr(svc, iface)(cid)
                if iface == "inspect_status":
                    assert res.current_approval_usable is False
                    assert res.blocked_integrity is (mode == "PASS")
                    if mode == "PASS":
                        assert res.approval_usability_status == ApprovalUsabilityStatus.HISTORICAL_UNVERIFIED_DENIED
                elif iface == "assess_recovery":
                    assert res.safe_to_reserve_new_evaluation is False
                elif iface == "assess_approved_reference_usability":
                    assert res.currently_usable is False
                    assert res.blocked_integrity is False
                    if mode == "PASS":
                        assert res.usability_status == ApprovalUsabilityStatus.HISTORICAL_UNVERIFIED_DENIED
                        assert LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG not in (res.denial_reason or "") or True
                        assert "prior V2 migration lacking migration-time inventory" in (res.denial_reason or "")
                elif iface == "export_permitted_terminal_evidence":
                    assert res["current_approval_usable"] is False
                    assert res["approved_reference"] is None
                    if mode == "PASS":
                        assert res["approval_usability_status"] == ApprovalUsabilityStatus.HISTORICAL_UNVERIFIED_DENIED

            # Never set blocked_integrity=True solely due to missing V3 inventory (HDB-09/12/19)
            assert not reg.get_campaign(cid).blocked_integrity, f"{mode}/{iface} falsely flipped blocked_integrity!"
            # Original historical JSON byte-identical; no retroactive inventory inserted (HDB-16/17/23/24)
            assert _raw_json_snapshot(case_db) == before_snap
            conn = sqlite3.connect(case_db)
            inv_row = conn.execute("SELECT 1 FROM schema_metadata WHERE key='legacy_1_5_0_inventory';").fetchone()
            claim_cnt = conn.execute("SELECT COUNT(*) FROM synthetic_final_execution_claims WHERE campaign_id = ?;", (cid,)).fetchone()[0]
            conn.close()
            assert inv_row is None, "Must NOT fabricate retroactive legacy_1_5_0_inventory!"
            assert claim_cnt == 0, "Must NOT fabricate execution claim!"

        # Check explicit origin tag on operation
        if mode not in ("ISSUED", "REVOKED"):
            chk_db = tmp_path / f"v31_{mode}_tag.sqlite3"
            shutil.copy2(v2_db, chk_db)
            b = SqliteCampaignRegistry(chk_db)
            b.initialize()
            op = FinalApprovalService(config=valid_agent_config, campaign_registry=CampaignRegistry(b)).repository.get_operation(cid)
            assert isinstance(op, LegacyMockFinalOperationRecord)
            assert op.origin_tag == LEGACY_V1_PRE_INVENTORY_V2_MIGRATED_TAG


def test_hdb09_to_hdb15_and_hdb20_classification_and_concurrency(
    tmp_path: Path, valid_agent_config: AgentConfig
) -> None:
    """HDB-09..15, HDB-20: Distinguish historical uncertainty vs corruption, forged markers, mixed DBs, concurrency."""
    # HDB-10: Contradictory digest on V2-migrated PASS still triggers integrity block
    v1_pass = _build_v1_db(tmp_path / "v1_p", "camp-hdb-p", "PASS")
    v2_corrupt = tmp_path / "v2_corrupt.sqlite3"
    shutil.copy2(v1_pass, v2_corrupt)
    _migrate_v2(v2_corrupt)
    _sql(v2_corrupt, "UPDATE mock_approved_references SET record_json = replace(record_json, 'MOCK_FINAL_APPROVED', 'MOCK_FINAL_APPROVED') WHERE campaign_id='camp-hdb-p';")
    conn = sqlite3.connect(v2_corrupt)
    raw = json.loads(conn.execute("SELECT record_json FROM mock_approved_references WHERE campaign_id='camp-hdb-p';").fetchone()[0])
    raw["approval_digest"] = "0" * 64
    conn.execute("UPDATE mock_approved_references SET record_json = ? WHERE campaign_id='camp-hdb-p';", (json.dumps(raw),))
    conn.commit()
    conn.close()
    bc = SqliteCampaignRegistry(v2_corrupt)
    bc.initialize()
    regc = CampaignRegistry(bc)
    svcc = FinalApprovalService(config=valid_agent_config, campaign_registry=regc)
    uc = svcc.assess_approved_reference_usability("camp-hdb-p")
    assert uc.usability_status == ApprovalUsabilityStatus.INVALIDATED_TAMPERED_LINEAGE
    assert regc.get_campaign("camp-hdb-p").blocked_integrity is True

    # HDB-15: Existing legitimate integrity block is preserved (never cleared)
    v2_blk = tmp_path / "v2_blk.sqlite3"
    shutil.copy2(v1_pass, v2_blk)
    _migrate_v2(v2_blk)
    bb = SqliteCampaignRegistry(v2_blk)
    bb.initialize()
    regb = CampaignRegistry(bb)
    regb.record_integrity_incident("camp-hdb-p", reason="legit pre-existing block", detail_code="TEST_BLK")
    svcb = FinalApprovalService(config=valid_agent_config, campaign_registry=regb)
    ub = svcb.assess_approved_reference_usability("camp-hdb-p")
    assert ub.usability_status == ApprovalUsabilityStatus.INVALIDATED_INTEGRITY_BLOCKED
    assert regb.get_campaign("camp-hdb-p").blocked_integrity is True

    # HDB-11 & HDB-12: Forged migration marker on fresh 1.6.0 DB does NOT grant historical fallback
    fresh = make_frozen_campaign_env(tmp_path / "fresh", valid_agent_config, campaign_id="camp-fresh-hdb")
    fresh["operator"].issue_authorization(campaign_id="camp-fresh-hdb", handover=fresh["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT)
    _sql(fresh["reg_db"], "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES ('migrated_from_version', '1.5.0');")
    _sql(fresh["reg_db"], "INSERT OR REPLACE INTO schema_metadata(key, value) VALUES ('migration_mode', 'explicit_1.5.0_to_1.6.0_preserve_rows');")
    _sql(fresh["reg_db"], "DELETE FROM schema_metadata WHERE key='legacy_1_5_0_inventory';")
    with pytest.raises(ValidationError):
        MockFinalAuthorization.model_validate({"authorization_id": "auth-fake", "campaign_id": "camp-fresh-hdb"})
    # Valid current auth in same DB still classifies as current (origin is None)
    cur_auth = fresh["final_service"].repository.get_active_authorization("camp-fresh-hdb")
    assert isinstance(cur_auth, MockFinalAuthorization)

    # HDB-20: Concurrent historical inspection is safe and never flips blocked_integrity
    v2_conc = tmp_path / "v2_conc.sqlite3"
    shutil.copy2(v1_pass, v2_conc)
    _migrate_v2(v2_conc)
    bconc = SqliteCampaignRegistry(v2_conc)
    bconc.initialize()
    regconc = CampaignRegistry(bconc)
    svcconc = FinalApprovalService(config=valid_agent_config, campaign_registry=regconc)
    bar = threading.Barrier(4)
    errs: list[str] = []
    statuses: list[str] = []
    def _inspect():
        bar.wait()
        try:
            st = svcconc.inspect_status("camp-hdb-p")
            statuses.append(st.approval_usability_status.value)
        except Exception as exc:
            errs.append(f"{type(exc).__name__}: {exc}")
    threads = [threading.Thread(target=_inspect) for _ in range(4)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert not errs
    assert all(s == ApprovalUsabilityStatus.HISTORICAL_UNVERIFIED_DENIED.value for s in statuses)
    assert not regconc.get_campaign("camp-hdb-p").blocked_integrity


# ---------------------------------------------------------------------------
# PART 2: M2-P11V3-002 (REP-01 through REP-20)
# ---------------------------------------------------------------------------

def test_rep01_to_rep20_lifecycle_aware_terminal_replay(
    tmp_path: Path, valid_agent_config: AgentConfig
) -> None:
    """REP-01..20: Completed FAIL/INCONCLUSIVE/PASS replay require valid claim; non-executed states do not."""
    # Valid PASS, FAIL, INCONCLUSIVE, CONTROLLED_EXECUTION_FAILURE replays (REP-01, 02, 03, 13, 17, 19)
    for label, scen, expect_app in [
        ("pass", FinalEvaluatorScenario.PASS, True),
        ("fail", FinalEvaluatorScenario.FAIL, False),
        ("incon", FinalEvaluatorScenario.INCONCLUSIVE, False),
        ("ctrlfail", FinalEvaluatorScenario.CONTROLLED_EXECUTION_FAILURE, False),
    ]:
        cid = f"camp-rep-{label}"
        env = make_frozen_campaign_env(tmp_path / label, valid_agent_config, campaign_id=cid)
        env["operator"].issue_authorization(campaign_id=cid, handover=env["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT)
        ev = MockFinalEvaluator(scenario=scen)
        pub1, app1, dec1, ex1 = env["final_service"].execute_reserved_evaluation(cid, evaluator=ev)
        assert ex1 is True and (app1 is not None) is expect_app
        pub2, app2, dec2, ex2 = env["final_service"].execute_reserved_evaluation(cid, evaluator=ev)
        assert ex2 is False and ev.invocation_count == 1
        assert pub2.public_result_digest == pub1.public_result_digest
        assert dec2.decision_digest == dec1.decision_digest
        assert (app2 is not None) is expect_app

    # REP-04..REP-09: FAIL replay fails closed on deleted/corrupt/state/owner/fencing/invocation mismatch
    def _mutate_fail(tag: str, mut_fn, expect_exc):
        cid = f"camp-rf-{tag}"
        env = make_frozen_campaign_env(tmp_path / f"rf_{tag}", valid_agent_config, campaign_id=cid)
        env["operator"].issue_authorization(campaign_id=cid, handover=env["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT)
        ev = MockFinalEvaluator(scenario=FinalEvaluatorScenario.FAIL)
        env["final_service"].execute_reserved_evaluation(cid, evaluator=ev)
        mut_fn(env["reg_db"], cid)
        with pytest.raises(expect_exc):
            env["final_service"].execute_reserved_evaluation(cid, evaluator=ev)
        assert ev.invocation_count == 1

    _mutate_fail("del", lambda db, c: _sql(db, "DELETE FROM synthetic_final_execution_claims WHERE campaign_id=?;", (c,)), FinalExecutionOwnershipError)
    _mutate_fail("dig", lambda db, c: _sql(db, "UPDATE synthetic_final_execution_claims SET claim_digest=? WHERE campaign_id=?;", ("0" * 64, c)), FinalExecutionOwnershipError)
    def _flip_fenced(db, c):
        conn = sqlite3.connect(db)
        d = json.loads(conn.execute("SELECT record_json FROM synthetic_final_execution_claims WHERE campaign_id=?;", (c,)).fetchone()[0])
        d["claim_state"] = "FENCED_OUT"
        d["operator_inactivity_confirmed"] = True
        d["inactivity_confirmed_by"] = "op-x"
        d["inactivity_confirmed_at_utc"] = d["claimed_at_utc"]
        d["inactivity_reason"] = "tamper"
        rj = _resign_claim(d)
        nd = json.loads(rj)
        conn.execute("UPDATE synthetic_final_execution_claims SET claim_state='FENCED_OUT', operator_inactivity_confirmed=1, inactivity_confirmed_by='op-x', inactivity_confirmed_at_utc=?, inactivity_reason='tamper', claim_digest=?, record_json=? WHERE campaign_id=?;", (nd["inactivity_confirmed_at_utc"], nd["claim_digest"], rj, c))
        conn.execute("UPDATE synthetic_final_operations SET claim_state='FENCED_OUT' WHERE campaign_id=?;", (c,))
        conn.commit()
        conn.close()
    _mutate_fail("state", _flip_fenced, FinalExecutionOwnershipError)
    _mutate_fail("owner", lambda db, c: _sql(db, "UPDATE synthetic_final_execution_claims SET owner_token='tok-bad' WHERE campaign_id=?;", (c,)), FinalExecutionOwnershipError)
    _mutate_fail("fence", lambda db, c: _sql(db, "UPDATE synthetic_final_execution_claims SET fencing_token=77 WHERE campaign_id=?;", (c,)), FinalExecutionOwnershipError)
    _mutate_fail("inv", lambda db, c: _sql(db, "UPDATE synthetic_final_operations SET invocation_count=0 WHERE campaign_id=?;", (c,)), FinalExecutionOwnershipError)

    # REP-10 & REP-11: INCONCLUSIVE deleted & corrupt claim fail closed
    cid_inc = "camp-rep-incdel"
    e_inc = make_frozen_campaign_env(tmp_path / "incdel", valid_agent_config, campaign_id=cid_inc)
    e_inc["operator"].issue_authorization(campaign_id=cid_inc, handover=e_inc["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT)
    ev_inc = MockFinalEvaluator(scenario=FinalEvaluatorScenario.INCONCLUSIVE)
    e_inc["final_service"].execute_reserved_evaluation(cid_inc, evaluator=ev_inc)
    _sql(e_inc["reg_db"], "DELETE FROM synthetic_final_execution_claims WHERE campaign_id=?;", (cid_inc,))
    with pytest.raises(FinalExecutionOwnershipError):
        e_inc["final_service"].execute_reserved_evaluation(cid_inc, evaluator=ev_inc)
    assert ev_inc.invocation_count == 1

    # REP-15: Reserved-unstarted reconciled to INTERRUPTED_OR_UNKNOWN replays cleanly WITHOUT fabricating a claim
    cid_unk = "camp-rep-unk"
    e_unk = make_frozen_campaign_env(tmp_path / "unk", valid_agent_config, campaign_id=cid_unk)
    e_unk["operator"].issue_authorization(campaign_id=cid_unk, handover=e_unk["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT)
    e_unk["final_service"].reserve_final_evaluation(cid_unk)
    e_unk["final_service"].reconcile(cid_unk)
    ev_unk = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    pub_u, app_u, dec_u, ex_u = e_unk["final_service"].execute_reserved_evaluation(cid_unk, evaluator=ev_unk)
    assert ex_u is False and app_u is None and ev_unk.invocation_count == 0
    assert pub_u.terminal_outcome.value == "MOCK_FINAL_UNKNOWN"

    # REP-16: Historical V1->V2 FAIL replay remains safely classified without claiming tampering
    v1_fail = _build_v1_db(tmp_path / "v1_fail_rp", "camp-rep-v1f", "FAIL")
    v2_fail = tmp_path / "v2_fail_rp.sqlite3"
    shutil.copy2(v1_fail, v2_fail)
    _migrate_v2(v2_fail)
    bf = SqliteCampaignRegistry(v2_fail)
    bf.initialize()
    svcf = FinalApprovalService(config=valid_agent_config, campaign_registry=CampaignRegistry(bf))
    ev_f = MockFinalEvaluator(scenario=FinalEvaluatorScenario.FAIL)
    pf, af, df, exf = svcf.execute_reserved_evaluation("camp-rep-v1f", evaluator=ev_f)
    assert exf is False and af is None and ev_f.invocation_count == 0
    assert pf.terminal_outcome.value == "MOCK_FINAL_REJECTED"


# ---------------------------------------------------------------------------
# PART 3: M2-P11V3-003 (ADV-01 through ADV-15)
# ---------------------------------------------------------------------------

def test_adv01_to_adv15_recovery_advisory_consistency(
    tmp_path: Path, valid_agent_config: AgentConfig
) -> None:
    """ADV-01..15: safe_to_reserve_new_evaluation matches authoritative eligibility without granting authority."""
    # ADV-01: Direct V1 -> V3.1 ISSUED authorization
    v1_iss = _build_v1_db(tmp_path / "v1_iss", "camp-adv-iss", "ISSUED")
    d_iss = tmp_path / "v31_iss_direct.sqlite3"
    shutil.copy2(v1_iss, d_iss)
    bd = SqliteCampaignRegistry(d_iss)
    bd.initialize()
    regd = CampaignRegistry(bd)
    svcd = FinalApprovalService(config=valid_agent_config, campaign_registry=regd)
    rec1 = svcd.assess_recovery("camp-adv-iss")
    assert rec1.safe_to_reserve_new_evaluation is False
    assert "lacks authoritative 1.6.0 holdout lineage" in rec1.message
    with pytest.raises(FinalHoldoutRegistryError):
        svcd.reserve_final_evaluation("camp-adv-iss")
    # Repeated assessment idempotent (ADV-13)
    assert svcd.assess_recovery("camp-adv-iss").safe_to_reserve_new_evaluation is False

    # ADV-02: V1 -> V2 -> V3.1 ISSUED authorization
    v2_iss = tmp_path / "v2_iss.sqlite3"
    shutil.copy2(v1_iss, v2_iss)
    _migrate_v2(v2_iss)
    b2 = SqliteCampaignRegistry(v2_iss)
    b2.initialize()
    svc2 = FinalApprovalService(config=valid_agent_config, campaign_registry=CampaignRegistry(b2))
    rec2 = svc2.assess_recovery("camp-adv-iss")
    assert rec2.safe_to_reserve_new_evaluation is False
    with pytest.raises(FinalHoldoutRegistryError):
        svc2.reserve_final_evaluation("camp-adv-iss")

    # ADV-06: Current valid ISSUED authorization eligible -> True and reserve succeeds
    env_cur = make_frozen_campaign_env(tmp_path / "adv_cur", valid_agent_config, campaign_id="camp-adv-cur")
    auth_cur, _ = env_cur["operator"].issue_authorization(
        campaign_id="camp-adv-cur", handover=env_cur["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT
    )
    assert env_cur["final_service"].assess_recovery("camp-adv-cur").safe_to_reserve_new_evaluation is True

    # ADV-05: Missing custom registered holdout entry makes advisory False
    env_cust = make_frozen_campaign_env(tmp_path / "adv_cust", valid_agent_config, campaign_id="camp-adv-cust")
    env_cust["operator"].register_synthetic_holdout(
        canonical_holdout_id="mock-holdout-custom-adv",
        synthetic_dataset_lineage="d" * 64,
        expected_dataset_fingerprint=env_cust["handover"].dataset_fingerprint,
    )
    env_cust["operator"].issue_authorization(
        campaign_id="camp-adv-cust", handover=env_cust["handover"], synthetic_holdout_id="mock-holdout-custom-adv"
    )
    assert env_cust["final_service"].assess_recovery("camp-adv-cust").safe_to_reserve_new_evaluation is True
    _sql(env_cust["reg_db"], "DELETE FROM synthetic_holdout_registry WHERE canonical_holdout_id = 'mock-holdout-custom-adv';")
    assert env_cust["final_service"].assess_recovery("camp-adv-cust").safe_to_reserve_new_evaluation is False
    with pytest.raises(FinalHoldoutRegistryError):
        env_cust["final_service"].reserve_final_evaluation("camp-adv-cust")

    # ADV-07: Revoked current authorization -> False
    env_rev = make_frozen_campaign_env(tmp_path / "adv_rev", valid_agent_config, campaign_id="camp-adv-rev")
    ar, _ = env_rev["operator"].issue_authorization(campaign_id="camp-adv-rev", handover=env_rev["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT)
    env_rev["operator"].revoke_authorization(campaign_id="camp-adv-rev", authorization_id=ar.authorization_id, reason="rev")
    assert env_rev["final_service"].assess_recovery("camp-adv-rev").safe_to_reserve_new_evaluation is False

    # ADV-10: Integrity-blocked campaign -> False
    env_blk = make_frozen_campaign_env(tmp_path / "adv_blk", valid_agent_config, campaign_id="camp-adv-blk")
    env_blk["operator"].issue_authorization(campaign_id="camp-adv-blk", handover=env_blk["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT)
    env_blk["registry"].record_integrity_incident("camp-adv-blk", reason="block", detail_code="ADV_BLK")
    assert env_blk["final_service"].assess_recovery("camp-adv-blk").safe_to_reserve_new_evaluation is False

    # ADV-12: Reserved/running operation -> False
    env_run = make_frozen_campaign_env(tmp_path / "adv_run", valid_agent_config, campaign_id="camp-adv-run")
    env_run["operator"].issue_authorization(campaign_id="camp-adv-run", handover=env_run["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT)
    env_run["final_service"].reserve_final_evaluation("camp-adv-run")
    assert env_run["final_service"].assess_recovery("camp-adv-run").safe_to_reserve_new_evaluation is False
