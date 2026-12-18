"""Deterministic canonical scientific experiment signatures for duplicate detection."""

from __future__ import annotations

from enum import Enum
import hashlib
import json
from types import MappingProxyType
from typing import Any

from shared.constants import SUPPORTED_TRAINING_PROTOCOL_VERSIONS, TRAINING_PROTOCOL_VERSION
from shared.hyperparameters import validate_initial_agent_search_parameters
from shared.schemas import ExperimentRequest, revalidate_experiment_request
from shared.validators import validate_protocol_version

_STRICT_INT_PARAMS: frozenset[str] = frozenset({
    "n_estimators",
    "max_depth",
    "min_samples_split",
    "min_samples_leaf",
    "scale_pos_weight",
})

_FLOAT_CANONICAL_PARAMS: frozenset[str] = frozenset({
    "C",
    "learning_rate",
    "subsample",
    "colsample_bytree",
    "min_child_weight",
    "reg_lambda",
})


def _canonicalize_scalar(key: str, value: Any) -> Any:
    if isinstance(value, Enum):
        value = value.value
    if value is None:
        return None
    if type(value) is bool:
        return value
    if key in _STRICT_INT_PARAMS:
        if type(value) is int:
            return value
        if type(value) is float and value.is_integer():
            return int(value)
        raise ValueError(f"Expected integer-equivalent value for {key!r}")
    if key in _FLOAT_CANONICAL_PARAMS:
        val_f = float(value)
        return 0.0 if val_f == 0.0 else val_f
    if key == "max_features":
        if type(value) is str:
            return value
        return float(value)
    return value


def canonicalize_active_hyperparameters(
    model_type: str,
    hyperparameters: Any,
) -> dict[str, Any]:
    """Validate complete active search parameters and return canonical sorted dict.

    Canonicalizes equivalent valid integer/float representations on numeric domains
    without rounding distinct floats and without conflating booleans with integers.
    """

    source = dict(hyperparameters) if type(hyperparameters) is MappingProxyType else hyperparameters
    validated = validate_initial_agent_search_parameters(
        model_type,
        source,
        require_complete=True,
    )
    if model_type == "dummy_prior" and not validated:
        validated = {"strategy": "prior"}

    return {
        key: _canonicalize_scalar(key, validated[key])
        for key in sorted(validated.keys())
    }


def compute_experiment_signature(
    request: ExperimentRequest,
    *,
    training_protocol_version: str = TRAINING_PROTOCOL_VERSION,
) -> str:
    """Compute a deterministic 64-hex SHA-256 scientific signature for an ExperimentRequest.

    Includes model, canonical active hyperparameters, dataset/feature/split identities,
    fixed seed/folds/calibration/threshold, and evaluation/training protocol versions.
    Excludes execution identities (campaign_id, run_id, experiment_id, attempt,
    optuna_trial_number, parent_mlflow_run_id) and timestamps.
    """

    req = revalidate_experiment_request(request)
    checked_train_proto = validate_protocol_version(
        training_protocol_version,
        field_name="training_protocol_version",
        supported_versions=SUPPORTED_TRAINING_PROTOCOL_VERSIONS,
    )
    canonical_hp = canonicalize_active_hyperparameters(
        req.model_type.value,
        req.hyperparameters,
    )

    canonical_payload = {
        "calibration_method": req.calibration_method,
        "cv_folds": req.cv_folds,
        "dataset_fingerprint": req.dataset_fingerprint,
        "dataset_version": req.dataset_version,
        "decision_threshold": float(req.decision_threshold),
        "evaluation_protocol_version": req.evaluation_protocol_version,
        "feature_bundle": req.feature_bundle,
        "feature_schema_version": req.feature_schema_version,
        "hyperparameters": canonical_hp,
        "model_type": req.model_type.value,
        "preprocessing_profile": req.preprocessing_profile,
        "random_seed": req.random_seed,
        "split_manifest_id": req.split_manifest_id,
        "training_protocol_version": checked_train_proto,
    }
    encoded = json.dumps(
        canonical_payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
