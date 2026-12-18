# Phase 7 Targeted Hardening Findings Report (`M2-P7-001` through `M2-P7-006`)

Scope: Registry Schema `1.2.0` (`agent/registry.py`, `agent/storage/sqlite_registry.py`, `agent/budget.py`, `agent/mock_contracts.py`, `agent/mocks/trainer.py`, `agent/optimization/study_manager.py`, `agent/optimization/trial_registry.py`, `agent/optimization/optimizer.py`, `agent/errors.py`).

## 1. `M2-P7-001` — Startup Initialization Crash Consistency

- **Existing behavior**: `OptunaStudyManager.ensure_study_initialized` registered `optuna_studies` and enqueued `STARTUP_TRIAL_CONFIGS` (3 startup configs) before setting `startup_enqueued=True`, creating crash windows before enqueue 1, after enqueue 1/2/3, or before acknowledgment.
- **Reproduced defect / risk**: Partial crashes left `startup_enqueued=False` with a subset of startup trials in `optuna_studies` / `study.sqlite3`. Naive re-enqueue risked either duplicating startup trials or leaving fewer than 3 startup configs. Also Optuna keeps `WAITING` / pre-`suggest_*` trial parameters inside `trial.system_attrs["fixed_params"]` with `trial.params == {}`.
- **Correction implemented**: `_reconcile_startup_trials` in `agent/optimization/study_manager.py` tags each startup trial with deterministic `startup_key = f"startup:v1:{model_type}"`, inspects existing startup trials reading `dict(t.params) if t.params else dict(t.system_attrs.get("fixed_params", {}))`, validates exact configuration agreement, enqueues only missing entries via `skip_if_exists=True`, and rejects `startup_enqueued=True` with missing startup trials or conflicting configs.
- **Verification**: `tests/agent/test_phase7_hardening.py::test_m2_p7_001_startup_crash_recovery_all_windows[0..3]` and `test_m2_p7_001_conflicting_or_missing_startup_blocks_optimization`.
- **Remaining limitation**: SQLite campaign registry and Optuna RDBStorage remain two distinct SQLite databases; there is no distributed XA two-phase commit across both files.

## 2. `M2-P7-002` — Concurrent Optimizer Process Protection

- **Existing behavior**: `CampaignRegistry` serialized individual reservations in SQLite (`BEGIN IMMEDIATE`), but nothing prevented two concurrent `MockOptimizationDriver` processes from invoking `study.ask()` simultaneously.
- **Correction implemented**: Added `controller_leases` table (`schema 1.2.0`), `ControllerLeaseRecord`, `ControllerOwnershipError`, and lease/fencing APIs (`acquire_controller_lease`, `verify_controller_lease`, `release_controller_lease`, `get_controller_lease`) in `CampaignRegistry`. Both `MockOptimizationDriver` and `AutonomousCampaignController` acquire and verify an exclusive lease + monotonic `fencing_token` before `study.ask()`, `reserve_execution()`, or state transitions.
- **Verification**: `test_m2_p7_002_lease_ownership_and_stale_fencing_rejection` and two-subprocess race test `test_m2_p7_002_real_subprocess_concurrent_optimizer_race`.
- **Remaining limitation**: Lease expiry cannot forcibly terminate an OS process stuck inside an external Trainer call; recovery reconciliation still requires confirming prior executor inactivity (`confirm_prior_executor_inactive=True`).

## 3. `M2-P7-003` — Closure and Pending-Work Consistency

- **Existing behavior**: Calling `close_optimization` did not consistently terminalize `RETRY_PENDING` logical experiments and bindings or guarantee `reserve_execution` rejected subsequent retries once closed.
- **Correction implemented**: `OptunaTrialRegistry.close_optimization` atomically transitions `RETRY_PENDING` experiments to `FAILED` (`EXPERIMENT_RETRY_TERMINALIZED`) and transitions pending bindings whose attempt already completed/failed to `TELL_PENDING` `FAIL` (syncable without retraining). `CampaignRegistry._reserve_internal` explicitly checks `camp.optimization_closed` and raises `BudgetExhaustedError` even for attempt 2 retries. Unresolved `RESERVED`/`RUNNING` attempts are preserved for explicit recovery rather than fabricated.
- **Verification**: `test_m2_p7_003_closure_terminalizes_retry_pending_and_blocks_new_work`.
- **Remaining limitation**: `optimization_closed` closure guarantees within Agent registry cannot stop an external process running outside the controller's lease.

## 4. `M2-P7-004` — Registry Migration Preservation and Rollback

- **Existing behavior**: Upgrading from `1.0.0` or `1.1.0` needed atomic additive schema upgrade to `1.2.0` (`controller_leases`, `feedback_decisions`, `closure_records`, and `campaigns` columns).
- **Correction implemented**: Added `_migrate_to_v1_2_in_tx` inside `SqliteCampaignRegistry.initialize()` under `BEGIN IMMEDIATE` with `_migration_hook` fault-injection support, preserving all existing rows and rolling back cleanly to the prior version on failure.
- **Verification**: `test_m2_p7_004_v1_1_migration_preserves_data_and_rolls_back_on_error`.
- **Remaining limitation**: Downgrade migrations are intentionally unsupported; external SQLite backups are recommended prior to upgrading production DBs.

## 5. `M2-P7-005` — Conservative Transient-Error Classification

- **Existing behavior**: `APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES` previously accepted `"MOCK_TRAINING_FAILURE"`, which was shared by deterministic `MockScenario.TRAINER_FAILURE`.
- **Reproduced defect**: Deterministic mock failures with `retryable=True` could look identical to synthetic transient failures by detail code.
- **Correction implemented**: Restricted `APPROVED_SYNTHETIC_TRANSIENT_DETAIL_CODES` in `agent/budget.py` to `frozenset({"MOCK_TRANSIENT_TRAINING_FAILURE"})` and added dedicated `MockScenario.TRANSIENT_TRAINING_FAILURE = "transient_training_failure"` across `agent/mock_contracts.py`, `agent/mocks/trainer.py`, and scripts. Reconciled existing retry tests to use `TRANSIENT_TRAINING_FAILURE` and explicitly test that `"MOCK_TRAINING_FAILURE"` is never retryable.
- **Verification**: `test_m2_p7_005_ambiguous_or_non_transient_errors_never_retryable` + reconciled retry tests in `tests/agent/`.
- **Remaining limitation**: Authoritative production transient failure codes depend on Member 1 (`ErrorCode` + runtime provenance agreement).

## 6. `M2-P7-006` — Campaign Timing Enforcement

- **Existing behavior**: Timing depended on in-memory `time.monotonic()` on `MockOptimizationDriver`, which reset if the process restarted. Also `check_campaign_timing` originally raised `ClockAnomalyError` inside `write_transaction()`, causing SQLite to roll back the `blocked_integrity = 1` flag!
- **Reproduced defect**: Raising `ClockAnomalyError` inside `with self.backend.write_transaction()` rolled back the persisted integrity block and audit event.
- **Correction implemented**: Persisted `optimization_deadline_utc` and `last_observed_utc` on `campaigns` (`schema 1.2.0`), implemented `CampaignRegistry.check_campaign_timing` enforcing monotonic persisted UTC bounds across restarts, and fixed the transaction commit order so `blocked_integrity = 1`, `orchestration_state = 'BLOCKED_INTEGRITY'`, and `INTEGRITY_INCIDENT_DETECTED` commit BEFORE `ClockAnomalyError` is raised.
- **Verification**: `test_m2_p7_006_persistent_deadline_and_clock_skew_detection`.
- **Remaining limitation**: Relies on host OS UTC clock synchronization (detects backwards jumps > 5s, cannot detect uniform NTP tampering outside the DB).
