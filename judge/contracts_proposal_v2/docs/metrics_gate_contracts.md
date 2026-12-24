# Metrics Envelope and Gate Result Contracts (Provisional Proposal V2)

> **Policy Notice:** All contracts in [`contracts/metrics_envelope.py`](../contracts/metrics_envelope.py) and [`contracts/gate_result.py`](../contracts/gate_result.py) are **isolated Judge V2 proposal schemas**. Authoritative V4 shared-contract inspection remains pending, and **proposed numerical/empirical gate thresholds remain unapproved**.

---

## 1. Isolated Proposal Status
These modules define Judge-local evidence references and integrity-gate outcomes for Phase 2 — Step 2.5.4. They do **not** implement `MetricsReport`, `ConfusionMatrix`, `CalibrationSummary`, `JudgeFeedback`, or overall verdict aggregation.

---

## 2. Member Ownership Boundaries
- **Member 1:** ML training metrics and training provenance.
- **Member 2:** Authoritative shared schemas (`MetricsReport`, `ConfusionMatrix`, `CalibrationSummary`, `StructuredError`).
- **Member 3:** Independent metric verification, Judge gate outcomes, and evaluation decisions.

---

## 3. Metrics Evidence Envelope Fields (`JudgeMetricsEnvelope`)
| Field | Type | Purpose |
| :--- | :--- | :--- |
| `schema_version` | `SchemaVersion` | Literal `"1.0.0"` |
| `evaluation_id` | `PortableId` | Evaluation request identifier |
| `candidate_reference` | `CandidateArtifactReference` | Bound candidate artifact & execution identity |
| `evaluation_scope` | `Literal["VALIDATION"]` | Exact validation scope only |
| `evaluation_protocol_version` | `PortableId` | Evaluation protocol identifier |
| `evaluation_dataset_identity` | `Sha256Hex` | Provisional 64-char hex dataset identity digest |
| `judge_policy_version` | `PortableId` | Judge policy identifier |
| `metrics_report_sha256` | `Sha256Hex` | Provisional 64-char hex metrics report digest |

---

## 4. Reference-Only Metric Binding Semantics
- `JudgeMetricsEnvelope` contains **no raw metric values**.
- A valid envelope does **not** prove metrics were independently computed, that the report file exists, that digests match real file bytes, or that evaluation was authorized.
- Authoritative generation and canonical serialization rules for `evaluation_dataset_identity` and `metrics_report_sha256` remain pending.

---

## 5. Request-to-Metrics Binding Rules
`validate_request_metrics_binding(request, envelope)` and `validate_initial_campaign_request_metrics_binding(request, envelope)` explicitly revalidate both inputs and compare all **13** shared binding fields:
1. `schema_version`
2. `evaluation_id`
3. `evaluation_scope`
4. `evaluation_protocol_version`
5. `campaign_id`
6. `run_id`
7. `experiment_id`
8. `attempt`
9. `artifact_id`
10. `artifact_uri`
11. `artifact_sha256`
12. `provenance_sha256`
13. `split_manifest_id`

`evaluation_dataset_identity` and `judge_policy_version` are **not** compared against invented request fields; they must later be verified against trusted Judge-side runtime configuration.

---

## 6. General and Initial Campaign Restrictions
- `JudgeMetricsEnvelope` allows attempts `1..10000`; `InitialCampaignJudgeMetricsEnvelope` restricts `candidate_reference` to `InitialCampaignArtifactReference` (`attempt` `1..2`).
- `mode="wrap"` subclass-widening protection prevents corrupted `InitialCampaignJudgeMetricsEnvelope` objects from passing general `JudgeMetricsEnvelope` boundaries.
- `validate_initial_campaign_request_metrics_binding` enforces attempts `1..2` on both request and envelope.

---

## 7. Future Metric Calculation Conventions (Documentation Only)
| Metric | Expected Semantics |
| :--- | :--- |
| AUROC | Binary discrimination |
| Average precision | Precision-recall performance |
| Accuracy | Correct predictions divided by evaluated observations |
| Precision | TP / (TP + FP), when defined |
| Recall | TP / (TP + FN), when defined |
| F1 | Harmonic mean of precision and recall, subject to agreed undefined-value rules |
| Specificity | TN / (TN + FP), when defined |
| Brier score | Mean squared probability error |
| Confusion counts | TN, FP, FN, TP |
| Observation count | Number of evaluated landmark rows |
| Patient count | Number of unique evaluated patients |

Expected evaluation conventions:
- Positive class: `1`; negative class: `0`.
- Initial campaign decision threshold: `0.5`; positive prediction when `probability >= threshold`.
- Confusion matrix ordering: `[[TN, FP], [FN, TP]]`.
- Exact comparison for counts and identifiers; nonfinite probabilities must be rejected.
- Brier score is mathematically defined for valid nonempty single-class observations; calibration method is initially none, and Brier score alone is not a complete calibration assessment.

---

## 8. Undefined Metric Handling Dependencies
- Undefined metric values must **not** silently become zero.
- Single-class AUROC is undefined.
- Exact average precision, F1, precision/recall/specificity zero-denominator handling, and undefined-value serialization conventions require authoritative V4 `MetricsReport` inspection.

---

## 9. Absolute Numerical Tolerance
- Absolute metric comparison tolerance: `1e-6` (`METRIC_ABSOLUTE_TOLERANCE`).
- Relative comparison tolerance: zero (`0`).

---

## 10. Integrity Gate Identifiers (`IntegrityGateId`)
Isolated integrity-gate subset (empirical performance gate IDs are deferred pending policy coordination):
`G01_SCHEMA`, `G02_LINEAGE`, `G03_ARTIFACT`, `G04_PROVENANCE`, `G05_ORIGIN`, `G06_FEATURES`, `G07_DATASET`, `G08_PROTOCOL`, `G09_CONFIGURATION`, `G10_PROBABILITIES`, `G11_AUTHORIZATION`, `G12_LEAKAGE`, `G13_REPRODUCIBILITY`, `G14_METRIC_CONSISTENCY`.

---

## 11. Gate Outcome Definitions (`GateOutcome`)
Exact uppercase literals: `"PASS"`, `"FAIL"`, `"INCONCLUSIVE"`, `"NOT_APPLICABLE"`.

---

## 12. `GateResult` Field Definitions
| Field | Type | Notes |
| :--- | :--- | :--- |
| `gate_id` | `IntegrityGateId` | Individual integrity gate ID |
| `outcome` | `GateOutcome` | Exact uppercase outcome |
| `blocking` | `StrictBool` | Declared blocking flag (verified by trusted policy) |
| `feedback_code` | `GateFeedbackCode \| None` | Provisional nullable code (`None` for `PASS`/`NOT_APPLICABLE`) |
| `safe_context` | `tuple[GateContextEntry, ...]` | Immutable restricted key-value context (default `()`) |
| `evidence_reference` | `PortableId \| None` | Opaque identifier only (not a filesystem path) |

---

## 13. Provisional Feedback-Code Subset (`GateFeedbackCode`)
21 coordinated codes: `ALL_REQUIRED_GATES_PASSED` (aggregate only, rejected on individual `GateResult`), `INVALID_JUDGE_REQUEST`, `UNSUPPORTED_SCHEMA_VERSION`, `CANDIDATE_NOT_SUCCESSFUL`, `ARTIFACT_NOT_FOUND`, `ARTIFACT_INTEGRITY_FAILED`, `ARTIFACT_ORIGIN_UNTRUSTED`, `PROVENANCE_MISMATCH`, `PROVENANCE_INCOMPLETE`, `DATASET_MISMATCH`, `FEATURE_SCHEMA_MISMATCH`, `CONFIGURATION_POLICY_VIOLATION`, `UNSUPPORTED_EVALUATION_PROTOCOL`, `LEAKAGE_DETECTED`, `LEAKAGE_EVIDENCE_INCOMPLETE`, `INVALID_PROBABILITIES`, `UNDEFINED_REQUIRED_METRIC`, `METRIC_MISMATCH`, `GATE_CONFIGURATION_INCOMPLETE`, `VALIDATION_NOT_AUTHORIZED`, `REPRODUCIBILITY_EVIDENCE_INCOMPLETE`.

---

## 14. Nullable Feedback-Code Decision
Because the coordinated taxonomy does not yet provide a complete per-gate `PASS` and `NOT_APPLICABLE` code mapping, `GateResult.feedback_code` provisionally permits `None` for `PASS` and `NOT_APPLICABLE`, while requiring a non-aggregate `GateFeedbackCode` for `FAIL` and `INCONCLUSIVE`. This decision requires future taxonomy coordination.

---

## 15. Safe Context Restrictions
`GateContextEntry` permits only keys `{"evidence_status", "check_status"}` and values `{"AVAILABLE", "MISSING", "VERIFIED", "UNVERIFIED", "MATCHED", "MISMATCHED", "NOT_APPLICABLE"}`. Duplicate context keys within a single `GateResult` are rejected. This restricted vocabulary does not by itself establish complete information-flow security.

---

## 16. Structural Consistency Rules
- `PASS` and `NOT_APPLICABLE` must have `feedback_code is None`.
- `FAIL` and `INCONCLUSIVE` must have a recognized non-aggregate `feedback_code`.
- `ALL_REQUIRED_GATES_PASSED` is rejected on all individual `GateResult` instances.
- Duplicate `safe_context` keys and non-`GateResult` inputs are rejected by `validate_gate_result`.

---

## 17. Trusted Gate Policy Responsibilities
Trusted gate policy (not individual `GateResult` values) must determine: applicable gates, mandatory gates, true `blocking` status (callers cannot use `blocking=False` to bypass mandatory gates), permitted `NOT_APPLICABLE` outcomes, exact gate-to-feedback-code mappings, and required evidence checks.

---

## 18. Private Metrics and Feedback-Release Boundaries
`evaluation_dataset_identity`, `JudgeMetricsEnvelope`, and private raw metrics must **not** be exposed to the Agent prior to the future feedback-release authorization boundary (especially while optimization is open).

---

## 19. Synthetic JSON Examples

### `InitialCampaignJudgeMetricsEnvelope`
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
  "evaluation_dataset_identity": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
  "judge_policy_version": "policy-v1",
  "metrics_report_sha256": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
}
```

### `GateResult`
```json
{
  "gate_id": "G07_DATASET",
  "outcome": "FAIL",
  "blocking": true,
  "feedback_code": "DATASET_MISMATCH",
  "safe_context": [
    {"key": "evidence_status", "value": "AVAILABLE"},
    {"key": "check_status", "value": "MISMATCHED"}
  ],
  "evidence_reference": "ev-dataset-001"
}
```

---

## 20. Implemented Safeguards
- Reference-only `JudgeMetricsEnvelope` and `InitialCampaignJudgeMetricsEnvelope` with widening protection and 13-field request-to-envelope binding validation.
- Strict integrity-gate `GateResult` and `GateContextEntry` contracts with outcome/code/context consistency enforcement and static non-leaking validation errors.

---

## 21. Remaining Runtime Safeguards
- Independent metric computation engine and byte-level `metrics_report_sha256` / `evaluation_dataset_identity` verification.
- Trusted gate policy loader, gate applicability verification, and mandatory-blocking enforcement.
- Persistent authorization and feedback-release ledger.
- Public `StructuredError` sanitization layer (D10).

---

## 22. V4 Compatibility Dependencies
- Authoritative V4 `MetricsReport`, `ConfusionMatrix`, `CalibrationSummary`, and `StructuredError` definitions.
- Undefined metric serialization rules (e.g., `None` vs sentinel vs omitted) and per-gate feedback-code mappings.

---

## 23. Deferred Empirical Gate Thresholds
**Proposed numerical/empirical gate thresholds remain unapproved** (AUROC, recall, specificity, Brier score, baseline comparisons, and generalization gaps are deliberately excluded from active policy in this assignment).

---

## 24. Deferred Verdict Aggregation
Overall `PASS`, `FAIL`, and `INCONCLUSIVE` verdict aggregation and `JudgeFeedback` assembly are deferred to Step 2.5.5 and later authorized stages.
