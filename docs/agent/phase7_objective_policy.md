# Phase 7 Objective Extraction & Validation Policy (`extract_valid_oof_auroc`)

Implemented in `agent/optimization/reconciliation.py::extract_valid_oof_auroc()`:

1. Revalidate `CandidateResult` (`revalidate_candidate_result`) and confirm `status == CandidateExecutionStatus.SUCCESS`.
2. Verify strict request-result identity & protocol binding (`validate_request_result_binding(expected_request, res)`).
3. Require `cv_metrics is not None`, `cv_metrics.evaluation_scope == EvaluationScope.DEVELOPMENT_CV_OOF`, and `cv_metrics.fold_index is None`.
4. Read `cv_metrics.auroc` strictly (full IEEE-754 float precision, finite, non-boolean, in `[0.0, 1.0]`).
5. **Undefined Primary AUROC**: When `cv_metrics.auroc is None`, returns `valid=False, objective_value=None, terminal_optuna_state="FAIL", reason="undefined_primary_auroc"` — never fabricates `0.0` or substitutes `fold_metrics` mean, `accuracy`, `validation_metrics`, or Mock Judge verdicts.

## Synthetic Objective Landscape Limitation (`agent/mocks/trainer.py`)
`MockTrainer._synthetic_quality_signal()` produces smooth deterministic `(y_true, y_prob)` separation across model families and hyperparameters so TPE demonstrates adaptive exploitation in tests and CLI runs while preserving full mathematical consistency across AUROC, AP, Brier, calibration, and confusion matrices. It carries zero real clinical signal and is non-representative of CKD V2 data.
