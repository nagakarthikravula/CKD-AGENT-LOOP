"""Model-specific class-weight policies and fold-local label weighting resolution (Phase 6).

Policy compatibility derived from accepted sources (`configs/ml/development.yaml`,
`ml/config/schemas.py`, `ml/contracts_proposal.py`):
- `logistic_regression`: supports `none` (`class_weight=None`) and `balanced`
  (`class_weight='balanced'`). Rejects `balanced_subsample` and `scale_pos_weight`.
- `random_forest`: supports `none` (`class_weight=None`), `balanced`
  (`class_weight='balanced'`), and `balanced_subsample`
  (`class_weight='balanced_subsample'`). Rejects `scale_pos_weight`.
- `xgboost`: supports `none` (`scale_pos_weight=1`), `fixed_scale_pos_weight`
  (discrete `{1, 2, 3}` per `development.yaml`), and explicit fold-resolved
  `training_fold_ratio` (`scale_pos_weight = neg / pos` per Section 22 /
  `contracts_proposal.py` `scale_pos_weight > 0.0`). Rejects `balanced` and
  `balanced_subsample` without silent translation.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any

import numpy as np

from ml.model_configuration import (
    APPROVED_PHASE6_MODEL_IDS,
    MODEL_FACTORY_PROVENANCE_MODE,
    ModelConfigurationError,
    ModelErrorCode,
)


class WeightingPolicy(str, Enum):
    """Supported weighting policy identifiers across Phase 6 approved models."""

    NONE = "none"
    BALANCED = "balanced"
    BALANCED_SUBSAMPLE = "balanced_subsample"
    FIXED_SCALE_POS_WEIGHT = "fixed_scale_pos_weight"
    TRAINING_FOLD_RATIO = "training_fold_ratio"


SUPPORTED_WEIGHTING_POLICIES_BY_MODEL: dict[str, tuple[WeightingPolicy, ...]] = {
    "logistic_regression": (WeightingPolicy.NONE, WeightingPolicy.BALANCED),
    "random_forest": (
        WeightingPolicy.NONE,
        WeightingPolicy.BALANCED,
        WeightingPolicy.BALANCED_SUBSAMPLE,
    ),
    "xgboost": (
        WeightingPolicy.NONE,
        WeightingPolicy.FIXED_SCALE_POS_WEIGHT,
        WeightingPolicy.TRAINING_FOLD_RATIO,
    ),
}

# Active development policies per configs/ml/development.yaml (excludes isolated training_fold_ratio)
ACTIVE_DEVELOPMENT_WEIGHTING_POLICIES_BY_MODEL: dict[str, tuple[WeightingPolicy, ...]] = {
    "logistic_regression": (WeightingPolicy.NONE, WeightingPolicy.BALANCED),
    "random_forest": (
        WeightingPolicy.NONE,
        WeightingPolicy.BALANCED,
        WeightingPolicy.BALANCED_SUBSAMPLE,
    ),
    "xgboost": (
        WeightingPolicy.NONE,
        WeightingPolicy.FIXED_SCALE_POS_WEIGHT,
    ),
}

_APPROVED_DISCRETE_XGB_SCALE_POS_WEIGHTS: frozenset[int] = frozenset({1, 2, 3})


def validate_active_development_weighting(
    model_type: str,
    resolution: ModelWeightingResolution,
) -> ModelWeightingResolution:
    """Enforce active configs/ml/development.yaml weighting domain for trusted training (P6-OBS-01/P7-OBS-01).

    Rejects `training_fold_ratio` even when computed ratio happens to match 1, 2, or 3, and
    rejects out-of-domain values without clipping or rounding.
    """
    if not isinstance(model_type, str) or model_type not in APPROVED_PHASE6_MODEL_IDS:
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_MODEL_IDENTIFIER,
            f"Unsupported model_type {model_type!r} for active weighting validation.",
            safe_context={"model_type": str(model_type)},
        )
    if not isinstance(resolution, ModelWeightingResolution) or resolution.model_type != model_type:
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            "Invalid ModelWeightingResolution for active weighting domain check.",
            safe_context={"model_type": model_type},
        )
    active_policies = ACTIVE_DEVELOPMENT_WEIGHTING_POLICIES_BY_MODEL[model_type]
    if resolution.validated_policy not in active_policies:
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
            f"Weighting policy {resolution.validated_policy.value!r} is NOT in active development domain for {model_type} "
            "(isolated training_fold_ratio helper prohibited in trusted development training).",
            safe_context={"model_type": model_type, "policy": resolution.validated_policy.value},
        )
    if not resolution.development_yaml_active_domain_compatible:
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
            f"Weighting resolution for {model_type} is marked incompatible with active development.yaml domain.",
            safe_context={"model_type": model_type, "policy": resolution.validated_policy.value},
        )
    val = resolution.resolved_constructor_param_value
    if model_type == "logistic_regression":
        if resolution.resolved_constructor_param_name != "class_weight" or val not in (None, "balanced"):
            raise ModelConfigurationError(
                ModelErrorCode.OUT_OF_RANGE_PARAMETER,
                f"Active logistic_regression class_weight must be None or 'balanced', got {val!r}.",
                safe_context={"model_type": model_type, "parameter_name": "class_weight"},
            )
    elif model_type == "random_forest":
        if resolution.resolved_constructor_param_name != "class_weight" or val not in (
            None,
            "balanced",
            "balanced_subsample",
        ):
            raise ModelConfigurationError(
                ModelErrorCode.OUT_OF_RANGE_PARAMETER,
                f"Active random_forest class_weight must be None/'balanced'/'balanced_subsample', got {val!r}.",
                safe_context={"model_type": model_type, "parameter_name": "class_weight"},
            )
    else:
        if (
            resolution.resolved_constructor_param_name != "scale_pos_weight"
            or isinstance(val, bool)
            or not isinstance(val, int)
            or val not in _APPROVED_DISCRETE_XGB_SCALE_POS_WEIGHTS
        ):
            raise ModelConfigurationError(
                ModelErrorCode.OUT_OF_RANGE_PARAMETER,
                f"Active xgboost scale_pos_weight must be strict int in {{1, 2, 3}}, got {val!r}.",
                safe_context={"model_type": model_type, "parameter_name": "scale_pos_weight"},
            )
    return resolution


@dataclass(frozen=True)
class ModelWeightingResolution:
    """Structured weighting lifecycle record separating requested policy and resolved constructor args."""

    model_type: str
    requested_policy: str
    validated_policy: WeightingPolicy
    resolution_timing: str
    resolved_constructor_param_name: str
    resolved_constructor_param_value: Any
    derived_from_training_labels_only: bool
    training_negative_count: int | None
    training_positive_count: int | None
    development_yaml_active_domain_compatible: bool
    contracts_proposal_compatible: bool
    provenance_mode: str = MODEL_FACTORY_PROVENANCE_MODE
    production_lineage_eligible: bool = False

    def __post_init__(self) -> None:
        if self.production_lineage_eligible is not False or self.provenance_mode != MODEL_FACTORY_PROVENANCE_MODE:
            raise ModelConfigurationError(
                ModelErrorCode.MODEL_CONFIG_INVALID,
                "Weighting resolution cannot establish production lineage eligibility.",
            )

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "model_type": self.model_type,
            "requested_policy": self.requested_policy,
            "validated_policy": self.validated_policy.value,
            "resolution_timing": self.resolution_timing,
            "resolved_constructor_param_name": self.resolved_constructor_param_name,
            "resolved_constructor_param_value": self.resolved_constructor_param_value,
            "derived_from_training_labels_only": self.derived_from_training_labels_only,
            "training_negative_count": self.training_negative_count,
            "training_positive_count": self.training_positive_count,
            "development_yaml_active_domain_compatible": self.development_yaml_active_domain_compatible,
            "contracts_proposal_compatible": self.contracts_proposal_compatible,
            "provenance_mode": self.provenance_mode,
            "production_lineage_eligible": False,
        }


def get_weighting_compatibility_table() -> list[dict[str, Any]]:
    """Return authoritative compatibility matrix across approved models and policies."""
    return [
        {
            "model_type": "logistic_regression",
            "supported_policies": ["none", "balanced"],
            "rejected_policies": ["balanced_subsample", "fixed_scale_pos_weight", "training_fold_ratio"],
            "constructor_parameter": "class_weight",
            "constructor_mapping": {"none": None, "balanced": "balanced"},
            "resolution_timing": "construction_time (library computes weights per fold during fit(X_train, y_train))",
            "source_reference": "configs/ml/development.yaml + ml/config/schemas.py + ml/contracts_proposal.py",
        },
        {
            "model_type": "random_forest",
            "supported_policies": ["none", "balanced", "balanced_subsample"],
            "rejected_policies": ["fixed_scale_pos_weight", "training_fold_ratio"],
            "constructor_parameter": "class_weight",
            "constructor_mapping": {
                "none": None,
                "balanced": "balanced",
                "balanced_subsample": "balanced_subsample",
            },
            "resolution_timing": "construction_time (library computes weights per fold/bootstrap tree during fit(X_train, y_train))",
            "source_reference": "configs/ml/development.yaml + ml/config/schemas.py + ml/contracts_proposal.py",
        },
        {
            "model_type": "xgboost",
            "supported_policies": ["none", "fixed_scale_pos_weight", "training_fold_ratio"],
            "rejected_policies": ["balanced", "balanced_subsample"],
            "constructor_parameter": "scale_pos_weight",
            "constructor_mapping": {
                "none": 1,
                "fixed_scale_pos_weight": "{1, 2, 3} (strict int per development.yaml)",
                "training_fold_ratio": "training_negative_count / training_positive_count (contracts_proposal.py > 0.0)",
            },
            "resolution_timing": "construction_time for none/fixed_scale_pos_weight; fold_resolution_time for training_fold_ratio",
            "source_reference": "configs/ml/development.yaml + ml/config/schemas.py + ml/contracts_proposal.py",
        },
    ]


def validate_binary_training_labels_for_weighting(
    y_train: Any,
    *,
    partition_role: str = "training",
) -> tuple[int, int]:
    """Validate strict binary {0, 1} training-fold labels without mutating inputs."""
    if not isinstance(partition_role, str) or partition_role != "training":
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
            f"Weighting resolution only accepts partition_role='training', got {partition_role!r}.",
            safe_context={"stage": "weighting"},
        )
    if y_train is None:
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
            "Training labels cannot be None when validating or resolving fold weighting.",
        )

    if isinstance(y_train, (str, bytes)) or not isinstance(y_train, Iterable):
        # Handle pandas Series/numpy array vs invalid scalar cleanly
        if not hasattr(y_train, "tolist"):
            raise ModelConfigurationError(
                ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
                "Training labels must be a 1D non-empty sequence or array.",
            )

    if hasattr(y_train, "ndim") and getattr(y_train, "ndim") != 1:
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
            "Training labels must be strictly 1-dimensional.",
        )

    raw_list = y_train.tolist() if hasattr(y_train, "tolist") else list(y_train)
    if len(raw_list) == 0:
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
            "Training labels cannot be empty.",
        )

    neg_count = 0
    pos_count = 0
    for item in raw_list:
        if isinstance(item, bool):
            raise ModelConfigurationError(
                ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
                "Boolean values are prohibited in binary integer target labels for weighting.",
            )
        if isinstance(item, (int, np.integer)):
            val = int(item)
        else:
            raise ModelConfigurationError(
                ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
                f"Invalid label element type {type(item).__name__!r}; expected strict int 0 or 1.",
            )
        if val == 0:
            neg_count += 1
        elif val == 1:
            pos_count += 1
        else:
            raise ModelConfigurationError(
                ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
                "Binary labels for weighting must contain only 0 and 1.",
            )

    if pos_count == 0 or neg_count == 0:
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
            f"Training labels must contain both classes (observed neg={neg_count}, pos={pos_count}).",
        )
    return neg_count, pos_count


def compute_training_fold_scale_pos_weight(
    y_train: Any,
    *,
    partition_role: str = "training",
) -> dict[str, Any]:
    """Compute scale_pos_weight = neg_count / pos_count strictly from training-fold binary labels."""
    neg_count, pos_count = validate_binary_training_labels_for_weighting(
        y_train, partition_role=partition_role
    )
    ratio = float(neg_count / pos_count)
    return {
        "scale_pos_weight": ratio,
        "training_negative_count": neg_count,
        "training_positive_count": pos_count,
    }


def _normalize_weighting_policy(policy: WeightingPolicy | str | None, *, model_type: str) -> WeightingPolicy:
    if policy is None:
        return WeightingPolicy.NONE
    if isinstance(policy, WeightingPolicy):
        return policy
    if isinstance(policy, str) and policy in WeightingPolicy._value2member_map_:
        return WeightingPolicy(policy)
    raise ModelConfigurationError(
        ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
        f"Unsupported weighting policy {policy!r}.",
        safe_context={"model_type": model_type, "policy": str(policy)},
    )


def resolve_model_weighting(
    model_type: str,
    *,
    policy: WeightingPolicy | str | None = None,
    scale_pos_weight_choice: int | None = None,
    training_labels: Any = None,
    partition_role: str = "training",
) -> ModelWeightingResolution:
    """Validate and resolve a model-compatible weighting policy without touching held-out/actual data."""
    if not isinstance(model_type, str) or model_type not in APPROVED_PHASE6_MODEL_IDS:
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_MODEL_IDENTIFIER,
            f"Unsupported model_type {model_type!r} for weighting resolution.",
            safe_context={"model_type": str(model_type)},
        )

    pol = _normalize_weighting_policy(policy, model_type=model_type)
    supported = SUPPORTED_WEIGHTING_POLICIES_BY_MODEL[model_type]
    if pol not in supported:
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
            f"Weighting policy {pol.value!r} is not supported for {model_type}.",
            safe_context={"model_type": model_type, "policy": pol.value},
        )

    if model_type in {"logistic_regression", "random_forest"}:
        if scale_pos_weight_choice is not None:
            raise ModelConfigurationError(
                ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
                f"scale_pos_weight_choice is invalid for {model_type}.",
                safe_context={"model_type": model_type, "policy": pol.value},
            )
        neg_cnt: int | None = None
        pos_cnt: int | None = None
        derived_only = False
        if training_labels is not None:
            neg_cnt, pos_cnt = validate_binary_training_labels_for_weighting(
                training_labels, partition_role=partition_role
            )
            derived_only = True
        cw_value = None if pol == WeightingPolicy.NONE else pol.value
        return ModelWeightingResolution(
            model_type=model_type,
            requested_policy=pol.value,
            validated_policy=pol,
            resolution_timing="construction_time",
            resolved_constructor_param_name="class_weight",
            resolved_constructor_param_value=cw_value,
            derived_from_training_labels_only=derived_only,
            training_negative_count=neg_cnt,
            training_positive_count=pos_cnt,
            development_yaml_active_domain_compatible=True,
            contracts_proposal_compatible=True,
        )

    # xgboost
    if pol == WeightingPolicy.NONE:
        if scale_pos_weight_choice is not None and scale_pos_weight_choice != 1:
            raise ModelConfigurationError(
                ModelErrorCode.INVALID_PARAMETER_COMBINATION,
                "Weighting policy 'none' for xgboost conflicts with scale_pos_weight != 1.",
                safe_context={"model_type": model_type, "policy": pol.value},
            )
        return ModelWeightingResolution(
            model_type=model_type,
            requested_policy=pol.value,
            validated_policy=pol,
            resolution_timing="construction_time",
            resolved_constructor_param_name="scale_pos_weight",
            resolved_constructor_param_value=1,
            derived_from_training_labels_only=False,
            training_negative_count=None,
            training_positive_count=None,
            development_yaml_active_domain_compatible=True,
            contracts_proposal_compatible=True,
        )

    if pol == WeightingPolicy.FIXED_SCALE_POS_WEIGHT:
        val = 1 if scale_pos_weight_choice is None else scale_pos_weight_choice
        if isinstance(val, bool) or not isinstance(val, int) or val not in _APPROVED_DISCRETE_XGB_SCALE_POS_WEIGHTS:
            raise ModelConfigurationError(
                ModelErrorCode.OUT_OF_RANGE_PARAMETER,
                "xgboost fixed scale_pos_weight must be strict int in {1, 2, 3}.",
                safe_context={"model_type": model_type, "parameter_name": "scale_pos_weight"},
            )
        return ModelWeightingResolution(
            model_type=model_type,
            requested_policy=pol.value,
            validated_policy=pol,
            resolution_timing="construction_time",
            resolved_constructor_param_name="scale_pos_weight",
            resolved_constructor_param_value=int(val),
            derived_from_training_labels_only=False,
            training_negative_count=None,
            training_positive_count=None,
            development_yaml_active_domain_compatible=True,
            contracts_proposal_compatible=True,
        )

    # WeightingPolicy.TRAINING_FOLD_RATIO
    if scale_pos_weight_choice is not None:
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_PARAMETER_COMBINATION,
            "Cannot combine discrete scale_pos_weight_choice with training_fold_ratio policy.",
            safe_context={"model_type": model_type, "policy": pol.value},
        )
    if training_labels is None:
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_TRAINING_FOLD_LABELS,
            "training_fold_ratio policy requires synthetic or split training-fold binary labels.",
            safe_context={"model_type": model_type, "policy": pol.value},
        )
    computed = compute_training_fold_scale_pos_weight(training_labels, partition_role=partition_role)
    return ModelWeightingResolution(
        model_type=model_type,
        requested_policy=pol.value,
        validated_policy=pol,
        resolution_timing="fold_resolution_time",
        resolved_constructor_param_name="scale_pos_weight",
        resolved_constructor_param_value=computed["scale_pos_weight"],
        derived_from_training_labels_only=True,
        training_negative_count=computed["training_negative_count"],
        training_positive_count=computed["training_positive_count"],
        development_yaml_active_domain_compatible=False,
        contracts_proposal_compatible=True,
    )
