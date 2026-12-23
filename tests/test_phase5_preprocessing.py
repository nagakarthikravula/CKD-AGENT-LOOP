"""Phase 5 fold-specific preprocessing tests (P11-P21, edge cases)."""

from __future__ import annotations

import csv
import hashlib
import io
import shutil
from pathlib import Path

import numpy as np
import pytest

from ml.cross_validation import build_grouped_cv_splits
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.research_dataset import load_synthetic_research_test_dataset
from ml.preprocessing import (
    CONTRACT_PROFILE_MAPPING,
    ORDERED_INPUT_FEATURES,
    PREPROCESSING_PROTOCOL_VERSION,
    FoldPreprocessingResult,
    PreprocessingProfile,
    build_preprocessor,
    prepare_fold,
)
from scripts.verify_development_dataset import _generate_synthetic_v2_like_csv_bytes


def _make_ctx(tmp_path: Path, raw_bytes: bytes | None = None, *, enforce_v2_landmark_missingness: bool = True):
    repo_root = Path(__file__).resolve().parent.parent
    ws = tmp_path / "ws"
    (ws / "configs" / "ml").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "schema").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "datasets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo_root / "configs" / "ml" / "development.yaml", ws / "configs" / "ml" / "development.yaml")
    for fname in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
        shutil.copy2(repo_root / "data" / "schema" / fname, ws / "data" / "schema" / fname)

    payload = raw_bytes if raw_bytes is not None else _generate_synthetic_v2_like_csv_bytes(num_patients=20)
    sha = hashlib.sha256(payload).hexdigest()
    (ws / "data" / "datasets" / "train.csv").write_bytes(payload)
    return load_synthetic_research_test_dataset(
        disposable_project_root=ws,
        expected_raw_sha256=sha,
        research_mode_enabled=True,
        synthetic_test_authorized=True,
        enforce_v2_landmark_missingness=enforce_v2_landmark_missingness,
    )


def test_scaled_linear_and_unscaled_tree_profiles_and_reproducibility(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    splits = build_grouped_cv_splits(ctx)
    fold0 = splits.folds[0]

    res_lin_1 = prepare_fold(ctx, fold0, profile=PreprocessingProfile.SCALED_LINEAR)
    res_lin_2 = prepare_fold(ctx, fold0, profile="SCALED_LINEAR")
    res_tree = prepare_fold(ctx, fold0, profile=PreprocessingProfile.UNSCALED_TREE)

    assert res_lin_1.preprocessing_protocol_version == PREPROCESSING_PROTOCOL_VERSION == "v2-train-pipeline-1.0"
    assert res_lin_1.contract_profile_id == CONTRACT_PROFILE_MAPPING["SCALED_LINEAR"]
    assert res_tree.contract_profile_id == CONTRACT_PROFILE_MAPPING["UNSCALED_TREE"]
    assert res_lin_1.original_feature_names == ORDERED_INPUT_FEATURES
    assert len(res_lin_1.retained_feature_names) == res_lin_1.output_feature_count
    assert res_lin_1.train_output_shape == (len(fold0.train_indices), res_lin_1.output_feature_count)
    assert res_lin_1.held_out_output_shape == (len(fold0.held_out_indices), res_lin_1.output_feature_count)
    assert not np.any(np.isnan(res_lin_1.X_train_transformed))
    assert not np.any(np.isinf(res_lin_1.X_train_transformed))
    assert not np.any(np.isnan(res_lin_1.X_held_out_transformed))
    assert not np.any(np.isinf(res_lin_1.X_held_out_transformed))
    assert res_lin_1.production_lineage_eligible is False

    # Reproducibility check
    assert res_lin_1.retained_feature_names == res_lin_2.retained_feature_names
    assert np.allclose(res_lin_1.X_train_transformed, res_lin_2.X_train_transformed, atol=1e-12, rtol=1e-12)
    assert np.allclose(res_lin_1.X_held_out_transformed, res_lin_2.X_held_out_transformed, atol=1e-12, rtol=1e-12)

    # Distinct fitted instances per call
    assert res_lin_1.fitted_preprocessor is not res_lin_2.fitted_preprocessor
    assert res_lin_1.fitted_preprocessor is not res_tree.fitted_preprocessor

    # Continuous numeric features scaled on SCALED_LINEAR (~0 mean on train) vs unscaled on UNSCALED_TREE
    cont_indices_lin = [i for i, n in enumerate(res_lin_1.retained_feature_names) if n.startswith("cont__")]
    assert len(cont_indices_lin) > 0
    lin_means = np.mean(res_lin_1.X_train_transformed[:, cont_indices_lin], axis=0)
    assert np.allclose(lin_means, 0.0, atol=1e-9)

    cont_indices_tree = [i for i, n in enumerate(res_tree.retained_feature_names) if n.startswith("cont__")]
    tree_means = np.mean(res_tree.X_train_transformed[:, cont_indices_tree], axis=0)
    assert np.max(np.abs(tree_means)) > 1.0

    # Arbitrary caller preprocessor injection rejected on trusted prepare_fold (P5-OBS-03)
    with pytest.raises(DataPipelineError) as exc_prefit:
        prepare_fold(ctx, splits.folds[1], profile=PreprocessingProfile.SCALED_LINEAR, preprocessor=res_lin_1.fitted_preprocessor)
    assert exc_prefit.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    with pytest.raises(DataPipelineError) as exc_inject_unfitted:
        prepare_fold(
            ctx,
            splits.folds[1],
            profile=PreprocessingProfile.SCALED_LINEAR,
            preprocessor=build_preprocessor(PreprocessingProfile.SCALED_LINEAR),
        )
    assert exc_inject_unfitted.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # Model-profile mismatch rejected cleanly (P5-OBS-03)
    with pytest.raises(DataPipelineError) as exc_mismatch:
        prepare_fold(ctx, splits.folds[1], profile=PreprocessingProfile.UNSCALED_TREE, model_type="logistic_regression")
    assert exc_mismatch.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    with pytest.raises(DataPipelineError) as exc_mismatch2:
        prepare_fold(ctx, splits.folds[1], profile=PreprocessingProfile.SCALED_LINEAR, model_type="xgboost")
    assert exc_mismatch2.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # Isolated synthetic-only custom helper validates profile structure & rejects fitted or mismatched pipelines (P5-OBS-03)
    from sklearn.pipeline import Pipeline as SkPipeline
    from sklearn.preprocessing import StandardScaler as SkScaler
    from ml.preprocessing import prepare_synthetic_fold_with_validated_preprocessor

    with pytest.raises(DataPipelineError):
        prepare_synthetic_fold_with_validated_preprocessor(
            ctx,
            splits.folds[1],
            profile=PreprocessingProfile.SCALED_LINEAR,
            preprocessor=res_lin_1.fitted_preprocessor,
        )
    with pytest.raises(DataPipelineError):
        prepare_synthetic_fold_with_validated_preprocessor(
            ctx,
            splits.folds[1],
            profile=PreprocessingProfile.SCALED_LINEAR,
            preprocessor=build_preprocessor(PreprocessingProfile.UNSCALED_TREE),
        )
    with pytest.raises(DataPipelineError):
        prepare_synthetic_fold_with_validated_preprocessor(
            ctx,
            splits.folds[1],
            profile=PreprocessingProfile.SCALED_LINEAR,
            preprocessor=SkPipeline([("scaler", SkScaler())]),
        )


def test_training_all_nan_column_and_constant_feature_removed_without_failure(tmp_path: Path) -> None:
    # Construct synthetic data where egfr_change_12m is missing across ALL rows (common or edge fold)
    # and binary_obs/constant-numeric is handled by VarianceThreshold
    raw = _generate_synthetic_v2_like_csv_bytes(num_patients=20)
    reader = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""))
    hdr = next(reader)
    rows = list(reader)
    chg12_idx = hdr.index("egfr_change_12m")
    for r in rows:
        r[chg12_idx] = ""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(hdr)
    writer.writerows(rows)
    ctx = _make_ctx(
        tmp_path,
        raw_bytes=buf.getvalue().encode("utf-8"),
        enforce_v2_landmark_missingness=False,
    )

    splits = build_grouped_cv_splits(ctx)
    res = prepare_fold(ctx, splits.folds[0], profile=PreprocessingProfile.SCALED_LINEAR)
    assert "cont__egfr_change_12m" in res.removed_constant_feature_names
    assert "miss__missingindicator_egfr_change_12m" in res.removed_constant_feature_names
    assert "cont__egfr_change_12m" not in res.retained_feature_names
    assert not np.any(np.isnan(res.X_train_transformed))
    assert not np.any(np.isnan(res.X_held_out_transformed))


def test_unknown_held_out_category_handled_without_changing_columns(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    splits = build_grouped_cv_splits(ctx)
    f0 = splits.folds[0]

    # Synthetic research test wrapper allowing held-out unknown category inside transformed X
    res_baseline = prepare_fold(ctx, f0, profile=PreprocessingProfile.UNSCALED_TREE)
    X_mod = ctx.X.copy(deep=True)
    X_mod.iloc[f0.held_out_indices[0], X_mod.columns.get_loc("sex")] = "unknown_test_category"

    # Bypassing immutable ctx._X only via a valid context copy using object.__setattr__? No—ctx verifies raw integrity;
    # instead validate direct pipeline behavior + validate_preprocessing_input_frame gate!
    pipe = build_preprocessor(PreprocessingProfile.UNSCALED_TREE)
    X_tr = ctx.X.iloc[f0.train_indices]
    X_ho_unk = X_mod.iloc[f0.held_out_indices]
    tr_out = pipe.fit_transform(X_tr)
    ho_out = pipe.transform(X_ho_unk)
    assert ho_out.shape[1] == tr_out.shape[1] == len(res_baseline.retained_feature_names)
    assert not np.any(np.isnan(ho_out))
    # One-hot sex columns on that unknown row must both be 0.0
    cat_cols = [i for i, n in enumerate(pipe.get_feature_names_out()) if str(n).startswith("cat__sex_")]
    assert len(cat_cols) == 2
    assert np.all(ho_out[0, cat_cols] == 0.0)


def test_missing_indicator_captures_history_missingness_before_imputation(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    splits = build_grouped_cv_splits(ctx)
    f0 = splits.folds[0]
    res = prepare_fold(ctx, f0, profile=PreprocessingProfile.UNSCALED_TREE)

    # Landmark 0 has NaN egfr_change_6m while landmarks 6 and 12 have non-NaN -> miss__missingindicator_egfr_change_6m must exist and match NaN mask!
    assert "miss__missingindicator_egfr_change_6m" in res.retained_feature_names
    idx_miss = res.retained_feature_names.index("miss__missingindicator_egfr_change_6m")
    expected_mask = ctx.X.iloc[f0.held_out_indices]["egfr_change_6m"].isna().to_numpy(dtype=np.float64)
    assert np.array_equal(res.X_held_out_transformed[:, idx_miss], expected_mask)

    with pytest.raises(DataPipelineError):
        FoldPreprocessingResult(
            fold_id=res.fold_id,
            profile=res.profile,
            contract_profile_id=res.contract_profile_id,
            preprocessing_protocol_version=res.preprocessing_protocol_version,
            cv_protocol_version=res.cv_protocol_version,
            dataset_canonical_fingerprint=res.dataset_canonical_fingerprint,
            raw_source_sha256=res.raw_source_sha256,
            provenance_mode=res.provenance_mode,
            original_feature_names=res.original_feature_names,
            pre_variance_feature_names=res.pre_variance_feature_names,
            retained_feature_names=res.retained_feature_names,
            removed_constant_feature_names=res.removed_constant_feature_names,
            input_feature_count=res.input_feature_count,
            output_feature_count=res.output_feature_count,
            train_output_shape=res.train_output_shape,
            held_out_output_shape=res.held_out_output_shape,
            output_representation=res.output_representation,
            fitted_preprocessor=res.fitted_preprocessor,
            X_train_transformed=res.X_train_transformed,
            X_held_out_transformed=res.X_held_out_transformed,
            y_train=res.y_train,
            y_held_out=res.y_held_out,
            diagnostics=res.diagnostics,
            production_lineage_eligible=True,
        )


def test_variance_threshold_uses_training_fold_variance_only(tmp_path: Path) -> None:
    """Feature constant in held-out is kept if non-constant in train; constant in train is removed even if non-constant in held-out."""
    ctx = _make_ctx(tmp_path)
    splits = build_grouped_cv_splits(ctx)
    f0 = splits.folds[0]

    # Case A: age_years is constant in train, varying in held-out -> VarianceThreshold must remove cont__age_years
    X_const_train = ctx.X.copy(deep=True)
    X_const_train.iloc[f0.train_indices, X_const_train.columns.get_loc("age_years")] = 60.0
    X_const_train.iloc[f0.held_out_indices[0], X_const_train.columns.get_loc("age_years")] = 85.0
    pipe_a = build_preprocessor(PreprocessingProfile.UNSCALED_TREE)
    pipe_a.fit(X_const_train.iloc[f0.train_indices])
    assert "cont__age_years" not in pipe_a.get_feature_names_out().tolist()

    # Case B: age_years varies in train, constant in held-out -> VarianceThreshold must keep cont__age_years
    X_const_ho = ctx.X.copy(deep=True)
    X_const_ho.iloc[f0.held_out_indices, X_const_ho.columns.get_loc("age_years")] = 60.0
    pipe_b = build_preprocessor(PreprocessingProfile.UNSCALED_TREE)
    pipe_b.fit(X_const_ho.iloc[f0.train_indices])
    ho_b = pipe_b.transform(X_const_ho.iloc[f0.held_out_indices])
    assert "cont__age_years" in pipe_b.get_feature_names_out().tolist()
    assert ho_b.shape == (len(f0.held_out_indices), len(pipe_b.get_feature_names_out()))
