# JudgeRequest Contract Specification (Provisional Proposal V2)

> **Critical Governance Notice:** A syntactically valid `JudgeRequest` or `InitialCampaignJudgeRequest` **cannot authorize, reserve budget for, or execute an evaluation**. Structural validation is a prerequisite boundary check only.

---

## 1. Provisional Proposal Status
[`contracts/judge_request.py`](../contracts/judge_request.py) defines an **isolated Judge V2 proposal envelope** for Phase 2 — Step 2.5.3. Actual authoritative V4 source inspection remains pending; therefore, this schema must not be represented as the final authoritative shared V4 `JudgeRequest` wire format.

---

## 2. Field Definitions and Constraints

### `JudgeRequest`
| Field | Type | Constraints |
| :--- | :--- | :--- |
| `schema_version` | `SchemaVersion` | Literal `"1.0.0"` (default `"1.0.0"`) |
| `evaluation_id` | `PortableId` | Strict `str`, `1..64`, `^[a-z0-9][a-z0-9_-]*$`, non-reserved Windows name |
| `candidate_reference` | `CandidateArtifactReference` | Nested immutable artifact & execution identity reference |
| `evaluation_scope` | `Literal["VALIDATION"]` | Exact uppercase `"VALIDATION"` only (required, no default) |
| `evaluation_protocol_version` | `PortableId` | Requested protocol version identifier (not proof of support) |
| `authorization_id` | `PortableId` | Opaque authorization record reference |

### `InitialCampaignJudgeRequest`
Subclass of `JudgeRequest` narrowing `candidate_reference` to `InitialCampaignArtifactReference`, enforcing initial campaign attempt bounds `1..2`.

---

## 3. Candidate Identity Derivation
- `JudgeRequest` deliberately omits `campaign_id`, `run_id`, `experiment_id`, `attempt`, and `trial_id` at the request root.
- Candidate identity is derived solely from `candidate_reference.identity` (exposed via `request.candidate_identity()`).
- `evaluation_id` identifies the evaluation request only and never replaces `campaign_id`, `experiment_id`, or `attempt`.

---

## 4. Candidate Reference vs. Authoritative `CandidateResult`
- The agreed eventual interface is expected to embed or bind Member 1's authoritative `CandidateResult`.
- Because actual V4 `CandidateResult` source has not yet been inspected, `candidate_reference` is a temporary typed reference used for isolated proposal development.
- Mapping `CandidateResult` (or extracting `CandidateArtifactReference` from it) remains a required future integration step once V4 source is inspected.

---

## 5. General vs. Initial Campaign Requests
- `JudgeRequest` permits general candidate attempts `1..10000` (`CandidateArtifactReference`).
- `InitialCampaignJudgeRequest` permits only attempts `1..2` (`InitialCampaignArtifactReference`).
- `JudgeRequest` carries a `mode="wrap"` guard preventing corrupted `InitialCampaignJudgeRequest` objects from widening into valid general requests.
- `InitialCampaignJudgeRequest` allows valid general `JudgeRequest` objects with attempts `1..2` to be revalidated into initial requests while rejecting attempts `>= 3`.
- Trusted Judge runtime configuration — not the caller's choice of Python model class — must ultimately select the initial-campaign policy boundary.

---

## 6. Evaluation Scope Restrictions
- Only `"VALIDATION"` is accepted.
- `"FINAL"`, `"TEST"`, `"TRAIN"`, `"DEVELOPMENT"`, `"CV"`, `"validation"`, unknown strings, `None`, and missing scope are rejected.
- Final holdout evaluation requires a separate contract and separate authorization interface in a later assignment.

---

## 7. Authorization Reference Semantics
`authorization_id` is an opaque reference only. Syntactic validity does **not** prove:
- Authorization authenticity or cryptographic integrity.
- Authorization ownership or campaign binding.
- Scope validity or absence of expiry/revocation.
- Evaluation budget availability.
- Permanent optimization closure or candidate eligibility.

Trusted Judge-side runtime checks must resolve and verify the referenced authorization record before any dataset or artifact access occurs.

---

## 8. Optimization Closure Dependency
Under the agreed initial campaign design, optimization runs sequentially with **no intermediate empirical validation feedback**; independent validation may execute **only after permanent optimization closure** is recorded by trusted Judge governance.

---

## 9. Evaluation Budget Dependency
Agreed initial campaign allowances (documented for policy alignment; ledger implementation is deferred):
- 1 dummy logical experiment + up to 12 optimized logical experiments + up to 2 retry executions = **maximum 15 total training executions**.
- Maximum **2 attempts per logical experiment** (M1-V3-002).
- **1 dummy validation** and **up to 3 optimized candidate validations**, with **no automatic substitution or replenishment** of unused evaluation allowances.
- Separate authorization required for final evaluation.

---

## 10. Request Deduplication Dependency
- Two structurally valid `JudgeRequest` objects with different `evaluation_id` values can reference the exact same candidate (`execution_key()`).
- Changing `evaluation_id` does not create a new evaluation allowance; persistent request deduplication and idempotency tracking remain a future authorization-ledger responsibility.

---

## 11. Independent Judge Authority
`JudgeRequest` enforces `extra="forbid"` and rejects all caller-supplied authority or Judge-override fields, including: `is_authorized`, `allow_validation`, `optimization_closed`, `force_evaluation`, `skip_validation`, `override_budget`, `allow_final_test`, `gate_thresholds`, `verdict`, `metric_overrides`, `budget_override`, `decision_threshold_override`, `calibration_override`, `trusted_runtime_context`, `mlflow_credentials`, and `artifact_storage_root`. Supported protocol versions must also be verified by trusted Judge-side policy rather than trusting `evaluation_protocol_version` blindly.

---

## 12. Restricted Data Isolation
`JudgeRequest` rejects caller-supplied `dataset_path`, `holdout_path`, `raw_patient_data`, `patient_ids`, `target_labels`, `predictions`, `probabilities`, `model_object`, and `executable_code`. `artifact_uri` is a validated relative path reference only — never permission to open or load an artifact.

---

## 13. Structural Validation vs. Actual Authorization
`validate_judge_request(request)` and `validate_initial_campaign_judge_request(request)` perform **pure structural revalidation** in memory (type checks, `model_validate`, nested identity/reference binding checks). They perform no filesystem, artifact, dataset, or ledger operations and do not authorize or approve any evaluation.

---

## 14. Boundary Revalidation
All contracts inherit `StrictContract` (`strict=True`, `extra="forbid"`, `frozen=True`, `validate_default=True`, `revalidate_instances="always"`, `allow_inf_nan=False`). No mutable `list`, `dict`, or `set` fields exist. `model_construct` and unvalidated `model_copy` updates are rejected whenever objects cross `model_validate` or either `validate_*_judge_request` helper.

---

## 15. Synthetic JSON Examples

### General `JudgeRequest` (Attempt 3)
```json
{
  "schema_version": "1.0.0",
  "evaluation_id": "eval-003",
  "candidate_reference": {
    "identity": {
      "campaign_id": "campaign-001",
      "run_id": "run-003",
      "experiment_id": "experiment-002",
      "attempt": 3
    },
    "artifact_id": "artifact-003",
    "artifact_uri": "campaign-001/experiment-002/attempt_003/pipeline.joblib",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "evaluation_scope": "VALIDATION",
  "evaluation_protocol_version": "proto-v1",
  "authorization_id": "auth-003"
}
```

### `InitialCampaignJudgeRequest` (Attempt 1)
```json
{
  "schema_version": "1.0.0",
  "evaluation_id": "eval-001",
  "candidate_reference": {
    "identity": {
      "campaign_id": "campaign-001",
      "run_id": "run-001",
      "experiment_id": "experiment-001",
      "attempt": 1
    },
    "artifact_id": "artifact-001",
    "artifact_uri": "campaign-001/experiment-001/attempt_001/pipeline.joblib",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "evaluation_scope": "VALIDATION",
  "evaluation_protocol_version": "proto-v1",
  "authorization_id": "auth-001"
}
```

---

## 16. Implemented Safeguards
- Exact `"VALIDATION"` scope enforcement.
- Rejection of all authority, override, dataset, model, duplicate-identity, and `trial_id` fields.
- Non-relaxable initial campaign attempt bounds `1..2` via `InitialCampaignJudgeRequest` and `validate_initial_campaign_judge_request`.
- Subclass widening protection on `JudgeRequest` (`mode="wrap"`).
- Deep revalidation of nested `CandidateArtifactReference` and `CandidateExecutionIdentity` bindings.
- Static non-leaking error messages in `JudgeRequestValidationError`.

---

## 17. Remaining Runtime Responsibilities
- Persistent authorization ledger lookup (authenticity, scope, expiry, closure, budget).
- Persistent request deduplication across `evaluation_id`s.
- Trusted protocol version registry verification.
- Trusted artifact filesystem verifier (symlink/reparse-point defense, byte-level SHA-256 verification).
- Public `StructuredError` sanitization wrapping Pydantic `ValidationError` internals (D10).
- Canonical hashing serialization format coordination.

---

## 18. V4 Compatibility Questions
- Exact authoritative V4 `JudgeRequest` field names and envelope structure.
- Exact `CandidateResult` schema structure and how `candidate_reference` maps from/to it.
- Legacy mixed-case V4 identifier compatibility adapter requirements.

---

## 19. Member Ownership Boundaries
- **Member 1:** ML training, `CandidateResult`, training provenance, candidate artifact publication, patient-grouped development CV.
- **Member 2:** Authoritative shared schemas, Agent orchestration, campaign optimization, candidate selection workflow.
- **Member 3:** Independent Judge evaluation, evaluation authorization, independent metric verification, gate policy, validation budget enforcement, restricted final holdout governance.
