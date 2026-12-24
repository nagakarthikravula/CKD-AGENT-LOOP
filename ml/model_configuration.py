"""Strict Phase 6 model configuration validation, domain inventory, and deterministic fingerprinting.

Source-of-truth precedence:
1. Authoritative development domains: `configs/ml/development.yaml` +
   `ml/config/schemas.py` (`ModelSearchDomainsConfig`, `ResourcesConfig`).
2. Proposed shared contracts cross-check: `ml/contracts_proposal.py`
   (`ExperimentRequest`, `_validate_hyperparameters_for_model`,
   `DEFAULT_MAX_REQUEST_N_JOBS = 8`).

Phase 6 supports ONLY the three champion-eligible approved model families:
- `logistic_regression`
- `random_forest`
- `xgboost`

`dummy_prior` is retained in `development.yaml` and `ml/contracts_proposal.py`
exclusively as a non-champion mandatory reference baseline and is rejected by the
Phase 6 candidate model factory.

Research boundary:
- Local research provenance ONLY (`LOCAL_SUPERVISED_RESEARCH_ONLY`).
- Does NOT read, open, hash, parse, or probe actual datasets (`verify_dataset_exists=False`).
- Does NOT establish production lineage eligibility or modify Shared V4 / Registry 1.6.0.
"""

from __future__ import annotations

import copy
import hashlib
import importlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any

from ml.config import (
    ConfigurationError,
    DevelopmentConfig,
    FloatRangeDomain,
    IntRangeDomain,
    ModelFamily,
    load_development_config,
)
from ml.contracts_proposal import DEFAULT_MAX_REQUEST_N_JOBS
from ml.preprocessing import CONTRACT_PROFILE_MAPPING, PreprocessingProfile, resolve_approved_preprocessing_profile

MODEL_CONFIG_FINGERPRINT_FORMAT_VERSION = "m1-model-config-fingerprint-v1"
MODEL_FACTORY_PROVENANCE_MODE = "LOCAL_SUPERVISED_RESEARCH_ONLY"

APPROVED_PHASE6_MODEL_IDS: tuple[str, ...] = (
    "logistic_regression",
    "random_forest",
    "xgboost",
)
REFERENCE_ONLY_BASELINE_MODEL_IDS: tuple[str, ...] = ("dummy_prior",)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DEV_CONFIG_PATH = _REPO_ROOT / "configs" / "ml" / "development.yaml"
_PARAM_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")

SUPPORTED_DEPENDENCY_SPECS: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {
    "sklearn": ((1, 9), (2, 0)),
    "xgboost": ((3, 2), (4, 0)),
}

PROTECTED_INTERNAL_PARAMETERS: dict[str, frozenset[str]] = {
    "logistic_regression": frozenset({"solver", "max_iter", "random_state", "l1_ratio"}),
    "random_forest": frozenset({"bootstrap", "random_state", "n_jobs", "warm_start"}),
    "xgboost": frozenset(
        {
            "gamma",
            "reg_alpha",
            "tree_method",
            "eval_metric",
            "objective",
            "device",
            "random_state",
            "n_jobs",
            "early_stopping_rounds",
            "callbacks",
            "eval_set",
            "enable_categorical",
            "gpu_id",
            "nthread",
        }
    ),
}

REQUIRED_CALLER_PARAMETERS: dict[str, tuple[str, ...]] = {
    "logistic_regression": ("C", "penalty"),
    "random_forest": ("n_estimators", "max_depth", "min_samples_split", "min_samples_leaf", "max_features"),
    "xgboost": (
        "n_estimators",
        "max_depth",
        "learning_rate",
        "subsample",
        "colsample_bytree",
        "min_child_weight",
        "reg_lambda",
    ),
}

OPTIONAL_WEIGHTING_PARAMETERS: dict[str, tuple[str, Any]] = {
    "logistic_regression": ("class_weight", None),
    "random_forest": ("class_weight", None),
    "xgboost": ("scale_pos_weight", 1),
}

_SAFE_ERROR_KEYS: frozenset[str] = frozenset(
    {
        "model_type",
        "parameter_name",
        "policy",
        "expected_type",
        "min_value",
        "max_value",
        "library_name",
        "expected_version",
        "actual_version",
        "expected_profile",
        "requested_profile",
        "stage",
    }
)


class ModelErrorCode(str, Enum):
    """Structured error taxonomy for Phase 6 configuration, weighting, and factory modules."""

    UNSUPPORTED_MODEL_IDENTIFIER = "UNSUPPORTED_MODEL_IDENTIFIER"
    INVALID_PARAMETER_NAME = "INVALID_PARAMETER_NAME"
    MISSING_REQUIRED_PARAMETER = "MISSING_REQUIRED_PARAMETER"
    INVALID_PARAMETER_TYPE = "INVALID_PARAMETER_TYPE"
    OUT_OF_RANGE_PARAMETER = "OUT_OF_RANGE_PARAMETER"
    INVALID_PARAMETER_COMBINATION = "INVALID_PARAMETER_COMBINATION"
    PROTECTED_PARAMETER_OVERRIDE = "PROTECTED_PARAMETER_OVERRIDE"
    UNSUPPORTED_WEIGHTING_POLICY = "UNSUPPORTED_WEIGHTING_POLICY"
    INVALID_TRAINING_FOLD_LABELS = "INVALID_TRAINING_FOLD_LABELS"
    PREPROCESSING_PROFILE_MISMATCH = "PREPROCESSING_PROFILE_MISMATCH"
    MISSING_DEPENDENCY = "MISSING_DEPENDENCY"
    INCOMPATIBLE_LIBRARY_VERSION = "INCOMPATIBLE_LIBRARY_VERSION"
    ESTIMATOR_CONSTRUCTION_FAILED = "ESTIMATOR_CONSTRUCTION_FAILED"
    MODEL_CONFIG_INVALID = "MODEL_CONFIG_INVALID"


def sanitize_model_error_context(context: Mapping[str, Any] | None) -> dict[str, Any]:
    """Allowlist safe error metadata; exclude raw labels, patient IDs, secrets, and arbitrary paths."""
    if not isinstance(context, Mapping) or not context:
        return {}
    out: dict[str, Any] = {}
    for k, v in context.items():
        ks = str(k)
        if ks not in _SAFE_ERROR_KEYS:
            continue
        if isinstance(v, bool) or isinstance(v, int):
            out[ks] = v
        elif isinstance(v, float) and math.isfinite(v):
            out[ks] = v
        elif isinstance(v, str):
            cleaned = "".join(ch if (32 <= ord(ch) < 127) else "?" for ch in v)[:96]
            out[ks] = cleaned
    return out


class ModelConfigurationError(Exception):
    """Fail-closed sanitized exception for Phase 6 configuration, weighting, and factory guards."""

    stage: str = "model_construction"

    def __init__(
        self,
        code: ModelErrorCode,
        message: str,
        *,
        safe_context: Mapping[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.safe_context = sanitize_model_error_context(safe_context)
        super().__init__(f"[{code.value}] {message}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.code.value,
            "stage": self.stage,
            "message": str(self),
            "safe_context": dict(self.safe_context),
        }


def _parse_version_tuple(version_str: str) -> tuple[int, int]:
    parts = str(version_str).strip().split(".")
    if len(parts) < 2:
        raise ValueError(f"Unparseable version string {version_str!r}.")
    major = int(re.match(r"^\d+", parts[0]).group(0))  # type: ignore[union-attr]
    minor = int(re.match(r"^\d+", parts[1]).group(0))  # type: ignore[union-attr]
    return major, minor


def check_model_dependencies(
    *,
    model_type: str | None = None,
    require_all: bool = False,
) -> dict[str, str]:
    """Verify required ML libraries are importable and within compatible version bounds."""
    if model_type is not None:
        needed = ("xgboost",) if model_type == "xgboost" else ("sklearn",)
    elif require_all:
        needed = ("sklearn", "xgboost")
    else:
        needed = ("sklearn", "xgboost")

    versions: dict[str, str] = {}
    for mod_name in needed:
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            raise ModelConfigurationError(
                ModelErrorCode.MISSING_DEPENDENCY,
                f"Required ML library {mod_name!r} could not be imported.",
                safe_context={"library_name": mod_name},
            ) from None

        ver_str = getattr(mod, "__version__", None)
        if not isinstance(ver_str, str) or not ver_str.strip():
            raise ModelConfigurationError(
                ModelErrorCode.INCOMPATIBLE_LIBRARY_VERSION,
                f"Library {mod_name!r} did not expose a valid __version__.",
                safe_context={"library_name": mod_name},
            )
        min_v, max_excl_v = SUPPORTED_DEPENDENCY_SPECS[mod_name]
        try:
            parsed_v = _parse_version_tuple(ver_str)
        except Exception:
            raise ModelConfigurationError(
                ModelErrorCode.INCOMPATIBLE_LIBRARY_VERSION,
                f"Unrecognized version format for {mod_name!r}: {ver_str!r}.",
                safe_context={"library_name": mod_name, "actual_version": str(ver_str)},
            ) from None

        if not (min_v <= parsed_v < max_excl_v):
            raise ModelConfigurationError(
                ModelErrorCode.INCOMPATIBLE_LIBRARY_VERSION,
                f"Library {mod_name!r} version {ver_str!r} outside supported range "
                f"[{min_v[0]}.{min_v[1]}, {max_excl_v[0]}.{max_excl_v[1]}).",
                safe_context={"library_name": mod_name, "actual_version": ver_str},
            )
        versions[mod_name] = ver_str
    return versions


def load_accepted_development_config(
    config_path: Path = _DEFAULT_DEV_CONFIG_PATH,
) -> DevelopmentConfig:
    """Load accepted Phase 3/3.1 configuration WITHOUT accessing or probing actual train.csv."""
    try:
        return load_development_config(
            config_path,
            project_root=_REPO_ROOT,
            verify_dataset_exists=False,
        )
    except ConfigurationError as exc:
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            f"Accepted development configuration failed validation ({exc.code.value}).",
        ) from None


def resolve_runtime_n_jobs(
    model_type: str,
    *,
    runtime_n_jobs: int | None = None,
    dev_config: DevelopmentConfig | None = None,
) -> int | None:
    """Resolve CPU parallelism strictly within runtime caps without accepting caller HP bypasses."""
    cfg = dev_config or load_accepted_development_config()
    rt_params = cfg.model_search_domains.models[model_type].runtime_resolved_parameters

    if "n_jobs" not in rt_params:
        if runtime_n_jobs is not None:
            raise ModelConfigurationError(
                ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE,
                f"{model_type} does not permit runtime n_jobs override.",
                safe_context={"model_type": model_type, "parameter_name": "n_jobs"},
            )
        return None

    cap = min(DEFAULT_MAX_REQUEST_N_JOBS, cfg.resources.max_structural_n_jobs)
    candidate = cfg.resources.default_estimator_n_jobs if runtime_n_jobs is None else runtime_n_jobs
    if isinstance(candidate, bool) or not isinstance(candidate, int):
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_PARAMETER_TYPE,
            "runtime_n_jobs must be a strict int (not bool, float, or str).",
            safe_context={"model_type": model_type, "parameter_name": "n_jobs", "expected_type": "int"},
        )
    if not (1 <= candidate <= cap):
        raise ModelConfigurationError(
            ModelErrorCode.OUT_OF_RANGE_PARAMETER,
            f"runtime_n_jobs={candidate} outside permitted bounds [1, {cap}].",
            safe_context={"model_type": model_type, "parameter_name": "n_jobs", "min_value": 1, "max_value": cap},
        )
    return int(candidate)


def _validate_strict_int_value(value: Any, *, model_type: str, param_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_PARAMETER_TYPE,
            f"{model_type}.{param_name} must be an integer (not bool, float, or string).",
            safe_context={"model_type": model_type, "parameter_name": param_name, "expected_type": "int"},
        )
    return int(value)


def _validate_strict_float_value(value: Any, *, model_type: str, param_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_PARAMETER_TYPE,
            f"{model_type}.{param_name} must be a finite int or float (not bool or string).",
            safe_context={"model_type": model_type, "parameter_name": param_name, "expected_type": "float"},
        )
    fval = float(value)
    if not math.isfinite(fval):
        raise ModelConfigurationError(
            ModelErrorCode.OUT_OF_RANGE_PARAMETER,
            f"{model_type}.{param_name} must be finite (NaN/Inf prohibited).",
            safe_context={"model_type": model_type, "parameter_name": param_name},
        )
    return fval


def _validate_against_domain(
    *,
    model_type: str,
    param_name: str,
    raw_value: Any,
    domain: Any,
) -> Any:
    if isinstance(domain, IntRangeDomain):
        ival = _validate_strict_int_value(raw_value, model_type=model_type, param_name=param_name)
        if ival < domain.min or ival > domain.max:
            raise ModelConfigurationError(
                ModelErrorCode.OUT_OF_RANGE_PARAMETER,
                f"{model_type}.{param_name}={ival} outside inclusive range [{domain.min}, {domain.max}].",
                safe_context={
                    "model_type": model_type,
                    "parameter_name": param_name,
                    "min_value": domain.min,
                    "max_value": domain.max,
                },
            )
        if domain.step > 1 and ((ival - domain.min) % domain.step) != 0:
            raise ModelConfigurationError(
                ModelErrorCode.OUT_OF_RANGE_PARAMETER,
                f"{model_type}.{param_name}={ival} does not align with step={domain.step} from min={domain.min}.",
                safe_context={
                    "model_type": model_type,
                    "parameter_name": param_name,
                    "min_value": domain.min,
                    "max_value": domain.max,
                },
            )
        return ival

    if isinstance(domain, FloatRangeDomain):
        fval = _validate_strict_float_value(raw_value, model_type=model_type, param_name=param_name)
        if fval < domain.min or fval > domain.max:
            raise ModelConfigurationError(
                ModelErrorCode.OUT_OF_RANGE_PARAMETER,
                f"{model_type}.{param_name}={fval} outside inclusive range [{domain.min}, {domain.max}].",
                safe_context={
                    "model_type": model_type,
                    "parameter_name": param_name,
                    "min_value": float(domain.min),
                    "max_value": float(domain.max),
                },
            )
        return fval

    # CategoricalDomain: match both exact value and compatible strict type (preventing bool==int bypasses)
    choices = domain.choices
    if raw_value is None:
        if any(c is None for c in choices):
            return None
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_PARAMETER_TYPE,
            f"{model_type}.{param_name} does not accept None.",
            safe_context={"model_type": model_type, "parameter_name": param_name},
        )
    if isinstance(raw_value, bool):
        for c in choices:
            if isinstance(c, bool) and c == raw_value:
                return raw_value
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_PARAMETER_TYPE,
            f"{model_type}.{param_name} rejected boolean value.",
            safe_context={"model_type": model_type, "parameter_name": param_name},
        )
    for c in choices:
        if c is None or isinstance(c, bool):
            continue
        if type(raw_value) is type(c) and raw_value == c:
            return raw_value
    # Also handle strict numeric equality where int is passed for float choice? Only if choice is float and domain permits float:
    # In development.yaml, RF max_features choices are ((str,'sqrt'), (float,0.5)); no int is valid.
    # Distinguish unknown string/number vs wrong type clearly:
    allowed_types = {type(c).__name__ for c in choices}
    if type(raw_value).__name__ not in allowed_types:
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_PARAMETER_TYPE,
            f"{model_type}.{param_name} received unsupported type {type(raw_value).__name__!r}; expected {sorted(allowed_types)}.",
            safe_context={"model_type": model_type, "parameter_name": param_name},
        )
    raise ModelConfigurationError(
        ModelErrorCode.OUT_OF_RANGE_PARAMETER,
        f"{model_type}.{param_name} value is not an approved categorical choice.",
        safe_context={"model_type": model_type, "parameter_name": param_name},
    )


def compute_model_configuration_fingerprint(
    *,
    model_type: str,
    preprocessing_profile: str,
    contract_profile_id: str,
    validated_hyperparameters: Mapping[str, Any],
    fixed_parameters: Mapping[str, Any],
    constructor_parameters: Mapping[str, Any],
    requested_weighting_policy: str,
    resolved_weighting_value: Any,
    runtime_n_jobs: int | None,
    random_state: int,
    identity_scope: str = "request_level",
) -> str:
    """Compute canonical SHA-256 identity (`m1-model-config-fingerprint-v1`) invariant to key insertion order."""
    if identity_scope not in {"request_level", "fold_resolved"}:
        raise ModelConfigurationError(
            ModelErrorCode.MODEL_CONFIG_INVALID,
            f"Unsupported fingerprint identity_scope {identity_scope!r}.",
        )
    payload = {
        "fingerprint_format_version": MODEL_CONFIG_FINGERPRINT_FORMAT_VERSION,
        "identity_scope": identity_scope,
        "model_type": model_type,
        "preprocessing_profile": preprocessing_profile,
        "contract_profile_id": contract_profile_id,
        "validated_hyperparameters": dict(validated_hyperparameters),
        "fixed_parameters": dict(fixed_parameters),
        "constructor_parameters": dict(constructor_parameters),
        "requested_weighting_policy": requested_weighting_policy,
        "resolved_weighting_value": resolved_weighting_value,
        "runtime_n_jobs": runtime_n_jobs,
        "random_state": int(random_state),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class ValidatedModelConfiguration:
    """Immutable validated Phase 6 candidate model specification."""

    model_type: str
    preprocessing_profile: PreprocessingProfile
    contract_profile_id: str
    requested_hyperparameters: Mapping[str, Any]
    validated_hyperparameters: Mapping[str, Any]
    fixed_parameters: Mapping[str, Any]
    constructor_parameters: Mapping[str, Any]
    defaulted_parameters: tuple[str, ...]
    requested_weighting_policy: str
    runtime_n_jobs: int | None
    random_state: int
    m1_p3_001_translation_applied: bool
    config_fingerprint_format_version: str
    config_fingerprint: str
    provenance_mode: str = MODEL_FACTORY_PROVENANCE_MODE
    production_lineage_eligible: bool = False

    def __post_init__(self) -> None:
        if self.production_lineage_eligible is not False or self.provenance_mode != MODEL_FACTORY_PROVENANCE_MODE:
            raise ModelConfigurationError(
                ModelErrorCode.MODEL_CONFIG_INVALID,
                "Phase 6 configurations are strictly research-only and cannot claim production lineage.",
            )
        object.__setattr__(self, "requested_hyperparameters", MappingProxyType(dict(self.requested_hyperparameters)))
        object.__setattr__(self, "validated_hyperparameters", MappingProxyType(dict(self.validated_hyperparameters)))
        object.__setattr__(self, "fixed_parameters", MappingProxyType(dict(self.fixed_parameters)))
        object.__setattr__(self, "constructor_parameters", MappingProxyType(dict(self.constructor_parameters)))

    def constructor_kwargs(self) -> dict[str, Any]:
        """Return a fresh shallow copy of exact constructor kwargs for estimator instantiation."""
        return dict(self.constructor_parameters)

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "model_type": self.model_type,
            "preprocessing_profile": self.preprocessing_profile.value,
            "contract_profile_id": self.contract_profile_id,
            "validated_hyperparameters": dict(self.validated_hyperparameters),
            "fixed_parameters": dict(self.fixed_parameters),
            "constructor_parameters": dict(self.constructor_parameters),
            "defaulted_parameters": list(self.defaulted_parameters),
            "requested_weighting_policy": self.requested_weighting_policy,
            "runtime_n_jobs": self.runtime_n_jobs,
            "random_state": self.random_state,
            "m1_p3_001_translation_applied": self.m1_p3_001_translation_applied,
            "config_fingerprint_format_version": self.config_fingerprint_format_version,
            "config_fingerprint": self.config_fingerprint,
            "provenance_mode": self.provenance_mode,
            "production_lineage_eligible": False,
        }


def validate_model_configuration(
    model_type: str,
    hyperparameters: Mapping[str, Any],
    *,
    weighting_policy: str | None = None,
    runtime_n_jobs: int | None = None,
    requested_preprocessing_profile: PreprocessingProfile | str | None = None,
    dev_config: DevelopmentConfig | None = None,
) -> ValidatedModelConfiguration:
    """Strictly validate model family, active parameters, bounds, fixed internal controls, and preprocessing."""
    if not isinstance(model_type, str) or model_type in REFERENCE_ONLY_BASELINE_MODEL_IDS or model_type not in APPROVED_PHASE6_MODEL_IDS:
        msg = (
            "dummy_prior is a mandatory reference baseline and cannot be constructed via candidate model factory."
            if model_type == "dummy_prior"
            else f"Unsupported model identifier {model_type!r}; approved Phase 6 models: {APPROVED_PHASE6_MODEL_IDS}."
        )
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_MODEL_IDENTIFIER,
            msg,
            safe_context={"model_type": str(model_type)},
        )

    if not isinstance(hyperparameters, Mapping):
        raise ModelConfigurationError(
            ModelErrorCode.INVALID_PARAMETER_TYPE,
            "hyperparameters must be a mapping.",
            safe_context={"model_type": model_type, "expected_type": "Mapping"},
        )

    req_hp_copy = copy.deepcopy(dict(hyperparameters))
    cfg = dev_config or load_accepted_development_config()
    fam_cfg = cfg.model_search_domains.models[model_type]

    # Bind preprocessing profile from approved model family; reject caller overrides
    try:
        bound_profile = resolve_approved_preprocessing_profile(
            profile=requested_preprocessing_profile,
            model_type=model_type,
        )
    except Exception as exc:
        raise ModelConfigurationError(
            ModelErrorCode.PREPROCESSING_PROFILE_MISMATCH,
            str(exc),
            safe_context={"model_type": model_type, "requested_profile": str(requested_preprocessing_profile)},
        ) from None
    contract_profile_id = CONTRACT_PROFILE_MAPPING[bound_profile.value]

    # Inspect keys before domain checks so invalid/protected names produce exact errors
    active_domain = fam_cfg.active_domain
    protected_keys = PROTECTED_INTERNAL_PARAMETERS[model_type]
    for raw_k in req_hp_copy.keys():
        if not isinstance(raw_k, str) or raw_k != raw_k.strip() or not _PARAM_NAME_RE.fullmatch(raw_k):
            raise ModelConfigurationError(
                ModelErrorCode.INVALID_PARAMETER_NAME,
                f"Invalid parameter name {raw_k!r}.",
                safe_context={"model_type": model_type},
            )
        if raw_k in protected_keys:
            raise ModelConfigurationError(
                ModelErrorCode.PROTECTED_PARAMETER_OVERRIDE,
                f"Caller override of protected internal parameter {raw_k!r} for {model_type} is prohibited.",
                safe_context={"model_type": model_type, "parameter_name": raw_k},
            )
        if raw_k not in active_domain:
            raise ModelConfigurationError(
                ModelErrorCode.INVALID_PARAMETER_NAME,
                f"Unknown or unapproved parameter {raw_k!r} for {model_type}.",
                safe_context={"model_type": model_type, "parameter_name": raw_k},
            )

    # Reject missing required active-domain parameters
    for req_name in REQUIRED_CALLER_PARAMETERS[model_type]:
        if req_name not in req_hp_copy:
            raise ModelConfigurationError(
                ModelErrorCode.MISSING_REQUIRED_PARAMETER,
                f"Missing required parameter {req_name!r} for {model_type}.",
                safe_context={"model_type": model_type, "parameter_name": req_name},
            )

    validated_hp: dict[str, Any] = {}
    for pname, pval in req_hp_copy.items():
        validated_hp[pname] = _validate_against_domain(
            model_type=model_type,
            param_name=pname,
            raw_value=pval,
            domain=active_domain[pname],
        )

    # Resolve optional weighting parameter & policy consistency cleanly without inventing domains
    weight_param, weight_default = OPTIONAL_WEIGHTING_PARAMETERS[model_type]
    defaulted_params: list[str] = []
    if weighting_policy is not None and not isinstance(weighting_policy, str):
        raise ModelConfigurationError(
            ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
            "weighting_policy must be a string identifier or None.",
            safe_context={"model_type": model_type},
        )

    if weight_param not in validated_hp:
        if weighting_policy is None:
            validated_hp[weight_param] = weight_default
            defaulted_params.append(weight_param)
            resolved_req_policy = "none"
        elif weighting_policy == "none":
            validated_hp[weight_param] = weight_default
            defaulted_params.append(weight_param)
            resolved_req_policy = "none"
        elif model_type in {"logistic_regression", "random_forest"} and weighting_policy in {"balanced", "balanced_subsample"}:
            # Verify against approved domain choices (e.g. LR rejects balanced_subsample!)
            validated_hp[weight_param] = _validate_against_domain(
                model_type=model_type,
                param_name=weight_param,
                raw_value=weighting_policy,
                domain=active_domain[weight_param],
            )
            resolved_req_policy = weighting_policy
        elif model_type == "xgboost" and weighting_policy in {"balanced", "balanced_subsample"}:
            raise ModelConfigurationError(
                ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
                f"Weighting policy {weighting_policy!r} is unsupported for xgboost.",
                safe_context={"model_type": model_type, "policy": weighting_policy},
            )
        elif model_type == "xgboost" and weighting_policy == "fixed_scale_pos_weight":
            validated_hp[weight_param] = 1
            defaulted_params.append(weight_param)
            resolved_req_policy = "fixed_scale_pos_weight"
        elif model_type == "xgboost" and weighting_policy == "training_fold_ratio":
            # Config allows construction under fold-ratio policy ONLY when resolved later by training labels;
            # validated_hyperparameters preserves default neutral 1 at request level while fingerprint distinguishes policy
            validated_hp[weight_param] = 1
            defaulted_params.append(weight_param)
            resolved_req_policy = "training_fold_ratio"
        else:
            raise ModelConfigurationError(
                ModelErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
                f"Unsupported weighting_policy {weighting_policy!r} for {model_type}.",
                safe_context={"model_type": model_type, "policy": weighting_policy},
            )
    else:
        hp_w_val = validated_hp[weight_param]
        if model_type in {"logistic_regression", "random_forest"}:
            inferred_policy = "none" if hp_w_val is None else str(hp_w_val)
            if weighting_policy is not None and weighting_policy != inferred_policy:
                raise ModelConfigurationError(
                    ModelErrorCode.INVALID_PARAMETER_COMBINATION,
                    f"Conflicting {weight_param}={hp_w_val!r} and weighting_policy={weighting_policy!r}.",
                    safe_context={"model_type": model_type, "parameter_name": weight_param, "policy": weighting_policy},
                )
            resolved_req_policy = inferred_policy
        else:
            # xgboost scale_pos_weight in {1, 2, 3}
            inferred_policy = "none" if hp_w_val == 1 else "fixed_scale_pos_weight"
            if weighting_policy is not None:
                allowed_aliases = {"none"} if hp_w_val == 1 else set()
                if weighting_policy not in ({"fixed_scale_pos_weight"} | allowed_aliases):
                    raise ModelConfigurationError(
                        ModelErrorCode.INVALID_PARAMETER_COMBINATION,
                        f"Conflicting xgboost scale_pos_weight={hp_w_val!r} and weighting_policy={weighting_policy!r}.",
                        safe_context={"model_type": model_type, "parameter_name": weight_param, "policy": weighting_policy},
                    )
                resolved_req_policy = weighting_policy
            else:
                resolved_req_policy = inferred_policy

    # Validate runtime parallelism + fixed parameters
    resolved_n_jobs = resolve_runtime_n_jobs(model_type, runtime_n_jobs=runtime_n_jobs, dev_config=cfg)
    if resolved_n_jobs is not None:
        defaulted_params.append("n_jobs")

    fixed_params = dict(fam_cfg.fixed_parameters)
    random_state = int(fixed_params["random_state"])
    for fp_name in fixed_params.keys():
        defaulted_params.append(fp_name)

    # Conditional constraint: LR fixed solver='liblinear' only supports {'l1', 'l2'}
    m1_p3_001_applied = False
    constructor_params: dict[str, Any] = {}
    if model_type == "logistic_regression":
        penalty = validated_hp["penalty"]
        solver = fixed_params["solver"]
        if solver == "liblinear" and penalty not in {"l1", "l2"}:
            raise ModelConfigurationError(
                ModelErrorCode.INVALID_PARAMETER_COMBINATION,
                f"Incompatible logistic_regression combination solver={solver!r}, penalty={penalty!r}.",
                safe_context={"model_type": model_type, "parameter_name": "penalty"},
            )
        # M1-P3-001: scikit-learn 1.9.1 deprecates penalty= in favor of l1_ratio (0.0=l2, 1.0=l1)
        constructor_params = {
            "C": float(validated_hp["C"]),
            "l1_ratio": 1.0 if penalty == "l1" else 0.0,
            "solver": solver,
            "max_iter": int(fixed_params["max_iter"]),
            "random_state": random_state,
            "class_weight": validated_hp["class_weight"],
        }
        m1_p3_001_applied = True
    elif model_type == "random_forest":
        if not bool(fixed_params["bootstrap"]):
            raise ModelConfigurationError(
                ModelErrorCode.INVALID_PARAMETER_COMBINATION,
                "random_forest requires bootstrap=True per development configuration.",
                safe_context={"model_type": model_type, "parameter_name": "bootstrap"},
            )
        constructor_params = {
            "n_estimators": int(validated_hp["n_estimators"]),
            "max_depth": int(validated_hp["max_depth"]),
            "min_samples_split": int(validated_hp["min_samples_split"]),
            "min_samples_leaf": int(validated_hp["min_samples_leaf"]),
            "max_features": validated_hp["max_features"],
            "class_weight": validated_hp["class_weight"],
            "bootstrap": True,
            "random_state": random_state,
            "warm_start": False,
            "n_jobs": int(resolved_n_jobs),  # type: ignore[arg-type]
        }
    else:  # xgboost
        constructor_params = {
            "n_estimators": int(validated_hp["n_estimators"]),
            "max_depth": int(validated_hp["max_depth"]),
            "learning_rate": float(validated_hp["learning_rate"]),
            "subsample": float(validated_hp["subsample"]),
            "colsample_bytree": float(validated_hp["colsample_bytree"]),
            "min_child_weight": int(validated_hp["min_child_weight"]),
            "reg_lambda": float(validated_hp["reg_lambda"]),
            "scale_pos_weight": int(validated_hp["scale_pos_weight"]),
            "gamma": fixed_params["gamma"],
            "reg_alpha": fixed_params["reg_alpha"],
            "tree_method": fixed_params["tree_method"],
            "eval_metric": fixed_params["eval_metric"],
            "objective": fixed_params["objective"],
            "device": fixed_params["device"],
            "random_state": random_state,
            "n_jobs": int(resolved_n_jobs),  # type: ignore[arg-type]
        }

    # Request-level canonical identity
    if resolved_req_policy == "training_fold_ratio":
        req_weight_fp_val: Any = "DEFERRED_FOLD_RATIO"
    else:
        req_weight_fp_val = validated_hp[weight_param]

    fp = compute_model_configuration_fingerprint(
        model_type=model_type,
        preprocessing_profile=bound_profile.value,
        contract_profile_id=contract_profile_id,
        validated_hyperparameters=validated_hp,
        fixed_parameters=fixed_params,
        constructor_parameters=constructor_params,
        requested_weighting_policy=resolved_req_policy,
        resolved_weighting_value=req_weight_fp_val,
        runtime_n_jobs=resolved_n_jobs,
        random_state=random_state,
        identity_scope="request_level",
    )

    return ValidatedModelConfiguration(
        model_type=model_type,
        preprocessing_profile=bound_profile,
        contract_profile_id=contract_profile_id,
        requested_hyperparameters=req_hp_copy,
        validated_hyperparameters=validated_hp,
        fixed_parameters=fixed_params,
        constructor_parameters=constructor_params,
        defaulted_parameters=tuple(sorted(set(defaulted_params))),
        requested_weighting_policy=resolved_req_policy,
        runtime_n_jobs=resolved_n_jobs,
        random_state=random_state,
        m1_p3_001_translation_applied=m1_p3_001_applied,
        config_fingerprint_format_version=MODEL_CONFIG_FINGERPRINT_FORMAT_VERSION,
        config_fingerprint=fp,
    )


def build_hyperparameter_domain_inventory(
    dev_config: DevelopmentConfig | None = None,
) -> list[dict[str, Any]]:
    """Derive canonical machine-readable parameter domain inventory directly from development config."""
    cfg = dev_config or load_accepted_development_config()
    records: list[dict[str, Any]] = []

    for model_key in (
        ModelFamily.LOGISTIC_REGRESSION.value,
        ModelFamily.RANDOM_FOREST.value,
        ModelFamily.XGBOOST.value,
        ModelFamily.DUMMY_PRIOR.value,
    ):
        fam_cfg = cfg.model_search_domains.models[model_key]
        is_candidate_factory = model_key in APPROVED_PHASE6_MODEL_IDS
        opt_w_param = OPTIONAL_WEIGHTING_PARAMETERS.get(model_key, (None, None))[0]

        for pname, dom in fam_cfg.active_domain.items():
            if isinstance(dom, IntRangeDomain):
                dom_desc: dict[str, Any] = {
                    "accepted_type": "int",
                    "min_value": int(dom.min),
                    "max_value": int(dom.max),
                    "step": int(dom.step),
                    "log_scale": bool(dom.log),
                    "boundary_inclusion": "inclusive_both",
                    "enumerated_values": list(range(dom.min, dom.max + 1, dom.step)) if dom.step > 1 else None,
                }
            elif isinstance(dom, FloatRangeDomain):
                dom_desc = {
                    "accepted_type": "int|float",
                    "min_value": float(dom.min),
                    "max_value": float(dom.max),
                    "step": None,
                    "log_scale": bool(dom.log),
                    "boundary_inclusion": "inclusive_both",
                    "enumerated_values": None,
                }
            else:
                choice_types = sorted({type(c).__name__ for c in dom.choices})
                dom_desc = {
                    "accepted_type": "|".join(choice_types),
                    "min_value": None,
                    "max_value": None,
                    "step": None,
                    "log_scale": False,
                    "boundary_inclusion": "exact_enumeration",
                    "enumerated_values": list(dom.choices),
                }

            default_val = OPTIONAL_WEIGHTING_PARAMETERS[model_key][1] if pname == opt_w_param else None
            default_src = (
                "contracts_proposal.py / library no-weight default when omitted"
                if pname == opt_w_param
                else "none_required_in_development_yaml"
            )
            cond = (
                "M1-P3-001 (sklearn 1.9.1): 'l1' maps to l1_ratio=1.0 and 'l2' maps to l1_ratio=0.0 for solver='liblinear'."
                if (model_key == "logistic_regression" and pname == "penalty")
                else ("Must remain compatible with fixed bootstrap=True." if model_key == "random_forest" else None)
            )
            lib_map = (
                "LogisticRegression(l1_ratio=1.0|0.0)"
                if (model_key == "logistic_regression" and pname == "penalty")
                else f"{model_key}.{pname}"
            )
            records.append(
                {
                    "model_id": model_key,
                    "supported_in_phase6_factory": is_candidate_factory,
                    "parameter_name": pname,
                    "parameter_role": "active_domain",
                    "required": pname in REQUIRED_CALLER_PARAMETERS.get(model_key, ()),
                    "default_value": default_val,
                    "default_source": default_src,
                    "conditional_constraints": cond,
                    "source_file": "configs/ml/development.yaml + ml/config/schemas.py",
                    "source_definition": f"model_search_domains.models.{model_key}.active_domain.{pname}",
                    "library_constructor_mapping": lib_map,
                    "control_ownership": "caller_controlled",
                    **dom_desc,
                }
            )

        for fp_name, fp_val in fam_cfg.fixed_parameters.items():
            records.append(
                {
                    "model_id": model_key,
                    "supported_in_phase6_factory": is_candidate_factory,
                    "parameter_name": fp_name,
                    "parameter_role": "fixed_parameter",
                    "accepted_type": type(fp_val).__name__,
                    "required": False,
                    "default_value": fp_val,
                    "default_source": f"configs/ml/development.yaml (fixed_parameters.{fp_name})",
                    "min_value": None,
                    "max_value": None,
                    "step": None,
                    "log_scale": False,
                    "boundary_inclusion": "fixed_constant",
                    "enumerated_values": [fp_val],
                    "conditional_constraints": "Caller override prohibited.",
                    "source_file": "configs/ml/development.yaml + ml/config/schemas.py",
                    "source_definition": f"model_search_domains.models.{model_key}.fixed_parameters.{fp_name}",
                    "library_constructor_mapping": f"{model_key}.{fp_name}",
                    "control_ownership": "internally_controlled",
                }
            )

        for rt_name in fam_cfg.runtime_resolved_parameters:
            cap = min(DEFAULT_MAX_REQUEST_N_JOBS, cfg.resources.max_structural_n_jobs)
            records.append(
                {
                    "model_id": model_key,
                    "supported_in_phase6_factory": is_candidate_factory,
                    "parameter_name": rt_name,
                    "parameter_role": "runtime_resolved",
                    "accepted_type": "int",
                    "required": False,
                    "default_value": int(cfg.resources.default_estimator_n_jobs),
                    "default_source": "configs/ml/development.yaml (resources.default_estimator_n_jobs)",
                    "min_value": 1,
                    "max_value": int(cap),
                    "step": 1,
                    "log_scale": False,
                    "boundary_inclusion": "inclusive_both",
                    "enumerated_values": None,
                    "conditional_constraints": f"Bounded by DEFAULT_MAX_REQUEST_N_JOBS={DEFAULT_MAX_REQUEST_N_JOBS}; arbitrary caller override in hyperparameters rejected.",
                    "source_file": "configs/ml/development.yaml + ml/contracts_proposal.py",
                    "source_definition": f"model_search_domains.models.{model_key}.runtime_resolved_parameters",
                    "library_constructor_mapping": f"{model_key}.{rt_name}",
                    "control_ownership": "internally_controlled_runtime",
                }
            )

    return records
