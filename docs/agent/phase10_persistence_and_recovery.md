# Phase 10 Persistence Schema (v1.4.0) and Crash Recovery

- **Registry schema version**: `REGISTRY_SCHEMA_VERSION = "1.4.0"`
- **Supported migration sources**: `"1.0.0"`, `"1.1.0"`, `"1.2.0"`, `"1.3.0"` -> `"1.4.0"` (raises `PersistenceError` on unsupported versions such as `"2.0.0"`)
- **Migration implementation**: `agent/storage/sqlite_registry.py` (`_migrate_to_v1_4_in_tx`)

## 1. Phase 10 SQLite Tables

### `expected_evaluation_plans`
- `plan_id TEXT PRIMARY KEY`
- `campaign_id TEXT NOT NULL UNIQUE REFERENCES campaigns(campaign_id)`
- Binds handover/closure/dataset/split/policy/membership versions, `baseline_experiment_id`, `expected_experiment_ids_json`, `plan_digest`, and canonical `record_json` prior to accepting any synthetic validation feedback.
- Historical pre-`v1.4.0` Phase 10 records migrated from `1.3.0` retain existing rows untouched without fabricating plan provenance and fail closed if certification is attempted.

### `selection_evidence_sets`
- `campaign_id TEXT PRIMARY KEY` (`REFERENCES campaigns(campaign_id)`)
- `evidence_set_id TEXT NOT NULL UNIQUE`
- `handover_package_id`, `handover_digest`, `closure_id`, `expected_experiment_ids_json`, `is_closed`, `closed_at_utc`, `record_json`, timestamps
- Enforces single explicit evidence set per campaign and prevents altering candidate membership after definition.

### `synthetic_validation_feedback`
- `validation_eval_id TEXT PRIMARY KEY`
- `campaign_id`, `experiment_id`, `attempt`, `artifact_id`, `artifact_sha256`, `provenance_sha256`, `handover_digest`, `feedback_evidence_digest`, `evaluation_status`, `verdict`, `eligible_indication`, `record_json`, `created_at_utc`
- Unique constraint: `UNIQUE (campaign_id, experiment_id, attempt, handover_digest)`
- Dual uniqueness rejects both same-eval conflicts and duplicate-candidate conflicting verdicts while preserving idempotent identical replays.

### `selection_decisions`
- `selection_id TEXT PRIMARY KEY`
- `UNIQUE (campaign_id, evidence_set_id, handover_digest, selection_policy_version)`
- Stores deterministic terminal decisions (`NO_ELIGIBLE_CHAMPION`, `CHAMPION_SELECTED`, `CHAMPION_ALREADY_FROZEN`). Pending or blocked states are computed fail-closed and never committed as finalized selections.

### `frozen_champions`
- `freeze_id TEXT PRIMARY KEY`
- `campaign_id TEXT NOT NULL UNIQUE`
- Enforces at most one immutable champion freeze per campaign at the SQLite constraint level.

## 2. Transactional Migration & Rollback

`_migrate_to_v1_3_in_tx(conn, ...)` executes inside `write_transaction()` (`BEGIN IMMEDIATE`):

- Upgrades `1.0.0` -> `1.1.0` -> `1.2.0` -> `1.3.0` sequentially inside the same transaction.
- Creates all Phase 10 tables via `CREATE TABLE IF NOT EXISTS` and updates `registry_metadata.schema_version = '1.3.0'`.
- Preserves all pre-existing `campaigns`, `logical_experiments`, `execution_attempts`, `campaign_events`, `feedback_decisions`, `optimization_closures`, `optuna_study_meta`, and `optuna_trial_bindings` rows.
- Any injected exception (`_migration_hook`) rolls back the transaction cleanly, leaving `schema_version` unchanged.

## 3. Crash-Window Recovery Matrix

| Crash Point (Before Commit) | Durable DB State After Restart | Safe Next Action |
|---|---|---|
| Before feedback ingestion commit | No feedback row stored | Re-submit `ingest_synthetic_feedback`; idempotent |
| Conflicting feedback detection | `campaigns.blocked_integrity = 1` + `SELECTION_FEEDBACK_CONFLICT_BLOCK` event committed cleanly before raising | Operator remediation required; never auto-repaired |
| Before evidence set closure commit | Evidence set absent or `is_closed = 0`; selection stays `PENDING_REQUIRED_EVIDENCE` | Re-run `close_synthetic_evidence_set` |
| Before selection decision commit | Evidence set closed, zero decision row | Re-run `select_champion`; deterministic re-derivation |
| Before freeze commit | Decision persisted, zero `frozen_champions` row | Re-run `freeze_champion`; atomic single insert |
| After freeze commit | `frozen_champions` row exists | `freeze_champion` returns `(prior, False)` idempotently; `verify_freeze` succeeds |
