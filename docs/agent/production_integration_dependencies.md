# Production Integration Dependencies (Member 1 & Member 3)

## Member 1 (ML Pipeline Engineer) Dependencies
- Implement `ml.runtime.TrainingRuntimeContext` exposing trusted `trusted_n_jobs`, `max_allowed_n_jobs`, `trusted_development_patient_count`, `trusted_development_sample_count`, `allow_validation_holdout_scoring`, and pinned protocol/dataset/split identities.
- Implement `ml.trainer.train_candidate(request, runtime_context)` and real estimator compatibility tests (`logistic_regression`, `random_forest`, `xgboost`, `dummy_prior`).
- Implement canonical split-manifest serialization + SHA-256 `split_manifest_id` generation and verified row-level `StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)` separation.
- Implement trusted filesystem containment, symlink/reparse protection, Windows NTFS `casefold()` collision scanning, exclusive reservation + atomic no-overwrite publication, byte SHA-256 verification, and trusted deserialization.

## Member 3 (Independent Judge Engineer) Dependencies
- Finalize authoritative `JudgeRequest`, `JudgeFeedback`, `JudgeVerdict` (`PASS`, `FAIL`, `INCONCLUSIVE`), and `validate_candidate_judge_binding`.
- Define authoritative acceptance thresholds, Brier calibration gates, `dummy_prior` / `FAILED` champion exclusion, and `validation.csv` holdout authorization rules.
- Maintain restricted final evaluation dataset isolation and independent pre-deserialization SHA-256/origin verification.
