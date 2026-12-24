# Publication Verification Report

- **Target Repository:** `https://github.com/nagakarthikravula/CKD-AGENT-LOOP`
- **Target Branch:** `feature/1-ml-pipeline`
- **Baseline Commit:** `81ed3f36323f16fd289d957620b606ab0d6308ab`
- **Publication Scope:** Independently authored, sanitized Member 1 deliverables under `evaluation/`, concise root `README.md` addition, and scoped `.gitignore` updates.

## Excluded Materials & Reasons
| Excluded Item | Reason |
|---|---|
| `M2_Agent_Demo.zip`, `M3_Judge_Demo.zip`, `CKD_Unified_Demo.zip` | Recipient-restricted demonstration archives (no GitHub publication approval) |
| Extracted Agent evidence payloads & `eval_ready_demo_result.json` | Third-party Member 2 evidence excluded from GitHub |
| Extracted Judge runner & evidence payloads | Third-party Member 3 materials excluded from GitHub |
| Member 2 / Member 3 disclosure registers & transfer reports | Restricted transfer documentation |
| Controlled R2 source / withheld modules | Withheld under project governance |
| `.joblib` artifacts, raw datasets, `mlruns/`, genuine ledger | Prohibited runtime/binary/data state |
| Internal workstation paths, secrets, caches, virtualenvs | Privacy and security boundary |

## Verification Summary
- **Python syntax (`py_compile`):** Verified for `evaluation/ml_demo/ML_Evaluation_Demo.py` and `evaluation/unified_demo/launcher.py`.
- **Portable dashboard smoke test:** Headless `127.0.0.1` smoke test confirms `/`, `/styles.css`, `/app.js`, `/api/health`, `/api/state`, and `POST /api/run/all` return `200 OK`, ML demo passes read-only, and missing Agent/Judge packages gracefully report `COMPONENT_PACKAGE_REQUIRED`.
- **Privacy & secret scan:** Zero credentials, zero tokens, zero private keys, zero raw workstation paths, and zero restricted third-party payloads in published changes.
- **Protected baselines:** Zero edits to `ml/`, `configs/`, `scripts/`, `tests/`, `docs/`, `main`, or other members' branches.
- **Zero prohibited operations:** `0` predictive fits, `0` preprocessing fits, `0` actual dataset accesses, `0` model deserializations, `0` genuine Judge evaluations.

## Portability & Authorization Limitations
- A fresh clone does **not** contain locally retained datasets, `18` fitted `.joblib` pipelines, `25` historical MLflow runs, the `106/106 CLOSED` ledger, or external Member 2 / Member 3 demo packages.
- Gate A `CLOSED` (spec), Gate B / `DEC-14` / `DEC-15` `OPEN`, Shared V5 `NOT_COLLECTIVELY_APPROVED`, controlled R2 release `WITHHELD`, `M1-A28` `INACTIVE`.
