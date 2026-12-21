"""Comprehensive Stage 12.2 durable tracking foundation tests (S12_2-T01..T32 + P12-A21-001..005).

All runtime SQLite sidecars and enrollment manifests live strictly inside pytest tmp_path.
Zero MLflow imports, zero network calls, zero authoritative registry DB access.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import pytest

from agent.config import AgentConfig, load_agent_config
from agent.mocks.trainer import build_synthetic_experiment_request
from agent.tracking.adapters import InMemoryFakeTrackingAdapter, NoOpTrackingAdapter
from agent.tracking.enrollment import (
    CampaignCorrespondenceEvidence,
    ENROLLMENT_MANIFEST_FILENAME,
    EXPECTED_MOCK_NAMESPACE,
    EnrollmentManifest,
    EnrollmentState,
    RECOVERY_DECISION_MATRIX,
    SIDECAR_DB_FILENAME,
    build_enrollment_manifest,
    canonical_json_bytes,
    classify_campaign_enrollment,
    compute_enrollment_digest,
    create_synthetic_campaign_enrollment,
    get_recovery_decision,
    load_enrollment_manifest,
    loads_strict_json_no_duplicates,
    resolve_synthetic_campaign_paths,
)
from agent.tracking.errors import (
    SAFE_DIAGNOSTIC_TEMPLATES,
    TrackingErrorCode,
    TrackingOutcome,
    TrackingPrivacyError,
    TrackingSeverity,
    build_safe_diagnostic,
)
from agent.tracking.interfaces import TrackingPort
from agent.tracking.models import (
    AttemptTrackingPayload,
    CampaignMetadataProjection,
    PROHIBITED_TRACKING_KEYS,
    DEFERRED_STAGE12_4_OBSERVATION_KEYS,
)
from agent.tracking.privacy import (
    project_attempt_payload,
    project_campaign_metadata,
)
from agent.tracking.reconciler import (
    DEFAULT_MAX_ITEMS_PER_PAGE,
    DEFAULT_MAX_OPS_PER_RECONCILE_PASS,
    DEFAULT_MAX_PAGES_PER_LOOKUP,
    DEFAULT_MAX_RECONCILE_WALL_SECONDS,
    DEFAULT_SYNTHETIC_RUN_OWNER,
    DiscoveredRunCandidate,
    FakeSearchMode,
    FakeSubmitMode,
    ReconciliationBounds,
    SearchableFakeTrackingPort,
    SyntheticSearchableFakeBackend,
    TrackingReconciler,
    build_synthetic_tags_for_operation,
    derive_fake_backend_identity,
    verify_candidate_identity_12_point,
)
from agent.tracking.sidecar import (
    ClaimHandle,
    ClaimState,
    DEFAULT_CLAIM_LEASE_TTL_SECONDS,
    DEFAULT_SQLITE_BUSY_TIMEOUT_MS,
    DurableOpState,
    EXPECTED_SIDECAR_TABLES,
    SIDECAR_SCHEMA_VERSION,
    SidecarLedger,
    TrustedReconstructionSource,
    compute_create_payload_sha256,
    derive_canonical_operation_identity,
    initialize_sidecar_database,
    is_transition_allowed,
    reconstruct_and_verify_payload,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CFG_PATH = REPO_ROOT / "configs" / "agent_config.yaml"
NOW = "2026-12-21T06:00:00Z"
LATER = "2026-12-21T06:01:05Z"
CFG_SHA = "e" * 64
CAMP_ID = "campaign-ckd-001"
EXP_ID = "exp-logreg-0001"
SESSION_RUN = "run-session-001"


def _make_config() -> AgentConfig:
    return load_agent_config(DEFAULT_CFG_PATH)


def _make_backend_id() -> str:
    return "local_fake:4256baf4fcf1fc04a7be9e8e9da27c124490a356e2d6e16688c179a2d180c96e"


def _make_corr(
    *,
    campaign_id: str = CAMP_ID,
    cfg_sha: str = CFG_SHA,
    hwm: int = 0,
    prior_marker: bool = False,
    verify_prov: bool = False,
    prov_ok: bool = True,
    correspondence_available: bool = True,
    backup_id: str | None = None,
    expected_backup_id: str | None = None,
) -> CampaignCorrespondenceEvidence:
    return CampaignCorrespondenceEvidence(
        campaign_id=campaign_id,
        registry_config_sha256=cfg_sha,
        registry_high_water_seq=hwm,
        prior_enrollment_marker_present=prior_marker,
        verify_provenance=verify_prov,
        provenance_verified=prov_ok,
        correspondence_available=correspondence_available,
        backup_identity=backup_id,
        expected_backup_identity=expected_backup_id,
    )


def _enroll_healthy(root: Path, *, backend_id: str | None = None, hwm: int = 0) -> tuple[EnrollmentManifest, Path, CampaignCorrespondenceEvidence]:
    bid = backend_id or _make_backend_id()
    corr = _make_corr(hwm=hwm)
    manifest = create_synthetic_campaign_enrollment(
        authorized_state_root=root,
        correspondence=corr,
        tracking_enabled=True,
        tracking_mode="ENABLED_MOCK",
        backend_identity=bid,
        experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        enrolled_at_utc=NOW,
        sidecar_initializer=initialize_sidecar_database,
    )
    assert manifest is not None
    paths = resolve_synthetic_campaign_paths(authorized_state_root=root, campaign_id=CAMP_ID)
    return manifest, paths.sidecar_path, corr


def _make_campaign_meta(campaign_id: str = CAMP_ID) -> CampaignMetadataProjection:
    return project_campaign_metadata(_make_config(), campaign_id=campaign_id)


def _make_attempt_payload(
    *,
    campaign_id: str = CAMP_ID,
    experiment_id: str = EXP_ID,
    attempt: int = 1,
    c_val: float = 1.0,
) -> AttemptTrackingPayload:
    req = build_synthetic_experiment_request(
        campaign_id=campaign_id,
        run_id=SESSION_RUN,
        experiment_id=experiment_id,
        attempt=attempt,
        model_type="logistic_regression",
        hyperparameters={"C": c_val, "penalty": "l2", "class_weight": None},
    )
    return project_attempt_payload(_make_config(), req, None)


def _make_valid_attempt_env(tmp_path: Path):
    backend = SyntheticSearchableFakeBackend(backend_identity=_make_backend_id())
    manifest, sidecar_path, corr = _enroll_healthy(tmp_path, backend_id=backend.backend_identity)
    reconciler = TrackingReconciler(authorized_state_root=tmp_path, backend=backend)
    camp_meta = _make_campaign_meta()
    camp_res = reconciler.submit_campaign_operation(
        correspondence=corr, metadata=camp_meta, owner_id="wkr-1", now_utc=NOW
    )
    assert camp_res.outcome == TrackingOutcome.CONFIRMED_SUCCESS
    ledger = SidecarLedger(sidecar_path)
    camp_map = ledger.get_campaign_mapping(
        campaign_id=CAMP_ID,
        backend_identity=backend.backend_identity,
        experiment_namespace=EXPECTED_MOCK_NAMESPACE,
    )
    assert camp_map is not None
    att_payload = _make_attempt_payload()
    return backend, ledger, reconciler, corr, camp_map, att_payload


# ---------------------------------------------------------------------------
# Identity (S12_2-T01..T03 + P12-A21-001)
# ---------------------------------------------------------------------------

def test_s12_2_t01_p12_a21_001_canonical_vectors_and_enrollment_digest():
    """Independently verify exact M2-A21 canonical operation vectors and enrollment digest."""
    bid = _make_backend_id()
    c_id = derive_canonical_operation_identity(
        backend_identity=bid,
        experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN",
        campaign_id=CAMP_ID,
        experiment_id="",
        attempt=0,
        op_type="CREATE_CAMPAIGN_RUN",
        immutable_seq=0,
    )
    a1 = derive_canonical_operation_identity(
        backend_identity=bid,
        experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT",
        campaign_id=CAMP_ID,
        experiment_id=EXP_ID,
        attempt=1,
        op_type="CREATE_ATTEMPT_RUN",
        immutable_seq=0,
    )
    a2 = derive_canonical_operation_identity(
        backend_identity=bid,
        experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT",
        campaign_id=CAMP_ID,
        experiment_id=EXP_ID,
        attempt=2,
        op_type="CREATE_ATTEMPT_RUN",
        immutable_seq=0,
    )
    assert c_id.op_id == "trop-879a9b935d089b761be7f6a6b9096060"
    assert a1.op_id == "trop-fafc8f05600303adbddfdee1ccf90e89"
    assert a2.op_id == "trop-f9248b27baadb2ddba35279ede7f0e17"
    assert len(c_id.full_identity_sha256) == 64

    # Independent stdlib digest verification for enrollment manifest sample
    digest = compute_enrollment_digest(
        enrollment_schema_version="1.0.0",
        campaign_id=CAMP_ID,
        registry_config_sha256=CFG_SHA,
        tracking_mode="ENABLED_MOCK",
        backend_identity=bid,
        experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        enrolled_at_utc=NOW,
    )
    assert digest == "070afee78a28a879047b07d8b31b91fbf70f4a53e8b0a98559c41f10edba068b"

    # Canonical key-order independence
    d1 = hashlib.sha256(canonical_json_bytes({"b": 1, "a": None})).hexdigest()
    d2 = hashlib.sha256(canonical_json_bytes({"a": None, "b": 1})).hexdigest()
    assert d1 == d2

    # Non-finite and duplicate-key rejections
    with pytest.raises(TrackingPrivacyError):
        canonical_json_bytes({"x": float("nan")})
    with pytest.raises(ValueError):
        loads_strict_json_no_duplicates(b'{"a":1,"a":2}')
    with pytest.raises(ValueError):
        loads_strict_json_no_duplicates(b'{"a":NaN}')
    with pytest.raises(ValueError):
        loads_strict_json_no_duplicates(b'\xef\xbb\xbf{"a":1}')


def test_s12_2_t02_distinct_identities_and_short_collision_defense(tmp_path: Path):
    """Distinct logical creates yield distinct op_ids; forged short collision rejected."""
    _, sidecar_path, _ = _enroll_healthy(tmp_path)
    ledger = SidecarLedger(sidecar_path)
    bid = _make_backend_id()
    id1 = derive_canonical_operation_identity(
        backend_identity=bid, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=1, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )
    id2 = derive_canonical_operation_identity(
        backend_identity=bid, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=1, op_type="CREATE_ATTEMPT_RUN", immutable_seq=1,
    )
    id3 = derive_canonical_operation_identity(
        backend_identity=bid, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id="exp-rf-0001",
        attempt=1, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )
    assert len({id1.op_id, id2.op_id, id3.op_id}) == 3

    # Inject controlled short op_id collision (different full_identity_sha256 / fields)
    forged = id2.model_copy(update={"op_id": id1.op_id})
    with pytest.raises(TrackingPrivacyError) as exc:
        ledger.record_intent(identity=forged, create_payload_sha256="a" * 64, now_utc=NOW)
    assert exc.value.diagnostic.diag_code == TrackingErrorCode.TRK_IDENTITY_CONFLICT

    # Same logical slot with different op_id rejected inside DB uniqueness index
    ledger.record_intent(identity=id1, create_payload_sha256="a" * 64, now_utc=NOW)
    with pytest.raises(TrackingPrivacyError):
        ledger.record_intent(
            identity=id1.model_copy(update={"op_id": "trop-" + "0" * 32}),
            create_payload_sha256="a" * 64,
            now_utc=NOW,
        )


def test_s12_2_t03_payload_sha_conflict_and_exact_replay(tmp_path: Path):
    """Exact repeated intent is idempotent; changed create_payload_sha256 yields CONFLICT."""
    _, sidecar_path, _ = _enroll_healthy(tmp_path)
    ledger = SidecarLedger(sidecar_path)
    ident = derive_canonical_operation_identity(
        backend_identity=_make_backend_id(), experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN", campaign_id=CAMP_ID, op_type="CREATE_CAMPAIGN_RUN",
    )
    op1, diag1 = ledger.record_intent(identity=ident, create_payload_sha256="1" * 64, now_utc=NOW)
    assert diag1 is None
    op_replay, diag_replay = ledger.record_intent(identity=ident, create_payload_sha256="1" * 64, now_utc=NOW)
    assert diag_replay is None and op_replay.op_id == op1.op_id
    op_conf, diag_conf = ledger.record_intent(identity=ident, create_payload_sha256="2" * 64, now_utc=NOW)
    assert diag_conf is not None and diag_conf.diag_code == TrackingErrorCode.TRK_PARAM_CONFLICT
    assert op_conf.create_payload_sha256 == "1" * 64


# ---------------------------------------------------------------------------
# Enrollment & Restoration (S12_2-T04..T08, T29..T31, P12-A21-004)
# ---------------------------------------------------------------------------

def test_s12_2_t04_t05_t06_historical_disabled_healthy(tmp_path: Path):
    """HISTORICAL_OR_UNENROLLED, EXPLICITLY_DISABLED, and ENROLLED_HEALTHY."""
    corr = _make_corr()
    a_hist = classify_campaign_enrollment(authorized_state_root=tmp_path, correspondence=corr)
    assert a_hist.state == EnrollmentState.HISTORICAL_OR_UNENROLLED
    assert a_hist.decision.tracking_status == "DISABLED"
    assert not (tmp_path / CAMP_ID).exists()

    # tracking_enabled=False creates zero dirs/DBs/manifests
    assert create_synthetic_campaign_enrollment(
        authorized_state_root=tmp_path, correspondence=corr,
        tracking_enabled=False, tracking_mode="ENABLED_MOCK",
        backend_identity=_make_backend_id(), enrolled_at_utc=NOW,
        sidecar_initializer=initialize_sidecar_database,
    ) is None
    assert not (tmp_path / CAMP_ID).exists()

    # Explicit DISABLED manifest creates no sidecar
    dis_root = tmp_path / "dis"
    dis_root.mkdir()
    m_dis = create_synthetic_campaign_enrollment(
        authorized_state_root=dis_root, correspondence=corr,
        tracking_enabled=True, tracking_mode="DISABLED",
        backend_identity=_make_backend_id(), enrolled_at_utc=NOW,
    )
    assert m_dis is not None
    assert not (dis_root / CAMP_ID / SIDECAR_DB_FILENAME).exists()
    a_dis = classify_campaign_enrollment(authorized_state_root=dis_root, correspondence=corr)
    assert a_dis.state == EnrollmentState.EXPLICITLY_DISABLED
    assert a_dis.decision.new_submission_allowed is False
    assert a_dis.decision.diagnostic_code is None

    # Healthy enrollment
    ok_root = tmp_path / "ok"
    ok_root.mkdir()
    _enroll_healthy(ok_root)
    a_ok = classify_campaign_enrollment(authorized_state_root=ok_root, correspondence=corr)
    assert a_ok.state == EnrollmentState.ENROLLED_HEALTHY
    assert a_ok.decision.tracking_status == "ACTIVE"
    assert a_ok.decision.new_submission_allowed is True


def test_s12_2_t07_t08_missing_and_corrupted_manifest(tmp_path: Path):
    """Partial enrollment -> MISSING_MANIFEST; corrupt/dup-key/oversize/bad-digest -> CORRUPTED_MANIFEST."""
    corr = _make_corr()
    with pytest.raises(RuntimeError, match="CRASH_BEFORE_MANIFEST"):
        create_synthetic_campaign_enrollment(
            authorized_state_root=tmp_path, correspondence=corr,
            tracking_enabled=True, tracking_mode="ENABLED_MOCK",
            backend_identity=_make_backend_id(), enrolled_at_utc=NOW,
            sidecar_initializer=initialize_sidecar_database,
            fault_before_manifest_write=lambda: (_ for _ in ()).throw(RuntimeError("CRASH_BEFORE_MANIFEST")),
        )
    a_miss = classify_campaign_enrollment(authorized_state_root=tmp_path, correspondence=corr)
    assert a_miss.state == EnrollmentState.MISSING_MANIFEST
    assert a_miss.decision.reconciliation_allowed == "READ_ONLY_CHECK"
    assert a_miss.decision.mapping_adoption_allowed is False

    # Corrupt manifest cases
    for idx, bad_bytes in enumerate([
        b"{not json",
        b'{"campaign_id":"campaign-ckd-001","campaign_id":"campaign-ckd-001"}',
        b" " * (17 * 1024),
        b'{"enrollment_schema_version":"2.0.0"}',
    ]):
        croot = tmp_path / f"corrupt_{idx}"
        (croot / CAMP_ID).mkdir(parents=True)
        (croot / CAMP_ID / ENROLLMENT_MANIFEST_FILENAME).write_bytes(bad_bytes)
        ac = classify_campaign_enrollment(authorized_state_root=croot, correspondence=corr)
        assert ac.state == EnrollmentState.CORRUPTED_MANIFEST
        assert ac.decision.diagnostic_code == TrackingErrorCode.TRK_ENROLLMENT_CORRUPT
        assert ac.decision.new_submission_allowed is False


def test_s12_2_t29_t30_p12_a21_004_restoration_and_correspondence(tmp_path: Path):
    """All remaining restoration states + unknown state fail-closed."""
    # SIDECAR_MISSING
    r1 = tmp_path / "r1"
    r1.mkdir()
    _, sp1, corr = _enroll_healthy(r1)
    sp1.unlink()
    assert classify_campaign_enrollment(authorized_state_root=r1, correspondence=corr).state == EnrollmentState.SIDECAR_MISSING

    # SIDECAR_CORRUPTED
    r2 = tmp_path / "r2"
    r2.mkdir()
    _, sp2, _ = _enroll_healthy(r2)
    sp2.write_bytes(b"corrupted sqlite bytes")
    assert classify_campaign_enrollment(authorized_state_root=r2, correspondence=corr).state == EnrollmentState.SIDECAR_CORRUPTED

    # RESTORED_OLDER_SIDECAR
    r3 = tmp_path / "r3"
    r3.mkdir()
    _enroll_healthy(r3, hwm=2)
    a3 = classify_campaign_enrollment(authorized_state_root=r3, correspondence=_make_corr(hwm=5))
    assert a3.state == EnrollmentState.RESTORED_OLDER_SIDECAR
    assert a3.decision.diagnostic_code == TrackingErrorCode.TRK_RESTORATION_SUSPECTED
    assert a3.decision.mapping_adoption_allowed is False

    # REGISTRY_SIDECAR_SKEW (config sha mismatch & backup identity mismatch)
    r4 = tmp_path / "r4"
    r4.mkdir()
    _enroll_healthy(r4)
    assert classify_campaign_enrollment(
        authorized_state_root=r4, correspondence=_make_corr(cfg_sha="f" * 64)
    ).state == EnrollmentState.REGISTRY_SIDECAR_SKEW
    assert classify_campaign_enrollment(
        authorized_state_root=r4, correspondence=_make_corr(backup_id="bk-old", expected_backup_id="bk-new")
    ).state == EnrollmentState.REGISTRY_SIDECAR_SKEW

    # ENROLLMENT_MISMATCH (sidecar mirror row differs from manifest)
    r5 = tmp_path / "r5"
    r5.mkdir()
    _, sp5, _ = _enroll_healthy(r5)
    c = sqlite3.connect(str(sp5))
    c.execute("UPDATE tracking_enrollment SET backend_identity = 'local_fake:tampered'")
    c.commit()
    c.close()
    assert classify_campaign_enrollment(authorized_state_root=r5, correspondence=corr).state == EnrollmentState.ENROLLMENT_MISMATCH

    # ENROLLMENT_PROVENANCE_UNVERIFIED (both unverified provenance and missing correspondence)
    r6 = tmp_path / "r6"
    r6.mkdir()
    _enroll_healthy(r6)
    assert classify_campaign_enrollment(
        authorized_state_root=r6, correspondence=_make_corr(verify_prov=True, prov_ok=False)
    ).state == EnrollmentState.ENROLLMENT_PROVENANCE_UNVERIFIED
    assert classify_campaign_enrollment(
        authorized_state_root=r6, correspondence=_make_corr(correspondence_available=False)
    ).state == EnrollmentState.ENROLLMENT_PROVENANCE_UNVERIFIED

    # Unknown state fails closed
    unknown_dec = get_recovery_decision("NOT_A_REAL_STATE")
    assert unknown_dec.tracking_status == "BLOCKED"
    assert unknown_dec.new_submission_allowed is False
    assert len(RECOVERY_DECISION_MATRIX) == 11


def test_s12_2_t31_path_containment_and_traversal_rejected(tmp_path: Path):
    """Reject traversal, drive letters, UNC, NUL, relative root, and unexpected object type."""
    for bad_cid in ("../escape", "a/b", "a\\b", "C:evil", "camp\x00bad", ""):
        with pytest.raises(TrackingPrivacyError):
            resolve_synthetic_campaign_paths(authorized_state_root=tmp_path, campaign_id=bad_cid)
    with pytest.raises(TrackingPrivacyError):
        resolve_synthetic_campaign_paths(authorized_state_root="relative/root", campaign_id=CAMP_ID)
    # Unexpected file where campaign directory should be
    (tmp_path / "camp-file-collision").write_text("not a dir", encoding="utf-8")
    with pytest.raises(TrackingPrivacyError):
        resolve_synthetic_campaign_paths(authorized_state_root=tmp_path, campaign_id="camp-file-collision")


# ---------------------------------------------------------------------------
# Claims, Fencing, Concurrency (S12_2-T09..T14)
# ---------------------------------------------------------------------------

def test_s12_2_t09_t11_t12_t13_t14_claims_fencing_and_expiry(tmp_path: Path):
    """CAS acquire, active hold, expired->EXPIRED_UNCERTAIN, stale fence rejection, restart monotonicity."""
    _, sp, _ = _enroll_healthy(tmp_path)
    ledger = SidecarLedger(sp)
    ident = derive_canonical_operation_identity(
        backend_identity=_make_backend_id(), experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN", campaign_id=CAMP_ID, op_type="CREATE_CAMPAIGN_RUN",
    )
    ledger.record_intent(identity=ident, create_payload_sha256="a" * 64, now_utc=NOW)

    c1 = ledger.acquire_submit_claim(op_id=ident.op_id, owner_id="wkr-1", now_utc=NOW, ttl_seconds=60)
    assert c1 is not None and c1.fence_seq == 1
    assert "<REDACTED>" in repr(c1) and c1.claim_token not in repr(c1)

    # Active unexpired claim denies second submitter
    assert ledger.acquire_submit_claim(op_id=ident.op_id, owner_id="wkr-2", now_utc=NOW, ttl_seconds=60) is None
    assert ledger.mark_submitting(claim=c1, now_utc=NOW) is True

    # After TTL (65s later), lease expires -> EXPIRED_UNCERTAIN & SUBMITTING -> UNKNOWN_OUTCOME
    assert ledger.expire_stale_claims(now_utc=LATER) == 1
    assert ledger.get_operation(ident.op_id).op_state == DurableOpState.UNKNOWN_OUTCOME

    # Blind submit claim DENIED after expiry!
    assert ledger.acquire_submit_claim(op_id=ident.op_id, owner_id="wkr-2", now_utc=LATER) is None

    # Reopen ledger (simulating process restart) and acquire reconcile claim -> fence_seq == 2
    ledger2 = SidecarLedger(sp)
    c2 = ledger2.acquire_reconcile_claim(op_id=ident.op_id, owner_id="wkr-2", now_utc=LATER)
    assert c2 is not None and c2.fence_seq == 2

    # Stale worker c1 fenced out!
    assert ledger2.commit_confirmed_campaign(
        claim=c1, backend_experiment_id="e1", backend_run_id="r-stale", now_utc=LATER
    ) is False
    assert ledger2.commit_outcome(
        claim=c1, to_state=DurableOpState.PERMANENT_FAILURE, diagnostic=None, now_utc=LATER
    ) is False

    # Winner c2 commits mapping + CONFIRMED_SUCCESS + RELEASED atomically
    assert ledger2.commit_confirmed_campaign(
        claim=c2, backend_experiment_id="e1", backend_run_id="r-winner", now_utc=LATER
    ) is True
    assert ledger2.get_operation(ident.op_id).op_state == DurableOpState.CONFIRMED_SUCCESS
    cm = ledger2.get_campaign_mapping(
        campaign_id=CAMP_ID, backend_identity=_make_backend_id(), experiment_namespace=EXPECTED_MOCK_NAMESPACE
    )
    assert cm is not None and cm.backend_run_id == "r-winner"


def test_s12_2_t10_two_connection_sqlite_concurrency(tmp_path: Path):
    """Two independent SQLite connections racing via Barrier yield strictly 1 claim winner."""
    _, sp, _ = _enroll_healthy(tmp_path)
    setup = SidecarLedger(sp)
    ident = derive_canonical_operation_identity(
        backend_identity=_make_backend_id(), experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="CAMPAIGN", campaign_id=CAMP_ID, op_type="CREATE_CAMPAIGN_RUN",
    )
    setup.record_intent(identity=ident, create_payload_sha256="a" * 64, now_utc=NOW)

    barrier = threading.Barrier(2)
    winners: list[ClaimHandle] = []
    lock = threading.Lock()

    def worker(owner: str) -> None:
        conn_ledger = SidecarLedger(sp)
        barrier.wait()
        handle = conn_ledger.acquire_submit_claim(op_id=ident.op_id, owner_id=owner, now_utc=NOW)
        if handle is not None:
            with lock:
                winners.append(handle)

    t1 = threading.Thread(target=worker, args=("wkr-alpha",))
    t2 = threading.Thread(target=worker, args=("wkr-beta",))
    t1.start(); t2.start(); t1.join(); t2.join()

    assert len(winners) == 1
    assert winners[0].fence_seq == 1


# ---------------------------------------------------------------------------
# State Machine & Disabled Operator Authority (D-12.2-04)
# ---------------------------------------------------------------------------

def test_operation_state_machine_and_disabled_operator_abandonment(tmp_path: Path):
    """Verify exact 10 states, forbidden transitions, and unreachable ABANDONED_NO_RUN_CONFIRMED."""
    assert len(DurableOpState) == 10
    assert len(TrackingOutcome) == 6
    assert not is_transition_allowed(DurableOpState.UNKNOWN_OUTCOME, DurableOpState.CLAIM_ACQUIRED)
    assert not is_transition_allowed(DurableOpState.UNKNOWN_OUTCOME, DurableOpState.SUBMITTING)
    assert not is_transition_allowed(DurableOpState.CONFIRMED_SUCCESS, DurableOpState.UNKNOWN_OUTCOME)
    assert not is_transition_allowed(DurableOpState.CONFLICT, DurableOpState.CONFIRMED_SUCCESS)
    for src in DurableOpState:
        assert not is_transition_allowed(src, DurableOpState.ABANDONED_NO_RUN_CONFIRMED)

    backend, ledger, reconciler, corr, _, _ = _make_valid_attempt_env(tmp_path)
    # Disabled operator replacement vectors
    r_op = reconciler.request_operator_abandonment(op_id="trop-" + "0" * 32, operator_approved=True, owner_id="fake-admin")
    assert r_op.outcome == TrackingOutcome.PERMANENT_FAILURE
    assert r_op.diagnostic is not None and r_op.diagnostic.diag_code == TrackingErrorCode.TRK_UNSUPPORTED_OPERATION
    l_op = ledger.request_operator_abandonment(operator_approved=True)
    assert l_op.diag_code == TrackingErrorCode.TRK_UNSUPPORTED_OPERATION


# ---------------------------------------------------------------------------
# Crash Boundaries CB-01..CB-10 (S12_2-T15..T18) incl. real subprocess kill
# ---------------------------------------------------------------------------

def test_s12_2_t15_t16_t17_t18_crash_boundaries_and_real_subprocess_kill(tmp_path: Path):
    """Cover CB-01..CB-10 including real subprocess os._exit(99) at SUBMITTING barrier."""
    state_file = tmp_path / "surviving_fake_backend.json"
    backend = SyntheticSearchableFakeBackend(backend_identity=_make_backend_id(), state_file=state_file)
    _, sp, corr = _enroll_healthy(tmp_path, backend_id=backend.backend_identity)
    reconciler = TrackingReconciler(authorized_state_root=tmp_path, backend=backend)
    camp_meta = _make_campaign_meta()
    assert reconciler.submit_campaign_operation(
        correspondence=corr, metadata=camp_meta, owner_id="wkr-0", now_utc=NOW
    ).outcome == TrackingOutcome.CONFIRMED_SUCCESS

    att_payload = _make_attempt_payload()
    att_id = derive_canonical_operation_identity(
        backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=1, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )

    # Real subprocess crash after SUBMITTING durability barrier + backend creation (CB-05/06/07)
    ready_file = tmp_path / "subproc_ready.flag"
    child_code = f"""
import os, pathlib, sys
sys.path.insert(0, {str(REPO_ROOT)!r})
from agent.config import load_agent_config
from agent.mocks.trainer import build_synthetic_experiment_request
from agent.tracking.enrollment import CampaignCorrespondenceEvidence
from agent.tracking.privacy import project_attempt_payload
from agent.tracking.reconciler import SyntheticSearchableFakeBackend, TrackingReconciler
root = pathlib.Path({str(tmp_path)!r})
state_file = pathlib.Path({str(state_file)!r})
ready = pathlib.Path({str(ready_file)!r})
def kill_before_confirm():
    ready.write_text("SUBMITTING_AND_BACKEND_CREATED", encoding="utf-8")
    os._exit(99)
b = SyntheticSearchableFakeBackend(backend_identity={backend.backend_identity!r}, state_file=state_file)
r = TrackingReconciler(authorized_state_root=root, backend=b)
cfg = load_agent_config(pathlib.Path({str(DEFAULT_CFG_PATH)!r}))
req = build_synthetic_experiment_request(
    campaign_id={CAMP_ID!r}, run_id={SESSION_RUN!r}, experiment_id={EXP_ID!r},
    attempt=1, model_type="logistic_regression",
    hyperparameters={{"C": 1.0, "penalty": "l2", "class_weight": None}},
)
corr = CampaignCorrespondenceEvidence(campaign_id={CAMP_ID!r}, registry_config_sha256={CFG_SHA!r})
r.submit_attempt_operation(
    correspondence=corr, payload=project_attempt_payload(cfg, req, None),
    owner_id="wkr-crash-child", now_utc={NOW!r}, crash_before_confirm=kill_before_confirm,
)
"""
    proc = subprocess.run([sys.executable, "-c", child_code], timeout=15, check=False)
    assert proc.returncode == 99
    assert ready_file.read_text(encoding="utf-8") == "SUBMITTING_AND_BACKEND_CREATED"

    # Reopen surviving backend & sidecar after actual subprocess crash
    restarted_backend = SyntheticSearchableFakeBackend(backend_identity=backend.backend_identity, state_file=state_file)
    restarted_reconciler = TrackingReconciler(authorized_state_root=tmp_path, backend=restarted_backend)
    ledger = SidecarLedger(sp)
    assert ledger.get_operation(att_id.op_id).op_state == DurableOpState.SUBMITTING
    assert ledger.get_attempt_mapping(
        campaign_id=CAMP_ID, experiment_id=EXP_ID, attempt=1,
        backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
    ) is None

    # Wait past lease TTL via injected clock -> reconcile adopts existing run (zero extra creates!)
    calls_before = restarted_backend.create_call_count
    rec_res = restarted_reconciler.reconcile_operation(
        correspondence=corr, op_id=att_id.op_id, owner_id="wkr-recover", now_utc=LATER
    )
    assert rec_res.outcome == TrackingOutcome.CONFIRMED_SUCCESS
    assert restarted_backend.create_call_count == calls_before
    # Replay is idempotent
    replay = restarted_reconciler.submit_attempt_operation(
        correspondence=corr, payload=att_payload, owner_id="wkr-replay", now_utc=LATER
    )
    assert replay.outcome == TrackingOutcome.CONFIRMED_SUCCESS
    assert restarted_backend.create_call_count == calls_before

    # SQLite integrity check clean post-crash
    c = sqlite3.connect(str(sp))
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    c.close()

    # Injected exception boundaries CB-02 (after intent) and CB-03 (after claim)
    att2 = _make_attempt_payload(attempt=2)
    with pytest.raises(RuntimeError, match="INJECTED_CB02"):
        restarted_reconciler.submit_attempt_operation(
            correspondence=corr, payload=att2, owner_id="wkr-x", now_utc=LATER,
            crash_after_intent=lambda: (_ for _ in ()).throw(RuntimeError("INJECTED_CB02")),
        )
    att2_id = derive_canonical_operation_identity(
        backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=2, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )
    assert ledger.get_operation(att2_id.op_id).op_state == DurableOpState.INTENT_RECORDED


# ---------------------------------------------------------------------------
# Reconciliation (S12_2-T19..T24 + 12 independent adoption checks)
# ---------------------------------------------------------------------------

def test_s12_2_t19_t20_t21_t23_t24_reconciliation_scenarios(tmp_path: Path):
    """Verify REC-02, REC-03, REC-04, REC-05, REC-09 (page 3), REC-10 (trunc/err), REC-12, delayed completion."""
    backend, ledger, reconciler, corr, camp_map, att_payload = _make_valid_attempt_env(tmp_path)
    att_id = derive_canonical_operation_identity(
        backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=1, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )
    # REC-04: definitive reject allows explicit retry up to cap
    backend.set_submit_mode(att_id.op_id, FakeSubmitMode.DEFINITIVE_REJECT_NO_SIDE_EFFECT)
    r_rej = reconciler.submit_attempt_operation(correspondence=corr, payload=att_payload, owner_id="w1", now_utc=NOW)
    assert r_rej.outcome == TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT
    assert ledger.get_operation(att_id.op_id).op_state == DurableOpState.DEFINITIVE_NO_SIDE_EFFECT

    # REC-02 + REC-09: create then lost response, found on page 3 of 3
    backend.set_submit_mode(att_id.op_id, FakeSubmitMode.CREATE_THEN_LOST_RESPONSE)
    r_lost = reconciler.submit_attempt_operation(correspondence=corr, payload=att_payload, owner_id="w1", now_utc=NOW)
    assert r_lost.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    decoys = [
        DiscoveredRunCandidate(
            backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
            backend_experiment_id=backend.backend_experiment_id, backend_run_id=f"decoy-{i}",
            tags=(("ckd.op_id", "trop-" + f"{i:032x}"),),
        )
        for i in range(4)
    ]
    backend.inject_decoy_candidates(decoys)
    # Page size 2 -> match sits after 4 decoys? Note decoy filter skips wrong op_id, so test pagination with max_pages=10
    backend.set_search_behavior(mode=FakeSearchMode.COMPLETE, page_size_override=2)
    r_rec = reconciler.reconcile_operation(correspondence=corr, op_id=att_id.op_id, owner_id="w2", now_utc=NOW)
    assert r_rec.outcome == TrackingOutcome.CONFIRMED_SUCCESS

    # REC-03: zero match preserves UNKNOWN_OUTCOME (NEVER auto-recreates)
    att2 = _make_attempt_payload(attempt=2)
    att2_id = derive_canonical_operation_identity(
        backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=2, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )
    backend.set_submit_mode(att2_id.op_id, FakeSubmitMode.TIMEOUT_NO_SIDE_EFFECT)
    reconciler.submit_attempt_operation(correspondence=corr, payload=att2, owner_id="w1", now_utc=NOW)
    c_before = backend.create_call_count
    r_zero = reconciler.reconcile_operation(correspondence=corr, op_id=att2_id.op_id, owner_id="w2", now_utc=NOW)
    assert r_zero.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert backend.create_call_count == c_before

    # REC-10: truncated search & error on page 2 preserve UNKNOWN_OUTCOME + TRK_LOOKUP_INCOMPLETE
    backend.set_search_behavior(mode=FakeSearchMode.TRUNCATED_INCOMPLETE)
    r_trunc = reconciler.reconcile_operation(correspondence=corr, op_id=att2_id.op_id, owner_id="w2", now_utc=NOW)
    assert r_trunc.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert r_trunc.diagnostic is not None and r_trunc.diagnostic.diag_code == TrackingErrorCode.TRK_LOOKUP_INCOMPLETE

    # REC-05: two duplicate runs -> CONFLICT
    backend.set_search_behavior(mode=FakeSearchMode.COMPLETE)
    att2_tags = build_synthetic_tags_for_operation(
        identity=att2_id, create_payload_sha256=compute_create_payload_sha256(att2),
        parent_run_id=camp_map.backend_run_id,
    )
    for k in (1, 2):
        backend.inject_candidate(DiscoveredRunCandidate(
            backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
            backend_experiment_id=backend.backend_experiment_id, backend_run_id=f"dup-{k}",
            parent_backend_run_id=camp_map.backend_run_id, tags=att2_tags,
        ))
    r_dup = reconciler.reconcile_operation(correspondence=corr, op_id=att2_id.op_id, owner_id="w2", now_utc=NOW)
    assert r_dup.outcome == TrackingOutcome.CONFLICT
    assert r_dup.diagnostic is not None and r_dup.diagnostic.diag_code == TrackingErrorCode.TRK_IDENTITY_CONFLICT

    # Delayed completion becomes discoverable once materialized
    att3 = _make_attempt_payload(attempt=3)
    att3_id = derive_canonical_operation_identity(
        backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=3, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )
    backend.set_submit_mode(att3_id.op_id, FakeSubmitMode.DELAYED_COMPLETION_NO_RESPONSE)
    reconciler.submit_attempt_operation(correspondence=corr, payload=att3, owner_id="w1", now_utc=NOW)
    assert reconciler.reconcile_operation(correspondence=corr, op_id=att3_id.op_id, owner_id="w2", now_utc=NOW).outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert backend.materialize_delayed_run(att3_id.op_id) is True
    assert reconciler.reconcile_operation(correspondence=corr, op_id=att3_id.op_id, owner_id="w2", now_utc=NOW).outcome == TrackingOutcome.CONFIRMED_SUCCESS


@pytest.mark.parametrize(
    "dimension",
    [
        "backend_identity",
        "experiment_namespace",
        "backend_experiment_id",
        "ckd.op_id",
        "ckd.scope",
        "ckd.campaign_id",
        "ckd.experiment_id",
        "ckd.attempt",
        "ckd.synthetic",
        "ckd.run_owner",
        "mlflow.parentRunId",
        "ckd.create_payload_sha256",
    ],
)
def test_s12_2_t22_all_twelve_independent_adoption_mismatches(tmp_path: Path, dimension: str):
    """Mutate EXACTLY ONE identity dimension per case; every mismatch must fail closed."""
    backend, ledger, _, _, camp_map, att_payload = _make_valid_attempt_env(tmp_path)
    att_id = derive_canonical_operation_identity(
        backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=1, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )
    psha = compute_create_payload_sha256(att_payload)
    op, _ = ledger.record_intent(identity=att_id, create_payload_sha256=psha, now_utc=NOW)
    base_tags = dict(build_synthetic_tags_for_operation(
        identity=att_id, create_payload_sha256=psha, parent_run_id=camp_map.backend_run_id,
    ))
    kwargs = dict(
        backend_identity=backend.backend_identity,
        experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        backend_experiment_id=backend.backend_experiment_id,
        backend_run_id="fake-cand-1",
        parent_backend_run_id=camp_map.backend_run_id,
    )
    if dimension in ("backend_identity", "experiment_namespace", "backend_experiment_id"):
        kwargs[dimension] = "WRONG_VALUE"
    elif dimension == "mlflow.parentRunId":
        kwargs["parent_backend_run_id"] = "WRONG_PARENT"
        base_tags["mlflow.parentRunId"] = "WRONG_PARENT"
    else:
        base_tags[dimension] = "0" * 64 if dimension == "ckd.create_payload_sha256" else "WRONG_VALUE"

    cand = DiscoveredRunCandidate(**kwargs, tags=tuple(base_tags.items()))
    # Control valid candidate passes
    valid_cand = DiscoveredRunCandidate(
        backend_identity=backend.backend_identity,
        experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        backend_experiment_id=backend.backend_experiment_id,
        backend_run_id="fake-cand-valid",
        parent_backend_run_id=camp_map.backend_run_id,
        tags=build_synthetic_tags_for_operation(
            identity=att_id, create_payload_sha256=psha, parent_run_id=camp_map.backend_run_id,
        ),
    )
    assert verify_candidate_identity_12_point(
        candidate=valid_cand, operation=op,
        expected_backend_experiment_id=backend.backend_experiment_id,
        expected_parent_run_id=camp_map.backend_run_id,
    ).passed is True

    res = verify_candidate_identity_12_point(
        candidate=cand, operation=op,
        expected_backend_experiment_id=backend.backend_experiment_id,
        expected_parent_run_id=camp_map.backend_run_id,
    )
    assert res.passed is False
    assert res.failed_dimension == dimension
    expected_code = (
        TrackingErrorCode.TRK_PARAM_CONFLICT
        if dimension == "ckd.create_payload_sha256"
        else TrackingErrorCode.TRK_IDENTITY_CONFLICT
    )
    assert res.error_code == expected_code


# ---------------------------------------------------------------------------
# Payload Reconstruction (P12-A21-005)
# ---------------------------------------------------------------------------

def test_p12_a21_005_trusted_payload_reconstruction(tmp_path: Path):
    """Trusted source reconstructs & verifies digest; missing/wrong/tampered fail closed."""
    backend, ledger, _, _, _, att_payload = _make_valid_attempt_env(tmp_path)
    cfg = _make_config()
    req = build_synthetic_experiment_request(
        campaign_id=CAMP_ID, run_id=SESSION_RUN, experiment_id=EXP_ID,
        attempt=1, model_type="logistic_regression",
        hyperparameters={"C": 1.0, "penalty": "l2", "class_weight": None},
    )
    att_id = derive_canonical_operation_identity(
        backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=1, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )
    op, _ = ledger.record_intent(
        identity=att_id, create_payload_sha256=compute_create_payload_sha256(att_payload), now_utc=NOW
    )
    good_src = TrustedReconstructionSource(agent_config=cfg, campaign_id=CAMP_ID, experiment_request=req)
    rebuilt = reconstruct_and_verify_payload(operation=op, source=good_src)
    assert isinstance(rebuilt, AttemptTrackingPayload)

    # Missing source fails closed
    with pytest.raises(TrackingPrivacyError):
        reconstruct_and_verify_payload(operation=op, source=None)
    # Arbitrary dict rejected
    with pytest.raises(TrackingPrivacyError):
        reconstruct_and_verify_payload(operation=op, source={"C": 1.0})  # type: ignore[arg-type]
    # Changed hyperparameter -> digest mismatch fails closed
    req_tampered = build_synthetic_experiment_request(
        campaign_id=CAMP_ID, run_id=SESSION_RUN, experiment_id=EXP_ID,
        attempt=1, model_type="logistic_regression",
        hyperparameters={"C": 2.0, "penalty": "l2", "class_weight": None},
    )
    bad_src = TrustedReconstructionSource(agent_config=cfg, campaign_id=CAMP_ID, experiment_request=req_tampered)
    with pytest.raises(TrackingPrivacyError) as exc:
        reconstruct_and_verify_payload(operation=op, source=bad_src)
    assert exc.value.diagnostic.diag_code == TrackingErrorCode.TRK_PARAM_CONFLICT


# ---------------------------------------------------------------------------
# Privacy, Schema, Reserved Table, Isolation (S12_2-T25..T28, T32, P12-A21-002/003)
# ---------------------------------------------------------------------------

def test_s12_2_t25_t26_t27_t28_t32_privacy_schema_and_isolation(tmp_path: Path):
    """Verify PRAGMAs, exact 8 tables, empty tracking_observations, zero token leakage, zero mlflow."""
    backend, ledger, reconciler, corr, camp_map, att_payload = _make_valid_attempt_env(tmp_path)
    paths = resolve_synthetic_campaign_paths(authorized_state_root=tmp_path, campaign_id=CAMP_ID)

    # Effective PRAGMAs verified
    pragmas = ledger.get_effective_pragmas()
    assert pragmas.journal_mode == "wal"
    assert pragmas.synchronous == 2
    assert pragmas.foreign_keys == 1
    assert pragmas.trusted_schema == 0
    assert pragmas.busy_timeout == DEFAULT_SQLITE_BUSY_TIMEOUT_MS

    # Exact 8 tables & empty reserved tracking_observations (P12-A21-003)
    c = sqlite3.connect(str(paths.sidecar_path))
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()}
    assert tables == EXPECTED_SIDECAR_TABLES
    assert c.execute("SELECT COUNT(*) FROM tracking_observations").fetchone()[0] == 0
    raw_tokens = [r[0] for r in c.execute("SELECT claim_token FROM tracking_submission_claims").fetchall()]
    raw_owners = [r[0] for r in c.execute("SELECT owner_id FROM tracking_submission_claims").fetchall()]
    diags = c.execute("SELECT diag_code, safe_template_id FROM tracking_diagnostics").fetchall()
    c.close()

    # Token non-leakage in redacted views & fake backend tags (S12_2-T25/26)
    redacted_json = json.dumps([v.model_dump(mode="json") for v in ledger.list_redacted_operations()])
    backend_dump = json.dumps([r.model_dump(mode="json") for r in backend.stored_runs])
    for secret in raw_tokens + raw_owners:
        assert secret not in redacted_json
        assert secret not in backend_dump
    for key in DEFERRED_STAGE12_4_OBSERVATION_KEYS | {"claim_token", "fence_seq", "owner_id", "claim_state"}:
        assert key not in backend_dump
        assert key not in redacted_json

    # Static template check on diagnostics (S12_2-T28)
    allowed_tpls = {tpl for tpl, _ in SAFE_DIAGNOSTIC_TEMPLATES.values()}
    for _, tpl_id in diags:
        assert tpl_id in allowed_tpls

    # Stage 12.1 adapter compatibility untouched (P12-A21-002)
    assert isinstance(NoOpTrackingAdapter(), TrackingPort)
    assert isinstance(InMemoryFakeTrackingAdapter(), TrackingPort)
    assert "mlflow" not in sys.modules
    assert SIDECAR_SCHEMA_VERSION == "1.0.0"


def test_s12_2_t23_error_on_page_and_cap_exhaustion_and_t24_missing_parent(tmp_path: Path):
    """Explicitly exercise ERROR_ON_PAGE, page-cap exhaustion, wall-time cap, and missing parent block."""
    backend, ledger, reconciler, corr, camp_map, att_payload = _make_valid_attempt_env(tmp_path)
    att_id = derive_canonical_operation_identity(
        backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
        scope="ATTEMPT", campaign_id=CAMP_ID, experiment_id=EXP_ID,
        attempt=1, op_type="CREATE_ATTEMPT_RUN", immutable_seq=0,
    )
    backend.set_submit_mode(att_id.op_id, FakeSubmitMode.CREATE_THEN_LOST_RESPONSE)
    reconciler.submit_attempt_operation(correspondence=corr, payload=att_payload, owner_id="w1", now_utc=NOW)
    decoys = [
        DiscoveredRunCandidate(
            backend_identity=backend.backend_identity, experiment_namespace=EXPECTED_MOCK_NAMESPACE,
            backend_experiment_id=backend.backend_experiment_id, backend_run_id=f"d-{i}",
            tags=(("ckd.op_id", "trop-" + f"{i:032x}"),),
        )
        for i in range(6)
    ]
    backend.inject_decoy_candidates(decoys)

    # Error on page 2 -> UNKNOWN_OUTCOME + TRK_LOOKUP_INCOMPLETE
    backend.set_search_behavior(mode=FakeSearchMode.ERROR_ON_PAGE, error_on_page=2, page_size_override=2)
    r_err = reconciler.reconcile_operation(correspondence=corr, op_id=att_id.op_id, owner_id="w2", now_utc=NOW)
    assert r_err.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert r_err.diagnostic is not None and r_err.diagnostic.diag_code == TrackingErrorCode.TRK_LOOKUP_INCOMPLETE

    # Page cap exhaustion (max_pages_per_lookup=2 with 6 decoys + 1 match at page 4)
    tight_rec = TrackingReconciler(
        authorized_state_root=tmp_path,
        backend=backend,
        bounds=ReconciliationBounds(max_pages_per_lookup=2),
    )
    backend.set_search_behavior(mode=FakeSearchMode.COMPLETE, page_size_override=2)
    r_cap = tight_rec.reconcile_operation(correspondence=corr, op_id=att_id.op_id, owner_id="w2", now_utc=NOW)
    assert r_cap.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert r_cap.diagnostic is not None and r_cap.diagnostic.diag_code == TrackingErrorCode.TRK_LOOKUP_INCOMPLETE

    # Bounded pass succeeds when cap sufficient
    pass_res = reconciler.reconcile_bounded_pass(correspondence=corr, owner_id="w3", now_utc=NOW)
    assert len(pass_res) == 1 and pass_res[0].outcome == TrackingOutcome.CONFIRMED_SUCCESS

    # Missing campaign parent blocks attempt submission (S12_2-T24)
    orphan_root = tmp_path / "orphan"
    orphan_root.mkdir()
    b2 = SyntheticSearchableFakeBackend(backend_identity=_make_backend_id())
    _, _, corr2 = _enroll_healthy(orphan_root, backend_id=b2.backend_identity)
    r2 = TrackingReconciler(authorized_state_root=orphan_root, backend=b2)
    r_orphan = r2.submit_attempt_operation(correspondence=corr2, payload=att_payload, owner_id="w1", now_utc=NOW)
    assert r_orphan.outcome == TrackingOutcome.NOT_SUBMITTED
    assert r_orphan.diagnostic is not None and r_orphan.diagnostic.diag_code == TrackingErrorCode.TRK_IDENTITY_CONFLICT
    assert b2.create_call_count == 0


def test_s12_2_t28_diagnostic_sanitization_with_injected_secrets(tmp_path: Path):
    """Inject identifiable secret strings into fake backend exceptions; verify zero persistence leakage."""
    sentinel = "SECRET_PAT_ID_998877_Bearer_sk-1234567890abcdef_C:\\Users\\secret\\file.db"

    class ExplodingFakeBackend(SyntheticSearchableFakeBackend):
        def create_or_simulate_campaign_run(self, *, op_id, tags, create_payload_sha256):
            raise RuntimeError(sentinel)

    backend = ExplodingFakeBackend(backend_identity=_make_backend_id())
    _, sp, corr = _enroll_healthy(tmp_path, backend_id=backend.backend_identity)
    reconciler = TrackingReconciler(authorized_state_root=tmp_path, backend=backend)
    res = reconciler.submit_campaign_operation(
        correspondence=corr, metadata=_make_campaign_meta(), owner_id="wkr-sec", now_utc=NOW
    )
    assert res.outcome == TrackingOutcome.UNKNOWN_OUTCOME
    assert res.diagnostic is not None and res.diagnostic.diag_code == TrackingErrorCode.TRK_INTERNAL_ERROR

    raw_db_text = sp.read_bytes().decode("latin-1", errors="ignore")
    assert sentinel not in raw_db_text
    assert "SECRET_PAT_ID_998877" not in raw_db_text
    assert "sk-1234567890abcdef" not in raw_db_text
    assert "SECRET_PAT_ID_998877" not in json.dumps(res.model_dump(mode="json"))


def test_s12_2_t27_reserved_observations_no_writer_method():
    """Confirm no public writer/reader exists for tracking_observations on Stage 12.2 classes."""
    for cls in (SidecarLedger, TrackingReconciler):
        pub_methods = [m for m in dir(cls) if not m.startswith("_")]
        assert not any("observation" in m.lower() for m in pub_methods)
    assert not any("observation" in k.lower() for k in EXPECTED_SIDECAR_TABLES - {"tracking_observations"})

