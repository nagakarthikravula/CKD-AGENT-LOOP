# Autonomous Loop Limitations and Roadmap (Post-Phase 9)

## Known Limitations in Phase 7–9 Implementation

1. **Synthetic Mock Data Only**: All Phase 8–9 executions use deterministic synthetic `MockTrainer` metrics; zero real CKD data or sklearn/xgboost models were trained.
2. **Two-SQLite-File Boundary**: `campaigns.sqlite3` and `optuna_studies.sqlite3` do not share an atomic distributed commit; recovery reconciliation bridges intermediate crashes conservatively.
3. **Windows NTFS Case-Insensitive Identifier Risk (`AUDIT-006`)**: Preserved portable identifiers (`ExperimentRequest`) permit case-variants at schema level; Agent SQLite registry enforces `.casefold()` uniqueness, while artifact filesystem collision protection requires Member 1 runtime enforcement.
4. **Lease Fencing Across OS Boundaries**: Lease acquisition prevents cooperative optimizer concurrency (`ControllerOwnershipError`), while non-responsive zombie workers still require explicit `--confirm-inactive` operator reconciliation.
5. **No Empirical Champion Selection or Final Approval**: `best_observed_oof_auroc` is strictly a development study summary metric and carries zero validation or clinical claim.

## Explicitly Deferred to Phase 10+ (Out of Authorized Scope Here)

- Authoritative Member 3 Judge contract reconciliation & adapter integration.
- Member 1 production `TrainerPort` & `TrainingRuntimeContext` integration.
- Official validation scheduling & champion selection / freezing.
- MLflow tracking integration (`mlflow 2.22.5` currently unused at runtime).
- Operator-authorized restricted final evaluation.
