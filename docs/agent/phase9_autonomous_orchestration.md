# Phase 9 Bounded Autonomous Orchestration Architecture

Module package: `agent/orchestration/` (`models.py`, `lifecycle.py`, `handover.py`, `controller.py`, `__init__.py`).

## `AutonomousCampaignController` Responsibilities

1. **Fail-Closed Execution Mode**: Calls `ensure_execution_mode_supported` at initialization; `ExecutionMode.PRODUCTION` always raises `ProductionModeUnsupportedError` with zero mock fallback.
2. **Single-Campaign Exclusive Ownership**: Acquires and verifies durable SQLite leases (`controller_leases`, `fencing_token`) before `ensure_study_initialized`, `run_step`, `run_campaign`, and `reconcile_campaign`, releasing in `finally`.
3. **Bounded Step Loop**:
   - Checks `blocked_integrity`, persisted UTC deadline & clock skew (`check_campaign_timing`), `optimization_closed`, `paused`, and `assess_recovery`.
   - Delegates single-step proposal + training (with `skip_mock_judge=True`) to `MockOptimizationDriver` under active lease fencing.
   - Routes every `OptimizationStepResult` and registry signal through `FeedbackProcessor`.
   - Enforces hard `max_steps` cap (1..100), campaign budget/failure caps (`1` baseline, `12` optimized, `2` retries, `15` reservations, `3` consecutive failures, `20` duplicates), and `max_no_progress_streak` loop guard.
4. **Operator Controls**:
   - `request_pause` / `resume_campaign`: safe pause between steps; resumes across restarts unless closed or integrity-blocked.
   - `request_permanent_stop`: permanently closes optimization, terminalizes pending retries, and writes `OptimizationClosureRecord`.
   - `reconcile_campaign`: requires `confirm_prior_executor_inactive=True` when unresolved reservations exist, reconciles SQLite attempts & pending Optuna tells cleanly.
5. **Verified Development Handover (`build_verified_development_handover`)**:
   - Requires `optimization_closed=True`, persisted `OptimizationClosureRecord`, `blocked_integrity=False`, zero unresolved attempts, zero `RETRY_PENDING` experiments, zero `TELL_PENDING` / `RECONCILIATION_REQUIRED` bindings, and `BASELINE` `SUCCEEDED` with valid artifact/provenance hashes.
   - Computes canonical `handover_digest` (SHA-256) and emits Agent-local `DevelopmentHandoverPackage`.
