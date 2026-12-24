# ML Proof of Work

| Milestone | Verified Evidence | Key Result |
|---|---|---|
| **GitHub Publication (M1-A25)** | `https://github.com/nagakarthikravula/CKD-AGENT-LOOP` (`feature/1-ml-pipeline` @ `81ed3f36323f16fd289d957620b606ab0d6308ab`) | `101` approved files published; `0` secrets; `0` datasets/binaries; remote verified via `git ls-remote` |
| **Non-Fitting Test Suite (P12)** | `M1_Phase12_Testing_Documentation_Evidence_V1.zip` (`71,642` B) | **`424 passed, 0 failed, 0 skipped, 1 deselected`** (`exit 0`, `0` predictive/prep fits) |
| **Runner Safety Hardening (P13)** | `M1_Phase13_GitHub_Publication_Evidence_V1.zip` (`41,814` B) | **`10 passed`**, **`10/10` positive controls**, **`8/8` fail-closed exit checks** |
| **Development Training (P8E / P10)** | `M1_Phase10_Artifact_MLflow_Evidence_V1.zip` (`607,242` B) | `max_abs_diff = 0.000e+00` across all 11 pooled metrics/CMs/fingerprints vs. M1-A20 |
| **Baselines & Feasibility (P9)** | `M1_Phase9_Baseline_Scientific_Feasibility_Evidence_V1.zip` (`430,833` B) | Dummy prior (`0.4998`) & eGFR-only LR (`0.7521`); all 3 primary models beat both |
| **Fit Accounting Ledger** | `runtime/phase8/assignment_fit_ledger.json` (`40,413` B, `a5a46558...`) | **`106 / 106 CLOSED`**, `0` remaining, `0` retries, byte-identical |
| **Fitted Pipeline Artifacts** | `artifacts/run_m1a22_phase10/` | **`18 / 18`** verified (`15` CV + `3` full-dev; `18/18` `PortableId` & raw SHA-256 match) |
| **MLflow Tracking** | `mlruns/` (`ckd-agent-loop-v2-dev`, ID `308803300337269109`) | **`22 FINISHED + 3 historical FAILED`** preflight runs (`25` total) |
| **Static Judge Audit (M1-A27)** | `M1_A27_Judge_Static_Compatibility_Evidence_V1.zip` (`72,930` B) | `11` modules / `31` models / **`266` fields** statically reconciled; `14` proposal items (`REM-01`–`14`) |
| **Technical Documentation** | `docs/ml/` | **`17`** new guides (`18` total top-level docs; **`108/108`** refs valid) |
