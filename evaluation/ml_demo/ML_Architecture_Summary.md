# ML Architecture Summary

```mermaid
flowchart LR
    D["V2 Dev Data Contract\n21k rows | 7k patients\n37 predictors"] --> CV["Patient-Grouped 5-Fold CV\nv2-sgkf5-dev-1.0\n(Zero Patient Leakage)"]
    CV --> P["Train-Only Preprocessing\n42 transformed features\nLinear & Tree Profiles"]
    P --> M["3 Primary Models\nLR | RF | XGBoost\n(+2 Excl. Baselines)"]
    M --> MET["Strict Metrics m1-metrics-v1\nPooled OOF & Landmarks"]
    M --> A["18 Local Artifacts\n15 CV + 3 Full-Dev\nSHA-256 Verified"]
    M --> T["Local MLflow\nckd-agent-loop-v2-dev\n22 FINISHED + 3 FAILED"]
    A --> I["ml/integration/\n21 Sanitized Error Codes"]
    T --> I
```

- **Target:** `simulated_decline_5pct_12m` (simulated ≥5% eGFR decline over 12 months from landmarks `0`, `6`, `12`).
- **Leakage prevention:** `StratifiedGroupKFold(n_splits=5)` grouped on `patient_id`; preprocessing (imputation, scaling, one-hot encoding, `VarianceThreshold`) fit strictly on training partitions; metadata/target stripped before transform.
- **Governance:** Persistent locked fit ledger (`106/106 CLOSED`, `0` retries), execution-owned HMAC signing, fail-closed authorization, hardened `.gitignore`, read-only local artifact/MLflow adapters.
- **Note:** Proposed Agent (M2) and Judge (M3) runtime connections are **pending Shared V5 & Gate B** — not live yet.
