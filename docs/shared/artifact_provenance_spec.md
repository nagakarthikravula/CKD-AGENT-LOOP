# ArtifactManifest & ArtifactProvenance Specification

## 1. Canonical Artifact-Root-Relative Layout

All paths are relative to a **trusted runtime artifact root** (never serialized with a leading `artifacts/` directory, drive letter, URL scheme, or host prefix):

```text
<campaign_id>/<experiment_id>/attempt_001/pipeline.joblib
<campaign_id>/<experiment_id>/attempt_001/manifest.json
<campaign_id>/<experiment_id>/attempt_001/provenance.json
<campaign_id>/<experiment_id>/attempt_001/metrics.json
```

Attempt formatting uses `f"attempt_{attempt:03d}"` (minimum width 3 digits; `attempt=1000` formats as `attempt_1000`).

---

## 2. Accepted Field Allocation & Non-Circular Sequence (M1-M2-015 / M1-M2-016)

To eliminate circular checksum dependencies and avoid redundant serialized aliases, runtime publication must follow this strict sequential order:
1. Finalize `pipeline.joblib` bytes in an exclusive staging location and compute `artifact_sha256` + `artifact_size_bytes`.
2. Finalize `provenance.json` bytes (`ArtifactProvenance`, containing zero manifest checksums) and compute `provenance_sha256`.
3. Write `manifest.json` (`ArtifactManifest`) binding `artifact_sha256`, `artifact_size_bytes`, `provenance_sha256`, URIs, and shared identity fields.
4. Atomically publish the finalized immutable attempt directory/files without overwriting any existing case-variant or attempt target.

Note: Transformed feature metadata permits legitimate overlap between `dropped_constant_features` and `missing_indicator_features` when an authorized predictor has structural missingness and constant observed values inside a fold.

### 2.1 `ArtifactProvenance` (`provenance.json` — Scientific & Environment Lineage)
Contains zero manifest checksums:
- **Execution Identity**: `schema_version`, `campaign_id`, `run_id`, `experiment_id`, `attempt`, `artifact_id`
- **Data & Split Lineage**: `dataset_version` (`"V2"`), `dataset_fingerprint` (SHA-256), `split_manifest_id`, `fold_fingerprint` (SHA-256)
- **Feature Identity**: `feature_schema_version` (`"2.0"`), `feature_bundle` (`"full_v2"`), `authorized_feature_names` (exact ordered 37 V2 predictors), `transformed_feature_metadata`
- **Model & Hyperparameters**: `model_type`, `requested_hyperparameters` (validated by Agent policy), `resolved_hyperparameters` (validated by general estimator policy; preserves all requested values with type-aware equality)
- **Protocol Settings**: `preprocessing_profile` (`"default_v2"`), `calibration_method` (`"none"`), `decision_threshold` (`0.5`), `random_seed` (`42`), `cv_folds` (`5`), `evaluation_protocol_version`, `training_protocol_version`
- **Environment & Timestamp**: `dependency_versions` (requires `"python"` and `"scikit_learn"`), `git_commit`, `created_at_utc` (timezone-aware UTC)

### 2.2 `ArtifactManifest` (`manifest.json` — Integrity & URI Binding)
Written after `pipeline.joblib` and `provenance.json`:
- **Execution & Binding Identity**: `schema_version`, `campaign_id`, `run_id`, `experiment_id`, `attempt`, `artifact_id`
- **Canonical URIs**: `artifact_uri` (`pipeline.joblib`), `manifest_uri` (`manifest.json`), `provenance_uri` (`provenance.json`)
- **Integrity Metadata**: `serialization_format` (`"joblib"`), `artifact_sha256`, `artifact_size_bytes` (`> 0`), `provenance_sha256`
- **Cross-Check Binding Keys**: `model_type`, `dataset_fingerprint`, `split_manifest_id`, `evaluation_protocol_version`, `training_protocol_version`, `created_at_utc`

`validate_manifest_provenance_binding(manifest, provenance)` verifies exact agreement across all shared binding keys.

---

## 3. Seven-Layer Security & Integrity Boundary Model

Schema validation covers **Layer 1 only**. Layers 2–7 must be enforced by Member 1's trusted runtime (`ml/artifact_manager.py`, `ml/trainer.py`) and Member 3's verification pipeline:

1. **Lexical URI Validation (Shared Contract Layer)**: `validate_artifact_uri` enforces exact string equality against `<campaign_id>/<experiment_id>/attempt_NNN/<filename>`, rejecting absolute paths, Windows drive letters, backslashes, URL schemes/authorities (`file:///`, `mlflow-artifacts://`), percent-encoding (`%2e`), `..`, and cross-campaign/experiment/attempt references. **Does not inspect the filesystem.**
2. **Trusted Filesystem Containment (Runtime Responsibility)**: Resolve `(artifacts_root / relative_uri).resolve()` and verify `resolved.is_relative_to(artifacts_root.resolve())`.
3. **Symlink Escape Prevention (Runtime Responsibility)**: Reject any symlink in the parent directories or target artifact files (`Path.is_symlink()` / `O_NOFOLLOW`) before reading or writing.
4. **Actual Artifact Byte Verification (Runtime Responsibility)**: Read actual bytes of `pipeline.joblib`, verify `len(bytes) == artifact_size_bytes` and `sha256(bytes) == artifact_sha256`.
5. **Provenance Byte Verification (Runtime Responsibility)**: Read actual bytes of `provenance.json`, verify `sha256(bytes) == manifest.provenance_sha256`, then validate `ArtifactProvenance.model_validate_json(...)` and `validate_manifest_provenance_binding(...)`.
6. **Immutable Attempt-Specific Storage & Atomic No-Overwrite Publication (Runtime Responsibility)**: Reserve the `(campaign_id, experiment_id, attempt)` identity exclusively (checking `casefold()` uniqueness on Windows NTFS), create `attempt_NNN` atomically without overwrite, and never rely on `os.replace()` alone (since `os.replace` overwrites an existing target and does **not** guarantee no-overwrite semantics). Use exclusive creation (`mkdir(exist_ok=False)` / `O_CREAT | O_EXCL`) and isolated temporary staging so completed attempts can never be overwritten or raced.
7. **Trusted Deserialization (Runtime Responsibility)**: A matching SHA-256 checksum proves byte consistency relative to a manifest; **it never makes an untrusted pickle/`joblib` file safe**. Only deserialize artifacts produced by the trusted pipeline inside a controlled boundary after manifest & provenance verification.
