"""Controlled read-only local artifact reference adapter for Phase 11 (DEC-14 OPEN)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ml.integration.errors import IntegrationError, IntegrationErrorCode
from ml.integration.schemas import ControlledArtifactReference
from ml.phase10_artifacts import (
    DEFAULT_ARTIFACTS_ROOT,
    EXECUTION_PURPOSE_CV_REPRODUCTION,
    EXECUTION_PURPOSE_FULL_DEV_REFIT,
    ArtifactError,
    check_dependency_compatibility,
    load_trusted_local_pipeline_artifact,
    validate_manifest_dict,
    validate_safe_artifact_identifier,
)

PHASE10_RUN_DIR_NAME = "run_m1a22_phase10"


def load_trusted_phase10_artifact_index(
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT,
    *,
    run_id: str = PHASE10_RUN_DIR_NAME,
) -> dict[str, dict[str, Any]]:
    """Build read-only trusted local artifact index from published Phase 10 artifact_index.json files."""
    validate_safe_artifact_identifier(run_id, field_name="run_id")
    root = Path(artifacts_root).resolve(strict=False)
    run_dir = (root / run_id).resolve(strict=False)
    try:
        run_dir.relative_to(root)
    except ValueError:
        raise IntegrationError(
            IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE,
            stage="artifact_index",
        ) from None
    if not run_dir.exists():
        raise IntegrationError(
            IntegrationErrorCode.ARTIFACT_NOT_FOUND,
            stage="artifact_index",
        )
    combined: dict[str, dict[str, Any]] = {}
    for idx_path in sorted(run_dir.glob("*/artifact_index.json")):
        if idx_path.is_symlink():
            raise IntegrationError(
                IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE,
                stage="artifact_index",
            )
        obj = json.loads(idx_path.read_text(encoding="utf-8"))
        for aid, entry in (obj.get("artifacts") or {}).items():
            combined[str(aid)] = dict(entry)
    return combined


def _map_artifact_error(exc: ArtifactError, *, artifact_id: str | None = None) -> IntegrationError:
    mapping = {
        "INVALID_ARTIFACT_ID": IntegrationErrorCode.INVALID_IDENTIFIER,
        "PATH_TRAVERSAL_REJECTED": IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE,
        "SYMLINK_REJECTED": IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE,
        "UNTRUSTED_ARTIFACT": IntegrationErrorCode.ARTIFACT_NOT_FOUND,
        "ARTIFACT_MISSING": IntegrationErrorCode.ARTIFACT_NOT_FOUND,
        "MANIFEST_MISSING": IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
        "MANIFEST_MISMATCH": IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
        "MANIFEST_INVALID": IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
        "CHECKSUM_MISMATCH": IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
        "SIZE_MISMATCH": IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
        "ARTIFACT_SIZE_EXCEEDED": IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
        "DEPENDENCY_MISMATCH": IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
        "UNSUPPORTED_FORMAT": IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
        "BASELINE_EXCLUDED": IntegrationErrorCode.BASELINE_CANDIDATE_PROHIBITED,
    }
    return IntegrationError(
        mapping.get(exc.code, IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH),
        stage="artifact_verification",
        retryable=False,
        safe_context={"artifact_id": artifact_id} if artifact_id else None,
        internal_diagnostic=str(exc),
    )


def resolve_controlled_artifact_reference(
    artifact_id: str,
    *,
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT,
    trusted_index: dict[str, dict[str, Any]] | None = None,
    expected_purpose: str | None = None,
    expected_role: str | None = None,
    verify_file_bytes: bool = True,
) -> ControlledArtifactReference:
    """Resolve opaque artifact_id to verified ControlledArtifactReference (read-only, zero deserialization)."""
    try:
        validate_safe_artifact_identifier(artifact_id, field_name="artifact_id")
    except ArtifactError as exc:
        raise _map_artifact_error(exc, artifact_id=None) from None

    index = (
        trusted_index
        if trusted_index is not None
        else load_trusted_phase10_artifact_index(artifacts_root)
    )
    if artifact_id not in index:
        raise IntegrationError(
            IntegrationErrorCode.ARTIFACT_NOT_FOUND,
            stage="artifact_lookup",
            safe_context={"artifact_id": artifact_id},
        )
    entry = index[artifact_id]
    root = Path(artifacts_root).resolve(strict=False)
    rel_uri = entry.get("artifact_relative_uri", "")
    m_rel_uri = entry.get("manifest_relative_uri", "")
    if (
        not isinstance(rel_uri, str)
        or not isinstance(m_rel_uri, str)
        or ".." in rel_uri
        or ".." in m_rel_uri
        or "\\" in rel_uri
        or "\\" in m_rel_uri
        or ":" in rel_uri
        or "%" in rel_uri
    ):
        raise IntegrationError(
            IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE,
            stage="artifact_lookup",
            safe_context={"artifact_id": artifact_id},
        )

    art_path = (root / rel_uri).resolve(strict=False)
    man_path = (root / m_rel_uri).resolve(strict=False)
    try:
        art_path.relative_to(root)
        man_path.relative_to(root)
    except ValueError:
        raise IntegrationError(
            IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE,
            stage="artifact_lookup",
            safe_context={"artifact_id": artifact_id},
        ) from None
    if art_path.is_symlink() or man_path.is_symlink():
        raise IntegrationError(
            IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE,
            stage="artifact_lookup",
            safe_context={"artifact_id": artifact_id},
        )
    if not art_path.is_file() or not man_path.is_file():
        raise IntegrationError(
            IntegrationErrorCode.ARTIFACT_NOT_FOUND,
            stage="artifact_lookup",
            safe_context={"artifact_id": artifact_id},
        )

    m_bytes = man_path.read_bytes()
    m_sha = hashlib.sha256(m_bytes).hexdigest()
    if entry.get("manifest_sha256") and m_sha != entry["manifest_sha256"]:
        raise IntegrationError(
            IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
            stage="manifest_verification",
            safe_context={"artifact_id": artifact_id},
        )
    mf = json.loads(m_bytes.decode("utf-8"))
    try:
        validate_manifest_dict(mf)
        check_dependency_compatibility(mf["dependency_versions"])
    except ArtifactError as exc:
        raise _map_artifact_error(exc, artifact_id=artifact_id) from None

    if (
        mf["artifact_id"] != artifact_id
        or mf["artifact_sha256"] != entry.get("artifact_sha256")
        or mf["artifact_size_bytes"] != entry.get("artifact_size_bytes")
    ):
        raise IntegrationError(
            IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
            stage="manifest_verification",
            safe_context={"artifact_id": artifact_id},
        )

    if expected_purpose is not None and mf["execution_purpose"] != expected_purpose:
        raise IntegrationError(
            IntegrationErrorCode.ARTIFACT_ROLE_MISMATCH,
            stage="role_verification",
            safe_context={"artifact_id": artifact_id, "execution_purpose": expected_purpose},
        )
    if expected_role is not None and mf["artifact_role"] != expected_role:
        raise IntegrationError(
            IntegrationErrorCode.ARTIFACT_ROLE_MISMATCH,
            stage="role_verification",
            safe_context={"artifact_id": artifact_id},
        )

    if verify_file_bytes:
        raw = art_path.read_bytes()
        if len(raw) != int(mf["artifact_size_bytes"]) or hashlib.sha256(raw).hexdigest() != mf["artifact_sha256"]:
            raise IntegrationError(
                IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH,
                stage="artifact_verification",
                safe_context={"artifact_id": artifact_id},
            )

    return ControlledArtifactReference(
        artifact_id=mf["artifact_id"],
        artifact_role=mf["artifact_role"],
        model_type=mf["model_type"],
        execution_purpose=mf["execution_purpose"],
        fold_id=mf["fold_id"],
        fold_status=mf["fold_status"],
        manifest_schema_version=mf["manifest_schema_version"],
        manifest_sha256=m_sha,
        artifact_sha256=mf["artifact_sha256"],
        artifact_size_bytes=int(mf["artifact_size_bytes"]),
        serialization_format=mf["serialization_format"],
        dataset_canonical_fingerprint=mf["dataset_canonical_fingerprint"],
        requested_config_fingerprint=mf["requested_config_fingerprint"],
        effective_config_sha256=mf["effective_config_sha256"],
        preprocessing_protocol_version=mf["preprocessing_protocol_version"],
        reservation_id=mf["reservation_id"],
        mlflow_run_id=mf.get("mlflow_run_id"),
        provenance_mode=mf["provenance_mode"],
        artifact_status=mf.get("artifact_status", "LOCAL_RESEARCH_ARTIFACT"),
        verification_status=mf["verification_status"],
        production_lineage_eligible=False,
        dec14_status="OPEN",
    )


def load_verified_artifact_for_nonfitting_inference(
    artifact_id: str,
    *,
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT,
    trusted_index: dict[str, dict[str, Any]] | None = None,
) -> tuple[Any, ControlledArtifactReference]:
    """Load an existing verified fitted pipeline via bounded verified bytes (zero fitting)."""
    index = (
        trusted_index
        if trusted_index is not None
        else load_trusted_phase10_artifact_index(artifacts_root)
    )
    ref = resolve_controlled_artifact_reference(
        artifact_id, artifacts_root=artifacts_root, trusted_index=index, verify_file_bytes=True
    )
    try:
        obj, _ = load_trusted_local_pipeline_artifact(
            artifact_id=artifact_id,
            artifacts_root=artifacts_root,
            trusted_index_records=index,
        )
    except ArtifactError as exc:
        raise _map_artifact_error(exc, artifact_id=artifact_id) from None
    return obj, ref
