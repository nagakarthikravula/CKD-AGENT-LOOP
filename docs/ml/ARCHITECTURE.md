# Member 1 ML Pipeline Architecture

Member 1 implements a supervised, local, authorization-gated longitudinal ML pipeline for predicting `simulated_decline_5pct_12m` across three patient landmark prediction months (`0`, `6`, `12`). All genuine predictive training is closed at **`106 / 106`** cumulative attempts.

## 1. End-to-End Pipeline Architecture

```mermaid
flowchart TD
    CFG["configs/ml/development.yaml\n(ml/config/)"] --> DV["Dataset Context & Validation\n(ml/research_dataset.py,\nml/data_validator.py,\nml/dataset_fingerprint.py)"]
    DV --> CV["Grouped 5-Fold CV\nv2-sgkf5-dev-1.0\n(ml/cross_validation.py)"]
    CV --> PREP["Model-Specific Preprocessing\n42 transformed features\n(ml/preprocessing.py)"]
    PREP --> MF["Model Factory & Weighting\nLR / RF / XGBoost\n(ml/model_factory.py,\nml/model_weighting.py)"]
    MF --> EXEC["Supervised Execution\n& Fit Accounting\n(ml/training_supervision.py,\nml/training_accounting.py,\nml/training_execution.py)"]
    EXEC --> REC["Execution-Owned Prediction Records\n& Exact OOF Assembly\n(ml/training_results.py)"]
    REC --> MET["Strict Metrics & Aggregation\n(ml/metrics.py,\nml/metric_validation.py,\nml/metric_aggregation.py)"]
    EXEC --> ART["18 Local Pipeline Artifacts\n(ml/phase10_artifacts.py)"]
    EXEC --> MLF["Local MLflow Tracking\nckd-agent-loop-v2-dev\n(ml/phase10_mlflow.py)"]
    ART --> INT["Local Integration Layer\n(ml/integration/)"]
    MLF --> INT
    MET --> INT
```

## 2. Authorization, Execution, and Signing Lifecycle

Genuine predictive record issuance is owned by controlled execution rather than caller-supplied lifecycle flags. Failed or interrupted attempts consume allowance and never leave reusable signing authority.

```mermaid
sequenceDiagram
    participant Caller as Orchestrator / Worker
    participant Auth as Authorization & Ledger<br/>(ml/training_accounting.py)
    participant Sup as Supervisor<br/>(ml/training_supervision.py)
    participant Exec as Controlled Execution<br/>(ml/training_execution.py)
    participant Res as Record Verification<br/>(ml/training_results.py)

    Caller->>Auth: Verify active policy & remaining allowance
    Auth-->>Caller: Policy CLOSED (0 remaining) or active reservation
    Caller->>Sup: Launch allowlisted worker (shell=False)
    Sup->>Exec: Run fold fit + held-out predict
    Exec->>Auth: Atomic locked reservation (persisted before fit)
    Exec->>Exec: Validate requested, fold-resolved & effective live config
    Exec->>Exec: Fit estimator & predict held-out fold
    Exec->>Res: Issue execution-owned genuine record (HMAC-bound)
    Exec->>Auth: Finalize reservation (completed / failed / interrupted)
    Sup-->>Caller: Bounded sanitized output + confirmed termination
```

## 3. Artifact and MLflow Lineage

All 18 Phase 10 fitted pipeline artifacts (`15` CV fold pipelines + `3` full-development refits) live locally under `artifacts/run_m1a22_phase10/` and are excluded from Git publication. Each artifact carries a SHA-256 checksum, byte size limit, dependency version metadata, and `production_lineage_eligible: false`.

```mermaid
flowchart LR
    LED["assignment_fit_ledger.json\n106/106 CLOSED"] ---|"reservation_id"| IDX["Phase 10 Artifact Index\n(18 entries)"]
    IDX -->|"sha256 + size check"| JOB["18 Local .joblib Pipelines\n(15 CV + 3 Full-Dev)"]
    IDX -->|"run_id"| RUN["MLflow Local Store\nckd-agent-loop-v2-dev\nID 308803300337269109\n22 FINISHED + 3 FAILED"]
    RUN -->|"read-only metadata"| TRK["tracking_adapter.py"]
    IDX -->|"bounded-byte reload"| ARTA["artifact_adapter.py"]
```

## 4. Member 1 ↔ Member 2 (Agent) / Member 3 (Judge) Boundary

The `ml/integration/` package provides a **local provisional integration layer** without modifying Shared V4, Registry 1.6.0, or absent Member 2 / Member 3 repositories.

```mermaid
flowchart LR
    M2["Member 2: Agent\n(External — Absent)"] -.->|"AgentTrainingRequestEnvelope"| TA["ml/integration/training_adapter.py"]
    TA -->|"Check ledger & policy"| AU["ml/integration/authorization.py"]
    AU -->|"Fail-closed: AUTHORIZATION_CLOSED\n(106/106)"| ERR["ml/integration/errors.py\n21 IntegrationErrorCode values"]
    TA -.->|"Future authorized run only"| PIPE["ml/training_pipeline.py"]
    RA["ml/integration/result_adapter.py"] -->|"Historical projection\n(non-live)"| M2
    JA["ml/integration/judge_adapter.py"] -->|"JudgeHandoverPackage\n(metadata + lineage)"| M3["Member 3: Judge\n(External — Absent)"]
    AA["ml/integration/artifact_adapter.py"] --> JA
    TR["ml/integration/tracking_adapter.py"] --> JA
```

## 5. Package Layout

| Path | Responsibility |
|---|---|
| `ml/config/` | YAML config loading, strict Pydantic schemas, path allowlist policy |
| `ml/data_*.py`, `ml/research_dataset.py`, `ml/dataset_fingerprint.py` | Dataset access boundaries, provenance context, schema validation, canonical SHA-256 |
| `ml/cross_validation.py`, `ml/preprocessing.py` | Patient-grouped 5-fold CV and train-only model-specific preprocessing |
| `ml/model_configuration.py`, `ml/model_factory.py`, `ml/model_weighting.py` | Unfitted estimator construction, hyperparameter domains, imbalance weighting |
| `ml/metrics.py`, `ml/metric_validation.py`, `ml/metric_aggregation.py` | Strict binary/probability/calibration metrics and fold/OOF aggregation |
| `ml/training_*.py`, `ml/execution_reservation.py` | Authorization, synchronized fit ledger, supervision, execution-owned records, orchestration |
| `ml/phase9_baselines.py`, `ml/genuine_phase9_baseline_worker.py` | Isolated Phase 9 scientific baselines (excluded from optimization candidates) |
| `ml/phase10_artifacts.py`, `ml/phase10_mlflow.py`, `ml/phase10_worker.py` | Local serialization, manifests, bounded reload, local MLflow logging |
| `ml/integration/` | Provisional Agent/Judge adapters, schemas, authorization gates, 21-code error taxonomy |
| `ml/contracts_proposal.py` | `PROPOSAL_ONLY_NOT_TEAM_APPROVED` v2.0.0 contract proposal |
