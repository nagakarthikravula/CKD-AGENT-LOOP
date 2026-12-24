"""Phase 10 (M1-A22) controlled dataset access, local artifact manager, manifest, trusted loader & reload verifier.

Aligns with `docs/ml/phase2/artifact_and_mlflow_protocol.md` while keeping DEC-14 OPEN.

Security/trust model:
Joblib/pickle files are executable objects, not passive data files. The trusted local loader enforces
strict root containment, symlink/reparse rejection, trusted local artifact-index membership, exact
file-size bounds, exact SHA-256 verification, format validation, and dependency-version checks on a
bounded byte snapshot BEFORE invoking `joblib.load(io.BytesIO(raw_bytes))`. This is a bounded local
research trust model — not enterprise-grade cryptographic signing or hostile-host isolation.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import scipy
import sklearn
import xgboost

from ml.config import AUTHORIZED_DEV_DATASET_RELPATH, EXPECTED_RAW_TRAIN_SHA256
from ml.cross_validation import (
    CV_PROTOCOL_VERSION,
    EXPECTED_N_SPLITS,
    GroupedCVSplitCollection,
    build_grouped_cv_splits,
    validate_grouped_cv_splits,
)
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.metric_validation import (
    APPROVED_DECISION_THRESHOLD,
    DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
    derive_binary_predictions_from_probabilities,
    extract_positive_class_probabilities,
    validate_binary_class_labels,
)
from ml.preprocessing import PREPROCESSING_PROTOCOL_VERSION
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
from ml.stage8e_verification import (
    EXPECTED_STAGE8E_FOLD_NEGATIVES,
    EXPECTED_STAGE8E_FOLD_POSITIVES,
    EXPECTED_STAGE8E_NEGATIVES,
    EXPECTED_STAGE8E_PATIENTS,
    EXPECTED_STAGE8E_POSITIVES,
    EXPECTED_STAGE8E_ROWS,
    EXPECTED_STAGE8E_SPLIT_FINGERPRINT,
)
from ml.training_accounting import M1_A22_AUTHORIZATION_REFERENCE

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ARTIFACTS_ROOT = REPO_ROOT / "artifacts"
PHASE10_AUTHORIZATION_REFERENCE = M1_A22_AUTHORIZATION_REFERENCE
PHASE10_MANIFEST_SCHEMA_VERSION = "m1-artifact-manifest-v1"
PHASE10_SERIALIZATION_FORMAT = "joblib-protocol-5"
PHASE10_MAX_ARTIFACT_BYTES = 50 * 1024 * 1024  # 50 MiB safety bound
PHASE10_RELOAD_PROB_TOLERANCE = 1e-12

EXECUTION_PURPOSE_CV_REPRODUCTION = "CV_REPRODUCTION"
EXECUTION_PURPOSE_FULL_DEV_REFIT = "FULL_DEVELOPMENT_REFIT"
FULL_DEV_ARTIFACT_STATUS = "LOCAL_RESEARCH_ARTIFACT_NOT_INDEPENDENTLY_VALIDATED"
FULL_DEV_CV_REF_LABEL = "CONFIGURATION_LEVEL_DEVELOPMENT_CV_REFERENCE"
PRIMARY_MODEL_IDS: tuple[str, ...] = ("logistic_regression", "random_forest", "xgboost")

EXPECTED_PHASE10_SPLIT_FINGERPRINT = EXPECTED_STAGE8E_SPLIT_FINGERPRINT

EXPIRED_OR_NON_PHASE10_REFS: frozenset[str] = frozenset(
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
        "M1-A20-STAGE8E-V2-DEVELOPMENT-15FIT-01",
        "M1-A21-PHASE9-DEVELOPMENT-BASELINE-10FIT-01",
        "M1-A21-R01-DUMMY-FOLD0-REPLACEMENT-01",
        "PHASE5_SYNTHETIC_CLI",
    }
)

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,127}$")
_WIN_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
)


class ArtifactError(RuntimeError):
    """Fail-closed structured error for local artifact validation, storage, and trusted loading."""

    def __init__(self, code: str, message: str) -> None:
        self.code = str(code)
        super().__init__(f"[{self.code}] {message}")


def current_dependency_versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "scipy": scipy.__version__,
        "scikit_learn": sklearn.__version__,
        "xgboost": xgboost.__version__,
        "joblib": joblib.__version__,
    }


def validate_safe_artifact_identifier(value: str, *, field_name: str = "identifier") -> str:
    if not isinstance(value, str) or not _SAFE_ID_RE.fullmatch(value):
        raise ArtifactError("INVALID_ARTIFACT_ID", f"Unsafe or malformed {field_name}.")
    if ".." in value or value.endswith(".") or value.upper().split(".")[0] in _WIN_RESERVED:
        raise ArtifactError("INVALID_ARTIFACT_ID", f"Traversal or reserved {field_name} rejected.")
    return value


def _assert_no_symlink_in_chain(path: Path, stop_at: Path) -> None:
    cur = path
    stop_res = stop_at.resolve(strict=False)
    while True:
        if cur.exists() or cur.is_symlink():
            if cur.is_symlink():
                raise ArtifactError("SYMLINK_REJECTED", "Symlinks are prohibited inside the artifact tree.")
        if cur.resolve(strict=False) == stop_res or cur.parent == cur:
            break
        cur = cur.parent


def _assert_contained_within_root(target: Path, artifacts_root: Path) -> Path:
    root_res = artifacts_root.resolve(strict=False)
    if target.is_symlink():
        raise ArtifactError("SYMLINK_REJECTED", "Symlink artifact path rejected.")
    target_res = target.resolve(strict=False)
    try:
        target_res.relative_to(root_res)
    except ValueError:
        raise ArtifactError("PATH_TRAVERSAL_REJECTED", "Artifact path escapes approved local artifact root.") from None
    _assert_no_symlink_in_chain(target, root_res)
    return target_res


def inspect_pipeline_no_raw_data_leak(pipe: Any) -> dict[str, Any]:
    """Check fitted scikit-learn Pipeline attributes for unintended raw DataFrame/context/secret retention."""
    violations: list[str] = []
    visited: set[int] = set()
    forbidden_attr_names = {"_EXECUTION_OWNED_GENUINE_HMAC_KEY", "authorization_handle", "ledger_path", "patient_id"}

    def _walk(obj: Any, path_str: str, depth: int) -> None:
        if depth > 6 or obj is None or id(obj) in visited:
            return
        visited.add(id(obj))
        if isinstance(obj, pd.DataFrame):
            violations.append(f"DataFrame retained at {path_str}")
            return
        if isinstance(obj, pd.Series):
            violations.append(f"Series retained at {path_str}")
            return
        if hasattr(obj, "__dict__"):
            for k, v in vars(obj).items():
                if k in forbidden_attr_names:
                    violations.append(f"Forbidden attr {k} at {path_str}")
                elif isinstance(v, (pd.DataFrame, pd.Series)):
                    violations.append(f"{type(v).__name__} retained at {path_str}.{k}")
                elif isinstance(v, (list, tuple)) and depth < 5:
                    if k in {"steps", "transformers", "transformers_"}:
                        for i, item in enumerate(v):
                            if isinstance(item, tuple):
                                for j, sub in enumerate(item):
                                    _walk(sub, f"{path_str}.{k}[{i}][{j}]", depth + 1)
                            else:
                                _walk(item, f"{path_str}.{k}[{i}]", depth + 1)
                elif hasattr(v, "get_params") and depth < 5:
                    _walk(v, f"{path_str}.{k}", depth + 1)

    _walk(pipe, "pipeline", 0)
    return {
        "raw_data_retention_detected": bool(violations),
        "violations": violations,
        "privacy_caveat": (
            "Absence of raw DataFrames/IDs does not imply model anonymity; fitted estimators can still carry "
            "statistical or memorization risk."
        ),
    }


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".meta_tmp_", dir=str(path.parent))
    tmp_p = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_p, path)
    finally:
        if tmp_p.exists():
            tmp_p.unlink(missing_ok=True)
    return hashlib.sha256(raw).hexdigest()


# ---------------------------------------------------------------------------
# Phase 10 Controlled Dataset Access
# ---------------------------------------------------------------------------


@dataclass
class Phase10AuthorizationHandle:
    """Explicit closeable Phase 10 V2 development dataset-access handle."""

    authorization_reference: str
    state: str = "ACTIVE"
    closed_reason: str | None = None

    def close(self, *, reason: str = "PHASE10_COMPLETED") -> None:
        if self.state != "CLOSED":
            self.state = "CLOSED"
            self.closed_reason = str(reason)


def create_phase10_authorization_handle(*, authorization_reference: str) -> Phase10AuthorizationHandle:
    if authorization_reference != PHASE10_AUTHORIZATION_REFERENCE:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Invalid authorization_reference for Phase 10 handle creation.",
        )
    return Phase10AuthorizationHandle(authorization_reference=PHASE10_AUTHORIZATION_REFERENCE, state="ACTIVE")


def load_phase10_authorized_research_dataset(
    *,
    research_mode_enabled: bool = False,
    phase10_data_authorized: bool = False,
    authorization_reference: str | None = None,
    authorization_handle: Phase10AuthorizationHandle | None = None,
    verification_pass_label: str = "PHASE10_V2_TRAINING",
    access_telemetry: dict[str, Any] | None = None,
) -> ResearchDatasetContext:
    """Fail-closed Phase 10 loader permitting ONLY pinned data/datasets/train.csv."""
    telem = access_telemetry if access_telemetry is not None else init_access_telemetry()
    telem.update(init_access_telemetry())

    if research_mode_enabled is not True:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Phase 10 dataset access requires explicit research_mode_enabled=True.",
        )
    if (
        phase10_data_authorized is not True
        or not isinstance(authorization_reference, str)
        or authorization_reference in EXPIRED_OR_NON_PHASE10_REFS
        or authorization_reference.startswith("SIMULATION_")
        or authorization_reference != PHASE10_AUTHORIZATION_REFERENCE
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Phase 10 dataset access denied: valid M1-A22 authorization reference required.",
        )
    if (
        not isinstance(authorization_handle, Phase10AuthorizationHandle)
        or authorization_handle.authorization_reference != PHASE10_AUTHORIZATION_REFERENCE
        or authorization_handle.state != "ACTIVE"
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Phase 10 dataset access denied: missing or closed Phase10AuthorizationHandle.",
        )

    ctx = load_research_development_dataset(
        project_root=REPO_ROOT,
        config_relpath="configs/ml/development.yaml",
        research_mode_enabled=True,
        actual_data_authorized=True,
        authorization_reference=PHASE10_AUTHORIZATION_REFERENCE,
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
            "Phase 10 dataset context must enforce non-production research provenance.",
        )
    verify_trusted_actual_context_provenance(ctx)
    rep = ctx.validation_report
    if (
        ctx.row_count != EXPECTED_STAGE8E_ROWS
        or ctx.patient_count != EXPECTED_STAGE8E_PATIENTS
        or rep.target_distribution
        != {"positive_1": EXPECTED_STAGE8E_POSITIVES, "negative_0": EXPECTED_STAGE8E_NEGATIVES}
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Phase 10 dataset row, patient, or class distribution disagreed with approved V2 baseline.",
        )
    return ctx


def validate_phase10_grouped_cv_splits(
    ctx: ResearchDatasetContext,
) -> tuple[GroupedCVSplitCollection, dict[str, Any]]:
    """Build and verify canonical 5-fold patient-grouped CV splits for Phase 10 reproduction."""
    verify_trusted_actual_context_provenance(ctx)
    splits = build_grouped_cv_splits(ctx)
    diag = validate_grouped_cv_splits(splits, dataset_context=ctx)
    if splits.split_fingerprint != EXPECTED_PHASE10_SPLIT_FINGERPRINT or len(splits.folds) != EXPECTED_N_SPLITS:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Phase 10 split fingerprint or fold count disagreed with approved M1-A20 split identity.",
        )
    pos_counts = tuple(int(f.diagnostics.held_out_positive_count) for f in splits.folds)
    neg_counts = tuple(int(f.diagnostics.held_out_negative_count) for f in splits.folds)
    if pos_counts != EXPECTED_STAGE8E_FOLD_POSITIVES or neg_counts != EXPECTED_STAGE8E_FOLD_NEGATIVES:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Phase 10 per-fold class counts disagreed with approved M1-A20 split identity.",
        )
    return splits, diag


# ---------------------------------------------------------------------------
# Artifact Index, Validation, Serialization & Trusted Reload Verification
# ---------------------------------------------------------------------------


def validate_manifest_dict(manifest: dict[str, Any]) -> None:
    required = {
        "manifest_schema_version",
        "artifact_id",
        "artifact_role",
        "execution_purpose",
        "model_type",
        "campaign_id",
        "trial_id",
        "run_id",
        "experiment_id",
        "dataset_canonical_fingerprint",
        "raw_dataset_sha256",
        "preprocessing_protocol_version",
        "requested_config_fingerprint",
        "effective_config_sha256",
        "training_row_count",
        "training_patient_count",
        "transformed_feature_count",
        "class_semantics",
        "decision_threshold",
        "reservation_id",
        "authorization_reference",
        "serialization_format",
        "artifact_filename",
        "artifact_relative_uri",
        "artifact_size_bytes",
        "artifact_sha256",
        "dependency_versions",
        "created_at_utc",
        "provenance_mode",
        "production_lineage_eligible",
        "verification_status",
    }
    missing = sorted(required - set(manifest.keys()))
    if missing:
        raise ArtifactError("MANIFEST_INVALID", f"Manifest missing required fields: {missing}")
    if manifest["manifest_schema_version"] != PHASE10_MANIFEST_SCHEMA_VERSION:
        raise ArtifactError("MANIFEST_INVALID", "Unsupported manifest_schema_version.")
    if manifest["model_type"] not in PRIMARY_MODEL_IDS:
        raise ArtifactError("BASELINE_EXCLUDED", "Manifest model_type is not an approved primary model.")
    if manifest["execution_purpose"] not in {EXECUTION_PURPOSE_CV_REPRODUCTION, EXECUTION_PURPOSE_FULL_DEV_REFIT}:
        raise ArtifactError("MANIFEST_INVALID", "Unsupported execution_purpose.")
    if manifest["production_lineage_eligible"] is not False:
        raise ArtifactError("MANIFEST_INVALID", "Artifacts cannot claim production_lineage_eligible=True.")
    if manifest["serialization_format"] != PHASE10_SERIALIZATION_FORMAT:
        raise ArtifactError("UNSUPPORTED_FORMAT", "Unsupported serialization_format.")
    if manifest["execution_purpose"] == EXECUTION_PURPOSE_FULL_DEV_REFIT:
        if manifest.get("fold_id") is not None:
            raise ArtifactError("MANIFEST_INVALID", "FULL_DEVELOPMENT_REFIT manifest must have fold_id=None.")
        if manifest.get("fold_status") != "NOT_APPLICABLE_FULL_DEVELOPMENT_REFIT":
            raise ArtifactError("MANIFEST_INVALID", "FULL_DEVELOPMENT_REFIT manifest missing explicit fold_status.")
    else:
        fid = manifest.get("fold_id")
        if isinstance(fid, bool) or not isinstance(fid, int) or not (0 <= fid < 5):
            raise ArtifactError("MANIFEST_INVALID", "CV_REPRODUCTION manifest requires integer fold_id in 0..4.")


def check_dependency_compatibility(recorded: dict[str, Any]) -> None:
    cur = current_dependency_versions()
    for key in ("python", "scikit_learn", "xgboost", "joblib", "numpy"):
        if recorded.get(key) != cur.get(key):
            raise ArtifactError(
                "DEPENDENCY_MISMATCH",
                f"Incompatible dependency version for {key}: recorded={recorded.get(key)!r} current={cur.get(key)!r}.",
            )


def load_trusted_local_pipeline_artifact(
    *,
    artifact_id: str,
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT,
    trusted_index_records: dict[str, dict[str, Any]],
) -> tuple[Any, dict[str, Any]]:
    """Deserialize a verified bounded byte snapshot strictly from the approved local root and trusted index."""
    validate_safe_artifact_identifier(artifact_id, field_name="artifact_id")
    if artifact_id not in trusted_index_records:
        raise ArtifactError("UNTRUSTED_ARTIFACT", "Artifact ID is absent from the trusted local index.")
    idx_entry = trusted_index_records[artifact_id]
    rel_uri = idx_entry.get("artifact_relative_uri")
    exp_sha = idx_entry.get("artifact_sha256")
    exp_size = idx_entry.get("artifact_size_bytes")
    if (
        not isinstance(rel_uri, str)
        or ".." in rel_uri
        or "\\" in rel_uri
        or ":" in rel_uri
        or "%" in rel_uri
        or not rel_uri.endswith(".joblib")
    ):
        raise ArtifactError("PATH_TRAVERSAL_REJECTED", "Unsafe artifact_relative_uri in trusted index.")
    if not isinstance(exp_sha, str) or len(exp_sha) != 64 or not isinstance(exp_size, int) or exp_size <= 0:
        raise ArtifactError("MANIFEST_INVALID", "Malformed integrity expectations in trusted index.")
    if exp_size > PHASE10_MAX_ARTIFACT_BYTES:
        raise ArtifactError("ARTIFACT_SIZE_EXCEEDED", "Expected artifact size exceeds maximum allowed bound.")

    root = Path(artifacts_root)
    candidate_path = _assert_contained_within_root(root / rel_uri, root)
    if not candidate_path.exists() or not candidate_path.is_file():
        raise ArtifactError("ARTIFACT_MISSING", "Artifact file does not exist.")

    manifest_path = _assert_contained_within_root(candidate_path.parent / "manifest.json", root)
    if not manifest_path.exists() or not manifest_path.is_file():
        raise ArtifactError("MANIFEST_MISSING", "Manifest file missing alongside artifact.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    validate_manifest_dict(manifest)

    if (
        manifest["artifact_id"] != artifact_id
        or manifest["artifact_relative_uri"] != rel_uri
        or manifest["artifact_sha256"] != exp_sha
        or manifest["artifact_size_bytes"] != exp_size
        or (idx_entry.get("manifest_sha256") and hashlib.sha256(manifest_path.read_bytes()).hexdigest() != idx_entry["manifest_sha256"])
    ):
        raise ArtifactError("MANIFEST_MISMATCH", "Manifest identity or checksum disagrees with trusted local index.")

    check_dependency_compatibility(manifest["dependency_versions"])

    raw_bytes = candidate_path.read_bytes()
    if len(raw_bytes) != exp_size:
        raise ArtifactError("SIZE_MISMATCH", "Artifact byte size disagrees with trusted manifest.")
    if len(raw_bytes) > PHASE10_MAX_ARTIFACT_BYTES:
        raise ArtifactError("ARTIFACT_SIZE_EXCEEDED", "Artifact byte snapshot exceeds max bound.")
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if actual_sha != exp_sha:
        raise ArtifactError("CHECKSUM_MISMATCH", "Artifact SHA-256 disagrees with trusted manifest.")

    # Deserialize strictly from the exact verified bounded byte snapshot (no path reopen race)
    obj = joblib.load(io.BytesIO(raw_bytes))
    return obj, manifest


def serialize_stage_verify_and_publish_artifact(
    *,
    fitted_pipeline: Any,
    artifact_id: str,
    run_id: str,
    experiment_id: str,
    campaign_id: str,
    trial_id: str,
    model_type: str,
    execution_purpose: str,
    fold_id: int | None,
    mlflow_run_id: str | None,
    dataset_canonical_fingerprint: str,
    raw_dataset_sha256: str,
    split_fingerprint: str | None,
    feature_schema_identity: str,
    target_schema_identity: str,
    requested_config_fingerprint: str,
    effective_config_sha256: str,
    fold_resolved_fingerprint: str | None,
    training_row_count: int,
    training_patient_count: int,
    transformed_feature_count: int,
    removed_constant_features: list[str],
    reservation_id: str,
    authorization_reference: str,
    reference_X: pd.DataFrame,
    reference_pos_probs: np.ndarray,
    reference_preds: np.ndarray,
    metrics_payload: dict[str, Any] | None = None,
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT,
) -> dict[str, Any]:
    """Safely serialize, inspect, reload-verify from bounded bytes, and atomically publish a local pipeline artifact."""
    validate_safe_artifact_identifier(artifact_id, field_name="artifact_id")
    validate_safe_artifact_identifier(run_id, field_name="run_id")
    validate_safe_artifact_identifier(experiment_id, field_name="experiment_id")
    if model_type not in PRIMARY_MODEL_IDS:
        raise ArtifactError("BASELINE_EXCLUDED", "Only approved primary models can be published to artifacts/.")
    if execution_purpose not in {EXECUTION_PURPOSE_CV_REPRODUCTION, EXECUTION_PURPOSE_FULL_DEV_REFIT}:
        raise ArtifactError("MANIFEST_INVALID", "Unsupported execution_purpose.")

    root = Path(artifacts_root)
    root.mkdir(parents=True, exist_ok=True)
    exp_dir = _assert_contained_within_root(root / run_id / experiment_id, root)
    if execution_purpose == EXECUTION_PURPOSE_CV_REPRODUCTION:
        if fold_id is None or isinstance(fold_id, bool) or not (0 <= fold_id < 5):
            raise ArtifactError("MANIFEST_INVALID", "CV artifact requires fold_id in 0..4.")
        final_rel_dir = Path(run_id) / experiment_id / "cv" / f"fold_{fold_id}"
        artifact_role = "CV_FOLD_PIPELINE"
        fold_status = f"FOLD_{fold_id}_OF_5"
    else:
        if fold_id is not None:
            raise ArtifactError("MANIFEST_INVALID", "FULL_DEVELOPMENT_REFIT artifact must have fold_id=None.")
        final_rel_dir = Path(run_id) / experiment_id / "full_development"
        artifact_role = "FULL_DEVELOPMENT_PIPELINE"
        fold_status = "NOT_APPLICABLE_FULL_DEVELOPMENT_REFIT"

    final_dir = _assert_contained_within_root(root / final_rel_dir, root)
    if final_dir.exists():
        raise ArtifactError("ARTIFACT_ALREADY_EXISTS", f"Refusing to overwrite existing artifact directory: {final_rel_dir.as_posix()}")

    # Inspect fitted object for raw DataFrame/Series/secret retention BEFORE serialization
    privacy_check = inspect_pipeline_no_raw_data_leak(fitted_pipeline)
    if privacy_check["raw_data_retention_detected"]:
        raise ArtifactError("RAW_DATA_RETENTION_DETECTED", f"Pipeline retained disallowed objects: {privacy_check['violations']}")

    # Stage inside approved root sibling directory
    stage_parent = final_dir.parent
    stage_parent.mkdir(parents=True, exist_ok=True)
    stage_rel_dir = final_rel_dir.parent / f".tmp-{final_dir.name}-{uuid.uuid4().hex[:12]}"
    stage_dir = _assert_contained_within_root(root / stage_rel_dir, root)
    stage_dir.mkdir(parents=True, exist_ok=False)

    try:
        staged_joblib = stage_dir / "pipeline.joblib"
        joblib.dump(fitted_pipeline, staged_joblib, compress=3, protocol=5)
        raw_bytes = staged_joblib.read_bytes()
        size_bytes = len(raw_bytes)
        if size_bytes <= 0 or size_bytes > PHASE10_MAX_ARTIFACT_BYTES:
            raise ArtifactError("ARTIFACT_SIZE_EXCEEDED", f"Serialized artifact size out of bounds: {size_bytes}")
        sha256_hex = hashlib.sha256(raw_bytes).hexdigest()

        created_utc = datetime.now(timezone.utc).isoformat()
        deps = current_dependency_versions()
        final_rel_uri = (final_rel_dir / "pipeline.joblib").as_posix()
        staged_rel_uri = (stage_rel_dir / "pipeline.joblib").as_posix()

        prov_payload = {
            "artifact_id": artifact_id,
            "execution_purpose": execution_purpose,
            "artifact_role": artifact_role,
            "model_type": model_type,
            "fold_id": fold_id,
            "fold_status": fold_status,
            "dataset_canonical_fingerprint": dataset_canonical_fingerprint,
            "raw_dataset_sha256": raw_dataset_sha256,
            "cv_protocol_version": CV_PROTOCOL_VERSION if split_fingerprint is not None else None,
            "split_fingerprint": split_fingerprint,
            "configuration_level_cv_split_reference": (
                EXPECTED_PHASE10_SPLIT_FINGERPRINT if execution_purpose == EXECUTION_PURPOSE_FULL_DEV_REFIT else None
            ),
            "feature_schema_identity": feature_schema_identity,
            "target_schema_identity": target_schema_identity,
            "preprocessing_protocol_version": PREPROCESSING_PROTOCOL_VERSION,
            "requested_config_fingerprint": requested_config_fingerprint,
            "effective_config_sha256": effective_config_sha256,
            "fold_resolved_fingerprint": fold_resolved_fingerprint,
            "removed_constant_features": list(removed_constant_features),
            "reservation_id": reservation_id,
            "authorization_reference": authorization_reference,
            "mlflow_run_id": mlflow_run_id,
            "dependency_versions": deps,
            "raw_data_inspection": privacy_check,
            "provenance_mode": RESEARCH_PROVENANCE_MODE,
            "production_lineage_eligible": False,
            "artifact_status": (
                FULL_DEV_ARTIFACT_STATUS if execution_purpose == EXECUTION_PURPOSE_FULL_DEV_REFIT else "LOCAL_RESEARCH_CV_FOLD_ARTIFACT"
            ),
            "dec14_status": "OPEN_LOCAL_CONVENTION_ONLY",
        }
        prov_sha = _write_json_atomic(stage_dir / "provenance.json", prov_payload)

        if metrics_payload is not None and execution_purpose == EXECUTION_PURPOSE_CV_REPRODUCTION:
            metrics_sha = _write_json_atomic(stage_dir / "metrics.json", metrics_payload)
        else:
            metrics_sha = None

        staged_manifest = {
            "manifest_schema_version": PHASE10_MANIFEST_SCHEMA_VERSION,
            "artifact_id": artifact_id,
            "artifact_role": artifact_role,
            "execution_purpose": execution_purpose,
            "model_type": model_type,
            "campaign_id": campaign_id,
            "trial_id": trial_id,
            "run_id": run_id,
            "experiment_id": experiment_id,
            "mlflow_run_id": mlflow_run_id,
            "fold_id": fold_id,
            "fold_status": fold_status,
            "dataset_canonical_fingerprint": dataset_canonical_fingerprint,
            "raw_dataset_sha256": raw_dataset_sha256,
            "cv_protocol_version": CV_PROTOCOL_VERSION if execution_purpose == EXECUTION_PURPOSE_CV_REPRODUCTION else None,
            "split_fingerprint": split_fingerprint if execution_purpose == EXECUTION_PURPOSE_CV_REPRODUCTION else None,
            "configuration_level_cv_split_reference": (
                EXPECTED_PHASE10_SPLIT_FINGERPRINT if execution_purpose == EXECUTION_PURPOSE_FULL_DEV_REFIT else None
            ),
            "feature_schema_identity": feature_schema_identity,
            "target_schema_identity": target_schema_identity,
            "preprocessing_protocol_version": PREPROCESSING_PROTOCOL_VERSION,
            "requested_config_fingerprint": requested_config_fingerprint,
            "effective_config_sha256": effective_config_sha256,
            "fold_resolved_fingerprint": fold_resolved_fingerprint,
            "training_row_count": int(training_row_count),
            "training_patient_count": int(training_patient_count),
            "transformed_feature_count": int(transformed_feature_count),
            "removed_constant_features": list(removed_constant_features),
            "class_semantics": {"0": "negative_no_5pct_decline", "1": "positive_simulated_decline_5pct_12m"},
            "decision_threshold": float(APPROVED_DECISION_THRESHOLD),
            "reservation_id": reservation_id,
            "authorization_reference": authorization_reference,
            "serialization_format": PHASE10_SERIALIZATION_FORMAT,
            "artifact_filename": "pipeline.joblib",
            "artifact_relative_uri": staged_rel_uri,
            "provenance_relative_uri": (final_rel_dir / "provenance.json").as_posix(),
            "provenance_sha256": prov_sha,
            "metrics_relative_uri": (final_rel_dir / "metrics.json").as_posix() if metrics_sha is not None else None,
            "metrics_sha256": metrics_sha,
            "artifact_size_bytes": size_bytes,
            "artifact_sha256": sha256_hex,
            "dependency_versions": deps,
            "created_at_utc": created_utc,
            "provenance_mode": RESEARCH_PROVENANCE_MODE,
            "production_lineage_eligible": False,
            "artifact_status": (
                FULL_DEV_ARTIFACT_STATUS if execution_purpose == EXECUTION_PURPOSE_FULL_DEV_REFIT else "LOCAL_RESEARCH_CV_FOLD_ARTIFACT"
            ),
            "verification_status": "STAGED_PENDING_RELOAD",
        }
        validate_manifest_dict(staged_manifest)
        staged_manifest_sha = _write_json_atomic(stage_dir / "manifest.json", staged_manifest)

        # Verify staged artifact via trusted loader (bounded bytes snapshot!)
        reloaded, _ = load_trusted_local_pipeline_artifact(
            artifact_id=artifact_id,
            artifacts_root=root,
            trusted_index_records={
                artifact_id: {
                    "artifact_relative_uri": staged_rel_uri,
                    "artifact_sha256": sha256_hex,
                    "artifact_size_bytes": size_bytes,
                    "manifest_sha256": staged_manifest_sha,
                }
            },
        )
        # Non-fitting reload prediction correspondence check
        est_step = reloaded.named_steps["estimator"] if hasattr(reloaded, "named_steps") else reloaded
        classes = validate_binary_class_labels(getattr(reloaded, "classes_", getattr(est_step, "classes_", None)))
        rel_proba = reloaded.predict_proba(reference_X)
        rel_pos = extract_positive_class_probabilities(
            rel_proba,
            classes=classes,
            expected_sample_count=len(reference_X),
            row_sum_tolerance=DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
        )
        rel_preds = derive_binary_predictions_from_probabilities(rel_pos, decision_threshold=APPROVED_DECISION_THRESHOLD)
        max_abs_diff = float(np.max(np.abs(rel_pos - np.asarray(reference_pos_probs, dtype=np.float64))))
        label_mismatches = int(np.sum(rel_preds != np.asarray(reference_preds, dtype=np.int64)))
        if max_abs_diff > PHASE10_RELOAD_PROB_TOLERANCE or label_mismatches != 0:
            raise ArtifactError(
                "RELOAD_CORRESPONDENCE_MISMATCH",
                f"Reloaded prediction mismatch: max_abs_diff={max_abs_diff}, label_mismatches={label_mismatches}",
            )

        reload_report = {
            "artifact_id": artifact_id,
            "verification_kind": (
                "SERIALIZATION_INFERENCE_CORRESPONDENCE_ONLY"
                if execution_purpose == EXECUTION_PURPOSE_FULL_DEV_REFIT
                else "CV_HELD_OUT_RELOAD_CORRESPONDENCE"
            ),
            "compared_row_count": int(len(reference_X)),
            "max_abs_probability_diff": max_abs_diff,
            "label_mismatch_count": label_mismatches,
            "tolerance": PHASE10_RELOAD_PROB_TOLERANCE,
            "classes_verified": list(classes),
            "outcome": "PASS",
        }

        # Rewrite final manifest pointing to final URI before atomic os.replace()
        final_manifest = dict(staged_manifest)
        final_manifest["artifact_relative_uri"] = final_rel_uri
        final_manifest["verification_status"] = "VERIFIED_TRUSTED_RELOAD_PASSED"
        final_manifest["reload_verification"] = reload_report
        final_manifest_sha = _write_json_atomic(stage_dir / "manifest.json", final_manifest)

        # Atomic publication
        os.replace(stage_dir, final_dir)

        return {
            "artifact_id": artifact_id,
            "artifact_role": artifact_role,
            "execution_purpose": execution_purpose,
            "fold_id": fold_id,
            "artifact_relative_uri": final_rel_uri,
            "manifest_relative_uri": (final_rel_dir / "manifest.json").as_posix(),
            "provenance_relative_uri": (final_rel_dir / "provenance.json").as_posix(),
            "artifact_size_bytes": size_bytes,
            "artifact_sha256": sha256_hex,
            "manifest_sha256": final_manifest_sha,
            "provenance_sha256": prov_sha,
            "metrics_sha256": metrics_sha,
            "reload_verification": reload_report,
            "privacy_inspection": privacy_check,
            "manifest": final_manifest,
        }
    except Exception:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)
        raise
