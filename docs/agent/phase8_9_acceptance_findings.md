# Phase 8–9 Acceptance Findings & Disposition (`M2-P9-001` through `M2-P9-004`)

## 1. `M2-P9-001` — Complete Fresh-Extraction Verification
- **Original concern**: Previous verification extracted `M2_Agent_Phase8_9_V1.zip` cleanly but ran only 619 `tests/shared/` + 12 selected Agent tests (`631/767`), leaving 136 Agent tests unexecuted from extracted source.
- **Classification**: Verification-only gap (acceptance blocker).
- **Actual behavior**: Extracting unchanged `M2_Agent_Phase8_9_V1.zip` (`465,546` bytes, SHA-256 `fabef835a4e1cbd58500b2295498ecb8c0ce04c68bdc079abe40f228d409d4f5`), verifying all `184/184` manifest entries, confirming `shared` and `agent` imports resolve inside the isolated extraction directory, and running the full repository suite (`pytest -p no:cacheprovider tests -q`) produced **767 passed, 0 failed, 0 skipped in 292.51s (exit code 0)**.
- **Remediation**: Re-verified complete extracted V1 baseline (`767/767`) AND performed full extracted V2 regression (`808/808`) on the final `M2_Agent_Phase8_9_V2.zip`.

## 2. `M2-P9-002` — Complete Handover Readiness Verification
- **Original concern**: `evaluate_handover_readiness` in `agent/orchestration/handover.py` checked only `TELL_PENDING`, `RECONCILIATION_REQUIRED` bindings, `RETRY_PENDING` experiments, and unresolved execution attempts, omitting non-terminal `ASKED`/`PROPOSAL_VALIDATED`/`BOUND`/`EXECUTION_RESERVED`/`EXECUTION_COMPLETED` bindings and cross-store `optuna.Study` agreement checks.
- **Classification**: **Confirmed defect**.
- **Correction**: Replaced partial check with `_inspect_handover_consistency` in `agent/orchestration/handover.py`, enforcing terminal states across all `LogicalExperimentRecord`, `ExecutionAttemptRecord`, `OptunaTrialBindingRecord`, and `optuna.Study` trial states (`TrialState.COMPLETE` vs `FAIL`), rejecting unexplained/unsynchronized Optuna trials, explicitly accounting for unused `WAITING` startup coverage trials on authorized early closure, and checking attempt/binding/closure objective & identity consistency.
- **Verification**: `tests/agent/test_m2_p9_002_terminal_handover.py`.
- **Remaining limitation**: Does not train or re-run ML models; cross-store Optuna study verification requires `study_manager` (always supplied by `AutonomousCampaignController` and CLI).

## 3. `M2-P9-003` — Concurrent Conflicting Feedback Integrity
- **Original concern**: `FeedbackProcessor.process` committed `blocked_integrity=1` on conflict in its initial lookup path, whereas its second concurrent lookup inside `write_transaction()` raised `PersistenceError`, rolling back SQLite without persisting the integrity block.
- **Classification**: **Confirmed defect**.
- **Correction**: Extracted shared `_build_conflict_decision` and `_record_conflict_block_in_tx` in `agent/feedback/processor.py`. Both the initial lookup path and the concurrent transactional recheck commit `campaigns.blocked_integrity = 1`, `orchestration_state = 'BLOCKED_INTEGRITY'`, and `FEEDBACK_CONFLICT_INTEGRITY_BLOCK` in `events`, preserve original accepted `feedback_decisions`, and return equivalent `FeedbackDecision` (`BLOCK_INTEGRITY_FAILURE`). DB write failures raise `PersistenceError` without falsely claiming durable block persistence.
- **Verification**: `tests/agent/test_m2_p9_003_concurrent_feedback.py`.
- **Remaining limitation**: Assumes local SQLite transactional semantics (`BEGIN IMMEDIATE`) rather than distributed locks across network filesystems.

## 4. `M2-P9-004` — Complete Handover Integrity Binding
- **Original concern**: Initial `"1.0.0"` `handover_digest` hashed only 8 selected identity fields and candidate summaries, leaving closure metadata, budget/retry/duplicate counts, failed candidates, trial bindings, feedback digests, and approval flags unbound.
- **Classification**: **Confirmed defect**.
- **Correction**: Upgraded `DevelopmentHandoverPackage` to `handover_schema_version = "1.1.0"`, added full canonical fields (`study_name`, `failed_candidates_summaries`, `trial_bindings_summary`, `unused_waiting_startup_trials`, `feedback_decision_digests`, `handover_ready_verified`), derived deterministic `package_id` & `created_at_utc` from `ClosureRecord` for repeat-export determinism, implemented `compute_handover_package_digest` over the complete JSON package excluding only `handover_digest`, and implemented `verify_development_handover_integrity`.
- **Verification**: `tests/agent/test_m2_p9_004_handover_digest.py`.
- **Remaining limitation**: A SHA-256 digest detects accidental/post-hoc payload corruption, **not** independent cryptographic producer authentication; Member 3's runtime must authenticate trusted source identity independently.
