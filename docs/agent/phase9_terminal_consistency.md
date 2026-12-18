# Phase 9 Terminal Consistency Specification (`M2-P9-002`)

Enforced in `agent/orchestration/handover.py` (`evaluate_handover_readiness`, `build_verified_development_handover`, `_inspect_handover_consistency`).

## Terminal State Matrix

| Store / Entity | Allowed Terminal States | Rejected Non-Terminal / Invalid States |
| :--- | :--- | :--- |
| `campaigns` | `optimization_closed = 1`, `blocked_integrity = 0` | `optimization_closed = 0`, `blocked_integrity = 1` |
| `logical_experiments` | `TERMINAL_EXPERIMENT_STATES = {SUCCEEDED, FAILED}` (`BASELINE` must be `SUCCEEDED`) | `PENDING`, `ACTIVE`, `RETRY_PENDING`, `RECONCILIATION_REQUIRED`; duplicate `casefold` IDs or `experiment_signature`s |
| `execution_attempts` | `TERMINAL_ATTEMPT_STATES = {COMPLETED, FAILED, INTERRUPTED}` | `RESERVED`, `RUNNING`, `RECONCILIATION_REQUIRED`; non-`SUCCESS` attempt carrying non-null `objective_value` |
| `optuna_trial_bindings` | `TERMINAL_BINDING_STATES = {TOLD, DUPLICATE_REJECTED, INVALID_PROPOSAL, FAILED}` | `ASKED`, `PROPOSAL_VALIDATED`, `BOUND`, `EXECUTION_RESERVED`, `EXECUTION_COMPLETED`, `RETRY_PENDING`, `TELL_PENDING`, `RECONCILIATION_REQUIRED` |
| `optuna.Study` trials | Bound trials: `COMPLETE` (matches `TOLD COMPLETE` + `objective_value`), `FAIL` (matches `TOLD FAIL` / `DUPLICATE_REJECTED` / `INVALID_PROPOSAL` / `FAILED`) | Bound `RUNNING`, `WAITING`, `PRUNED`; any unexplained `COMPLETE`/`FAIL`/`RUNNING`/`PRUNED` trial without a binding |

## Early Closure Handling of Queued Startup Trials

When an operator authorizes early closure (e.g. `stop` before all startup coverage trials execute), Optuna trials in `TrialState.WAITING` that carry `startup_coverage=True`, carry an expected `startup_key` (`startup:v1:<model_type>`), and have zero `optuna_trial_bindings` entries are explicitly recorded in `DevelopmentHandoverPackage.unused_waiting_startup_trials` as non-executable queued records rather than misclassified as executed candidates. Any non-startup `WAITING` trial or unexplained `RUNNING` trial fails readiness immediately.
