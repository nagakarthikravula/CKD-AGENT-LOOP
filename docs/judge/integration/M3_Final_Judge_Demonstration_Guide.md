# CKD Agent Loop — Independent Judge Demonstration & Fallback Guide

- **Document Title:** M3 Final Judge Demonstration Guide
- **Member Identity:** Praveen Kumar — Member 3, Independent Judge Engineer (Virtusa Jatayu Season 6 / Virtusa Jatayuvu)
- **Purpose:** Provide structured offline/live walkthrough scripts for **Demonstration A** (currently verified synthetic Judge capability and structural contract boundaries) and **Demonstration B** (proposed conditional integrated ML -> Agent -> Judge -> Release -> Application workflow), together with a deterministic **Demonstration Fallback Plan** when runtime, integration, network, or authorization barriers apply.
- **Current Applicability:** Scripted walkthrough guide ONLY (`SYNTHETICALLY_VERIFIED` for Demo A's underlying synthetic artifacts; `PROPOSED_NOT_IMPLEMENTED` / `BLOCKED_PENDING_PREREQUISITE` for Demo B). **Per `M3-A23` Section 14, neither demonstration was executed during `M3-A23`.**
- **Source Evidence References:**
  - `M3_A17_1_Independent_Judge_Foundation_Hardening/judge_foundation/synthetic_runner.py`, `configs/synthetic_policy.json`, `deliverables/v2_ev_staging/raw_logs/wp7_synthetic_demo.log`, `wp7_consolidated_pytest.log`
  - `M3_Judge_Contract_Proposal_V2/contracts/*.py`, `reports/step_2_5_8_regression_results.txt`
  - `M3_A12_Collective_GateA_Closure/finalized_deliverables/GATE_A_FORMAL_CLOSURE_RECORD.md`, `GATE_A_SB01_SB02_QUALIFICATION_REGISTER.md`
- **Known Limitations:** Live cross-member integration, genuine CKD dataset evaluation, genuine `.joblib` model loading, official validation, and restricted final evaluation are inactive/unauthorized (`Gate B: OPEN`, `Controlled R2 release: WITHHELD`, `M1-A28: INACTIVE`, historical predictive usage `47` / ceiling `60`, additional fits `0`).
- **Remaining Dependencies:** Gate B Shared V5 approval, `DEC-14` & `DEC-15` closure, `M1-A28`, Gate C/D/E authorizations, and clinical validation before live production Demo B execution.

---

## 1. Demonstration A — Current Independent Judge Capability (`SYNTHETICALLY_VERIFIED` / `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS`)

> **Important Grounding Notice:** Every capability in Demonstration A reflects either preserved historical synthetic test logs (`wp7_synthetic_demo.log` & `wp7_consolidated_pytest.log`) or structural contract validation (`step_2_5_8_regression_results.txt`). Synthetic outputs carry `notice = "SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY"` and `official_judge_verdict = False`.

### Walkthrough Step 1: Candidate Request & Identity Binding (`contracts/judge_request.py`, `contracts/artifact.py`)
- **What to Show:** Show the immutable `6`-field `JudgeRequest` model (`schema_version="1.0.0"`, `evaluation_id`, `candidate_reference`, `evaluation_scope="VALIDATION"`, `evaluation_protocol_version`, `authorization_id`).
- **Key Points for Evaluators:**
  - `StrictContract` enforces `extra="forbid"`, `strict=True`, `frozen=True`, `allow_inf_nan=False`.
  - Unknown escalation fields (`is_authorized`, `force_evaluation`, `override_budget`) fail immediately.
  - `CandidateExecutionIdentity` defines `(campaign_id, experiment_id, attempt)` while keeping `run_id` as session lineage only; `InitialCampaignJudgeRequest` restricts `attempt` to `{1, 2}` and prevents subclass widening.

### Walkthrough Step 2: Validation, Idempotency & Replay Prevention (`judge_foundation/ledger.py`, `ledger_recovery.py`)
- **What to Show:** Using preserved `wp7_synthetic_demo.log` and `synthetic_runner.py`, walk through `SyntheticLedger` reserving operation `"syn_demo_op_001"` under SQLite WAL `BEGIN IMMEDIATE` transactions.
- **Key Points:**
  - Re-submitting the identical `idempotency_key` + `payload_sha256` returns `"DUPLICATE_REPLAY"` without consuming an extra capacity slot (`remaining_capacity: 1`).
  - Re-submitting the same key with a conflicting payload raises `JF_LEDGER_CONFLICT`.
  - An interrupted in-flight run (`INTERRUPTED`) transitions fail-closed via `assess_operation_recovery()` to `"TRANSITIONED_INTERRUPTED_TO_RECONCILIATION"` (`RECONCILIATION_REQUIRED`), blocking unsafe auto-retry.

### Walkthrough Step 3: Artifact Integrity & Path Containment (`judge_foundation/artifact_integrity.py`)
- **What to Show:** Walk through `verify_synthetic_manifest` checking `TrustedArtifactMetadata` (`syn_bundle/metadata.json`, `syn_bundle/payload.bin`).
- **Key Points:**
  - `validate_safe_relative_path` rejects `..`, backslashes, UNC/drive prefixes, Windows ADS (`file.txt:stream`), URI schemes (`file:`), percent-encoding (`%20`), and reserved stems (`CON.txt`, `NUL.json`).
  - `validate_sha256_hex` enforces `\A[a-f0-9]{64}\Z` with `.isascii()`.
  - `read_bounded_file_snapshot` verifies `(st_dev, st_ino)` across pre-`lstat`, `os.open(..., O_RDONLY|O_BINARY|O_NOFOLLOW)`, and post-`fstat`, while explicitly marking `origin_authenticated=False` and `deserialization_authorized=False` (checksum != producer trust or safe `joblib.load`).

### Walkthrough Step 4: Independent Evaluation Boundary, Consistency & Acceptance/Rejection (`metrics.py`, `metric_consistency.py`, `policy.py`)
- **What to Show:** Compare the preserved passing scenario (`overall_outcome: "SYNTHETIC_PASS"`, `rule_dispositions` across `prereq_integrity`, `prereq_consistency`, `syn_max_brier`, `syn_min_ap`, `syn_min_auroc`, `syn_min_specificity`, `syn_beat_dummy_auroc`) against the failing synthetic scenario (`failure_scenario_outcome: "SYNTHETIC_FAIL"`) in `wp7_synthetic_demo.log`.
- **Key Points:**
  - Probabilities are validated strictly in `[0.0, 1.0]` without clipping; labels must be exact ints `{0, 1}` (no `bool` or `float`).
  - `verify_metric_consistency` recomputes all `12` binary metrics at `0.5` and detects confusion-matrix transposition (`[[TN, FP], [FN, TP]]`) using asymmetric 5-sample and 6-sample tests (`A17-Q05`).

### Walkthrough Step 5: Structured Redacted Feedback & Anti-Leakage Controls (`privacy.py`, `contracts/judge_gateway.py`, `final_evaluation.py`)
- **What to Show:** Walk through `SYNTHETIC_FIELD_SCHEMA_SPEC` (`14` strictly typed fields in `privacy.py`) and compare `PrivateFinalEvaluationRecord` (`18` fields) vs `PublicFinalEvaluationResult` (`12` public fields, `4` coarse `PublicFinalFeedbackCode` strings) in `final_evaluation.py`.
- **Key Points:**
  - Any disallowed key (patient IDs, predictions, probabilities, per-sample data, holdout AUROC) is rejected across `49` prohibited public field checks (`tests/test_final_evaluation.py`) and `17` adversarial privacy vectors (`tests/security/test_privacy_and_auth_boundary.py`).
  - Exceptions pass through static `sanitize_exception_message` so malformed input values cannot leak into logs or agent prompts.

### Walkthrough Step 6: Authorization & Governance Boundaries (`contracts/final_evaluation.py`, `GATE_A_SB01_SB02_QUALIFICATION_REGISTER.md`)
- **What to Show:** Explain that passing synthetic verification (`125/126`) and structural validation (`2,134/2,134`) establishes structural and domain readiness inside Member 3's sandbox—it does **not** activate operational Judge evaluation (`Gate B: OPEN`, predictive fits `47/60` closed with `0` extra fits).

---

## 2. Demonstration B — Proposed Final Integrated System (`PROPOSED_NOT_IMPLEMENTED` / `BLOCKED_PENDING_PREREQUISITE`)

> **Conditional Integration Notice:** **Demonstration B describes the target end-to-end architecture ONLY.** Cross-member execution, Shared V5 (`2.0.0`), `DEC-14` binary transfer, `DEC-15` official tracking, official validation (`Gate D`), restricted final evaluation (`Gate E`), and application inference have **NOT** occurred and remain unauthorized during `M3-A23`.

### Proposed End-to-End Stage Flow

1. **ML Training (Member 1 — Gate C/D+):** Member 1 trains candidate pipelines strictly on authorized development folds (`production_lineage_eligible=True` for new campaigns; historical `18` pipelines remain explicitly `production_lineage_eligible=False`), computes canonical provenance digests (`NV1`–`NV8` / `VG1`–`VG11`), and emits manifest metadata without holding private evaluation authority.
2. **Agent Optimization Loop (Member 2 — Gate C+):** Member 2's controller tracks attempts (`(campaign_id, experiment_id, attempt, run_id)`), calls Shared V5 (`2.0.0`) Judge validation interfaces with a distinct trusted `authorization_id` (`SB-01`), and iteratively optimizes hyperparameters strictly from coarse redacted `ReleasedValidationFeedback` (`PASS`/`FAIL`/`INCONCLUSIVE`, `eligible_for_champion_selection`).
3. **Independent Judge Validation & Freeze (Member 3 — Gate D):** Upon receiving an artifact via `DEC-14 Option B` signed manifest verification (`artifact_sha256` + `artifact_size_bytes` recomputed + producer origin verified + explicit deserialization gate), Member 3 verifies consistency (`G01`–`G14`), records `JudgeFeedback` (`DEC-15` isolated evaluation tracking), and validates the frozen champion (`FrozenChampion`) paired with a frozen dummy baseline (`FrozenBaseline`).
4. **Restricted Final Evaluation & Authorized Release (Member 3 — Gate E / `GOV-09`):** Using a single-use final allowance ledger, Member 3 evaluates the frozen champion + baseline once on the isolated restricted holdout dataset (`22` final gates `G01`–`G14` + `F01`–`F08`), stores `PrivateFinalEvaluationRecord` privately, applies **Stage-1 `SB-01`** authorization + raw contradiction checks (`IMP-01`–`IMP-05`), and exposes only `PublicFinalEvaluationResult` + `frozen_pair_digest` when `FINAL_APPROVED` (`ApprovalUsability=USABLE`).
5. **Application Inference (Future Application Layer — Post-Gate E & Clinical Governance):** The clinical/UI inference application reads only the verified public approval (`FINAL_APPROVED`), recomputes `artifact_sha256` against the trusted `frozen_pair_digest` at startup, refuses execution on `WITHHELD`/`RECONCILIATION_REQUIRED`/mismatch, and surfaces explicit non-clinical-validation disclaimers until separate clinical validation completes.

---

## 3. Demonstration Fallback Plan (`WP06` — Section 15)

| Trigger Condition | Immediate Action | Evidence & Materials Presented | Prohibited Actions |
|---|---|---|---|
| **Integration Incomplete (`Gate B/C/E` still open)** | Default cleanly to **Demonstration A** + **Architecture Walkthrough** | Show Architecture Diagrams 1–10 (`M3_Final_Judge_Architecture_Document.md`), `2,134`-item log (`step_2_5_8`), and `125/126` synthetic log (`wp7_consolidated_pytest.log`) | Never simulate or pretend live ML->Agent->Judge communication occurred |
| **Runtime Dependencies Fail (`ckd-judge` or Python unavailable)** | Present **Preserved Artifacts & Static Inspection** | Walk through `wp7_synthetic_demo.log` JSON output (`syn_demo_op_001` pass, `DUPLICATE_REPLAY`, `SYNTHETIC_FAIL`, `RECONCILIATION_REQUIRED`), `configs/synthetic_policy.json`, and `M3_Final_Judge_Documented_Code.md` | Never install ad-hoc packages onto protected environments during evaluation |
| **Internet Connectivity Unavailable** | **100% Offline Readiness** | All Judge documentation, AST code, SQLite WAL synthetic tests, and Mermaid Markdown specs run/display locally without internet or cloud APIs | Never fetch unverified online snippets or alter pinned dependencies |
| **Demo Environment Cannot Be Activated** | Present **Contract & Verification Traceability Packet** | Walk evaluators through `M3_A12` Gate A closure record (`4` hash-bound archives), `M3_A15` `266`-field audit, `M3_A22` R2 screening, and `M3_Final_Judge_Remediation_Inventory.csv` | Never fabricate fresh timestamps or alter historical logs |
| **Required Evaluation Remains Unauthorized (`Gate D/E` locked)** | **Governance Boundary Demonstration** | Demonstrate fail-closed governance refusal: show how missing `authorization_id`, `SB-01` contradiction states (`IMP-05` `SB-02`), and closed `47/60` predictive budget block unauthorized evaluation | Never bypass authorization flags, mock official clinical AUROC, or access real patient files |
