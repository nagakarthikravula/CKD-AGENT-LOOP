# Phase 5 SQLite Database Schema Specification

Schema version: `1.0.0` (`REGISTRY_SCHEMA_VERSION`, `migration_mode = "initial_v1_no_auto_migration"`).
Initialized sequentially inside `BEGIN IMMEDIATE` without `executescript()`, with `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = <busy_timeout_ms>`, and `PRAGMA journal_mode = WAL`.

## 1. Tables & Constraints

### `schema_metadata`
- `key TEXT PRIMARY KEY`
- `value TEXT NOT NULL`
- Seeded keys: `schema_version` (`"1.0.0"`), `created_at_utc`, `migration_mode`.

### `campaigns`
- `campaign_id TEXT PRIMARY KEY`
- `campaign_id_casefold TEXT NOT NULL UNIQUE`
- `execution_mode TEXT NOT NULL`
- `config_snapshot_json TEXT NOT NULL`
- `config_sha256 TEXT NOT NULL` (canonical SHA-256 from `compute_immutable_campaign_policy_sha256`)
- `dataset_version TEXT NOT NULL`
- `dataset_fingerprint TEXT NOT NULL`
- `split_manifest_id TEXT NOT NULL`
- `evaluation_protocol_version TEXT NOT NULL`
- `training_protocol_version TEXT NOT NULL`
- `campaign_state TEXT NOT NULL` (`ACTIVE`, `STOPPED_BUDGET`, `STOPPED_CONSECUTIVE_FAILURES`, `STOPPED_DUPLICATES`, `BLOCKED_RECONCILIATION`)
- `stop_reason TEXT`
- `created_at_utc TEXT NOT NULL`
- `updated_at_utc TEXT NOT NULL`

### `sessions`
- `run_id TEXT PRIMARY KEY`
- `campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id)`
- `session_status TEXT NOT NULL` (`ACTIVE`, `CLOSED`)
- `started_at_utc TEXT NOT NULL`
- `ended_at_utc TEXT`

### `logical_experiments`
- `id INTEGER PRIMARY KEY AUTOINCREMENT`
- `campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id)`
- `experiment_id TEXT NOT NULL`
- `experiment_id_casefold TEXT NOT NULL`
- `model_type TEXT NOT NULL`
- `requested_hyperparameters_json TEXT NOT NULL`
- `experiment_signature TEXT NOT NULL`
- `category TEXT NOT NULL CHECK(category IN ('BASELINE', 'OPTIMIZED'))`
- `logical_state TEXT NOT NULL` (`PENDING`, `ACTIVE`, `RETRY_PENDING`, `SUCCEEDED`, `FAILED`, `RECONCILIATION_REQUIRED`)
- `creation_order INTEGER NOT NULL`
- `terminal_order INTEGER`
- `created_at_utc TEXT NOT NULL`
- `updated_at_utc TEXT NOT NULL`
- Uniqueness constraints:
  - `UNIQUE(campaign_id, experiment_id)`
  - `UNIQUE(campaign_id, experiment_id_casefold)`
  - `UNIQUE(campaign_id, experiment_signature)`

### `execution_attempts`
- `id INTEGER PRIMARY KEY AUTOINCREMENT`
- `reservation_id TEXT NOT NULL UNIQUE`
- `campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id)`
- `experiment_id TEXT NOT NULL`
- `attempt INTEGER NOT NULL CHECK(attempt >= 1)`
- `run_id TEXT NOT NULL REFERENCES sessions(run_id)`
- `attempt_state TEXT NOT NULL` (`RESERVED`, `RUNNING`, `COMPLETED`, `FAILED`, `INTERRUPTED`, `RECONCILIATION_REQUIRED`)
- `reserved_at_utc TEXT NOT NULL`
- `started_at_utc TEXT`
- `completed_at_utc TEXT`
- `confirmed_invoked INTEGER NOT NULL DEFAULT 0 CHECK(confirmed_invoked IN (0, 1))`
- `request_json TEXT NOT NULL`
- `outcome_json TEXT`
- `objective_value REAL`
- `trainer_status TEXT`
- `mock_judge_verdict TEXT`
- `error_details_json TEXT`
- `retry_classification TEXT NOT NULL`
- `artifact_id TEXT`
- `artifact_uri TEXT`
- `provenance_sha256 TEXT`
- `reconciliation_reason TEXT`
- Uniqueness & Foreign Keys:
  - `UNIQUE(campaign_id, experiment_id, attempt)`
  - `FOREIGN KEY(campaign_id, experiment_id) REFERENCES logical_experiments(campaign_id, experiment_id)`
- Partial unique index enforcing sequential single-slot execution per campaign:
  - `CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_attempt_per_campaign ON execution_attempts(campaign_id) WHERE attempt_state IN ('RESERVED', 'RUNNING', 'RECONCILIATION_REQUIRED');`

### `events`
- `event_seq INTEGER PRIMARY KEY AUTOINCREMENT`
- `campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id)`
- `experiment_id TEXT`
- `attempt INTEGER`
- `event_type TEXT NOT NULL`
- `payload_json TEXT NOT NULL`
- `created_at_utc TEXT NOT NULL`
- Note: Application interface provides append-only semantics (`append_event`). This local SQLite ledger does not claim cryptographic tamper-proofing.

### `duplicate_proposals`
- `id INTEGER PRIMARY KEY AUTOINCREMENT`
- `campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id)`
- `experiment_id TEXT NOT NULL`
- `attempt INTEGER NOT NULL CHECK(attempt >= 1)`
- `run_id TEXT NOT NULL REFERENCES sessions(run_id)`
- `proposal_signature TEXT NOT NULL`
- `detected_at_utc TEXT NOT NULL`
