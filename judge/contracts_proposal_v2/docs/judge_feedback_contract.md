# Private JudgeFeedback Contract Specification (Provisional Proposal V2)

> **Critical Governance Notice:** `JudgeFeedback` and `InitialCampaignJudgeFeedback` are **private Judge-side evaluation records** and are **NOT** Agent-facing responses. Structural validation of this contract **does not independently calculate, derive, or authorize a Judge decision**, approve a champion, or authorize feedback release.

---

## 1. Provisional Proposal Status
[`contracts/judge_feedback.py`](../contracts/judge_feedback.py) defines an **isolated Judge V2 proposal** for Phase 2 — Step 2.5.5. Authoritative V4 shared-contract source inspection remains pending.

---

## 2. Member Ownership Boundaries
- **Member 1:** Model training, `CandidateResult`, training provenance, model artifact publication, development CV metrics.
- **Member 2:** Authoritative shared schemas, Autonomous Agent orchestration, campaign optimization, candidate ranking/selection workflow.
- **Member 3:** Independent Judge evaluation, evaluation authorization, independent metrics verification, gate policy, validation evaluation budgets, feedback-release decisions, restricted final holdout governance.

---

## 3. Private Judge Feedback Purpose
`JudgeFeedback` records the private Judge-side evaluation state for a request that binds to a structurally valid `CandidateArtifactReference`. It is never automatically returned to the Agent, published to an Agent-accessible MLflow experiment, used to suggest hyperparameters, used to reopen optimization, or treated as final holdout approval.

---

## 4. Field Definitions (`JudgeFeedback`)
| Field | Type | Notes |
| :--- | :--- | :--- |
| `schema_version` | `SchemaVersion` | Literal `"1.0.0"` |
| `evaluation_id` | `PortableId` | Evaluation request ID |
| `candidate_reference` | `CandidateArtifactReference` | Bound candidate artifact & identity |
| `evaluation_scope` | `Literal["VALIDATION"]` | Validation scope only |
| `evaluation_protocol_version` | `PortableId` | Protocol version |
| `judge_policy_version` | `PortableId` | Judge policy version |
| `execution_status` | `JudgeExecutionStatus` | `"COMPLETED"`, `"REJECTED"`, or `"FAILED"` |
| `verdict` | `JudgeVerdict` | `"PASS"`, `"FAIL"`, or `"INCONCLUSIVE"` |
| `eligible_for_champion_selection` | `StrictBool` | Champion eligibility flag |
| `metrics_envelope` | `JudgeMetricsEnvelope \| None` | Optional private metrics evidence reference |
| `gate_results` | `tuple[GateResult, ...]` | Immutable sequence of integrity gate results |
| `feedback_codes` | `tuple[JudgeFeedbackCode, ...]` | Non-empty, deduplicated feedback codes |
| `audit_reference` | `PortableId` | Opaque audit record reference |
| `mlflow_run_id` | `PortableId \| None` | Optional Judge tracking run ID |
| `duration_seconds` | `NonNegativeFloat \| None` | Optional finite non-negative duration |

---

## 5. Execution Status Semantics (`JudgeExecutionStatus`)
- `COMPLETED`: Evaluation operation reached a recorded completion state (does **not** imply `PASS`).
- `REJECTED`: Requested evaluation was refused.
- `FAILED`: Evaluation operation encountered an execution failure (does **not** imply empirical model failure).

---

## 6. Verdict Semantics (`JudgeVerdict`)
- `PASS`: All applicable mandatory gates were independently verified as passed (overall derivation deferred).
- `FAIL`: A mandatory gate has a confirmed failure.
- `INCONCLUSIVE`: Evidence is insufficient to establish a successful decision.

---

## 7. Structural Decision Consistency
- **`PASS`:** Requires `execution_status == "COMPLETED"`, non-null `metrics_envelope`, non-empty `gate_results`, `feedback_codes == ("ALL_REQUIRED_GATES_PASSED",)`, no blocking `FAIL`/`INCONCLUSIVE` gates, and at least one blocking `PASS` gate. (Nonblocking warning and tracking-failure coexistence rules require later taxonomy coordination.)
- **`FAIL`:** Requires at least one blocking `FAIL` gate, no `ALL_REQUIRED_GATES_PASSED`, and `eligible_for_champion_selection == False`. Metrics evidence is optional (e.g., pre-evaluation integrity failures).
- **`INCONCLUSIVE`:** Requires no `ALL_REQUIRED_GATES_PASSED`, `eligible_for_champion_selection == False`, and no hidden blocking `FAIL` gate.
- **`REJECTED`:** Requires `metrics_envelope is None`, `eligible_for_champion_selection == False`, and `verdict != "PASS"`.
- **`FAILED`:** Requires `eligible_for_champion_selection == False` and `verdict != "PASS"`.

---

## 8. Champion Eligibility Restrictions
`eligible_for_champion_selection=True` is permitted structurally **only** when `execution_status == "COMPLETED"` and `verdict == "PASS"` (with all `PASS` structural requirements satisfied). `PASS` with `eligible_for_champion_selection=False` is permitted (e.g., dummy baseline).

---

## 9. Dummy Baseline Exclusion Dependency
Because `CandidateArtifactReference` does not include `model_name` or candidate role, actual dummy-baseline exclusion (`DUMMY_BASELINE_NOT_ELIGIBLE`) and champion eligibility enforcement require trusted registry evidence in a later stage.

---

## 10. General and Initial Campaign Policies
- `JudgeFeedback` permits attempts `1..10000`.
- `InitialCampaignJudgeFeedback` narrows `candidate_reference` and `metrics_envelope` to initial-campaign types (`1..2`), with `mode="wrap"` widening protection on `JudgeFeedback` and validated `mode="before"` conversion on `InitialCampaignJudgeFeedback`.
- Trusted campaign configuration (not Python class selection alone) must select the initial-campaign boundary.

---

## 11. Request-to-Feedback Binding
`validate_request_feedback_binding(request, feedback)` and `validate_initial_campaign_request_feedback_binding(request, feedback)` revalidate both objects, compare all 13 shared request-to-candidate fields, and invoke the corresponding request-to-metrics binding validator whenever `metrics_envelope` is present.

---

## 12. Feedback-to-Metrics Binding
When `metrics_envelope` is present on `JudgeFeedback`, all 14 shared fields (`schema_version`, `evaluation_id`, `evaluation_scope`, `evaluation_protocol_version`, `judge_policy_version`, `campaign_id`, `run_id`, `experiment_id`, `attempt`, `artifact_id`, `artifact_uri`, `artifact_sha256`, `provenance_sha256`, `split_manifest_id`) must match exactly.

---

## 13. Gate Collection Consistency
- Non-empty, duplicate-free `feedback_codes` tuple.
- Duplicate-free `gate_results` tuple (by `gate_id`).
- Every non-null `gate.feedback_code` in `gate_results` must appear in `feedback_codes`.
- Aggregate codes do not prove gate evaluation or mandatory-gate coverage; trusted policy must verify completeness later.

---

## 14. Feedback-Code Vocabulary (`JudgeFeedbackCode`)
Provisional 35-code validation-only `Literal` subset. Excludes final-evaluation terminal codes. Retry, continuation, reconciliation, and disclosure rules remain deferred.

---

## 15. Missing Evidence Handling
Pre-evaluation integrity `FAIL`, `REJECTED`, and `FAILED`/`INCONCLUSIVE` records permit `metrics_envelope=None` and `gate_results=()` where consistent with Sections 12–14.

---

## 16. Malformed Request Handling Dependency
`JudgeFeedback` requires a valid `CandidateArtifactReference`. Unbindable or malformed requests without valid candidate identity must use a separate rejection acknowledgement or `StructuredError` contract (deferred to Step 2.5.6 / V4 inspection).

---

## 17. Private vs. Agent-Facing Feedback
`JudgeFeedback` is strictly private to Member 3's Judge side. Agent-facing acknowledgement and authorized feedback retrieval contracts will be implemented separately in Step 2.5.6.

---

## 18. Optimization Closure Dependency
Feedback release to the Agent remains blocked until permanent optimization closure and authorized release checks pass in trusted Judge runtime logic.

---

## 19. Trusted Policy Completeness Dependency
A structurally valid `PASS` does not prove all mandatory gates were evaluated or that `blocking` flags match trusted policy.

---

## 20. Restricted Data Isolation
All prohibited fields (`final_metrics`, `final_test_results`, `holdout_path`, `dataset_path`, `patient_ids`, `raw_patient_data`, `predictions`, `probabilities`, `target_labels`, `model_object`, `raw_exception`, `traceback`, overrides, and arbitrary dicts/lists) are rejected via `extra="forbid"` and strict types.

---

## 21. `StructuredError` Compatibility Dependency
Pydantic `ValidationError` internals may retain raw inputs until the D10 `StructuredError` sanitization layer is implemented after V4 inspection.

---

## 22. Synthetic JSON Examples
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
  "judge_policy_version": "policy-v1",
  "execution_status": "COMPLETED",
  "verdict": "PASS",
  "eligible_for_champion_selection": true,
  "metrics_envelope": {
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
    "evaluation_dataset_identity": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
    "judge_policy_version": "policy-v1",
    "metrics_report_sha256": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
  },
  "gate_results": [
    {
      "gate_id": "G01_SCHEMA",
      "outcome": "PASS",
      "blocking": true,
      "feedback_code": null,
      "safe_context": [{"key": "check_status", "value": "VERIFIED"}],
      "evidence_reference": "ev-001"
    }
  ],
  "feedback_codes": ["ALL_REQUIRED_GATES_PASSED"],
  "audit_reference": "audit-001",
  "mlflow_run_id": "mlflow-run-001",
  "duration_seconds": 1.25
}
```

---

## 23. Implemented Safeguards
- Structural decision, status, eligibility, gate-collection, and 14-field metrics-envelope consistency checks on `JudgeFeedback`.
- `InitialCampaignJudgeFeedback` attempt `1..2` enforcement with `mode="wrap"` widening protection and validated general-to-initial conversion.
- Pure structural boundary and request-to-feedback binding helpers.

---

## 24. Remaining Runtime Responsibilities
- Trusted gate-policy completeness and applicability verification.
- Independent metric computation, empirical gate evaluation, and verdict derivation.
- Persistent authorization, budget, deduplication, audit, and feedback-release ledgers.
- Agent-facing acknowledgement and authorized feedback retrieval contracts (Step 2.5.6).

---

## 25. Previously Identified Semantic Findings (Preserved)
- `M3-MG-001`: Caller-selectable `blocking` status.
- `M3-MG-002`: Unverified gate applicability.
- `M3-MG-003`: Incomplete gate-specific feedback mapping.
- `M3-MG-004`: Potential contradictory safe context.
- `M3-MG-005`: Unverified actual metrics report bytes.
- `M3-MG-006`: Private evidence disclosure risk.

---

## 26. V4 Compatibility Questions
- Exact authoritative V4 `CandidateResult`, `MetricsReport`, `StructuredError`, and `JudgeFeedback` wire formats.
- Per-gate `PASS`/`NOT_APPLICABLE` feedback codes and nonblocking warning coexistence rules.
