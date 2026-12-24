# Phase 10 Synthetic Validation Feedback Contract

## 1. Status and Contract Isolation

- **Contract constant**: `SYNTHETIC_SELECTION_CONTRACT_VERSION = "1.0.0-synthetic"`
- **Validation policy constant**: `SYNTHETIC_VALIDATION_POLICY_VERSION = "phase10-mock-validation-policy-1.0"`
- **Authoritative scope**: Strictly Agent-local (`agent/selection/models.py`). `shared/schemas.py` remains untouched at provisional V4 (`schema_version = 1.0.0`).
- **Disclaimers**: This schema is a mock-only synthetic placeholder and is **not** Member 3's authoritative production Judge contract.

## 2. SyntheticValidationFeedback Schema

Strict frozen Pydantic model (`extra="forbid"`, `allow_inf_nan=False`, `frozen=True`):

| Field | Type / Constraint | Purpose |
|---|---|---|
| `synthetic_contract_version` | `Literal["1.0.0-synthetic"]` | Identifies provisional mock contract |
| `execution_mode` | `Literal["mock"]` | Fails closed for non-mock values |
| `synthetic` | `Literal[True]` | Explicit synthetic marker |
| `production_approved` | `Literal[False]` | Always `False` in Phase 10 |
| `final_evaluation_performed` | `Literal[False]` | Always `False` in Phase 10 |
| `validation_eval_id` | `StrictStr` (identifier-validated) | Unique evaluation identity |
| `campaign_id` | `StrictStr` (identifier-validated) | Campaign binding |
| `run_id` | `StrictStr` (identifier-validated) | Producer run identity |
| `experiment_id` | `StrictStr` (identifier-validated) | Logical candidate ID |
| `attempt` | `StrictInt` (`>= 1`, `validate_attempt`) | Exact winning attempt number |
| `artifact_id` | `StrictStr` (identifier-validated) | Model artifact ID |
| `artifact_sha256` | 64-hex SHA-256 | Must match persisted candidate artifact digest |
| `provenance_sha256` | 64-hex SHA-256 | Must match persisted candidate provenance digest |
| `dataset_fingerprint` | 64-hex SHA-256 | Must match handover/campaign dataset fingerprint |
| `split_manifest_id` | 64-hex SHA-256 | Must match handover/campaign split manifest digest |
| `handover_digest` | 64-hex SHA-256 | Must match verified `DevelopmentHandoverPackage.handover_digest` |
| `synthetic_validation_policy_version` | `StrictStr` | Must equal snapshot `synthetic_validation_policy_version` |
| `evaluation_status` | `SyntheticEvaluationStatus` (`COMPLETED`, `REJECTED`, `FAILED`, `INTERRUPTED`) | Execution status of synthetic validation |
| `verdict` | `SyntheticValidationVerdict` (`PASS`, `FAIL`, `INCONCLUSIVE`) | Categorical synthetic verdict |
| `eligible_indication` | `StrictBool` | Explicit Judge indication flag |
| `reason_codes` | Non-empty `tuple[StrictStr, ...]` matching `^[A-Z0-9][A-Z0-9_]{1,79}$` | Controlled machine reason codes |
| `synthetic_audit_ref` | `StrictStr` matching `^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$` | Synthetic reference tag |
| `feedback_evidence_digest` | 64-hex SHA-256 | Canonical JSON SHA-256 excluding `feedback_evidence_digest` |

## 3. Canonical Digest Rules

`compute_synthetic_feedback_digest(payload)` serializes all fields except `feedback_evidence_digest` via:

```python
json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
```

> **Security Limitation**: SHA-256 self-digests protect against accidental truncation or post-hoc payload corruption. They do **not** provide cryptographic origin authentication of an external Member 3 Judge service.

## 4. Mock Scenarios (`agent/mocks/selection_judge.py`)

`MockSelectionJudge.evaluate_candidate` deterministically generates valid signed `SyntheticValidationFeedback` objects for scenarios:

- `eligible_pass`: `COMPLETED` + `PASS` + `eligible_indication=True`
- `fail`: `COMPLETED` + `FAIL` + `eligible_indication=False`
- `inconclusive`: `COMPLETED` + `INCONCLUSIVE` + `eligible_indication=False`
- `failed_eval`: `FAILED` + `INCONCLUSIVE` + `eligible_indication=False`
- `interrupted_eval`: `INTERRUPTED` + `INCONCLUSIVE` + `eligible_indication=False`
- `identity_mismatch`: Mismatched `experiment_id`
- `artifact_checksum_mismatch`: Mismatched `artifact_sha256`
- `provenance_mismatch`: Mismatched `provenance_sha256`
- `conflicting_evidence`: Second `FAIL` payload under distinct `validation_eval_id` for conflict tests
