"""Stage 12.2 additive searchable synthetic fake backend, 12-point verifier, and bounded reconciler.

Zero import-time filesystem, database, MLflow, or network side effects.
Does NOT modify Stage 12.1 TrackingPort, NoOpTrackingAdapter, or InMemoryFakeTrackingAdapter.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Callable, Final, Literal, Protocol, runtime_checkable
import uuid

from pydantic import BaseModel, ConfigDict, StrictBool, StrictFloat, StrictInt, StrictStr

from agent.tracking.enrollment import (
    CampaignCorrespondenceEvidence,
    EXPECTED_MOCK_NAMESPACE,
    classify_campaign_enrollment,
    resolve_synthetic_campaign_paths,
)
from agent.tracking.errors import (
    TrackingDiagnostic,
    TrackingErrorCode,
    TrackingOutcome,
    TrackingPrivacyError,
    TrackingSeverity,
    build_safe_diagnostic,
    sanitize_unexpected_error,
)
from agent.tracking.models import (
    AttemptTrackingPayload,
    CampaignMetadataProjection,
    TrackingOperationResult,
)
from agent.tracking.sidecar import (
    CanonicalOperationIdentity,
    DEFAULT_CLAIM_LEASE_TTL_SECONDS,
    DEFAULT_MAX_EXPLICIT_RETRIES,
    DEFAULT_SQLITE_BUSY_TIMEOUT_MS,
    DurableOpState,
    OP_STATE_TO_OUTCOME,
    OperationRecord,
    SidecarLedger,
    compute_create_payload_sha256,
    derive_canonical_operation_identity,
    read_attempt_mapping_readonly,
    read_campaign_mapping_readonly,
    read_operation_readonly,
    read_pending_reconcile_op_ids_readonly,
)

DEFAULT_MAX_PAGES_PER_LOOKUP: Final[int] = 10
DEFAULT_MAX_ITEMS_PER_PAGE: Final[int] = 100
DEFAULT_MAX_OPS_PER_RECONCILE_PASS: Final[int] = 25
DEFAULT_MAX_RECONCILE_WALL_SECONDS: Final[float] = 10.0
DEFAULT_SYNTHETIC_RUN_OWNER: Final[str] = "ckd_agent_loop_m2"


class ReconciliationBounds(BaseModel):
    """Approved Stage 12.2 bounded synchronous caps (M2-A21 + owner decision D-12.2-03)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_pages_per_lookup: StrictInt = DEFAULT_MAX_PAGES_PER_LOOKUP
    max_items_per_page: StrictInt = DEFAULT_MAX_ITEMS_PER_PAGE
    max_ops_per_reconcile_pass: StrictInt = DEFAULT_MAX_OPS_PER_RECONCILE_PASS
    max_reconcile_wall_seconds: StrictFloat = DEFAULT_MAX_RECONCILE_WALL_SECONDS
    claim_lease_ttl_seconds: StrictInt = DEFAULT_CLAIM_LEASE_TTL_SECONDS
    sqlite_busy_timeout_ms: StrictInt = DEFAULT_SQLITE_BUSY_TIMEOUT_MS
    max_explicit_retries: StrictInt = DEFAULT_MAX_EXPLICIT_RETRIES


class FakeSubmitMode(str, Enum):
    """Deterministic fault-injection modes for the synthetic searchable fake backend."""

    CONFIRM_SUCCESS = "CONFIRM_SUCCESS"
    DEFINITIVE_REJECT_NO_SIDE_EFFECT = "DEFINITIVE_REJECT_NO_SIDE_EFFECT"
    CREATE_THEN_LOST_RESPONSE = "CREATE_THEN_LOST_RESPONSE"
    TIMEOUT_NO_SIDE_EFFECT = "TIMEOUT_NO_SIDE_EFFECT"
    DELAYED_COMPLETION_NO_RESPONSE = "DELAYED_COMPLETION_NO_RESPONSE"


class FakeSearchMode(str, Enum):
    COMPLETE = "COMPLETE"
    TRUNCATED_INCOMPLETE = "TRUNCATED_INCOMPLETE"
    ERROR_ON_PAGE = "ERROR_ON_PAGE"


class DiscoveredRunCandidate(BaseModel):
    """Synthetic discovered backend run candidate returned during read-only reconciliation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    backend_identity: StrictStr
    experiment_namespace: StrictStr
    backend_experiment_id: StrictStr
    backend_run_id: StrictStr
    parent_backend_run_id: StrictStr | None = None
    tags: tuple[tuple[str, str], ...]


class LookupPage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[DiscoveredRunCandidate, ...]
    next_page_token: StrictStr | None = None
    truncated: StrictBool = False


class SimulatedBackendResponse(BaseModel):
    """Explicit synthetic submit response (never infers zero-side-effect from HTTP codes)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal[
        "CONFIRMED_SUCCESS",
        "DEFINITIVE_NO_SIDE_EFFECT",
        "UNKNOWN_OUTCOME",
    ]
    synthetic: Literal[True] = True
    backend_experiment_id: StrictStr | None = None
    backend_run_id: StrictStr | None = None
    side_effect_applied_proof: Literal[False] | None = None
    diagnostic_code: TrackingErrorCode | None = None


@runtime_checkable
class SearchableFakeTrackingPort(Protocol):
    """Additive Stage 12.2 synthetic reconciliation backend port (no MLflow)."""

    @property
    def backend_identity(self) -> str: ...

    @property
    def experiment_namespace(self) -> str: ...

    @property
    def backend_experiment_id(self) -> str: ...

    def create_or_simulate_campaign_run(
        self,
        *,
        op_id: str,
        tags: tuple[tuple[str, str], ...],
        create_payload_sha256: str,
    ) -> SimulatedBackendResponse: ...

    def create_or_simulate_attempt_run(
        self,
        *,
        op_id: str,
        parent_run_id: str,
        tags: tuple[tuple[str, str], ...],
        create_payload_sha256: str,
    ) -> SimulatedBackendResponse: ...

    def search_runs_by_op_id(
        self,
        *,
        experiment_namespace: str,
        op_id: str,
        page_token: str | None,
        max_results: int,
    ) -> LookupPage: ...


def derive_fake_backend_identity(seed_label: str = "synthetic-mock-backend-v1") -> str:
    digest = hashlib.sha256(seed_label.encode("utf-8")).hexdigest()
    return f"local_fake:{digest}"


class SyntheticSearchableFakeBackend:
    """Explicitly synthetic, MLflow-free backend supporting fault injection & paginated search.

    Note: In-memory instances do not survive process termination. For subprocess crash-recovery
    tests, pass ``state_file`` inside a disposable synthetic temp directory so the restarted
    process observes surviving synthetic backend state explicitly.
    """

    def __init__(
        self,
        *,
        backend_identity: str | None = None,
        experiment_namespace: str = EXPECTED_MOCK_NAMESPACE,
        backend_experiment_id: str = "fake-exp-001",
        state_file: Path | None = None,
        on_before_return: Callable[[str], None] | None = None,
    ) -> None:
        self._backend_identity = backend_identity or derive_fake_backend_identity()
        self._namespace = experiment_namespace
        self._experiment_id = backend_experiment_id
        self._state_file = state_file
        self._on_before_return = on_before_return

        self._runs: list[DiscoveredRunCandidate] = []
        self._delayed_runs: dict[str, DiscoveredRunCandidate] = {}
        self._submit_modes: dict[str, FakeSubmitMode] = {}
        self._search_mode: FakeSearchMode = FakeSearchMode.COMPLETE
        self._search_error_on_page: int = 2
        self._search_page_size_override: int | None = None
        self._search_decoy_candidates: list[DiscoveredRunCandidate] = []
        self.create_call_count: int = 0
        self.search_call_count: int = 0
        self.submit_history: list[str] = []

        if self._state_file is not None and self._state_file.exists():
            self._load_state()

    @property
    def backend_identity(self) -> str:
        return self._backend_identity

    @property
    def experiment_namespace(self) -> str:
        return self._namespace

    @property
    def backend_experiment_id(self) -> str:
        return self._experiment_id

    @property
    def stored_runs(self) -> tuple[DiscoveredRunCandidate, ...]:
        return tuple(self._runs)

    def _save_state(self) -> None:
        if self._state_file is None:
            return
        payload = {
            "backend_identity": self._backend_identity,
            "experiment_namespace": self._namespace,
            "backend_experiment_id": self._experiment_id,
            "create_call_count": self.create_call_count,
            "submit_history": self.submit_history,
            "runs": [r.model_dump(mode="json") for r in self._runs],
            "delayed_runs": {k: v.model_dump(mode="json") for k, v in self._delayed_runs.items()},
        }
        self._state_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _load_state(self) -> None:
        assert self._state_file is not None
        raw = json.loads(self._state_file.read_text(encoding="utf-8"))
        self._backend_identity = raw["backend_identity"]
        self._namespace = raw["experiment_namespace"]
        self._experiment_id = raw["backend_experiment_id"]
        self.create_call_count = int(raw["create_call_count"])
        self.submit_history = list(raw["submit_history"])
        self._runs = [DiscoveredRunCandidate.model_validate(x) for x in raw["runs"]]
        self._delayed_runs = {k: DiscoveredRunCandidate.model_validate(v) for k, v in raw["delayed_runs"].items()}

    def set_submit_mode(self, op_id: str, mode: FakeSubmitMode) -> None:
        self._submit_modes[op_id] = mode

    def set_search_behavior(
        self,
        *,
        mode: FakeSearchMode = FakeSearchMode.COMPLETE,
        error_on_page: int = 2,
        page_size_override: int | None = None,
    ) -> None:
        self._search_mode = mode
        self._search_error_on_page = error_on_page
        self._search_page_size_override = page_size_override

    def inject_candidate(self, candidate: DiscoveredRunCandidate) -> None:
        self._runs.append(candidate)
        self._save_state()

    def inject_decoy_candidates(self, decoys: list[DiscoveredRunCandidate]) -> None:
        self._search_decoy_candidates.extend(decoys)

    def materialize_delayed_run(self, op_id: str) -> bool:
        cand = self._delayed_runs.pop(op_id, None)
        if cand is None:
            return False
        self._runs.append(cand)
        self._save_state()
        return True

    def _create_run(
        self,
        *,
        op_id: str,
        parent_run_id: str | None,
        tags: tuple[tuple[str, str], ...],
    ) -> SimulatedBackendResponse:
        self.create_call_count += 1
        self.submit_history.append(op_id)
        mode = self._submit_modes.get(op_id, FakeSubmitMode.CONFIRM_SUCCESS)

        if mode == FakeSubmitMode.DEFINITIVE_REJECT_NO_SIDE_EFFECT:
            self._save_state()
            return SimulatedBackendResponse(
                status="DEFINITIVE_NO_SIDE_EFFECT",
                side_effect_applied_proof=False,
                diagnostic_code=TrackingErrorCode.TRK_BACKEND_UNAVAILABLE,
            )

        if mode == FakeSubmitMode.TIMEOUT_NO_SIDE_EFFECT:
            self._save_state()
            return SimulatedBackendResponse(
                status="UNKNOWN_OUTCOME",
                diagnostic_code=TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
            )

        run_id = f"fake-run-{uuid.uuid4().hex[:12]}"
        cand = DiscoveredRunCandidate(
            backend_identity=self._backend_identity,
            experiment_namespace=self._namespace,
            backend_experiment_id=self._experiment_id,
            backend_run_id=run_id,
            parent_backend_run_id=parent_run_id,
            tags=tags,
        )

        if mode == FakeSubmitMode.DELAYED_COMPLETION_NO_RESPONSE:
            self._delayed_runs[op_id] = cand
            self._save_state()
            return SimulatedBackendResponse(
                status="UNKNOWN_OUTCOME",
                diagnostic_code=TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
            )

        self._runs.append(cand)
        self._save_state()
        if self._on_before_return is not None:
            self._on_before_return(op_id)

        if mode == FakeSubmitMode.CREATE_THEN_LOST_RESPONSE:
            return SimulatedBackendResponse(
                status="UNKNOWN_OUTCOME",
                diagnostic_code=TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
            )

        return SimulatedBackendResponse(
            status="CONFIRMED_SUCCESS",
            backend_experiment_id=self._experiment_id,
            backend_run_id=run_id,
        )

    def create_or_simulate_campaign_run(
        self,
        *,
        op_id: str,
        tags: tuple[tuple[str, str], ...],
        create_payload_sha256: str,
    ) -> SimulatedBackendResponse:
        return self._create_run(op_id=op_id, parent_run_id=None, tags=tags)

    def create_or_simulate_attempt_run(
        self,
        *,
        op_id: str,
        parent_run_id: str,
        tags: tuple[tuple[str, str], ...],
        create_payload_sha256: str,
    ) -> SimulatedBackendResponse:
        return self._create_run(op_id=op_id, parent_run_id=parent_run_id, tags=tags)

    def search_runs_by_op_id(
        self,
        *,
        experiment_namespace: str,
        op_id: str,
        page_token: str | None,
        max_results: int,
    ) -> LookupPage:
        self.search_call_count += 1
        page_size = self._search_page_size_override or max_results
        start = int(page_token) if page_token is not None else 0
        page_num = (start // max(page_size, 1)) + 1

        if self._search_mode == FakeSearchMode.ERROR_ON_PAGE and page_num == self._search_error_on_page:
            raise RuntimeError("SYNTHETIC_SEARCH_INTERRUPTED")

        # Decoys appear first so multi-page pagination tests can place real match on page 3.
        pool: list[DiscoveredRunCandidate] = list(self._search_decoy_candidates)
        for r in self._runs:
            tag_map = dict(r.tags)
            if r.experiment_namespace == experiment_namespace and tag_map.get("ckd.op_id") == op_id:
                pool.append(r)

        slice_items = tuple(pool[start : start + page_size])
        next_idx = start + page_size
        has_more = next_idx < len(pool)

        if self._search_mode == FakeSearchMode.TRUNCATED_INCOMPLETE:
            return LookupPage(items=slice_items, next_page_token=None, truncated=True)

        return LookupPage(
            items=slice_items,
            next_page_token=str(next_idx) if has_more else None,
            truncated=False,
        )


@dataclass(frozen=True)
class IdentityCheckResult:
    passed: bool
    failed_dimension: str | None = None
    error_code: TrackingErrorCode | None = None


def verify_candidate_identity_12_point(
    *,
    candidate: DiscoveredRunCandidate,
    operation: OperationRecord,
    expected_backend_experiment_id: str,
    expected_parent_run_id: str | None,
    expected_run_owner: str = DEFAULT_SYNTHETIC_RUN_OWNER,
) -> IdentityCheckResult:
    """Exact 12-point candidate adoption identity check (M2-A21).

    Campaign scope marks attempt-only checks (7, 8, 11) as not applicable.
    """

    tags = dict(candidate.tags)

    # 1. backend_identity
    if candidate.backend_identity != operation.backend_identity:
        return IdentityCheckResult(False, "backend_identity", TrackingErrorCode.TRK_IDENTITY_CONFLICT)
    # 2. experiment_namespace
    if candidate.experiment_namespace != operation.experiment_namespace:
        return IdentityCheckResult(False, "experiment_namespace", TrackingErrorCode.TRK_IDENTITY_CONFLICT)
    # 3. backend_experiment_id
    if candidate.backend_experiment_id != expected_backend_experiment_id:
        return IdentityCheckResult(False, "backend_experiment_id", TrackingErrorCode.TRK_IDENTITY_CONFLICT)
    # 4. ckd.op_id
    if tags.get("ckd.op_id") != operation.op_id:
        return IdentityCheckResult(False, "ckd.op_id", TrackingErrorCode.TRK_IDENTITY_CONFLICT)
    # 5. ckd.scope
    if tags.get("ckd.scope") != operation.scope:
        return IdentityCheckResult(False, "ckd.scope", TrackingErrorCode.TRK_IDENTITY_CONFLICT)
    # 6. ckd.campaign_id
    if tags.get("ckd.campaign_id") != operation.campaign_id:
        return IdentityCheckResult(False, "ckd.campaign_id", TrackingErrorCode.TRK_IDENTITY_CONFLICT)

    if operation.scope == "ATTEMPT":
        # 7. ckd.experiment_id
        if tags.get("ckd.experiment_id") != operation.experiment_id:
            return IdentityCheckResult(False, "ckd.experiment_id", TrackingErrorCode.TRK_IDENTITY_CONFLICT)
        # 8. ckd.attempt
        if tags.get("ckd.attempt") != str(operation.attempt):
            return IdentityCheckResult(False, "ckd.attempt", TrackingErrorCode.TRK_IDENTITY_CONFLICT)

    # 9. ckd.synthetic
    if tags.get("ckd.synthetic") != "true":
        return IdentityCheckResult(False, "ckd.synthetic", TrackingErrorCode.TRK_IDENTITY_CONFLICT)
    # 10. ckd.run_owner
    if tags.get("ckd.run_owner") != expected_run_owner:
        return IdentityCheckResult(False, "ckd.run_owner", TrackingErrorCode.TRK_IDENTITY_CONFLICT)

    if operation.scope == "ATTEMPT":
        # 11. mlflow.parentRunId
        if (
            expected_parent_run_id is None
            or candidate.parent_backend_run_id != expected_parent_run_id
            or tags.get("mlflow.parentRunId") != expected_parent_run_id
        ):
            return IdentityCheckResult(False, "mlflow.parentRunId", TrackingErrorCode.TRK_IDENTITY_CONFLICT)

    # 12. ckd.create_payload_sha256
    if tags.get("ckd.create_payload_sha256") != operation.create_payload_sha256:
        return IdentityCheckResult(False, "ckd.create_payload_sha256", TrackingErrorCode.TRK_PARAM_CONFLICT)

    return IdentityCheckResult(True)


def build_synthetic_tags_for_operation(
    *,
    identity: CanonicalOperationIdentity,
    create_payload_sha256: str,
    parent_run_id: str | None = None,
    run_owner: str = DEFAULT_SYNTHETIC_RUN_OWNER,
) -> tuple[tuple[str, str], ...]:
    """Build exact immutable correlation tags (zero claim tokens or private fields)."""

    tags: list[tuple[str, str]] = [
        ("ckd.op_id", identity.op_id),
        ("ckd.scope", identity.scope),
        ("ckd.campaign_id", identity.campaign_id),
        ("ckd.synthetic", "true"),
        ("ckd.run_owner", run_owner),
        ("ckd.create_payload_sha256", create_payload_sha256),
    ]
    if identity.scope == "ATTEMPT":
        tags.append(("ckd.experiment_id", identity.experiment_id))
        tags.append(("ckd.attempt", str(identity.attempt)))
        if parent_run_id is not None:
            tags.append(("mlflow.parentRunId", parent_run_id))
    return tuple(tags)


class TrackingReconciler:
    """Synchronous bounded orchestrator for Stage 12.2 durable synthetic tracking.

    Note: Elapsed-time checks are cooperative between pages/ops and cannot interrupt an
    indefinitely blocking external call (real timeout enforcement belongs to Stage 12.3).
    """

    def __init__(
        self,
        *,
        authorized_state_root: Path | str,
        backend: SearchableFakeTrackingPort,
        bounds: ReconciliationBounds | None = None,
        run_owner: str = DEFAULT_SYNTHETIC_RUN_OWNER,
        monotonic_clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._state_root = authorized_state_root
        self._backend = backend
        self._bounds = bounds or ReconciliationBounds()
        self._run_owner = run_owner
        self._monotonic = monotonic_clock

    def _open_ledger(self, campaign_id: str) -> SidecarLedger:
        paths = resolve_synthetic_campaign_paths(
            authorized_state_root=self._state_root,
            campaign_id=campaign_id,
            require_root_exists=True,
        )
        return SidecarLedger(paths.sidecar_path, busy_timeout_ms=self._bounds.sqlite_busy_timeout_ms)

    def _check_enrollment_identity(
        self,
        *,
        assessment,
        correspondence: CampaignCorrespondenceEvidence,
        campaign_id: str,
    ) -> TrackingOperationResult | None:
        """Enforce exact cross-object identity correspondence before any side effect (P12-A22-001)."""

        manifest = assessment.manifest
        mismatch = (
            campaign_id != correspondence.campaign_id
            or (
                manifest is not None
                and (
                    manifest.campaign_id != correspondence.campaign_id
                    or manifest.backend_identity != self._backend.backend_identity
                    or manifest.experiment_namespace != self._backend.experiment_namespace
                )
            )
        )
        if mismatch:
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.CONFLICT, diagnostic=diag)
        return None

    def submit_campaign_operation(
        self,
        *,
        correspondence: CampaignCorrespondenceEvidence,
        metadata: CampaignMetadataProjection,
        owner_id: str,
        now_utc: str,
        crash_after_intent: Callable[[], None] | None = None,
        crash_after_claim: Callable[[], None] | None = None,
        crash_after_submitting: Callable[[], None] | None = None,
        crash_before_confirm: Callable[[], None] | None = None,
    ) -> TrackingOperationResult:
        assessment = classify_campaign_enrollment(
            authorized_state_root=self._state_root,
            correspondence=correspondence,
        )
        if not assessment.decision.new_submission_allowed:
            return TrackingOperationResult(
                outcome=TrackingOutcome.NOT_SUBMITTED,
                disabled=(assessment.decision.tracking_status == "DISABLED"),
                recorded_count=0,
                diagnostic=assessment.diagnostic,
            )
        id_err = self._check_enrollment_identity(
            assessment=assessment,
            correspondence=correspondence,
            campaign_id=metadata.campaign_id,
        )
        if id_err is not None:
            return id_err

        payload_sha = compute_create_payload_sha256(metadata)
        identity = derive_canonical_operation_identity(
            backend_identity=self._backend.backend_identity,
            experiment_namespace=self._backend.experiment_namespace,
            scope="CAMPAIGN",
            campaign_id=metadata.campaign_id,
            experiment_id="",
            attempt=0,
            op_type="CREATE_CAMPAIGN_RUN",
            immutable_seq=0,
        )
        return self._execute_submission(
            identity=identity,
            payload_sha=payload_sha,
            parent_run_id=None,
            owner_id=owner_id,
            now_utc=now_utc,
            crash_after_intent=crash_after_intent,
            crash_after_claim=crash_after_claim,
            crash_after_submitting=crash_after_submitting,
            crash_before_confirm=crash_before_confirm,
        )

    def submit_attempt_operation(
        self,
        *,
        correspondence: CampaignCorrespondenceEvidence,
        payload: AttemptTrackingPayload,
        owner_id: str,
        now_utc: str,
        crash_after_intent: Callable[[], None] | None = None,
        crash_after_claim: Callable[[], None] | None = None,
        crash_after_submitting: Callable[[], None] | None = None,
        crash_before_confirm: Callable[[], None] | None = None,
    ) -> TrackingOperationResult:
        assessment = classify_campaign_enrollment(
            authorized_state_root=self._state_root,
            correspondence=correspondence,
        )
        if not assessment.decision.new_submission_allowed:
            return TrackingOperationResult(
                outcome=TrackingOutcome.NOT_SUBMITTED,
                disabled=(assessment.decision.tracking_status == "DISABLED"),
                recorded_count=0,
                diagnostic=assessment.diagnostic,
            )
        if payload.campaign.campaign_id != payload.attempt.campaign_id:
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.CONFLICT, diagnostic=diag)
        id_err = self._check_enrollment_identity(
            assessment=assessment,
            correspondence=correspondence,
            campaign_id=payload.attempt.campaign_id,
        )
        if id_err is not None:
            return id_err

        ledger = self._open_ledger(payload.attempt.campaign_id)
        parent = ledger.get_campaign_mapping(
            campaign_id=payload.attempt.campaign_id,
            backend_identity=self._backend.backend_identity,
            experiment_namespace=self._backend.experiment_namespace,
        )
        if parent is None:
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.NOT_SUBMITTED, diagnostic=diag)

        payload_sha = compute_create_payload_sha256(payload)
        identity = derive_canonical_operation_identity(
            backend_identity=self._backend.backend_identity,
            experiment_namespace=self._backend.experiment_namespace,
            scope="ATTEMPT",
            campaign_id=payload.attempt.campaign_id,
            experiment_id=payload.attempt.experiment_id,
            attempt=payload.attempt.attempt,
            op_type="CREATE_ATTEMPT_RUN",
            immutable_seq=0,
        )
        return self._execute_submission(
            identity=identity,
            payload_sha=payload_sha,
            parent_run_id=parent.backend_run_id,
            owner_id=owner_id,
            now_utc=now_utc,
            crash_after_intent=crash_after_intent,
            crash_after_claim=crash_after_claim,
            crash_after_submitting=crash_after_submitting,
            crash_before_confirm=crash_before_confirm,
        )

    def _execute_submission(
        self,
        *,
        identity: CanonicalOperationIdentity,
        payload_sha: str,
        parent_run_id: str | None,
        owner_id: str,
        now_utc: str,
        crash_after_intent: Callable[[], None] | None,
        crash_after_claim: Callable[[], None] | None,
        crash_after_submitting: Callable[[], None] | None,
        crash_before_confirm: Callable[[], None] | None,
    ) -> TrackingOperationResult:
        ledger = self._open_ledger(identity.campaign_id)

        # Tx 1: record intention.
        op, conflict_diag = ledger.record_intent(
            identity=identity,
            create_payload_sha256=payload_sha,
            now_utc=now_utc,
        )
        if conflict_diag is not None:
            return TrackingOperationResult(outcome=TrackingOutcome.CONFLICT, diagnostic=conflict_diag)
        if op.op_state == DurableOpState.CONFIRMED_SUCCESS:
            # Idempotent replay verified against intact matching mapping (P12-A22-004).
            if ledger.verify_confirmed_mapping_correspondence(op):
                return TrackingOperationResult(outcome=TrackingOutcome.CONFIRMED_SUCCESS, recorded_count=0)
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_SIDECAR_CORRUPT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.CONFLICT, diagnostic=diag)

        if crash_after_intent is not None:
            crash_after_intent()

        # Tx 2: acquire fenced submit claim.
        claim = ledger.acquire_submit_claim(
            op_id=identity.op_id,
            owner_id=owner_id,
            now_utc=now_utc,
            ttl_seconds=self._bounds.claim_lease_ttl_seconds,
            max_explicit_retries=self._bounds.max_explicit_retries,
        )
        if claim is None:
            refreshed = ledger.get_operation(identity.op_id)
            cur_outcome = OP_STATE_TO_OUTCOME[refreshed.op_state] if refreshed else TrackingOutcome.UNKNOWN_OUTCOME
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
                severity=TrackingSeverity.WARNING,
                retry_class=cur_outcome,
            )
            return TrackingOperationResult(outcome=cur_outcome, diagnostic=diag)

        if crash_after_claim is not None:
            crash_after_claim()

        # Tx 3: commit SUBMITTING barrier BEFORE calling backend.
        if not ledger.mark_submitting(claim=claim, now_utc=now_utc):
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.CONFLICT, diagnostic=diag)

        if crash_after_submitting is not None:
            crash_after_submitting()

        # External / fake backend I/O executes with NO SQLite transaction held.
        tags = build_synthetic_tags_for_operation(
            identity=identity,
            create_payload_sha256=payload_sha,
            parent_run_id=parent_run_id,
            run_owner=self._run_owner,
        )
        try:
            if identity.scope == "CAMPAIGN":
                resp = self._backend.create_or_simulate_campaign_run(
                    op_id=identity.op_id,
                    tags=tags,
                    create_payload_sha256=payload_sha,
                )
            else:
                assert parent_run_id is not None
                resp = self._backend.create_or_simulate_attempt_run(
                    op_id=identity.op_id,
                    parent_run_id=parent_run_id,
                    tags=tags,
                    create_payload_sha256=payload_sha,
                )
        except Exception:
            diag = sanitize_unexpected_error(retry_class=TrackingOutcome.UNKNOWN_OUTCOME)
            fenced = ledger.commit_outcome(
                claim=claim,
                to_state=DurableOpState.UNKNOWN_OUTCOME,
                diagnostic=diag,
                now_utc=now_utc,
            )
            return TrackingOperationResult(
                outcome=TrackingOutcome.UNKNOWN_OUTCOME,
                diagnostic=diag,
            )

        if crash_before_confirm is not None:
            crash_before_confirm()

        # Tx 4: fenced outcome & atomic mapping commit.
        if resp.status == "CONFIRMED_SUCCESS" and resp.backend_run_id and resp.backend_experiment_id:
            if identity.scope == "CAMPAIGN":
                committed = ledger.commit_confirmed_campaign(
                    claim=claim,
                    backend_experiment_id=resp.backend_experiment_id,
                    backend_run_id=resp.backend_run_id,
                    now_utc=now_utc,
                )
            else:
                assert parent_run_id is not None
                committed = ledger.commit_confirmed_attempt(
                    claim=claim,
                    backend_experiment_id=resp.backend_experiment_id,
                    backend_run_id=resp.backend_run_id,
                    parent_backend_run_id=parent_run_id,
                    now_utc=now_utc,
                )
            if committed:
                return TrackingOperationResult(outcome=TrackingOutcome.CONFIRMED_SUCCESS, recorded_count=1)
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag)

        if resp.status == "DEFINITIVE_NO_SIDE_EFFECT" and resp.side_effect_applied_proof is False:
            diag = build_safe_diagnostic(
                resp.diagnostic_code or TrackingErrorCode.TRK_BACKEND_UNAVAILABLE,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT,
            )
            committed = ledger.commit_outcome(
                claim=claim,
                to_state=DurableOpState.DEFINITIVE_NO_SIDE_EFFECT,
                diagnostic=diag,
                now_utc=now_utc,
            )
            return TrackingOperationResult(
                outcome=TrackingOutcome.DEFINITIVE_NO_SIDE_EFFECT if committed else TrackingOutcome.UNKNOWN_OUTCOME,
                diagnostic=diag,
            )

        diag = build_safe_diagnostic(
            resp.diagnostic_code or TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
            severity=TrackingSeverity.WARNING,
            retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
        )
        committed = ledger.commit_outcome(
            claim=claim,
            to_state=DurableOpState.UNKNOWN_OUTCOME,
            diagnostic=diag,
            now_utc=now_utc,
        )
        return TrackingOperationResult(
            outcome=TrackingOutcome.UNKNOWN_OUTCOME if committed else TrackingOutcome.CONFLICT,
            diagnostic=diag,
        )

    def _scan_bounded_candidates(
        self,
        *,
        operation: OperationRecord,
        deadline: float,
    ) -> tuple[bool, list[DiscoveredRunCandidate], TrackingErrorCode | None]:
        """Paginated read-only scan obeying max_pages, max_items_per_page, cycle check, and wall deadline (P12-A22-003)."""

        matches: list[DiscoveredRunCandidate] = []
        page_token: str | None = None
        seen_tokens: set[str] = set()
        pages_seen = 0
        while True:
            if self._monotonic() >= deadline:
                return False, matches, TrackingErrorCode.TRK_LOOKUP_INCOMPLETE
            if pages_seen >= self._bounds.max_pages_per_lookup:
                return False, matches, TrackingErrorCode.TRK_LOOKUP_INCOMPLETE
            pages_seen += 1
            try:
                page = self._backend.search_runs_by_op_id(
                    experiment_namespace=operation.experiment_namespace,
                    op_id=operation.op_id,
                    page_token=page_token,
                    max_results=self._bounds.max_items_per_page,
                )
            except Exception:
                return False, matches, TrackingErrorCode.TRK_LOOKUP_INCOMPLETE

            # Post-page deadline recheck (conservative >=).
            if self._monotonic() >= deadline:
                return False, matches, TrackingErrorCode.TRK_LOOKUP_INCOMPLETE
            if type(page) is not LookupPage or len(page.items) > self._bounds.max_items_per_page:
                return False, matches, TrackingErrorCode.TRK_LOOKUP_INCOMPLETE

            for item in page.items:
                if dict(item.tags).get("ckd.op_id") == operation.op_id:
                    matches.append(item)

            if page.truncated:
                return False, matches, TrackingErrorCode.TRK_LOOKUP_INCOMPLETE
            if page.next_page_token is None:
                return True, matches, None
            if page.next_page_token == "" or page.next_page_token in seen_tokens:
                return False, matches, TrackingErrorCode.TRK_LOOKUP_INCOMPLETE
            seen_tokens.add(page.next_page_token)
            page_token = page.next_page_token

    def _effective_deadline(self, caller_deadline: float | None) -> float:
        cap = self._monotonic() + self._bounds.max_reconcile_wall_seconds
        if caller_deadline is None:
            return cap
        return min(float(caller_deadline), cap)

    def _reconcile_readonly_check(
        self,
        *,
        assessment,
        correspondence: CampaignCorrespondenceEvidence,
        op_id: str,
        deadline: float | None,
    ) -> TrackingOperationResult:
        """Strictly mutation-free READ_ONLY_CHECK path (?mode=ro, zero claims/sweeps/writes) (P12-A22-002)."""

        paths = resolve_synthetic_campaign_paths(
            authorized_state_root=self._state_root,
            campaign_id=correspondence.campaign_id,
            require_root_exists=True,
        )
        op = read_operation_readonly(paths.sidecar_path, op_id)
        if op is None:
            return TrackingOperationResult(
                outcome=TrackingOutcome.UNKNOWN_OUTCOME,
                diagnostic=assessment.diagnostic,
            )
        if (
            op.campaign_id != correspondence.campaign_id
            or op.backend_identity != self._backend.backend_identity
            or op.experiment_namespace != self._backend.experiment_namespace
        ):
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.CONFLICT, diagnostic=diag)

        effective_deadline = self._effective_deadline(deadline)
        complete, matches, scan_err = self._scan_bounded_candidates(
            operation=op,
            deadline=effective_deadline,
        )
        if not complete:
            diag = build_safe_diagnostic(
                scan_err or TrackingErrorCode.TRK_LOOKUP_INCOMPLETE,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag)
        if len(matches) >= 2:
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.CONFLICT, diagnostic=diag)
        return TrackingOperationResult(
            outcome=TrackingOutcome.UNKNOWN_OUTCOME,
            diagnostic=assessment.diagnostic
            or build_safe_diagnostic(
                TrackingErrorCode.TRK_RESTORATION_SUSPECTED,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            ),
        )

    def _safe_commit_outcome(
        self,
        ledger: SidecarLedger,
        *,
        claim,
        to_state: DurableOpState,
        intended_outcome: TrackingOutcome,
        diagnostic: TrackingDiagnostic,
        now_utc: str,
    ) -> TrackingOperationResult:
        """Verify durable commit result before reporting outcome (P12-A22-004)."""

        ok = ledger.commit_outcome(
            claim=claim,
            to_state=to_state,
            diagnostic=diagnostic,
            now_utc=now_utc,
        )
        if ok:
            return TrackingOperationResult(outcome=intended_outcome, diagnostic=diagnostic)
        fallback = build_safe_diagnostic(
            TrackingErrorCode.TRK_IDENTITY_CONFLICT,
            severity=TrackingSeverity.ERROR,
            retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
        )
        return TrackingOperationResult(outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=fallback)

    def reconcile_operation(
        self,
        *,
        correspondence: CampaignCorrespondenceEvidence,
        op_id: str,
        owner_id: str,
        now_utc: str,
        deadline: float | None = None,
    ) -> TrackingOperationResult:
        """Bounded read-only reconciliation. Zero-match preserves UNKNOWN_OUTCOME (never recreates)."""

        assessment = classify_campaign_enrollment(
            authorized_state_root=self._state_root,
            correspondence=correspondence,
        )
        if assessment.decision.reconciliation_allowed == "NO":
            return TrackingOperationResult(
                outcome=TrackingOutcome.NOT_SUBMITTED,
                disabled=(assessment.decision.tracking_status == "DISABLED"),
                diagnostic=assessment.diagnostic,
            )
        # Strictly mutation-free path for READ_ONLY_CHECK states (P12-A22-002).
        if assessment.decision.reconciliation_allowed == "READ_ONLY_CHECK":
            return self._reconcile_readonly_check(
                assessment=assessment,
                correspondence=correspondence,
                op_id=op_id,
                deadline=deadline,
            )

        id_err = self._check_enrollment_identity(
            assessment=assessment,
            correspondence=correspondence,
            campaign_id=correspondence.campaign_id,
        )
        if id_err is not None:
            return id_err

        adopt_allowed = assessment.decision.mapping_adoption_allowed
        ledger = self._open_ledger(correspondence.campaign_id)
        ledger.expire_stale_claims(now_utc=now_utc)
        op = ledger.get_operation(op_id)
        if op is None:
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_ENROLLMENT_MISSING,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag)

        # Enforce exact operation/enrollment/backend correspondence (P12-A22-001).
        if (
            op.campaign_id != correspondence.campaign_id
            or op.backend_identity != self._backend.backend_identity
            or op.experiment_namespace != self._backend.experiment_namespace
        ):
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.CONFLICT, diagnostic=diag)

        if op.op_state == DurableOpState.CONFIRMED_SUCCESS:
            # Verify required mapping actually exists and matches (P12-A22-004).
            if ledger.verify_confirmed_mapping_correspondence(op):
                return TrackingOperationResult(outcome=TrackingOutcome.CONFIRMED_SUCCESS)
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_SIDECAR_CORRUPT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.CONFLICT, diagnostic=diag)
        if op.op_state in (DurableOpState.CONFLICT, DurableOpState.PERMANENT_FAILURE):
            return TrackingOperationResult(outcome=OP_STATE_TO_OUTCOME[op.op_state])

        claim = ledger.acquire_reconcile_claim(
            op_id=op_id,
            owner_id=owner_id,
            now_utc=now_utc,
            ttl_seconds=self._bounds.claim_lease_ttl_seconds,
        )
        if claim is None:
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            return TrackingOperationResult(outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag)

        effective_deadline = self._effective_deadline(deadline)
        complete, matches, scan_err = self._scan_bounded_candidates(
            operation=op,
            deadline=effective_deadline,
        )
        if not complete:
            diag = build_safe_diagnostic(
                scan_err or TrackingErrorCode.TRK_LOOKUP_INCOMPLETE,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            return self._safe_commit_outcome(
                ledger, claim=claim, to_state=DurableOpState.UNKNOWN_OUTCOME,
                intended_outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag, now_utc=now_utc,
            )

        if len(matches) == 0:
            # Zero match NEVER proves non-existence and NEVER authorizes auto-recreate.
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            return self._safe_commit_outcome(
                ledger, claim=claim, to_state=DurableOpState.UNKNOWN_OUTCOME,
                intended_outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag, now_utc=now_utc,
            )

        if len(matches) >= 2:
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return self._safe_commit_outcome(
                ledger, claim=claim, to_state=DurableOpState.CONFLICT,
                intended_outcome=TrackingOutcome.CONFLICT, diagnostic=diag, now_utc=now_utc,
            )

        candidate = matches[0]
        expected_parent: str | None = None
        if op.scope == "ATTEMPT":
            parent_map = ledger.get_campaign_mapping(
                campaign_id=op.campaign_id,
                backend_identity=op.backend_identity,
                experiment_namespace=op.experiment_namespace,
            )
            if parent_map is None:
                diag = build_safe_diagnostic(
                    TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                    severity=TrackingSeverity.ERROR,
                    retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
                )
                return self._safe_commit_outcome(
                    ledger, claim=claim, to_state=DurableOpState.UNKNOWN_OUTCOME,
                    intended_outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag, now_utc=now_utc,
                )
            expected_parent = parent_map.backend_run_id

        chk = verify_candidate_identity_12_point(
            candidate=candidate,
            operation=op,
            expected_backend_experiment_id=self._backend.backend_experiment_id,
            expected_parent_run_id=expected_parent,
            expected_run_owner=self._run_owner,
        )
        if not chk.passed:
            diag = build_safe_diagnostic(
                chk.error_code or TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                severity=TrackingSeverity.ERROR,
                retry_class=TrackingOutcome.CONFLICT,
            )
            return self._safe_commit_outcome(
                ledger, claim=claim, to_state=DurableOpState.CONFLICT,
                intended_outcome=TrackingOutcome.CONFLICT, diagnostic=diag, now_utc=now_utc,
            )

        # Final pre-adoption deadline check (P12-A22-003).
        if self._monotonic() >= effective_deadline:
            diag = build_safe_diagnostic(
                TrackingErrorCode.TRK_LOOKUP_INCOMPLETE,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            return self._safe_commit_outcome(
                ledger, claim=claim, to_state=DurableOpState.UNKNOWN_OUTCOME,
                intended_outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag, now_utc=now_utc,
            )

        if not adopt_allowed:
            diag = assessment.diagnostic or build_safe_diagnostic(
                TrackingErrorCode.TRK_RESTORATION_SUSPECTED,
                severity=TrackingSeverity.WARNING,
                retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
            )
            return self._safe_commit_outcome(
                ledger, claim=claim, to_state=DurableOpState.UNKNOWN_OUTCOME,
                intended_outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag, now_utc=now_utc,
            )

        if op.scope == "CAMPAIGN":
            adopted = ledger.commit_confirmed_campaign(
                claim=claim,
                backend_experiment_id=candidate.backend_experiment_id,
                backend_run_id=candidate.backend_run_id,
                now_utc=now_utc,
            )
        else:
            assert expected_parent is not None
            adopted = ledger.commit_confirmed_attempt(
                claim=claim,
                backend_experiment_id=candidate.backend_experiment_id,
                backend_run_id=candidate.backend_run_id,
                parent_backend_run_id=expected_parent,
                now_utc=now_utc,
            )
        if adopted:
            return TrackingOperationResult(outcome=TrackingOutcome.CONFIRMED_SUCCESS, recorded_count=1)
        diag = build_safe_diagnostic(
            TrackingErrorCode.TRK_IDENTITY_CONFLICT,
            severity=TrackingSeverity.ERROR,
            retry_class=TrackingOutcome.UNKNOWN_OUTCOME,
        )
        return TrackingOperationResult(outcome=TrackingOutcome.UNKNOWN_OUTCOME, diagnostic=diag)

    def reconcile_bounded_pass(
        self,
        *,
        correspondence: CampaignCorrespondenceEvidence,
        owner_id: str,
        now_utc: str,
    ) -> tuple[TrackingOperationResult, ...]:
        assessment = classify_campaign_enrollment(
            authorized_state_root=self._state_root,
            correspondence=correspondence,
        )
        if assessment.decision.reconciliation_allowed == "NO":
            return ()
        deadline = self._monotonic() + self._bounds.max_reconcile_wall_seconds
        if assessment.decision.reconciliation_allowed == "READ_ONLY_CHECK":
            paths = resolve_synthetic_campaign_paths(
                authorized_state_root=self._state_root,
                campaign_id=correspondence.campaign_id,
                require_root_exists=True,
            )
            op_ids = read_pending_reconcile_op_ids_readonly(
                paths.sidecar_path,
                limit=self._bounds.max_ops_per_reconcile_pass,
            )
        else:
            ledger = self._open_ledger(correspondence.campaign_id)
            ledger.expire_stale_claims(now_utc=now_utc)
            op_ids = ledger.get_pending_reconcile_op_ids(limit=self._bounds.max_ops_per_reconcile_pass)
        results: list[TrackingOperationResult] = []
        for oid in op_ids:
            if self._monotonic() >= deadline:
                break
            results.append(
                self.reconcile_operation(
                    correspondence=correspondence,
                    op_id=oid,
                    owner_id=owner_id,
                    now_utc=now_utc,
                    deadline=deadline,
                )
            )
        return tuple(results)

    def request_operator_abandonment(self, *args: Any, **kwargs: Any) -> TrackingOperationResult:
        """Disabled fail-closed per D-12.2-04: no caller/flag/fake operator may replace."""

        diag = build_safe_diagnostic(
            TrackingErrorCode.TRK_UNSUPPORTED_OPERATION,
            severity=TrackingSeverity.ERROR,
            retry_class=TrackingOutcome.PERMANENT_FAILURE,
        )
        return TrackingOperationResult(outcome=TrackingOutcome.PERMANENT_FAILURE, diagnostic=diag)
