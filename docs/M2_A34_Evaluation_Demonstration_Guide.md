# M2-A34 Evaluation Demonstration Guide *(Synthetic Mock-Only)*

> **CRITICAL LABEL:** `SYNTHETIC_MOCK_DEMONSTRATION_NOT_CLINICAL_OR_PRODUCTION`. Zero patient data, zero genuine predictive training, zero real Judge evaluation, zero clinical approval.

**Authorized Disposition (Section 52):** `M2_A34_PREPARATION_COMPLETE_WITH_RECORDED_QUALIFICATIONS`  
**Governing Authorization:** `M3-M2-M2-A34-EXECUTION-01` (all existing V1 deliverables, immutable V6 archives, original R2 evidence, Package B, V4 contracts, `test_tracking_foundation.py`, and protected Git repo remain preserved byte-for-byte).

---

## 1. Exact Working Demonstration Command (PowerShell)

```powershell
$py = '<VENV_PYTHON>'
$root = '<M2_A34_WORKSPACE>\live_eval_demo_' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
& $py -B '<M2_A34_WORKSPACE>\demo\run_m2_a34_eval_demo.py' --approved-root $root
```

*(Must exit `0`. Each run automatically generates a fresh lowercase unique `campaign_id`, `run_id`, synthetic namespace, and disposable directory under `$root`; refuses existing destinations and non-synthetic paths.)*

## 2. Exact Verified Output (`eval_ready_demo_20261224T065605Z.txt`, `RC=0`, `37.46s`)

- `classification`: `"SYNTHETIC_MOCK_DEMONSTRATION_NOT_CLINICAL_OR_PRODUCTION"` (`synthetic_only: true`)
- `steps_executed`: `13` | `final_lifecycle_state`: `"OPTIMIZATION_CLOSED"` | `closure_recorded`: `true`
- `observation_error_count`: `0`
- `campaign_parent_run_count`: `1` | `attempt_child_run_count`: `13` | `all_children_linked_to_parent`: `true` | `audit_entry_count`: `15`
- `handover_package_id`: `"handover-cls-a93f7f751cb5480d"`
- `plan_id`: `"plan-e0f8fc69b503e689"` | `evidence_set_closed`: `true`
- `selection_outcome`: `"CHAMPION_SELECTED"` | `selected_experiment_id`: `"exp-opt-lr-t0000"`
- `freeze_id`: `"freeze-57e0f9ad92efdaaa"` (`freeze_created_first_call: true`, `freeze_reused_second_call: true`, `freeze_synthetic_flag: true`, `freeze_production_approved: false`)
- `mock_authorization_id`: `"fauth-e5be1da06ef5f9a1"`
- `mock_final_outcome`: `"MOCK_FINAL_APPROVED"` | `mock_approved_ref_present`: `true` | `mock_evaluator_invocation_count`: `1` | `first_call_created_eval`: `true` | `second_call_replayed`: `true` | `repeated_public_result_identical`: `true`

## 3. Focused Verification Command & Actual Result

```powershell
$py = '<VENV_PYTHON>'
$ws = '<M2_A34_WORKSPACE>'
& $py -B -m pytest -v --basetemp="$ws\tmp_eval_check" "$ws\integration_tests\test_m2_a34_eval_ready.py"
```

- **Final run (`eval_ready_pytest_20261224T065605Z.txt`):** `RC=0` — **`4 passed, 2 warnings in 65.07s`** (wall `69.85s`)
  - `test_wp01_sql_fix_observation_failure_isolation_and_no_dup_dispatch`: `PASSED`
  - `test_wp02_trusted_root_fresh_workspace_competing_process_and_stale_lock`: `PASSED` (includes real competing subprocess exclusion)
  - `test_wp03_cold_cache_lost_response_pagination_conflict_and_privacy`: `PASSED` (after fixing real MLflow 2.22.5 `bytes` `next_page_token` decode bug!)
  - `test_wp05_real_selection_freeze_approval_reject_missing_auth_and_replay`: `PASSED` (real `SelectionService` → immutable freeze → missing auth reject → `PASS` & `FAIL` → idempotent replay)
- **Preserved earlier failed logs (not overwritten):**
  - `evidence_v2/eval_ready_pytest_20261224T065317Z.txt` (`RC=1` — caught uppercase UTC `campaign_id`, multiline `try:` syntax in test subprocess string, and strict DTO validation in `compute_create_payload_sha256`)
  - `evidence_v2/eval_ready_demo_20261224T065317Z.txt` (`RC=1` — caught uppercase UTC `campaign_id`)
  - `evidence_v2/eval_ready_pytest_20261224T065415Z.txt` (`RC=1` — caught real MLflow 2.22.5 `bytes` `next_page_token` Pydantic `ValidationError` in `mlflow_adapter.py:L218` + `created1` return contract)
  - `evidence_v2/eval_ready_demo_20261224T065415Z.txt` (`RC=1` — caught `handover.package_id` attribute name)

## 4. Architecture & Implemented Overlay Features

```
Trusted Synthetic Root -> Fresh Unique Workspace -> Atomic O_EXCL Lock (Single-Process)
  -> AutonomousCampaignController (Optuna + SQLite Registry + Controller Lease)
       -> PostCommitLifecycleObserver (Durable SQLite Audit)
            -> LocalSyntheticMLflowAdapter (Isolated SQLite MLflow 2.22.5, 1 parent + N children)
  -> DevelopmentHandoverPackage
       -> SelectionService (Plan -> MockSelectionJudge Feedback -> Close -> Select -> Immutable Freeze)
            -> MockIndependentOperator Authorization
                 -> FinalApprovalService -> MockFinalEvaluator (PASS/FAIL) -> Idempotent Public Result
```

**Real engineering bugs fixed in the M2-A34 overlay (vs immutable V6):**
1. **`agent/orchestration/controller.py::_emit_attempt_observations()`:** fixed nonexistent `attempts` table SQL to query real `execution_attempts JOIN logical_experiments`, removed silent `except Exception: pass`, records errors explicitly in `self.observation_errors`.
2. **`agent/tracking/mlflow_adapter.py::search_runs_by_op_id()`:** decoded MLflow 2.22.5 `bytes` `runs.token` to UTF-8 `str` before constructing `LookupPage` (eliminates real cold-cache pagination crash).
3. **`synthetic_fixtures/synthetic_isolation.py`:** trusted root validation, symlink/reparse rejection, forbidden protected path rejection, fresh lowercase unique workspace/ID generation (`exist_ok=False`), strict local SQLite tracking URI check, atomic `O_CREAT | O_EXCL` lock with zero auto-takeover.
4. **Sanitized config template:** `config/synthetic_m2_a34_config.example.yaml` (no secrets, no personal paths, no production fallback).

## 5. Honest Inventory & Known Limitations

- **Completed & focused verified (`RC=0`):** `WP01`, `WP02`, `WP03` (synthetic scope), `WP05` (real mock selection/freeze/approval/public-result), `WP07` synthetic doubles (V1), `WP09` sanitized config, `WP10` live real-lifecycle demo.
- **Static assessment complete (no historical test modified):** `WP06` (`tests/agent/test_tracking_foundation.py` `9` vs `13` modules AST audit in `evidence_v2/WP06_Tracking_Module_AST_Audit.csv` & `WP06_Foundation_Applicability_Assessment.md`; awaits M3 approval).
- **Blocked pending authority/spec/source:** `WP04` (`open_campaign_session` vs legacy `1.5.0` checksum — strict checksum retained), `DEC-14` (`OPEN`), `DEC-15` (`OPEN`), `Shared V5` (`NOT_COLLECTIVELY_APPROVED`), controlled R2 release (`WITHHELD` — Track A submitted for M3 review), `M1-A28` (`INACTIVE`), live M1 Trainer / M3 Judge adapters, and `GOV-PRED` (`47/60` vs `106/106` historical scope discrepancy — `0` additional predictive attempts).
- **Proposed deferred (single-process demo only):** general multi-process concurrency hardening (mitigated by `O_EXCL` lock for demo), historical `task-4886` overwritten failure log.
- **Known limitation:** This is strictly a synthetic local mock demonstration; production/clinical readiness is **not** established.
- **Governance preserved:** Gate A `CLOSED` | Gate B `OPEN` | `DEC-14`/`DEC-15` `OPEN` | V6 unchanged | V7 `SUSPENDED` | Predictive attempts executed: `0`.
