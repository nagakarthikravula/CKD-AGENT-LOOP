"""Read-only local MLflow lineage adapter for Phase 11 (DEC-15 OPEN).

Never creates runs, never mutates run metadata or statuses, never enables remote tracking/registry.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mlflow.tracking import MlflowClient

from ml.integration.errors import IntegrationError, IntegrationErrorCode
from ml.integration.schemas import ControlledArtifactReference, MLflowLineageRecord
from ml.phase10_mlflow import DEFAULT_EXPERIMENT_NAME, DEFAULT_MLRUNS_DIR
from ml.training_accounting import DEFAULT_ASSIGNMENT_LEDGER_PATH, load_assignment_ledger

EXPECTED_PHASE10_EXPERIMENT_ID = "308803300337269109"


def _read_only_client(mlruns_dir: Path = DEFAULT_MLRUNS_DIR) -> tuple[MlflowClient, str, str]:
    target = Path(mlruns_dir).resolve(strict=False)
    if not target.exists():
        raise IntegrationError(
            IntegrationErrorCode.MLFLOW_LINEAGE_UNAVAILABLE,
            stage="mlflow_lookup",
        )
    uri = target.as_uri()
    client = MlflowClient(tracking_uri=uri)
    exp = client.get_experiment_by_name(DEFAULT_EXPERIMENT_NAME)
    if exp is None:
        raise IntegrationError(
            IntegrationErrorCode.MLFLOW_LINEAGE_UNAVAILABLE,
            stage="mlflow_lookup",
        )
    return client, str(exp.experiment_id), str(exp.name)


def get_mlflow_lineage_record(
    mlflow_run_id: str,
    *,
    mlruns_dir: Path = DEFAULT_MLRUNS_DIR,
    expected_experiment_id: str | None = EXPECTED_PHASE10_EXPERIMENT_ID,
) -> MLflowLineageRecord:
    """Retrieve a single read-only MLflow lineage record without modifying the tracking store."""
    if not isinstance(mlflow_run_id, str) or not mlflow_run_id.strip():
        raise IntegrationError(
            IntegrationErrorCode.INVALID_IDENTIFIER,
            stage="mlflow_lookup",
        )
    client, exp_id, exp_name = _read_only_client(mlruns_dir)
    if expected_experiment_id is not None and exp_id != expected_experiment_id:
        raise IntegrationError(
            IntegrationErrorCode.MLFLOW_LINEAGE_MISMATCH,
            stage="mlflow_lookup",
        )
    try:
        run = client.get_run(mlflow_run_id)
    except Exception:
        raise IntegrationError(
            IntegrationErrorCode.MLFLOW_LINEAGE_UNAVAILABLE,
            stage="mlflow_lookup",
            safe_context={"run_id": mlflow_run_id},
        ) from None
    if str(run.info.experiment_id) != exp_id:
        raise IntegrationError(
            IntegrationErrorCode.MLFLOW_LINEAGE_MISMATCH,
            stage="mlflow_lookup",
            safe_context={"run_id": mlflow_run_id},
        )
    tags = dict(run.data.tags or {})
    return MLflowLineageRecord(
        experiment_name=exp_name,
        experiment_id=exp_id,
        mlflow_run_id=str(run.info.run_id),
        run_name=str(run.info.run_name or ""),
        run_status=str(run.info.status),
        run_role=tags.get("ckd.run_role"),
        parent_run_id=tags.get("mlflow.parentRunId"),
        campaign_id=tags.get("ckd.campaign_id"),
        trial_id=tags.get("ckd.trial_id"),
        local_run_id=tags.get("ckd.run_id"),
        local_experiment_id=tags.get("ckd.experiment_id"),
        model_type=tags.get("ckd.model_type"),
        execution_purpose=tags.get("ckd.execution_purpose"),
        fold_id=tags.get("ckd.fold_id"),
        artifact_id=tags.get("ckd.artifact_id"),
        artifact_sha256=tags.get("ckd.artifact_sha256"),
        reservation_id=tags.get("ckd.reservation_id"),
        dataset_fingerprint=tags.get("ckd.dataset_fingerprint"),
        production_lineage_eligible=False,
        dec15_status="OPEN",
    )


def verify_artifact_mlflow_ledger_correspondence(
    artifact_ref: ControlledArtifactReference,
    *,
    mlruns_dir: Path = DEFAULT_MLRUNS_DIR,
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    expected_experiment_id: str | None = EXPECTED_PHASE10_EXPERIMENT_ID,
) -> MLflowLineageRecord:
    """Verify exact read-only correspondence across artifact reference, MLflow run, and live ledger reservation."""
    if not artifact_ref.mlflow_run_id:
        raise IntegrationError(
            IntegrationErrorCode.MLFLOW_LINEAGE_UNAVAILABLE,
            stage="lineage_verification",
            safe_context={"artifact_id": artifact_ref.artifact_id},
        )
    rec = get_mlflow_lineage_record(
        artifact_ref.mlflow_run_id,
        mlruns_dir=mlruns_dir,
        expected_experiment_id=expected_experiment_id,
    )
    mismatches: list[str] = []
    if rec.run_status != "FINISHED":
        mismatches.append("run_status")
    if rec.artifact_id != artifact_ref.artifact_id:
        mismatches.append("artifact_id")
    if rec.artifact_sha256 != artifact_ref.artifact_sha256:
        mismatches.append("artifact_sha256")
    if rec.model_type != artifact_ref.model_type:
        mismatches.append("model_type")
    if rec.execution_purpose != artifact_ref.execution_purpose:
        mismatches.append("execution_purpose")
    if rec.reservation_id != artifact_ref.reservation_id:
        mismatches.append("reservation_id")
    if rec.dataset_fingerprint != artifact_ref.dataset_canonical_fingerprint:
        mismatches.append("dataset_fingerprint")

    # Verify read-only reservation existence in live genuine ledger
    snap = load_assignment_ledger(ledger_path)
    res_entry = snap.reservations.get(artifact_ref.reservation_id)
    if not isinstance(res_entry, dict) or res_entry.get("status") != "SUCCEEDED" or res_entry.get("model_type") != artifact_ref.model_type:
        mismatches.append("ledger_reservation")

    if mismatches:
        raise IntegrationError(
            IntegrationErrorCode.MLFLOW_LINEAGE_MISMATCH,
            stage="lineage_verification",
            safe_context={"artifact_id": artifact_ref.artifact_id, "run_id": artifact_ref.mlflow_run_id},
            internal_diagnostic=f"Lineage mismatch fields: {mismatches}",
        )
    return rec
