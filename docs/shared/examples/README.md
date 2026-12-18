# Shared Contract v1.0.0 Synthetic JSON Examples

All JSON payloads in this directory are **synthetic examples only** (zero patient records, zero real clinical performance metrics, and zero real model binaries).

| File | Contract | Notes |
|---|---|---|
| `experiment_request.json` | `ExperimentRequest` | Logistic regression request under `campaign-ckd-001` / `exp-logreg-0001` / `attempt=1` |
| `artifact_provenance.json` | `ArtifactProvenance` | Full dataset, split, 37-feature, hyperparameter, and environment provenance |
| `artifact_manifest.json` | `ArtifactManifest` | Canonical URI and integrity manifest; `provenance_sha256` matches SHA-256 of `artifact_provenance.json` |
| `candidate_success.json` | `CandidateResult` (`SUCCESS`) | Pooled OOF `cv_metrics`, 5 `fold_metrics`, `ddof=0` `cv_summary`, and `artifact_manifest` |
| `candidate_failure.json` | `CandidateResult` (`FAILED`) | Structured `DATASET_MISMATCH` error with zero fabricated metrics or artifact manifest |
