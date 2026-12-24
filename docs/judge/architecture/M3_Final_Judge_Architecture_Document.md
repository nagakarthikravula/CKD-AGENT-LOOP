# CKD Agent Loop — Independent Judge Architecture Document

- **Document Title:** M3 Final Judge Architecture Document
- **Member Identity:** Praveen Kumar — Member 3, Independent Judge Engineer (Virtusa Jatayu Season 6 / Virtusa Jatayuvu)
- **Purpose:** Define the complete Member 3 Judge architecture, security/privacy boundaries, component responsibilities, structural contracts, synthetic foundation primitives, and staged cross-member integration model—explicitly separating implemented/verified components from proposed future integration.
- **Current Applicability:** Pre-Gate B architectural baseline and integration-preparation specification (`STATICALLY_ASSESSED`, `SYNTHETICALLY_VERIFIED`, and `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` strictly within bounded offline scopes; **not** a claim of live integrated execution or clinical deployment).
- **Source Evidence References:**
  - `M3_Judge_Contract_Proposal_V2/` (`contracts/*.py`, `docs/*.md`, `reports/step_2_5_8_regression_results.txt`)
  - `M3_A17_1_Independent_Judge_Foundation_Hardening/` (`judge_foundation/*.py`, `docs/M3_A17_Technical_Documentation.md`, `reports/M3_A17_1_Final_Completion_Summary.json`)
  - `M3_A12_Collective_GateA_Closure/finalized_deliverables/` (`GATE_A_FORMAL_CLOSURE_RECORD.md`, `GATE_A_AUTHORITATIVE_SPECIFICATION_CHAIN.json`, `GATE_A_SB01_SB02_QUALIFICATION_REGISTER.md`, `GATE_B_PREREQUISITES_AND_AUTHORIZATION_BOUNDARY.md`)
  - `M3_Step1_Acceptance_Finalization/` (`M3_Step1_Independent_Acceptance_Register.json`, `M3_Step1_Independent_Acceptance_Qualification_Supplement_V1.md`, `M3_Step2_Judge_Carry_Forward_Requirements.csv`)
  - `M3_A14`, `M3_A15`, `M3_A18`, `M3_A19`, `M3_A20-R1`, `M3_A21`, `M3_A22` independent verification deliverables
- **Known Limitations:** Live runtime cross-member execution, Shared V5 (`wire 2.0.0`) implementation, `SB-01`/`SB-02` operational SQLite enforcement against real campaigns, `DEC-14` binary artifact transfer, `DEC-15` isolated evaluation tracking, and restricted final holdout evaluation are `PROPOSED_NOT_IMPLEMENTED` / `BLOCKED_PENDING_PREREQUISITE`. Missing local historical records (`M2-A34` standalone authorization text, application-integration specification, consolidated roadmap outside Agent drafts, `ml/integration/judge_adapter.py`, `M3-A16`) remain `NOT_VERIFIED`.
- **Remaining Dependencies:** Collective Shared V5 approval, Gate B authorization, `M1-A28` activation, controlled R2 release closure (`BLK-R2-02` / `CP03`), `DEC-14` & `DEC-15` three-member closure, and downstream Gate C/D/E authorizations.

---

## 1. Preserved Governance & Authorization State

| Governance / Control Item | Preserved Baseline State | Classification |
|---|---|---|
| Gate A (Specification Alignment Chain: `M3-A07 V1.1`..`M3-A10 V1.1`, `M3-A12`) | `CLOSED` (`GATE_A_FORMALLY_CLOSED`) | `IMPLEMENTED_AND_VERIFIED_WITHIN_SCOPE` |
| Gate B (Shared V5 & Judge Step 2.6 Implementation) | `OPEN` (`GATE_B_IMPLEMENTATION_AUTHORIZED: NO`) | `BLOCKED_PENDING_PREREQUISITE` |
| `DEC-14` (Portable Artifact Transfer Option B) | `OPEN` (`DEC14_OPEN`) | `PENDING_COLLECTIVE_APPROVAL` |
| `DEC-15` (Dev vs. Official Eval Tracking Separation) | `OPEN` (`DEC15_OPEN`) | `PENDING_COLLECTIVE_APPROVAL` |
| Shared V5 (`wire_schema_version = 2.0.0`) | Pending collective approval | `PENDING_COLLECTIVE_APPROVAL` |
| `M3-A22` (Final R2 Release Assessment) | Accepted with recorded verification qualifications (`BLK-R2-01=RESOLVED`, `BLK-R2-02=PARTIALLY_RESOLVED`, `BLK-R2-03=RESOLVED`, `CP01=PASS_WITH_EXPLICITLY_PERMITTED_QUALIFICATIONS`, `CP02=PASS_WITH_EXPLICITLY_PERMITTED_QUALIFICATIONS`, `CP03=FAIL_PENDING_FOCUSED_RESIDUAL_CORRECTION`) | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` |
| Controlled R2 Release & `M1-A28` | Controlled R2 release: `WITHHELD`; `M1-A28`: `INACTIVE` | `BLOCKED_PENDING_PREREQUISITE` |
| `M2-A34` / Standalone V6 / V7 | `M2-A34`: Independently authorized (full doc `NOT_VERIFIED` locally); `Standalone V6`: Qualified integration preparation candidate (`M3-A21` residual corrections required); `V7`: `SUSPENDED` | `STATICALLY_ASSESSED` |
| Predictive Attempt Governance | Historical predictive attempt usage: `47`; Cumulative predictive attempt ceiling: `60`; Additional authorized predictive attempts: `0` *(Note: Step 1 `M1-A27`/`M3-A15` separately documented legacy M1 `106/106 CLOSED` predictive records)* | `IMPLEMENTED_AND_VERIFIED_WITHIN_SCOPE` |

---

## 2. Problem Statement & Purpose of Independent Evaluation

In automated machine learning for Chronic Kidney Disease (CKD) risk stratification, an optimization agent iteratively searches candidate algorithms, preprocessing settings, and hyperparameters. If the same pipeline or agent directly accesses private validation/holdout cohorts or selects models using unverified self-reported training metrics, the loop suffers from **adaptive overfitting (evaluation leakage)**, **metric manipulation**, and **unreproducible artifact lineage**.

Member 3 (Independent Judge Engineer) isolates evaluation authority from candidate generation:

1. **Member 1 (ML Pipeline Engineer)** trains candidate pipelines on authorized development folds and packages immutable pipeline artifacts and manifest metadata.
2. **Member 2 (Autonomous Agent & Shared Contract Owner)** orchestrates bounded campaign search, tracks execution attempts, and requests validation or final evaluation strictly through structured, fail-closed contracts.
3. **Member 3 (Independent Judge)** owns candidate admissibility gates, independent probability-based metric verification, validation-versus-final boundary enforcement, frozen champion comparison, durable evaluation ledgers, and redacted public feedback release.

---

## 3. Core Architectural Principles

| Principle | Structural / Synthetic Realization | Future Production Realization | Classification |
|---|---|---|---|
| **Strict Role Separation** | Contracts reject authority escalation booleans (`is_authorized`, `force_evaluation`, `override_budget`); `judge_foundation/` has zero imports of `ml`, `agent`, `shared`, `mlflow`, `joblib` | Physically separate evaluation runner, private stores, and ACL-isolated MLflow backend | `SYNTHETICALLY_VERIFIED` / `PROPOSED_NOT_IMPLEMENTED` |
| **Fail-Closed Validation** | `StrictContract` (`extra="forbid"`, `strict=True`, `frozen=True`, `allow_inf_nan=False`), subclass anti-widening validators | Pydantic Shared V5 runtime validation (`wire 2.0.0`) + `StructuredError` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` |
| **Information Redaction (No Leakage)** | `ReleasedValidationFeedback`, `PublicFinalEvaluationResult`, and `privacy.py` (`14`-field allowlist) bar patient IDs, raw arrays, probabilities, and restricted metrics | `SB-01` contradiction guard + `SB-02` public projection over private records | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` |
| **Cryptographic Binding** | `Sha256Hex` strict `\A[a-f0-9]{64}\Z`, exact request-to-private-to-public field correspondence | Canonical preimage chains `NV1`–`NV8` / `VG1`–`VG11` + `DEC-14` byte verification | `SYNTHETICALLY_VERIFIED` / `PENDING_COLLECTIVE_APPROVAL` |
| **Single-Use / Crash-Safe Allowances** | Disposable SQLite WAL `SyntheticLedger` + `ledger_recovery.py` blocking interrupted retries (`RECONCILIATION_REQUIRED`) | Durable `SB-01` / `SB-02` validation & restricted final evaluation allowance ledgers | `SYNTHETICALLY_VERIFIED` / `PROPOSED_NOT_IMPLEMENTED` |

---

## 4. Judge Internal Component Architecture & Capabilities

Member 3's current local implementation spans **two distinct, intentionally separated workspaces**:

1. **Provisional Structural Contract Layer (`M3_Judge_Contract_Proposal_V2/` — `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS`, schema `"1.0.0"`):**
   - `11` contract modules declaring `StrictContract` + `31` concrete Pydantic V2 models (`266` effective fields), `8` controlled exception classes, `50` public boundary/correspondence validators, and `2,134` passing synthetic contract regression tests (`302` test functions, preserved untouched).
   - Provides structural boundaries for: `LogicalExperimentIdentity` / `CandidateExecutionIdentity`, `CandidateArtifactReference`, `JudgeRequest`, `JudgeMetricsEnvelope`, `GateResult` (`G01`–`G14`), `JudgeFeedback`, `JudgeEvaluationAcknowledgement` / `JudgeFeedbackRetrievalRequest` / `ReleasedValidationFeedback` / `JudgeFeedbackRetrievalResult`, `FrozenChampion` / `FrozenBaseline`, and `FinalGateResult` (`22` gates: `G01`–`G14` + `F01`–`F08`) / `FinalEvaluationRequest` / `PrivateFinalEvaluationRecord` / `PublicFinalEvaluationResult`.
2. **Hardened Synthetic Verification Foundation (`M3_A17_1_Independent_Judge_Foundation_Hardening/` — `SYNTHETICALLY_VERIFIED`):**
   - `12` pure Python `3.11.9` stdlib modules (`judge_foundation/`) tested with `126` items (`125 passed, 1 OS-symlink skipped, 0 failed`).
   - Implements deterministic numeric validation (`numeric_validation.py`), exact tie-aware binary metrics & calibration diagnostics (`metrics.py`), independent summary verification (`metric_consistency.py`), internal `JF_*` error taxonomy (`errors.py`), FD-pinned artifact digest & canonical path validation (`artifact_integrity.py`), WAL-mode SQLite idempotency & crash recovery (`ledger.py`, `ledger_recovery.py`), declarative synthetic policy evaluation (`policy.py`), and fail-closed `14`-field allowlist redaction (`privacy.py`).

### Detailed Subsystem Walkthrough

- **Request Validation & Subclass Anti-Widening:** `JudgeRequest` (`6` fields, `VALIDATION` scope only) and `FinalEvaluationRequest` (`8` fields, `FINAL` scope only) validate strict types (`StrictBool`, non-`NaN` floats, canonical UTC timestamps, Windows-reserved-name-free `PortableId`) and guard against `InitialCampaign*` subclass widening when general models cross initial-campaign boundaries.
- **Artifact Identity, Path Safety & Provenance:** Provisional `CandidateArtifactReference` binds `CandidateExecutionIdentity` (`(campaign_id, run_id, experiment_id, attempt)`), `artifact_id`, canonical `artifact_uri` (`<campaign_id>/<experiment_id>/attempt_<NNN>/pipeline.joblib`), `artifact_sha256`, `provenance_sha256`, and `split_manifest_id`. In synthetic `judge_foundation/artifact_integrity.py`, `validate_safe_relative_path` blocks ADS colons (`:`), URI schemes, backslashes, UNC/drive paths, percent encoding, non-ASCII, traversal, and Windows reserved stems; `read_bounded_file_snapshot` checks `(st_dev, st_ino)` across pre-`lstat`, `os.open` (`O_RDONLY|O_BINARY|O_NOFOLLOW`), and post-`fstat` while explicitly returning `origin_authenticated=False` and `deserialization_authorized=False`. *Gate A alignment (`F-A27-01`–`F-A27-04`) adds `artifact_role`, `artifact_size_bytes`, `production_lineage_eligible`, and version-aware historical URI resolution in future Shared V5.*
- **Metrics Evaluation & Consistency Verification:** `metrics.py` computes `12` binary metrics at explicit `threshold = 0.5` (`p >= threshold`), tie-aware Wilcoxon AUROC, tie-grouped step-function Average Precision (returning `None` for undefined single-class cases — noted under `QUAL-01` vs `sklearn`), confusion matrix `((TN, FP), (FN, TP))`, and non-fitting `ECE`/`MCE`/`BSS`. `verify_metric_consistency` enforces exact field matching, `1e-6` tolerance, domain bounds, undefined-reason consistency, and asymmetric orientation checks (`A17-Q05`).
- **Evaluation Eligibility, Freeze Binding & Policies:** `FrozenChampion` and `FrozenBaseline` bind freeze ID, validation evaluation ID, immutable `decision_threshold`, `selection_policy_version`, `frozen_at_utc`, and policy versions. `InitialCampaign*` variants restrict `attempt` to `{1, 2}`, require exact threshold `0.5`, and mandate a paired dummy baseline (`validate_frozen_candidate_pair`). Operational freeze selection and production gate thresholds remain `PROPOSED_NOT_IMPLEMENTED`.
- **Restricted Final Evaluation Separation:** `FinalEvaluationRequest` and `PrivateFinalEvaluationRecord` strictly isolate restricted holdout dataset digests (`final_dataset_identity`), `champion_metrics_report_sha256`, `baseline_metrics_report_sha256`, and `22`-gate `FinalGateResult` diagnostics (`G01`–`G14` + `F01`–`F08`) from `PublicFinalEvaluationResult` (`12` public fields, `4` coarse terminal feedback codes, zero performance/patient leakage).
- **Duplicate Prevention, Crash Recovery & Public Retrieval (`SB-01` / `SB-02`):** `SyntheticLedger` demonstrates `UNIQUE(idempotency_key)` slot reservation under `BEGIN IMMEDIATE` WAL locking, separating `RESERVED` vs `DUPLICATE_REPLAY` vs `JF_LEDGER_CONFLICT`, while `ledger_recovery.py` marks interrupted/running entries `RECONCILIATION_REQUIRED`. For future Shared V5 runtime retrieval (`M3-A10 V1.1` / `M3-A12`), **Stage 1 (`SB-01`)** verifies caller authorization before evaluating raw contradiction guards (`IMP-01`–`IMP-05`) and never permits unvalidated rows to reach Stage 2 (`RETRIEVAL_DECISION_TABLE_V1.json`), preserving digest/result nullification (`null` digest, `null` public result, non-actionable ref) under `RECONCILIATION_REQUIRED` (`SB-02`).
- **Application Integration Boundary (`PROPOSED_NOT_IMPLEMENTED`):** Downstream clinical/UI applications (`NOT_VERIFIED` locally pending application integration specs and `M2-A34` / Gate E) must **never** bypass the Judge to pull candidate models directly from development folders or raw MLflow runs. Instead, downstream consumers may consume only an explicitly `FINAL_APPROVED` public release reference verified against a trusted registry and frozen artifact digest (`VG1`–`VG11`). Furthermore, per Member 3 governance, **the CKD Agent Loop is NOT clinically validated**.

---

## 5. Architecture & Sequence Diagrams (WP01 — All 10 Required Diagrams)

> **Diagram Legend:** Nodes labeled `[VERIFIED / SYNTHETIC]` reflect locally tested contracts (`M3_Judge_Contract_Proposal_V2`) or synthetic primitives (`judge_foundation/`); nodes labeled `[PROPOSED — NOT IMPLEMENTED]` depict collective Gate A target architecture deferred to Gate B–E.

### Diagram 1: Overall ML–Agent–Judge Architecture

```mermaid
flowchart LR
    subgraph M1["Member 1: ML Pipeline (External Baseline — M1-A27 Conditional)"]
        M1Train["Dev Folds & Pipelines\n[HISTORICAL 18 Pipelines / 106 Closed]"]
        M1Adapt["ml/integration/judge_adapter.py\n[NOT_VERIFIED Locally]"]
    end

    subgraph M2["Member 2: Autonomous Agent (R2 WITHHELD; V6 Prep Candidate)"]
        M2Ctrl["Campaign Controller & Optuna Loop\n[V6 Qualified Prep — C4..C7 Open]"]
        M2Track["Agent Tracking & SQLite Registry\n[Standalone Agent Tests]"]
    end

    subgraph Shared["Shared Contract Boundary"]
        V4["Shared V4 (wire 1.0.0)\n[PRESERVED BASELINE]"]
        V5["Shared V5 (wire 2.0.0)\n[PENDING_COLLECTIVE_APPROVAL / Gate B]"]
    end

    subgraph M3["Member 3: Independent Judge"]
        JContracts["Provisional Contracts (v1.0.0)\n[31 Models / 2,134 Tests — SYNTHETIC]"]
        JFound["judge_foundation/ (12 Modules)\n[125/126 Pytest — SYNTHETICALLY_VERIFIED]"]
        JRuntime["Operational Judge Runtime & Stores\n[PROPOSED_NOT_IMPLEMENTED]"]
    end

    M1Train --> M1Adapt
    M1Adapt -. "Candidate Metadata & Artifacts (DEC-14 OPEN)" .-> V5
    M2Ctrl --> M2Track
    M2Ctrl -- "Validation Request / Retrieval" --> V4
    V4 -. "Target Upgrade (Gate B)" .-> V5
    V5 -. "Pydantic V2 Wire Dispatch" .-> JRuntime
    JContracts -. "Migrates to Step 2.6" .-> JRuntime
    JFound -. "Bridges via 8 Adapters (CF-13)" .-> JRuntime
```

### Diagram 2: Judge Internal Component Architecture

```mermaid
flowchart TD
    subgraph Ingress["Boundary & Contract Layer (M3_Judge_Contract_Proposal_V2 — 11 Modules)"]
        C_Req["judge_request.py / final_evaluation.py\nJudgeRequest & FinalEvaluationRequest"]
        C_Id["identity.py / artifact.py\nCandidateExecutionIdentity & ArtifactRef"]
        C_Frz["frozen_candidates.py\nFrozenChampion & FrozenBaseline"]
        C_Out["judge_feedback.py / judge_gateway.py\nPrivate Feedback & Public Projections"]
    end

    subgraph Core["Hardened Synthetic Core (judge_foundation/ — 12 Modules)"]
        F_Num["numeric_validation.py\nStrict {0,1} & Finite [0,1]"]
        F_Met["metrics.py & metric_consistency.py\n12 Binary Metrics + Calib + Swap Checks"]
        F_Int["artifact_integrity.py\nCanonical Path + lstat/fstat Bounded Read"]
        F_Pol["policy.py & errors.py\nDeterministic Policy Rules + JF_* Taxonomy"]
        F_Led["ledger.py & ledger_recovery.py\nSQLite WAL Idempotency + Crash Fence"]
        F_Priv["privacy.py\n14-Field Allowlist + Safe Exception Sanitizer"]
    end

    subgraph Adapters["Future Gate B / Step 2.6 Adapters [PROPOSED_NOT_IMPLEMENTED]"]
        A_V5["Shared V5 (2.0.0) & StructuredError Mapper\n(CF-11 / CF-13)"]
        A_SB["SB-01 Contradiction Guard & SB-02 Projector\n(ITEST-09..18)"]
        A_Trk["DEC-14 Resolver & DEC-15 M3 MLflow Store\n(Gate D / E)"]
    end

    C_Req --> C_Id
    C_Req --> F_Led
    C_Id --> F_Int
    F_Num --> F_Met --> F_Pol
    F_Pol --> F_Priv --> C_Out
    C_Frz --> C_Out
    Core -. "CF-13 Adapter Layer" .-> Adapters
    Ingress -. "Step 2.6 Migration (CF-12)" .-> Adapters
```

### Diagram 3: Development Candidate Evaluation Workflow

```mermaid
sequenceDiagram
    autonumber
    participant M2 as Agent Controller [M2]
    participant GW as Judge Gateway [PROPOSED Gate B/C]
    participant Auth as SB-01 Auth & Ledger [SYNTHETIC Ledger / PROPOSED SB-01]
    participant Int as Artifact Integrity [SYNTHETICALLY_VERIFIED]
    participant Eval as Independent Metric & Gate Engine [SYNTHETICALLY_VERIFIED]
    participant Priv as Privacy Sanitizer & Projection [SYNTHETICALLY_VERIFIED]

    M2->>GW: Submit JudgeRequest (VALIDATION, authorization_id, CandidateArtifactReference)
    GW->>Auth: Verify trusted authorization_id + idempotency slot
    alt Duplicate Replay / Ledger Conflict
        Auth-->>GW: DUPLICATE_REPLAY or JF_LEDGER_CONFLICT [VERIFIED IN SYNTHETIC]
        GW-->>M2: Acknowledgement (REJECTED / RECONCILIATION_REQUIRED)
    else Slot Reserved
        GW-->>M2: JudgeEvaluationAcknowledgement (ACCEPTED / PENDING)
        GW->>Int: verify_synthetic_file_identity (path safety + SHA-256 + FD lstat/fstat)
        GW->>Eval: compute_binary_metrics + verify_metric_consistency + evaluate policy
        Eval->>Priv: Project private JudgeFeedback -> ReleasedValidationFeedback
        Priv-->>GW: Allowlisted coarse status (PASS / FAIL / INCONCLUSIVE, eligible_for_champion_selection)
        M2->>GW: JudgeFeedbackRetrievalRequest
        GW-->>M2: JudgeFeedbackRetrievalResult (zero raw arrays, zero dev holdout leakage)
    end
```

### Diagram 4: Proposed Controlled Artifact Transfer (`DEC-14 Option B` vs Legacy Resolver)

```mermaid
flowchart TD
    Start["Artifact Source Selection\n[DEC-14 OPEN — PROPOSED_NOT_IMPLEMENTED]"]
    Start --> CheckType{"Artifact Lineage Mode\n(Gate A Item 3/10)"}

    CheckType -- "Legacy M1 Historical (18 Pipelines)" --> Legacy["Trusted Historical Resolver (Alternative A)\nRoot-Bounded + Trusted Manifest\nproduction_lineage_eligible=False"]
    CheckType -- "New Campaign Pipeline" --> OptB["DEC-14 Option B Portable Handover\nManifest + Canonical URI\ncampaign/exp/attempt_NNN/pipeline.joblib"]

    Legacy --> Missing{"Provenance or Trusted\nOrigin Absent?"}
    Missing -- "Yes" --> FallbackB["Fail-Closed or Separately Authorized\nAlternative B Quarantine\neligible_for_official_evaluation=False"]
    Missing -- "No" --> Recv["Receiving-Side Independent Verification"]
    OptB --> Recv

    Recv --> PathChk["validate_safe_relative_path & is_link_or_reparse_point\n[SYNTHETICALLY_VERIFIED in artifact_integrity.py]"]
    PathChk --> FDChk["FD Read + Pre/Post (st_dev, st_ino) + SHA-256 & Size Check\n[SYNTHETICALLY_VERIFIED]"]
    FDChk --> OriginChk["Trusted Producer Origin & Runtime Env Pin Check\n(Python 3.11.9, sklearn/xgb/joblib) [PROPOSED Gate D]"]
    OriginChk --> DeserialGate["Explicit Deserialization Authorization\n(Checksum != Safe joblib.load) [PROPOSED]"]
```

### Diagram 5: Independent Validation Authorization & Budget Boundary

```mermaid
sequenceDiagram
    autonumber
    participant Caller as Agent / External Caller
    participant AuthZ as Trusted Authority / Gov Control [PROPOSED]
    participant Ledger as Durable Validation Ledger [SYNTHETIC Pattern / PROPOSED SB-01]
    participant ValEval as Judge Validation Evaluator

    Note over Caller,Ledger: Caller reservation_id (M1/M2) != Trusted Judge authorization_id (F-A27-05)
    Caller->>AuthZ: Request validation authorization for attempt
    AuthZ-->>Caller: Scoped authorization_id (bound to campaign_id, experiment_id, attempt, scope)
    Caller->>Ledger: JudgeRequest(authorization_id, ...)
    Ledger->>Ledger: BEGIN IMMEDIATE -> Check idempotency_key, payload_sha256, capacity
    alt Missing / Untrusted / Revoked Auth or Contradiction (SB-01)
        Ledger-->>Caller: VALIDATION_NOT_AUTHORIZED / REJECTED (fail closed)
    else In-Flight Crash Detected Before Completion
        Ledger-->>Caller: Mark RECONCILIATION_REQUIRED (no blind auto-retry)
    else Authorized & Capacity Available
        Ledger->>ValEval: Execute bounded validation gates (G01..G14 + policy)
        ValEval-->>Ledger: Persist private JudgeFeedback + transition COMPLETED
    end
```

### Diagram 6: Restricted Final Evaluation Separation (`Gate E` — `PROPOSED_NOT_IMPLEMENTED`)

```mermaid
flowchart TB
    subgraph PublicAgent["Unprivileged Zone (M1 / M2 Campaign Space)"]
        Champ["FrozenChampion + FrozenBaseline\n[Contracts in frozen_candidates.py]"]
        FinReq["FinalEvaluationRequest (FINAL scope, 8 fields)\n[Contract in final_evaluation.py]"]
        PubRes["PublicFinalEvaluationResult (12 fields, 4 coarse codes)\n[Contract in final_evaluation.py]"]
    end

    subgraph RestrictedJudge["Isolated Restricted Judge Zone [PROPOSED Gate E / GOV-09]"]
        Guard["Single-Use Final Allowance Ledger & F01 Optimization Closure Check"]
        Holdout["Restricted Final Dataset (final_dataset_identity)\n[ZERO_ACCESS_IN_M3_A23]"]
        Eval22["22 Final Gates (G01..G14 + F01..F08)\nFinalGateResult"]
        PrivRec["PrivateFinalEvaluationRecord (18 fields + Gate A completed_at_utc)\nIsolated Store + DEC-15 Eval MLflow"]
        Proj["SB-01 Guard + SB-02 Redacted Projector"]
    end

    Champ --> FinReq
    FinReq --> Guard
    Guard --> Eval22
    Holdout --> Eval22
    Eval22 --> PrivRec
    PrivRec --> Proj
    Proj --> PubRes
    style Holdout stroke-dasharray: 5 5
    style RestrictedJudge stroke-dasharray: 5 5
```

### Diagram 7: Public Result Retrieval (`SB-01` & `SB-02` Deterministic Precedence — `M3-A10 V1.1`)

```mermaid
flowchart TD
    Req["Public Retrieval Surface Request\n(retrieve_public_final_result / get_approved_reference / inspect_status / replay / export)"]
    Stage1Auth["Stage 1A: Trusted Authorization Check\n[PROPOSED — MANDATORY_RUNTIME_GATE SB-01]"]
    Stage1Guard["Stage 1B: Raw Persistence Contradiction Guard\n(IMP-01..IMP-05 before ordinary table)"]
    AuthFail["P1 Denial: REJECTED / NOT_APPLICABLE / RETRIEVAL_DENIED\ndigest=null, public_result=null, actionable_ref=false"]
    Contra["Contradiction Detected (e.g. IMP-03/04/05)"]
    Imp05Sec{"IMP-05 Interrupted &\nsecondary_proof_available?"}
    SB02True["SB-02: RECONCILIATION_REQUIRED / NOT_APPLICABLE\nFINAL_RESULT_RECONCILIATION_REQUIRED (digest=null, result=null)"]
    SB02False["RECONCILIATION_REQUIRED / UNVERIFIED\nFINAL_RESULT_RECONCILIATION_REQUIRED (digest=null, result=null)"]
    Stage2["Stage 2: Normalized Observation -> RETRIEVAL_DECISION_TABLE_V1.json\n[M3-A10 V1.1 / A10-R02 Verified Spec]"]
    Release["Released Public Terminal Projection\n(4 PublicFinalFeedbackCode values only)"]

    Req --> Stage1Auth
    Stage1Auth -- "Unauthorized" --> AuthFail
    Stage1Auth -- "Authorized" --> Stage1Guard
    Stage1Guard -- "Contradiction" --> Contra
    Contra --> Imp05Sec
    Imp05Sec -- "Yes" --> SB02True
    Imp05Sec -- "No / Other IMP" --> SB02False
    Stage1Guard -- "Clean Normalized State" --> Stage2
    Stage2 --> Release
```

### Diagram 8: Proposed Application Inference Boundary (`PROPOSED_NOT_IMPLEMENTED`)

```mermaid
flowchart LR
    subgraph JudgeApproved["Judge Trusted Registry & Release Boundary [PROPOSED Gate D/E]"]
        PubAppr["PublicFinalEvaluationResult\nverdict=PASS & status=FINAL_APPROVED"]
        PairDig["Verified frozen_pair_digest & artifact_sha256\n(SB-02 ApprovalUsability=USABLE)"]
        VerifiedBin["Integrity-Verified Model Artifact\n(Recomputed SHA-256 + Trusted Root + Deserialized)"]
    end

    subgraph AppLayer["Proposed Clinical / Inference Application [NOT_VERIFIED Locally]"]
        AppCheck["Startup Binding Check\nVerify freeze_id, artifact_id, artifact_sha256, ApprovalUsability"]
        Runtime["Inference Service / UI\n[NOT CLINICALLY VALIDATED]"]
        Blocked["Fail-Closed Reject\nRefuse if WITHHELD, REJECTED, RECONCILIATION_REQUIRED, or Hash Mismatch"]
    end

    PubAppr --> AppCheck
    PairDig --> AppCheck
    VerifiedBin --> AppCheck
    AppCheck -- "All Provenance & Approval Checks Pass" --> Runtime
    AppCheck -- "Any Check Missing / Stale / Mismatched" --> Blocked
```

### Diagram 9: Failure, Rejection & Crash-Recovery Handling

```mermaid
stateDiagram-v2
    [*] --> RESERVED: reserve_operation(idempotency_key, payload_sha256)
    RESERVED --> RUNNING: transition_state(RUNNING)
    RESERVED --> FAILED: transition_state(FAILED, JF_*)
    RUNNING --> COMPLETED: Gates & consistency PASS/FAIL persisted cleanly
    RUNNING --> FAILED: Controlled structural / metric / privacy exception
    RUNNING --> INTERRUPTED: Simulated crash / process drop
    INTERRUPTED --> RECONCILIATION_REQUIRED: assess_operation_recovery() / mark_uncertain_operations()
    RUNNING --> RECONCILIATION_REQUIRED: Restart detects in-flight RUNNING op
    state "Duplicate / Conflict Fence" as Fence
    RESERVED --> Fence: Same key + same payload -> DUPLICATE_REPLAY (no double slot)
    RESERVED --> Fence: Same key + different payload -> JF_LEDGER_CONFLICT (fail closed)
```

### Diagram 10: Remaining Integration Dependency Order (`Gate A` -> `Gate E`)

```mermaid
flowchart TD
    G_A["Gate A: Spec Alignment (A07 V1.1..A10 V1.1, A12)\nSTATUS: CLOSED"]
    R2["WP01 R2 External Paperwork Remediation (BLK-R2-02 / CP03)\nSTATUS: WITHHELD (Waiver or M2 Patch)"]
    M2_WP02["Standalone Agent V6 Residual Fixes (C4..C7)\n(controller SQL 'attempts' bug, registry open_campaign_session, Stage12 test)"]
    M1_A28["M1-A28 Cross-Member Static Check + ml/integration Inspection"]
    DECS["Collective Closure of DEC-14 & DEC-15\nSTATUS: OPEN (PENDING_COLLECTIVE_APPROVAL)"]
    G_B["Gate B: Collective V5 Schema Approval & Step 2.6 Implementation\n(SB-01/02 Runtime, CF-01..CF-13, ITEST-01..18)"]
    G_C["Gate C: Synthetic End-to-End Integration Acceptance\n(Currently WITHHELD)"]
    G_D["Gate D: Official Validation, Alternative A Live Feasibility & GOV-06\nSTATUS: NOT_AUTHORIZED_DEFERRED"]
    G_E["Gate E: Restricted Final Evaluation, Holdout Allowance & GOV-09\nSTATUS: NOT_AUTHORIZED_DEFERRED"]
    App["Application Integration (Post-Approval Model Consumption)\nSTATUS: PROPOSED_NOT_IMPLEMENTED"]

    G_A --> R2
    G_A --> M2_WP02
    R2 --> M1_A28
    G_A --> DECS
    M1_A28 --> G_B
    M2_WP02 --> G_B
    DECS --> G_B
    G_B --> G_C
    G_C --> G_D
    G_D --> G_E
    G_E --> App
```

---

## 6. Security, Privacy & Current Limitations Summary

1. **Privacy & Non-Disclosure:** Public Judge envelopes and `judge_foundation/privacy.py` strictly forbid raw patient IDs, feature values, label vectors, probability vectors, and per-sample errors. Exception messages must pass through `sanitize_exception_message` so malformed array values never leak through Python tracebacks or validation strings.
2. **File-System & Deserialization Risks (`A17-Q06` / `QUAL-02`):** `judge_foundation/artifact_integrity.py` detects reparse/symlink escapes and file swaps via `lstat`/`fstat` `(st_dev, st_ino)` checks, **but** real Windows symlink execution tests were skipped without `SeCreateSymbolicLinkPrivilege` (`QUAL-02`), external post-verification TOCTOU races require OS locks/immutable staging (`GAP-03`), and SHA-256 verification alone never authorizes unsafe `pickle`/`joblib` deserialization.
3. **Reference Library Parity (`QUAL-01`):** Because `numpy`, `scipy`, and `scikit-learn` are not installed in the `ckd-judge` virtual environment, parity with external libraries (especially single-class Average Precision returning `None` vs `sklearn` returning `0.0`) awaits Gate B clean-environment cross-verification.
4. **Pending Cross-Member Approvals:** Neither provisional `v1.0.0` contracts nor synthetic `1.0.0-synthetic` policies represent live Shared V5 (`2.0.0`). Actual cross-member integration starts only after R2 closure, `M1-A28`, `DEC-14`/`DEC-15`, and explicit Gate B approval.
