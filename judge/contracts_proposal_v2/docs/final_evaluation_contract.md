# Independent Final Evaluation Contracts (Provisional Proposal V2 — Step 2.5.8)

> **Policy & Scope Notice:** All contracts in [`contracts/final_evaluation.py`](../contracts/final_evaluation.py) are **isolated Judge V2 provisional structural contracts** authorized under **M3-DEV-010** and amendment **M3-DEV-010-A01**. They are **NOT** authoritative shared V4 schemas, and this synthetic CKD research proof of concept must **not** be represented as clinical validation or final readiness.

---

## 1. Scope and Implementation Status

- **Phase & Step:** Phase 2 — Step 2.5.8 (`contracts/final_evaluation.py`), schema version `"1.0.0"`.
- **Classification:** Isolated provisional structural contracts, strict immutable type aliases, and pure in-memory boundary/correspondence validators only.
- **Architectural Separation:** Final evaluation is strictly independent of the optimization Agent, operates only on already-frozen candidate lineage (`FrozenChampion`, and `FrozenBaseline` where policy requires), rejects `VALIDATION` scope, never accesses restricted holdout datasets, never loads or executes models, never computes metrics, and never publishes or authorizes release of empirical final results.

---

## 2. Amendment Background (`M3-FE-001` & `M3-FE-002`)

Before implementation of Step 2.5.8, pre-implementation contract inspection stopped and reported two incompatibilities between existing validation-only [`GateResult`](../contracts/gate_result.py) (`GateFeedbackCode`) and M3-DEV-010 (`FinalFeedbackCode`):

1. **`M3-FE-001` (Taxonomy Incompatibility):** Existing [`GateFeedbackCode`](../contracts/gate_result.py) (`21` total literals; `20` allowed on individual `GateResult` entries excluding `ALL_REQUIRED_GATES_PASSED`) contains `"INVALID_JUDGE_REQUEST"`, `"CANDIDATE_NOT_SUCCESSFUL"`, and `"VALIDATION_NOT_AUTHORIZED"`, none of which exist in the exact `38`-code `FinalFeedbackCode` taxonomy (`INVALID_FINAL_REQUEST`, `CHAMPION_NOT_FROZEN`/`FROZEN_*`, `FINAL_EVALUATION_NOT_AUTHORIZED`).
2. **`M3-FE-002` (Empirical Gate Representation Gap):** Existing [`IntegrityGateId`](../contracts/gate_result.py) (`G01_SCHEMA`–`G14_METRIC_CONSISTENCY`) contains only integrity gate IDs and cannot carry empirical or final-specific rejection codes (`PERFORMANCE_GATE_FAILED`, `BASELINE_COMPARISON_FAILED`, `GENERALIZATION_GATE_FAILED`, `CALIBRATION_GATE_FAILED`, `OPTIMIZATION_NOT_CLOSED`, etc.).
3. **Selected Architecture (`M3-DEV-010-A01`, Option C):** Keep `contracts/gate_result.py` unmodified for validation (`VALIDATION` scope) and introduce a dedicated final-only `FinalGateResult` inside `contracts/final_evaluation.py` (inheriting independently from `StrictContract`, reusing `GateOutcome` and `GateContextEntry`, never subclassing or replacing `GateResult`).
4. **Rejected Alternatives:** Option A (rejecting the 3 validation-only codes inside `PrivateFinalEvaluationRecord` while leaving empirical gates unrepresentable) and Option B (expanding `FinalFeedbackCode` with validation-only strings) were rejected so validation and final gate taxonomies stay cleanly separated without silent translations.

---

## 3. Complete Model Inventory

| Model | Inheritance | Visibility | Purpose |
|---|---|---|---|
| `FinalGateResult` | `StrictContract` | Judge-private | Individual final integrity or empirical gate outcome (`FinalGateId`, `FinalGateFeedbackCode`) |
| `FinalEvaluationRequest` | `StrictContract` | Request envelope | Final evaluation request for frozen champion + optional baseline |
| `InitialCampaignFinalEvaluationRequest` | `FinalEvaluationRequest` | Specialized request | Requires non-null `InitialCampaignFrozenBaseline`, attempts `1–2`, threshold `0.5` |
| `PrivateFinalEvaluationRecord` | `StrictContract` | Judge-private | Complete private outcome, report digest refs, final gates, and private aggregate codes |
| `InitialCampaignPrivateFinalEvaluationRecord` | `PrivateFinalEvaluationRecord` | Specialized private | Enforces mandatory `InitialCampaignFrozenBaseline`, attempts `1–2`, threshold `0.5` |
| `PublicFinalEvaluationResult` | `StrictContract` | Agent/public terminal | Exact `12`-field allowlisted terminal outcome projection without empirical/private details |

---

## 4. Exact Field Inventories

### `FinalGateResult` (`6` fields)
- `gate_id: FinalGateId`
- `outcome: GateOutcome` (`PASS`, `FAIL`, `INCONCLUSIVE`, `NOT_APPLICABLE`)
- `blocking: StrictBool`
- `feedback_code: FinalGateFeedbackCode | None = None`
- `safe_context: tuple[GateContextEntry, ...] = ()`
- `evidence_reference: PortableId | None = None`

### `FinalEvaluationRequest` (`8` fields)
- `schema_version: SchemaVersion = "1.0.0"`
- `final_evaluation_id: PortableId`
- `frozen_champion: FrozenChampion`
- `frozen_baseline: FrozenBaseline | None = None`
- `evaluation_scope: FinalEvaluationScope` (`"FINAL"`)
- `final_evaluation_protocol_version: PortableId`
- `judge_policy_version: PortableId`
- `authorization_id: PortableId`

(`InitialCampaignFinalEvaluationRequest` narrows `frozen_champion: InitialCampaignFrozenChampion` and `frozen_baseline: InitialCampaignFrozenBaseline`, removing `None` default.)

### `PrivateFinalEvaluationRecord` (`18` fields)
- `schema_version: SchemaVersion = "1.0.0"`
- `final_evaluation_id: PortableId`
- `frozen_champion: FrozenChampion`
- `frozen_baseline: FrozenBaseline | None = None`
- `evaluation_scope: FinalEvaluationScope`
- `final_evaluation_protocol_version: PortableId`
- `judge_policy_version: PortableId`
- `execution_status: JudgeExecutionStatus`
- `verdict: JudgeVerdict`
- `campaign_terminal_status: FinalCampaignTerminalStatus`
- `final_dataset_identity: Sha256Hex | None = None`
- `champion_metrics_report_sha256: Sha256Hex | None = None`
- `baseline_metrics_report_sha256: Sha256Hex | None = None`
- `gate_results: tuple[FinalGateResult, ...] = ()`
- `feedback_codes: tuple[FinalFeedbackCode, ...]`
- `audit_reference: PortableId`
- `mlflow_run_id: PortableId | None = None`
- `duration_seconds: NonNegativeFloat | None = None`

(`InitialCampaignPrivateFinalEvaluationRecord` narrows `frozen_champion: InitialCampaignFrozenChampion` and `frozen_baseline: InitialCampaignFrozenBaseline`.)

### `PublicFinalEvaluationResult` (`12` fields)
- `schema_version: SchemaVersion = "1.0.0"`
- `campaign_id: PortableId`
- `freeze_id: PortableId`
- `final_evaluation_id: PortableId`
- `artifact_id: PortableId`
- `artifact_sha256: Sha256Hex`
- `final_evaluation_protocol_version: PortableId`
- `execution_status: JudgeExecutionStatus`
- `verdict: JudgeVerdict`
- `campaign_terminal_status: FinalCampaignTerminalStatus`
- `feedback_codes: tuple[PublicFinalFeedbackCode, ...]`
- `audit_reference: PortableId`

---

## 5. Type Aliases & Taxonomies (Provisional)

1. **`FinalEvaluationScope`:** `Literal["FINAL"]`.
2. **`FinalCampaignTerminalStatus` (`4`):** `"FINAL_APPROVED"`, `"FINAL_REJECTED"`, `"FINAL_INCONCLUSIVE"`, `"FINAL_FAILED_OR_UNKNOWN"`. Excludes `"NO_ELIGIBLE_CHAMPION"` and all nonterminal states (`PENDING`, `RETRYING`, `OPTIMIZING`).
3. **`PublicFinalFeedbackCode` (`4`):** Identical 4 terminal codes only.
4. **`FinalGateId` (`22`):** Reuses the `14` [`IntegrityGateId`](../contracts/gate_result.py) values (`G01_SCHEMA` through `G14_METRIC_CONSISTENCY`) plus `8` final-specific gate IDs:
   - `F01_OPTIMIZATION_CLOSURE`
   - `F02_FROZEN_CHAMPION`
   - `F03_FROZEN_BASELINE`
   - `F04_PERFORMANCE`
   - `F05_BASELINE_COMPARISON`
   - `F06_GENERALIZATION`
   - `F07_CALIBRATION`
   - `F08_GATE_CONFIGURATION`
   *(Subgroup diagnostics and fairness blocking policy remain explicitly deferred.)*
5. **`FinalGateFeedbackCode` (`27`):** Strictly nonterminal gate-level failure/inconclusive codes (`FinalGateFeedbackCode <= FinalFeedbackCode`), excluding all 4 terminal outcome codes, validation-only codes (`INVALID_JUDGE_REQUEST`, `CANDIDATE_NOT_SUCCESSFUL`, `VALIDATION_NOT_AUTHORIZED`, `ALL_REQUIRED_GATES_PASSED`), reservation/consumption codes (`FINAL_EVALUATION_ALREADY_RESERVED`, `FINAL_EVALUATION_ALREADY_CONSUMED`, `FINAL_EVALUATION_IDENTITY_CONFLICT`), execution/tracking codes (`FINAL_EVALUATION_INTERRUPTED`, `FINAL_EVALUATION_FAILED`, `TRACKING_FAILED`), and `FINAL_RECONCILIATION_REQUIRED`.
6. **`FinalFeedbackCode` (`38`):** Exact private aggregate taxonomy combining the `27` gate codes, `7` operational/lifecycle codes, and `4` terminal codes.

---

## 6. Final Gate-to-Code Compatibility Mapping

Stored as immutable `FINAL_GATE_FEEDBACK_COMPATIBILITY: MappingProxyType[FinalGateId, frozenset[FinalGateFeedbackCode]]`:

| Gate ID | Permitted `FinalGateFeedbackCode` values on `FAIL` / `INCONCLUSIVE` |
|---|---|
| `G01_SCHEMA` | `INVALID_FINAL_REQUEST`, `UNSUPPORTED_SCHEMA_VERSION` |
| `G02_LINEAGE` | `FROZEN_CHAMPION_MISMATCH`, `FROZEN_BASELINE_MISMATCH`, `PROVENANCE_MISMATCH` |
| `G03_ARTIFACT` | `ARTIFACT_NOT_FOUND`, `ARTIFACT_INTEGRITY_FAILED` |
| `G04_PROVENANCE` | `PROVENANCE_MISMATCH`, `PROVENANCE_INCOMPLETE` |
| `G05_ORIGIN` | `ARTIFACT_ORIGIN_UNTRUSTED` |
| `G06_FEATURES` | `FEATURE_SCHEMA_MISMATCH` |
| `G07_DATASET` | `DATASET_MISMATCH` |
| `G08_PROTOCOL` | `UNSUPPORTED_EVALUATION_PROTOCOL` |
| `G09_CONFIGURATION` | `CONFIGURATION_POLICY_VIOLATION` |
| `G10_PROBABILITIES` | `INVALID_PROBABILITIES` |
| `G11_AUTHORIZATION` | `FINAL_EVALUATION_NOT_AUTHORIZED` |
| `G12_LEAKAGE` | `LEAKAGE_DETECTED`, `LEAKAGE_EVIDENCE_INCOMPLETE` |
| `G13_REPRODUCIBILITY` | `REPRODUCIBILITY_EVIDENCE_INCOMPLETE` |
| `G14_METRIC_CONSISTENCY` | `METRIC_MISMATCH`, `UNDEFINED_REQUIRED_METRIC` |
| `F01_OPTIMIZATION_CLOSURE` | `OPTIMIZATION_NOT_CLOSED` |
| `F02_FROZEN_CHAMPION` | `CHAMPION_NOT_FROZEN`, `FROZEN_CHAMPION_MISMATCH` |
| `F03_FROZEN_BASELINE` | `FROZEN_BASELINE_MISMATCH` |
| `F04_PERFORMANCE` | `PERFORMANCE_GATE_FAILED`, `UNDEFINED_REQUIRED_METRIC` |
| `F05_BASELINE_COMPARISON` | `BASELINE_COMPARISON_FAILED`, `UNDEFINED_REQUIRED_METRIC` |
| `F06_GENERALIZATION` | `GENERALIZATION_GATE_FAILED`, `UNDEFINED_REQUIRED_METRIC` |
| `F07_CALIBRATION` | `CALIBRATION_GATE_FAILED`, `UNDEFINED_REQUIRED_METRIC` |
| `F08_GATE_CONFIGURATION` | `GATE_CONFIGURATION_INCOMPLETE` |

---

## 7. Private and Public Visibility Classification

- **Judge-Private (`FinalGateResult`, `PrivateFinalEvaluationRecord`, `InitialCampaignPrivateFinalEvaluationRecord`, nested `FrozenChampion`/`FrozenBaseline`):** Contains metric report digests, final dataset digest, individual gate outcomes, detailed gate feedback codes, MLflow run ID, duration, and baseline comparison references. Never returned to the optimization Agent.
- **Agent/Public Terminal Projection (`PublicFinalEvaluationResult`):** Strict 12-field terminal projection containing champion freeze/artifact identity, final evaluation protocol, `(execution_status, verdict, campaign_terminal_status)`, single matching terminal code in `feedback_codes`, and opaque `audit_reference`. Discloses **no** empirical metric values, report hashes, dataset identity, baseline details, or detailed failure reasons.

---

## 8. Final Decision Matrix (`6` Valid, `30` Rejected)

| `execution_status` | `verdict` | `campaign_terminal_status` | Allowed? |
|---|---|---|---|
| `COMPLETED` | `PASS` | `FINAL_APPROVED` | **Yes** |
| `COMPLETED` | `FAIL` | `FINAL_REJECTED` | **Yes** |
| `COMPLETED` | `INCONCLUSIVE` | `FINAL_INCONCLUSIVE` | **Yes** |
| `REJECTED` | `FAIL` | `FINAL_REJECTED` | **Yes** |
| `REJECTED` | `INCONCLUSIVE` | `FINAL_INCONCLUSIVE` | **Yes** |
| `FAILED` | `INCONCLUSIVE` | `FINAL_FAILED_OR_UNKNOWN` | **Yes** |

All other `30` combinations (including `REJECTED`/`FAILED` with `PASS`, `FAILED` with `FINAL_APPROVED` or `FINAL_REJECTED`, and `COMPLETED` with `FINAL_FAILED_OR_UNKNOWN`) are strictly rejected.

---

## 9. Private Evidence, Pre-Evaluation, Baseline Comparison & Gate Consistency Rules

- `final_dataset_identity` is required whenever `champion_metrics_report_sha256` or `baseline_metrics_report_sha256` is present.
- `baseline_metrics_report_sha256` is forbidden when `frozen_baseline` is `None`.
- `COMPLETED` requires `final_dataset_identity`, `champion_metrics_report_sha256`, and (when `frozen_baseline` is present) `baseline_metrics_report_sha256`.
- `REJECTED` forbids `final_dataset_identity`, `champion_metrics_report_sha256`, `baseline_metrics_report_sha256`, and all four empirical gates (`F04_PERFORMANCE`, `F05_BASELINE_COMPARISON`, `F06_GENERALIZATION`, `F07_CALIBRATION`).
- `FAILED` allows partial evidence references and retained blocking gate evidence without altering `FINAL_FAILED_OR_UNKNOWN`.
- For `COMPLETED` records, `F05_BASELINE_COMPARISON` with `outcome` in `("PASS", "FAIL")` requires non-null `frozen_baseline` and non-null `baseline_metrics_report_sha256`.
- All private records require non-empty unique `feedback_codes`, unique `gate_id`s, exact inclusion of every non-null gate `feedback_code`, and exact single terminal code equality with `campaign_terminal_status`.
- `FINAL_APPROVED` additionally requires non-empty `gate_results`, `>= 1` blocking `PASS` gate, zero blocking `FAIL`/`INCONCLUSIVE`/`NOT_APPLICABLE` gates, and `feedback_codes == ("FINAL_APPROVED",)`.
- `FINAL_REJECTED` requires `>= 1` blocking `FAIL` `FinalGateResult` (integrity or empirical).
- `FINAL_INCONCLUSIVE` forbids any blocking `FAIL` gate.

---

## 10. Initial Campaign Policy & Why There Is No Public Subclass

- `InitialCampaignFinalEvaluationRequest` and `InitialCampaignPrivateFinalEvaluationRecord` require non-null `InitialCampaignFrozenBaseline` alongside `InitialCampaignFrozenChampion` (`attempt` in `{1, 2}`, exact `decision_threshold == 0.5`).
- General `FinalEvaluationRequest` / `PrivateFinalEvaluationRecord` models permit `frozen_baseline=None` strictly for future policy modularity; they do **not** accept caller overrides (`baseline_required`, etc.), and trusted runtime policy must independently require the baseline whenever initial-campaign policy applies.
- **No `InitialCampaignPublicFinalEvaluationResult` Subclass:** `PublicFinalEvaluationResult` intentionally omits `attempt` and `decision_threshold` fields, so a specialized public subclass would be structurally redundant; initial-campaign bounds are enforced via `validate_initial_campaign_private_public_final_result_binding` revalidating the `PrivateFinalEvaluationRecord`.

---

## 11. General-to-Initial Conversion, Nested Boundary Protection & JSON Type Erasure

- Converting `FinalEvaluationRequest` -> `InitialCampaignFinalEvaluationRequest` or `PrivateFinalEvaluationRecord` -> `InitialCampaignPrivateFinalEvaluationRecord` runs full validation via `validate_final_evaluation_request` / `validate_private_final_evaluation_record` inside `@model_validator(mode="before")` prior to `.model_dump()` reconstruction.
- General `mode="wrap"` widening guards prevent corrupted `InitialCampaign*` instances (from `model_copy` / `model_construct`) from silently bypassing initial bounds at general Python or wrapper boundaries.
- **JSON Type Erasure:** Plain JSON carries no Python subclass tag. General `FinalEvaluationRequest.model_validate_json` / `PrivateFinalEvaluationRecord.model_validate_json` will reconstruct valid general instances even with `attempt=3` or paired `decision_threshold=0.75`. Trusted runtime routing MUST select the `InitialCampaign*` boundary explicitly when initial policy governs.
- **Tuple Discipline:** Python `model_validate` rejects `list` for tuple fields (`gate_results`, `feedback_codes`, `safe_context`), whereas JSON mode (`info.mode == "json"`) normalizes JSON arrays into immutable `tuple` containers on shallow-copied payloads.

---

## 12. Request-to-Private & Private-to-Public Binding Matrices

### Request-to-Private (`validate_final_request_private_record_binding`, `validate_initial_campaign_final_request_private_record_binding`)
Revalidates both inputs and checks exact equality across:
1. `5` request/record envelope fields (`schema_version`, `final_evaluation_id`, `evaluation_scope`, `final_evaluation_protocol_version`, `judge_policy_version`)
2. All `20` declared `FrozenChampion` fields (`11` top-level champion fields including `selection_policy_version`, `4` identity fields, `5` artifact reference fields)
3. Exact `frozen_baseline` presence parity
4. All `19` declared `FrozenBaseline` fields (`10` top-level baseline fields using `baseline_freeze_id` without `selection_policy_version`, `4` identity fields, `5` artifact reference fields)

*Note:* `PrivateFinalEvaluationRecord` deliberately omits `authorization_id`; authorization ledger verification remains a runtime responsibility.

### Private-to-Public (`validate_private_public_final_result_binding`, `validate_initial_campaign_private_public_final_result_binding`)
Revalidates both inputs (and enforces initial-campaign bounds on the private record in the specialized helper) and compares all `12` fields of `PublicFinalEvaluationResult`: `schema_version`, `campaign_id`, `freeze_id`, `final_evaluation_id`, `artifact_id`, `artifact_sha256`, `final_evaluation_protocol_version`, `execution_status`, `verdict`, `campaign_terminal_status`, `feedback_codes == (campaign_terminal_status,)`, and `audit_reference`.

---

## 13. Public Information Allowlist, Prohibited Injection & Controlled Errors

- Public projection allows **only** its exact `12` declared fields (`extra="forbid"`, recursive JSON inspection).
- All `49` prohibited private/metrics/baseline/raw-data/override keys (including `final_dataset_identity`, metrics hashes, `gate_results`, `frozen_champion`, `frozen_baseline`, probabilities/predictions/AUROC, `authorization_id`, `traceback`, `retry_*`, `override_policy`) are strictly rejected in Python and JSON modes.
- All `10` standalone/binding helpers raise `FinalEvaluationContractValidationError(ValueError)` with **static error messages** on wrong argument types (no raw secret values interpolated). Note that native Pydantic `ValidationError` formatting when validating model fields is standard Pydantic behavior and not globally scrubbed.

---

## 14. Synthetic JSON Examples

### Valid General Final Request (Without Baseline)
```json
{
  "schema_version": "1.0.0",
  "final_evaluation_id": "final_eval_gen_01",
  "frozen_champion": {
    "schema_version": "1.0.0",
    "freeze_id": "freeze_champ_01",
    "candidate_reference": {
      "identity": {
        "campaign_id": "camp_alpha",
        "run_id": "run_champ_01",
        "experiment_id": "exp_champ",
        "attempt": 5
      },
      "artifact_id": "art_champ_01",
      "artifact_uri": "camp_alpha/exp_champ/attempt_005/pipeline.joblib",
      "artifact_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      "provenance_sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
      "split_manifest_id": "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    },
    "dataset_fingerprint": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "training_protocol_version": "train_proto_v1",
    "development_protocol_version": "dev_proto_v1",
    "validation_protocol_version": "val_proto_v1",
    "validation_evaluation_id": "val_eval_champ_01",
    "judge_policy_version": "judge_policy_v1",
    "selection_policy_version": "selection_policy_v1",
    "decision_threshold": 0.75,
    "frozen_at_utc": "2026-12-16T10:00:00Z"
  },
  "frozen_baseline": null,
  "evaluation_scope": "FINAL",
  "final_evaluation_protocol_version": "final_proto_v1",
  "judge_policy_version": "judge_policy_v1",
  "authorization_id": "auth_final_01"
}
```

### Valid Initial Final Request (With Baseline, Attempt 1, Threshold 0.5)
```json
{
  "schema_version": "1.0.0",
  "final_evaluation_id": "final_eval_01",
  "frozen_champion": {
    "schema_version": "1.0.0",
    "freeze_id": "freeze_champ_01",
    "candidate_reference": {
      "identity": {"campaign_id": "camp_alpha", "run_id": "run_champ_01", "experiment_id": "exp_champ", "attempt": 1},
      "artifact_id": "art_champ_01",
      "artifact_uri": "camp_alpha/exp_champ/attempt_001/pipeline.joblib",
      "artifact_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      "provenance_sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
      "split_manifest_id": "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    },
    "dataset_fingerprint": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "training_protocol_version": "train_proto_v1",
    "development_protocol_version": "dev_proto_v1",
    "validation_protocol_version": "val_proto_v1",
    "validation_evaluation_id": "val_eval_champ_01",
    "judge_policy_version": "judge_policy_v1",
    "selection_policy_version": "selection_policy_v1",
    "decision_threshold": 0.5,
    "frozen_at_utc": "2026-12-16T10:00:00Z"
  },
  "frozen_baseline": {
    "schema_version": "1.0.0",
    "baseline_freeze_id": "freeze_base_01",
    "candidate_reference": {
      "identity": {"campaign_id": "camp_alpha", "run_id": "run_base_01", "experiment_id": "exp_dummy_base", "attempt": 1},
      "artifact_id": "art_base_01",
      "artifact_uri": "camp_alpha/exp_dummy_base/attempt_001/pipeline.joblib",
      "artifact_sha256": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
      "provenance_sha256": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
      "split_manifest_id": "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    },
    "dataset_fingerprint": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "training_protocol_version": "train_proto_v1",
    "development_protocol_version": "dev_proto_v1",
    "validation_protocol_version": "val_proto_v1",
    "validation_evaluation_id": "val_eval_base_01",
    "judge_policy_version": "judge_policy_v1",
    "decision_threshold": 0.5,
    "frozen_at_utc": "2026-12-16T10:05:00Z"
  },
  "evaluation_scope": "FINAL",
  "final_evaluation_protocol_version": "final_proto_v1",
  "judge_policy_version": "judge_policy_v1",
  "authorization_id": "auth_final_01"
}
```

### Private Records (Approved, Empirical Rejected, Inconclusive, Failed) — Condensed Envelope Headers
*(All include full `frozen_champion`, `frozen_baseline`, `evaluation_scope="FINAL"`, `final_evaluation_protocol_version="final_proto_v1"`, `judge_policy_version="judge_policy_v1"`, `audit_reference="audit_final_01"`.)*
- **Completed Approved:** `execution_status="COMPLETED"`, `verdict="PASS"`, `campaign_terminal_status="FINAL_APPROVED"`, `final_dataset_identity`, `champion_metrics_report_sha256`, `baseline_metrics_report_sha256` present, `gate_results=[G07_DATASET PASS, F04_PERFORMANCE PASS, ...]`, `feedback_codes=["FINAL_APPROVED"]`.
- **Completed Empirical Rejected (`F04_PERFORMANCE`):** `execution_status="COMPLETED"`, `verdict="FAIL"`, `campaign_terminal_status="FINAL_REJECTED"`, all 3 digests present, `gate_results=[G07_DATASET PASS, {"gate_id":"F04_PERFORMANCE","outcome":"FAIL","blocking":true,"feedback_code":"PERFORMANCE_GATE_FAILED",...}]`, `feedback_codes=["PERFORMANCE_GATE_FAILED","FINAL_REJECTED"]`. (Equivalently supported for `F05_BASELINE_COMPARISON`, `F06_GENERALIZATION`, `F07_CALIBRATION`.)
- **Rejected Pre-Evaluation:** `execution_status="REJECTED"`, `verdict="FAIL"` or `"INCONCLUSIVE"`, `final_dataset_identity=null`, `champion_metrics_report_sha256=null`, `baseline_metrics_report_sha256=null`, `gate_results=[{"gate_id":"G11_AUTHORIZATION","outcome":"FAIL","blocking":true,"feedback_code":"FINAL_EVALUATION_NOT_AUTHORIZED"}]`, zero empirical `F04..F07` gates, `feedback_codes=["FINAL_EVALUATION_NOT_AUTHORIZED","FINAL_REJECTED"]`.
- **Completed Inconclusive:** `execution_status="COMPLETED"`, `verdict="INCONCLUSIVE"`, `campaign_terminal_status="FINAL_INCONCLUSIVE"`, all 3 digests present, zero blocking `FAIL` gates, e.g. `gate_results=[{"gate_id":"G12_LEAKAGE","outcome":"INCONCLUSIVE","blocking":true,"feedback_code":"LEAKAGE_EVIDENCE_INCOMPLETE"}]`, `feedback_codes=["LEAKAGE_EVIDENCE_INCOMPLETE","FINAL_INCONCLUSIVE"]`.
- **Failed or Unknown (With Partial Evidence & Retained Blocking Failure):** `execution_status="FAILED"`, `verdict="INCONCLUSIVE"`, `campaign_terminal_status="FINAL_FAILED_OR_UNKNOWN"`, partial `final_dataset_identity` / `champion_metrics_report_sha256`, optional retained blocking `F04_PERFORMANCE` `FAIL` gate, `feedback_codes=["PERFORMANCE_GATE_FAILED","FINAL_EVALUATION_INTERRUPTED","FINAL_FAILED_OR_UNKNOWN"]`.

### Public Terminal Projections (`4` Terminal Outcomes)
```json
{
  "schema_version": "1.0.0",
  "campaign_id": "camp_alpha",
  "freeze_id": "freeze_champ_01",
  "final_evaluation_id": "final_eval_01",
  "artifact_id": "art_champ_01",
  "artifact_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "final_evaluation_protocol_version": "final_proto_v1",
  "execution_status": "COMPLETED",
  "verdict": "PASS",
  "campaign_terminal_status": "FINAL_APPROVED",
  "feedback_codes": ["FINAL_APPROVED"],
  "audit_reference": "audit_final_01"
}
```
Other 3 terminal outcomes substitute `(COMPLETED/REJECTED, FAIL, FINAL_REJECTED, ["FINAL_REJECTED"])`, `(COMPLETED/REJECTED, INCONCLUSIVE, FINAL_INCONCLUSIVE, ["FINAL_INCONCLUSIVE"])`, and `(FAILED, INCONCLUSIVE, FINAL_FAILED_OR_UNKNOWN, ["FINAL_FAILED_OR_UNKNOWN"])` identically with no leak of empirical failure details.

### Invalid Synthetic Examples
- Passing `evaluation_scope="VALIDATION"` on `FinalEvaluationRequest` -> rejected.
- Passing `GateResult` (`INVALID_JUDGE_REQUEST`, `CANDIDATE_NOT_SUCCESSFUL`, `VALIDATION_NOT_AUTHORIZED`) into `PrivateFinalEvaluationRecord.gate_results` -> rejected.
- `FinalGateResult(gate_id="G03_ARTIFACT", outcome="FAIL", blocking=True, feedback_code="PERFORMANCE_GATE_FAILED")` -> rejected by `FINAL_GATE_FEEDBACK_COMPATIBILITY`.
- `REJECTED` private record carrying `final_dataset_identity` or `F04_PERFORMANCE` -> rejected.
- `PublicFinalEvaluationResult` carrying `champion_metrics_report_sha256` or `gate_results` -> rejected.

---

## 15. Regression Category Mapping (`A–O`)

Tests in [`tests/test_final_evaluation.py`](../tests/test_final_evaluation.py) cover:
- **A–C:** General requests, invalid requests, initial-campaign requests & isolated corruption / JSON erasure.
- **D–H:** Private record validity, exhaustive `36 x 2` decision matrix, evidence consistency, gate/feedback consistency, initial-campaign private record hardening.
- **I–K:** Public terminal projection, 20+19-field request-to-private binding, 12-field private-to-public binding.
- **L–N:** 49 prohibited public keys in Python & JSON, helper error sanitization, 20 deferred runtime governance characterizations, validation/final scope isolation, and static AST no-I/O audit.
- **O (`O1–O8`):** Dedicated `FinalGateResult` taxonomy counts, exhaustive `22 x 27 = 594` compatibility checks, outcome/context/tuple hardening, empirical final rejection (`F04`–`F07`), pre-evaluation/baseline comparison restrictions, validation-gate preservation, and gate governance limits.

---

## 16. Known Limitations, Deferred Findings & V4 Dependencies

- **Clinical Research Limitation:** Synthetic CKD proof of concept only; `FINAL_APPROVED` does not establish clinical suitability or regulatory readiness.
- **No Authoritative V4 Compatibility Claimed:** Authoritative V4 shared models (including metrics report schema, subgroup/fairness taxonomy, and final feedback/gate coordination) remain pending V4 inspection.
- **Historical Findings Preserved:** All prior safeguards and findings remain open/preserved (`M3-MG-001`–`006`, `M3-JF-003`/`004`/`007`, `M3-GW-006`–`008`, `M3-FR-001`–`015`, portability/collision safeguards, JSON type erasure, nested specialization).
- **M3-DEV-010 Findings Pending Review:** `M3-FE-001` (dedicated final feedback taxonomy) and `M3-FE-002` (dedicated `FinalGateResult` & `F01–F08` empirical gate IDs) implemented provisionally, pending independent review.

---

## 17. Future Persistent Final Evaluation Ledger & Runtime Service Requirements (Documentation Only)

Any later trusted final evaluation service implementing runtime execution must independently:
1. Verify permanent optimization-loop closure.
2. Verify exact frozen champion registry membership.
3. Verify frozen baseline registry membership and baseline policy requirements.
4. Verify trusted operator authorization (`authorization_id` against trusted store).
5. Verify artifact origin and recompute actual artifact & provenance byte digests on disk.
6. Verify trusted final dataset identity and schema/leakage/chronology constraints.
7. Atomically reserve the one-shot final evaluation allowance before any restricted dataset exposure.
8. Enforce global holdout governance across campaign and run identifiers.
9. Prevent concurrent final evaluation requests.
10. Prevent automatic reservation restoration.
11. Prevent automatic retry after failure or interruption.
12. Return persisted results deterministically for legitimate idempotent retrieval.
13. Reject conflicting identity bindings (`FINAL_EVALUATION_IDENTITY_CONFLICT`).
14. Require reconciliation (`FINAL_RECONCILIATION_REQUIRED`) when execution state is uncertain.
15. Persist private `PrivateFinalEvaluationRecord` and empirical reports independently of Agent access.
16. Authorize and publish only the `PublicFinalEvaluationResult` terminal projection.
17. Permanently prohibit optimization continuation using any final evaluation outcome.
