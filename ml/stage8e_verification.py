"""Stage 8E (M1-A20) controlled V2 development dataset access and split verification (fail-closed)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ml.config import AUTHORIZED_DEV_DATASET_RELPATH, EXPECTED_RAW_TRAIN_SHA256
from ml.cross_validation import (
    EXPECTED_N_SPLITS,
    GroupedCVSplitCollection,
    build_grouped_cv_splits,
    validate_grouped_cv_splits,
)
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.research_dataset import (
    EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    RESEARCH_DATASET_SCOPE,
    RESEARCH_PROVENANCE_MODE,
    ResearchDatasetContext,
    init_access_telemetry,
    load_research_development_dataset,
    verify_trusted_actual_context_provenance,
)

STAGE8E_AUTHORIZATION_REFERENCE = "M1-A20-STAGE8E-V2-DEVELOPMENT-15FIT-01"
EXPECTED_STAGE8E_SPLIT_FINGERPRINT = "904a117de9356769aa815ff45148885f7c4d8945aee4227a32fdec1c2252df35"
EXPECTED_STAGE8E_ROWS = 21000
EXPECTED_STAGE8E_PATIENTS = 7000
EXPECTED_STAGE8E_POSITIVES = 5305
EXPECTED_STAGE8E_NEGATIVES = 15695
EXPECTED_STAGE8E_FOLD_POSITIVES: tuple[int, ...] = (1061, 1061, 1060, 1062, 1061)
EXPECTED_STAGE8E_FOLD_NEGATIVES: tuple[int, ...] = (3139, 3139, 3140, 3138, 3139)

EXPIRED_OR_NON_STAGE8E_REFS: frozenset[str] = frozenset(
    {
        "M1-A10-FINAL-AUTH-01",
        "M1-A11-AUTH-01",
        "M1-A12-SYNTHETIC-ONLY-01",
        "M1-A13-SYNTHETIC-METRICS-ONLY-01",
        "M1-A14-STAGE8ABC-SYNTHETIC-ONLY-01",
        "M1-A15-FOCUSED-REMEDIATION-NO-PREDICTIVE-FIT-01",
        "M1-A16-FINAL-CONTROL-CLOSURE-NO-PREDICTIVE-FIT-01",
        "M1-A18-PHASE8C-BOUNDED-SYNTHETIC-15FIT-01",
        "M1-A19-STAGE8D-V2-DEVELOPMENT-PREPROCESSING-ONLY-01",
        "PHASE5_SYNTHETIC_CLI",
    }
)

_REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Stage8EAuthorizationHandle:
    """Explicit closeable Stage 8E dataset-access handle."""

    authorization_reference: str
    state: str = "ACTIVE"
    closed_reason: str | None = None

    def close(self, *, reason: str = "STAGE8E_COMPLETED") -> None:
        if self.state != "CLOSED":
            self.state = "CLOSED"
            self.closed_reason = str(reason)


def create_stage8e_authorization_handle(
    *,
    authorization_reference: str,
) -> Stage8EAuthorizationHandle:
    if authorization_reference != STAGE8E_AUTHORIZATION_REFERENCE:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Invalid authorization_reference for Stage 8E handle creation.",
        )
    return Stage8EAuthorizationHandle(authorization_reference=STAGE8E_AUTHORIZATION_REFERENCE, state="ACTIVE")


def load_stage8e_authorized_research_dataset(
    *,
    research_mode_enabled: bool = False,
    stage8e_data_authorized: bool = False,
    authorization_reference: str | None = None,
    authorization_handle: Stage8EAuthorizationHandle | None = None,
    verification_pass_label: str = "STAGE8E_V2_TRAINING_1",
    access_telemetry: dict[str, Any] | None = None,
) -> ResearchDatasetContext:
    """Fail-closed Stage 8E dataset loader permitting ONLY pinned data/datasets/train.csv."""
    telem = access_telemetry if access_telemetry is not None else init_access_telemetry()
    telem.update(init_access_telemetry())

    if research_mode_enabled is not True:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Stage 8E dataset access requires explicit research_mode_enabled=True.",
        )
    if (
        stage8e_data_authorized is not True
        or not isinstance(authorization_reference, str)
        or authorization_reference in EXPIRED_OR_NON_STAGE8E_REFS
        or authorization_reference.startswith("SIMULATION_")
        or authorization_reference != STAGE8E_AUTHORIZATION_REFERENCE
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Stage 8E dataset access denied: valid M1-A20 authorization reference required.",
        )
    if (
        not isinstance(authorization_handle, Stage8EAuthorizationHandle)
        or authorization_handle.authorization_reference != STAGE8E_AUTHORIZATION_REFERENCE
        or authorization_handle.state != "ACTIVE"
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Stage 8E dataset access denied: missing or closed Stage8EAuthorizationHandle.",
        )

    ctx = load_research_development_dataset(
        project_root=_REPO_ROOT,
        config_relpath="configs/ml/development.yaml",
        research_mode_enabled=True,
        actual_data_authorized=True,
        authorization_reference=STAGE8E_AUTHORIZATION_REFERENCE,
        dataset_scope=RESEARCH_DATASET_SCOPE,
        dataset_relative_path=AUTHORIZED_DEV_DATASET_RELPATH,
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
        expected_size_bytes=EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
        expected_canonical_fingerprint=EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
        verification_pass_label=verification_pass_label,
        verify_source_schemas=True,
        access_telemetry=telem,
    )
    if ctx.provenance_mode != RESEARCH_PROVENANCE_MODE or ctx.production_lineage_eligible is not False:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Stage 8E dataset context must enforce non-production research provenance.",
        )
    verify_trusted_actual_context_provenance(ctx)
    rep = ctx.validation_report
    if (
        ctx.row_count != EXPECTED_STAGE8E_ROWS
        or ctx.patient_count != EXPECTED_STAGE8E_PATIENTS
        or rep.target_distribution != {"positive_1": EXPECTED_STAGE8E_POSITIVES, "negative_0": EXPECTED_STAGE8E_NEGATIVES}
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Stage 8E dataset row, patient, or class distribution disagreed with approved V2 baseline.",
        )
    return ctx


def validate_stage8e_grouped_cv_splits(ctx: ResearchDatasetContext) -> tuple[GroupedCVSplitCollection, dict[str, Any]]:
    """Build and verify canonical 5-fold patient-grouped CV splits for Stage 8E V2 training."""
    verify_trusted_actual_context_provenance(ctx)
    splits = build_grouped_cv_splits(ctx)
    diag = validate_grouped_cv_splits(splits, dataset_context=ctx)
    if splits.split_fingerprint != EXPECTED_STAGE8E_SPLIT_FINGERPRINT or len(splits.folds) != EXPECTED_N_SPLITS:
        raise DataPipelineError(
            DataErrorCode.DATA_FINGERPRINT_ERROR,
            "Stage 8E grouped CV split fingerprint or fold count disagreed with approved V2 split.",
        )
    ho_pos = tuple(f.diagnostics.held_out_positive_count for f in splits.folds)
    ho_neg = tuple(f.diagnostics.held_out_negative_count for f in splits.folds)
    if ho_pos != EXPECTED_STAGE8E_FOLD_POSITIVES or ho_neg != EXPECTED_STAGE8E_FOLD_NEGATIVES:
        raise DataPipelineError(
            DataErrorCode.DATA_PATIENT_GROUP_INVALID,
            "Stage 8E grouped CV fold class distribution disagreed with approved V2 split.",
        )
    return splits, diag
