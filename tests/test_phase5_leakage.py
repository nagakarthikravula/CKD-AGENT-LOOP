"""Phase 5 leakage and security-boundary verification tests (P22-P32)."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import numpy as np
import pytest

from ml.cross_validation import build_grouped_cv_splits
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.preprocessing import PreprocessingProfile, prepare_fold, validate_preprocessing_input_frame
from ml.research_dataset import load_synthetic_research_test_dataset
from scripts.verify_development_dataset import _generate_synthetic_v2_like_csv_bytes


def _make_ctx(tmp_path: Path):
    repo_root = Path(__file__).resolve().parent.parent
    ws = tmp_path / "ws"
    (ws / "configs" / "ml").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "schema").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "datasets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo_root / "configs" / "ml" / "development.yaml", ws / "configs" / "ml" / "development.yaml")
    for fname in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
        shutil.copy2(repo_root / "data" / "schema" / fname, ws / "data" / "schema" / fname)
    payload = _generate_synthetic_v2_like_csv_bytes(num_patients=20)
    sha = hashlib.sha256(payload).hexdigest()
    (ws / "data" / "datasets" / "train.csv").write_bytes(payload)
    return load_synthetic_research_test_dataset(
        disposable_project_root=ws,
        expected_raw_sha256=sha,
        research_mode_enabled=True,
        synthetic_test_authorized=True,
    )


def test_held_out_perturbation_cannot_change_fitted_training_medians_or_scaling(tmp_path: Path) -> None:
    """Modifying held-out values must produce byte-identical X_train_transformed and fitted parameters."""
    ctx_a = _make_ctx(tmp_path / "a")
    splits_a = build_grouped_cv_splits(ctx_a)
    f0 = splits_a.folds[0]

    res_a = prepare_fold(ctx_a, f0, profile=PreprocessingProfile.SCALED_LINEAR)

    # Fit an independent fresh pipeline using only train rows, while extreme held-out rows are transformed
    from ml.preprocessing import build_preprocessor

    pipe_b = build_preprocessor(PreprocessingProfile.SCALED_LINEAR)
    X_tr = ctx_a.X.iloc[f0.train_indices].copy(deep=True)
    X_ho_extreme = ctx_a.X.iloc[f0.held_out_indices].copy(deep=True)
    X_ho_extreme["age_years"] = 9999.0
    X_ho_extreme["egfr"] = 50000.0
    tr_b = pipe_b.fit_transform(X_tr)
    _ = pipe_b.transform(X_ho_extreme)

    # Training medians, StandardScaler means/scales, and X_train_transformed are completely invariant to held-out values
    assert np.allclose(res_a.X_train_transformed, tr_b, atol=1e-12, rtol=1e-12)
    imp_a = res_a.fitted_preprocessor.named_steps["column_transformer"].named_transformers_["cont"].named_steps["imputer"]
    imp_b = pipe_b.named_steps["column_transformer"].named_transformers_["cont"].named_steps["imputer"]
    assert np.allclose(imp_a.statistics_, imp_b.statistics_, atol=1e-12, rtol=1e-12, equal_nan=True)


def test_leakage_columns_and_nonfinite_inputs_rejected_before_fit(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    X = ctx.X.copy(deep=True)

    # Inject prohibited column
    X_bad_col = X.copy(deep=True)
    X_bad_col["patient_id"] = ctx.groups.values
    with pytest.raises(DataPipelineError) as exc_col:
        validate_preprocessing_input_frame(X_bad_col)
    assert exc_col.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED

    X_future = X.copy(deep=True)
    X_future["future_event"] = 0
    with pytest.raises(DataPipelineError) as exc_fut:
        validate_preprocessing_input_frame(X_future)
    assert exc_fut.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED

    X_inf = X.copy(deep=True)
    X_inf.iloc[0, X_inf.columns.get_loc("age_years")] = np.inf
    with pytest.raises(DataPipelineError) as exc_inf:
        validate_preprocessing_input_frame(X_inf)
    assert exc_inf.value.code == DataErrorCode.DATA_NONFINITE_VALUE

    X_unexpected_nan = X.copy(deep=True)
    X_unexpected_nan.iloc[0, X_unexpected_nan.columns.get_loc("age_years")] = np.nan
    with pytest.raises(DataPipelineError) as exc_nan:
        validate_preprocessing_input_frame(X_unexpected_nan)
    assert exc_nan.value.code == DataErrorCode.DATA_MISSINGNESS_INVALID
