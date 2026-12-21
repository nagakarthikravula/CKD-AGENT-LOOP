"""Constructive deny-by-default Stage 12.1 privacy projection builders (zero blacklist serialization)."""

from __future__ import annotations

import math
import re
from typing import Any

from pydantic import ValidationError

from agent.config import AgentConfig, ExecutionMode
from agent.tracking.errors import (
    TrackingDeferredOperationError,
    TrackingErrorCode,
    TrackingOutcome,
    TrackingPrivacyError,
)
from agent.tracking.models import (
    ArtifactReferenceProjection,
    AttemptIdentityProjection,
    AttemptTrackingPayload,
    CVSummaryMetricsProjection,
    CampaignMetadataProjection,
    FoldMetricProjection,
    MAX_TRACKING_KEY_LENGTH,
    MAX_TRACKING_PARAM_LENGTH,
    MAX_TRACKING_TAG_LENGTH,
    METRIC_NAMES,
    PooledOOFMetricsProjection,
    RequestedDummyHyperparams,
    RequestedHyperparamsProjection,
    RequestedLogRegHyperparams,
    RequestedRFHyperparams,
    RequestedXGBHyperparams,
    ResolvedDummyHyperparams,
    ResolvedHyperparamsProjection,
    ResolvedLogRegHyperparams,
    ResolvedRFHyperparams,
    ResolvedXGBHyperparams,
    TrackingLifecycleStatusProjection,
)
from shared.schemas import (
    ArtifactManifest,
    CVSummary,
    CandidateExecutionStatus,
    CandidateResult,
    EvaluationScope,
    ExperimentRequest,
    FoldMetrics,
    MetricsReport,
    revalidate_candidate_result,
    revalidate_experiment_request,
)
from shared.validators import validate_artifact_uri

_CREDENTIAL_PATTERN = re.compile(
    r"(?i)(?:[a-z][a-z0-9+.-]*://[^\s/@]+:[^\s/@]*@|bearer\s+[a-z0-9._~+/=-]+|sk-[a-z0-9]{16,}|ghp_[a-z0-9]{16,})"
)
_ABS_PATH_PATTERN = re.compile(
    r"(?i)(?:^[a-z]:[\\/]|^\\\\|^//|^/(?:etc|usr|var|home|root|tmp|opt|users|projects)\b|file://|mlflow-artifacts://|https?://|postgresql://|sqlite://|(?:^|[\\/])\.\.(?:[\\/]|$))"
)
_CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x1f\x7f]")


def _check_safe_string(value: Any, *, max_len: int, is_tag: bool = False) -> str:
    if type(value) is not str:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    if _CONTROL_CHAR_PATTERN.search(value):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    if len(value) > max_len:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_LIMIT_EXCEEDED)
    if _CREDENTIAL_PATTERN.search(value):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    if _ABS_PATH_PATTERN.search(value):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    if is_tag and len(value) > MAX_TRACKING_TAG_LENGTH:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_LIMIT_EXCEEDED)
    return value


def validate_kv_pairs_limits(
    pairs: tuple[tuple[str, str], ...],
    *,
    is_tag: bool,
) -> tuple[tuple[str, str], ...]:
    """Validate portable key/value length and string safety limits without silent truncation."""

    val_limit = MAX_TRACKING_TAG_LENGTH if is_tag else MAX_TRACKING_PARAM_LENGTH
    for k, v in pairs:
        _check_safe_string(k, max_len=MAX_TRACKING_KEY_LENGTH, is_tag=False)
        _check_safe_string(v, max_len=val_limit, is_tag=is_tag)
    return pairs


def _check_strict_exact_type(obj: Any, expected_cls: type) -> None:
    if type(obj) is not expected_cls:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    extras = getattr(obj, "model_extra", None)
    if extras:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    allowed_fields = set(expected_cls.model_fields.keys())
    if set(getattr(obj, "__dict__", {}).keys()) - allowed_fields:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)


def project_campaign_metadata(
    config: AgentConfig,
    *,
    campaign_id: str,
) -> CampaignMetadataProjection:
    """Construct CampaignMetadataProjection directly from validated AgentConfig + campaign_id."""

    _check_strict_exact_type(config, AgentConfig)
    # Revalidate via model_validate(model_dump()) to reject model_construct / mutated objects.
    try:
        checked_cfg = AgentConfig.model_validate(config.model_dump(mode="python"))
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID) from exc

    if checked_cfg.project.execution_mode != ExecutionMode.MOCK:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_CONFIG_INVALID)

    cid = _check_safe_string(campaign_id, max_len=128, is_tag=True)
    dse = checked_cfg.dataset_and_evaluation
    ep = _check_safe_string(dse.evaluation_protocol_version, max_len=64, is_tag=False)
    tp = _check_safe_string(dse.training_protocol_version, max_len=64, is_tag=False)

    try:
        proj = CampaignMetadataProjection(
            campaign_id=cid,
            execution_mode="mock",
            tracking_scope="synthetic_mock",
            dataset_version=dse.dataset_version,
            feature_schema_version=dse.feature_schema_version,
            feature_bundle=dse.feature_bundle,
            evaluation_protocol_version=ep,
            training_protocol_version=tp,
            preprocessing_profile=dse.preprocessing_profile,
            calibration_method=dse.calibration_method,
            decision_threshold=dse.decision_threshold,
            random_seed=dse.random_seed,
            cv_folds=dse.cv_folds,
        )
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc

    tags, params = proj.to_tags_and_params()
    validate_kv_pairs_limits(tags, is_tag=True)
    validate_kv_pairs_limits(params, is_tag=False)
    return proj


def _project_requested_hp(model_type: str, raw_hp: Any) -> RequestedHyperparamsProjection:
    if not hasattr(raw_hp, "items"):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    hp = dict(raw_hp.items())
    # Reject unknown keys explicitly before constructing typed model.
    builders: dict[str, tuple[type, frozenset[str]]] = {
        "dummy_prior": (RequestedDummyHyperparams, frozenset({"strategy"})),
        "logistic_regression": (RequestedLogRegHyperparams, frozenset({"C", "penalty", "class_weight"})),
        "random_forest": (
            RequestedRFHyperparams,
            frozenset({"n_estimators", "max_depth", "min_samples_split", "min_samples_leaf", "max_features", "class_weight"}),
        ),
        "xgboost": (
            RequestedXGBHyperparams,
            frozenset({"n_estimators", "max_depth", "learning_rate", "subsample", "colsample_bytree", "min_child_weight", "reg_lambda", "scale_pos_weight"}),
        ),
    }
    if model_type not in builders:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    cls, required = builders[model_type]
    if set(hp.keys()) != required:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    try:
        proj = cls(**{k: hp[k] for k in sorted(required)})
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc
    validate_kv_pairs_limits(proj.to_params(), is_tag=False)
    return proj


def _project_resolved_hp(model_type: str, raw_hp: Any) -> ResolvedHyperparamsProjection:
    if not hasattr(raw_hp, "items"):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    hp = dict(raw_hp.items())
    # Explicitly strip ONLY n_jobs if present as runtime resource control? NO — reject unknown/unexpected keys
    # EXCEPT n_jobs which is explicitly excluded from tracking projection (never serialized!).
    allowed_input_extras = {"random_forest": frozenset({"n_jobs"}), "xgboost": frozenset({"n_jobs"})}
    builders: dict[str, tuple[type, frozenset[str]]] = {
        "dummy_prior": (ResolvedDummyHyperparams, frozenset({"strategy"})),
        "logistic_regression": (
            ResolvedLogRegHyperparams,
            frozenset({"C", "penalty", "solver", "max_iter", "class_weight", "random_state"}),
        ),
        "random_forest": (
            ResolvedRFHyperparams,
            frozenset({"n_estimators", "max_depth", "min_samples_split", "min_samples_leaf", "max_features", "class_weight", "random_state", "bootstrap"}),
        ),
        "xgboost": (
            ResolvedXGBHyperparams,
            frozenset({
                "n_estimators", "max_depth", "learning_rate", "subsample", "colsample_bytree",
                "min_child_weight", "gamma", "reg_alpha", "reg_lambda", "scale_pos_weight",
                "random_state", "tree_method", "eval_metric", "objective", "device",
            }),
        ),
    }
    if model_type not in builders:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    cls, required = builders[model_type]
    extras = allowed_input_extras.get(model_type, frozenset())
    keys = set(hp.keys())
    if not required.issubset(keys) or not keys.issubset(required | extras):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    try:
        proj = cls(**{k: hp[k] for k in sorted(required)})
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc
    validate_kv_pairs_limits(proj.to_params(), is_tag=False)
    return proj


def _project_pooled_metrics(report: MetricsReport) -> PooledOOFMetricsProjection:
    if report.evaluation_scope != EvaluationScope.DEVELOPMENT_CV_OOF:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    try:
        proj = PooledOOFMetricsProjection(**{m: getattr(report, m) for m in METRIC_NAMES})
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc
    for k, v in proj.to_metrics():
        _check_safe_string(k, max_len=MAX_TRACKING_KEY_LENGTH)
        if not math.isfinite(v):
            raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    return proj


def _project_fold_metrics(folds: tuple[FoldMetrics, ...]) -> tuple[FoldMetricProjection, ...]:
    if len(folds) != 5:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    out: list[FoldMetricProjection] = []
    for fm in folds:
        if fm.metrics.evaluation_scope != EvaluationScope.DEVELOPMENT_CV_FOLD:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
        try:
            proj = FoldMetricProjection(
                fold_index=fm.fold_index,
                **{m: getattr(fm.metrics, m) for m in METRIC_NAMES},
            )
        except (ValidationError, ValueError, TypeError) as exc:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc
        out.append(proj)
    out.sort(key=lambda item: item.fold_index)
    if [item.fold_index for item in out] != [0, 1, 2, 3, 4]:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)
    return tuple(out)


def _project_cv_summary(summary: CVSummary) -> CVSummaryMetricsProjection:
    kwargs: dict[str, Any] = {}
    for m in METRIC_NAMES:
        kwargs[f"{m}_mean"] = getattr(summary, f"{m}_mean")
        kwargs[f"{m}_std"] = getattr(summary, f"{m}_std")
        kwargs[f"{m}_defined_folds"] = getattr(summary, f"{m}_defined_folds")
    try:
        return CVSummaryMetricsProjection(**kwargs)
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc


def project_artifact_reference(
    manifest: ArtifactManifest,
    *,
    expected_campaign_id: str,
    expected_experiment_id: str,
    expected_attempt: int,
) -> ArtifactReferenceProjection:
    """Project strictly the 10 reference-only artifact metadata fields (lexical check only)."""

    _check_strict_exact_type(manifest, ArtifactManifest)
    try:
        checked = ArtifactManifest.model_validate(manifest.model_dump(mode="python"))
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc

    if (
        checked.campaign_id != expected_campaign_id
        or checked.experiment_id != expected_experiment_id
        or checked.attempt != expected_attempt
    ):
        raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)

    for uri, filename in (
        (checked.artifact_uri, "pipeline.joblib"),
        (checked.manifest_uri, "manifest.json"),
        (checked.provenance_uri, "provenance.json"),
    ):
        _check_safe_string(uri, max_len=MAX_TRACKING_TAG_LENGTH, is_tag=True)
        try:
            validate_artifact_uri(
                uri,
                campaign_id=expected_campaign_id,
                experiment_id=expected_experiment_id,
                attempt=expected_attempt,
                filename=filename,
            )
        except ValueError as exc:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc

    try:
        proj = ArtifactReferenceProjection(
            artifact_id=checked.artifact_id,
            artifact_uri=checked.artifact_uri,
            manifest_uri=checked.manifest_uri,
            provenance_uri=checked.provenance_uri,
            serialization_format=checked.serialization_format,
            artifact_sha256=checked.artifact_sha256,
            artifact_size_bytes=checked.artifact_size_bytes,
            provenance_sha256=checked.provenance_sha256,
            dataset_fingerprint=checked.dataset_fingerprint,
            split_manifest_id=checked.split_manifest_id,
        )
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc

    validate_kv_pairs_limits(proj.to_tags(), is_tag=True)
    return proj


def project_attempt_payload(
    config: AgentConfig,
    request: ExperimentRequest,
    result: CandidateResult | None = None,
) -> AttemptTrackingPayload:
    """Construct an immutable AttemptTrackingPayload strictly from validated Shared V4 contracts.

    Revalidates incoming objects to resist model_construct/mutation bypasses. Never emits
    CandidateResult.mlflow_run_id, validation_metrics, predictions, labels, or raw dicts.
    """

    _check_strict_exact_type(request, ExperimentRequest)
    try:
        checked_req = revalidate_experiment_request(request)
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc

    campaign_proj = project_campaign_metadata(config, campaign_id=checked_req.campaign_id)
    req_hp_proj = _project_requested_hp(checked_req.model_type.value, checked_req.hyperparameters)

    res_hp_proj: ResolvedHyperparamsProjection | None = None
    pooled_proj: PooledOOFMetricsProjection | None = None
    fold_projs: tuple[FoldMetricProjection, ...] = ()
    summary_proj: CVSummaryMetricsProjection | None = None
    art_proj: ArtifactReferenceProjection | None = None
    status_proj: TrackingLifecycleStatusProjection | None = None
    artifact_id: str | None = None

    if result is not None:
        _check_strict_exact_type(result, CandidateResult)
        try:
            checked_res = revalidate_candidate_result(result)
        except (ValidationError, ValueError, TypeError) as exc:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc

        # Strict cross-object identity binding
        if (
            checked_res.campaign_id != checked_req.campaign_id
            or checked_res.run_id != checked_req.run_id
            or checked_res.experiment_id != checked_req.experiment_id
            or checked_res.attempt != checked_req.attempt
            or checked_res.model_type != checked_req.model_type
        ):
            raise TrackingPrivacyError(TrackingErrorCode.TRK_IDENTITY_CONFLICT)

        # Reject empirical validation_metrics explicitly if present on CandidateResult
        if checked_res.validation_metrics is not None:
            raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED)

        if checked_res.status == CandidateExecutionStatus.SUCCESS:
            if checked_res.resolved_hyperparameters:
                res_hp_proj = _project_resolved_hp(
                    checked_res.model_type.value,
                    checked_res.resolved_hyperparameters,
                )
            if checked_res.cv_metrics is not None:
                pooled_proj = _project_pooled_metrics(checked_res.cv_metrics)
            if checked_res.fold_metrics is not None:
                fold_projs = _project_fold_metrics(checked_res.fold_metrics)
            if checked_res.cv_summary is not None:
                summary_proj = _project_cv_summary(checked_res.cv_summary)
            if checked_res.artifact_manifest is not None:
                art_proj = project_artifact_reference(
                    checked_res.artifact_manifest,
                    expected_campaign_id=checked_req.campaign_id,
                    expected_experiment_id=checked_req.experiment_id,
                    expected_attempt=checked_req.attempt,
                )
                artifact_id = art_proj.artifact_id
            status_proj = TrackingLifecycleStatusProjection(
                authoritative_state="SUCCEEDED",
                mlflow_terminal_status="FINISHED",
            )
        else:
            status_proj = TrackingLifecycleStatusProjection(
                authoritative_state="FAILED",
                mlflow_terminal_status="FAILED",
            )

    try:
        attempt_proj = AttemptIdentityProjection(
            campaign_id=checked_req.campaign_id,
            session_run_id=checked_req.run_id,
            experiment_id=checked_req.experiment_id,
            attempt=checked_req.attempt,
            model_type=checked_req.model_type.value,
            optuna_trial_number=checked_req.optuna_trial_number,
            artifact_id=artifact_id,
        )
        validate_kv_pairs_limits(attempt_proj.to_tags_and_params()[0], is_tag=True)
        validate_kv_pairs_limits(attempt_proj.to_tags_and_params()[1], is_tag=False)
        return AttemptTrackingPayload(
            campaign=campaign_proj,
            attempt=attempt_proj,
            requested_hyperparameters=req_hp_proj,
            resolved_hyperparameters=res_hp_proj,
            pooled_oof_metrics=pooled_proj,
            fold_metrics=fold_projs,
            cv_summary_metrics=summary_proj,
            artifact_reference=art_proj,
            lifecycle_status=status_proj,
        )
    except (ValidationError, ValueError, TypeError) as exc:
        raise TrackingPrivacyError(TrackingErrorCode.TRK_PRIVACY_REJECTED) from exc


def reject_deferred_terminal_observation(*args: Any, **kwargs: Any) -> None:
    """Explicitly deny deferred Stage 12.4 public terminal observation emission in Stage 12.1."""

    raise TrackingDeferredOperationError()


def reject_deferred_audit_event_export(*args: Any, **kwargs: Any) -> None:
    """Explicitly deny deferred Stage 12.4 authoritative audit event export in Stage 12.1."""

    raise TrackingDeferredOperationError()
