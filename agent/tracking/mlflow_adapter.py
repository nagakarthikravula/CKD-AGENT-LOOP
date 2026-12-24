"""Actual isolated local SQLite-backed synthetic MLflow adapter (Stage 12.3).

Implements TrackingPort and SearchableFakeTrackingPort semantics against a real
disposable SQLite MLflow 2.22.5 SqlAlchemyStore. Never falls back to default/prod stores,
never logs raw datasets or model binaries, and treats uncertain post-dispatch writes
conservatively as UNKNOWN_OUTCOME requiring bounded all-view 12-point reconciliation.
"""

from __future__ import annotations

import math
from typing import Any, Callable

from mlflow.entities import Metric, Param, RunStatus, RunTag, ViewType
from mlflow.tracking import MlflowClient

from agent.tracking.errors import (
    TrackingErrorCode,
    TrackingOutcome,
    TrackingPrivacyError,
    TrackingSeverity,
    build_safe_diagnostic,
)
from agent.tracking.mlflow_backend_config import SyntheticMLflowConfig
from agent.tracking.mlflow_classifier import classify_mlflow_outcome
from agent.tracking.models import (
    AttemptTrackingPayload,
    CampaignMetadataProjection,
    TrackingOperationResult,
)
from agent.tracking.reconciler import (
    DEFAULT_SYNTHETIC_RUN_OWNER,
    DiscoveredRunCandidate,
    LookupPage,
    SimulatedBackendResponse,
    build_synthetic_tags_for_operation,
    verify_candidate_identity_12_point,
)
from agent.tracking.sidecar import (
    OperationRecord,
    compute_create_payload_sha256,
    derive_canonical_operation_identity,
)

_TERMINATED_STATUSES = {"FINISHED", "FAILED", "KILLED"}


class LocalSyntheticMLflowBackend:
    """Real SQLite-backed synthetic MLflow backend with 12-point reconciliation & replay safety."""

    def __init__(
        self,
        config: SyntheticMLflowConfig,
        *,
        fault_injector: Callable[[str, str], Exception | None] | None = None,
    ) -> None:
        self._config = config
        self._backend_identity = config.derive_backend_identity()
        self._fault_injector = fault_injector
        self._client: MlflowClient | None = None
        self._experiment_id: str | None = None
        self._store_uuid_tag_key = "ckd.store_backend_identity"

    @property
    def backend_identity(self) -> str:
        return self._backend_identity

    @property
    def experiment_namespace(self) -> str:
        return self._config.experiment_namespace

    @property
    def backend_experiment_id(self) -> str:
        if self._experiment_id is None:
            self.ensure_initialized()
        assert self._experiment_id is not None
        return self._experiment_id

    @property
    def client(self) -> MlflowClient:
        if self._client is None:
            self.ensure_initialized()
        assert self._client is not None
        return self._client

    def ensure_initialized(self) -> str:
        """Lazily initialize the isolated SQLite MLflow store and synthetic experiment."""
        if not self._config.enabled:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

        self._config.tracking_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._config.artifact_root.mkdir(parents=True, exist_ok=True)

        if self._client is None:
            self._client = MlflowClient(tracking_uri=self._config.tracking_uri)

        exp = self._client.get_experiment_by_name(self._config.experiment_namespace)
        if exp is None:
            self._experiment_id = self._client.create_experiment(
                name=self._config.experiment_namespace,
                artifact_location=self._config.artifact_location,
                tags={
                    "ckd.synthetic": "true",
                    "ckd.run_owner": self._config.run_owner,
                    self._store_uuid_tag_key: self._backend_identity,
                },
            )
        else:
            existing_id = dict(exp.tags or {}).get(self._store_uuid_tag_key)
            if existing_id is not None and existing_id != self._backend_identity:
                raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)
            self._experiment_id = exp.experiment_id
        return self._experiment_id

    def _maybe_inject(self, operation: str, op_id: str) -> None:
        if self._fault_injector is not None:
            exc = self._fault_injector(operation, op_id)
            if exc is not None:
                raise exc

    def _create_run_internal(
        self,
        *,
        op_id: str,
        tags: tuple[tuple[str, str], ...],
        run_name: str,
    ) -> SimulatedBackendResponse:
        try:
            exp_id = self.backend_experiment_id
        except Exception as exc:
            cls = classify_mlflow_outcome(exc, dispatched=False, operation="create_run")
            return SimulatedBackendResponse(
                status="DEFINITIVE_NO_SIDE_EFFECT",
                backend_experiment_id=None,
                backend_run_id=None,
                side_effect_applied_proof=False,
                diagnostic_code=cls.error_code,
            )

        tag_dict = dict(tags)
        try:
            self._maybe_inject("before_create_run", op_id)
            run = self.client.create_run(experiment_id=exp_id, tags=tag_dict, run_name=run_name)
            self._maybe_inject("after_create_run_lost_response", op_id)
            return SimulatedBackendResponse(
                status="CONFIRMED_SUCCESS",
                backend_experiment_id=exp_id,
                backend_run_id=run.info.run_id,
            )
        except Exception as exc:
            cls = classify_mlflow_outcome(exc, dispatched=True, operation="create_run")
            return SimulatedBackendResponse(
                status="UNKNOWN_OUTCOME",
                backend_experiment_id=exp_id,
                backend_run_id=None,
                diagnostic_code=cls.error_code,
            )

    def create_or_simulate_campaign_run(
        self,
        *,
        op_id: str,
        tags: tuple[tuple[str, str], ...],
        create_payload_sha256: str,
    ) -> SimulatedBackendResponse:
        return self._create_run_internal(op_id=op_id, tags=tags, run_name=f"campaign-{op_id}")

    def create_or_simulate_attempt_run(
        self,
        *,
        op_id: str,
        parent_run_id: str,
        tags: tuple[tuple[str, str], ...],
        create_payload_sha256: str,
    ) -> SimulatedBackendResponse:
        tag_map = dict(tags)
        tag_map["mlflow.parentRunId"] = parent_run_id
        return self._create_run_internal(
            op_id=op_id,
            tags=tuple(tag_map.items()),
            run_name=f"attempt-{op_id}",
        )

    def search_runs_by_op_id(
        self,
        *,
        experiment_namespace: str,
        op_id: str,
        page_token: str | None = None,
        max_results: int | None = None,
    ) -> LookupPage:
        """All-view bounded search across ACTIVE and DELETED runs by ckd.op_id."""
        if experiment_namespace != self._config.experiment_namespace:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)

        exp_id = self.backend_experiment_id
        limit = min(max_results or self._config.max_items_per_page, self._config.max_items_per_page)
        runs = self.client.search_runs(
            experiment_ids=[exp_id],
            filter_string=f"tags.`ckd.op_id` = '{op_id}'",
            run_view_type=ViewType.ALL,
            max_results=limit,
            page_token=page_token,
        )
        items: list[DiscoveredRunCandidate] = []
        for r in runs:
            tdict = dict(r.data.tags or {})
            items.append(
                DiscoveredRunCandidate(
                    backend_identity=self._backend_identity,
                    experiment_namespace=experiment_namespace,
                    backend_experiment_id=r.info.experiment_id,
                    backend_run_id=r.info.run_id,
                    parent_backend_run_id=tdict.get("mlflow.parentRunId"),
                    tags=tuple(sorted(tdict.items())),
                )
            )
        raw_tok = getattr(runs, "token", None)
        next_tok = raw_tok.decode("utf-8") if isinstance(raw_tok, (bytes, bytearray)) else raw_tok
        return LookupPage(items=tuple(items), next_page_token=next_tok, truncated=bool(next_tok))

    def reconcile_operation_12_point(
        self,
        *,
        operation: OperationRecord,
        expected_parent_run_id: str | None = None,
    ) -> tuple[TrackingOutcome, DiscoveredRunCandidate | None, TrackingErrorCode | None]:
        """Bounded all-view reconciliation applying exact 12-point identity checks."""
        discovered: list[DiscoveredRunCandidate] = []
        page_token: str | None = None
        for _ in range(self._config.max_pages_per_lookup):
            try:
                page = self.search_runs_by_op_id(
                    experiment_namespace=operation.experiment_namespace,
                    op_id=operation.op_id,
                    page_token=page_token,
                    max_results=self._config.max_items_per_page,
                )
            except Exception as exc:
                cls = classify_mlflow_outcome(exc, dispatched=True, operation="search_runs")
                return cls.outcome, None, cls.error_code
            discovered.extend(page.items)
            if not page.next_page_token:
                break
            page_token = page.next_page_token
        else:
            # Pagination limit reached before exhausting pages -> never proves absence
            return TrackingOutcome.UNKNOWN_OUTCOME, None, TrackingErrorCode.TRK_LOOKUP_INCOMPLETE

        if len(discovered) == 0:
            # Zero matches after an uncertain dispatch never proves non-creation
            return TrackingOutcome.UNKNOWN_OUTCOME, None, TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS
        if len(discovered) > 1:
            return TrackingOutcome.CONFLICT, None, TrackingErrorCode.TRK_IDENTITY_CONFLICT

        cand = discovered[0]
        check = verify_candidate_identity_12_point(
            candidate=cand,
            operation=operation,
            expected_backend_experiment_id=self.backend_experiment_id,
            expected_parent_run_id=expected_parent_run_id,
            expected_run_owner=self._config.run_owner,
        )
        if not check.passed:
            return TrackingOutcome.CONFLICT, None, check.error_code
        return TrackingOutcome.CONFIRMED_SUCCESS, cand, None

    def log_params_idempotent(self, run_id: str, params: dict[str, Any]) -> TrackingOutcome:
        """Log immutable parameters; identical replay skips, conflicting value returns CONFLICT."""
        run = self.client.get_run(run_id)
        existing = dict(run.data.params or {})
        to_write: list[Param] = []
        for k, v in sorted(params.items()):
            sv = str(v)
            if k in existing:
                if existing[k] != sv:
                    return TrackingOutcome.CONFLICT
                continue
            to_write.append(Param(k, sv))
        if to_write:
            self.client.log_batch(run_id=run_id, metrics=[], params=to_write, tags=[])
        return TrackingOutcome.CONFIRMED_SUCCESS

    def log_metrics_idempotent(
        self,
        run_id: str,
        metrics: dict[str, float | None],
        *,
        step: int = 0,
        timestamp_ms: int = 1700000000000,
    ) -> TrackingOutcome:
        """Log deterministic metrics omitting None, rejecting non-finite, avoiding duplicate rows."""
        to_write: list[Metric] = []
        items = metrics.items() if isinstance(metrics, dict) else metrics
        for k, v in sorted(items):
            if v is None:
                continue
            fv = float(v)
            if not math.isfinite(fv):
                raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
            hist = self.client.get_metric_history(run_id, k)
            same = [m for m in hist if m.step == step and m.timestamp == timestamp_ms]
            if same:
                if any(not math.isclose(m.value, fv, rel_tol=0.0, abs_tol=1e-12) for m in same):
                    return TrackingOutcome.CONFLICT
                continue
            to_write.append(Metric(k, fv, timestamp_ms, step))
        if to_write:
            self.client.log_batch(run_id=run_id, metrics=to_write, params=[], tags=[])
        return TrackingOutcome.CONFIRMED_SUCCESS

    def set_tags_preserving_identity(
        self,
        run_id: str,
        tags: dict[str, str],
        *,
        immutable_keys: frozenset[str] = frozenset(),
    ) -> TrackingOutcome:
        """Write tags while treating identity tags as strictly immutable."""
        run = self.client.get_run(run_id)
        existing = dict(run.data.tags or {})
        to_write: list[RunTag] = []
        for k, v in sorted(tags.items()):
            sv = str(v)
            if k in immutable_keys and k in existing and existing[k] != sv:
                return TrackingOutcome.CONFLICT
            if existing.get(k) != sv:
                to_write.append(RunTag(k, sv))
        if to_write:
            self.client.log_batch(run_id=run_id, metrics=[], params=[], tags=to_write)
        return TrackingOutcome.CONFIRMED_SUCCESS

    def set_terminated_idempotent(self, run_id: str, status: str) -> TrackingOutcome:
        """Idempotent terminal status update; rejects contradictory terminal states."""
        if status not in _TERMINATED_STATUSES:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)
        run = self.client.get_run(run_id)
        cur = run.info.status
        if cur in _TERMINATED_STATUSES:
            if cur == status:
                return TrackingOutcome.CONFIRMED_SUCCESS
            return TrackingOutcome.CONFLICT
        self.client.set_terminated(run_id, status=status)
        return TrackingOutcome.CONFIRMED_SUCCESS


class LocalSyntheticMLflowAdapter:
    """TrackingPort implementation backed by LocalSyntheticMLflowBackend."""

    def __init__(self, backend: LocalSyntheticMLflowBackend) -> None:
        self._backend = backend
        self._campaign_run_ids: dict[str, str] = {}

    def record_campaign_metadata(self, metadata: CampaignMetadataProjection) -> TrackingOperationResult:
        if not self._backend._config.enabled:
            return TrackingOperationResult(
                outcome=TrackingOutcome.NOT_SUBMITTED,
                diagnostic=build_safe_diagnostic(
                    TrackingErrorCode.TRK_CONFIG_INVALID,
                    severity=TrackingSeverity.INFO,
                    retry_class=TrackingOutcome.NOT_SUBMITTED,
                ),
                recorded_count=0,
            )
        op = derive_canonical_operation_identity(
            backend_identity=self._backend.backend_identity,
            experiment_namespace=self._backend.experiment_namespace,
            scope="CAMPAIGN",
            campaign_id=metadata.campaign_id,
            experiment_id="",
            attempt=0,
            op_type="CREATE_CAMPAIGN_RUN",
            immutable_seq=0,
        )
        payload_sha = compute_create_payload_sha256(metadata)
        tags = build_synthetic_tags_for_operation(
            identity=op,
            create_payload_sha256=payload_sha,
            run_owner=self._backend._config.run_owner,
        )
        expected_tags = dict(tags)
        existing_run_id = self._campaign_run_ids.get(metadata.campaign_id)
        if existing_run_id is not None and hasattr(self._backend, "client"):
            try:
                cached = self._backend.client.get_run(existing_run_id)
                c_tags = cached.data.tags
                if any(c_tags.get(k) != v for k, v in expected_tags.items() if k in ("ckd.op_id", "ckd.campaign_id", "ckd.scope", "ckd.run_owner", "ckd.synthetic", "ckd.create_payload_sha256")):
                    return TrackingOperationResult(
                        outcome=TrackingOutcome.CONFLICT,
                        diagnostic=build_safe_diagnostic(
                            TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                            severity=TrackingSeverity.ERROR,
                            retry_class=TrackingOutcome.CONFLICT,
                        ),
                        recorded_count=0,
                    )
            except Exception:
                # Stale/missing cached run ID: clear and reconcile from backend below
                self._campaign_run_ids.pop(metadata.campaign_id, None)
                existing_run_id = None
        if existing_run_id is None and hasattr(self._backend, "client") and hasattr(self._backend, "backend_experiment_id"):
            found = self._backend.client.search_runs(
                [self._backend.backend_experiment_id],
                filter_string=f"tags.`ckd.op_id` = '{op.op_id}'",
                run_view_type=ViewType.ALL,
            )
            if len(found) == 1:
                cand_tags = found[0].data.tags
                if any(cand_tags.get(k) != v for k, v in expected_tags.items() if k in ("ckd.op_id", "ckd.campaign_id", "ckd.scope", "ckd.run_owner", "ckd.synthetic", "ckd.create_payload_sha256")):
                    return TrackingOperationResult(
                        outcome=TrackingOutcome.CONFLICT,
                        diagnostic=build_safe_diagnostic(
                            TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                            severity=TrackingSeverity.ERROR,
                            retry_class=TrackingOutcome.CONFLICT,
                        ),
                        recorded_count=0,
                    )
                existing_run_id = found[0].info.run_id
                self._campaign_run_ids[metadata.campaign_id] = existing_run_id
            elif len(found) > 1:
                return TrackingOperationResult(
                    outcome=TrackingOutcome.CONFLICT,
                    diagnostic=build_safe_diagnostic(
                        TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                        severity=TrackingSeverity.ERROR,
                        retry_class=TrackingOutcome.CONFLICT,
                    ),
                    recorded_count=0,
                )
        if existing_run_id is not None:
            backend_run_id = existing_run_id
        else:
            resp = self._backend.create_or_simulate_campaign_run(
                op_id=op.op_id,
                tags=tags,
                create_payload_sha256=payload_sha,
            )
            if resp.status != "CONFIRMED_SUCCESS" or resp.backend_run_id is None:
                return TrackingOperationResult(
                    outcome=TrackingOutcome(resp.status),
                    diagnostic=build_safe_diagnostic(
                        resp.diagnostic_code or TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
                        severity=TrackingSeverity.WARNING,
                        retry_class=TrackingOutcome(resp.status),
                    ),
                    recorded_count=0,
                )
            backend_run_id = resp.backend_run_id
            self._campaign_run_ids[metadata.campaign_id] = backend_run_id
        dto_tags_t, dto_params_t = metadata.to_tags_and_params()
        dto_tags = dict(dto_tags_t)
        dto_params = dict(dto_params_t)
        p_out = self._backend.log_params_idempotent(backend_run_id, dto_params)
        t_out = self._backend.set_tags_preserving_identity(
            backend_run_id,
            dto_tags,
            immutable_keys=frozenset(dict(tags).keys()),
        )
        if TrackingOutcome.CONFLICT in (p_out, t_out):
            return TrackingOperationResult(
                outcome=TrackingOutcome.CONFLICT,
                diagnostic=build_safe_diagnostic(
                    TrackingErrorCode.TRK_PARAM_CONFLICT if p_out == TrackingOutcome.CONFLICT else TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                    severity=TrackingSeverity.ERROR,
                    retry_class=TrackingOutcome.CONFLICT,
                ),
                recorded_count=0,
            )
        return TrackingOperationResult(
            outcome=TrackingOutcome.CONFIRMED_SUCCESS,
            diagnostic=None,
            recorded_count=len(dto_params) + len(dto_tags),
        )

    def record_attempt_payload(self, payload: AttemptTrackingPayload) -> TrackingOperationResult:
        if not self._backend._config.enabled:
            return TrackingOperationResult(
                outcome=TrackingOutcome.NOT_SUBMITTED,
                diagnostic=build_safe_diagnostic(
                    TrackingErrorCode.TRK_CONFIG_INVALID,
                    severity=TrackingSeverity.INFO,
                    retry_class=TrackingOutcome.NOT_SUBMITTED,
                ),
                recorded_count=0,
            )
        cid = payload.attempt.campaign_id
        parent_run_id = self._campaign_run_ids.get(cid)
        if parent_run_id is None:
            return TrackingOperationResult(
                outcome=TrackingOutcome.NOT_SUBMITTED,
                diagnostic=build_safe_diagnostic(
                    TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                    severity=TrackingSeverity.ERROR,
                    retry_class=TrackingOutcome.NOT_SUBMITTED,
                ),
                recorded_count=0,
            )
        op = derive_canonical_operation_identity(
            backend_identity=self._backend.backend_identity,
            experiment_namespace=self._backend.experiment_namespace,
            scope="ATTEMPT",
            campaign_id=cid,
            experiment_id=payload.attempt.experiment_id,
            attempt=payload.attempt.attempt,
            op_type="CREATE_ATTEMPT_RUN",
            immutable_seq=0,
        )
        payload_sha = compute_create_payload_sha256(payload)
        tags = build_synthetic_tags_for_operation(
            identity=op,
            create_payload_sha256=payload_sha,
            parent_run_id=parent_run_id,
            run_owner=self._backend._config.run_owner,
        )
        resp = None
        existing_att_run_id = None
        expected_att_tags = dict(tags)
        if hasattr(self._backend, "client") and hasattr(self._backend, "backend_experiment_id"):
            found_att = self._backend.client.search_runs(
                [self._backend.backend_experiment_id],
                filter_string=f"tags.`ckd.op_id` = '{op.op_id}'",
                run_view_type=ViewType.ALL,
            )
            if len(found_att) == 1:
                a_tags = found_att[0].data.tags
                if any(a_tags.get(k) != v for k, v in expected_att_tags.items() if k in ("ckd.op_id", "ckd.campaign_id", "ckd.scope", "ckd.run_owner", "ckd.synthetic", "ckd.create_payload_sha256", "mlflow.parentRunId")):
                    return TrackingOperationResult(
                        outcome=TrackingOutcome.CONFLICT,
                        diagnostic=build_safe_diagnostic(
                            TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                            severity=TrackingSeverity.ERROR,
                            retry_class=TrackingOutcome.CONFLICT,
                        ),
                        recorded_count=0,
                    )
                existing_att_run_id = found_att[0].info.run_id
            elif len(found_att) > 1:
                return TrackingOperationResult(
                    outcome=TrackingOutcome.CONFLICT,
                    diagnostic=build_safe_diagnostic(
                        TrackingErrorCode.TRK_IDENTITY_CONFLICT,
                        severity=TrackingSeverity.ERROR,
                        retry_class=TrackingOutcome.CONFLICT,
                    ),
                    recorded_count=0,
                )
        if existing_att_run_id is not None:
            from agent.tracking.reconciler import SimulatedBackendResponse as _SBR

            resp = _SBR(status="CONFIRMED_SUCCESS", backend_run_id=existing_att_run_id, diagnostic_code=None)
        else:
            resp = self._backend.create_or_simulate_attempt_run(
                op_id=op.op_id,
                parent_run_id=parent_run_id,
                tags=tags,
                create_payload_sha256=payload_sha,
            )
        if resp.status != "CONFIRMED_SUCCESS" or resp.backend_run_id is None:
            return TrackingOperationResult(
                outcome=TrackingOutcome(resp.status),
                diagnostic=build_safe_diagnostic(
                    resp.diagnostic_code or TrackingErrorCode.TRK_SUBMIT_AMBIGUOUS,
                    severity=TrackingSeverity.WARNING,
                    retry_class=TrackingOutcome(resp.status),
                ),
                recorded_count=0,
            )

        id_tags_t, id_params_t = payload.attempt.to_tags_and_params()
        req_params = dict(payload.requested_hyperparameters.to_params())
        res_params = dict(payload.resolved_hyperparameters.to_params()) if payload.resolved_hyperparameters is not None else {}
        all_params = {**dict(id_params_t), **req_params, **res_params}
        life_tags = dict(payload.lifecycle_status.to_tags()) if payload.lifecycle_status is not None else {}
        all_tags = {**dict(id_tags_t), **life_tags}
        if payload.artifact_reference is not None:
            all_tags.update(dict(payload.artifact_reference.to_tags()))

        p_out = self._backend.log_params_idempotent(resp.backend_run_id, all_params)
        t_out = self._backend.set_tags_preserving_identity(
            resp.backend_run_id,
            all_tags,
            immutable_keys=frozenset(dict(tags).keys()),
        )
        m_count = 0
        m_out = TrackingOutcome.CONFIRMED_SUCCESS
        if payload.pooled_oof_metrics is not None:
            m_dict = dict(payload.pooled_oof_metrics.to_metrics())
            m_out = self._backend.log_metrics_idempotent(resp.backend_run_id, m_dict, step=0)
            m_count = sum(1 for v in m_dict.values() if v is not None)

        if TrackingOutcome.CONFLICT in (p_out, t_out, m_out):
            return TrackingOperationResult(
                outcome=TrackingOutcome.CONFLICT,
                diagnostic=build_safe_diagnostic(
                    TrackingErrorCode.TRK_PARAM_CONFLICT,
                    severity=TrackingSeverity.ERROR,
                    retry_class=TrackingOutcome.CONFLICT,
                ),
                recorded_count=0,
            )
        return TrackingOperationResult(
            outcome=TrackingOutcome.CONFIRMED_SUCCESS,
            diagnostic=None,
            recorded_count=len(all_params) + len(all_tags) + m_count,
        )
