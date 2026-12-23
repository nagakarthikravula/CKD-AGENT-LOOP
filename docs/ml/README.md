# Member 1 ML Pipeline Documentation (`docs/ml/`)

> **Status (Phase 12 / M1-A24):** `PHASE12_LOCAL_TESTING_DOCUMENTATION_COMPLETE_SHARED_DEPENDENCIES_PENDING`
> **Live Cross-Member Integration:** `LIVE_CROSS_MEMBER_INTEGRATION_NOT_AUTHORIZED_NOT_EXECUTED`
> **Phase 13 GitHub Publication:** `PHASE13_GITHUB_PUBLICATION_NOT_AUTHORIZED_NOT_EXECUTED`
> **Predictive Budget Ledger:** `106 / 106` consumed (`CLOSED`, `0` remaining, `0` pending)

This directory is the consolidated technical reference for **Member 1's ML Pipeline** in the CKD Agent Loop project across Phases 0–12. Historical phase-specific reports remain untouched in subdirectories (`phase1_dataset_assessment.md`, `phase2/`–`phase4_2b3/`).

## Documentation Map

| Guide | Purpose |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | End-to-end architecture, Mermaid diagrams for training/signing/MLflow/Agent–Judge boundaries |
| [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) | Local Python environment, repo layout, conventions, and safe non-fitting workflows |
| [CONFIGURATION_REFERENCE.md](CONFIGURATION_REFERENCE.md) | Authoritative `configs/ml/development.yaml`, schema/loader policy, active vs. deferred fields |
| [DATASET_AND_FEATURE_CONTRACTS.md](DATASET_AND_FEATURE_CONTRACTS.md) | Approved V2 development dataset contract, 37 predictors, metadata, target, prohibited paths |
| [PREPROCESSING_AND_CV.md](PREPROCESSING_AND_CV.md) | Model-specific preprocessing profiles, 42 transformed features, `v2-sgkf5-dev-1.0` grouped CV |
| [MODEL_FACTORY_REFERENCE.md](MODEL_FACTORY_REFERENCE.md) | Logistic Regression, Random Forest, XGBoost, excluded Phase 9 baselines, weighting policy |
| [METRICS_REFERENCE.md](METRICS_REFERENCE.md) | Metric definitions, 5-model full-precision pooled results, landmark diagnostics, M8-64 note |
| [TRAINING_AUTHORIZATION_GUIDE.md](TRAINING_AUTHORIZATION_GUIDE.md) | Predictive-fit accounting ledger (`106/106`), execution-owned signing, supervision allowlist |
| [ARTIFACT_MANAGEMENT_GUIDE.md](ARTIFACT_MANAGEMENT_GUIDE.md) | 18 Phase 10 fitted pipeline artifacts, manifests, bounded-byte trusted reload verification |
| [MLFLOW_TRACKING_GUIDE.md](MLFLOW_TRACKING_GUIDE.md) | Local MLflow store (`ckd-agent-loop-v2-dev`), 22 FINISHED + 3 historical FAILED runs |
| [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) | `ml/integration/` adapters, 21-code `IntegrationErrorCode` taxonomy, DEC-14/DEC-15 status |
| [TESTING_GUIDE.md](TESTING_GUIDE.md) | Full 74-module test inventory, allowlisted tripwire runner, Phase 12 E2E workflows A–G |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Resolved Phase 9–12 failures, PowerShell quoting tips, common guard errors |
| [RESEARCH_LIMITATIONS.md](RESEARCH_LIMITATIONS.md) | Simulated target semantics, M8-64 qualification, uncalibrated scores, non-clinical disclaimer |
| [SECURITY_AND_GOVERNANCE.md](SECURITY_AND_GOVERNANCE.md) | Supervised local research trust model, error sanitization, `.gitignore` & `runtime/` audit |
| [HANDOVER.md](HANDOVER.md) | Consolidated handover for Member 2 (Agent) & Member 3 (Judge), open decisions, Phase 13 pointer |

## Historical Phase Summary

| Phase | Assignment | Disposition / Outcome | Key Evidence |
|---|---|---|---|
| 1–3 | Setup, contracts, env | Completed (`configs/ml/development.yaml` & schemas) | [phase1_dataset_assessment.md](phase1_dataset_assessment.md), `phase2/`, `phase3/` |
| 4–4.2b3 | Dataset loader & boundaries | Completed (`ResearchDatasetContext`, fingerprints) | `phase4/`–`phase4_2b3/` |
| 5–7 | CV, preprocessing, models, metrics | Completed (`v2-sgkf5-dev-1.0`, 3 families, strict metrics) | `ml/cross_validation.py`, `ml/preprocessing.py`, `ml/model_factory.py`, `ml/metrics.py` |
| 8A–8C | M1-A14..A18 | Synthetic reverification (`15` fits, ceiling `62`) | `M1_Phase8C_Complete_Synthetic_Reverification_Evidence_V1.zip` |
| 8D | M1-A19 | Actual dev preprocessing verification (`0` predictive fits) | `M1_Phase8D_Actual_Development_Preprocessing_Evidence_V1.zip` |
| 8E | M1-A20 | Actual dev 3-model training (`15` fits, ceiling `77`) | `M1_Phase8E_Actual_Development_Training_Evidence_V1.zip` |
| 9 | M1-A21 / M1-A21-R01 | Baselines & scientific feasibility (`11` consumed, ceiling `88`) | `M1_Phase9_Baseline_Scientific_Feasibility_Evidence_V1.zip` |
| 10 | M1-A22 | MLflow, CV repro & 18 artifacts (`18` fits, ceiling `106 CLOSED`) | `M1_Phase10_Artifact_MLflow_Evidence_V1.zip` |
| 11 | M1-A23 | Local Agent/Judge integration layer (`0` fits) | `M1_Phase11_Integration_Evidence_V1.zip` |
| 12 | M1-A24 | Non-fitting testing & consolidated docs (`0` fits) | `M1_Phase12_Testing_Documentation_Evidence_V1.zip` |

## Current Authoritative State

- **Repository:** `E:\CKD_AGENT_LOOP` (branch `feature/1-ml-pipeline`, HEAD `9e3abb0302d43d746c6441e7db682d2d26ee1fbe`)
- **Genuine ledger:** `runtime/phase8/assignment_fit_ledger.json` (`40,413` B, SHA-256 `a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c`, `106 / 106 CLOSED`)
- **Shared contracts:** `Shared V4`, `Registry 1.6.0`, Member 2, and Member 3 source are external to this repo and untouched; `DEC-14` and `DEC-15` remain `OPEN`.
