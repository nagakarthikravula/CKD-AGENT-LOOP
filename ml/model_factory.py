"""Reusable Phase 6 ModelFactory & unfitted Pipeline builder (`LOCAL_SUPERVISED_RESEARCH_ONLY`).

Strictly constructs fresh, unfitted estimators and preprocessing-estimator
pipelines bound to the approved Phase 5 preprocessing profiles:
- `logistic_regression` -> `SCALED_LINEAR` (`linear_scaled_median_indicator_onehot`)
- `random_forest`       -> `UNSCALED_TREE` (`tree_median_indicator_onehot`)
- `xgboost`             -> `UNSCALED_TREE` (`tree_median_indicator_onehot`)

Resolves `M1-P3-001` (`scikit-learn==1.9.1` deprecation of `LogisticRegression(penalty=...)`)
cleanly by mapping validated project `penalty in {'l1', 'l2'}` to `l1_ratio=1.0|0.0` with
`solver='liblinear'` without emitting deprecation warnings.

Future Phase 8 training integration note:
The training pipeline should pass raw fold-split training frames `(X_train, y_train)` into
a fresh unfitted `ModelPipelineBundle.pipeline` returned by `build_model_pipeline(...)`
so preprocessing and the estimator fit jointly on training-fold rows ONLY, never preprocessing
transformed arrays a second time.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import platform
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import sklearn
import xgboost
from sklearn.base import BaseEstimator
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.exceptions import NotFittedError
from sklearn.feature_selection import VarianceThreshold
from sklearn.impute import MissingIndicator, SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.utils.validation import check_is_fitted

from ml.model_configuration import (
    APPROVED_PHASE6_MODEL_IDS,
    MODEL_CONFIG_FINGERPRINT_FORMAT_VERSION,
    MODEL_FACTORY_PROVENANCE_MODE,
    ModelConfigurationError,
    ModelErrorCode,
    ValidatedModelConfiguration,
    check_model_dependencies,
    compute_model_configuration_fingerprint,
    validate_model_configuration,
)
from ml.model_weighting import (
    ModelWeightingResolution,
    WeightingPolicy,
    resolve_model_weighting,
    validate_active_development_weighting,
)
from ml.metric_validation import (
    DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
    MetricValidationError,
    extract_positive_class_probabilities,
    validate_binary_class_labels,
    validate_binary_predicted_labels,
)
from ml.preprocessing import PreprocessingProfile, build_preprocessor, get_approved_preprocessing_profile

EFFECTIVE_CONFIG_VERIFICATION_VERSION = "m1-effective-pipeline-config-v2"

SUPPORTED_MODEL_IDENTIFIERS: tuple[str, ...] = APPROVED_PHASE6_MODEL_IDS


def get_preprocessing_profile(model_type: str) -> PreprocessingProfile:
    """Return the mandatory Phase 5 PreprocessingProfile for `model_type`."""
    try:
        return get_approved_preprocessing_profile(model_type)
    except Exception as exc:
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_MODEL_IDENTIFIER,
            str(exc),
            safe_context={"model_type": str(model_type)},
        ) from None


def _assert_single_estimator_unfitted(est: Any, *, label: str = "estimator") -> None:
    try:
        check_is_fitted(est)
        raise ModelConfigurationError(
            ModelErrorCode.ESTIMATOR_CONSTRUCTION_FAILED,
            f"Constructed {label} unexpectedly appears fitted.",
        )
    except NotFittedError:
        pass

    for attr in ("classes_", "coef_", "intercept_", "estimators_", "n_features_in_"):
        if hasattr(est, attr):
            raise ModelConfigurationError(
                ModelErrorCode.ESTIMATOR_CONSTRUCTION_FAILED,
                f"Constructed {label} unexpectedly exposes fitted attribute {attr!r}.",
            )
    if getattr(est, "_Booster", None) is not None:
        raise ModelConfigurationError(
            ModelErrorCode.ESTIMATOR_CONSTRUCTION_FAILED,
            f"Constructed XGBoost {label} unexpectedly exposes an active _Booster.",
        )


def assert_estimator_unfitted(estimator_or_pipeline: Any) -> None:
    """Multi-signal verification confirming estimator (and all Pipeline steps) are unfitted."""
    if isinstance(estimator_or_pipeline, Pipeline):
        _assert_single_estimator_unfitted(estimator_or_pipeline, label="pipeline")
        for step_name, step_obj in estimator_or_pipeline.named_steps.items():
            if step_obj is not None and step_obj != "passthrough":
                _assert_single_estimator_unfitted(step_obj, label=f"step '{step_name}'")
    else:
        _assert_single_estimator_unfitted(estimator_or_pipeline, label="estimator")


def compute_independent_fold_resolved_fingerprint(
    validated_config: ValidatedModelConfiguration,
    weighting_resolution: ModelWeightingResolution,
) -> str:
    """Independently recompute the m1-model-config-fingerprint-v1 fold_resolved digest."""
    ctor_kwargs = validated_config.constructor_kwargs()
    ctor_kwargs[weighting_resolution.resolved_constructor_param_name] = (
        weighting_resolution.resolved_constructor_param_value
    )
    return compute_model_configuration_fingerprint(
        model_type=validated_config.model_type,
        preprocessing_profile=validated_config.preprocessing_profile.value,
        contract_profile_id=validated_config.contract_profile_id,
        validated_hyperparameters=dict(validated_config.validated_hyperparameters),
        fixed_parameters=dict(validated_config.fixed_parameters),
        constructor_parameters=ctor_kwargs,
        requested_weighting_policy=weighting_resolution.requested_policy,
        resolved_weighting_value=weighting_resolution.resolved_constructor_param_value,
        runtime_n_jobs=validated_config.runtime_n_jobs,
        random_state=validated_config.random_state,
        identity_scope="fold_resolved",
    )


def _build_resolved_config_and_weighting(
    model_type: str,
    hyperparameters: Mapping[str, Any],
    *,
    weighting_policy: str | WeightingPolicy | None = None,
    training_labels: Any = None,
    partition_role: str = "training",
    runtime_n_jobs: int | None = None,
    requested_preprocessing_profile: PreprocessingProfile | str | None = None,
) -> tuple[ValidatedModelConfiguration, ModelWeightingResolution, dict[str, Any], str]:
    policy_str = weighting_policy.value if isinstance(weighting_policy, WeightingPolicy) else weighting_policy
    vcfg = validate_model_configuration(
        model_type,
        hyperparameters,
        weighting_policy=policy_str,
        runtime_n_jobs=runtime_n_jobs,
        requested_preprocessing_profile=requested_preprocessing_profile,
    )

    scale_choice = vcfg.validated_hyperparameters.get("scale_pos_weight") if model_type == "xgboost" else None
    w_res = resolve_model_weighting(
        model_type,
        policy=vcfg.requested_weighting_policy,
        scale_pos_weight_choice=scale_choice if vcfg.requested_weighting_policy != "training_fold_ratio" else None,
        training_labels=training_labels,
        partition_role=partition_role,
    )

    ctor_kwargs = vcfg.constructor_kwargs()
    ctor_kwargs[w_res.resolved_constructor_param_name] = w_res.resolved_constructor_param_value
    fold_fp = compute_independent_fold_resolved_fingerprint(vcfg, w_res)
    return vcfg, w_res, ctor_kwargs, fold_fp


def build_estimator(
    model_type: str,
    hyperparameters: Mapping[str, Any],
    *,
    weighting_policy: str | WeightingPolicy | None = None,
    training_labels: Any = None,
    partition_role: str = "training",
    runtime_n_jobs: int | None = None,
    requested_preprocessing_profile: PreprocessingProfile | str | None = None,
) -> BaseEstimator:
    """Validate config/dependencies and construct a fresh unfitted estimator instance."""
    if not isinstance(model_type, str) or model_type not in APPROVED_PHASE6_MODEL_IDS:
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_MODEL_IDENTIFIER,
            f"Unsupported model_type {model_type!r}; approved Phase 6 models: {APPROVED_PHASE6_MODEL_IDS}.",
            safe_context={"model_type": str(model_type)},
        )
    check_model_dependencies(model_type=model_type)
    _, _, ctor_kwargs, _ = _build_resolved_config_and_weighting(
        model_type,
        hyperparameters,
        weighting_policy=weighting_policy,
        training_labels=training_labels,
        partition_role=partition_role,
        runtime_n_jobs=runtime_n_jobs,
        requested_preprocessing_profile=requested_preprocessing_profile,
    )

    try:
        if model_type == "logistic_regression":
            est: BaseEstimator = LogisticRegression(**ctor_kwargs)
        elif model_type == "random_forest":
            est = RandomForestClassifier(**ctor_kwargs)
        else:
            from xgboost import XGBClassifier

            est = XGBClassifier(**ctor_kwargs)
    except Exception as exc:
        raise ModelConfigurationError(
            ModelErrorCode.ESTIMATOR_CONSTRUCTION_FAILED,
            f"Failed to construct {model_type} estimator ({type(exc).__name__}).",
            safe_context={"model_type": model_type},
        ) from None

    assert_estimator_unfitted(est)
    return est


@dataclass(frozen=True)
class ModelPipelineBundle:
    """Complete unfitted preprocessing + estimator pipeline bundle with configuration provenance."""

    model_type: str
    preprocessing_profile: PreprocessingProfile
    contract_profile_id: str
    validated_config: ValidatedModelConfiguration
    weighting_resolution: ModelWeightingResolution
    pipeline: Pipeline
    config_fingerprint_format_version: str
    config_fingerprint: str
    fold_resolved_fingerprint: str | None
    provenance_mode: str = MODEL_FACTORY_PROVENANCE_MODE
    production_lineage_eligible: bool = False

    def __post_init__(self) -> None:
        if self.production_lineage_eligible is not False or self.provenance_mode != MODEL_FACTORY_PROVENANCE_MODE:
            raise ModelConfigurationError(
                ModelErrorCode.MODEL_CONFIG_INVALID,
                "ModelPipelineBundle cannot establish production lineage eligibility.",
            )

    @property
    def preprocessing(self) -> Pipeline:
        return self.pipeline.named_steps["preprocessing"]

    @property
    def estimator(self) -> BaseEstimator:
        return self.pipeline.named_steps["estimator"]

    def verify_unfitted(self) -> None:
        assert_estimator_unfitted(self.pipeline)

    def to_sanitized_summary(self) -> dict[str, Any]:
        return {
            "model_type": self.model_type,
            "preprocessing_profile": self.preprocessing_profile.value,
            "contract_profile_id": self.contract_profile_id,
            "config_fingerprint_format_version": self.config_fingerprint_format_version,
            "config_fingerprint": self.config_fingerprint,
            "fold_resolved_fingerprint": self.fold_resolved_fingerprint,
            "validated_config": self.validated_config.to_sanitized_dict(),
            "weighting_resolution": self.weighting_resolution.to_sanitized_dict(),
            "pipeline_steps": list(self.pipeline.named_steps.keys()),
            "provenance_mode": self.provenance_mode,
            "production_lineage_eligible": False,
        }


def build_model_pipeline(
    model_type: str,
    hyperparameters: Mapping[str, Any],
    *,
    weighting_policy: str | WeightingPolicy | None = None,
    training_labels: Any = None,
    partition_role: str = "training",
    runtime_n_jobs: int | None = None,
    requested_preprocessing_profile: PreprocessingProfile | str | None = None,
    custom_preprocessor: Pipeline | None = None,
) -> ModelPipelineBundle:
    """Construct a fresh unfitted Pipeline([('preprocessing', ...), ('estimator', ...)])."""
    if custom_preprocessor is not None:
        raise ModelConfigurationError(
            ModelErrorCode.PREPROCESSING_PROFILE_MISMATCH,
            "Caller-supplied custom_preprocessor bypass is prohibited in build_model_pipeline().",
            safe_context={"model_type": str(model_type)},
        )

    if not isinstance(model_type, str) or model_type not in APPROVED_PHASE6_MODEL_IDS:
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_MODEL_IDENTIFIER,
            f"Unsupported model_type {model_type!r}; approved Phase 6 models: {APPROVED_PHASE6_MODEL_IDS}.",
            safe_context={"model_type": str(model_type)},
        )
    check_model_dependencies(model_type=model_type)

    vcfg, w_res, ctor_kwargs, fold_fp = _build_resolved_config_and_weighting(
        model_type,
        hyperparameters,
        weighting_policy=weighting_policy,
        training_labels=training_labels,
        partition_role=partition_role,
        runtime_n_jobs=runtime_n_jobs,
        requested_preprocessing_profile=requested_preprocessing_profile,
    )

    prep = build_preprocessor(vcfg.preprocessing_profile)
    try:
        if model_type == "logistic_regression":
            est: BaseEstimator = LogisticRegression(**ctor_kwargs)
        elif model_type == "random_forest":
            est = RandomForestClassifier(**ctor_kwargs)
        else:
            from xgboost import XGBClassifier

            est = XGBClassifier(**ctor_kwargs)
    except Exception as exc:
        raise ModelConfigurationError(
            ModelErrorCode.ESTIMATOR_CONSTRUCTION_FAILED,
            f"Failed to construct {model_type} estimator ({type(exc).__name__}).",
            safe_context={"model_type": model_type},
        ) from None

    pipe = Pipeline(
        steps=[
            ("preprocessing", prep),
            ("estimator", est),
        ]
    )
    assert_estimator_unfitted(pipe)

    return ModelPipelineBundle(
        model_type=model_type,
        preprocessing_profile=vcfg.preprocessing_profile,
        contract_profile_id=vcfg.contract_profile_id,
        validated_config=vcfg,
        weighting_resolution=w_res,
        pipeline=pipe,
        config_fingerprint_format_version=MODEL_CONFIG_FINGERPRINT_FORMAT_VERSION,
        config_fingerprint=vcfg.config_fingerprint,
        fold_resolved_fingerprint=fold_fp,
        provenance_mode=MODEL_FACTORY_PROVENANCE_MODE,
        production_lineage_eligible=False,
    )


def verify_estimator_interface_compatibility(
    fitted_model: Any,
    X_eval: Any,
    *,
    expected_row_count: int | None = None,
) -> dict[str, Any]:
    """Verify binary predict / predict_proba / classes_ contract (P6-OBS-02 & P6-OBS-03 hardened)."""
    n_expected = len(X_eval) if expected_row_count is None else int(expected_row_count)

    est_step = fitted_model.named_steps["estimator"] if isinstance(fitted_model, Pipeline) else fitted_model
    classes = getattr(fitted_model, "classes_", getattr(est_step, "classes_", None))

    try:
        validated_classes = validate_binary_class_labels(classes)
        pos_idx = list(validated_classes).index(1)

        raw_preds = fitted_model.predict(X_eval)
        validate_binary_predicted_labels(raw_preds, expected_sample_count=n_expected)

        raw_proba = fitted_model.predict_proba(X_eval)
        pos_probs = extract_positive_class_probabilities(
            raw_proba,
            classes=validated_classes,
            expected_sample_count=n_expected,
            row_sum_tolerance=DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
        )
    except MetricValidationError as exc:
        raise ModelConfigurationError(
            ModelErrorCode.ESTIMATOR_CONSTRUCTION_FAILED,
            f"Estimator prediction interface check failed: {exc}",
            safe_context={"stage": "prediction_interface"},
        ) from None

    return {
        "predict_shape": [n_expected],
        "predict_proba_shape": [n_expected, 2],
        "classes": list(validated_classes),
        "positive_class_column_index": pos_idx,
        "all_probabilities_finite": True,
        "all_probabilities_in_unit_interval": True,
        "row_sums_unit_verified": True,
        "positive_prob_min": float(np.min(pos_probs)),
        "positive_prob_max": float(np.max(pos_probs)),
        "row_count_aligned": True,
    }


_ALLOWED_COMPONENT_TYPES: frozenset[type] = frozenset(
    {
        Pipeline,
        ColumnTransformer,
        SimpleImputer,
        StandardScaler,
        MissingIndicator,
        OneHotEncoder,
        VarianceThreshold,
        LogisticRegression,
        RandomForestClassifier,
    }
)
_MISSING_NAN_PARAM_NAMES: frozenset[str] = frozenset({"missing", "missing_values"})


def _canonicalize_param_value(val: Any, *, param_name: str = "") -> Any:
    """Strict canonical representation of supported config values; rejects unknown objects without repr()."""
    if val is None or isinstance(val, (bool, str)):
        return val
    if isinstance(val, int):
        return int(val)
    if isinstance(val, float):
        if math.isnan(val) and param_name in _MISSING_NAN_PARAM_NAMES:
            return {"__special_float__": "nan"}
        if not math.isfinite(val):
            raise ModelConfigurationError(
                ModelErrorCode.MODEL_CONFIG_INVALID,
                "Non-finite parameter value detected in live pipeline configuration.",
            )
        return float(val)
    if isinstance(val, np.bool_):
        return bool(val)
    if isinstance(val, np.integer):
        return {"__numpy_int__": int(val)}
    if isinstance(val, np.floating):
        fv = float(val)
        if math.isnan(fv) and param_name in _MISSING_NAN_PARAM_NAMES:
            return {"__special_float__": "nan"}
        if not math.isfinite(fv):
            raise ModelConfigurationError(
                ModelErrorCode.MODEL_CONFIG_INVALID,
                "Non-finite NumPy scalar detected in live pipeline configuration.",
            )
        return {"__numpy_float__": fv}
    if isinstance(val, np.dtype) or (isinstance(val, type) and val in {np.float64, np.float32, np.int64, np.int32}):
        return {"__numpy_dtype__": str(np.dtype(val).name)}
    if isinstance(val, (list, tuple)):
        return [_canonicalize_param_value(x, param_name=param_name) for x in val]
    if isinstance(val, Mapping):
        return {
            str(k): _canonicalize_param_value(v, param_name=str(k))
            for k, v in sorted(val.items(), key=lambda kv: str(kv[0]))
        }
    if isinstance(val, (Pipeline, ColumnTransformer, SimpleImputer, StandardScaler, MissingIndicator, OneHotEncoder, VarianceThreshold, LogisticRegression, RandomForestClassifier)):
        return _canonicalize_sklearn_component(val)
    from xgboost import XGBClassifier

    if isinstance(val, XGBClassifier):
        return _canonicalize_sklearn_component(val)

    raise ModelConfigurationError(
        ModelErrorCode.MODEL_CONFIG_INVALID,
        "Unsupported arbitrary object detected in live pipeline configuration.",
    )


def _canonicalize_sklearn_component(comp: Any) -> dict[str, Any]:
    """Recursively canonicalize exact class, nested steps, column assignments, and effective params."""
    from xgboost import XGBClassifier

    allowed_all = _ALLOWED_COMPONENT_TYPES | {XGBClassifier}
    comp_cls = type(comp)
    if comp_cls not in allowed_all:
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            "Unsupported or subclassed estimator/transformer class detected in pipeline.",
        )

    _assert_single_estimator_unfitted(comp, label=comp_cls.__name__)

    if comp_cls is Pipeline:
        return {
            "class": "sklearn.pipeline.Pipeline",
            "memory": _canonicalize_param_value(getattr(comp, "memory", None), param_name="memory"),
            "transform_input": _canonicalize_param_value(getattr(comp, "transform_input", None), param_name="transform_input"),
            "verbose": bool(getattr(comp, "verbose", False)),
            "steps": [
                [str(name), _canonicalize_sklearn_component(step_obj)]
                for name, step_obj in comp.steps
            ],
        }

    if comp_cls is ColumnTransformer:
        raw_params = comp.get_params(deep=False)
        flat_params = {
            k: _canonicalize_param_value(v, param_name=k)
            for k, v in sorted(raw_params.items())
            if k != "transformers"
        }
        return {
            "class": "sklearn.compose.ColumnTransformer",
            "params": flat_params,
            "transformers": [
                [
                    str(t_name),
                    _canonicalize_sklearn_component(t_obj),
                    [str(c) for c in t_cols],
                ]
                for t_name, t_obj, t_cols in comp.transformers
            ],
        }

    raw_params = comp.get_params(deep=False)
    canon_params = {
        k: _canonicalize_param_value(v, param_name=k)
        for k, v in sorted(raw_params.items())
    }
    extra_xgb_kwargs: dict[str, Any] = {}
    if comp_cls is XGBClassifier:
        dict_kwargs = comp.__dict__.get("kwargs")
        if dict_kwargs:
            raise ModelConfigurationError(
                ModelErrorCode.MODEL_CONFIG_INVALID,
                "Unexpected extra XGBoost keyword parameters detected in estimator.",
            )
    return {
        "class": f"{comp_cls.__module__}.{comp_cls.__name__}",
        "params": canon_params,
        "extra_kwargs": extra_xgb_kwargs,
    }


def _build_independent_reference_pipeline(
    vcfg: ValidatedModelConfiguration,
    w_res: ModelWeightingResolution,
) -> Pipeline:
    """Construct a completely independent reference pipeline from validated configuration (never copying candidate)."""
    ref_prep = build_preprocessor(vcfg.preprocessing_profile)
    ref_ctor = vcfg.constructor_kwargs()
    ref_ctor[w_res.resolved_constructor_param_name] = w_res.resolved_constructor_param_value

    if vcfg.model_type == "logistic_regression":
        ref_est: BaseEstimator = LogisticRegression(**ref_ctor)
    elif vcfg.model_type == "random_forest":
        ref_est = RandomForestClassifier(**ref_ctor)
    else:
        from xgboost import XGBClassifier

        ref_est = XGBClassifier(**ref_ctor)

    ref_pipe = Pipeline(steps=[("preprocessing", ref_prep), ("estimator", ref_est)])
    assert_estimator_unfitted(ref_pipe)
    return ref_pipe


def verify_effective_pipeline_configuration(
    bundle: ModelPipelineBundle,
    *,
    expected_config_fingerprint: str | None = None,
    expected_fold_resolved_fingerprint: str | None = None,
    require_active_development_domain: bool = True,
) -> dict[str, Any]:
    """Deep pre-fit verification comparing live pipeline canonical representation against independent reference (P8-OBS-04 / P8-A15-05)."""
    if not isinstance(bundle, ModelPipelineBundle):
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            "Expected ModelPipelineBundle instance for effective configuration verification.",
        )

    vcfg = bundle.validated_config
    w_res = bundle.weighting_resolution
    model_type = bundle.model_type

    if model_type not in APPROVED_PHASE6_MODEL_IDS or vcfg.model_type != model_type or w_res.model_type != model_type:
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_MODEL_IDENTIFIER,
            "Unsupported or mismatched model identifier in pipeline bundle.",
            safe_context={"model_type": model_type if model_type in APPROVED_PHASE6_MODEL_IDS else ""},
        )

    expected_profile = get_preprocessing_profile(model_type)
    if bundle.preprocessing_profile != expected_profile or vcfg.preprocessing_profile != expected_profile:
        raise ModelConfigurationError(
            ModelErrorCode.PREPROCESSING_PROFILE_MISMATCH,
            "Preprocessing profile mismatches approved model profile mapping.",
            safe_context={"model_type": model_type, "expected_profile": expected_profile.value},
        )

    if require_active_development_domain:
        validate_active_development_weighting(model_type, w_res)

    # Preserve m1-model-config-fingerprint-v1 request & fold-resolved checks
    req_w_fp_val: Any = (
        "DEFERRED_FOLD_RATIO"
        if vcfg.requested_weighting_policy == "training_fold_ratio"
        else vcfg.validated_hyperparameters.get("scale_pos_weight" if model_type == "xgboost" else "class_weight")
    )
    recomputed_req_fp = compute_model_configuration_fingerprint(
        model_type=vcfg.model_type,
        preprocessing_profile=vcfg.preprocessing_profile.value,
        contract_profile_id=vcfg.contract_profile_id,
        validated_hyperparameters=dict(vcfg.validated_hyperparameters),
        fixed_parameters=dict(vcfg.fixed_parameters),
        constructor_parameters=dict(vcfg.constructor_parameters),
        requested_weighting_policy=vcfg.requested_weighting_policy,
        resolved_weighting_value=req_w_fp_val,
        runtime_n_jobs=vcfg.runtime_n_jobs,
        random_state=vcfg.random_state,
        identity_scope="request_level",
    )
    if recomputed_req_fp != bundle.config_fingerprint or recomputed_req_fp != vcfg.config_fingerprint:
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            "Requested config fingerprint mismatch in bundle.",
            safe_context={"model_type": model_type, "stage": "effective_config_verification"},
        )
    if expected_config_fingerprint is not None and recomputed_req_fp != expected_config_fingerprint:
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            "Bundle config fingerprint disagrees with caller expected fingerprint.",
            safe_context={"model_type": model_type, "stage": "effective_config_verification"},
        )

    recomputed_fold_fp = compute_independent_fold_resolved_fingerprint(vcfg, w_res)
    if bundle.fold_resolved_fingerprint is None or bundle.fold_resolved_fingerprint != recomputed_fold_fp:
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            "Fold-resolved config fingerprint missing or mismatches independently recomputed value.",
            safe_context={"model_type": model_type, "stage": "effective_config_verification"},
        )
    if expected_fold_resolved_fingerprint is not None and recomputed_fold_fp != expected_fold_resolved_fingerprint:
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            "Independently recomputed fold-resolved fingerprint disagrees with expected identity.",
            safe_context={"model_type": model_type, "stage": "effective_config_verification"},
        )

    # Verify unfitted state on candidate
    assert_estimator_unfitted(bundle.pipeline)

    # Independently construct approved reference pipeline and canonicalize BOTH
    ref_pipeline = _build_independent_reference_pipeline(vcfg, w_res)
    ref_canon = _canonicalize_sklearn_pipeline(ref_pipeline)
    cand_canon = _canonicalize_sklearn_pipeline(bundle.pipeline)

    if cand_canon != ref_canon:
        # Distinguish preprocessing profile mismatch vs estimator/pipeline mismatch cleanly
        cand_steps = {k: v for k, v in cand_canon.get("steps", [])} if isinstance(cand_canon.get("steps"), list) else {}
        ref_steps = {k: v for k, v in ref_canon.get("steps", [])}
        if cand_steps.get("preprocessing") != ref_steps.get("preprocessing"):
            raise ModelConfigurationError(
                ModelErrorCode.PREPROCESSING_PROFILE_MISMATCH,
                "Live preprocessing configuration diverged from independent approved reference.",
                safe_context={"model_type": model_type, "expected_profile": expected_profile.value},
            )
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            "Live pipeline effective configuration diverged from independent approved reference.",
            safe_context={"model_type": model_type, "stage": "effective_config_verification"},
        )

    effective_representation = {
        "representation_version": EFFECTIVE_CONFIG_VERIFICATION_VERSION,
        "model_type": model_type,
        "preprocessing_profile": expected_profile.value,
        "contract_profile_id": vcfg.contract_profile_id,
        "request_config_fingerprint": bundle.config_fingerprint,
        "fold_resolved_fingerprint": recomputed_fold_fp,
        "weighting_policy": w_res.validated_policy.value,
        "resolved_weighting_param": w_res.resolved_constructor_param_name,
        "resolved_weighting_value": w_res.resolved_constructor_param_value,
        "dependency_versions": {
            "python": platform.python_version(),
            "scikit_learn": sklearn.__version__,
            "xgboost": xgboost.__version__,
        },
        "canonical_pipeline": cand_canon,
    }
    effective_sha = hashlib.sha256(
        json.dumps(effective_representation, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    return {
        "verification_status": "VERIFIED_UNFITTED_AND_MATCHING",
        "verification_version": EFFECTIVE_CONFIG_VERIFICATION_VERSION,
        "model_type": model_type,
        "estimator_class": cand_canon["steps"][1][1]["class"],
        "preprocessing_profile": expected_profile.value,
        "request_config_fingerprint": bundle.config_fingerprint,
        "fold_resolved_fingerprint": recomputed_fold_fp,
        "effective_config_sha256": effective_sha,
        "verified_unfitted": True,
        "independent_reference_matched": True,
        "active_development_domain_verified": bool(require_active_development_domain),
        "canonical_representation": effective_representation,
    }


def _canonicalize_sklearn_pipeline(pipeline: Any) -> dict[str, Any]:
    return _canonicalize_sklearn_component(pipeline)
