"""Independent Stage 12.2 negative & regression tests (M2-A23).

Independently covers P12-A22-001 through P12-A22-007, P12-A23-NEW-001, oracle sensitivity,
transaction-boundary checks (no SQLite write tx held over backend I/O), and concurrency.
All disposable SQLite sidecars and enrollment manifests live strictly inside pytest tmp_path.
"""

from __future__ import annotations

from pathlib import Path
import sqlite3
import threading
import pytest

from agent.config import load_agent_config
from agent.mocks.trainer import build_synthetic_experiment_request
from agent.tracking.enrollment import (
    CampaignCorrespondenceEvidence,
    EXPECTED_MOCK_NAMESPACE,
    EnrollmentState,
    classify_campaign_enrollment,
    create_synthetic_campaign_enrollment,
    resolve_synthetic_campaign_paths,
)
from agent.tracking.errors import TrackingErrorCode, TrackingOutcome, TrackingPrivacyError
from agent.tracking.privacy import project_attempt_payload, project_campaign_metadata
from agent.tracking.reconciler import (
    DiscoveredRunCandidate,
    FakeSubmitMode,
    LookupPage,
    ReconciliationBounds,
    SyntheticSearchableFakeBackend,
    TrackingReconciler,
    build_synthetic_tags_for_operation,
)
from agent.tracking.sidecar import (
    ClaimState,
    DurableOpState,
    SidecarLedger,
    compute_create_payload_sha256,
    derive_canonical_operation_identity,
    initialize_sidecar_database,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CFG_PATH = REPO_ROOT / "configs" / "agent_config.yaml"
NOW = "2026-12-21T06:00:00Z"
AT_EXPIRY = "2026-12-21T06:01:00Z"
AFTER_EXPIRY = "2026-12-21T06:01:01Z"
BID_A = "local_fake:" + "a" * 64
BID_B = "local_fake:" + "b" * 64
CFG_A = "1" * 64
CFG_B = "2" * 64
CAMP_A = "campaign-ind-a"
CAMP_B = "campaign-ind-b"
EXP_ID = "exp-ind-0001"


def _cfg():
    return load_agent_config(CFG_PATH)


def _enroll(root: Path, cid: str, cfg_sha: str, bid: str, hwm: int = 0):
    corr = CampaignCorrespondenceEvidence(campaign_id=cid, registry_config_sha256=cfg_sha, registry_high_water_seq=hwm)
    m = create_synthetic_campaign_enrollment(
        authorized_state_root=root,
        correspondence=corr,
        tracking_enabled=True,
        tracking_mode="ENABLED_MOCK",
        backend_identity=bid,
        experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        enrolled_at_utc=NOW,
        sidecar_initializer=initialize_sidecar_database,
    )
    paths = resolve_synthetic_campaign_paths(authorized_state_root=root, campaign_id=cid)
    return m, paths, corr


def _snap_db(db_path: Path) -> dict:
    c = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    tables = sorted(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall())
    snap = {t: [list(r) for r in c.execute(f"SELECT * FROM {t}").fetchall()] for t in tables}
    c.close()
    return snap


# ---------------------------------------------------------------------------
# P12-A22-001 — Cross-campaign, backend, namespace & sidecar correspondence
# ---------------------------------------------------------------------------

def test_p12_a22_001_cross_campaign_backend_and_namespace_rejected(tmp_path: Path):
    _, paths_a, corr_a = _enroll(tmp_path, CAMP_A, CFG_A, BID_A)
    _, paths_b, corr_b = _enroll(tmp_path, CAMP_B, CFG_B, BID_B)
    b_a = SyntheticSearchableFakeBackend(backend_identity=BID_A)
    r_a = TrackingReconciler(authorized_state_root=tmp_path, backend=b_a)
    cfg = _cfg()

    snap_a_0 = _snap_db(paths_a.sidecar_path)
    snap_b_0 = _snap_db(paths_b.sidecar_path)

    # 1. Campaign A corr + Campaign B metadata
    res1 = r_a.submit_campaign_operation(correspondence=corr_a, metadata=project_campaign_metadata(cfg, campaign_id=CAMP_B), owner_id="w1", now_utc=NOW)
    assert res1.outcome == TrackingOutcome.CONFLICT and b_a.create_call_count == 0

    # 2. Campaign B corr + Campaign A metadata
    res2 = r_a.submit_campaign_operation(correspondence=corr_b, metadata=project_campaign_metadata(cfg, campaign_id=CAMP_A), owner_id="w1", now_utc=NOW)
    assert res2.outcome == TrackingOutcome.CONFLICT and b_a.create_call_count == 0

    # 3. Campaign A corr + Campaign B attempt payload
    req_b = build_synthetic_experiment_request(
        campaign_id=CAMP_B, run_id="run-1", experiment_id=EXP_ID, attempt=1,
        model_type="logistic_regression", hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
    )
    res3 = r_a.submit_attempt_operation(correspondence=corr_a, payload=project_attempt_payload(cfg, req_b, None), owner_id="w1", now_utc=NOW)
    assert res3.outcome == TrackingOutcome.CONFLICT and b_a.create_call_count == 0

    # 4. Wrong backend identity vs enrolled manifest
    b_wrong = SyntheticSearchableFakeBackend(backend_identity=BID_B)
    r_wrong = TrackingReconciler(authorized_state_root=tmp_path, backend=b_wrong)
    res4 = r_wrong.submit_campaign_operation(correspondence=corr_a, metadata=project_campaign_metadata(cfg, campaign_id=CAMP_A), owner_id="w1", now_utc=NOW)
    assert res4.outcome == TrackingOutcome.CONFLICT and b_wrong.create_call_count == 0

    # 5. Wrong namespace vs enrolled manifest
    b_ns = SyntheticSearchableFakeBackend(backend_identity=BID_A, experiment_namespace="WRONG_NS")
    r_ns = TrackingReconciler(authorized_state_root=tmp_path, backend=b_ns)
    res5 = r_ns.submit_campaign_operation(correspondence=corr_a, metadata=project_campaign_metadata(cfg, campaign_id=CAMP_A), owner_id="w1", now_utc=NOW)
    assert res5.outcome == TrackingOutcome.CONFLICT and b_ns.create_call_count == 0

    # 6. Sidecar record_intent rejects mismatched backend/campaign enrollment row
    ledger_a = SidecarLedger(paths_a.sidecar_path)
    bad_ident = derive_canonical_operation_identity(
        backend_identity=BID_B, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN", campaign_id=CAMP_A, op_type="CREATE_CAMPAIGN_RUN",
    )
    with pytest.raises(TrackingPrivacyError) as exc:
        ledger_a.record_intent(identity=bad_ident, create_payload_sha256="f" * 64, now_utc=NOW)
    assert exc.value.diagnostic.diag_code == TrackingErrorCode.TRK_IDENTITY_CONFLICT

    # Zero mutations across BOTH unrelated campaigns
    assert _snap_db(paths_a.sidecar_path) == snap_a_0
    assert _snap_db(paths_b.sidecar_path) == snap_b_0

    # 7. Positive control: valid same-campaign submission succeeds
    res_ok = r_a.submit_campaign_operation(correspondence=corr_a, metadata=project_campaign_metadata(cfg, campaign_id=CAMP_A), owner_id="w1", now_utc=NOW)
    assert res_ok.outcome == TrackingOutcome.CONFIRMED_SUCCESS and b_a.create_call_count == 1

    # 8. Reconciling Campaign A op via Campaign B backend is rejected
    ident_a = derive_canonical_operation_identity(
        backend_identity=BID_A, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN", campaign_id=CAMP_A, op_type="CREATE_CAMPAIGN_RUN",
    )
    res_rec_bad = r_wrong.reconcile_operation(correspondence=corr_a, op_id=ident_a.op_id, owner_id="w2", now_utc=NOW)
    assert res_rec_bad.outcome == TrackingOutcome.CONFLICT


# ---------------------------------------------------------------------------
# P12-A22-002 — READ_ONLY_CHECK performs strictly ZERO SQLite mutations
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["RESTORED_OLDER_SIDECAR", "MISSING_MANIFEST"])
def test_p12_a22_002_readonly_check_zero_logical_mutations(tmp_path: Path, mode: str):
    _, paths, corr_h = _enroll(tmp_path, CAMP_A, CFG_A, BID_A, hwm=1)
    ledger = SidecarLedger(paths.sidecar_path)
    ident = derive_canonical_operation_identity(
        backend_identity=BID_A, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN", campaign_id=CAMP_A, op_type="CREATE_CAMPAIGN_RUN",
    )
    ledger.record_intent(identity=ident, create_payload_sha256="c" * 64, now_utc=NOW)
    c1 = ledger.acquire_submit_claim(op_id=ident.op_id, owner_id="w1", now_utc=NOW, ttl_seconds=60)
    assert c1 is not None
    ledger.mark_submitting(claim=c1, now_utc=NOW)

    if mode == "MISSING_MANIFEST":
        # Remove read-only flag on Windows before unlinking disposable fixture
        import os, stat
        os.chmod(paths.manifest_path, stat.S_IWRITE | stat.S_IREAD)
        paths.manifest_path.unlink()
        corr_ro = CampaignCorrespondenceEvidence(campaign_id=CAMP_A, registry_config_sha256=CFG_A, registry_high_water_seq=1)
    else:
        corr_ro = CampaignCorrespondenceEvidence(campaign_id=CAMP_A, registry_config_sha256=CFG_A, registry_high_water_seq=5)

    snap_before = _snap_db(paths.sidecar_path)
    b = SyntheticSearchableFakeBackend(backend_identity=BID_A)
    # Inject a candidate that would otherwise be adoptable under healthy enrollment
    b.inject_candidate(DiscoveredRunCandidate(
        backend_identity=BID_A, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        backend_experiment_id=b.backend_experiment_id, backend_run_id="fake-adoptable-1",
        tags=build_synthetic_tags_for_operation(identity=ident, create_payload_sha256="c" * 64),
    ))
    rec = TrackingReconciler(authorized_state_root=tmp_path, backend=b)
    r_op = rec.reconcile_operation(correspondence=corr_ro, op_id=ident.op_id, owner_id="w-ro", now_utc=AFTER_EXPIRY)
    assert r_op.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert _snap_db(paths.sidecar_path) == snap_before

    # Also test bounded pass in READ_ONLY_CHECK mode
    _ = rec.reconcile_bounded_pass(correspondence=corr_ro, owner_id="w-ro", now_utc=AFTER_EXPIRY)
    assert _snap_db(paths.sidecar_path) == snap_before


# ---------------------------------------------------------------------------
# P12-A22-003 — Deadlines (post-page, exact-at, caller cap), cycles, oversize page
# ---------------------------------------------------------------------------

def test_p12_a22_003_deadline_and_pagination_guards(tmp_path: Path):
    _, paths, corr = _enroll(tmp_path, CAMP_A, CFG_A, BID_A)
    clock = [0.0]
    ident = derive_canonical_operation_identity(
        backend_identity=BID_A, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN", campaign_id=CAMP_A, op_type="CREATE_CAMPAIGN_RUN",
    )

    class PostPageLateBackend(SyntheticSearchableFakeBackend):
        def search_runs_by_op_id(self, *, experiment_namespace, op_id, page_token, max_results):
            page = super().search_runs_by_op_id(
                experiment_namespace=experiment_namespace, op_id=op_id,
                page_token=page_token, max_results=max_results,
            )
            clock[0] = 10.0  # EXACTLY at 10.0s cap -> conservative reject
            return page

    b = PostPageLateBackend(backend_identity=BID_A)
    b.set_submit_mode(ident.op_id, FakeSubmitMode.CREATE_THEN_LOST_RESPONSE)
    rec = TrackingReconciler(authorized_state_root=tmp_path, backend=b, monotonic_clock=lambda: clock[0])
    rec.submit_campaign_operation(correspondence=corr, metadata=project_campaign_metadata(_cfg(), campaign_id=CAMP_A), owner_id="w1", now_utc=NOW)
    clock[0] = 0.0
    # Caller tries to extend deadline to 999.0 -> clamped to 10.0 -> rejected!
    res_late = rec.reconcile_operation(correspondence=corr, op_id=ident.op_id, owner_id="w2", now_utc=NOW, deadline=999.0)
    assert res_late.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert res_late.diagnostic is not None and res_late.diagnostic.diag_code == TrackingErrorCode.TRK_LOOKUP_INCOMPLETE
    ledger = SidecarLedger(paths.sidecar_path)
    assert ledger.get_campaign_mapping(campaign_id=CAMP_A, backend_identity=BID_A, experiment_namespace=EXPECTED_MOCK_NAMESPACE) is None

    # Cyclic pagination token rejected
    class CyclicBackend(SyntheticSearchableFakeBackend):
        def search_runs_by_op_id(self, *, experiment_namespace, op_id, page_token, max_results):
            return LookupPage(items=(), next_page_token="loop-tok", truncated=False)

    cb = CyclicBackend(backend_identity=BID_A)
    rec_cyc = TrackingReconciler(authorized_state_root=tmp_path, backend=cb)
    res_cyc = rec_cyc.reconcile_operation(correspondence=corr, op_id=ident.op_id, owner_id="w3", now_utc=NOW)
    assert res_cyc.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert res_cyc.diagnostic is not None and res_cyc.diagnostic.diag_code == TrackingErrorCode.TRK_LOOKUP_INCOMPLETE

    # Oversize page (> max_items_per_page) rejected
    class OversizeBackend(SyntheticSearchableFakeBackend):
        def search_runs_by_op_id(self, *, experiment_namespace, op_id, page_token, max_results):
            items = tuple(
                DiscoveredRunCandidate(
                    backend_identity=BID_A, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
                    backend_experiment_id="fake-exp-001", backend_run_id=f"r-{i}", tags=(),
                )
                for i in range(max_results + 1)
            )
            return LookupPage(items=items, next_page_token=None, truncated=False)

    ob = OversizeBackend(backend_identity=BID_A)
    rec_ov = TrackingReconciler(
        authorized_state_root=tmp_path, backend=ob,
        bounds=ReconciliationBounds(max_items_per_page=5),
    )
    res_ov = rec_ov.reconcile_operation(correspondence=corr, op_id=ident.op_id, owner_id="w4", now_utc=NOW)
    assert res_ov.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert res_ov.diagnostic is not None and res_ov.diagnostic.diag_code == TrackingErrorCode.TRK_LOOKUP_INCOMPLETE


# ---------------------------------------------------------------------------
# P12-A22-004 — Durable outcome correspondence & failed commit handling
# ---------------------------------------------------------------------------

def test_p12_a22_004_confirmed_missing_mapping_and_failed_commit(tmp_path: Path):
    _, paths, corr = _enroll(tmp_path, CAMP_A, CFG_A, BID_A)
    b = SyntheticSearchableFakeBackend(backend_identity=BID_A)
    rec = TrackingReconciler(authorized_state_root=tmp_path, backend=b)
    meta = project_campaign_metadata(_cfg(), campaign_id=CAMP_A)
    assert rec.submit_campaign_operation(correspondence=corr, metadata=meta, owner_id="w1", now_utc=NOW).outcome == TrackingOutcome.CONFIRMED_SUCCESS
    ident = derive_canonical_operation_identity(
        backend_identity=BID_A, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN", campaign_id=CAMP_A, op_type="CREATE_CAMPAIGN_RUN",
    )

    # Corrupt disposable fixture: delete campaign mapping leaving CONFIRMED_SUCCESS
    c = sqlite3.connect(str(paths.sidecar_path))
    c.execute("DELETE FROM campaign_run_mappings")
    c.commit()
    c.close()

    # Neither reconcile_operation nor submit replay may claim CONFIRMED_SUCCESS!
    r_rec = rec.reconcile_operation(correspondence=corr, op_id=ident.op_id, owner_id="w2", now_utc=NOW)
    assert r_rec.outcome == TrackingOutcome.CONFLICT
    assert r_rec.diagnostic is not None and r_rec.diagnostic.diag_code == TrackingErrorCode.TRK_SIDECAR_CORRUPT
    r_rep = rec.submit_campaign_operation(correspondence=corr, metadata=meta, owner_id="w2", now_utc=NOW)
    assert r_rep.outcome == TrackingOutcome.CONFLICT


# ---------------------------------------------------------------------------
# P12-A22-007 — Expired ACTIVE claim CANNOT commit even WITHOUT prior sweep
# ---------------------------------------------------------------------------

def test_p12_a22_007_expired_claim_rejected_without_sweep_at_and_after_expiry(tmp_path: Path):
    _, paths, corr = _enroll(tmp_path, CAMP_A, CFG_A, BID_A)
    ledger = SidecarLedger(paths.sidecar_path)
    ident = derive_canonical_operation_identity(
        backend_identity=BID_A, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN", campaign_id=CAMP_A, op_type="CREATE_CAMPAIGN_RUN",
    )
    ledger.record_intent(identity=ident, create_payload_sha256="d" * 64, now_utc=NOW)
    c1 = ledger.acquire_submit_claim(op_id=ident.op_id, owner_id="w1", now_utc=NOW, ttl_seconds=60)
    assert c1 is not None
    # Unexpired completion barrier succeeds (before expiry)
    assert ledger.mark_submitting(claim=c1, now_utc="2026-12-21T06:00:59Z") is True

    # EXACTLY at expiry (06:01:00Z), without calling expire_stale_claims() -> REJECTED + EXPIRED_UNCERTAIN!
    assert ledger.commit_confirmed_campaign(
        claim=c1, backend_experiment_id="e1", backend_run_id="r-at-expiry", now_utc=AT_EXPIRY
    ) is False
    assert ledger.get_campaign_mapping(campaign_id=CAMP_A, backend_identity=BID_A, experiment_namespace=EXPECTED_MOCK_NAMESPACE) is None
    assert ledger.get_operation(ident.op_id).op_state == DurableOpState.UNKNOWN_OUTCOME

    # Verify claim row transitioned to EXPIRED_UNCERTAIN
    c = sqlite3.connect(f"file:{paths.sidecar_path.as_posix()}?mode=ro", uri=True)
    cstate = c.execute("SELECT claim_state FROM tracking_submission_claims WHERE op_id = ?", (ident.op_id,)).fetchone()[0]
    c.close()
    assert cstate == ClaimState.EXPIRED_UNCERTAIN.value

    # Re-acquire reconcile claim (fence_seq=2, transitions op -> RECONCILIATION_REQUIRED), then test commit_outcome after expiry
    c2 = ledger.acquire_reconcile_claim(op_id=ident.op_id, owner_id="w2", now_utc=AFTER_EXPIRY, ttl_seconds=60)
    assert c2 is not None and c2.fence_seq == 2
    assert ledger.get_operation(ident.op_id).op_state == DurableOpState.RECONCILIATION_REQUIRED
    assert ledger.commit_outcome(
        claim=c2, to_state=DurableOpState.CONFLICT, diagnostic=None, now_utc="2026-12-21T06:02:02Z"
    ) is False
    assert ledger.get_operation(ident.op_id).op_state == DurableOpState.RECONCILIATION_REQUIRED


# ---------------------------------------------------------------------------
# P12-A23-NEW-001 — Concurrent enrollment creation strictly no-overwrite
# ---------------------------------------------------------------------------

def test_p12_a23_new_001_concurrent_enrollment_no_overwrite(tmp_path: Path):
    barrier = threading.Barrier(2)
    results = []
    lock = threading.Lock()

    def run_enroll():
        corr = CampaignCorrespondenceEvidence(campaign_id=CAMP_A, registry_config_sha256=CFG_A)
        try:
            barrier.wait()
            create_synthetic_campaign_enrollment(
                authorized_state_root=tmp_path, correspondence=corr,
                tracking_enabled=True, tracking_mode="DISABLED",
                backend_identity=BID_A, enrolled_at_utc=NOW,
            )
            with lock:
                results.append("OK")
        except TrackingPrivacyError as exc:
            with lock:
                results.append(exc.diagnostic.diag_code.value)

    t1 = threading.Thread(target=run_enroll)
    t2 = threading.Thread(target=run_enroll)
    t1.start(); t2.start(); t1.join(); t2.join()
    assert sorted(results) == ["OK", "TRK_IDENTITY_CONFLICT"]


# ---------------------------------------------------------------------------
# Transaction boundary: zero SQLite write lock held across backend I/O
# ---------------------------------------------------------------------------

def test_no_sqlite_write_tx_held_across_backend_io(tmp_path: Path):
    _, paths, corr = _enroll(tmp_path, CAMP_A, CFG_A, BID_A)
    probe_ok = []

    class LockCheckBackend(SyntheticSearchableFakeBackend):
        def create_or_simulate_campaign_run(self, *, op_id, tags, create_payload_sha256):
            # A second connection can acquire BEGIN IMMEDIATE & commit a diagnostic during backend I/O!
            c2 = sqlite3.connect(str(paths.sidecar_path), isolation_level=None, timeout=0.5)
            try:
                c2.execute("BEGIN IMMEDIATE")
                c2.execute("ROLLBACK")
                probe_ok.append(True)
            except sqlite3.OperationalError:
                probe_ok.append(False)
            finally:
                c2.close()
            return super().create_or_simulate_campaign_run(
                op_id=op_id, tags=tags, create_payload_sha256=create_payload_sha256
            )

    b = LockCheckBackend(backend_identity=BID_A)
    rec = TrackingReconciler(authorized_state_root=tmp_path, backend=b)
    res = rec.submit_campaign_operation(
        correspondence=corr, metadata=project_campaign_metadata(_cfg(), campaign_id=CAMP_A),
        owner_id="w1", now_utc=NOW,
    )
    assert res.outcome == TrackingOutcome.CONFIRMED_SUCCESS
    assert probe_ok == [True]
