"""Phase 11 V3 tests for M2-P11V2-002: authentic V1 (1.5.0) record compatibility & current strictness."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import zipfile

import pytest
from pydantic import ValidationError

from agent.errors import (
    FinalExecutionOwnershipError,
    FinalHoldoutRegistryError,
    FinalProjectionError,
    IntegrityIncidentError,
    PersistenceError,
)
from agent.final_approval.legacy_v1 import (
    LEGACY_V1_ORIGIN_TAG,
    LegacyMockApprovedReference,
    LegacyMockFinalAuthorization,
    LegacyMockFinalOperationRecord,
)
from agent.final_approval.models import (
    AllowanceStatus,
    ApprovalUsabilityStatus,
    FinalApprovalLifecycleState,
    FinalApprovalOutcome,
    FinalAuthorizationState,
    FinalEvaluationExecutionStatus,
    FinalEvaluatorScenario,
    MockApprovedReference,
    MockFinalAuthorization,
    MockFinalEvaluationRequest,
    MockFinalEvaluationReservation,
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
)
from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.mocks.final_operator import MockIndependentOperator
from agent.registry import CampaignRegistry
from agent.registry_models import REGISTRY_SCHEMA_VERSION
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env, sha256_hex

V1_ARCHIVE_PATH = Path(r"C:\Projects\CKD_CONTRACT_REVIEW\M2_Agent_Phase11_V1.zip")
_FORBIDDEN_CANARY_TOKENS = (
    "CANARY_V1_DIAGNOSTIC_SECRET_42",
    "secret_canary_auroc",
    "synthetic_diagnostic_metrics",
)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.fixture(scope="module")
def authentic_v1_databases(tmp_path_factory) -> dict[str, dict]:
    """Generate genuine Phase 11 V1 (1.5.0) databases directly using immutable M2_Agent_Phase11_V1.zip."""

    if not V1_ARCHIVE_PATH.is_file():
        pytest.skip(f"Historical archive not present at {V1_ARCHIVE_PATH}")

    work = tmp_path_factory.mktemp("v1_authentic_fixtures")
    v1_src = work / "extracted_v1"
    v1_src.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(V1_ARCHIVE_PATH, "r") as zf:
        zf.extractall(v1_src)

    builder = work / "build_v1_fixtures.py"
    builder.write_text(
        f"""
import json, sqlite3, sys
from pathlib import Path

V1_SRC = Path(r'{v1_src}')
WORK = Path(r'{work}')
sys.path.insert(0, str(V1_SRC))

from agent.config import load_agent_config
from agent.final_approval.models import FinalEvaluatorScenario, MockPrivateFinalEvaluationRecord, compute_private_result_digest
from agent.mocks.final_evaluator import MockFinalEvaluator
from tests.agent.phase11_helpers import make_frozen_campaign_env

cfg = load_agent_config(V1_SRC / 'configs' / 'agent_config.yaml')
out = {{}}

class _CanaryV1Evaluator:
    def __init__(self, sc):
        self.inner = MockFinalEvaluator(scenario=sc)
    def evaluate_reserved(self, *, request, reservation):
        rec = self.inner.evaluate_reserved(request=request, reservation=reservation)
        d = rec.model_dump()
        if d['execution_status'] == 'COMPLETED':
            d['synthetic_diagnostic_metrics'] = {{**d['synthetic_diagnostic_metrics'], 'secret_canary_auroc': 0.99123}}
            d['error_summary'] = 'CANARY_V1_DIAGNOSTIC_SECRET_42'
        else:
            d['error_summary'] = 'CANARY_V1_DIAGNOSTIC_SECRET_42'
        d.pop('private_result_digest', None)
        return MockPrivateFinalEvaluationRecord.model_validate({{**d, 'private_result_digest': compute_private_result_digest(d)}})

scenarios = [
    ('v1_issued', 'camp-v1-issued', None, False),
    ('v1_revoked', 'camp-v1-revoked', None, False),
    ('v1_reserved', 'camp-v1-reserved', None, False),
    ('v1_running', 'camp-v1-running', 'pass', True),
    ('v1_pass', 'camp-v1-pass', 'pass', False),
    ('v1_fail', 'camp-v1-fail', 'fail', False),
    ('v1_inconclusive', 'camp-v1-inc', 'inconclusive', False),
    ('v1_failed', 'camp-v1-failed', 'controlled_execution_failure', False),
    ('v1_unknown', 'camp-v1-unk', 'interrupted_or_unknown', False),
]

for key, cid, scen, crash_running in scenarios:
    cdir = WORK / key
    env = make_frozen_campaign_env(cdir, cfg, campaign_id=cid)
    hid = f'mock-holdout-{{key}}'
    auth, _ = env['operator'].issue_authorization(campaign_id=cid, handover=env['handover'], synthetic_holdout_id=hid)
    if key == 'v1_revoked':
        env['operator'].revoke_authorization(campaign_id=cid, authorization_id=auth.authorization_id, reason='V1 pre-res revoke')
    elif key == 'v1_reserved':
        env['final_service'].reserve_final_evaluation(cid)
    elif crash_running:
        try:
            env['final_service'].execute_reserved_evaluation(cid, evaluator=_CanaryV1Evaluator(FinalEvaluatorScenario(scen)), _crash_after_running=True)
        except RuntimeError:
            pass
    elif scen is not None:
        env['final_service'].execute_reserved_evaluation(cid, evaluator=_CanaryV1Evaluator(FinalEvaluatorScenario(scen)))
    out[key] = {{'campaign_id': cid, 'holdout_id': hid, 'db': str(env['reg_db'])}}

(WORK / 'fixtures.json').write_text(json.dumps(out, indent=2), encoding='utf-8')
""",
        encoding="utf-8",
    )
    subprocess.run(
        [sys.executable, "-B", str(builder)],
        cwd=str(v1_src),
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads((work / "fixtures.json").read_text(encoding="utf-8"))


def _copy_fixture_db(fixture: dict, dst: Path) -> Path:
    dst.write_bytes(Path(fixture["db"]).read_bytes())
    return dst


def _snapshot_raw_rows(db_path: Path) -> dict[str, dict]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return {
            "authorizations": {
                r["authorization_id"]: _sha256_text(r["record_json"])
                for r in conn.execute("SELECT authorization_id, record_json FROM synthetic_final_authorizations;").fetchall()
            },
            "operations": {
                r["evaluation_op_id"]: (
                    _sha256_text(r["request_json"]),
                    _sha256_text(r["reservation_json"]),
                )
                for r in conn.execute("SELECT evaluation_op_id, request_json, reservation_json FROM synthetic_final_operations;").fetchall()
            },
            "approved_references": {
                r["approval_id"]: _sha256_text(r["record_json"])
                for r in conn.execute("SELECT approval_id, record_json FROM mock_approved_references;").fetchall()
            },
            "allowances": {
                r["allowance_key"]: (r["synthetic_holdout_id"], r["allowance_status"])
                for r in conn.execute("SELECT allowance_key, synthetic_holdout_id, allowance_status FROM synthetic_holdout_allowances;").fetchall()
            },
        }
    finally:
        conn.close()


def test_p11_v3_002_authentic_v1_issued_revoked_and_reserved_states(
    tmp_path: Path, valid_agent_config, authentic_v1_databases
) -> None:
    """Tests #1 & #2: Authentic V1 ISSUED, REVOKED, and RESERVED inspect cleanly and cannot run or reserve in 1.6.0."""

    # ISSUED
    db_i = _copy_fixture_db(authentic_v1_databases["v1_issued"], tmp_path / "issued.sqlite3")
    reg_i = CampaignRegistry(SqliteCampaignRegistry(db_i))
    reg_i.backend.initialize()
    svc_i = FinalApprovalService(config=valid_agent_config, campaign_registry=reg_i)
    cid_i = authentic_v1_databases["v1_issued"]["campaign_id"]
    st_i = svc_i.inspect_status(cid_i)
    assert st_i.lifecycle_state == FinalApprovalLifecycleState.MOCK_AUTHORIZED
    assert st_i.authorization_state == FinalAuthorizationState.ISSUED
    assert st_i.current_approval_usable is False
    auth_i = svc_i.repository.get_active_authorization(cid_i)
    assert isinstance(auth_i, LegacyMockFinalAuthorization)
    with pytest.raises(FinalHoldoutRegistryError):
        svc_i.reserve_final_evaluation(cid_i)
    with pytest.raises(FinalHoldoutRegistryError):
        svc_i.execute_reserved_evaluation(cid_i, evaluator=MockFinalEvaluator())

    # REVOKED
    db_rv = _copy_fixture_db(authentic_v1_databases["v1_revoked"], tmp_path / "revoked.sqlite3")
    reg_rv = CampaignRegistry(SqliteCampaignRegistry(db_rv))
    reg_rv.backend.initialize()
    svc_rv = FinalApprovalService(config=valid_agent_config, campaign_registry=reg_rv)
    cid_rv = authentic_v1_databases["v1_revoked"]["campaign_id"]
    st_rv = svc_rv.inspect_status(cid_rv)
    assert st_rv.lifecycle_state == FinalApprovalLifecycleState.FROZEN_AWAITING_AUTHORIZATION
    assert st_rv.authorization_id is None and st_rv.current_approval_usable is False
    all_rv = svc_rv.repository.list_authorizations(cid_rv)
    assert len(all_rv) == 1 and isinstance(all_rv[0], LegacyMockFinalAuthorization)
    assert all_rv[0].authorization_state == FinalAuthorizationState.REVOKED

    # RESERVED
    db_rs = _copy_fixture_db(authentic_v1_databases["v1_reserved"], tmp_path / "reserved.sqlite3")
    reg_rs = CampaignRegistry(SqliteCampaignRegistry(db_rs))
    reg_rs.backend.initialize()
    svc_rs = FinalApprovalService(config=valid_agent_config, campaign_registry=reg_rs)
    cid_rs = authentic_v1_databases["v1_reserved"]["campaign_id"]
    st_rs = svc_rs.inspect_status(cid_rs)
    assert st_rs.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_RESERVED
    assert st_rs.execution_status == FinalEvaluationExecutionStatus.RESERVED
    assert st_rs.allowance_status == AllowanceStatus.RESERVED
    assert st_rs.current_approval_usable is False
    rec_rs = svc_rs.assess_recovery(cid_rs)
    assert rec_rs.requires_explicit_reconciliation is True and rec_rs.safe_to_reserve_new_evaluation is False
    ev_rs = MockFinalEvaluator()
    with pytest.raises(FinalHoldoutRegistryError):
        svc_rs.execute_reserved_evaluation(cid_rs, evaluator=ev_rs)
    with pytest.raises(FinalExecutionOwnershipError):
        svc_rs.reconcile(cid_rs)
    assert ev_rs.invocation_count == 0


def test_p11_v3_002_authentic_v1_running_recovery_migration_idempotency_and_rollback(
    tmp_path: Path, valid_agent_config, authentic_v1_databases
) -> None:
    """Tests #3, #8, #9, #10, #11: M2-P11V2-002 corrected-behavior test on authentic V1 RUNNING DB."""

    db = _copy_fixture_db(authentic_v1_databases["v1_running"], tmp_path / "running.sqlite3")
    cid = authentic_v1_databases["v1_running"]["campaign_id"]
    pre_snap = _snapshot_raw_rows(db)

    # #10: Rollback after injected migration failure leaves V1 DB untouched in 1.5.0
    with pytest.raises(PersistenceError, match="rolled back"):
        SqliteCampaignRegistry(db).initialize(
            _migration_hook=lambda _c: (_ for _ in ()).throw(RuntimeError("Injected V3 migration rollback")),
        )
    conn_rb = sqlite3.connect(db)
    assert conn_rb.execute("SELECT value FROM schema_metadata WHERE key = 'schema_version';").fetchone()[0] == "1.5.0"
    conn_rb.close()

    # #9: Clean 1.5.0 -> 1.6.0 migration & idempotent re-initialize (retaining registry version 1.6.0)
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.backend.initialize()
    reg.backend.initialize()
    post_snap = _snapshot_raw_rows(db)
    assert post_snap == pre_snap  # #11: Original raw JSON, digests & allowances preserved byte-for-byte!

    # #8: Restart service
    reg_r = CampaignRegistry(SqliteCampaignRegistry(db))
    svc = FinalApprovalService(config=valid_agent_config, campaign_registry=reg_r)
    op = MockIndependentOperator(config=valid_agent_config, campaign_registry=reg_r)

    # Controlled inspection does NOT crash with pydantic.ValidationError!
    st = svc.inspect_status(cid)
    assert st.lifecycle_state == FinalApprovalLifecycleState.MOCK_FINAL_RUNNING
    assert st.execution_status == FinalEvaluationExecutionStatus.RUNNING
    assert st.allowance_status == AllowanceStatus.CONSUMED
    assert st.current_approval_usable is False
    op_rec = svc.repository.get_operation(cid)
    assert isinstance(op_rec, LegacyMockFinalOperationRecord) and op_rec.origin_tag == LEGACY_V1_ORIGIN_TAG

    rep = svc.assess_recovery(cid)
    assert rep.requires_explicit_reconciliation is True
    assert rep.safe_to_reserve_new_evaluation is False
    assert rep.allowance_consumed_or_locked is True

    # Legacy RUNNING recovery fails closed with structured FinalExecutionOwnershipError (NO ValidationError, NO retry!)
    with pytest.raises(FinalExecutionOwnershipError, match="without durable execution claim evidence"):
        svc.reconcile(cid)
    with pytest.raises(FinalExecutionOwnershipError, match="without durable execution claim evidence"):
        op.confirm_execution_inactivity(campaign_id=cid, reason="Legacy V1 check", verified_worker_inactive=True)
    with pytest.raises(FinalExecutionOwnershipError, match="without durable execution claim evidence"):
        svc.execute_reserved_evaluation(cid, evaluator=MockFinalEvaluator())

    # Zero fabricated claims or holdout registry rows
    conn_chk = sqlite3.connect(db)
    assert conn_chk.execute("SELECT COUNT(*) FROM synthetic_final_execution_claims;").fetchone()[0] == 0
    assert conn_chk.execute("SELECT COUNT(*) FROM synthetic_holdout_registry;").fetchone()[0] == 0
    conn_chk.close()


def test_p11_v3_002_authentic_v1_completed_pass_fail_inc_failed_unknown_and_canary_isolation(
    tmp_path: Path, valid_agent_config, authentic_v1_databases
) -> None:
    """Tests #4, #5, #6, #7, #14, #15 & Section 24: Authentic V1 terminal states remain readable & preserved,
    PASS historical approval denies operational usability, zero allowance reset, zero canary leakage."""

    # PASS (historical approved reference)
    db_pass = _copy_fixture_db(authentic_v1_databases["v1_pass"], tmp_path / "pass.sqlite3")
    cid_pass = authentic_v1_databases["v1_pass"]["campaign_id"]
    pre_pass = _snapshot_raw_rows(db_pass)

    reg_p = CampaignRegistry(SqliteCampaignRegistry(db_pass))
    reg_p.backend.initialize()
    assert _snapshot_raw_rows(db_pass) == pre_pass  # Byte-for-byte preservation

    svc_p = FinalApprovalService(config=valid_agent_config, campaign_registry=reg_p)
    raw_hist = svc_p.repository.get_raw_historical_approved_reference(cid_pass)
    assert isinstance(raw_hist, LegacyMockApprovedReference)
    assert raw_hist.historical_unverified is True and raw_hist.canonical_holdout_id is None

    usability = svc_p.assess_approved_reference_usability(cid_pass)
    assert usability.usability_status == ApprovalUsabilityStatus.HISTORICAL_UNVERIFIED_DENIED
    assert usability.currently_usable is False
    assert usability.historical_approval_present is True
    assert usability.historical_approval_id == raw_hist.approval_id
    assert usability.approved_reference is None

    with pytest.raises(IntegrityIncidentError, match="Historical Phase 11 V1"):
        svc_p.get_approved_reference(cid_pass)

    st_p = svc_p.inspect_status(cid_pass)
    assert st_p.current_approval_usable is False
    assert st_p.approval_id is None
    assert st_p.historical_approval_id == raw_hist.approval_id
    assert st_p.historical_terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED
    assert st_p.approval_usability_status == ApprovalUsabilityStatus.HISTORICAL_UNVERIFIED_DENIED

    exp_p = svc_p.export_permitted_terminal_evidence(cid_pass)
    assert exp_p["current_approval_usable"] is False and exp_p["approved_reference"] is None
    assert exp_p["historical_approval_id"] == raw_hist.approval_id

    ev_replay = MockFinalEvaluator()
    with pytest.raises(IntegrityIncidentError):
        svc_p.execute_reserved_evaluation(cid_pass, evaluator=ev_replay)
    assert ev_replay.invocation_count == 0

    # Zero canary leakage across all V1 compatibility projections
    scan_blob = json.dumps(
        {
            "status": st_p.model_dump(mode="json"),
            "usability": usability.model_dump(mode="json"),
            "recovery": svc_p.assess_recovery(cid_pass).model_dump(mode="json"),
            "export": exp_p,
            "public_result": svc_p.get_public_result(cid_pass).model_dump(mode="json"),
            "legacy_auth": svc_p.repository.get_active_authorization(cid_pass).model_dump(mode="json"),
            "legacy_raw_app": raw_hist.model_dump(mode="json"),
        }
    )
    for tok in _FORBIDDEN_CANARY_TOKENS:
        assert tok not in scan_blob

    # #15: Consumed legacy allowance preserved & blocks new campaign in same DB on default or legacy ID
    allow_row = sqlite3.connect(db_pass).execute(
        "SELECT historical_unverified, canonical_holdout_id, allowance_status FROM synthetic_holdout_allowances;"
    ).fetchone()
    assert allow_row == (1, None, "CONSUMED")

    from tests.agent.test_phase11_remediation_m2p11_001 import _make_frozen_in_shared_db

    _, ho_new, _, _, op_new = _make_frozen_in_shared_db(
        tmp_path / "after_pass", valid_agent_config, "camp-after-v1pass", shared_db=db_pass
    )
    with pytest.raises(FinalHoldoutRegistryError):
        op_new.issue_authorization(
            campaign_id="camp-after-v1pass",
            handover=ho_new,
            synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
        )

    # #5 & #6: V1 FAIL, INCONCLUSIVE, FAILED, INTERRUPTED_OR_UNKNOWN inspect cleanly & leak zero canaries
    expected_map = [
        ("v1_fail", FinalApprovalLifecycleState.MOCK_FINAL_REJECTED, FinalApprovalOutcome.MOCK_FINAL_REJECTED),
        ("v1_inconclusive", FinalApprovalLifecycleState.MOCK_FINAL_INCONCLUSIVE, FinalApprovalOutcome.MOCK_FINAL_INCONCLUSIVE),
        ("v1_failed", FinalApprovalLifecycleState.MOCK_FINAL_FAILED, FinalApprovalOutcome.MOCK_FINAL_FAILED),
        ("v1_unknown", FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN, FinalApprovalOutcome.MOCK_FINAL_UNKNOWN),
    ]
    for idx, (fkey, exp_state, exp_out) in enumerate(expected_map):
        dbf = _copy_fixture_db(authentic_v1_databases[fkey], tmp_path / f"{fkey}_{idx}.sqlite3")
        regf = CampaignRegistry(SqliteCampaignRegistry(dbf))
        regf.backend.initialize()
        svcf = FinalApprovalService(config=valid_agent_config, campaign_registry=regf)
        cidf = authentic_v1_databases[fkey]["campaign_id"]
        stf = svcf.inspect_status(cidf)
        assert stf.lifecycle_state == exp_state
        assert stf.historical_terminal_outcome == exp_out
        assert stf.current_approval_usable is False and stf.approval_id is None
        assert svcf.get_approved_reference(cidf) is None
        blob = json.dumps(svcf.export_permitted_terminal_evidence(cidf))
        for tok in _FORBIDDEN_CANARY_TOKENS:
            assert tok not in blob


def test_p11_v3_002_current_schema_strictness_and_malformed_current_record_rejected(
    tmp_path: Path, valid_agent_config, authentic_v1_databases
) -> None:
    """Tests #12 & #13: Current models reject missing V2/V3 fields; malformed 1.6.0 rows NEVER enter legacy mode."""

    # #12: Current Pydantic models strictly require canonical_holdout_id and synthetic_dataset_lineage
    env = make_frozen_campaign_env(tmp_path / "strict", valid_agent_config, campaign_id="v3-strict-now")
    env["operator"].issue_authorization(
        campaign_id="v3-strict-now", handover=env["handover"], synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT
    )
    pub, app, dec, _ = env["final_service"].execute_reserved_evaluation(
        "v3-strict-now", evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    )
    assert app is not None
    auth_dict = env["final_service"].repository.get_active_authorization("v3-strict-now").model_dump(mode="json")
    op_rec = env["final_service"].repository.get_operation("v3-strict-now")
    req_dict = op_rec.request.model_dump(mode="json")
    res_dict = op_rec.reservation.model_dump(mode="json")
    app_dict = app.model_dump(mode="json")

    for cls, payload in (
        (MockFinalAuthorization, auth_dict),
        (MockFinalEvaluationRequest, req_dict),
        (MockFinalEvaluationReservation, res_dict),
        (MockApprovedReference, app_dict),
    ):
        bad = dict(payload)
        bad.pop("canonical_holdout_id", None)
        bad.pop("synthetic_dataset_lineage", None)
        with pytest.raises(ValidationError):
            cls.model_validate(bad)

    # #13a: Stripping canonical_holdout_id from a fresh 1.6.0 DB fails closed cleanly (never enters legacy mode)
    conn_fresh = sqlite3.connect(env["reg_db"])
    auth_bad_json = json.dumps({k: v for k, v in auth_dict.items() if k not in ("canonical_holdout_id", "synthetic_dataset_lineage")})
    conn_fresh.execute(
        "UPDATE synthetic_final_authorizations SET record_json = ? WHERE campaign_id = 'v3-strict-now';",
        (auth_bad_json,),
    )
    conn_fresh.commit()
    conn_fresh.close()
    svc_bad = FinalApprovalService(
        config=valid_agent_config, campaign_registry=CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
    )
    with pytest.raises(ValidationError):
        svc_bad.repository.get_active_authorization("v3-strict-now")

    # #13b: Even inside a genuinely migrated 1.5.0 -> 1.6.0 DB, an injected post-migration malformed row
    # NOT in legacy_1_5_0_inventory MUST NOT enter legacy compatibility mode!
    db_mig = _copy_fixture_db(authentic_v1_databases["v1_pass"], tmp_path / "mig_inject.sqlite3")
    SqliteCampaignRegistry(db_mig).initialize()
    conn_m = sqlite3.connect(db_mig)
    conn_m.execute(
        "UPDATE synthetic_final_authorizations SET record_json = ? WHERE campaign_id = ?;",
        (auth_bad_json, authentic_v1_databases["v1_pass"]["campaign_id"]),
    )
    conn_m.commit()
    conn_m.close()
    svc_m = FinalApprovalService(
        config=valid_agent_config, campaign_registry=CampaignRegistry(SqliteCampaignRegistry(db_mig))
    )
    with pytest.raises(ValidationError):
        svc_m.repository.get_active_authorization(authentic_v1_databases["v1_pass"]["campaign_id"])
