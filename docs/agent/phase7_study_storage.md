# Phase 7 Persistent Study Storage & Separate-Database Limitations

## 1. Storage Architecture
- **Campaign Registry DB** (`artifacts/agent_state/campaigns.sqlite3` default runtime; Schema `v1.1.0`): Authoritative source of truth for campaign state, permanent optimization closure, sessions, logical experiments, atomic reservations (`1 + 12 + 2 = 15`), duplicate accounting (`<= 20`), events, and `optuna_trial_bindings`.
- **Optuna RDBStorage DB** (`artifacts/agent_state/optuna_studies.sqlite3` default runtime; SQLite via Optuna supported `RDBStorage`): Stores Optuna internal study, trial states, conditional parameters, user attributes, and sampler history for study `ckd_v2_<campaign_id>`.
- Phase 7 never directly writes to Optuna's internal SQL tables; all interactions go through supported `optuna.create_study`, `optuna.load_study`, `study.enqueue_trial`, `study.ask`, `study.tell`, `study.get_trials`, and `optuna.get_all_study_names` APIs.

## 2. Schema `1.0.0` -> `1.1.0` Migration Behavior
- Existing Phase 5 `1.0.0` SQLite databases are upgraded explicitly inside a `BEGIN IMMEDIATE` transaction by `SqliteCampaignRegistry.initialize()` without discarding or modifying pre-existing rows (`migration_mode = "explicit_v1_0_to_v1_1_preserve_rows"`).
- Additions: `campaigns.optimization_closed`, `campaigns.optimization_closed_at_utc`, `campaigns.optimization_close_reason`, table `optuna_studies`, and table `optuna_trial_bindings`. Unknown versions (e.g. `99.0.0`) still fail closed with `PersistenceError`.

## 3. Explicit Architectural Limitations
1. **No Cross-Database ACID Transactions**: `campaigns.sqlite3` and `optuna_studies.sqlite3` are separate SQLite files managed via `sqlite3` and Optuna `RDBStorage` respectively. Cross-database exactly-once transactions do not exist via Optuna's public API; consistency across crashes is enforced via the persisted `TrialLifecycleState` machine and `reconcile_campaign_and_study()`.
2. **Reservation Count vs Confirmed Trainer Invocations**: Reservations consume capacity upfront upon `reserve_execution()`, before `claim_and_mark_running()` (`confirmed_invoked = 1`). Interrupted pre-Trainer reservations consume slots without auto-refund.
3. **Study Trial Count vs Logical Experiment Count**: Rejected duplicate proposals fail inside Optuna (`TrialState.FAIL`) without creating a `logical_experiments` row or consuming an execution reservation. Total Optuna trial count may therefore exceed `12` (bounded by the `20`-duplicate stop cap), whereas allocated optimized logical experiments never exceed `12`.
4. **Sampler Restart Reproducibility**: Optuna persists completed trial history but not internal NumPy RNG cursor state (unsafe pickle serialization of sampler state is avoided). `OptunaStudyManager` reuses one live `TPESampler(seed=42, n_startup_trials=5)` across sequential steps in-process and deterministically advances fresh sampler RNGs by prior trial count across separate OS process restarts to avoid repeating earlier startup draws; bit-for-bit trajectory invariance across crash-restarts is not claimed.
5. **Missing / Incompatible Storage**: Missing Optuna DB when `optuna_studies` exists, or mismatched `sampler_seed`, `startup_trials`, `search_space_digest`, or `campaign_id`, fails closed immediately without silent replacement.
