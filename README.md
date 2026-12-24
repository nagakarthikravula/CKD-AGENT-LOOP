# CKD-AGENT-LOOP
Autonomous feedback-driven ML Agent and Independent Judge for simulated CKD progression prediction.

---

## Final Evaluation Deliverables (Member 1 — ML Pipeline)

> **Research Prototype Notice:** This repository contains **Member 1's independently authored ML pipeline, tests, technical documentation, and portable evaluation dashboard**. It is **not** clinically validated, **not** production-ready, and does **not** redistribute recipient-restricted Member 2 or Member 3 demonstration packages.

### Quick Start (Read-Only, Zero Training, Zero External Packages)

```bash
# 1. Portable ML evaluation summary demo
python -B evaluation/ml_demo/ML_Evaluation_Demo.py

# 2. Portable localhost-only unified dashboard (127.0.0.1:8765)
python -B evaluation/unified_demo/launcher.py
```

- On Windows, you can also run `evaluation/unified_demo/START_DEMO.bat` or `evaluation/unified_demo/START_DEMO.ps1`.
- Missing external authorized packages (Member 2 Agent & Member 3 Judge) gracefully display `COMPONENT_PACKAGE_REQUIRED`. To bind locally obtained authorized packages (never committed), copy `evaluation/unified_demo/config/components.example.json` to `components.local.json`.

### Historical ML Development Results *(Pooled OOF, 21,000 rows, 7,000 synthetic patients, threshold 0.50)*

*AUROC measures ranking/discrimination across thresholds — **not** classification accuracy. Target: `simulated_decline_5pct_12m`.*

| Model | Role | AUROC | Avg. Prec. | Recall | F1 | Brier |
|---|---|---:|---:|---:|---:|---:|
| Dummy Prior | Baseline (excl.) | `0.4998` | `0.2525` | `0.0000` | `0.0000` | `0.1888` |
| eGFR-only LR | Baseline (excl.) | `0.7521` | `0.4766` | `0.6833` | `0.5264` | `0.2037` |
| Logistic Regression | Primary | `0.7913` | `0.5503` | `0.6939` | `0.5565` | `0.1865` |
| Random Forest | Primary | `0.7998` | `0.5580` | `0.8089` | `0.5455` | `0.1881` |
| XGBoost | Primary | **`0.8216`** | **`0.5828`** | `0.6388` | **`0.5781`** | **`0.1556`** |

### Repository Navigation
- [`evaluation/`](evaluation/README.md) — Portable ML demo, unified dashboard source, final architecture/performance/presentation docs, and verification reports.
- [`docs/ml/`](docs/ml/README.md) — Complete 17-guide technical reference (architecture, contracts, preprocessing, CV, authorization, artifacts, MLflow, integration, testing, troubleshooting).
- `ml/` — Core ML pipeline & provisional `ml/integration/` adapters (`21` sanitized error codes).
- `scripts/run_phase12_nonfitting_tests.py` — Hardened allowlisted non-fitting verification runner (`10/10` positive controls, `8/8` fail-closed exit checks).

### Current Status & Limitations
- **Member 1 local engineering:** Complete on `feature/1-ml-pipeline` (fit ledger `106/106 CLOSED`, `0` additional authorized fits, `424` historical non-fitting tests passed).
- **Governance:** Gate A `CLOSED` (spec), Gate B / `DEC-14` / `DEC-15` `OPEN`, Shared V5 `NOT_COLLECTIVELY_APPROVED`, controlled R2 release `WITHHELD`, `M1-A28` `INACTIVE`.
- **Scientific limitations:** Simulated target, non-chronological patient-grouped CV, `M8-64` aggregate-only reproduction, uncalibrated scores, no champion selected, not clinically validated, live cross-member integration pending.
