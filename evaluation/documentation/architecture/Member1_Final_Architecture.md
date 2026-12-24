# Member 1 Final Architecture

> **Disposition:** `MEMBER1_FINAL_INTEGRATION_PREPARATION_COMPLETE_AUTHORIZATION_DEPENDENCIES_PENDING`
> **Published Baseline:** `<repository-root>` (`feature/1-ml-pipeline` @ `81ed3f36323f16fd289d957620b606ab0d6308ab`)
> **Status:** `MEMBER1_LOCAL_IMPLEMENTATION_COMPLETE` *(no live cross-member execution, no clinical validation, no production readiness)*

## 1. Implemented Member 1 Pipeline (Published & Preserved)

```mermaid
flowchart TD
    CFG["configs/ml/development.yaml\n(SHA-256 612d9f33...)\nml/config/"] --> LOAD["Dataset Governance & Fingerprinting\nml/research_dataset.py\nml/data_validator.py\nml/dataset_fingerprint.py"]
    LOAD --> CV["Patient-Grouped 5-Fold CV\nv2-sgkf5-dev-1.0\nml/cross_validation.py"]
    CV --> PREP["Train-Only Preprocessing\n42 transformed features\nml/preprocessing.py"]
    PREP --> MF["Model Factory & Weighting\nLR / RF / XGBoost\nml/model_factory.py\nml/model_weighting.py"]
    MF --> EXEC["Supervised Execution & Signing\nml/training_supervision.py\nml/training_execution.py\nml/training_results.py"]
    EXEC --> ACC["Persistent Fit Ledger\n106/106 CLOSED\nml/training_accounting.py"]
    EXEC --> MET["Strict Metrics & Exact OOF\nm1-metrics-v1\nml/metrics.py\nml/metric_aggregation.py"]
    EXEC --> ART["18 Local Pipeline Artifacts\n15 CV + 3 Full-Dev\nml/phase10_artifacts.py"]
    EXEC --> MLF["Local MLflow Store\nckd-agent-loop-v2-dev\n22 FINISHED + 3 FAILED\nml/phase10_mlflow.py"]
    ART --> INT["Local Provisional Adapters\nml/integration/ (21 Error Codes)"]
    MLF --> INT
    MET --> INT
```

### Core Implemented Components
- **Dataset & Contracts:** `data/datasets/train.csv` (`RESEARCH_V2_TRAINING_ONLY`, `21,000` rows, `7,000` patients, months `{0,6,12}`, `37` predictors, `4` metadata columns, target `simulated_decline_5pct_12m`: `5,305` pos / `15,695` neg = `0.25261904761904763`). Raw SHA-256 `f461473d00e445685f4ed1f90346feb860cfb2a73f41bf1be2ba453eb546a66b`; canonical `5b1a7959237ac310e0bcb719fd1149e2e42a1da6ff8cd06a5638aa00a3e6b1c2`. *(Not accessed during preparation.)*
- **Patient-Grouped CV:** `v2-sgkf5-dev-1.0` (`904a117de9356769aa815ff45148885f7c4d8945aee4227a32fdec1c2252df35`), strictly patient-disjoint (non-chronological).
- **Preprocessing:** Linear profile (`logistic_regression`: impute + scale + one-hot + `VarianceThreshold`) and Tree profile (`random_forest`, `xgboost`: impute + one-hot + `VarianceThreshold`). Both yield `42` transformed features (`cont__months_since_last_visit` removed).
- **Model Families:** `logistic_regression`, `random_forest`, `xgboost` (plus isolated Phase 9 scientific baselines `dummy_prior` and `egfr_only_logistic_regression`, permanently excluded from optimization candidates).
- **Evaluation (`m1-metrics-v1`):** AUROC, Average Precision (AUPRC), Accuracy, Precision, Recall, Specificity, F1, Balanced Accuracy, Brier, BSS, ECE, MCE, confusion matrix; undefined values retained explicitly as `None`.
- **Predictive Attempt Accounting:** `runtime/phase8/assignment_fit_ledger.json` (`40,413` B, `a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c`, **`106 / 106 CLOSED`**, `0` remaining, zero automatic retries).
- **Artifact & MLflow Infrastructure:** `18/18` local `.joblib` pipelines (`15` `CV_FOLD_PIPELINE` + `3` `FULL_DEVELOPMENT_PIPELINE`, all `production_lineage_eligible: false`); MLflow `ckd-agent-loop-v2-dev` (ID `308803300337269109`, `22 FINISHED + 3 FAILED` historical preflight runs).
- **Existing Adapters (`ml/integration/`):** `training_adapter.py`, `result_adapter.py`, `authorization.py`, `artifact_adapter.py`, `tracking_adapter.py`, `judge_adapter.py` (`m1-judge-handover-local-v1`), `schemas.py` (provisional `2.0.0`), `errors.py` (`21` sanitized `IntegrationErrorCode` values).

## 2. Proposed Final Cross-Member Flow *(Not Yet Implemented / Pending Shared V5)*

```mermaid
flowchart LR
    M2["Member 2: Agent\n(Pending M2-A31 / M1-A28)"] -.->|"Shared V5 Request\n(NOT IMPLEMENTED)"| TA["M1 Request Adapter\n(prepare / fail-closed gate)"]
    TA -.->|"Future Authorized Exec Only"| ML["M1 Controlled Trainer\n(Currently CLOSED 106/106)"]
    ML -.->|"Result Projection\n+ Provenance"| M2
    TA -.->|"Manifest + Portable Ref\n(DEC-14 Option B Proposal)"| JA["M1 Judge Metadata Adapter\n(m1-judge-handover-local-v1)"]
    JA -.->|"Shared V5 Metadata\n(PENDING M3-A15 / Gate B)"| M3["Member 3: Judge\n(Temporarily Unavailable)"]
    M3 -.->|"Separate Eval Tracking\n(DEC-15 Proposal)"| EVAL["Official Validation / Final Eval\n(NOT AUTHORIZED)"]
```

## 3. Existing vs. Proposed Dependencies
| Area | Implemented Today (M1 `81ed3f3`) | Proposed / Pending External Dependency |
|---|---|---|
| Contracts | Provisional `2.0.0` (`ml/integration/schemas.py`) | Authoritative `Shared V5` (`2.0.0`) under Gate B |
| Agent integration | Local adapters & fail-closed denials | `M2-A31` release + `M1-A28` static compatibility |
| Judge metadata | `m1-judge-handover-local-v1` (`18/18` `PortableId` OK) | `M3-A15` disposition + `REM-01`–`REM-14` under Gate B |
| Artifact transfer | Local controlled index (`DEC-14` Option B proposed) | Joint `DEC-14` approval + separate transfer auth |
| MLflow lineage | `ckd-agent-loop-v2-dev` (`22+3` preserved) | Joint `DEC-15` approval + separate `FINAL` store decision |
