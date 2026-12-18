# Phase 9 Autonomous Lifecycle State Machine

Implemented in `agent/orchestration/models.py` and `agent/orchestration/lifecycle.py`.

## 11 Lifecycle States (`AutonomousLifecycleState`)

| State | Meaning | Terminal / Irreversible? |
| :--- | :--- | :--- |
| `CREATED` | Campaign record persisted in SQLite, Optuna study not yet initialized | No |
| `INITIALIZED` | Registry and Optuna startup coverage initialized | No |
| `RUNNING_BASELINE` | `dummy_prior` baseline currently active | No |
| `OPTIMIZING` | Baseline succeeded and campaign actively running bounded Optuna proposals | No |
| `RETRY_PENDING` | Attempt 1 approved transient failure awaiting authorized Attempt 2 | No |
| `RECONCILIATION_REQUIRED` | Unresolved attempt, tracking failure, or pending Optuna tell blocks new work | No (until reconciled) |
| `PAUSED` | Operator or no-progress guard paused execution between steps | No (until resumed or stopped) |
| `OPTIMIZATION_CLOSED` | Optimization permanently closed; `OptimizationClosureRecord` persisted | **Yes** (monotonic) |
| `DEVELOPMENT_EVIDENCE_READY` | Verified `DevelopmentHandoverPackage` built after clean closure | **Yes** |
| `BLOCKED_INTEGRITY` | Security, contract tampering, clock skew, or unauthorized feedback block | **Yes** |
| `FAILED_INIT` | Initialization failed prior to campaign readiness | Yes (unless operator intervention) |

## Non-Reopenable Transition Guarantee

`ALLOWED_AUTONOMOUS_TRANSITIONS` prohibits transitions from `OPTIMIZATION_CLOSED` or `DEVELOPMENT_EVIDENCE_READY` back to `INITIALIZED`, `RUNNING_BASELINE`, `OPTIMIZING`, `RETRY_PENDING`, or `PAUSED`. Once permanently closed, optimization cannot resume.
