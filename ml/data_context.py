"""Validated, mutation-guarded Phase 4.1 DatasetContext and validation report.

Security & integrity design (M1-P4-005):
- Eliminates static bypass token `_validated_construction_token`: every
  `DatasetContext` enforces full structural, semantic, alignment, canonical-order,
  fingerprint, report-consistency, and provenance invariants on construction and
  on `verify_integrity()`.
- Stores defensive deep copies of `_X`, `_y`, `_groups`, `_metadata`, and
  `_validation_report`; all public accessors return fresh defensive copies so
  mutating returned frames or report dicts cannot corrupt internal state.
- Distinguishes synthetic fixture provenance (`SYNTHETIC_FIXTURE`,
  `actual_release_verification="NOT_APPLICABLE"`, `production_lineage_eligible=False`)
  from actual V2 development data and prevents synthetic-to-actual promotion.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from ml.config import (
    EXPECTED_FEATURE_BUNDLE,
    METADATA_EXCLUSIONS,
    PRIMARY_TARGET_COLUMN,
    TARGET_EXCLUSIONS,
    VERIFIED_V2_NUMERIC_PREDICTORS,
)
from ml.config.schemas import VERIFIED_V2_BINARY_INDICATORS
from ml.data_errors import DataErrorCode, DataPipelineError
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

_EXPECTED_PREDICTION_MONTHS = frozenset({0, 6, 12})
_EXPECTED_SEX_CATEGORIES = frozenset({"female", "male"})
_INT64_MAX = 2**63 - 1


@dataclass(frozen=True)
class DatasetValidationReport:
    """Sanitized aggregate validation report without patient-level records or IDs."""

    validation_status: str
    dataset_version: str
    feature_schema_version: str
    target_schema_identity: str
    feature_bundle: str
    access_mode: str
    raw_source_sha256: str
    canonical_dataset_fingerprint: str | None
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
    access_boundary_verified: bool
    release_verification_enforced: bool
    release_verification_passed: bool
    source_category: str = "SYNTHETIC_FIXTURE"
    actual_release_verification: str = "NOT_APPLICABLE"
    actual_data_authorization: str = "NOT_ESTABLISHED"
    production_lineage_eligible: bool = False
    actual_v2_fingerprint_status: str = "NOT_ESTABLISHED"
    error_codes: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        # Phase 4.1.1 (M1-P4-009): Actual V2 release provenance cannot be established or asserted
        # in any DatasetValidationReport while Phase 4.2 remains unimplemented.
        if (
            self.access_mode != "SYNTHETIC_FIXTURE"
            or self.source_category != "SYNTHETIC_FIXTURE"
            or self.actual_release_verification != "NOT_APPLICABLE"
            or self.actual_data_authorization != "NOT_ESTABLISHED"
            or self.production_lineage_eligible is not False
            or self.actual_v2_fingerprint_status != "NOT_ESTABLISHED"
            or self.release_verification_enforced is not False
            or self.release_verification_passed is not False
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Actual V2 release provenance is blocked in Phase 4.1.1 until Phase 4.2 isolation is implemented.",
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


@dataclass(frozen=True, init=False)
class DatasetContext:
    """Validated, aligned, mutation-guarded development dataset container.

    Integrity & mutation strategy:
    - No static construction token: `__init__` defensively deep-copies `_X`, `_y`,
      `_groups`, `_metadata`, and `validation_report` and immediately invokes
      `verify_integrity()` to enforce all structural, domain, alignment,
      fingerprint, report, and provenance invariants.
    - Public properties (`X`, `y`, `groups`, `metadata`, `validation_report`)
      revalidate integrity and return fresh defensive deep copies.
    - Existence of a `DatasetContext` does NOT establish runtime training
      authorization (Phase 8 prerequisite).
    """

    dataset_version: str
    feature_schema_version: str
    target_schema_identity: str
    feature_bundle: str
    ordered_feature_names: tuple[str, ...]
    raw_source_sha256: str
    canonical_dataset_fingerprint: str
    fingerprint_protocol_version: str
    row_ordering_policy: str
    partition_identity: str
    row_count: int
    patient_count: int
    access_mode: str
    source_category: str
    actual_release_verification: str
    actual_data_authorization: str
    production_lineage_eligible: bool
    actual_v2_fingerprint_status: str
    _validation_report: DatasetValidationReport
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
        canonical_dataset_fingerprint: str,
        fingerprint_protocol_version: str,
        row_ordering_policy: str,
        partition_identity: str,
        row_count: int,
        patient_count: int,
        access_mode: str,
        validation_report: DatasetValidationReport,
        _X: pd.DataFrame,
        _y: pd.Series,
        _groups: pd.Series,
        _metadata: pd.DataFrame,
        source_category: str = "SYNTHETIC_FIXTURE",
        actual_release_verification: str = "NOT_APPLICABLE",
        actual_data_authorization: str = "NOT_ESTABLISHED",
        production_lineage_eligible: bool = False,
        actual_v2_fingerprint_status: str = "NOT_ESTABLISHED",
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
        if not isinstance(validation_report, DatasetValidationReport):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "validation_report must be a DatasetValidationReport instance.",
            )

        object.__setattr__(self, "dataset_version", dataset_version)
        object.__setattr__(self, "feature_schema_version", feature_schema_version)
        object.__setattr__(self, "target_schema_identity", target_schema_identity)
        object.__setattr__(self, "feature_bundle", feature_bundle)
        object.__setattr__(self, "ordered_feature_names", tuple(ordered_feature_names))
        object.__setattr__(self, "raw_source_sha256", raw_source_sha256)
        object.__setattr__(self, "canonical_dataset_fingerprint", canonical_dataset_fingerprint)
        object.__setattr__(self, "fingerprint_protocol_version", fingerprint_protocol_version)
        object.__setattr__(self, "row_ordering_policy", row_ordering_policy)
        object.__setattr__(self, "partition_identity", partition_identity)
        object.__setattr__(self, "row_count", row_count)
        object.__setattr__(self, "patient_count", patient_count)
        object.__setattr__(self, "access_mode", access_mode)
        object.__setattr__(self, "source_category", source_category)
        object.__setattr__(self, "actual_release_verification", actual_release_verification)
        object.__setattr__(self, "actual_data_authorization", actual_data_authorization)
        object.__setattr__(self, "production_lineage_eligible", production_lineage_eligible)
        object.__setattr__(self, "actual_v2_fingerprint_status", actual_v2_fingerprint_status)
        object.__setattr__(self, "_validation_report", copy.deepcopy(validation_report))
        object.__setattr__(self, "_X", _X.copy(deep=True))
        object.__setattr__(self, "_y", _y.copy(deep=True))
        object.__setattr__(self, "_groups", _groups.copy(deep=True))
        object.__setattr__(self, "_metadata", _metadata.copy(deep=True))
        self.verify_integrity()

    def verify_integrity(self) -> None:
        """Verify structural, semantic, alignment, fingerprint, report, and provenance invariants."""
        if not isinstance(self._X, pd.DataFrame) or not isinstance(self._metadata, pd.DataFrame):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Internal feature and metadata frames must be pandas DataFrames.",
            )
        if not isinstance(self._y, pd.Series) or not isinstance(self._groups, pd.Series):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Internal target and group vectors must be pandas Series.",
            )
        if not isinstance(self._validation_report, DatasetValidationReport):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Internal validation report has invalid type.",
            )

        if self.dataset_version != "V2" or self.feature_schema_version != "2.0" or self.feature_bundle != EXPECTED_FEATURE_BUNDLE:
            raise DataPipelineError(
                DataErrorCode.DATA_SCHEMA_MISMATCH,
                "DatasetContext schema identity metadata does not match approved V2 defaults.",
            )
        if self.target_schema_identity != TARGET_SCHEMA_IDENTITY:
            raise DataPipelineError(
                DataErrorCode.DATA_TARGET_INVALID,
                "DatasetContext target_schema_identity does not match V2 target definition.",
            )
        if self.fingerprint_protocol_version != DATASET_FINGERPRINT_PROTOCOL_VERSION or self.row_ordering_policy != ROW_ORDERING_POLICY:
            raise DataPipelineError(
                DataErrorCode.DATA_FINGERPRINT_ERROR,
                "DatasetContext fingerprint protocol metadata mismatch.",
            )
        if self.partition_identity != "train":
            raise DataPipelineError(
                DataErrorCode.DATA_PARTITION_INVALID,
                "DatasetContext partition_identity must equal 'train'.",
            )

        # Feature & leakage checks
        if tuple(self._X.columns) != tuple(self.ordered_feature_names):
            raise DataPipelineError(
                DataErrorCode.DATA_FEATURE_INVALID,
                "DatasetContext.X columns do not match ordered_feature_names.",
            )
        if tuple(self.ordered_feature_names) != ORDERED_V2_PREDICTORS:
            raise DataPipelineError(
                DataErrorCode.DATA_FEATURE_INVALID,
                "DatasetContext.ordered_feature_names must match exact 37 V2 predictors.",
            )
        if set(self._X.columns) & (set(METADATA_EXCLUSIONS) | set(TARGET_EXCLUSIONS)):
            raise DataPipelineError(
                DataErrorCode.DATA_LEAKAGE_DETECTED,
                "Prohibited metadata or target columns found in DatasetContext.X.",
            )
        if tuple(self._metadata.columns) != METADATA_EXCLUSIONS:
            raise DataPipelineError(
                DataErrorCode.DATA_SCHEMA_MISMATCH,
                "DatasetContext.metadata columns do not match expected metadata schema.",
            )

        n = len(self._X)
        if n <= 0 or isinstance(self.row_count, bool) or n != self.row_count:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Row count mismatch inside DatasetContext.",
            )
        if len(self._y) != n or len(self._groups) != n or len(self._metadata) != n:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Row count mismatch across X, y, groups, and metadata.",
            )
        if not (
            self._X.index.equals(self._y.index)
            and self._X.index.equals(self._groups.index)
            and self._X.index.equals(self._metadata.index)
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Index alignment broken inside DatasetContext.",
            )

        # Row identity, canonical ordering, and grouping checks (no silent string coercion)
        landmarks = self._metadata["landmark_id"].tolist()
        patients = self._metadata["patient_id"].tolist()
        months = self._metadata["prediction_month"].tolist()
        splits = self._metadata["split"].tolist()
        group_vals = self._groups.tolist()

        if any(not isinstance(v, str) or v.strip() == "" for v in landmarks):
            raise DataPipelineError(
                DataErrorCode.DATA_PATIENT_GROUP_INVALID,
                "Invalid landmark_id inside DatasetContext.",
            )
        if len(set(landmarks)) != n:
            raise DataPipelineError(
                DataErrorCode.DATA_DUPLICATE_LANDMARK,
                "Duplicate landmark_id detected inside DatasetContext.",
            )
        if landmarks != sorted(landmarks):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "DatasetContext canonical landmark_id ordering violated.",
            )
        if any(not isinstance(v, str) or v.strip() == "" for v in patients) or any(
            not isinstance(g, str) or g.strip() == "" for g in group_vals
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_PATIENT_GROUP_INVALID,
                "Invalid patient_id or group identifier inside DatasetContext.",
            )
        if group_vals != patients:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "groups Series does not strictly match metadata['patient_id'].",
            )
        unique_patients = len(set(patients))
        if isinstance(self.patient_count, bool) or unique_patients != self.patient_count:
            raise DataPipelineError(
                DataErrorCode.DATA_PATIENT_GROUP_INVALID,
                "Patient count mismatch inside DatasetContext.",
            )

        seen_pm: set[tuple[str, int]] = set()
        for pid, pm, sp in zip(patients, months, splits):
            if sp != "train":
                raise DataPipelineError(
                    DataErrorCode.DATA_PARTITION_INVALID,
                    "Unauthorized split value inside DatasetContext.",
                )
            pm_int = validate_strict_int64_scalar(pm, col_name="prediction_month")
            if pm_int not in _EXPECTED_PREDICTION_MONTHS:
                raise DataPipelineError(
                    DataErrorCode.DATA_MISSINGNESS_INVALID,
                    "Invalid prediction_month inside DatasetContext.",
                    safe_context={"column": "prediction_month"},
                )
            pair = (pid, pm_int)
            if pair in seen_pm:
                raise DataPipelineError(
                    DataErrorCode.DATA_PATIENT_GROUP_INVALID,
                    "Duplicate (patient_id, prediction_month) inside DatasetContext.",
                )
            seen_pm.add(pair)

        # Target & predictor domain checks via shared strict scalar validators (M1-P4-010)
        y_vals = self._y.tolist()
        pos_count = 0
        for v in y_vals:
            y_int = validate_strict_int64_scalar(
                v,
                col_name=PRIMARY_TARGET_COLUMN,
                min_value=0,
                max_value=1,
                is_target=True,
            )
            if y_int == 1:
                pos_count += 1
        neg_count = n - pos_count

        sex_vals = self._X["sex"].tolist()
        if any(not isinstance(v, str) or v not in _EXPECTED_SEX_CATEGORIES for v in sex_vals):
            raise DataPipelineError(
                DataErrorCode.DATA_TYPE_INVALID,
                "Invalid sex categories inside DatasetContext.",
                safe_context={"column": "sex"},
            )
        for bcol in VERIFIED_V2_BINARY_INDICATORS:
            for bv in self._X[bcol].tolist():
                validate_strict_int64_scalar(bv, col_name=bcol, min_value=0, max_value=1)
        for vv in self._X["visit_count"].tolist():
            validate_strict_int64_scalar(vv, col_name="visit_count", min_value=0, max_value=_INT64_MAX)
        for ncol in VERIFIED_V2_NUMERIC_PREDICTORS:
            allow_null = ncol in NULLABLE_HISTORICAL_FLOAT_PREDICTORS
            for nv in self._X[ncol].tolist():
                validate_strict_float64_scalar(nv, col_name=ncol, allow_missing=allow_null)

        # Fingerprint correspondence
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
                "DatasetContext internal canonical fingerprint mismatch (stale or mutated state detected).",
            )

        # Provenance & ValidationReport consistency (prevents fabricated PASS reports or synthetic->real promotion)
        rep = self._validation_report
        if (
            rep.validation_status != "PASS"
            or not rep.schema_checks_passed
            or not rep.leakage_checks_passed
            or not rep.dtype_checks_passed
            or not rep.access_boundary_verified
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "DatasetContext cannot wrap a non-passing DatasetValidationReport.",
            )
        if (
            rep.canonical_dataset_fingerprint != self.canonical_dataset_fingerprint
            or rep.raw_source_sha256 != self.raw_source_sha256
            or rep.row_count != n
            or rep.patient_count != unique_patients
            or rep.feature_count != len(ORDERED_V2_PREDICTORS)
            or rep.ordered_feature_names != self.ordered_feature_names
            or rep.target_distribution != {"positive_1": pos_count, "negative_0": neg_count}
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "DatasetValidationReport summary invariants do not match DatasetContext data.",
            )

        # Phase 4.1.1 (M1-P4-009): Unconditionally forbid actual V2 provenance across all construction paths.
        if (
            self.access_mode != "SYNTHETIC_FIXTURE"
            or self.source_category != "SYNTHETIC_FIXTURE"
            or self.actual_release_verification != "NOT_APPLICABLE"
            or self.actual_data_authorization != "NOT_ESTABLISHED"
            or self.production_lineage_eligible is not False
            or self.actual_v2_fingerprint_status != "NOT_ESTABLISHED"
            or rep.access_mode != "SYNTHETIC_FIXTURE"
            or rep.source_category != "SYNTHETIC_FIXTURE"
            or rep.actual_release_verification != "NOT_APPLICABLE"
            or rep.actual_data_authorization != "NOT_ESTABLISHED"
            or rep.production_lineage_eligible is not False
            or rep.actual_v2_fingerprint_status != "NOT_ESTABLISHED"
            or rep.release_verification_enforced is not False
            or rep.release_verification_passed is not False
        ):
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Actual V2 development provenance is disabled in Phase 4.1.1 until Phase 4.2 isolation is verified.",
            )

    @property
    def validation_report(self) -> DatasetValidationReport:
        """Return a fresh defensive copy of the sanitized validation report."""
        self.verify_integrity()
        return copy.deepcopy(self._validation_report)

    @property
    def X(self) -> pd.DataFrame:
        """Return a fresh defensive copy of the ordered 37-predictor matrix."""
        self.verify_integrity()
        return self._X.copy(deep=True)

    @property
    def y(self) -> pd.Series:
        """Return a fresh defensive copy of the binary target vector."""
        self.verify_integrity()
        return self._y.copy(deep=True)

    @property
    def groups(self) -> pd.Series:
        """Return a fresh defensive copy of the opaque patient grouping vector."""
        self.verify_integrity()
        return self._groups.copy(deep=True)

    @property
    def metadata(self) -> pd.DataFrame:
        """Return a fresh defensive copy of row-aligned metadata (excluded from X)."""
        self.verify_integrity()
        return self._metadata.copy(deep=True)


def create_validated_dataset_context(
    *,
    X: pd.DataFrame,
    y: pd.Series,
    groups: pd.Series,
    metadata: pd.DataFrame,
    dataset_version: str,
    feature_schema_version: str,
    raw_source_sha256: str,
    canonical_dataset_fingerprint: str,
    partition_identity: str,
    access_mode: str,
    validation_report: DatasetValidationReport,
    ordered_feature_names: tuple[str, ...] = ORDERED_V2_PREDICTORS,
    feature_bundle: str = EXPECTED_FEATURE_BUNDLE,
    source_category: str = "SYNTHETIC_FIXTURE",
    actual_release_verification: str = "NOT_APPLICABLE",
    actual_data_authorization: str = "NOT_ESTABLISHED",
    production_lineage_eligible: bool = False,
    actual_v2_fingerprint_status: str = "NOT_ESTABLISHED",
) -> DatasetContext:
    """Internal factory constructing a frozen, defensively copied DatasetContext."""
    return DatasetContext(
        dataset_version=dataset_version,
        feature_schema_version=feature_schema_version,
        target_schema_identity=TARGET_SCHEMA_IDENTITY,
        feature_bundle=feature_bundle,
        ordered_feature_names=ordered_feature_names,
        raw_source_sha256=raw_source_sha256,
        canonical_dataset_fingerprint=canonical_dataset_fingerprint,
        fingerprint_protocol_version=DATASET_FINGERPRINT_PROTOCOL_VERSION,
        row_ordering_policy=ROW_ORDERING_POLICY,
        partition_identity=partition_identity,
        row_count=len(X),
        patient_count=int(groups.nunique(dropna=False)),
        access_mode=access_mode,
        validation_report=validation_report,
        _X=X,
        _y=y,
        _groups=groups,
        _metadata=metadata,
        source_category=source_category,
        actual_release_verification=actual_release_verification,
        actual_data_authorization=actual_data_authorization,
        production_lineage_eligible=production_lineage_eligible,
        actual_v2_fingerprint_status=actual_v2_fingerprint_status,
    )
