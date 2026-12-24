# Member 1 Final Demonstration Script

> **Two Distinct Modes:** Steps 1–9 demonstrate **already-completed, read-only Member 1 ML functionality**. Step 10 illustrates the **proposed future integrated system** (NOT live/executed). **Zero training, zero dataset opens, zero artifact deserialization, zero Agent/Judge execution.**

| Step | Topic | Safe Read-Only Demonstration Action | Key Talking Point |
|---:|---|---|---|
| **1** | Problem statement | Open slide / README | Predict 12-month ≥5% simulated eGFR decline (`simulated_decline_5pct_12m`) across longitudinal CKD landmarks (`month 0, 6, 12`) using a safe, reproducible Agent–ML–Judge architecture. |
| **2** | Dataset preparation | Show [DATASET_AND_FEATURE_CONTRACTS.md](docs/ml/DATASET_AND_FEATURE_CONTRACTS.md) | `21,000` rows, `7,000` patients, `37` predictors, `4` metadata, `1` target; raw SHA-256 `f461473d...`, canonical `5b1a7959...`; strictly scoped to `RESEARCH_V2_TRAINING_ONLY`. |
| **3** | Leakage-controlled preprocessing | Show [PREPROCESSING_AND_CV.md](docs/ml/PREPROCESSING_AND_CV.md) | Train-partition-only linear/tree profiles; metadata & target stripped; `cont__months_since_last_visit` removed by `VarianceThreshold` → `42` features. |
| **4** | Patient-grouped CV | Show `ml/cross_validation.py` | `v2-sgkf5-dev-1.0` (`904a117d...`) keeps all `3` landmarks per patient in the same fold — zero patient leakage. |
| **5** | Model performance comparison | Show [Member1_Final_Performance_Summary.md](Member1_Final_Performance_Summary.md) | XGBoost highest pooled OOF AUROC (`0.821626`), AUPRC (`0.582802`), Brier (`0.155572`); RF (`0.799827`), LR (`0.791253`). No champion selected. |
| **6** | Scientific baseline comparison | Same table (P9 baselines) | Dummy prior (`0.499798`) confirms chance; eGFR-only LR (`0.752082`) proves multivariate predictors add +`0.0695` AUROC gain (XGBoost vs. eGFR-only). Baselines permanently excluded from candidate selection. |
| **7** | Model artifact infrastructure | Show `artifact_index.json` metadata (no `.joblib` load) | `18` local pipelines (`15` CV + `3` full-dev), all `production_lineage_eligible: false`; `18/18` match Judge `PortableId`, `Sha256Hex`, and raw file bytes. |
| **8** | MLflow tracking infrastructure | Show summary counts (`ckd-agent-loop-v2-dev`) | Experiment ID `308803300337269109`: `22 FINISHED` + `3` preserved historical `FAILED` preflight runs (`25` total). |
| **9** | GitHub contribution | Show `feature/1-ml-pipeline` @ `81ed3f3` & [docs/ml/README.md](docs/ml/README.md) | `101` clean Member 1 files published (`.gitignore` hardened; zero datasets/binaries/DBs/ledger/secrets); `17` consolidated `docs/ml/` guides (`108/108` refs valid). |
| **10** | Proposed Agent–ML–Judge flow *(future)* | Show Mermaid diagram in [Member1_Final_Architecture.md](Member1_Final_Architecture.md) | Clearly state: **NOT live yet** — pending `M3-A15`, `M2-A31`/`M1-A28`, `DEC-14`/`DEC-15`, Shared V5 & Gate B. |
| **11** | Research limitations | Show [RESEARCH_LIMITATIONS.md](docs/ml/RESEARCH_LIMITATIONS.md) | Simulated target semantics, non-chronological CV, `M8-64` aggregate-only reproduction, uncalibrated scores, no champion, not clinically validated, not production-ready. |
