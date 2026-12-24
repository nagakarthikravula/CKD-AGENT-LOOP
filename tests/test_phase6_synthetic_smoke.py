"""Bounded synthetic smoke tests for all 3 approved Phase 6 model families (Section 31-33, 36)."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from ml.cross_validation import build_grouped_cv_splits
from ml.model_factory import (
    assert_estimator_unfitted,
    build_model_pipeline,
    verify_estimator_interface_compatibility,
)
from ml.research_dataset import load_synthetic_research_test_dataset
from scripts.verify_development_dataset import _generate_synthetic_v2_like_csv_bytes


def _make_small_synthetic_dataset(tmp_path: Path, *, num_patients: int = 40):
    """Build deterministic <=120-row synthetic fixture compatible with V2 schema (zero actual data)."""
    assert num_patients * 3 <= 300
    repo_root = Path(__file__).resolve().parent.parent
    ws = tmp_path / "syn_smoke_ws"
    (ws / "configs" / "ml").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "schema").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "datasets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo_root / "configs" / "ml" / "development.yaml", ws / "configs" / "ml" / "development.yaml")
    for fname in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
        shutil.copy2(repo_root / "data" / "schema" / fname, ws / "data" / "schema" / fname)

    payload = _generate_synthetic_v2_like_csv_bytes(num_patients=num_patients)
    sha = hashlib.sha256(payload).hexdigest()
    (ws / "data" / "datasets" / "train.csv").write_bytes(payload)
    return load_synthetic_research_test_dataset(
        disposable_project_root=ws,
        expected_raw_sha256=sha,
        research_mode_enabled=True,
        synthetic_test_authorized=True,
    )


@pytest.mark.parametrize(
    "model_type,hp,weighting_policy,use_fold_labels",
    [
        ("logistic_regression", {"C": 0.5, "penalty": "l2"}, "none", False),
        ("logistic_regression", {"C": 1.0, "penalty": "l1"}, "balanced", False),
        (
            "random_forest",
            {
                "n_estimators": 100,
                "max_depth": 4,
                "min_samples_split": 2,
                "min_samples_leaf": 1,
                "max_features": "sqrt",
            },
            "balanced_subsample",
            False,
        ),
        (
            "xgboost",
            {
                "n_estimators": 100,
                "max_depth": 2,
                "learning_rate": 0.1,
                "subsample": 0.8,
                "colsample_bytree": 0.8,
                "min_child_weight": 1,
                "reg_lambda": 1.0,
                "scale_pos_weight": 2,
            },
            "fixed_scale_pos_weight",
            False,
        ),
        (
            "xgboost",
            {
                "n_estimators": 100,
                "max_depth": 2,
                "learning_rate": 0.1,
                "subsample": 0.8,
                "colsample_bytree": 0.8,
                "min_child_weight": 1,
                "reg_lambda": 1.0,
            },
            "training_fold_ratio",
            True,
        ),
    ],
)
def test_bounded_synthetic_smoke_and_reproducibility(
    tmp_path: Path,
    model_type: str,
    hp: dict[str, Any],
    weighting_policy: str,
    use_fold_labels: bool,
) -> None:
    ctx = _make_small_synthetic_dataset(tmp_path, num_patients=40)  # 120 synthetic rows
    splits = build_grouped_cv_splits(ctx)
    fold0 = splits.folds[0]

    X_train = ctx.X.iloc[fold0.train_indices]
    y_train = ctx.y.iloc[fold0.train_indices]
    X_ho = ctx.X.iloc[fold0.held_out_indices]

    fold_labels_arg = y_train if use_fold_labels else None
    b1 = build_model_pipeline(
        model_type,
        hp,
        weighting_policy=weighting_policy,
        training_labels=fold_labels_arg,
        runtime_n_jobs=1 if model_type != "logistic_regression" else None,
    )
    b2 = build_model_pipeline(
        model_type,
        hp,
        weighting_policy=weighting_policy,
        training_labels=fold_labels_arg,
        runtime_n_jobs=1 if model_type != "logistic_regression" else None,
    )
    b_unused = build_model_pipeline(
        model_type,
        hp,
        weighting_policy=weighting_policy,
        training_labels=fold_labels_arg,
        runtime_n_jobs=1 if model_type != "logistic_regression" else None,
    )

    b1.verify_unfitted()
    b2.verify_unfitted()
    b_unused.verify_unfitted()

    b1.pipeline.fit(X_train, y_train)
    b2.pipeline.fit(X_train, y_train)

    # Unused independent pipeline remains completely unfitted
    assert_estimator_unfitted(b_unused.pipeline)
    with pytest.raises(Exception):
        assert_estimator_unfitted(b1.pipeline)

    iface = verify_estimator_interface_compatibility(b1.pipeline, X_ho, expected_row_count=len(X_ho))
    assert iface["all_probabilities_finite"] is True
    assert iface["all_probabilities_in_unit_interval"] is True
    assert iface["row_sums_unit_verified"] is True
    assert iface["row_count_aligned"] is True
    assert iface["classes"] == [0, 1]

    # Deterministic same-seed reproducibility on identical synthetic fold
    p1 = b1.pipeline.predict_proba(X_ho)
    p2 = b2.pipeline.predict_proba(X_ho)
    assert np.allclose(p1, p2, atol=1e-12, rtol=1e-12)

    # Unknown held-out sex category transforms cleanly without failing prediction
    X_ho_unk = X_ho.copy(deep=True)
    X_ho_unk.iloc[0, X_ho_unk.columns.get_loc("sex")] = "unknown_synthetic"
    iface_unk = verify_estimator_interface_compatibility(b1.pipeline, X_ho_unk, expected_row_count=len(X_ho_unk))
    assert iface_unk["all_probabilities_finite"] is True
