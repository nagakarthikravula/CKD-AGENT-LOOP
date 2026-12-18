# Member 1 Trainer Integration Dependencies

Before integrating real Member 1 training in Phase 10+, the following production dependencies remain owned by Member 1:

1. **Authoritative `TrainingRuntimeContext`**: Production runtime implementation supplying verified `trusted_n_jobs`, `max_allowed_n_jobs`, `trusted_development_patient_count`, `allow_validation_holdout_scoring`, and immutable dataset/split metadata for `validate_production_candidate_acceptance`.
2. **Real Dataset & Split Verification**: Production dataset loading, V2 fingerprint calculation, patient-grouped `StratifiedGroupKFold` (`cv_folds=5`, `random_seed=42`) split manifest hashing, and zero patient leakage proof.
3. **Production Estimator & Preprocessing Execution**: Actual construction and fitting of `dummy_prior`, `logistic_regression`, `random_forest`, and `xgboost` inside V2 leakage-safe preprocessing pipelines.
4. **Atomic Artifact Storage Allocation**: Host case-insensitive collision protection on Windows NTFS, no-overwrite artifact directory allocation, and real `ArtifactProvenance` SHA-256 verification.
5. **Production Transient Error Taxonomy**: Agreed authoritative production `ErrorCode` / `error_detail_code` contract specifying whether a production failure happened safely before irreversible state mutations (currently mock-only `MOCK_TRANSIENT_TRAINING_FAILURE`).
6. **External Execution Preemption**: Controller leases (`M2-P7-002`) cannot terminate OS-level stuck Trainer subprocesses; production runner integration requires process-group / container timeout supervision.
