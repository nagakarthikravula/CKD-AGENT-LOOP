# Training Authorization, Accounting, and Supervision Guide

## 1. Current Genuine Predictive-Fit Ledger (`CLOSED`)

- **Path:** `runtime/phase8/assignment_fit_ledger.json` (excluded from Git publication)
- **Size:** `40,413` bytes
- **SHA-256:** `a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c`
- **State:** **`106` consumed / `106` ceiling / `0` remaining / `0` pending / `CLOSED`**

| Assignment | Consumed Attempts | Notes |
|---|---:|---|
| M1-A14 historical imported usage | `47` | Aggregate historical import (no fabricated event log) |
| M1-A18 synthetic predictive reverification | `15` | 3 models × 5 folds on disposable synthetic fixture |
| M1-A20 actual development predictive training | `15` | 3 models × 5 folds on V2 dev dataset |
| M1-A21 original `dummy_prior` fold 0 | `1` | Preserved post-fit failure reservation |
| M1-A21-R01 completed baseline attempts | `10` | 9 remaining + 1 explicitly authorized fold 0 replacement |
| M1-A22 CV reproduction | `15` | 3 models × 5 folds (`max_abs_diff = 0.000e+00` vs M1-A20) |
| M1-A22 full-development refits | `3` | 1 per primary model family |
| **Total** | **`106`** | **Authorization `CLOSED`; zero automatic retries** |

## 2. Synchronized Accounting Controls (`ml/training_accounting.py`)

- Read-modify-write transactions use file locking and atomic replacement.
- Remaining allowance arithmetic rejects negative or inconsistent states.
- **Strict isolation:** Simulation ledgers (`SIMULATION_LEDGER_SCOPE`) live in disposable temp directories and can never authorize genuine predictive fits or modify `assignment_fit_ledger.json`.
- Failed and interrupted predictive attempts consume allowance; no automatic retries are permitted.
- `predictive_fit_tripwire()` intercepts accidental predictive `.fit()` invocations in non-fitting tests and tracks `actual_underlying_predictive_fits`.

## 3. Execution-Owned Signing Authority (`ml/training_execution.py`, `ml/training_results.py`)

- Genuine prediction record issuance is owned by controlled execution rather than caller-asserted lifecycle booleans or arbitrary capability strings.
- The HMAC-authenticated record binds active authorization, dataset context, canonical fold identity, requested/fold-resolved/effective config fingerprints, persisted reservation ID, held-out positions, and validated prediction arrays.
- Simulation and diagnostic constructors are permanently restricted to non-genuine provenance and cannot enter genuine candidate OOF assemblies.

## 4. Supervised Worker Allowlist (`ml/training_supervision.py`)

- Non-fitting worker operations are strictly allowlisted (`WORKER_KIND_NONFITTING_TEST`, e.g., `WORKER_OP_IMMEDIATE_EXIT`) and invoked with `shell=False` and a controlled environment.
- Output pipes are drained without deadlock; retained output is bounded and sanitized.
- Worker termination is confirmed before execution-specific reservation reconciliation, leaving unrelated reservations untouched.
- Genuine worker modules (`ml/genuine_synthetic_worker.py`, `ml/genuine_stage8e_worker.py`, `ml/genuine_phase9_baseline_worker.py`, `ml/phase10_worker.py`) remain authorization-gated and closed.
