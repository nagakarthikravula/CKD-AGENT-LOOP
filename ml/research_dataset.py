"""Isolated research-only V2 training dataset loader, validator, and Phase 5 interface.

Security & trust-model boundary (M1-A10-FINAL):
- Disabled by default (`research_mode_enabled=False`) and requires explicit
  actual-training-data authorization before reading the approved training file.
- Scoped strictly to `data/datasets/train.csv` with pinned V2 raw size & SHA-256.
- Explicitly sets `provenance_mode="LOCAL_SUPERVISED_RESEARCH_ONLY"`,
  `production_lineage_eligible=False`, and `restricted_runtime_isolation_verified=False`.
- Never calls, alters, or bypasses `ml.data_access`, `ml.data_loader.load_development_data`,
  `ml.actual_verification`, or `scripts.launch_development_verification`.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import os
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ml.config import (
    AUTHORIZED_DEV_DATASET_RELPATH,
    EXPECTED_FEATURE_BUNDLE,
    EXPECTED_RAW_TRAIN_SHA256,
    METADATA_EXCLUSIONS,
    PRIMARY_TARGET_COLUMN,
    TARGET_EXCLUSIONS,
    VERIFIED_V2_NUMERIC_PREDICTORS,
    ConfigurationError,
    DevelopmentConfig,
    load_development_config,
    resolve_development_dataset_path,
)
from ml.config.schemas import VERIFIED_V2_BINARY_INDICATORS
from ml.data_access import MAX_SOURCE_FILE_BYTES, AccessMode
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.data_loader import parse_verified_csv_bytes
from ml.data_validator import (
    EXPECTED_DEV_SPLIT_TOKEN,
    EXPECTED_PREDICTION_MONTHS,
    EXPECTED_SEX_CATEGORIES,
    validate_source_schemas_against_config,
)
from ml.dataset_fingerprint import (
    DATASET_FINGERPRINT_PROTOCOL_VERSION,
    NULLABLE_HISTORICAL_FLOAT_PREDICTORS,
    ORDERED_V2_PREDICTORS,
    ROW_ORDERING_POLICY,
    TARGET_SCHEMA_IDENTITY,
    compute_canonical_digest_from_frames,
    validate_strict_float64_scalar,
    validate_strict_int64_scalar,
)
from ml.runtime_boundary import read_verified_file_snapshot_bounded

RESEARCH_MODE_ENABLED_DEFAULT = False
RESEARCH_DATASET_SCOPE = "RESEARCH_V2_TRAINING_ONLY"
RESEARCH_PROVENANCE_MODE = "LOCAL_SUPERVISED_RESEARCH_ONLY"
SYNTHETIC_TEST_PROVENANCE_MODE = "LOCAL_SYNTHETIC_RESEARCH_TEST_ONLY"
EXPECTED_ACTUAL_TRAIN_SIZE_BYTES = 8887715
EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT = "5b1a7959237ac310e0bcb719fd1149e2e42a1da6ff8cd06a5638aa00a3e6b1c2"
EXPECTED_CONFIG_AND_SCHEMA_SHA256S: dict[str, tuple[str, int]] = {
    "configs/ml/development.yaml": ("612d9f33dda28fe98e46508a67cdffa584f2696fa401e4723e494dc44493eed2", 10472),
    "data/schema/feature_schema.json": ("6e94d7224a434ef8e10ff0f6058842e1788f0a197d83481c5e346b3df0c3b179", 2685),
    "data/schema/feature_dictionary.csv": ("0ca04b1b95d917d113ed516325aaa1cbf9e28229f4825b12bd82fb43065127d4", 1376),
    "data/schema/target_schema.json": ("168ebcac8b0d6da9d7e0238b2ed23486074faa106e28bb8b8596f8d08c43f5a6", 536),
}
DEFERRED_PRODUCTION_CONTROLS: tuple[str, ...] = (
    "separate_windows_requester_and_operator_accounts:DEFERRED_TO_PRODUCTION_HARDENING",
    "enterprise_acl_provisioning:DEFERRED_TO_PRODUCTION_HARDENING",
    "docker_cross_identity_verification:DEFERRED_TO_PRODUCTION_HARDENING",
    "system_wide_protected_python_installation:DEFERRED_TO_PRODUCTION_HARDENING",
    "operator_trust_anchor_provisioning:DEFERRED_TO_PRODUCTION_HARDENING",
    "production_authority_registry_and_ledger_provisioning:DEFERRED_TO_PRODUCTION_HARDENING",
    "p1a_1_p1a_2_p1b_feasibility_and_provisioning:DEFERRED_TO_PRODUCTION_HARDENING",
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_INT64_MAX = 2**63 - 1
_PROCESS_PROVENANCE_NONCE: bytes = os.urandom(32)
_TRUSTED_ORIGIN_ROUTE_SYNTHETIC = "load_synthetic_research_test_dataset"
_TRUSTED_ORIGIN_ROUTE_ACTUAL = "load_research_development_dataset"


def _compute_context_provenance_tag(
    *,
    origin_route: str,
    provenance_mode: str,
    dataset_scope: str,
    raw_source_sha256: str,
    canonical_dataset_fingerprint: str,
    row_count: int,
    patient_count: int,
    ordered_feature_names: tuple[str, ...],
    feature_schema_version: str,
    target_schema_identity: str,
    authorization_reference: str,
) -> str:
    payload = "|".join(
        [
            origin_route,
            provenance_mode,
            dataset_scope,
            raw_source_sha256,
            canonical_dataset_fingerprint,
            str(int(row_count)),
            str(int(patient_count)),
            ",".join(ordered_feature_names),
            feature_schema_version,
            target_schema_identity,
            authorization_reference,
        ]
    ).encode("utf-8")
    return hmac.new(_PROCESS_PROVENANCE_NONCE, payload, hashlib.sha256).hexdigest()
_PROHIBITED_SCOPES = frozenset(
    {
        "VALIDATION",
        "OFFICIAL_VALIDATION",
        "OPTIONAL_TARGETS",
        "TRAIN_OPTIONAL_TARGETS",
        "VALIDATION_OPTIONAL_TARGETS",
        "RESTRICTED_FINAL",
        "JUDGE_EVALUATION",
        "PRODUCTION",
    }
)


@dataclass(frozen=True)
class ResearchValidationReport:
    """Sanitized aggregate validation report for locally supervised research runs."""

    validation_status: str
    provenance_mode: str
    dataset_scope: str
    verification_pass_label: str
    authorization_reference: str
    dataset_version: str
    feature_schema_version: str
    target_schema_identity: str
    feature_bundle: str
    raw_source_sha256: str
    raw_source_size_bytes: int
    canonical_dataset_fingerprint: str
    fingerprint_protocol_version: str
    row_ordering_policy: str
    partition_identity: str
    row_count: int
    patient_count: int
    feature_count: int
    ordered_feature_names: tuple[str, ...]
    target_distribution: dict[str, int]
    aggregate_missingness: dict[str, int]
    missingness_by_prediction_month: dict[str, dict[str, int]]
    landmark_distribution: dict[str, int]
    sex_distribution: dict[str, int]
    constant_predictors_observed: tuple[str, ...]
    duplicate_row_count: int
    duplicate_landmark_count: int
    duplicate_patient_month_count: int
    schema_checks_passed: bool
    leakage_checks_passed: bool
    dtype_checks_passed: bool
    release_counts_enforced: bool
    schema_and_config_identities: dict[str, dict[str, Any]]
    production_lineage_eligible: bool = False
    restricted_runtime_isolation_verified: bool = False
    deferred_production_controls: tuple[str, ...] = DEFERRED_PRODUCTION_CONTROLS
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.production_lineage_eligible is not False:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Research validation reports cannot assert production_lineage_eligible=True.",
            )
        if self.restricted_runtime_isolation_verified is not False:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Research validation reports cannot claim restricted_runtime_isolation_verified=True.",
            )
        if self.provenance_mode not in {RESEARCH_PROVENANCE_MODE, SYNTHETIC_TEST_PROVENANCE_MODE}:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Unsupported research provenance_mode.",
            )
        object.__setattr__(self, "target_distribution", dict(self.target_distribution))
        object.__setattr__(self, "aggregate_missingness", dict(self.aggregate_missingness))
        object.__setattr__(
            self,
            "missingness_by_prediction_month",
            {k: dict(v) for k, v in self.missingness_by_prediction_month.items()},
        )
        object.__setattr__(self, "landmark_distribution", dict(self.landmark_distribution))
        object.__setattr__(self, "sex_distribution", dict(self.sex_distribution))
        object.__setattr__(
            self,
            "schema_and_config_identities",
            {k: dict(v) for k, v in self.schema_and_config_identities.items()},
        )


@dataclass(frozen=True, init=False)
class ResearchDatasetContext:
    """Validated, mutation-guarded research DatasetContext for Phase 5 handoff.

    Exposes defensive copies of X (37 predictors), y (binary target), groups (patient_id),
    metadata, and sanitized provenance/report without authorizing production lineage.
    """

    dataset_version: str
    feature_schema_version: str
    target_schema_identity: str
    feature_bundle: str
    ordered_feature_names: tuple[str, ...]
    raw_source_sha256: str
    raw_source_size_bytes: int
    canonical_dataset_fingerprint: str
    fingerprint_protocol_version: str
    row_ordering_policy: str
    partition_identity: str
    row_count: int
    patient_count: int
    provenance_mode: str
    dataset_scope: str
    dataset_verified: bool
    production_lineage_eligible: bool
    restricted_runtime_isolation_verified: bool
    authorization_reference: str
    _validation_report: ResearchValidationReport
    _X: pd.DataFrame
    _y: pd.Series
    _groups: pd.Series
    _metadata: pd.DataFrame

    def __init__(
        self,
        *,
        dataset_version: str,
        feature_schema_version: str,
        target_schema_identity: str,
        feature_bundle: str,
        ordered_feature_names: tuple[str, ...],
        raw_source_sha256: str,
        raw_source_size_bytes: int,
        canonical_dataset_fingerprint: str,
        fingerprint_protocol_version: str,
        row_ordering_policy: str,
        partition_identity: str,
        row_count: int,
        patient_count: int,
        provenance_mode: str,
        dataset_scope: str,
        authorization_reference: str,
        validation_report: ResearchValidationReport,
        _X: pd.DataFrame,
        _y: pd.Series,
        _groups: pd.Series,
        _metadata: pd.DataFrame,
        dataset_verified: bool = True,
        production_lineage_eligible: bool = False,
        restricted_runtime_isolation_verified: bool = False,
        _loader_origin_route: str | None = None,
        _loader_provenance_tag: str | None = None,
    ) -> None:
        if not isinstance(_X, pd.DataFrame) or not isinstance(_metadata, pd.DataFrame):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Internal feature and metadata frames must be pandas DataFrames.",
            )
        if not isinstance(_y, pd.Series) or not isinstance(_groups, pd.Series):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Internal target and group vectors must be pandas Series.",
            )
        if not isinstance(validation_report, ResearchValidationReport):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "validation_report must be a ResearchValidationReport instance.",
            )

        object.__setattr__(self, "dataset_version", dataset_version)
        object.__setattr__(self, "feature_schema_version", feature_schema_version)
        object.__setattr__(self, "target_schema_identity", target_schema_identity)
        object.__setattr__(self, "feature_bundle", feature_bundle)
        object.__setattr__(self, "ordered_feature_names", tuple(ordered_feature_names))
        object.__setattr__(self, "raw_source_sha256", raw_source_sha256)
        object.__setattr__(self, "raw_source_size_bytes", raw_source_size_bytes)
        object.__setattr__(self, "canonical_dataset_fingerprint", canonical_dataset_fingerprint)
        object.__setattr__(self, "fingerprint_protocol_version", fingerprint_protocol_version)
        object.__setattr__(self, "row_ordering_policy", row_ordering_policy)
        object.__setattr__(self, "partition_identity", partition_identity)
        object.__setattr__(self, "row_count", row_count)
        object.__setattr__(self, "patient_count", patient_count)
        object.__setattr__(self, "provenance_mode", provenance_mode)
        object.__setattr__(self, "dataset_scope", dataset_scope)
        object.__setattr__(self, "dataset_verified", dataset_verified)
        object.__setattr__(self, "production_lineage_eligible", production_lineage_eligible)
        object.__setattr__(self, "restricted_runtime_isolation_verified", restricted_runtime_isolation_verified)
        object.__setattr__(self, "authorization_reference", authorization_reference)
        object.__setattr__(self, "_loader_origin_route", _loader_origin_route)
        object.__setattr__(self, "_loader_provenance_tag", _loader_provenance_tag)
        object.__setattr__(self, "_validation_report", copy.deepcopy(validation_report))
        object.__setattr__(self, "_X", _X.copy(deep=True))
        object.__setattr__(self, "_y", _y.copy(deep=True))
        object.__setattr__(self, "_groups", _groups.copy(deep=True))
        object.__setattr__(self, "_metadata", _metadata.copy(deep=True))
        self.verify_integrity()

    def verify_integrity(self) -> None:
        """Re-verify structural, alignment, leakage, dtype, fingerprint, and non-production invariants."""
        if self.dataset_verified is not True:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "ResearchDatasetContext requires dataset_verified=True.",
            )
        if self.production_lineage_eligible is not False or self.restricted_runtime_isolation_verified is not False:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "ResearchDatasetContext cannot establish production lineage eligibility or restricted OS isolation.",
            )
        if self.provenance_mode not in {RESEARCH_PROVENANCE_MODE, SYNTHETIC_TEST_PROVENANCE_MODE}:
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Invalid research provenance_mode.")
        if self.dataset_scope != RESEARCH_DATASET_SCOPE:
            raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, "Invalid research dataset_scope.")
        if self.dataset_version != "V2" or self.feature_schema_version != "2.0" or self.feature_bundle != EXPECTED_FEATURE_BUNDLE:
            raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "ResearchDatasetContext schema metadata mismatch.")
        if self.target_schema_identity != TARGET_SCHEMA_IDENTITY:
            raise DataPipelineError(DataErrorCode.DATA_TARGET_INVALID, "Target schema identity mismatch.")
        if self.fingerprint_protocol_version != DATASET_FINGERPRINT_PROTOCOL_VERSION or self.row_ordering_policy != ROW_ORDERING_POLICY:
            raise DataPipelineError(DataErrorCode.DATA_FINGERPRINT_ERROR, "Fingerprint protocol metadata mismatch.")
        if self.partition_identity != EXPECTED_DEV_SPLIT_TOKEN:
            raise DataPipelineError(DataErrorCode.DATA_PARTITION_INVALID, "ResearchDatasetContext requires train split.")

        if tuple(self._X.columns) != ORDERED_V2_PREDICTORS or tuple(self.ordered_feature_names) != ORDERED_V2_PREDICTORS:
            raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "Feature columns do not match ordered 37 V2 predictors.")
        if set(self._X.columns) & (set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS)):
            raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Prohibited metadata/target column in X.")
        if tuple(self._metadata.columns) != METADATA_EXCLUSIONS:
            raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Metadata schema mismatch.")

        n = len(self._X)
        if n <= 0 or n != self.row_count or len(self._y) != n or len(self._groups) != n or len(self._metadata) != n:
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Row alignment mismatch inside ResearchDatasetContext.")
        if not (self._X.index.equals(self._y.index) and self._X.index.equals(self._groups.index) and self._X.index.equals(self._metadata.index)):
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Index alignment broken inside ResearchDatasetContext.")

        landmarks = self._metadata["landmark_id"].tolist()
        patients = self._metadata["patient_id"].tolist()
        if len(set(landmarks)) != n or landmarks != sorted(landmarks):
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Canonical landmark ordering or uniqueness violated.")
        if self._groups.tolist() != patients or len(set(patients)) != self.patient_count:
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Group vector or patient count mismatch.")

        pos_count = sum(
            1
            for v in self._y.tolist()
            if validate_strict_int64_scalar(v, col_name=PRIMARY_TARGET_COLUMN, min_value=0, max_value=1, is_target=True) == 1
        )
        for col in VERIFIED_V2_NUMERIC_PREDICTORS:
            allow_null = col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS
            for nv in self._X[col].tolist():
                validate_strict_float64_scalar(nv, col_name=col, allow_missing=allow_null)

        recomputed = compute_canonical_digest_from_frames(
            X=self._X,
            y=self._y,
            groups=self._groups,
            metadata=self._metadata,
            dataset_version=self.dataset_version,
            feature_schema_version=self.feature_schema_version,
            target_schema_identity=self.target_schema_identity,
            feature_bundle=self.feature_bundle,
            ordered_predictors=self.ordered_feature_names,
            partition_identity=self.partition_identity,
        )
        if recomputed != self.canonical_dataset_fingerprint:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "ResearchDatasetContext canonical fingerprint mismatch (stale or mutated state).",
            )

        rep = self._validation_report
        if (
            rep.validation_status != "PASS"
            or rep.provenance_mode != self.provenance_mode
            or rep.canonical_dataset_fingerprint != self.canonical_dataset_fingerprint
            or rep.raw_source_sha256 != self.raw_source_sha256
            or rep.raw_source_size_bytes != self.raw_source_size_bytes
            or rep.row_count != n
            or rep.patient_count != self.patient_count
            or rep.target_distribution != {"positive_1": pos_count, "negative_0": n - pos_count}
            or rep.production_lineage_eligible is not False
            or rep.restricted_runtime_isolation_verified is not False
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "ResearchValidationReport invariants mismatch ResearchDatasetContext.",
            )

    @property
    def validation_report(self) -> ResearchValidationReport:
        self.verify_integrity()
        return copy.deepcopy(self._validation_report)

    @property
    def X(self) -> pd.DataFrame:
        self.verify_integrity()
        return self._X.copy(deep=True)

    @property
    def y(self) -> pd.Series:
        self.verify_integrity()
        return self._y.copy(deep=True)

    @property
    def groups(self) -> pd.Series:
        self.verify_integrity()
        return self._groups.copy(deep=True)

    @property
    def metadata(self) -> pd.DataFrame:
        self.verify_integrity()
        return self._metadata.copy(deep=True)


def _validate_research_controls(
    *,
    research_mode_enabled: bool,
    actual_data_authorized: bool,
    authorization_reference: str | None,
    dataset_scope: str,
    dataset_relative_path: str,
) -> None:
    if research_mode_enabled is not True:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Research dataset verification mode is disabled by default.",
        )
    if actual_data_authorized is not True or not isinstance(authorization_reference, str) or not authorization_reference.strip():
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Explicit Member 1 authorization is required before dataset access.",
        )
    if dataset_scope in _PROHIBITED_SCOPES or dataset_scope != RESEARCH_DATASET_SCOPE:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Research verification strictly permits training dataset scope RESEARCH_V2_TRAINING_ONLY.",
        )
    if dataset_relative_path != AUTHORIZED_DEV_DATASET_RELPATH:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Unexpected or prohibited dataset path rejected; only data/datasets/train.csv is permitted.",
        )


def verify_schema_and_config_identities(
    project_root: Path,
    *,
    enforce_pinned_hashes: bool = True,
) -> dict[str, dict[str, Any]]:
    """Compute and optionally enforce Phase 4 pinned config and source-schema digests (Q03)."""
    out: dict[str, dict[str, Any]] = {}
    for relpath, (exp_sha, exp_size) in EXPECTED_CONFIG_AND_SCHEMA_SHA256S.items():
        fpath = project_root / relpath
        sha, raw_bytes, st = read_verified_file_snapshot_bounded(
            fpath, max_bytes=1024 * 1024, reject_hardlinks=True
        )
        sz = len(raw_bytes) if len(raw_bytes) == int(st.st_size) else int(st.st_size)
        if enforce_pinned_hashes and (sha != exp_sha or sz != exp_size):
            raise DataPipelineError(
                DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
                f"Schema or configuration file identity mismatch for {relpath}.",
                safe_context={"expected_sha256": exp_sha, "actual_sha256": sha, "actual_byte_size": sz},
            )
        out[relpath] = {"sha256": sha, "size_bytes": sz, "pinned_match": sha == exp_sha and sz == exp_size}
    return out


def _validate_and_build_research_context(
    *,
    raw_bytes: bytes,
    raw_sha256: str,
    raw_size_bytes: int,
    config: DevelopmentConfig,
    provenance_mode: str,
    authorization_reference: str,
    verification_pass_label: str,
    schema_and_config_identities: dict[str, dict[str, Any]],
    enforce_v2_release_counts: bool,
    enforce_v2_landmark_missingness: bool = True,
    require_3_landmarks_per_patient: bool = True,
) -> ResearchDatasetContext:
    parsed = parse_verified_csv_bytes(
        raw_bytes,
        raw_sha256=raw_sha256,
        access_mode=AccessMode.AUTHORIZED_V2_DEVELOPMENT,
        source_label="research://data/datasets/train.csv",
    )
    if parsed.duplicate_row_count > 0:
        raise DataPipelineError(
            DataErrorCode.DATA_CSV_INVALID,
            "Exact duplicate rows detected in dataset.",
            safe_context={"duplicate_row_count": int(parsed.duplicate_row_count)},
        )

    X = parsed.X
    y = parsed.y
    groups = parsed.groups
    metadata = parsed.metadata
    n = len(X)

    if tuple(X.columns) != ORDERED_V2_PREDICTORS or "mean_hba1c" not in X.columns or "mean_hba1c_pct" in X.columns:
        raise DataPipelineError(DataErrorCode.DATA_FEATURE_INVALID, "Predictor columns mismatch approved V2 37 predictors.")
    if set(X.columns) & (set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS)):
        raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Prohibited metadata/target column detected in X.")
    if tuple(metadata.columns) != METADATA_EXCLUSIONS:
        raise DataPipelineError(DataErrorCode.DATA_SCHEMA_MISMATCH, "Metadata schema mismatch.")

    if any(sp != EXPECTED_DEV_SPLIT_TOKEN for sp in metadata["split"].tolist()):
        raise DataPipelineError(DataErrorCode.DATA_PARTITION_INVALID, "Unauthorized split value detected.")

    patient_vals = metadata["patient_id"].tolist()
    landmark_vals = metadata["landmark_id"].tolist()
    month_vals = metadata["prediction_month"].tolist()
    if any(not isinstance(v, str) or not v.strip() for v in patient_vals):
        raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Missing or invalid patient_id.")
    if any(not isinstance(v, str) or not v.strip() for v in landmark_vals):
        raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Missing or invalid landmark_id.")
    if groups.tolist() != patient_vals:
        raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "groups misaligned with patient_id.")
    if len(set(landmark_vals)) != n:
        raise DataPipelineError(
            DataErrorCode.DATA_DUPLICATE_LANDMARK,
            "Duplicate landmark_id detected.",
            safe_context={"duplicate_landmark_count": n - len(set(landmark_vals))},
        )

    patient_month_map: dict[str, list[int]] = defaultdict(list)
    seen_pm: set[tuple[str, int]] = set()
    clean_months: list[int] = []
    for pid, pm in zip(patient_vals, month_vals):
        pm_int = validate_strict_int64_scalar(pm, col_name="prediction_month")
        if pm_int not in EXPECTED_PREDICTION_MONTHS:
            raise DataPipelineError(DataErrorCode.DATA_MISSINGNESS_INVALID, "Invalid prediction_month; expected {0, 6, 12}.")
        if (pid, pm_int) in seen_pm:
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Duplicate (patient_id, prediction_month) detected.")
        seen_pm.add((pid, pm_int))
        patient_month_map[pid].append(pm_int)
        clean_months.append(pm_int)

    if enforce_v2_release_counts or require_3_landmarks_per_patient:
        incomplete = sum(1 for ms in patient_month_map.values() if set(ms) != EXPECTED_PREDICTION_MONTHS or len(ms) != 3)
        if incomplete > 0:
            raise DataPipelineError(
                DataErrorCode.DATA_PATIENT_GROUP_INVALID,
                "Patients lack complete {0, 6, 12} landmark triplets.",
                safe_context={"incomplete_patient_count": incomplete},
            )

    pos_count = sum(
        1
        for v in y.tolist()
        if validate_strict_int64_scalar(v, col_name=PRIMARY_TARGET_COLUMN, min_value=0, max_value=1, is_target=True) == 1
    )
    neg_count = n - pos_count

    sex_vals = X["sex"].tolist()
    if any(not isinstance(v, str) or v not in EXPECTED_SEX_CATEGORIES for v in sex_vals):
        raise DataPipelineError(DataErrorCode.DATA_TYPE_INVALID, "Invalid categorical value in 'sex'.")
    sex_counts = Counter(sex_vals)

    for bcol in VERIFIED_V2_BINARY_INDICATORS:
        for v in X[bcol].tolist():
            validate_strict_int64_scalar(v, col_name=bcol, min_value=0, max_value=1)
    for v in X["visit_count"].tolist():
        validate_strict_int64_scalar(v, col_name="visit_count", min_value=0, max_value=_INT64_MAX)

    aggregate_missingness: dict[str, int] = {}
    missing_by_month: dict[str, dict[str, int]] = {"0": {}, "6": {}, "12": {}}
    month_series = pd.Series(clean_months, index=metadata.index, dtype=np.int64)
    landmark_dist = {str(m): int((month_series == m).sum()) for m in (0, 6, 12)}

    for col in VERIFIED_V2_NUMERIC_PREDICTORS:
        allow_null = col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS
        arr = np.asarray(
            [validate_strict_float64_scalar(nv, col_name=col, allow_missing=allow_null) for nv in X[col].tolist()],
            dtype=np.float64,
        )
        is_nan = np.isnan(arr)
        total_miss = int(np.sum(is_nan))
        aggregate_missingness[col] = total_miss

        if col not in NULLABLE_HISTORICAL_FLOAT_PREDICTORS and total_miss > 0:
            raise DataPipelineError(
                DataErrorCode.DATA_MISSINGNESS_INVALID,
                "Unexpected missing value in non-nullable predictor.",
                safe_context={"column": col, "missing_count": total_miss},
            )
        if col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS and enforce_v2_landmark_missingness:
            for m in (0, 6, 12):
                mask = (month_series == m).to_numpy()
                if not np.any(mask):
                    continue
                m_miss = int(np.sum(is_nan[mask]))
                m_total = int(np.sum(mask))
                missing_by_month[str(m)][col] = m_miss
                if m == 0 and m_miss != m_total:
                    raise DataPipelineError(
                        DataErrorCode.DATA_MISSINGNESS_INVALID,
                        "Structural missingness violation at prediction_month=0.",
                        safe_context={"column": col},
                    )
                if m == 6 and col == "egfr_change_12m" and m_miss != m_total:
                    raise DataPipelineError(
                        DataErrorCode.DATA_MISSINGNESS_INVALID,
                        "Structural missingness violation at prediction_month=6.",
                        safe_context={"column": col},
                    )
                if m == 6 and col != "egfr_change_12m" and m_miss != 0:
                    raise DataPipelineError(
                        DataErrorCode.DATA_MISSINGNESS_INVALID,
                        "Unexpected missing value at prediction_month=6.",
                        safe_context={"column": col},
                    )
                if m == 12 and m_miss != 0:
                    raise DataPipelineError(
                        DataErrorCode.DATA_MISSINGNESS_INVALID,
                        "Structural missingness violation at prediction_month=12.",
                        safe_context={"column": col},
                    )
    aggregate_missingness["sex"] = 0

    if enforce_v2_release_counts:
        ds = config.dataset_identity
        if (
            n != ds.expected_rows
            or len(patient_month_map) != ds.expected_patients
            or pos_count != ds.positive_target_rows
            or neg_count != ds.negative_target_rows
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_SCHEMA_MISMATCH,
                "Observed row/patient/target counts do not match verified V2 requirements.",
                safe_context={
                    "observed_rows": n,
                    "observed_patients": len(patient_month_map),
                    "observed_pos": pos_count,
                    "observed_neg": neg_count,
                },
            )
        if any(landmark_dist[str(m)] != ds.expected_patients for m in (0, 6, 12)):
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Expected 7,000 rows per prediction_month {0, 6, 12}.")
        if aggregate_missingness["egfr_change_12m"] != 14000 or any(
            aggregate_missingness[c] != 7000
            for c in (NULLABLE_HISTORICAL_FLOAT_PREDICTORS - {"egfr_change_12m"})
        ):
            raise DataPipelineError(DataErrorCode.DATA_MISSINGNESS_INVALID, "Observed missingness mismatches 14,000 / 7,000 expectations.")

    constant_observed = tuple(col for col in VERIFIED_V2_NUMERIC_PREDICTORS if X[col].nunique(dropna=True) <= 1)

    order = sorted(range(n), key=lambda i: str(metadata["landmark_id"].iloc[i]))
    x_canon = X.iloc[order].reset_index(drop=True)
    y_canon = y.iloc[order].reset_index(drop=True)
    g_canon = groups.iloc[order].reset_index(drop=True)
    m_canon = metadata.iloc[order].reset_index(drop=True)

    canonical_fp = compute_canonical_digest_from_frames(
        X=x_canon,
        y=y_canon,
        groups=g_canon,
        metadata=m_canon,
        dataset_version=config.dataset_identity.dataset_version,
        feature_schema_version=config.feature_target_policy.feature_schema_version,
        target_schema_identity=TARGET_SCHEMA_IDENTITY,
        feature_bundle=config.feature_target_policy.feature_bundle,
        ordered_predictors=ORDERED_V2_PREDICTORS,
        partition_identity=EXPECTED_DEV_SPLIT_TOKEN,
    )

    report = ResearchValidationReport(
        validation_status="PASS",
        provenance_mode=provenance_mode,
        dataset_scope=RESEARCH_DATASET_SCOPE,
        verification_pass_label=verification_pass_label,
        authorization_reference=authorization_reference,
        dataset_version=config.dataset_identity.dataset_version,
        feature_schema_version=config.feature_target_policy.feature_schema_version,
        target_schema_identity=TARGET_SCHEMA_IDENTITY,
        feature_bundle=EXPECTED_FEATURE_BUNDLE,
        raw_source_sha256=raw_sha256,
        raw_source_size_bytes=raw_size_bytes,
        canonical_dataset_fingerprint=canonical_fp,
        fingerprint_protocol_version=DATASET_FINGERPRINT_PROTOCOL_VERSION,
        row_ordering_policy=ROW_ORDERING_POLICY,
        partition_identity=EXPECTED_DEV_SPLIT_TOKEN,
        row_count=n,
        patient_count=len(patient_month_map),
        feature_count=len(ORDERED_V2_PREDICTORS),
        ordered_feature_names=ORDERED_V2_PREDICTORS,
        target_distribution={"positive_1": pos_count, "negative_0": neg_count},
        aggregate_missingness=aggregate_missingness,
        missingness_by_prediction_month=missing_by_month,
        landmark_distribution=landmark_dist,
        sex_distribution={k: int(v) for k, v in sorted(sex_counts.items())},
        constant_predictors_observed=constant_observed,
        duplicate_row_count=parsed.duplicate_row_count,
        duplicate_landmark_count=0,
        duplicate_patient_month_count=0,
        schema_checks_passed=True,
        leakage_checks_passed=True,
        dtype_checks_passed=True,
        release_counts_enforced=enforce_v2_release_counts,
        schema_and_config_identities=schema_and_config_identities,
        production_lineage_eligible=False,
        restricted_runtime_isolation_verified=False,
        limitations=(
            "Simulated CKD progression dataset (clinical_validation=False); locally supervised research verification only, not restricted-runtime or clinical validation.",
        ),
    )

    origin_route = (
        _TRUSTED_ORIGIN_ROUTE_SYNTHETIC
        if provenance_mode == SYNTHETIC_TEST_PROVENANCE_MODE
        else _TRUSTED_ORIGIN_ROUTE_ACTUAL
    )
    prov_tag = _compute_context_provenance_tag(
        origin_route=origin_route,
        provenance_mode=provenance_mode,
        dataset_scope=RESEARCH_DATASET_SCOPE,
        raw_source_sha256=raw_sha256,
        canonical_dataset_fingerprint=canonical_fp,
        row_count=n,
        patient_count=len(patient_month_map),
        ordered_feature_names=ORDERED_V2_PREDICTORS,
        feature_schema_version=config.feature_target_policy.feature_schema_version,
        target_schema_identity=TARGET_SCHEMA_IDENTITY,
        authorization_reference=authorization_reference,
    )

    return ResearchDatasetContext(
        dataset_version=config.dataset_identity.dataset_version,
        feature_schema_version=config.feature_target_policy.feature_schema_version,
        target_schema_identity=TARGET_SCHEMA_IDENTITY,
        feature_bundle=EXPECTED_FEATURE_BUNDLE,
        ordered_feature_names=ORDERED_V2_PREDICTORS,
        raw_source_sha256=raw_sha256,
        raw_source_size_bytes=raw_size_bytes,
        canonical_dataset_fingerprint=canonical_fp,
        fingerprint_protocol_version=DATASET_FINGERPRINT_PROTOCOL_VERSION,
        row_ordering_policy=ROW_ORDERING_POLICY,
        partition_identity=EXPECTED_DEV_SPLIT_TOKEN,
        row_count=n,
        patient_count=len(patient_month_map),
        provenance_mode=provenance_mode,
        dataset_scope=RESEARCH_DATASET_SCOPE,
        authorization_reference=authorization_reference,
        validation_report=report,
        _X=x_canon,
        _y=y_canon,
        _groups=g_canon,
        _metadata=m_canon,
        dataset_verified=True,
        production_lineage_eligible=False,
        restricted_runtime_isolation_verified=False,
        _loader_origin_route=origin_route,
        _loader_provenance_tag=prov_tag,
    )


def verify_trusted_synthetic_context_provenance(ctx: ResearchDatasetContext) -> dict[str, Any]:
    """Verify ResearchDatasetContext originated from the approved synthetic loader route (P8-R02)."""
    if not isinstance(ctx, ResearchDatasetContext):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Trusted provenance check requires a ResearchDatasetContext instance.",
        )
    ctx.verify_integrity()
    if ctx.provenance_mode != SYNTHETIC_TEST_PROVENANCE_MODE:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Trusted synthetic context requires synthetic test provenance mode.",
        )
    origin_route = getattr(ctx, "_loader_origin_route", None)
    tag = getattr(ctx, "_loader_provenance_tag", None)
    if origin_route != _TRUSTED_ORIGIN_ROUTE_SYNTHETIC or not isinstance(tag, str) or not tag:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "ResearchDatasetContext lacks approved synthetic loader construction provenance.",
        )
    expected = _compute_context_provenance_tag(
        origin_route=_TRUSTED_ORIGIN_ROUTE_SYNTHETIC,
        provenance_mode=ctx.provenance_mode,
        dataset_scope=ctx.dataset_scope,
        raw_source_sha256=ctx.raw_source_sha256,
        canonical_dataset_fingerprint=ctx.canonical_dataset_fingerprint,
        row_count=ctx.row_count,
        patient_count=ctx.patient_count,
        ordered_feature_names=ctx.ordered_feature_names,
        feature_schema_version=ctx.feature_schema_version,
        target_schema_identity=ctx.target_schema_identity,
        authorization_reference=ctx.authorization_reference,
    )
    if not hmac.compare_digest(expected, tag):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "ResearchDatasetContext provenance tag failed HMAC verification.",
        )
    return {
        "trusted_loader_origin_verified": True,
        "origin_route": origin_route,
        "provenance_mode": ctx.provenance_mode,
        "canonical_dataset_fingerprint": ctx.canonical_dataset_fingerprint,
    }


def verify_trusted_actual_context_provenance(ctx: ResearchDatasetContext) -> dict[str, Any]:
    """Verify ResearchDatasetContext originated from the approved actual research loader route."""
    if not isinstance(ctx, ResearchDatasetContext):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Trusted provenance check requires a ResearchDatasetContext instance.",
        )
    ctx.verify_integrity()
    if ctx.provenance_mode != RESEARCH_PROVENANCE_MODE:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Trusted actual research context requires LOCAL_SUPERVISED_RESEARCH_ONLY provenance mode.",
        )
    if (
        ctx.raw_source_size_bytes != EXPECTED_ACTUAL_TRAIN_SIZE_BYTES
        or ctx.canonical_dataset_fingerprint != EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Trusted actual research context disagrees with approved V2 dataset identity.",
        )
    origin_route = getattr(ctx, "_loader_origin_route", None)
    tag = getattr(ctx, "_loader_provenance_tag", None)
    if origin_route != _TRUSTED_ORIGIN_ROUTE_ACTUAL or not isinstance(tag, str) or not tag:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "ResearchDatasetContext lacks approved actual loader construction provenance.",
        )
    expected = _compute_context_provenance_tag(
        origin_route=_TRUSTED_ORIGIN_ROUTE_ACTUAL,
        provenance_mode=ctx.provenance_mode,
        dataset_scope=ctx.dataset_scope,
        raw_source_sha256=ctx.raw_source_sha256,
        canonical_dataset_fingerprint=ctx.canonical_dataset_fingerprint,
        row_count=ctx.row_count,
        patient_count=ctx.patient_count,
        ordered_feature_names=ctx.ordered_feature_names,
        feature_schema_version=ctx.feature_schema_version,
        target_schema_identity=ctx.target_schema_identity,
        authorization_reference=ctx.authorization_reference,
    )
    if not hmac.compare_digest(expected, tag):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Actual ResearchDatasetContext provenance tag failed HMAC verification.",
        )
    return {
        "trusted_loader_origin_verified": True,
        "origin_route": origin_route,
        "provenance_mode": ctx.provenance_mode,
        "canonical_dataset_fingerprint": ctx.canonical_dataset_fingerprint,
    }


def init_access_telemetry() -> dict[str, Any]:
    """Create a structured actual-access state record distinguishing pre-access rejection vs post-read failure (Q02)."""
    return {
        "actual_dataset_access_state": "REJECTED_BEFORE_ACTUAL_ACCESS",
        "actual_train_csv_opened": False,
        "actual_dataset_access_attempted": False,
        "actual_dataset_bytes_read": False,
        "post_read_validation_failed": False,
    }


def load_research_development_dataset(
    *,
    project_root: Path = _REPO_ROOT,
    config_relpath: str = "configs/ml/development.yaml",
    research_mode_enabled: bool = RESEARCH_MODE_ENABLED_DEFAULT,
    actual_data_authorized: bool = False,
    authorization_reference: str | None = None,
    dataset_scope: str = RESEARCH_DATASET_SCOPE,
    dataset_relative_path: str = AUTHORIZED_DEV_DATASET_RELPATH,
    expected_raw_sha256: str = EXPECTED_RAW_TRAIN_SHA256,
    expected_size_bytes: int = EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    expected_canonical_fingerprint: str = EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    verification_pass_label: str = "RESEARCH_PASS_1",
    verify_source_schemas: bool = True,
    access_telemetry: dict[str, Any] | None = None,
) -> ResearchDatasetContext:
    """Explicitly authorized local research loader pinned strictly to E:/CKD_AGENT_LOOP/data/datasets/train.csv.

    Disabled by default (`research_mode_enabled=False`) and blocked unless
    `actual_data_authorized=True` with non-empty `authorization_reference`.
    Rejects arbitrary roots, overridden paths/checksums/canonical fingerprints, or schema-check bypasses (Q01-Q03).
    """
    telem = access_telemetry if access_telemetry is not None else init_access_telemetry()
    telem.update(init_access_telemetry())

    _validate_research_controls(
        research_mode_enabled=research_mode_enabled,
        actual_data_authorized=actual_data_authorized,
        authorization_reference=authorization_reference,
        dataset_scope=dataset_scope,
        dataset_relative_path=dataset_relative_path,
    )
    if expected_raw_sha256 != EXPECTED_RAW_TRAIN_SHA256:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "Cannot override pinned V2 expected_raw_sha256 on actual research path.",
        )
    if expected_size_bytes != EXPECTED_ACTUAL_TRAIN_SIZE_BYTES:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "Cannot override pinned V2 expected_size_bytes on actual research path.",
        )
    if expected_canonical_fingerprint != EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "Cannot override pinned V2 expected_canonical_fingerprint on actual research path.",
        )
    if verify_source_schemas is not True:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_CONTEXT_INVALID,
            "Source schema verification cannot be disabled on actual research path.",
        )
    if config_relpath != "configs/ml/development.yaml":
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_NOT_ALLOWED,
            "Actual research path permits only configs/ml/development.yaml.",
        )
    if project_root.resolve(strict=False) != _REPO_ROOT.resolve(strict=False):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Actual V2 research path strictly binds to the approved repository root.",
        )

    schema_cfg_identities = verify_schema_and_config_identities(project_root, enforce_pinned_hashes=True)

    try:
        config = load_development_config(project_root / config_relpath, project_root=project_root, verify_dataset_exists=False)
    except ConfigurationError as exc:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_CONTEXT_INVALID, f"Invalid config ({exc.code.value}).") from None

    if config.dataset_identity.raw_training_file_sha256 != EXPECTED_RAW_TRAIN_SHA256:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH, "Config SHA-256 mismatches V2 training identity.")

    try:
        resolved_dataset = resolve_development_dataset_path(
            config.dataset_identity.development_relative_path,
            project_root=project_root,
            must_exist=True,
        )
    except ConfigurationError as exc:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, f"Dataset path rejected ({exc.code.value}).") from None

    validate_source_schemas_against_config(config, project_root=project_root)

    telem["actual_dataset_access_attempted"] = True
    telem["actual_dataset_access_state"] = "ACTUAL_ACCESS_ATTEMPTED_READ_FAILED"
    obs_sha, raw_bytes, st_after = read_verified_file_snapshot_bounded(
        resolved_dataset, max_bytes=MAX_SOURCE_FILE_BYTES, reject_hardlinks=True
    )
    telem["actual_train_csv_opened"] = True
    telem["actual_dataset_bytes_read"] = True
    telem["post_read_validation_failed"] = True
    telem["actual_dataset_access_state"] = "ACTUAL_BYTES_READ_VALIDATION_FAILED"

    obs_size = int(st_after.st_size)
    if obs_size != expected_size_bytes or obs_sha != expected_raw_sha256:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Observed actual V2 training dataset size or SHA-256 mismatches expected baseline (blocking reconciliation required).",
            safe_context={"actual_byte_size": obs_size, "expected_sha256": expected_raw_sha256, "actual_sha256": obs_sha},
        )

    assert authorization_reference is not None
    ctx = _validate_and_build_research_context(
        raw_bytes=raw_bytes,
        raw_sha256=obs_sha,
        raw_size_bytes=obs_size,
        config=config,
        provenance_mode=RESEARCH_PROVENANCE_MODE,
        authorization_reference=authorization_reference,
        verification_pass_label=verification_pass_label,
        schema_and_config_identities=schema_cfg_identities,
        enforce_v2_release_counts=True,
        enforce_v2_landmark_missingness=True,
        require_3_landmarks_per_patient=True,
    )
    if ctx.canonical_dataset_fingerprint != EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT:
        raise DataPipelineError(
            DataErrorCode.DATA_FINGERPRINT_ERROR,
            "Observed canonical dataset fingerprint mismatches accepted V2 baseline.",
        )
    telem["post_read_validation_failed"] = False
    telem["actual_dataset_access_state"] = "ACTUAL_BYTES_READ_AND_VALIDATED"
    return ctx


def load_synthetic_research_test_dataset(
    *,
    disposable_project_root: Path,
    expected_raw_sha256: str,
    research_mode_enabled: bool = RESEARCH_MODE_ENABLED_DEFAULT,
    synthetic_test_authorized: bool = False,
    authorization_reference: str = "SYNTHETIC_TEST_FIXTURE",
    dataset_scope: str = RESEARCH_DATASET_SCOPE,
    dataset_relative_path: str = AUTHORIZED_DEV_DATASET_RELPATH,
    enforce_v2_landmark_missingness: bool = True,
    require_3_landmarks_per_patient: bool = True,
    verification_pass_label: str = "SYNTHETIC_TEST_PASS",
    verify_source_schemas: bool = True,
    access_telemetry: dict[str, Any] | None = None,
) -> ResearchDatasetContext:
    """Disposable temp-workspace synthetic harness verifying research validation logic cleanly.

    Strictly forbids targeting the live repository root to protect train.csv.
    """
    telem = access_telemetry if access_telemetry is not None else init_access_telemetry()
    telem.update(init_access_telemetry())

    _validate_research_controls(
        research_mode_enabled=research_mode_enabled,
        actual_data_authorized=synthetic_test_authorized,
        authorization_reference=authorization_reference,
        dataset_scope=dataset_scope,
        dataset_relative_path=dataset_relative_path,
    )
    if disposable_project_root.resolve(strict=False) == _REPO_ROOT.resolve(strict=False):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Synthetic research test path cannot target live repository root.",
        )

    try:
        config = load_development_config(
            disposable_project_root / "configs" / "ml" / "development.yaml",
            project_root=disposable_project_root,
            verify_dataset_exists=False,
        )
        resolved_dataset = resolve_development_dataset_path(
            config.dataset_identity.development_relative_path,
            project_root=disposable_project_root,
            must_exist=True,
        )
    except ConfigurationError as exc:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_NOT_ALLOWED, f"Test path/config rejected ({exc.code.value}).") from None

    schema_cfg_identities = verify_schema_and_config_identities(disposable_project_root, enforce_pinned_hashes=False)
    if verify_source_schemas:
        validate_source_schemas_against_config(config, project_root=disposable_project_root)

    telem["actual_dataset_access_attempted"] = True
    telem["actual_dataset_access_state"] = "ACTUAL_ACCESS_ATTEMPTED_READ_FAILED"
    obs_sha, raw_bytes, st_after = read_verified_file_snapshot_bounded(
        resolved_dataset, max_bytes=MAX_SOURCE_FILE_BYTES, reject_hardlinks=True
    )
    telem["actual_train_csv_opened"] = True
    telem["actual_dataset_bytes_read"] = True
    telem["post_read_validation_failed"] = True
    telem["actual_dataset_access_state"] = "ACTUAL_BYTES_READ_VALIDATION_FAILED"

    if obs_sha != expected_raw_sha256:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Observed synthetic fixture SHA-256 mismatches expected raw SHA-256.",
            safe_context={"expected_sha256": expected_raw_sha256, "actual_sha256": obs_sha},
        )

    ctx = _validate_and_build_research_context(
        raw_bytes=raw_bytes,
        raw_sha256=obs_sha,
        raw_size_bytes=int(st_after.st_size),
        config=config,
        provenance_mode=SYNTHETIC_TEST_PROVENANCE_MODE,
        authorization_reference=authorization_reference,
        verification_pass_label=verification_pass_label,
        schema_and_config_identities=schema_cfg_identities,
        enforce_v2_release_counts=False,
        enforce_v2_landmark_missingness=enforce_v2_landmark_missingness,
        require_3_landmarks_per_patient=require_3_landmarks_per_patient,
    )
    telem["post_read_validation_failed"] = False
    telem["actual_dataset_access_state"] = "ACTUAL_BYTES_READ_AND_VALIDATED"
    return ctx


def verify_research_reproducibility(
    pass_one: ResearchDatasetContext,
    pass_two: ResearchDatasetContext,
) -> dict[str, Any]:
    """Compare two independent freshly parsed ResearchDatasetContext runs."""
    if not isinstance(pass_one, ResearchDatasetContext) or not isinstance(pass_two, ResearchDatasetContext):
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Both inputs must be ResearchDatasetContext instances.")
    if pass_one is pass_two:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Independent verification requires two separate freshly loaded context instances.",
        )
    r1 = pass_one.validation_report
    r2 = pass_two.validation_report
    checks = {
        "raw_source_sha256_match": r1.raw_source_sha256 == r2.raw_source_sha256,
        "raw_source_size_bytes_match": r1.raw_source_size_bytes == r2.raw_source_size_bytes,
        "canonical_fingerprint_match": r1.canonical_dataset_fingerprint == r2.canonical_dataset_fingerprint,
        "row_count_match": r1.row_count == r2.row_count,
        "patient_count_match": r1.patient_count == r2.patient_count,
        "target_distribution_match": r1.target_distribution == r2.target_distribution,
        "aggregate_missingness_match": r1.aggregate_missingness == r2.aggregate_missingness,
        "landmark_distribution_match": r1.landmark_distribution == r2.landmark_distribution,
        "schema_and_config_identities_match": r1.schema_and_config_identities == r2.schema_and_config_identities,
    }
    if not all(checks.values()):
        raise DataPipelineError(
            DataErrorCode.DATA_FINGERPRINT_ERROR,
            "Reproducibility verification mismatch between independent research runs.",
        )
    return {
        "reproducible": True,
        "checks": checks,
        "canonical_dataset_fingerprint": r1.canonical_dataset_fingerprint,
        "raw_source_sha256": r1.raw_source_sha256,
        "raw_source_size_bytes": r1.raw_source_size_bytes,
        "schema_and_config_identities": r1.schema_and_config_identities,
        "pass_1_label": r1.verification_pass_label,
        "pass_2_label": r2.verification_pass_label,
    }
