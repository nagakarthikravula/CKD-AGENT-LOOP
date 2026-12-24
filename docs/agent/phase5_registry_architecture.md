# Phase 5 Persistent Campaign Registry Architecture

## 1. Scope & Mock-Only Safeguards

Phase 5 adds durable local persistence, transactional execution reservations, persistent campaign budgets, deterministic scientific duplicate detection, conservative retry eligibility, and crash recovery integration to the CKD Agent Loop.

- **Mock-only execution**: All executions in Phase 5 use `MockTrainer` and `MockJudge` bound to `SyntheticRuntimeFacts` (`agent/mock_contracts.py`).
- **Fail-closed production isolation**: `ExecutionMode.PRODUCTION` and `restricted_final_evaluation_enabled=True` fail closed via `ensure_execution_mode_supported()` before opening or mutating database state.
- **Persistence backend**: Uses Python's built-in `sqlite3` module (`agent/storage/sqlite_registry.py`); default runtime location is `artifacts/agent_state/campaigns.sqlite3` (git-ignored under `artifacts/`).
- **Out of scope (Phases 6–16)**: Optuna sampling, feedback-driven experiment proposal generation, champion selection/freezing, production `TrainerPort` / `JudgePort` adapters, MLflow logging, and restricted final evaluation.

## 2. Package Architecture & Separation of Concerns

| Module | Responsibility |
| --- | --- |
| `agent/registry_models.py` | Strict Pydantic v2 models and enums (`CampaignState`, `SessionStatus`, `ExperimentCategory`, `AttemptState`, `ALLOWED_ATTEMPT_TRANSITIONS`, `TERMINAL_ATTEMPT_STATES`, `UNRESOLVED_ATTEMPT_STATES`, `LogicalExperimentState`, `RetryClassification`, `BudgetPolicy`, `BudgetSnapshot`, `ExecutionReservation`, `ReservationDecision`, `CampaignRecord`, `SessionRecord`, `LogicalExperimentRecord`, `ExecutionAttemptRecord`, `RegistryEventRecord`, `DuplicateProposalRecord`, `RecoveryAssessment`, `PersistentExecutionResult`), plus `compute_immutable_campaign_policy_sha256`. |
| `agent/signatures.py` | `canonicalize_active_hyperparameters()` and `compute_experiment_signature()` for deterministic 64-hex SHA-256 scientific deduplication independent of `campaign_id`, `run_id`, `experiment_id`, `attempt`, and timestamps. |
| `agent/budget.py` | `RETRY_ELIGIBLE_ERROR_CODES`, `classify_prior_attempt_for_retry()`, `compute_consecutive_failed_streak()`, and `derive_budget_snapshot()` derived strictly from persisted SQLite records. |
| `agent/recovery.py` | `assess_recovery_state()` implementing conservative unresolved-attempt detection without assuming a differing `run_id` implies a dead worker. |
| `agent/storage/sqlite_registry.py` | `SqliteCampaignRegistry`: low-level SQLite lifecycle, `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout`, `PRAGMA journal_mode = WAL`, `BEGIN IMMEDIATE` write transactions, sequential DDL initialization (avoiding `executescript()` implicit commits), strict schema version verification, and fail-closed JSON deserialization. |
| `agent/registry.py` | `CampaignRegistry`: domain orchestration over `SqliteCampaignRegistry` for campaign initialization/resumption, lowercase & `casefold()` identity checks, atomic slot reservation, duplicate accounting, claim-once running transitions, outcome recording, uncertain failure escalation, and operator reconciliation. |
| `agent/persistent_controller.py` | `PersistentAgentController`: reserves before Trainer invocation, releases DB locks during `AgentController.run_single_candidate()`, commits outcomes, and transitions post-execution write errors to `RECONCILIATION_REQUIRED`. |
| `scripts/run_persistent_mock_agent.py` | CLI supporting `init`, `execute`, `status`, `history`, and `reconcile` against a local SQLite database. |

## 3. Locking & Transaction Discipline

1. **Pre-execution reservation (`BEGIN IMMEDIATE`)**: `CampaignRegistry.reserve_execution()` validates the campaign config/protocol/session, duplicate signature, lowercase/casefold uniqueness, retry eligibility, consecutive failures, active reservation absence, and budget ceilings atomically, committing `RESERVED` (and if applicable `logical_experiments`) before returning an `ExecutionReservation`.
2. **Claim transition (`BEGIN IMMEDIATE`)**: `CampaignRegistry.claim_and_mark_running()` claims `RESERVED -> RUNNING` once (`confirmed_invoked = 1`), preventing double execution under concurrent claims.
3. **Unlocked external execution**: Neither SQLite write transactions nor file locks are held across `AgentController.run_single_candidate()` (`TrainerPort` / `MockJudgePort`).
4. **Post-execution outcome commit (`BEGIN IMMEDIATE`)**: `CampaignRegistry.record_execution_outcome()` updates the attempt to `COMPLETED` or `FAILED`, updates the logical experiment state/streak, evaluates post-execution stop policies (`STOPPED_BUDGET`, `STOPPED_CONSECUTIVE_FAILURES`), and appends an audit event.
5. **Uncertain persistence failure handling**: If post-call `record_execution_outcome()` raises `PersistenceError`, `PersistentAgentController` invokes `mark_uncertain_persistence_failure()` to record `RECONCILIATION_REQUIRED` and `BLOCKED_RECONCILIATION` rather than silently dropping state or double-running.

## 4. Local Filesystem Assumptions

- SQLite WAL mode (`PRAGMA journal_mode = WAL`) requires local POSIX/Windows filesystem locking semantics and is **not** assumed safe on arbitrary network filesystems (e.g., SMB/NFS mounts without coherent shared-memory/byte-range locking).
- Databases on corrupted headers, missing required tables (`_REQUIRED_TABLES`), unsupported `schema_metadata.schema_version` (`!= "1.0.0"`), or malformed stored JSON fail closed via `PersistenceError` and are **never** silently deleted or reset.
