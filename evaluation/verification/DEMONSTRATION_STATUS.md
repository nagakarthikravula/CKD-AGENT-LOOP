# Demonstration Status

| Component | Published Repository Status | Notes |
|---|---|---|
| **Member 1 — ML Pipeline Demo** | `LIVE_EXECUTION_PASSED` (portable summary mode) | Runs from fresh clone via `python -B evaluation/ml_demo/ML_Evaluation_Demo.py` with zero training, zero dataset access, and zero `.joblib` loads. |
| **Member 1 — Unified Dashboard** | `LIVE_EXECUTION_PASSED` (portable UI) | Binds strictly to `127.0.0.1:8765`, stdlib-only, zero CDN dependencies. |
| **Member 2 — Autonomous Agent** | `COMPONENT_PACKAGE_REQUIRED` | Recipient-restricted `M2_Agent_Demo.zip` and recorded evidence payloads are **not** published in GitHub. |
| **Member 3 — Independent Judge** | `COMPONENT_PACKAGE_REQUIRED` | Recipient-restricted `M3_Judge_Demo.zip` and runner are **not** published in GitHub. |

## Governance Baseline
- Gate A: `CLOSED` (specification scope) | Gate B, `DEC-14`, `DEC-15`: `OPEN`
- Shared V5: `NOT_COLLECTIVELY_APPROVED` | Controlled R2 release: `WITHHELD` | `M1-A28`: `INACTIVE`
- Additional authorized predictive attempts: `0` (ledger baseline `106/106 CLOSED`)
