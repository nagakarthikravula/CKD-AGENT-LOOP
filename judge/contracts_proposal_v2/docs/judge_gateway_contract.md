# Provisional Agent-Facing Judge Gateway Contracts (Judge V2 Proposal)

**Status:** Isolated Provisional Contract Proposal (`M3_Judge_Contract_Proposal_V2`, Step 2.5.6)  
**Authoritative Alignment:** **Not authoritative shared V4 schemas.** Integration into `CKD-AGENT-LOOP` requires explicit Member 2 (Shared-Contract Owner) review and approval.

---

## 1. Purpose and Isolation Boundary

This document specifies the provisional schemas and structural binding validators in `contracts/judge_gateway.py` (`SCHEMA_VERSION = "1.0.0"`). These contracts define the Agent-facing Judge gateway boundary and enforce strict structural separation between:

1. **Evaluation submission acknowledgement** (`JudgeEvaluationAcknowledgement`)
2. **Authorized feedback retrieval request** (`JudgeFeedbackRetrievalRequest`)
3. **Feedback retrieval response envelope** (`JudgeFeedbackRetrievalResult`)
4. **Explicitly released validation decision projection** (`ReleasedValidationFeedback`)

All gateway schemas inherit `StrictContract` (`strict=True`, `extra="forbid"`, `frozen=True`, `validate_default=True`, `revalidate_instances="always"`, `allow_inf_nan=False`).

> **Strict Non-Authorizing Boundary:** Structural validation or binding of any gateway contract does **not** authorize evaluation, reserve or decrement validation budget, deduplicate candidates, verify gate completeness, execute evaluation, close optimization, authorize feedback release, or permit final holdout access.

---

## 2. Architectural Separation Rationale

### 2.1 Why Submission Returns Acknowledgement Instead of Empirical Feedback
Evaluation submission (`JudgeRequest` -> `JudgeEvaluationAcknowledgement`) only confirms that a submission request has been structurally accepted, queued, rejected structurally, or marked for reconciliation. Returning `JudgeFeedback` directly from submission would conflate submission intake with asynchronous evaluation execution, optimization-loop closure, and release authorization, enabling premature Agent feedback leakage.

### 2.2 Why `JudgeFeedback` Remains Judge-Private
`JudgeFeedback` contains Judge-private empirical and forensic detail (`metrics_envelope`, `metrics_report_sha256`, `evaluation_dataset_identity`, `gate_results`, `feedback_codes`, `mlflow_run_id`, and `duration_seconds`). Exposing raw metrics reports, fold scores, gate diagnostics, or fine-grained feedback codes across the Agent gateway during open optimization risks validation overfitting, threshold probing, and leakage. Accordingly, `ReleasedValidationFeedback` is an intentionally minimal, allowlisted projection containing only high-level status, verdict, champion eligibility, policy version, identity lineage, and audit reference.

### 2.3 Why Retrieval Request and Retrieval Result Are Separate
Separating `JudgeFeedbackRetrievalRequest` from `JudgeFeedbackRetrievalResult` distinguishes the Agent's request (identifying the candidate, evaluation protocol, and opaque `authorization_id`) from the Judge gateway's release-gated response (`retrieval_status` and optional `released_feedback`). A `JudgeFeedbackRetrievalRequest` cannot self-assert authorization flags (`release_authorized`, `optimization_closed`, `allow_feedback`, etc.); all extra fields fail closed via `extra="forbid"`.

### 2.4 Validation-Only Scope (`VALIDATION` vs `FINAL`)
Every gateway contract pins `evaluation_scope: Literal["VALIDATION"]`. `"FINAL"`, `"TEST"`, `"TRAIN"`, or any non-`VALIDATION` scope is unconditionally rejected at schema validation and cross-contract binding boundaries. Gateway contracts never authorize or represent final holdout evaluation access.

---

## 3. Contract Specifications and Field Definitions

### 3.1 `JudgeEvaluationAcknowledgement` and `InitialCampaignJudgeEvaluationAcknowledgement`
- `schema_version`: `SchemaVersion = "1.0.0"`
- `evaluation_id`: `PortableId`
- `candidate_reference`: `CandidateArtifactReference` (`InitialCampaignArtifactReference` on initial subclass)
- `evaluation_scope`: `Literal["VALIDATION"]`
- `evaluation_protocol_version`: `PortableId`
- `acknowledgement_status`: `AcknowledgementStatus = Literal["ACCEPTED", "PENDING", "REJECTED", "RECONCILIATION_REQUIRED"]`
- `audit_reference`: `PortableId`

Contains no empirical feedback, verdict, metrics, gate results, or eligibility fields.

### 3.2 `JudgeFeedbackRetrievalRequest` and `InitialCampaignJudgeFeedbackRetrievalRequest`
- `schema_version`: `SchemaVersion = "1.0.0"`
- `evaluation_id`: `PortableId`
- `candidate_reference`: `CandidateArtifactReference` (`InitialCampaignArtifactReference` on initial subclass)
- `evaluation_scope`: `Literal["VALIDATION"]`
- `evaluation_protocol_version`: `PortableId`
- `authorization_id`: `PortableId` (opaque identifier; schema does not verify caller authority, credentials, or optimization closure)

Prohibits caller-supplied authority or bypass flags (`optimization_closed`, `release_authorized`, `allow_feedback`, `force_release`, `override_policy`, `allow_final_test`, `ignore_budget`, `is_authorized`), raw file paths, raw metrics, and raw credentials via `extra="forbid"`.

### 3.3 `ReleasedValidationFeedback` and `InitialCampaignReleasedValidationFeedback`
Allowlisted released decision projection omitting all Judge-private telemetry:
- `schema_version`: `SchemaVersion = "1.0.0"`
- `evaluation_id`: `PortableId`
- `candidate_reference`: `CandidateArtifactReference` (`InitialCampaignArtifactReference` on initial subclass)
- `evaluation_scope`: `Literal["VALIDATION"]`
- `evaluation_protocol_version`: `PortableId`
- `judge_policy_version`: `PortableId`
- `execution_status`: `JudgeExecutionStatus = Literal["COMPLETED", "REJECTED", "FAILED"]`
- `verdict`: `JudgeVerdict = Literal["PASS", "FAIL", "INCONCLUSIVE"]`
- `eligible_for_champion_selection`: `StrictBool`
- `audit_reference`: `PortableId`

Explicitly omits `metrics_envelope`, `gate_results`, `feedback_codes`, `mlflow_run_id`, `duration_seconds`, `evaluation_dataset_identity`, `metrics_report_sha256`, fold scores, dataset fingerprints, and exception traces.

#### Decision Consistency Invariants (`_validate_decision_consistency`)
1. `REJECTED` and `FAILED` `execution_status` values must never carry `verdict == "PASS"` or `eligible_for_champion_selection == True`.
2. `FAIL` and `INCONCLUSIVE` `verdict` values must never carry `eligible_for_champion_selection == True`.
3. `eligible_for_champion_selection == True` requires `execution_status == "COMPLETED"` and `verdict == "PASS"`.
4. `execution_status == "COMPLETED"` and `verdict == "PASS"` with `eligible_for_champion_selection == False` is **explicitly allowed** so non-eligible passes (such as dummy baseline evaluations or policy-ineligible candidates) remain representable without conflating validation integrity pass with champion promotion eligibility.

### 3.4 `JudgeFeedbackRetrievalResult` and `InitialCampaignJudgeFeedbackRetrievalResult`
- `schema_version`: `SchemaVersion = "1.0.0"`
- `evaluation_id`: `PortableId`
- `candidate_reference`: `CandidateArtifactReference` (`InitialCampaignArtifactReference` on initial subclass)
- `evaluation_scope`: `Literal["VALIDATION"]`
- `evaluation_protocol_version`: `PortableId`
- `retrieval_status`: `RetrievalStatus = Literal["PENDING", "RELEASED", "WITHHELD", "REJECTED", "RECONCILIATION_REQUIRED"]`
- `released_feedback`: `ReleasedValidationFeedback | None = None` (`InitialCampaignReleasedValidationFeedback | None = None` on initial subclass)
- `audit_reference`: `PortableId`

#### Retrieval Consistency Invariants (`_validate_retrieval_consistency`)
- When `retrieval_status == "RELEASED"`: `released_feedback` must be non-null and must match all 13 shared evaluation, protocol, and candidate lineage fields on the enclosing `JudgeFeedbackRetrievalResult` (`schema_version`, `evaluation_id`, `evaluation_scope`, `evaluation_protocol_version`, `campaign_id`, `run_id`, `experiment_id`, `attempt`, `artifact_id`, `artifact_uri`, `artifact_sha256`, `provenance_sha256`, `split_manifest_id`).
- When `retrieval_status` is `PENDING`, `WITHHELD`, `REJECTED`, or `RECONCILIATION_REQUIRED`: `released_feedback` must be `None`.

---

## 4. Vocabularies

- **`AcknowledgementStatus`**: `ACCEPTED`, `PENDING`, `REJECTED`, `RECONCILIATION_REQUIRED`
- **`RetrievalStatus`**: `PENDING`, `RELEASED`, `WITHHELD`, `REJECTED`, `RECONCILIATION_REQUIRED`
- Reused from `contracts.judge_feedback`:
  - **`JudgeExecutionStatus`**: `COMPLETED`, `REJECTED`, `FAILED`
  - **`JudgeVerdict`**: `PASS`, `FAIL`, `INCONCLUSIVE`

---

## 5. Revalidation and Cross-Contract Binding Rules

### 5.1 Model Revalidation Helpers
- `validate_evaluation_acknowledgement` / `validate_initial_campaign_evaluation_acknowledgement`
- `validate_feedback_retrieval_request` / `validate_initial_campaign_feedback_retrieval_request`
- `validate_released_validation_feedback` / `validate_initial_campaign_released_validation_feedback`
- `validate_feedback_retrieval_result` / `validate_initial_campaign_feedback_retrieval_result`

Non-matching object types raise `JudgeGatewayValidationError` with static, non-leaking error messages (never echoing caller input payloads). Nested `candidate_reference` bindings are always re-checked via `validate_artifact_identity_binding` / `validate_initial_campaign_artifact_binding`.

### 5.2 Submission & Retrieval Cross-Contract Binding
- `validate_request_acknowledgement_binding(request, acknowledgement)` and `validate_initial_campaign_request_acknowledgement_binding(...)`: revalidate both `JudgeRequest` and `JudgeEvaluationAcknowledgement`, then enforce exact equality on all 13 shared evaluation, protocol, and candidate lineage fields.
- `validate_retrieval_request_result_binding(retrieval_request, retrieval_result)` and `validate_initial_campaign_retrieval_request_result_binding(...)`: revalidate both retrieval models and enforce exact equality on the 13 shared fields.

### 5.3 Private-to-Released Correspondence
- `validate_private_released_feedback_binding(private_feedback, released_feedback)` and `validate_initial_campaign_private_released_feedback_binding(...)`:
  1. Independently revalidate `JudgeFeedback` (including all private gate/metrics/feedback invariants) and `ReleasedValidationFeedback` (including decision invariants).
  2. Enforce exact correspondence on the 13 shared candidate/envelope fields plus `judge_policy_version`, `execution_status`, `verdict`, `eligible_for_champion_selection`, and `audit_reference`.
  3. Return `None` without mutating inputs, constructing projections, or authorizing release.

---

## 6. Initial Campaign Enforcement & Subclass Widening Protection

- Every `InitialCampaign*` gateway subclass specializes `candidate_reference` to `InitialCampaignArtifactReference` (`attempt` restricted to `1` or `2`). `InitialCampaignJudgeFeedbackRetrievalResult` additionally specializes `released_feedback` to `InitialCampaignReleasedValidationFeedback | None`.
- Every general gateway parent model implements a `@model_validator(mode="wrap")` guard that revalidates `InitialCampaign*` instances under their strict subclass before general validation runs, preventing unvalidated or `model_construct`-corrupted initial instances from widening silently (`attempt >= 3`) when passed to a general boundary (including nested `released_feedback` inside `JudgeFeedbackRetrievalResult`).
- Every `InitialCampaign*` subclass implements a `@model_validator(mode="before")` conversion bridge accepting validated general parent instances (`type(data) is GeneralParent`) and revalidating them under initial-campaign bounds via `validated.model_dump()`.
- JSON serialization does not preserve Python subclass tags (`type erasure`): callers requiring initial-campaign bounds on JSON deserialization must target `InitialCampaign*.model_validate_json(...)` or the `validate_initial_campaign_*` helpers.

---

## 7. Preserved Governance & Policy Requirements

The gateway contracts uphold these Phase 2 / Step 2.5.6 governance commitments:
1. **No direct empirical feedback on submission:** Intake yields operational `AcknowledgementStatus` only.
2. **Release gating outside schemas:** `PENDING`, `WITHHELD`, `REJECTED`, and `RECONCILIATION_REQUIRED` allow the runtime gateway to withhold feedback whenever authorization, optimization closure, or reconciliation fails.
3. **Allowlisted decision projection only:** `ReleasedValidationFeedback` suppresses private metrics, fold values, gate diagnostics, and dataset hashes.
4. **Dummy baseline & non-champion pass preservation:** `verdict == "PASS"` with `eligible_for_champion_selection == False` remains structurally representable while promotion eligibility gating stays in Judge runtime policy.
5. **No `FINAL` scope:** Holdout evaluation stays structurally isolated from Agent-facing gateway models.

---

## 8. Preserved Open Engineering Findings and Gateway Alignment Status

Existing upstream findings preserved unchanged from prior steps:
- **`M3-MG-001` .. `M3-MG-006`**: Metrics envelope and gate comparison / tolerance / schema alignment dependencies carried from Step 2.5.4.
- **`M3-JF-003`**: Conditional runtime consistency between Judge execution status, gate completeness, and metrics presence beyond static structural rules.
- **`M3-JF-004`**: Pending authoritative shared V4 schema reconciliation against `CKD-AGENT-LOOP` for field naming, canonical URIs, and error taxonomies.
- **`M3-JF-007`**: Runtime enforcement of candidate deduplication, validation budget reservation, optimization closure, and release authorization outside Pydantic contracts.

New gateway findings identified in Step 2.5.6:
- **`M3-GW-001`** *(Informational / Future Integration)*: Gateway models assume opaque `PortableId` for `authorization_id` and `audit_reference`; actual cryptographic or signed-token format verification, caller principal binding, and optimization-closure verification remain deferred to Member 3 gateway service implementation and Member 2 V4 alignment.

No blocking structural defects remain in `contracts/judge_gateway.py`.

---

## 9. Synthetic JSON Examples

### 9.1 `JudgeEvaluationAcknowledgement`
```json
{
  "schema_version": "1.0.0",
  "evaluation_id": "eval_synth_01",
  "candidate_reference": {
    "identity": {
      "campaign_id": "camp_synth_01",
      "run_id": "run_synth_01",
      "experiment_id": "exp_synth_01",
      "attempt": 1
    },
    "artifact_id": "art_synth_01",
    "artifact_uri": "camp_synth_01/exp_synth_01/attempt_001/pipeline.joblib",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "evaluation_scope": "VALIDATION",
  "evaluation_protocol_version": "proto_v1",
  "acknowledgement_status": "ACCEPTED",
  "audit_reference": "audit_synth_01"
}
```

### 9.2 `JudgeFeedbackRetrievalRequest`
```json
{
  "schema_version": "1.0.0",
  "evaluation_id": "eval_synth_01",
  "candidate_reference": {
    "identity": {
      "campaign_id": "camp_synth_01",
      "run_id": "run_synth_01",
      "experiment_id": "exp_synth_01",
      "attempt": 1
    },
    "artifact_id": "art_synth_01",
    "artifact_uri": "camp_synth_01/exp_synth_01/attempt_001/pipeline.joblib",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "evaluation_scope": "VALIDATION",
  "evaluation_protocol_version": "proto_v1",
  "authorization_id": "auth_retrieve_01"
}
```

### 9.3 `ReleasedValidationFeedback`
```json
{
  "schema_version": "1.0.0",
  "evaluation_id": "eval_synth_01",
  "candidate_reference": {
    "identity": {
      "campaign_id": "camp_synth_01",
      "run_id": "run_synth_01",
      "experiment_id": "exp_synth_01",
      "attempt": 1
    },
    "artifact_id": "art_synth_01",
    "artifact_uri": "camp_synth_01/exp_synth_01/attempt_001/pipeline.joblib",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "evaluation_scope": "VALIDATION",
  "evaluation_protocol_version": "proto_v1",
  "judge_policy_version": "policy_v1",
  "execution_status": "COMPLETED",
  "verdict": "PASS",
  "eligible_for_champion_selection": true,
  "audit_reference": "audit_synth_01"
}
```

### 9.4 `JudgeFeedbackRetrievalResult` (`RELEASED` and `WITHHELD`)
```json
{
  "schema_version": "1.0.0",
  "evaluation_id": "eval_synth_01",
  "candidate_reference": {
    "identity": {
      "campaign_id": "camp_synth_01",
      "run_id": "run_synth_01",
      "experiment_id": "exp_synth_01",
      "attempt": 1
    },
    "artifact_id": "art_synth_01",
    "artifact_uri": "camp_synth_01/exp_synth_01/attempt_001/pipeline.joblib",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "evaluation_scope": "VALIDATION",
  "evaluation_protocol_version": "proto_v1",
  "retrieval_status": "RELEASED",
  "released_feedback": {
    "schema_version": "1.0.0",
    "evaluation_id": "eval_synth_01",
    "candidate_reference": {
      "identity": {
        "campaign_id": "camp_synth_01",
        "run_id": "run_synth_01",
        "experiment_id": "exp_synth_01",
        "attempt": 1
      },
      "artifact_id": "art_synth_01",
      "artifact_uri": "camp_synth_01/exp_synth_01/attempt_001/pipeline.joblib",
      "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
    },
    "evaluation_scope": "VALIDATION",
    "evaluation_protocol_version": "proto_v1",
    "judge_policy_version": "policy_v1",
    "execution_status": "COMPLETED",
    "verdict": "PASS",
    "eligible_for_champion_selection": true,
    "audit_reference": "audit_synth_01"
  },
  "audit_reference": "audit_synth_01"
}
```
```json
{
  "schema_version": "1.0.0",
  "evaluation_id": "eval_synth_01",
  "candidate_reference": {
    "identity": {
      "campaign_id": "camp_synth_01",
      "run_id": "run_synth_01",
      "experiment_id": "exp_synth_01",
      "attempt": 1
    },
    "artifact_id": "art_synth_01",
    "artifact_uri": "camp_synth_01/exp_synth_01/attempt_001/pipeline.joblib",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "evaluation_scope": "VALIDATION",
  "evaluation_protocol_version": "proto_v1",
  "retrieval_status": "WITHHELD",
  "released_feedback": null,
  "audit_reference": "audit_synth_01"
}
```
