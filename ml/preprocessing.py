"""Leakage-safe, fold-specific scikit-learn preprocessing factory (`v2-train-pipeline-1.0`).

Provides two reusable profiles for Phase 6 estimators:
- `SCALED_LINEAR` (maps to provisional contract `linear_scaled_median_indicator_onehot`)
- `UNSCALED_TREE` (maps to provisional contract `tree_median_indicator_onehot`)

Design guarantees:
- Fits imputation, missingness indicators, category encoding, scaling, and
  `VarianceThreshold(threshold=0.0)` strictly on training-fold rows.
- Missingness indicators for the 5 approved history-dependent predictors are
  emitted via fixed `MissingIndicator(features="all")` ALONGSIDE imputation so
  indicator columns capture original `NaN` missingness deterministically.
- All-missing numeric training columns are retained by
  `SimpleImputer(strategy="median", keep_empty_features=True)` (deterministic 0.0)
  so `VarianceThreshold(threshold=0.0)` records and removes them explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.exceptions import NotFittedError
from sklearn.feature_selection import VarianceThreshold
from sklearn.impute import MissingIndicator, SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.utils.validation import check_is_fitted

from ml.config import (
    METADATA_EXCLUSIONS,
    PRIMARY_TARGET_COLUMN,
    TARGET_EXCLUSIONS,
)
from ml.config.schemas import VERIFIED_V2_BINARY_INDICATORS
from ml.cross_validation import CV_PROTOCOL_VERSION, GroupedFoldSplit
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_validator import EXPECTED_SEX_CATEGORIES
from ml.dataset_fingerprint import NULLABLE_HISTORICAL_FLOAT_PREDICTORS, ORDERED_V2_PREDICTORS
from ml.research_dataset import SYNTHETIC_TEST_PROVENANCE_MODE, ResearchDatasetContext

PREPROCESSING_PROTOCOL_VERSION = "v2-train-pipeline-1.0"

ORDERED_INPUT_FEATURES: tuple[str, ...] = ORDERED_V2_PREDICTORS
CATEGORICAL_FEATURES: tuple[str, ...] = ("sex",)
BINARY_INDICATOR_FEATURES: tuple[str, ...] = VERIFIED_V2_BINARY_INDICATORS
HISTORY_DEPENDENT_FEATURES: tuple[str, ...] = tuple(sorted(NULLABLE_HISTORICAL_FLOAT_PREDICTORS))
CONTINUOUS_NUMERIC_FEATURES: tuple[str, ...] = tuple(
    col
    for col in ORDERED_INPUT_FEATURES
    if col not in CATEGORICAL_FEATURES and col not in BINARY_INDICATOR_FEATURES
)

CONTRACT_PROFILE_MAPPING: dict[str, str] = {
    "SCALED_LINEAR": "linear_scaled_median_indicator_onehot",
    "UNSCALED_TREE": "tree_median_indicator_onehot",
}

MODEL_PREPROCESSING_PROFILE_BINDINGS: dict[str, str] = {
    "logistic_regression": "SCALED_LINEAR",
    "random_forest": "UNSCALED_TREE",
    "xgboost": "UNSCALED_TREE",
}


class PreprocessingProfile(str, Enum):
    """Supported Phase 5 fold-specific preprocessing profiles."""

    SCALED_LINEAR = "SCALED_LINEAR"
    UNSCALED_TREE = "UNSCALED_TREE"


@dataclass(frozen=True, init=False)
class FoldPreprocessingResult:
    """Validated per-fold preprocessing output & sanitized diagnostics (research-only)."""

    fold_id: int
    profile: str
    contract_profile_id: str
    preprocessing_protocol_version: str
    cv_protocol_version: str
    dataset_canonical_fingerprint: str
    raw_source_sha256: str
    provenance_mode: str
    original_feature_names: tuple[str, ...]
    pre_variance_feature_names: tuple[str, ...]
    retained_feature_names: tuple[str, ...]
    removed_constant_feature_names: tuple[str, ...]
    input_feature_count: int
    output_feature_count: int
    train_output_shape: tuple[int, int]
    held_out_output_shape: tuple[int, int]
    output_representation: str
    fitted_preprocessor: Pipeline
    _X_train_transformed: np.ndarray
    _X_held_out_transformed: np.ndarray
    _y_train: pd.Series
    _y_held_out: pd.Series
    diagnostics: dict[str, Any]
    production_lineage_eligible: bool = False
    restricted_runtime_isolation_verified: bool = False

    def __init__(
        self,
        *,
        fold_id: int,
        profile: str,
        contract_profile_id: str,
        preprocessing_protocol_version: str,
        cv_protocol_version: str,
        dataset_canonical_fingerprint: str,
        raw_source_sha256: str,
        provenance_mode: str,
        original_feature_names: tuple[str, ...],
        pre_variance_feature_names: tuple[str, ...],
        retained_feature_names: tuple[str, ...],
        removed_constant_feature_names: tuple[str, ...],
        input_feature_count: int,
        output_feature_count: int,
        train_output_shape: tuple[int, int],
        held_out_output_shape: tuple[int, int],
        output_representation: str,
        fitted_preprocessor: Pipeline,
        X_train_transformed: np.ndarray,
        X_held_out_transformed: np.ndarray,
        y_train: pd.Series,
        y_held_out: pd.Series,
        diagnostics: dict[str, Any],
        production_lineage_eligible: bool = False,
        restricted_runtime_isolation_verified: bool = False,
    ) -> None:
        if production_lineage_eligible is not False or restricted_runtime_isolation_verified is not False:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "FoldPreprocessingResult cannot assert production lineage or restricted OS isolation.",
            )
        tr_arr = np.array(X_train_transformed, dtype=np.float64, copy=True)
        ho_arr = np.array(X_held_out_transformed, dtype=np.float64, copy=True)
        tr_arr.setflags(write=False)
        ho_arr.setflags(write=False)

        object.__setattr__(self, "fold_id", int(fold_id))
        object.__setattr__(self, "profile", profile)
        object.__setattr__(self, "contract_profile_id", contract_profile_id)
        object.__setattr__(self, "preprocessing_protocol_version", preprocessing_protocol_version)
        object.__setattr__(self, "cv_protocol_version", cv_protocol_version)
        object.__setattr__(self, "dataset_canonical_fingerprint", dataset_canonical_fingerprint)
        object.__setattr__(self, "raw_source_sha256", raw_source_sha256)
        object.__setattr__(self, "provenance_mode", provenance_mode)
        object.__setattr__(self, "original_feature_names", tuple(original_feature_names))
        object.__setattr__(self, "pre_variance_feature_names", tuple(pre_variance_feature_names))
        object.__setattr__(self, "retained_feature_names", tuple(retained_feature_names))
        object.__setattr__(self, "removed_constant_feature_names", tuple(removed_constant_feature_names))
        object.__setattr__(self, "input_feature_count", int(input_feature_count))
        object.__setattr__(self, "output_feature_count", int(output_feature_count))
        object.__setattr__(self, "train_output_shape", tuple(train_output_shape))
        object.__setattr__(self, "held_out_output_shape", tuple(held_out_output_shape))
        object.__setattr__(self, "output_representation", output_representation)
        object.__setattr__(self, "fitted_preprocessor", fitted_preprocessor)
        object.__setattr__(self, "_X_train_transformed", tr_arr)
        object.__setattr__(self, "_X_held_out_transformed", ho_arr)
        object.__setattr__(self, "_y_train", y_train.copy(deep=True))
        object.__setattr__(self, "_y_held_out", y_held_out.copy(deep=True))
        object.__setattr__(self, "diagnostics", dict(diagnostics))
        object.__setattr__(self, "production_lineage_eligible", False)
        object.__setattr__(self, "restricted_runtime_isolation_verified", False)

    @property
    def X_train_transformed(self) -> np.ndarray:
        return np.array(self._X_train_transformed, dtype=np.float64, copy=True)

    @property
    def X_held_out_transformed(self) -> np.ndarray:
        return np.array(self._X_held_out_transformed, dtype=np.float64, copy=True)

    @property
    def y_train(self) -> pd.Series:
        return self._y_train.copy(deep=True)

    @property
    def y_held_out(self) -> pd.Series:
        return self._y_held_out.copy(deep=True)


def _normalize_profile(profile: PreprocessingProfile | str) -> PreprocessingProfile:
    if isinstance(profile, PreprocessingProfile):
        return profile
    if isinstance(profile, str) and profile in PreprocessingProfile._value2member_map_:
        return PreprocessingProfile(profile)
    raise DataPipelineError(
        DataErrorCode.DATA_CONTEXT_INVALID,
        f"Unsupported preprocessing profile {profile!r}; expected SCALED_LINEAR or UNSCALED_TREE.",
    )


def validate_preprocessing_input_frame(
    X: pd.DataFrame,
    *,
    allow_synthetic_unknown_categories: bool = False,
) -> None:
    """Validate input DataFrame column names, ordering, absence of leakage columns, and finiteness."""
    if not isinstance(X, pd.DataFrame):
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "Preprocessor input X must be a pandas DataFrame.")
    if len(X) == 0:
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "Preprocessor input X cannot be empty.")

    cols = tuple(X.columns)
    prohibited = set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS) | {PRIMARY_TARGET_COLUMN}
    if any(c in prohibited or str(c).startswith(("future_", "simulated_decline_")) for c in cols):
        raise DataPipelineError(
            DataErrorCode.DATA_LEAKAGE_DETECTED,
            "Prohibited metadata, target, or future-derived column present in preprocessing input.",
        )
    if cols != ORDERED_INPUT_FEATURES:
        raise DataPipelineError(
            DataErrorCode.DATA_FEATURE_INVALID,
            "Preprocessing input columns do not match exact ordered 37 V2 predictors.",
        )

    for col in CONTINUOUS_NUMERIC_FEATURES + BINARY_INDICATOR_FEATURES:
        arr = X[col].to_numpy(dtype=np.float64, copy=False)
        if np.any(np.isinf(arr)):
            raise DataPipelineError(
                DataErrorCode.DATA_NONFINITE_VALUE,
                "Infinite value detected in preprocessing numeric input.",
                safe_context={"column": col},
            )
        if col not in NULLABLE_HISTORICAL_FLOAT_PREDICTORS and np.any(np.isnan(arr)):
            raise DataPipelineError(
                DataErrorCode.DATA_MISSINGNESS_INVALID,
                "Unexpected missing value in non-nullable predictor at preprocessing boundary.",
                safe_context={"column": col},
            )

    sex_vals = X["sex"].tolist()
    if not allow_synthetic_unknown_categories:
        if any(not isinstance(v, str) or v not in EXPECTED_SEX_CATEGORIES for v in sex_vals):
            raise DataPipelineError(
                DataErrorCode.DATA_TYPE_INVALID,
                "Invalid categorical value detected in 'sex' at preprocessing boundary.",
                safe_context={"column": "sex"},
            )
    else:
        if any(not isinstance(v, str) or not v.strip() for v in sex_vals):
            raise DataPipelineError(
                DataErrorCode.DATA_TYPE_INVALID,
                "Categorical value in 'sex' must be a non-empty string.",
                safe_context={"column": "sex"},
            )


def build_preprocessor(profile: PreprocessingProfile | str) -> Pipeline:
    """Return a fresh, unfitted scikit-learn Pipeline for SCALED_LINEAR or UNSCALED_TREE."""
    prof = _normalize_profile(profile)

    if prof == PreprocessingProfile.SCALED_LINEAR:
        continuous_step: Any = Pipeline(
            steps=[
                ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
                ("scaler", StandardScaler()),
            ]
        )
    else:
        continuous_step = SimpleImputer(strategy="median", keep_empty_features=True)

    missing_step = MissingIndicator(features="all", error_on_new=False)
    binary_step = SimpleImputer(strategy="median", keep_empty_features=True)
    categorical_step = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="constant", fill_value="__MISSING__")),
            ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False, dtype=np.float64)),
        ]
    )

    transformer = ColumnTransformer(
        transformers=[
            ("cont", continuous_step, list(CONTINUOUS_NUMERIC_FEATURES)),
            ("miss", missing_step, list(HISTORY_DEPENDENT_FEATURES)),
            ("bin", binary_step, list(BINARY_INDICATOR_FEATURES)),
            ("cat", categorical_step, list(CATEGORICAL_FEATURES)),
        ],
        remainder="drop",
        verbose_feature_names_out=True,
    )
    return Pipeline(
        steps=[
            ("column_transformer", transformer),
            ("constant_filter", VarianceThreshold(threshold=0.0)),
        ]
    )


def _assert_unfitted(pipeline: Pipeline) -> None:
    try:
        check_is_fitted(pipeline)
    except NotFittedError:
        return
    raise DataPipelineError(
        DataErrorCode.DATA_CONTEXT_INVALID,
        "Pre-fitted preprocessor instance cannot be reused across folds.",
    )


def get_approved_preprocessing_profile(model_type: str) -> PreprocessingProfile:
    """Return the strictly bound PreprocessingProfile for an approved Phase 6 model family."""
    if not isinstance(model_type, str) or model_type not in MODEL_PREPROCESSING_PROFILE_BINDINGS:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            f"Unsupported model_type {model_type!r} for preprocessing profile binding.",
        )
    return PreprocessingProfile(MODEL_PREPROCESSING_PROFILE_BINDINGS[model_type])


def resolve_approved_preprocessing_profile(
    *,
    profile: PreprocessingProfile | str | None = None,
    model_type: str | None = None,
) -> PreprocessingProfile:
    """Resolve and strictly verify consistency between model_type and PreprocessingProfile."""
    expected_from_model: PreprocessingProfile | None = None
    if model_type is not None:
        expected_from_model = get_approved_preprocessing_profile(model_type)

    if profile is None:
        if expected_from_model is not None:
            return expected_from_model
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Preprocessing profile or approved model_type is required.",
        )

    normalized = _normalize_profile(profile)
    if expected_from_model is not None and normalized != expected_from_model:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            f"Preprocessing profile {normalized.value!r} mismatches model_type {model_type!r} "
            f"(expected {expected_from_model.value!r}).",
        )
    return normalized


def _verify_pipeline_structure_matches_profile(
    pipe: Pipeline,
    profile: PreprocessingProfile,
) -> None:
    """Independently verify scikit-learn Pipeline internals match approved profile semantics."""
    if not isinstance(pipe, Pipeline):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Preprocessor must be a scikit-learn Pipeline.",
        )
    expected_steps = ("column_transformer", "constant_filter")
    if tuple(pipe.named_steps.keys()) != expected_steps:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            f"Preprocessor Pipeline steps {tuple(pipe.named_steps.keys())!r} mismatch {expected_steps!r}.",
        )
    ct = pipe.named_steps["column_transformer"]
    vt = pipe.named_steps["constant_filter"]
    if not isinstance(ct, ColumnTransformer) or not isinstance(vt, VarianceThreshold):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Preprocessor Pipeline must contain ColumnTransformer and VarianceThreshold steps.",
        )
    if vt.threshold != 0.0:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "constant_filter VarianceThreshold must have threshold=0.0.",
        )
    if ct.remainder != "drop" or ct.verbose_feature_names_out is not True:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "ColumnTransformer must use remainder='drop' and verbose_feature_names_out=True.",
        )
    expected_ct_specs = [
        ("cont", list(CONTINUOUS_NUMERIC_FEATURES)),
        ("miss", list(HISTORY_DEPENDENT_FEATURES)),
        ("bin", list(BINARY_INDICATOR_FEATURES)),
        ("cat", list(CATEGORICAL_FEATURES)),
    ]
    if len(ct.transformers) != len(expected_ct_specs):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "ColumnTransformer sub-transformers count mismatches approved V2 specification.",
        )
    for (name, tr, cols), (exp_name, exp_cols) in zip(ct.transformers, expected_ct_specs):
        if name != exp_name or list(cols) != exp_cols:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                f"ColumnTransformer block {name!r} mismatches approved specification for {exp_name!r}.",
            )
        if name == "cont":
            if profile == PreprocessingProfile.SCALED_LINEAR:
                if not isinstance(tr, Pipeline) or tuple(tr.named_steps.keys()) != ("imputer", "scaler"):
                    raise DataPipelineError(
                        DataErrorCode.DATA_CONTEXT_INVALID,
                        "SCALED_LINEAR profile requires ('imputer', 'scaler') pipeline for continuous features.",
                    )
                if not isinstance(tr.named_steps["imputer"], SimpleImputer) or tr.named_steps["imputer"].strategy != "median":
                    raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "SCALED_LINEAR continuous imputer must be median.")
                if not isinstance(tr.named_steps["scaler"], StandardScaler):
                    raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "SCALED_LINEAR profile requires StandardScaler.")
            else:
                if not isinstance(tr, SimpleImputer) or tr.strategy != "median":
                    raise DataPipelineError(
                        DataErrorCode.DATA_CONTEXT_INVALID,
                        "UNSCALED_TREE profile requires unscaled median SimpleImputer for continuous features.",
                    )
        elif name == "miss":
            if not isinstance(tr, MissingIndicator) or tr.features != "all":
                raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "miss transformer must be MissingIndicator(features='all').")
        elif name == "bin":
            if not isinstance(tr, SimpleImputer) or tr.strategy != "median":
                raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "bin transformer must be median SimpleImputer.")
        elif name == "cat":
            if not isinstance(tr, Pipeline) or tuple(tr.named_steps.keys()) != ("imputer", "onehot"):
                raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "cat transformer must be ('imputer', 'onehot').")
            ohe = tr.named_steps["onehot"]
            if not isinstance(ohe, OneHotEncoder) or ohe.handle_unknown != "ignore":
                raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "cat OneHotEncoder must enforce handle_unknown='ignore'.")


def _prepare_fold_with_pipeline(
    dataset_context: ResearchDatasetContext,
    fold_split: GroupedFoldSplit,
    *,
    prof: PreprocessingProfile,
    pipe: Pipeline,
    allow_synthetic_unknown_categories: bool = False,
) -> FoldPreprocessingResult:
    _assert_unfitted(pipe)
    _verify_pipeline_structure_matches_profile(pipe, prof)

    X_full = dataset_context.X
    y_full = dataset_context.y
    groups_full = dataset_context.groups

    tr_idx = fold_split.train_indices
    ho_idx = fold_split.held_out_indices
    if len(set(tr_idx.tolist()) & set(ho_idx.tolist())) > 0:
        raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Fold train and held-out indices overlap.")
    if set(groups_full.iloc[tr_idx].tolist()) & set(groups_full.iloc[ho_idx].tolist()):
        raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Fold train and held-out patients overlap.")

    X_train_df = X_full.iloc[tr_idx].copy(deep=True)
    X_ho_df = X_full.iloc[ho_idx].copy(deep=True)
    y_train = y_full.iloc[tr_idx].reset_index(drop=True)
    y_ho = y_full.iloc[ho_idx].reset_index(drop=True)

    validate_preprocessing_input_frame(X_train_df, allow_synthetic_unknown_categories=allow_synthetic_unknown_categories)
    validate_preprocessing_input_frame(X_ho_df, allow_synthetic_unknown_categories=allow_synthetic_unknown_categories)

    try:
        X_train_t = np.asarray(pipe.fit_transform(X_train_df), dtype=np.float64)
    except ValueError as exc:
        if "No feature in X meets the variance threshold" in str(exc):
            raise DataPipelineError(
                DataErrorCode.DATA_FEATURE_INVALID,
                "No usable non-constant features remain after training-fold VarianceThreshold.",
            ) from None
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, f"Preprocessing fit failed ({type(exc).__name__}).") from None

    X_ho_t = np.asarray(pipe.transform(X_ho_df), dtype=np.float64)

    ct = pipe.named_steps["column_transformer"]
    vt = pipe.named_steps["constant_filter"]
    pre_names = tuple(str(n) for n in ct.get_feature_names_out())
    support = list(vt.get_support())
    retained_names = tuple(str(n) for n in pipe.get_feature_names_out())
    removed_names = tuple(n for n, keep in zip(pre_names, support) if not keep)

    if len(retained_names) == 0 or X_train_t.shape[1] == 0:
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "Zero features retained after constant filtering.")
    if len(set(retained_names)) != len(retained_names):
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "Duplicate transformed feature names generated.")
    if X_train_t.shape != (len(tr_idx), len(retained_names)) or X_ho_t.shape != (len(ho_idx), len(retained_names)):
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "Transformed output shapes or feature counts misaligned.")
    if np.any(np.isnan(X_train_t)) or np.any(np.isinf(X_train_t)) or np.any(np.isnan(X_ho_t)) or np.any(np.isinf(X_ho_t)):
        raise DataPipelineError(DataErrorCode.DATA_NONFINITE_VALUE, "NaN or Inf present in transformed preprocessing output.")

    prohibited = set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS) | {PRIMARY_TARGET_COLUMN}
    if any(any(p in fname for p in prohibited) or "future_" in fname or "simulated_decline_" in fname for fname in retained_names):
        raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Prohibited metadata or target token appeared in output feature names.")

    # Record fitted summary diagnostics without exporting raw matrices
    cont_tr = ct.named_transformers_["cont"]
    imp = cont_tr.named_steps["imputer"] if prof == PreprocessingProfile.SCALED_LINEAR else cont_tr
    medians_map = {
        feat: (None if np.isnan(val) else float(val))
        for feat, val in zip(CONTINUOUS_NUMERIC_FEATURES, imp.statistics_.tolist())
    }
    ohe = ct.named_transformers_["cat"].named_steps["onehot"]
    fitted_cats = [str(c) for c in ohe.categories_[0].tolist()]

    diag = {
        "fold_id": fold_split.fold_id,
        "profile": prof.value,
        "contract_profile_id": CONTRACT_PROFILE_MAPPING[prof.value],
        "input_feature_count": len(ORDERED_INPUT_FEATURES),
        "pre_variance_feature_count": len(pre_names),
        "output_feature_count": len(retained_names),
        "train_output_shape": [int(X_train_t.shape[0]), int(X_train_t.shape[1])],
        "held_out_output_shape": [int(X_ho_t.shape[0]), int(X_ho_t.shape[1])],
        "removed_constant_feature_names": list(removed_names),
        "fitted_sex_categories": fitted_cats,
        "continuous_imputer_strategy": "median",
        "scaler_applied_to_continuous": prof == PreprocessingProfile.SCALED_LINEAR,
        "fitted_medians_count": len(medians_map),
        "all_outputs_finite_and_non_missing": True,
    }

    return FoldPreprocessingResult(
        fold_id=fold_split.fold_id,
        profile=prof.value,
        contract_profile_id=CONTRACT_PROFILE_MAPPING[prof.value],
        preprocessing_protocol_version=PREPROCESSING_PROTOCOL_VERSION,
        cv_protocol_version=CV_PROTOCOL_VERSION,
        dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
        raw_source_sha256=dataset_context.raw_source_sha256,
        provenance_mode=dataset_context.provenance_mode,
        original_feature_names=ORDERED_INPUT_FEATURES,
        pre_variance_feature_names=pre_names,
        retained_feature_names=retained_names,
        removed_constant_feature_names=removed_names,
        input_feature_count=len(ORDERED_INPUT_FEATURES),
        output_feature_count=len(retained_names),
        train_output_shape=X_train_t.shape,
        held_out_output_shape=X_ho_t.shape,
        output_representation="numpy.ndarray[float64]",
        fitted_preprocessor=pipe,
        X_train_transformed=X_train_t,
        X_held_out_transformed=X_ho_t,
        y_train=y_train,
        y_held_out=y_ho,
        diagnostics=diag,
        production_lineage_eligible=False,
        restricted_runtime_isolation_verified=False,
    )


def prepare_fold(
    dataset_context: ResearchDatasetContext,
    fold_split: GroupedFoldSplit,
    *,
    profile: PreprocessingProfile | str | None = None,
    model_type: str | None = None,
    preprocessor: Pipeline | None = None,
    allow_synthetic_unknown_categories: bool = False,
) -> FoldPreprocessingResult:
    """Fit fresh factory preprocessor on training fold ONLY, rejecting arbitrary caller transformers (P5-OBS-03)."""
    if not isinstance(dataset_context, ResearchDatasetContext) or not isinstance(fold_split, GroupedFoldSplit):
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Valid ResearchDatasetContext and GroupedFoldSplit required.")
    dataset_context.verify_integrity()
    prof = resolve_approved_preprocessing_profile(profile=profile, model_type=model_type)

    if preprocessor is not None:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Caller-supplied preprocessor injection is prohibited on trusted prepare_fold(); "
            "preprocessing must be constructed through build_preprocessor(profile).",
        )

    pipe = build_preprocessor(prof)
    return _prepare_fold_with_pipeline(
        dataset_context,
        fold_split,
        prof=prof,
        pipe=pipe,
        allow_synthetic_unknown_categories=allow_synthetic_unknown_categories,
    )


def prepare_synthetic_fold_with_validated_preprocessor(
    dataset_context: ResearchDatasetContext,
    fold_split: GroupedFoldSplit,
    *,
    profile: PreprocessingProfile | str,
    preprocessor: Pipeline,
    model_type: str | None = None,
    allow_synthetic_unknown_categories: bool = False,
) -> FoldPreprocessingResult:
    """Isolated synthetic-test-only helper validating an unfitted custom Pipeline against approved profile (P5-OBS-03)."""
    if not isinstance(dataset_context, ResearchDatasetContext) or not isinstance(fold_split, GroupedFoldSplit):
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Valid ResearchDatasetContext and GroupedFoldSplit required.")
    dataset_context.verify_integrity()
    if dataset_context.provenance_mode != SYNTHETIC_TEST_PROVENANCE_MODE:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Custom preprocessor helper is strictly restricted to LOCAL_SYNTHETIC_RESEARCH_TEST_ONLY contexts.",
        )
    prof = resolve_approved_preprocessing_profile(profile=profile, model_type=model_type)
    if not isinstance(preprocessor, Pipeline):
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "preprocessor must be a scikit-learn Pipeline.")
    _assert_unfitted(preprocessor)
    _verify_pipeline_structure_matches_profile(preprocessor, prof)
    pipe = clone(preprocessor)
    return _prepare_fold_with_pipeline(
        dataset_context,
        fold_split,
        prof=prof,
        pipe=pipe,
        allow_synthetic_unknown_categories=allow_synthetic_unknown_categories,
    )
