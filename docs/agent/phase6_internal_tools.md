# Phase 6 Internal Python Tool Layer (`agent/tools.py`)

`AgentInternalTools` provides narrow, typed internal Python methods over `CampaignRegistry`, `ExperimentPlanner`, `agent.search_space`, `agent.signatures`, and `PersistentAgentController`:

| Method | Purpose |
| --- | --- |
| `get_campaign_status(campaign_id, *, run_id=None)` | Return campaign record, `BudgetSnapshot`, and `RecoveryAssessment` JSON dict |
| `get_budget_snapshot(campaign_id)` | Return typed `BudgetSnapshot` derived from SQLite |
| `get_experiment_history(campaign_id)` | Return logical experiments, execution attempts, duplicate proposals, and events |
| `get_active_search_space()` | Return authoritative V4 search space metadata and excluded runtime/fixed keys |
| `build_experiment_request(proposal, *, parent_mlflow_run_id=None)` | Convert validated `ExperimentProposal` to canonical `ExperimentRequest` |
| `validate_experiment_proposal(target)` | Validate `ExperimentProposal` or `ExperimentRequest` and return signature |
| `compute_experiment_signature(request)` | Return deterministic SHA-256 scientific signature |
| `inspect_recovery_state(campaign_id, *, current_run_id=None)` | Return conservative `RecoveryAssessment` |
| `execute_reserved_candidate(request)` | Execute strictly via `PersistentAgentController.execute` (mock-only, atomic reservation) |

Security & scope restrictions: exposes no arbitrary SQL execution, no arbitrary filesystem reads/writes, no `eval`/`exec`, no restricted final evaluation data, no production Judge internals, and no policy overrides.
