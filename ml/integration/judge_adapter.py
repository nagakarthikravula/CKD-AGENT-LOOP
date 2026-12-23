"""Member 3 Judge-compatible metadata handover builder (NO verdict, NO official evaluation executed)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ml.integration.artifact_adapter import resolve_controlled_artifact_reference
from ml.integration.errors import IntegrationError, IntegrationErrorCode
from ml.integration.schemas import JudgeHandoverPackage
from ml.integration.tracking_adapter import (
    EXPECTED_PHASE10_EXPERIMENT_ID,
    verify_artifact_mlflow_ledger_correspondence,
)
from ml.phase10_artifacts import DEFAULT_ARTIFACTS_ROOT
from ml.phase10_mlflow import DEFAULT_MLRUNS_DIR
from ml.training_accounting import DEFAULT_ASSIGNMENT_LEDGER_PATH

JUDGE_HANDOVER_SCHEMA_VERSION = "m1-judge-handover-local-v1"

DEFAULT_RESEARCH_LIMITATIONS: tuple[str, ...] = (
    "Synthetic/simulated cohort target (simulated_decline_5pct_12m); not real-world clinical validation.",
    "Feature availability month is assumed/simulated (availability_assumed=true).",
    "Patient-disjoint, non-chronological development split (v2-sgkf5-dev-1.0).",
    "Uncalibrated probability drift under class weighting (no post-hoc calibrator fitted).",
    "Historical M1-A20 prediction arrays unavailable (M8-64 verified at aggregate/CM level only).",
    "Member 3 (Judge) retains exclusive ownership of official validation and restricted final evaluation.",
)


def build_judge_handover_package(
    artifact_id: str,
    *,
    development_metrics_reference: dict[str, Any],
    feature_schema_identity: str,
    target_schema_identity: str,
    m8_64_disposition: str = "M8_64_AGGREGATE_REPRODUCTION_VERIFIED_PREDICTION_LEVEL_UNAVAILABLE",
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT,
    mlruns_dir: Path = DEFAULT_MLRUNS_DIR,
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    trusted_index: dict[str, dict[str, Any]] | None = None,
    expected_experiment_id: str | None = EXPECTED_PHASE10_EXPERIMENT_ID,
) -> JudgeHandoverPackage:
    """Build a verified read-only Judge metadata handover package (DEC-14 & DEC-15 remain OPEN)."""
    art_ref = resolve_controlled_artifact_reference(
        artifact_id,
        artifacts_root=artifacts_root,
        trusted_index=trusted_index,
        verify_file_bytes=True,
    )
    lineage = verify_artifact_mlflow_ledger_correspondence(
        art_ref,
        mlruns_dir=mlruns_dir,
        ledger_path=ledger_path,
        expected_experiment_id=expected_experiment_id,
    )
    # Guard: prevent official validation/final metrics from being placed in development reference
    for forbidden_key in ("official_validation_metrics", "restricted_final_metrics", "judge_verdict", "verdict"):
        if forbidden_key in development_metrics_reference:
            raise IntegrationError(
                IntegrationErrorCode.DATASET_SCOPE_PROHIBITED,
                stage="judge_handover",
                safe_context={"artifact_id": artifact_id},
                internal_diagnostic=f"Forbidden official-evaluation key {forbidden_key!r} in M1 handover.",
            )

    dev_prov = (
        "CONFIGURATION_LEVEL_DEVELOPMENT_CV_REFERENCE"
        if art_ref.execution_purpose == "FULL_DEVELOPMENT_REFIT"
        else "CV_FOLD_DEVELOPMENT_METRIC_REFERENCE"
    )
    return JudgeHandoverPackage(
        handover_schema_version=JUDGE_HANDOVER_SCHEMA_VERSION,
        model_type=art_ref.model_type,
        artifact_reference=art_ref,
        mlflow_lineage=lineage,
        feature_schema_identity=str(feature_schema_identity),
        target_schema_identity=str(target_schema_identity),
        preprocessing_protocol_version=art_ref.preprocessing_protocol_version,
        development_metrics_reference=dict(development_metrics_reference),
        development_metrics_provenance=dev_prov,
        research_limitations=DEFAULT_RESEARCH_LIMITATIONS,
        m8_64_disposition=m8_64_disposition,
        independent_evaluation_status="NOT_REQUESTED_NOT_EXECUTED",
        official_validation_owner="MEMBER_3_JUDGE",
        restricted_final_eval_owner="MEMBER_3_JUDGE",
        eligible_for_official_evaluation=False,
        production_lineage_eligible=False,
        dec14_status="OPEN",
        dec15_status="OPEN",
    )
