# Phase 5 Persistent CLI Demonstration (`scripts/run_persistent_mock_agent.py`)

All commands below were executed against `C:\Projects\CKD-AGENT-LOOP\configs\agent_config.yaml` (`execution_mode: mock`) using an isolated temporary SQLite database (`campaigns.sqlite3`) outside the repository.

## 1. Initialize Persistent Campaign
```powershell
python -B -m scripts.run_persistent_mock_agent init --config configs/agent_config.yaml --db <tmp>/campaigns.sqlite3 --campaign demo-camp-01 --run-id run-s1
```
Output (exit `0`):
- `campaign_state: "ACTIVE"`, `config_sha256: "0a877a66b5832a8d134b08baa3c49403ede2d41ae1b77237459f803fd0cd4ae2"`, `execution_mode: "mock"`, `synthetic: true`.

## 2. Baseline Execution (`dummy_prior`, `attempt=1`)
```powershell
python -B -m scripts.run_persistent_mock_agent execute --config configs/agent_config.yaml --db <tmp>/campaigns.sqlite3 --campaign demo-camp-01 --experiment exp-base-01 --model dummy_prior --attempt 1 --run-id run-s1 --scenario pass
```
Result (exit `0`):
- `execution_status: "SYNTHETIC_EVALUATION_COMPLETED"`, `trainer_status: "SUCCESS"`, `mock_judge_verdict: "PASS"`, `objective_value: 0.5`, `baseline_used: 1`, `baseline_remaining: 0`, `total_reservations_used: 1`, `total_reservations_remaining: 14`.

## 3. Optimized Candidate Execution (`logistic_regression`, `attempt=1`)
```powershell
python -B -m scripts.run_persistent_mock_agent execute --config configs/agent_config.yaml --db <tmp>/campaigns.sqlite3 --campaign demo-camp-01 --experiment exp-lr-01 --model logistic_regression --attempt 1 --run-id run-s1 --scenario pass
```
Result (exit `0`):
- `execution_status: "SYNTHETIC_EVALUATION_COMPLETED"`, `objective_value: 1.0`, `optimized_used: 1`, `optimized_remaining: 11`, `total_reservations_used: 2`.

## 4. Scientifically Duplicate Proposal Rejected Across Distinct Experiment ID
```powershell
python -B -m scripts.run_persistent_mock_agent execute --config configs/agent_config.yaml --db <tmp>/campaigns.sqlite3 --campaign demo-camp-01 --experiment exp-lr-dup --model logistic_regression --attempt 1 --run-id run-s1 --scenario pass
```
Result (exit `0`, domain rejection without invoking Trainer or Judge):
- `execution_status: "DUPLICATE_REJECTED"`, `trainer_invocation_count: 0`, `judge_invocation_count: 0`, `duplicate_proposals: 1`, `duplicate_proposals_remaining: 19`, `total_reservations_used: 2`.

## 5. Retryable Trainer Failure (`attempt=1`) and Authorized Retry Across Session Restart (`run-s2`, `attempt=2`)
```powershell
python -B -m scripts.run_persistent_mock_agent execute --config configs/agent_config.yaml --db <tmp>/campaigns.sqlite3 --campaign demo-camp-01 --experiment exp-rf-01 --model random_forest --attempt 1 --run-id run-s1 --scenario trainer_failure
python -B -m scripts.run_persistent_mock_agent execute --config configs/agent_config.yaml --db <tmp>/campaigns.sqlite3 --campaign demo-camp-01 --experiment exp-rf-01 --model random_forest --attempt 2 --run-id run-s2 --scenario pass
```
Results:
- Attempt 1 (exit `0`): `execution_status: "TRAINER_FAILED"`, `trainer_status: "FAILED"`, `judge_invocation_count: 0`, persisted `retry_classification: "RETRY_ELIGIBLE_FAILURE"`, `error_code: "TRAINING_FAILED"`, `optimized_used: 2`, `total_reservations_used: 3`, `retries_used: 0`.
- Attempt 2 in `run-s2` (exit `0`): `execution_status: "SYNTHETIC_EVALUATION_COMPLETED"`, `trainer_status: "SUCCESS"`, `mock_judge_verdict: "PASS"`, `objective_value: 1.0`, `retries_used: 1`, `retries_remaining: 1`, `total_reservations_used: 4`, `total_reservations_remaining: 11`.

## 6. Durable Status & History Inspection
```powershell
python -B -m scripts.run_persistent_mock_agent status --db <tmp>/campaigns.sqlite3 --campaign demo-camp-01 --run-id run-s2
python -B -m scripts.run_persistent_mock_agent history --db <tmp>/campaigns.sqlite3 --campaign demo-camp-01
```
Observed summary:
- `status` (exit `0`): `recovery_assessment.safe_to_execute_new_work: true`, `unresolved_attempts: []`, `budget_snapshot.total_reservations_used: 4`, `completed_attempts: 4`, `duplicate_proposals: 1`.
- `history` (exit `0`): `3` logical experiments (`exp-base-01`, `exp-lr-01`, `exp-rf-01`, all terminal `SUCCEEDED`), `4` execution attempts, `1` duplicate proposal (`exp-lr-dup`), and `15` append-only events starting at `CAMPAIGN_CREATED`.

## 7. Operator Reconciliation Path
Explicit operator recovery (`reconcile --db <db> --campaign <id> --reservation <res_id> --reason "..." --confirm-inactive`) transitions unresolved `RESERVED`/`RUNNING`/`RECONCILIATION_REQUIRED` attempts to `INTERRUPTED` without silent auto-recovery across sessions and is also verified end-to-end in `tests/agent/test_phase5_integration.py::test_stage_h2_full_persistent_cli_lifecycle_restart_duplicate_retry_and_recovery`.
