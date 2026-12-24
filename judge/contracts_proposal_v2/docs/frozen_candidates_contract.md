# Provisional Frozen Champion and Frozen Baseline Contracts (Judge V2 Proposal)

**Status:** Isolated Provisional Contract Proposal (`M3_Judge_Contract_Proposal_V2`, Phase 2 — Step 2.5.7)  
**Authoritative Alignment:** **Not authoritative shared V4 schemas.** Integration into `CKD-AGENT-LOOP` requires explicit Member 1 and Member 2 verification and approval.

> **Explicit Non-Operational Boundary:** Structural validation or cross-contract binding of `FrozenChampion`, `FrozenBaseline`, or their initial-campaign specializations does **not** perform candidate selection, execute ranking, authorize or persist an operational freeze, verify artifact or provenance bytes, confirm optimization closure, or authorize final holdout evaluation.

---

## 1. Assignment Scope

`contracts/frozen_candidates.py` defines immutable, strict Pydantic structural claims representing a frozen champion (`FrozenChampion`) and frozen comparison baseline (`FrozenBaseline`) candidate prior to independent final holdout evaluation governance. Only schema validation and pure in-memory boundary validators are implemented; scheduling, ranking, persistence, registry lookups, and runtime authorization remain out of scope.

---

## 2. Governing Architecture & Campaign Selection Policy

The contracts preserve the agreed initial-campaign operational rules (governed in runtime outside Pydantic schemas):
- 1 dummy logical experiment + up to 12 optimized logical experiments + up to 2 additional retry executions = maximum **15 total training executions**.
- Maximum **2 attempts** per logical experiment (`attempt` 1 or 2), executed sequentially.
- **Zero empirical validation feedback** during active optimization; **permanent optimization closure** before independent empirical validation.
- Independent validation shortlist of **1 dummy baseline** + up to **3 optimized candidates**, with no adaptive replacement and no transfer of unused validation allowance.
- **Champion selection rule:** Restricted to eligible optimized candidates (`eligible_for_champion_selection=True`). The dummy baseline is never eligible for champion selection. If no eligible champion exists, the campaign must terminate cleanly without manufacturing a frozen champion.

### 2.1 Deterministic Champion Ranking Order (Preserved Policy Reference)
1. Full-precision development OOF AUROC (descending).
2. Average precision (descending).
3. Brier score (ascending).
4. Recall (descending).
5. Fold AUROC population standard deviation (ascending).
6. `experiment_id` lexical order (ascending).

Undefined primary AUROC disqualifies a candidate from ranking; secondary undefined handling follows approved policy without tolerance-based ranking. Final holdout metrics must never be used for champion selection. `selection_policy_version` identifies the policy identifier claimed by the record; it does not verify that ranking executed correctly.

---

## 3. Existing Contract Dependencies

`contracts/frozen_candidates.py` directly reuses without duplication:
- From `contracts/common.py`: `StrictContract`, `SchemaVersion` (`Literal["1.0.0"]`), `PortableId`, `Sha256Hex`, `Probability`.
- From `contracts/identity.py`: `CandidateExecutionIdentity`, `InitialCampaignExecutionIdentity`.
- From `contracts/artifact.py`: `CandidateArtifactReference`, `InitialCampaignArtifactReference`, `validate_artifact_identity_binding`, `validate_initial_campaign_artifact_binding`.
- From `contracts/judge_feedback.py`: `JudgeFeedback`, `InitialCampaignJudgeFeedback`, `validate_judge_feedback`, `validate_initial_campaign_judge_feedback`.
- From `contracts/judge_gateway.py`: `ReleasedValidationFeedback`, `InitialCampaignReleasedValidationFeedback`, `validate_released_validation_feedback`, `validate_initial_campaign_released_validation_feedback`.

---

## 4. `FrozenChampion` Field Definitions

Inherits `StrictContract` (`strict=True`, `extra="forbid"`, `frozen=True`, `validate_default=True`, `revalidate_instances="always"`, `allow_inf_nan=False`). All fields except `schema_version` are required:

| Field | Type | Default / Requirement |
|---|---|---|
| `schema_version` | `SchemaVersion` | Default `"1.0.0"` |
| `freeze_id` | `PortableId` | Required |
| `candidate_reference` | `CandidateArtifactReference` | Required |
| `dataset_fingerprint` | `Sha256Hex` | Required |
| `training_protocol_version` | `PortableId` | Required |
| `development_protocol_version` | `PortableId` | Required |
| `validation_protocol_version` | `PortableId` | Required |
| `validation_evaluation_id` | `PortableId` | Required |
| `judge_policy_version` | `PortableId` | Required |
| `selection_policy_version` | `PortableId` | Required |
| `decision_threshold` | `Probability` | Required |
| `frozen_at_utc` | `FrozenUtcTimestamp` | Required |

Prohibits caller authority flags, private `JudgeFeedback`, metrics envelopes, gate results, model bytes/objects, filesystem handles, and final holdout data via `extra="forbid"`.

---

## 5. `FrozenBaseline` Field Definitions

Inherits `StrictContract`. All fields except `schema_version` are required:

| Field | Type | Default / Requirement |
|---|---|---|
| `schema_version` | `SchemaVersion` | Default `"1.0.0"` |
| `baseline_freeze_id` | `PortableId` | Required |
| `candidate_reference` | `CandidateArtifactReference` | Required |
| `dataset_fingerprint` | `Sha256Hex` | Required |
| `training_protocol_version` | `PortableId` | Required |
| `development_protocol_version` | `PortableId` | Required |
| `validation_protocol_version` | `PortableId` | Required |
| `validation_evaluation_id` | `PortableId` | Required |
| `judge_policy_version` | `PortableId` | Required |
| `decision_threshold` | `Probability` | Required |
| `frozen_at_utc` | `FrozenUtcTimestamp` | Required |

Intentionally omits `eligible_for_champion_selection`, `selection_policy_version`, and caller-supplied `model_name`/`model_role` strings (prohibited by `extra="forbid"`). The provisional expected baseline role is the approved dummy-prior baseline, subject to Member 1 / Member 2 authoritative model-role vocabulary verification.

---

## 6. Nested vs Flattened Lineage Representation

Earlier V2 notes listed `campaign_id`, `run_id`, `experiment_id`, `attempt`, `artifact_id`, `artifact_uri`, `artifact_sha256`, `provenance_sha256`, and `split_manifest_id` as top-level logical attributes. This proposal normalizes all nine into the nested `candidate_reference: CandidateArtifactReference` (`candidate_reference.identity.*` + `candidate_reference.*`) without duplicating top-level keys, guaranteeing single-source lineage consistency and canonical URI enforcement across all Judge V2 contracts. Authoritative V4 wire-format compatibility (nested vs flattened projection) remains pending Member 2 alignment.

---

## 7. Initial Campaign Specializations

- **`InitialCampaignFrozenChampion`** and **`InitialCampaignFrozenBaseline`**:
  - Specialize `candidate_reference` to `InitialCampaignArtifactReference` (`attempt` restricted to `1` or `2`).
  - Specialize `decision_threshold` to `InitialCampaignDecisionThreshold` (exact `0.5`).
  - General contracts (`FrozenChampion`, `FrozenBaseline`) retain `attempt` `1..10000` and `Probability` `0.0..1.0`.

---

## 8. Strict UTC Timestamp Format (`FrozenUtcTimestamp`)

Format: `YYYY-MM-DDTHH:MM:SSZ` (exact 20 ASCII characters). Enforces valid Gregorian calendar dates (including leap-year rules), hour `00..23`, minute `00..59`, second `00..59`, uppercase `Z`, and zero padding. Rejects leading/trailing whitespace, lowercase `z`, offsets (`+00:00`/`-05:00`), naive/space-separated formats, fractional seconds, leap seconds (`:60`), integers, `None`, and Python `datetime` objects, with no automatic current-time default and no comparison against the system clock. Valid syntax claims a timestamp; it does not authenticate trusted time or chronology.

---

## 9–10. Decision Threshold Rules

- **General contracts (`Probability`):** Finite `float` in `[0.0, 1.0]` inclusive (`strict=True, allow_inf_nan=False`), rejecting booleans, strings, `NaN`, `+inf`, `-inf`, `< 0.0`, and `> 1.0` without rounding, normalization, or clamping.
- **Initial campaign specializations (`InitialCampaignDecisionThreshold`):** Enforces exact numeric equality `value == 0.5` (`INITIAL_CAMPAIGN_DECISION_THRESHOLD`) with zero tolerance (`math.nextafter(0.5, ...)` is rejected). Structural threshold equality does not prove that training or validation actually used `0.5`.

---

## 11. Immutable Model Behavior

All models inherit `StrictContract`: instances and nested sub-models (`candidate_reference`, `identity`) are frozen against attribute mutation (`ValidationError`), reject unknown fields (`extra="forbid"`), and disallow `NaN`/`inf`, mutable containers, and `Any` fields. `model_construct` and `model_copy(update=...)` are never treated as trusted validation operations; explicit `validate_*` boundary helpers revalidate completely.

---

## 12–15. Cross-Contract Binding & Correspondence Rules

### 12. Champion Private-Feedback Binding (`validate_champion_validation_binding` / `validate_initial_campaign_champion_validation_binding`)
Revalidates both `FrozenChampion` and `JudgeFeedback` (`InitialCampaign*` variants for initial helper), verifies exact agreement on all **13 shared fields** (Section 16), and requires `evaluation_scope == "VALIDATION"`, `execution_status == "COMPLETED"`, `verdict == "PASS"`, and `eligible_for_champion_selection is True`.

### 13. Baseline Private-Feedback Binding (`validate_baseline_validation_binding` / `validate_initial_campaign_baseline_validation_binding`)
Revalidates both `FrozenBaseline` and `JudgeFeedback`, verifies the same **13 shared fields**, and requires `evaluation_scope == "VALIDATION"`, `execution_status == "COMPLETED"`, `eligible_for_champion_selection is False`, and `metrics_envelope is not None`. Structurally permits any valid `verdict` (`PASS`, `FAIL`, `INCONCLUSIVE`) because a dummy baseline need not pass optimized-candidate performance gates to act as a benchmark; `REJECTED` and `FAILED` are rejected. **Important:** Structural binding with `COMPLETED` + non-null metrics does **not** implement the future trusted baseline usability policy (e.g., disqualifying invalid probabilities, unusable metrics, or integrity failures).

### 14. Released Feedback Correspondence (`validate_champion_released_feedback_binding` / `validate_initial_campaign_champion_released_feedback_binding`)
Revalidates both `FrozenChampion` and `ReleasedValidationFeedback`, verifies the **13 shared fields**, and requires `evaluation_scope == "VALIDATION"`, `execution_status == "COMPLETED"`, `verdict == "PASS"`, and `eligible_for_champion_selection is True`. Does not authorize final evaluation, freeze persistence, or replace private `JudgeFeedback` verification. No released-feedback-only baseline helper is defined because baseline usability inspection depends on private evidence omitted from `ReleasedValidationFeedback`.

### 15. Champion and Baseline Pair Validation (`validate_frozen_candidate_pair` / `validate_initial_campaign_frozen_candidate_pair`)
Revalidates both freeze records and enforces:
- **Exact agreement on 9 shared fields:** `schema_version`, `campaign_id`, `dataset_fingerprint`, `split_manifest_id`, `training_protocol_version`, `development_protocol_version`, `validation_protocol_version`, `judge_policy_version`, `decision_threshold`.
- **Distinctness on 7 identity/artifact/evaluation/freeze fields:** `logical_key()` `(campaign_id, experiment_id)`, `execution_key()` `(campaign_id, experiment_id, attempt)`, `artifact_id`, `artifact_uri`, `artifact_sha256`, `validation_evaluation_id`, and `freeze_id` vs `baseline_freeze_id`.
- **Explicitly permitted differences:** Different or equal `run_id`, different or equal `frozen_at_utc`, and equal or unequal `provenance_sha256`.

---

## 16–17. Exact Binding Inventory & Deferred Verification Classification

1. **Structurally validated only (freeze models):** `freeze_id`, `baseline_freeze_id`, `frozen_at_utc`, `dataset_fingerprint`, `training_protocol_version`, `development_protocol_version`, `selection_policy_version`, `decision_threshold`.
2. **Directly cross-bound to `JudgeFeedback` / `ReleasedValidationFeedback` (13 fields):** `schema_version`, `campaign_id`, `run_id`, `experiment_id`, `attempt`, `artifact_id`, `artifact_uri`, `artifact_sha256`, `provenance_sha256`, `split_manifest_id`, `validation_evaluation_id == evaluation_id`, `validation_protocol_version == evaluation_protocol_version`, `judge_policy_version`.
3. **Pairwise compared between `FrozenChampion` and `FrozenBaseline`:** 9 agreed fields + 7 distinctness invariants (Section 15).
4. **Deferred to trusted runtime registries & V4 integration:** Training dataset fingerprint vs actual dataset, training/development protocol authenticity, decision threshold used in training/validation, selection policy ranking execution, model family/dummy role proof, timestamp clock authenticity, physical artifact & provenance byte hashing, and optimization closure.

---

## 18–22. Corruption Safeguards, JSON Type Erasure, and Error Boundaries

- **Nested corruption safeguards:** General parent classes define `@model_validator(mode="wrap")` (`_prevent_unsafe_champion_widening`, `_prevent_unsafe_baseline_widening`) calling `InitialCampaign*.model_validate(data)` whenever an `InitialCampaign*` instance crosses a general boundary. `CandidateArtifactReference` additionally blocks corrupted `InitialCampaignArtifactReference` objects nested inside general dictionaries/parents.
- **General-to-initial conversion:** `@model_validator(mode="before")` validates the full general object (`Frozen*.model_validate(data)` + `validate_artifact_identity_binding`) before converting via `model_dump()` to enforce `InitialCampaign*` rules (`attempt` 1–2, threshold `0.5`).
- **JSON reconstruction & type erasure:** Serialized JSON carries no Python class tag; deserializing with `FrozenChampion.model_validate_json(...)` yields `FrozenChampion` even if originally emitted by `InitialCampaignFrozenChampion`. Trusted runtime configuration must route initial campaigns through `InitialCampaignFrozen*.model_validate_json(...)` or `validate_initial_campaign_frozen_*`.
- **Controlled error boundaries & sanitization limitations:** Wrong input types and semantic binding failures raise `FrozenCandidateValidationError` with static messages free of raw identifiers, digests, paths, or secret payloads. Native Pydantic `ValidationError` formatting for invalid schemas is not universally stripped of offending scalar inputs.

---

## 23–29. Runtime Integration Dependencies & Final Holdout Isolation

- **Champion role & dummy exclusion dependency:** Trusted Member 1 / Member 2 model metadata must verify the champion is an eligible optimized model and not a dummy prior baseline.
- **Baseline usability dependency:** Runtime Judge usability policy must confirm non-corrupted, usable empirical baseline metrics before permitting final comparison.
- **Optimization closure dependency:** Optimization loop closure registry must lock before evaluation/selection/freezing can proceed.
- **Persistent freeze & artifact/provenance requirements (Section 38 target state):** Trusted campaign registry, atomic immutable freeze write, unique `freeze_id`/`baseline_freeze_id`, idempotent retrieval, rejection of conflicting re-freezes, on-disk SHA-256 verification of artifact bytes and provenance bytes before freeze and before final evaluation, durable audit log, restart reconciliation, and separate independent final holdout authorization. A frozen champion must **never** be silently replaced if final evaluation fails or is inconclusive; missing eligible champions must transition to the approved non-frozen terminal campaign state.
- **Final holdout separation:** `FrozenChampion` and `FrozenBaseline` remain structurally isolated from final holdout data, predictions, metrics, or final evaluation authorization tokens.
- **Authoritative V4 dependencies:** Field naming, nested vs flattened V4 JSON format, UTC timestamp wire representation, and dummy model-role enums require Member 1 / Member 2 alignment.

---

## 30. Outstanding Findings & New Freeze Findings Register (`M3-FR-*`)

### Preserved Upstream Findings
- `M3-MG-001` .. `M3-MG-006` (Metrics & gates)
- `M3-JF-003`, `M3-JF-004`, `M3-JF-007` (`JudgeFeedback`)
- `M3-GW-001`, `M3-GW-004`, `M3-GW-006`, `M3-GW-007`, `M3-GW-008` (Gateway)

### New Freeze Findings (`M3-FR-*`)
| ID | Classification | Summary |
|---|---|---|
| `M3-FR-001` | Runtime integration dependency | Trusted model-role verification (`dummy` vs optimized candidate) and dummy exclusion remain outside freeze contracts. |
| `M3-FR-002` | Runtime integration dependency | Deterministic candidate ranking (AUROC -> AP -> Brier -> Recall -> fold std -> `experiment_id`) and shortlist selection execution remain outside freeze contracts. |
| `M3-FR-003` | Runtime integration dependency | Baseline usability policy (rejecting unusable/disqualified completed baselines beyond structural `COMPLETED` + metrics) remains unimplemented in runtime Judge. |
| `M3-FR-004` | Runtime integration dependency | Physical artifact byte hashing (`pipeline.joblib`) and provenance content SHA-256 verification are deferred to runtime storage/registry integration. |
| `M3-FR-005` | Runtime integration dependency | Trusted freeze persistence, atomic uniqueness on `freeze_id`/`baseline_freeze_id`, idempotent retrieval, and anti-substitution registry remain deferred. |
| `M3-FR-006` | Runtime integration dependency | `FrozenUtcTimestamp` validates canonical Gregorian syntax only; trusted time source / monotonicity / audit clock remain runtime dependencies. |
| `M3-FR-007` | Provisional design limitation | `decision_threshold` correspondence against actual training/validation evaluation execution cannot be verified against current `JudgeFeedback`. |
| `M3-FR-008` | Provisional design limitation | Authoritative V4 wire-format compatibility (nested `candidate_reference` vs flattened fields, timestamp format, protocol IDs) pending Member 1 / Member 2 review. |

---

## 31–33. Synthetic JSON Examples

### 31. `FrozenChampion` (General, attempt 3, threshold `0.42`)
```json
{
  "schema_version": "1.0.0",
  "freeze_id": "freeze_champ_03",
  "candidate_reference": {
    "identity": {
      "campaign_id": "camp_synth_01",
      "run_id": "run_synth_03",
      "experiment_id": "exp_champ_01",
      "attempt": 3
    },
    "artifact_id": "art_champ_03",
    "artifact_uri": "camp_synth_01/exp_champ_01/attempt_003/pipeline.joblib",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "dataset_fingerprint": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
  "training_protocol_version": "train_proto_v1",
  "development_protocol_version": "dev_proto_v1",
  "validation_protocol_version": "val_proto_v1",
  "validation_evaluation_id": "eval_champ_03",
  "judge_policy_version": "policy_v1",
  "selection_policy_version": "sel_policy_v1",
  "decision_threshold": 0.42,
  "frozen_at_utc": "2026-12-16T12:00:00Z"
}
```

### 32. `FrozenBaseline` (General, attempt 4, threshold `0.42`)
```json
{
  "schema_version": "1.0.0",
  "baseline_freeze_id": "freeze_base_04",
  "candidate_reference": {
    "identity": {
      "campaign_id": "camp_synth_01",
      "run_id": "run_synth_01",
      "experiment_id": "exp_dummy_00",
      "attempt": 4
    },
    "artifact_id": "art_base_04",
    "artifact_uri": "camp_synth_01/exp_dummy_00/attempt_004/pipeline.joblib",
    "artifact_sha256": "1111111111111111111111111111111111111111111111111111111111111111",
    "provenance_sha256": "2222222222222222222222222222222222222222222222222222222222222222",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "dataset_fingerprint": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
  "training_protocol_version": "train_proto_v1",
  "development_protocol_version": "dev_proto_v1",
  "validation_protocol_version": "val_proto_v1",
  "validation_evaluation_id": "eval_base_04",
  "judge_policy_version": "policy_v1",
  "decision_threshold": 0.42,
  "frozen_at_utc": "2026-12-16T11:55:00Z"
}
```

### 33. Initial Campaign Examples (`InitialCampaignFrozenChampion` & `InitialCampaignFrozenBaseline`)
```json
{
  "schema_version": "1.0.0",
  "freeze_id": "freeze_init_champ_01",
  "candidate_reference": {
    "identity": {
      "campaign_id": "camp_synth_01",
      "run_id": "run_synth_02",
      "experiment_id": "exp_champ_01",
      "attempt": 1
    },
    "artifact_id": "art_champ_01",
    "artifact_uri": "camp_synth_01/exp_champ_01/attempt_001/pipeline.joblib",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "provenance_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "dataset_fingerprint": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
  "training_protocol_version": "train_proto_v1",
  "development_protocol_version": "dev_proto_v1",
  "validation_protocol_version": "val_proto_v1",
  "validation_evaluation_id": "eval_champ_01",
  "judge_policy_version": "policy_v1",
  "selection_policy_version": "sel_policy_v1",
  "decision_threshold": 0.5,
  "frozen_at_utc": "2026-12-16T12:00:00Z"
}
```
```json
{
  "schema_version": "1.0.0",
  "baseline_freeze_id": "freeze_init_base_01",
  "candidate_reference": {
    "identity": {
      "campaign_id": "camp_synth_01",
      "run_id": "run_synth_01",
      "experiment_id": "exp_dummy_00",
      "attempt": 2
    },
    "artifact_id": "art_base_01",
    "artifact_uri": "camp_synth_01/exp_dummy_00/attempt_002/pipeline.joblib",
    "artifact_sha256": "1111111111111111111111111111111111111111111111111111111111111111",
    "provenance_sha256": "2222222222222222222222222222222222222222222222222222222222222222",
    "split_manifest_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "dataset_fingerprint": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
  "training_protocol_version": "train_proto_v1",
  "development_protocol_version": "dev_proto_v1",
  "validation_protocol_version": "val_proto_v1",
  "validation_evaluation_id": "eval_base_01",
  "judge_policy_version": "policy_v1",
  "decision_threshold": 0.5,
  "frozen_at_utc": "2026-12-16T11:55:00Z"
}
```

---

## 34–35. Regression Coverage Summary & Operational Boundary Statement

Regression suite [`tests/test_frozen_candidates.py`](../tests/test_frozen_candidates.py) exercises all categories A–L covering valid models, single-field rejection, UTC calendar/timezone rules, finite/exact `0.5` thresholds, initial-campaign attempt 1–2 enforcement and subclass widening guards, private & released feedback bindings, champion-baseline pair separation, adversarial JSON serialization, and governance characterization. Inherently overlapping canonical URI rules (where equal `campaign_id`, `experiment_id`, and `attempt` jointly force identical `execution_key()` and `artifact_uri`) are documented alongside `model_copy` isolation tests.

**No operational freeze, candidate selection, ranking, persistence, or final holdout access is implemented in this module.**
