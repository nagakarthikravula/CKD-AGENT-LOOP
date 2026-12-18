# Phase 9 Autonomous CLI Guide (`scripts/run_autonomous_agent.py`)

Mock-only bounded CLI entry point wrapping `AutonomousCampaignController`.

## Supported Subcommands

| Subcommand | Purpose | Key Flags |
| :--- | :--- | :--- |
| `init` | Create/open campaign session and initialize persistent Optuna study | `--config`, `--campaign`, `--registry-db`, `--study-db`, `--run-id`, `--scenario` |
| `step` | Execute one bounded autonomous step + feedback processing | `--config`, `--campaign`, `--registry-db`, `--study-db`, `--run-id`, `--scenario` |
| `run` | Execute bounded autonomous loop until closure, pause, recovery, or cap | Same + `--max-steps`, `--max-no-progress-streak` |
| `status` | Read-only structured `AutonomousCampaignSummary` | `--config`, `--campaign`, `--registry-db`, `--study-db` |
| `history` | Dump logical experiments, attempts, feedback decisions, and closure record | `--config`, `--campaign`, `--registry-db`, `--study-db` |
| `pause` | Pause campaign cleanly between steps | Same + `--reason` |
| `resume` | Resume a paused campaign cleanly | Same + `--run-id` |
| `stop` | Permanently close optimization and persist `OptimizationClosureRecord` | Same + `--reason` |
| `reconcile` | Reconcile unresolved attempts and pending Optuna tells | Same + `--reason`, `--confirm-inactive` |
| `export-development-evidence` | Verify closure integrity and emit `DevelopmentHandoverPackage` JSON | Same + `--output` |

## Exit Code Contract

- `0`: Success (`INITIALIZED`, `OPTIMIZING`, `OPTIMIZATION_CLOSED`, `DEVELOPMENT_EVIDENCE_READY`, clean status/pause/resume/stop/reconcile/export)
- `1`: Configuration, validation, `ProductionModeUnsupportedError`, or operational error
- `2`: Blocked waiting for operator action (`PAUSED`, `RECONCILIATION_REQUIRED`, `ControllerOwnershipError` lease contention, missing `--confirm-inactive`)
- `3`: Integrity incident, backwards clock skew, config/protocol mismatch, or `BLOCKED_INTEGRITY` state

> **Operational Hygiene**: Always pass `--registry-db` and `--study-db` in external temporary or runtime directories during tests and demos so repository trees remain clean.
