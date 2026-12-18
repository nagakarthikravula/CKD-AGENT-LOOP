# Phase 2 Integration Sequence & Isolation Architecture

## 1. End-to-End 18-Step Experiment & Evaluation Lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor Human
    participant Agent as "Member 2: Autonomous Agent"
    participant ML as "Member 1: ML Pipeline"
    participant Store as "Artifact Store & MLflow"
    participant Judge as "Member 3: Independent Judge"
    participant Restricted as "Member 3: Locked Final Test Data"

    Human->>Agent: Supply objective, metric constraints, and trial budget
    loop Autonomous Search Within Budget
        Agent->>Agent: Plan trial and build validated ExperimentRequest
        Agent->>ML: train_candidate(ExperimentRequest, TrainingRuntimeContext)
        ML->>ML: Verify request, V2 dataset fingerprint, and 37-feature schema
        alt Validation or Execution Failure
            ML->>Store: Log FAILED status and StructuredError (no metrics/artifacts)
            ML-->>Agent: CandidateResult(status="FAILED", error_details=StructuredError)
            Agent->>Agent: Inspect retryable flag and decide retry or skip
        else Valid Request and Dataset
            ML->>ML: Build 5-fold StratifiedGroupKFold on train.csv (grouped by patient_id)
            ML->>ML: Fit preprocessing + ModelFactory inside each training fold only
            ML->>ML: Compute pooled OOF + fold MetricsReports (and gated val if allowed)
            ML->>Store: Atomic write pipeline.joblib, manifest.json, metrics.json, provenance.json
            ML->>Store: Log MLflow candidate run (params, dev metrics, artifact refs)
            ML-->>Agent: CandidateResult(status="SUCCESS", development_cv_metrics, artifact_manifest)
            Agent->>Judge: Submit CandidateResult and ArtifactManifest for verification
            Judge->>Store: Verify SHA-256 and load trusted pipeline.joblib
            Judge->>Judge: Run leakage/provenance checks and recalculate dev/val metrics
            Judge-->>Agent: JudgeFeedback(verdict=PASS/FAIL/INCONCLUSIVE, eligible_for_champion_selection)
            Agent->>Agent: Admit PASS-eligible candidate to pool or reject FAIL/INCONCLUSIVE
        end
    end

    Agent->>Agent: Compare eligible candidates and freeze selected champion
    Agent->>Judge: Submit frozen champion ArtifactManifest for final evaluation
    Judge->>Restricted: Load locked final evaluation dataset (inaccessible to M1 and M2)
    Judge->>Judge: Evaluate frozen champion once on restricted final test set
    Judge-->>Human: Issue final approval or rejection report
```

---

## 2. Data Partition & Evaluation Scope Isolation

```mermaid
flowchart LR
    TrainCSV["train.csv (21,000 rows / 7,000 patients)"] --> SGKF["StratifiedGroupKFold (5 folds, patient_id)"]
    SGKF --> FoldPre["Fold-Isolated Preprocessing + Model Fit"]
    FoldPre --> OOF["MetricsReport: development_cv_oof"]
    OOF --> AgentLoop["Member 2 Optuna Search Loop"]

    ValCSV["validation.csv (4,500 rows / 1,500 patients)"] -.->|"Gated Policy Only"| Holdout["MetricsReport: official_validation_holdout"]
    Holdout -.-> JudgeGate["Member 3 Judge Verification"]

    Locked["Restricted Final Test Set (Member 3 Only)"] --> FinalEval["MetricsReport: restricted_final_evaluation"]
    FinalEval --> FinalVerdict["Final Approval / Rejection"]

    FinalEval -.->|"PROHIBITED: Never feeds search, calibration, or threshold tuning"| AgentLoop
```
