"""Phase 5 grouped CV + fold-specific preprocessing orchestration (`v2-sgkf5-dev-1.0` / `v2-train-pipeline-1.0`).

Addresses Phase 4 qualifications within Phase 5:
- Q01: `load_phase5_authorized_research_dataset` exposes NO caller overrides for
  repo root, dataset path, raw SHA-256/size, canonical fingerprint, or schema verification.
- Q02: Populates `access_telemetry` distinguishing pre-access rejection, read failure,
  post-read validation failure, and validated execution.
- Q03: Verifies and surfaces explicit SHA-256/size identities for `development.yaml`,
  `feature_schema.json`, `feature_dictionary.csv`, and `target_schema.json`.
"""

from __future__ import annotations

import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

from ml.config import AUTHORIZED_DEV_DATASET_RELPATH, EXPECTED_RAW_TRAIN_SHA256
from ml.cross_validation import (
    CV_PROTOCOL_VERSION,
    build_grouped_cv_splits,
    validate_grouped_cv_splits,
    verify_grouped_cv_reproducibility,
)
from ml.data_access import MAX_SOURCE_FILE_BYTES
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.preprocessing import (
    PREPROCESSING_PROTOCOL_VERSION,
    PreprocessingProfile,
    prepare_fold,
)
from ml.research_dataset import (
    EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    RESEARCH_DATASET_SCOPE,
    RESEARCH_PROVENANCE_MODE,
    ResearchDatasetContext,
    init_access_telemetry,
    load_research_development_dataset,
    verify_schema_and_config_identities,
)
from ml.runtime_boundary import compute_file_sha256_bounded

_REPO_ROOT = Path(__file__).resolve().parent.parent


def load_phase5_authorized_research_dataset(
    *,
    research_mode_enabled: bool = False,
    actual_data_authorized: bool = False,
    authorization_reference: str | None = None,
    verification_pass_label: str = "PHASE5_PASS_1",
    access_telemetry: dict[str, Any] | None = None,
) -> ResearchDatasetContext:
    """Locked Phase 5 actual V2 training dataset loader (Q01: zero path/hash/schema overrides)."""
    telem = access_telemetry if access_telemetry is not None else init_access_telemetry()
    ctx = load_research_development_dataset(
        project_root=_REPO_ROOT,
        config_relpath="configs/ml/development.yaml",
        research_mode_enabled=research_mode_enabled,
        actual_data_authorized=actual_data_authorized,
        authorization_reference=authorization_reference,
        dataset_scope=RESEARCH_DATASET_SCOPE,
        dataset_relative_path=AUTHORIZED_DEV_DATASET_RELPATH,
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
        expected_size_bytes=EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
        expected_canonical_fingerprint=EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
        verification_pass_label=verification_pass_label,
        verify_source_schemas=True,
        access_telemetry=telem,
    )
    if ctx.provenance_mode != RESEARCH_PROVENANCE_MODE or ctx.production_lineage_eligible is not False:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Phase 5 actual dataset preparation requires LOCAL_SUPERVISED_RESEARCH_ONLY non-production provenance.",
        )
    return ctx


def verify_distinct_fitted_preprocessors(fitted_preprocessors: list[Any]) -> dict[str, Any]:
    """Verify live object-identity independence across all fitted pipelines without ID reuse (P5-OBS-01)."""
    from sklearn.pipeline import Pipeline
    from sklearn.utils.validation import check_is_fitted

    expected = len(fitted_preprocessors)
    for idx, pipe in enumerate(fitted_preprocessors):
        if not isinstance(pipe, Pipeline):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                f"Fitted preprocessor at position {idx} is not a Pipeline instance.",
            )
        try:
            check_is_fitted(pipe)
        except Exception:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                f"Preprocessor at position {idx} is not fitted cleanly.",
            ) from None

    for i in range(expected):
        p_i = fitted_preprocessors[i]
        ct_i = p_i.named_steps.get("column_transformer")
        vt_i = p_i.named_steps.get("constant_filter")
        for j in range(i + 1, expected):
            p_j = fitted_preprocessors[j]
            ct_j = p_j.named_steps.get("column_transformer")
            vt_j = p_j.named_steps.get("constant_filter")
            if p_i is p_j or (ct_i is not None and ct_i is ct_j) or (vt_i is not None and vt_i is vt_j):
                raise DataPipelineError(
                    DataErrorCode.DATA_CONTEXT_INVALID,
                    "Distinct fitted preprocessing instances were not maintained across folds/profiles.",
                )

    return {
        "live_identity_check_used": True,
        "id_reuse_free": True,
        "distinct_instance_count": expected,
        "all_fitted_independently": expected > 0,
    }


def evaluate_reproducibility_states(
    statuses: list[str],
    *,
    expected_count: int = 10,
) -> dict[str, Any]:
    """Evaluate aggregate preprocessing reproducibility state strictly (P5-OBS-02)."""
    valid_states = {"PASS", "FAIL", "NOT_EXECUTED"}
    for st in statuses:
        if st not in valid_states:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                f"Invalid reproducibility verification state {st!r}.",
            )
    passed_count = sum(1 for st in statuses if st == "PASS")
    failed_count = sum(1 for st in statuses if st == "FAIL")
    not_exec_count = sum(1 for st in statuses if st == "NOT_EXECUTED")

    if failed_count > 0:
        agg_status = "FAIL"
        all_passed = False
    elif len(statuses) == expected_count and passed_count == expected_count and not_exec_count == 0:
        agg_status = "PASS"
        all_passed = True
    else:
        agg_status = "NOT_EXECUTED"
        all_passed = False

    return {
        "status": agg_status,
        "all_passed": all_passed,
        "expected_count": expected_count,
        "observed_count": len(statuses),
        "passed_count": passed_count,
        "failed_count": failed_count,
        "not_executed_count": not_exec_count,
    }


def verify_phase5_preparation_on_context(
    dataset_context: ResearchDatasetContext,
    *,
    verify_preprocessing_reproducibility: bool = True,
    raise_on_reproducibility_failure: bool = True,
) -> dict[str, Any]:
    """Run deterministic 5-fold grouped CV + 10 fold-profile preprocessing checks on verified context."""
    t0 = time.perf_counter()
    dataset_context.verify_integrity()

    splits = build_grouped_cv_splits(dataset_context)
    coverage = validate_grouped_cv_splits(splits, dataset_context=dataset_context)
    cv_repro = verify_grouped_cv_reproducibility(dataset_context)

    fold_diags = [asdict(f.diagnostics) for f in splits.folds]

    fold_profile_summaries: list[dict[str, Any]] = []
    # P5-OBS-01: Retain ONLY lightweight live fitted Pipeline references (never transformed matrices)
    # until pairwise `is not` independence checks complete, eliminating Python object-id reuse ambiguity.
    retained_fitted_preprocessors: list[Any] = []
    repro_statuses: list[str] = []

    for fold in splits.folds:
        for prof in (PreprocessingProfile.SCALED_LINEAR, PreprocessingProfile.UNSCALED_TREE):
            res1 = prepare_fold(dataset_context, fold, profile=prof)
            retained_fitted_preprocessors.append(res1.fitted_preprocessor)

            if verify_preprocessing_reproducibility:
                res2 = prepare_fold(dataset_context, fold, profile=prof)
                repro_match = bool(
                    res1.retained_feature_names == res2.retained_feature_names
                    and res1.removed_constant_feature_names == res2.removed_constant_feature_names
                    and np.allclose(res1.X_train_transformed, res2.X_train_transformed, rtol=1e-12, atol=1e-12)
                    and np.allclose(res1.X_held_out_transformed, res2.X_held_out_transformed, rtol=1e-12, atol=1e-12)
                )
                repro_status = "PASS" if repro_match else "FAIL"
                repro_verified_flag: bool | None = repro_match
                del res2
                if not repro_match and raise_on_reproducibility_failure:
                    del res1
                    del retained_fitted_preprocessors
                    raise DataPipelineError(
                        DataErrorCode.DATA_FINGERPRINT_ERROR,
                        f"Preprocessing reproducibility mismatch on fold {fold.fold_id} profile {prof.value}.",
                    )
            else:
                repro_status = "NOT_EXECUTED"
                repro_verified_flag = None

            repro_statuses.append(repro_status)
            fold_profile_summaries.append(
                {
                    **res1.diagnostics,
                    "original_feature_names": list(res1.original_feature_names),
                    "retained_feature_names": list(res1.retained_feature_names),
                    "output_representation": res1.output_representation,
                    "fresh_reproducibility_status": repro_status,
                    "fresh_reproducibility_verified": repro_verified_flag,
                }
            )
            # Release transformed matrices immediately while keeping lightweight fitted_preprocessor live
            del res1

    distinct_report = verify_distinct_fitted_preprocessors(retained_fitted_preprocessors)
    del retained_fitted_preprocessors

    repro_agg = evaluate_reproducibility_states(
        repro_statuses,
        expected_count=len(splits.folds) * 2,
    )

    elapsed = round(time.perf_counter() - t0, 4)
    return {
        "cv_protocol_version": CV_PROTOCOL_VERSION,
        "preprocessing_protocol_version": PREPROCESSING_PROTOCOL_VERSION,
        "split_fingerprint_format_version": splits.split_fingerprint_format_version,
        "split_fingerprint": splits.split_fingerprint,
        "cv_reproducibility": cv_repro,
        "fold_coverage_summary": coverage,
        "overall_positive_rate": splits.overall_positive_rate,
        "held_out_positive_rate_min": splits.held_out_positive_rate_min,
        "held_out_positive_rate_max": splits.held_out_positive_rate_max,
        "held_out_positive_rate_spread": splits.held_out_positive_rate_spread,
        "fold_diagnostics": fold_diags,
        "fold_profile_count": len(fold_profile_summaries),
        "ten_fold_profile_summaries": fold_profile_summaries,
        "fitted_instances_distinct_verification": distinct_report,
        "preprocessing_reproducibility_summary": repro_agg,
        "preprocessing_reproducibility_status": repro_agg["status"],
        "preprocessing_reproducibility_all_passed": repro_agg["all_passed"],
        "predictive_models_fitted": 0,
        "mlflow_runs_created": 0,
        "duration_seconds": elapsed,
    }


def verify_phase5_preparation(
    *,
    research_mode_enabled: bool = False,
    actual_data_authorized: bool = False,
    authorization_reference: str | None = None,
    verify_reproducibility: bool = True,
    access_telemetry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Authorized Phase 5 preparation verification entry point using pinned V2 training data."""
    telem = access_telemetry if access_telemetry is not None else init_access_telemetry()
    ctx = load_phase5_authorized_research_dataset(
        research_mode_enabled=research_mode_enabled,
        actual_data_authorized=actual_data_authorized,
        authorization_reference=authorization_reference,
        verification_pass_label="PHASE5_PREP_PASS_1",
        access_telemetry=telem,
    )
    rep = ctx.validation_report
    schema_cfg = verify_schema_and_config_identities(_REPO_ROOT, enforce_pinned_hashes=True)
    prep_res = verify_phase5_preparation_on_context(
        ctx, verify_preprocessing_reproducibility=verify_reproducibility
    )

    # Post-verification source immutability check (Section 26 step 12)
    post_sha, post_sz, _ = compute_file_sha256_bounded(
        _REPO_ROOT / AUTHORIZED_DEV_DATASET_RELPATH, max_bytes=MAX_SOURCE_FILE_BYTES, reject_hardlinks=True
    )
    if post_sha != EXPECTED_RAW_TRAIN_SHA256 or post_sz != EXPECTED_ACTUAL_TRAIN_SIZE_BYTES:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_CHANGED,
            "Authorized V2 training dataset changed during Phase 5 preparation.",
        )

    return {
        "status": "PASS",
        "authorization_reference": authorization_reference,
        "provenance_mode": ctx.provenance_mode,
        "production_lineage_eligible": ctx.production_lineage_eligible,
        "restricted_runtime_isolation_verified": ctx.restricted_runtime_isolation_verified,
        "access_telemetry": dict(telem),
        "dataset_identity": {
            "dataset_relative_path": AUTHORIZED_DEV_DATASET_RELPATH,
            "raw_source_sha256": rep.raw_source_sha256,
            "raw_source_size_bytes": rep.raw_source_size_bytes,
            "canonical_dataset_fingerprint": rep.canonical_dataset_fingerprint,
            "fingerprint_protocol_version": rep.fingerprint_protocol_version,
            "row_count": rep.row_count,
            "patient_count": rep.patient_count,
            "feature_count": rep.feature_count,
            "X_shape": [int(ctx.X.shape[0]), int(ctx.X.shape[1])],
            "y_shape": [int(ctx.y.shape[0])],
            "groups_shape": [int(ctx.groups.shape[0])],
            "post_verification_raw_sha256": post_sha,
            "post_verification_raw_size_bytes": post_sz,
            "source_unchanged_post_run": True,
        },
        "schema_and_config_identities": schema_cfg,
        "phase5_preparation": prep_res,
        "side_effects": {
            "official_validation_accessed": False,
            "optional_targets_accessed": False,
            "restricted_data_accessed": False,
            "predictive_models_fitted": False,
            "mlflow_activated": False,
            "shared_v4_modified": False,
            "registry_1_6_0_modified": False,
        },
    }
