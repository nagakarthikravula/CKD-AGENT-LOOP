# CKD Agent Loop — Independent Judge Documented Code Reference

- **Document Title:** M3 Final Judge Documented Code
- **Member Identity:** Praveen Kumar — Member 3, Independent Judge Engineer (Virtusa Jatayu Season 6 / Virtusa Jatayuvu)
- **Purpose:** Provide an exact, AST-verified inventory of Member 3's two local Judge codebases—the **Provisional Judge Contract Proposal (`M3_Judge_Contract_Proposal_V2/`)** and the **Hardened Synthetic Judge Foundation (`M3_A17_1_Independent_Judge_Foundation_Hardening/`)**—covering directory structures, modules, classes, signatures, validation rules, error taxonomies, configuration, dependencies, tests, and limitations without modifying code or fabricating signatures.
- **Current Applicability:** Exact static source documentation (`STATICALLY_ASSESSED` via Python `3.11.9` `ast.parse` in `M3-A23` and `M3-A15`; test figures reflect historical preserved execution logs, NOT re-executed during `M3-A23`).
- **Source Evidence References:**
  - `M3_Judge_Contract_Proposal_V2/contracts/*.py` (`11` modules), `tests/*.py` (`13` files), `docs/*.md` (`10` specs), `reports/step_2_5_8_regression_results.txt`
  - `M3_A17_1_Independent_Judge_Foundation_Hardening/judge_foundation/*.py` (`12` modules), `tests/` (`8` test files across `unit/`, `security/`, `recovery/`, `integration/`), `scripts/` (`7` scripts), `configs/synthetic_policy.json`, `pyproject.toml`, `deliverables/v2_ev_staging/raw_logs/wp7_consolidated_pytest.log`
- **Known Limitations:**
  - Provisional `contracts/*.py` (`SCHEMA_VERSION = "1.0.0"`) are **NOT** collectively approved Shared V5 (`2.0.0`) schemas (`PROPOSED_NOT_IMPLEMENTED` for Shared V5).
  - `judge_foundation/*.py` (`1.0.0-synthetic`) is strictly isolated from `shared`, `ml`, `agent`, `mlflow`, and `joblib` (`SYNTHETICALLY_VERIFIED` only).
  - AST extraction does not verify live cross-member Pydantic coercion or external M1 adapter code (`ml/integration/judge_adapter.py` unavailable locally).
- **Remaining Dependencies:** Gate B Shared V5 (`2.0.0`) convergence (`CF-11`), migration of the `2,134`-item provisional contract suite (`CF-12`), and implementation of the `8` production runtime adapters (`CF-13`).

---

## 1. Dual-Codebase Inventory & Implementation Status

| Codebase / Workspace | Schema / Package Version | Language / Runtime | Module Count | Test Inventory | Status Classification |
|---|---|---|---|---|---|
| `M3_Judge_Contract_Proposal_V2/` | `SCHEMA_VERSION = "1.0.0"` (provisional) | Python `3.11.9`, Pydantic `2.14.4` | `11` contract modules (`32` model classes = `StrictContract` + `31` concrete models, `266` effective fields, `8` exceptions, `50` public functions) | `13` files, `302` AST test defs, `2,134` historical passed items (`reports/step_2_5_8_regression_results.txt`) | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` (provisional local proposal; not yet Shared V5) |
| `M3_A17_1_Independent_Judge_Foundation_Hardening/` (`judge-foundation-synthetic`) | `0.1.0` (`LEDGER_SCHEMA_VERSION = "1.0.0-synthetic"`, `policy_version = "1.0.0-synthetic"`) | Python `3.11.9` stdlib only (`dependencies = []`) | `12` package modules + `7` verification/demo scripts | `8` files, `41` AST test defs, `126` collected (`125` passed, `1` OS-symlink skipped, `0` failed in `wp7_consolidated_pytest.log`) | `SYNTHETICALLY_VERIFIED` (`M3_A17_1_ACCEPTED_FOR_QUALIFIED_SYNTHETIC_USE`) |

---

## 2. Workspace 1 — Provisional Judge Contract Proposal (`M3_Judge_Contract_Proposal_V2/`)

### 2.1 Directory Structure

```text
M3_Judge_Contract_Proposal_V2/
  contracts/   (__init__.py, common.py, identity.py, artifact.py, metrics_envelope.py,
                gate_result.py, judge_request.py, judge_feedback.py, judge_gateway.py,
                frozen_candidates.py, final_evaluation.py)
  docs/        (10 Markdown contract design specifications)
  reports/     (12 historical regression evidence logs through step_2_5_8_regression_results.txt)
  tests/       (13 pytest suites: test_*.py)
```

### 2.2 Contract Module Inventory & Responsibility Map

| Module | Bytes / Lines | Status | Primary Responsibility |
|---|---:|---|---|
| `contracts/__init__.py` | `663` / `32` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | Re-exports `common` primitives (`METRIC_ABSOLUTE_TOLERANCE`, `SCHEMA_VERSION`, `StrictContract`, etc.). |
| `contracts/common.py` | `1,977` / `102` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | Base `StrictContract`, strict type aliases (`PortableId`, `Sha256Hex`, `AttemptNumber`, `InitialCampaignAttempt`, `Probability`, `NonNegativeInt`, `NonNegativeFloat`), Windows reserved device guard. |
| `contracts/identity.py` | `2,786` / `78` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | `LogicalExperimentIdentity`, `CandidateExecutionIdentity`, and `InitialCampaignExecutionIdentity` (`attempt` in `1..2`). |
| `contracts/artifact.py` | `7,671` / `203` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | Canonical `ArtifactRelativePath`, `canonical_artifact_uri()`, `CandidateArtifactReference`, `InitialCampaignArtifactReference`, identity binding validators. |
| `contracts/metrics_envelope.py` | `7,032` / `187` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | `JudgeMetricsEnvelope`, `InitialCampaignJudgeMetricsEnvelope`, request-to-envelope binding checks (`VALIDATION` scope). |
| `contracts/gate_result.py` | `3,948` / `140` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | `IntegrityGateId` (`G01`–`G14`), `GateOutcome`, `GateFeedbackCode` (`21` codes), `GateContextEntry`, `GateResult`. |
| `contracts/judge_request.py` | `4,164` / `116` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | `JudgeRequest` (`6` fields, `VALIDATION` scope) & `InitialCampaignJudgeRequest`. |
| `contracts/judge_feedback.py` | `15,766` / `417` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | Private `JudgeFeedback` (`15` fields), `JudgeExecutionStatus`, `JudgeVerdict`, `JudgeFeedbackCode` (`35` codes), structural/request consistency validators. |
| `contracts/judge_gateway.py` | `25,413` / `644` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | Gateway envelopes (`JudgeEvaluationAcknowledgement`, `JudgeFeedbackRetrievalRequest`, `ReleasedValidationFeedback`, `JudgeFeedbackRetrievalResult`) + `InitialCampaign*` specializations. |
| `contracts/frozen_candidates.py` | `23,271` / `606` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | `FrozenChampion` (`12` fields), `FrozenBaseline` (`11` fields), `InitialCampaign*` specializations (`threshold == 0.5`), UTC Gregorian validator, champion/baseline/feedback binding helpers. |
| `contracts/final_evaluation.py` | `38,700` / `1,012` | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` | Dedicated `FinalGateResult` (`22` gates `G01`–`G14` + `F01`–`F08`, `27` gate feedback codes, `FINAL_GATE_FEEDBACK_COMPATIBILITY`), `FinalEvaluationRequest`, `PrivateFinalEvaluationRecord`, `PublicFinalEvaluationResult`, decision matrix (`6` valid tuples), request-private (`45`-check) and private-public (`12`-field) binding validators. |

### 2.3 Key Contract Classes, Constants & Public Function Signatures

- **Base Configuration & Shared Primitives (`contracts/common.py`):**
  - `SCHEMA_VERSION = "1.0.0"`, `METRIC_ABSOLUTE_TOLERANCE = 1e-6`, `_WINDOWS_RESERVED_IDS` (`con`, `prn`, `aux`, `nul`, `com1`..`com9`, `lpt1`..`lpt9`).
  - `PortableId`: strict `str`, length `1..64`, regex `^[a-z0-9][a-z0-9_-]*$`, `AfterValidator(_reject_windows_reserved_id)`.
  - `Sha256Hex`: strict `str`, exact length `64`, regex `^[a-f0-9]{64}$`.
  - `AttemptNumber` (`1..10000`), `InitialCampaignAttempt` (`1..2`), `Probability` (`[0.0, 1.0]`, finite), `NonNegativeInt`, `NonNegativeFloat`.
  - `StrictContract(BaseModel)`: `ConfigDict(strict=True, extra="forbid", frozen=True, validate_default=True, revalidate_instances="always", allow_inf_nan=False)`.
- **Exception Classes (`8` classes, all inheriting `ValueError`):**
  - `ArtifactIdentityBindingError` (`artifact.py`)
  - `MetricsEnvelopeValidationError` (`metrics_envelope.py`)
  - `GateResultValidationError` (`gate_result.py`)
  - `JudgeRequestValidationError` (`judge_request.py`)
  - `JudgeFeedbackValidationError` (`judge_feedback.py`)
  - `JudgeGatewayValidationError` (`judge_gateway.py`)
  - `FrozenCandidateValidationError` (`frozen_candidates.py`)
  - `FinalEvaluationContractValidationError` (`final_evaluation.py`)
- **Validation Rules & Anti-Widening Mechanics:**
  - Every initial-campaign base contract uses a Pydantic `@model_validator(mode="wrap")` (e.g., `_prevent_unsafe_subclass_widening`, `_prevent_unsafe_request_widening`, `_prevent_unsafe_champion_widening`) to prevent an `InitialCampaign*` instance from silently losing its `attempt in {1, 2}` or `decision_threshold == 0.5` bounds when passed to a general parent type or revalidated via JSON.
  - Conversely, `InitialCampaign*` subclasses use `@model_validator(mode="before")` (e.g., `_validate_general_request_under_initial_policy`) to allow validated general instances meeting strict bounds to convert explicitly.
  - `final_evaluation.py` enforces `_FINAL_DECISION_MATRIX` (`6` permitted `(JudgeExecutionStatus, JudgeVerdict, FinalCampaignTerminalStatus)` tuples: `COMPLETED+PASS->FINAL_APPROVED`, `COMPLETED+FAIL->FINAL_REJECTED`, `COMPLETED+INCONCLUSIVE->FINAL_INCONCLUSIVE`, `REJECTED+FAIL->FINAL_REJECTED`, `REJECTED+INCONCLUSIVE->FINAL_INCONCLUSIVE`, `FAILED+INCONCLUSIVE->FINAL_FAILED_OR_UNKNOWN`) and strict per-gate feedback compatibility via immutable `MappingProxyType` `FINAL_GATE_FEEDBACK_COMPATIBILITY`.

**Public Boundary & Binding Functions (`50` public functions across `contracts/`):**
- `artifact.py`: `canonical_artifact_uri(identity) -> str`, `validate_artifact_identity_binding(expected_identity, artifact_reference) -> None`, `validate_initial_campaign_artifact_binding(expected_identity, artifact_reference) -> None`
- `metrics_envelope.py`: `validate_metrics_envelope(envelope)`, `validate_initial_campaign_metrics_envelope(envelope)`, `validate_request_metrics_binding(request, envelope)`, `validate_initial_campaign_request_metrics_binding(request, envelope)`
- `gate_result.py`: `validate_gate_result(result) -> GateResult`
- `judge_request.py`: `validate_judge_request(request)`, `validate_initial_campaign_judge_request(request)`
- `judge_feedback.py`: `validate_judge_feedback(feedback)`, `validate_initial_campaign_judge_feedback(feedback)`, `validate_request_feedback_binding(request, feedback)`, `validate_initial_campaign_request_feedback_binding(request, feedback)`
- `judge_gateway.py`: `validate_evaluation_acknowledgement`, `validate_initial_campaign_evaluation_acknowledgement`, `validate_feedback_retrieval_request`, `validate_initial_campaign_feedback_retrieval_request`, `validate_released_validation_feedback`, `validate_initial_campaign_released_validation_feedback`, `validate_feedback_retrieval_result`, `validate_initial_campaign_feedback_retrieval_result`, `validate_request_acknowledgement_binding`, `validate_initial_campaign_request_acknowledgement_binding`, `validate_retrieval_request_result_binding`, `validate_initial_campaign_retrieval_request_result_binding`, `validate_private_released_feedback_binding`, `validate_initial_campaign_private_released_feedback_binding`
- `frozen_candidates.py`: `validate_frozen_champion`, `validate_initial_campaign_frozen_champion`, `validate_frozen_baseline`, `validate_initial_campaign_frozen_baseline`, `validate_champion_validation_binding`, `validate_initial_campaign_champion_validation_binding`, `validate_baseline_validation_binding`, `validate_initial_campaign_baseline_validation_binding`, `validate_champion_released_feedback_binding`, `validate_initial_campaign_champion_released_feedback_binding`, `validate_frozen_candidate_pair`, `validate_initial_campaign_frozen_candidate_pair`
- `final_evaluation.py`: `validate_final_gate_result`, `validate_final_evaluation_request`, `validate_initial_campaign_final_evaluation_request`, `validate_private_final_evaluation_record`, `validate_initial_campaign_private_final_evaluation_record`, `validate_public_final_evaluation_result`, `validate_final_request_private_record_binding`, `validate_initial_campaign_final_request_private_record_binding`, `validate_private_public_final_result_binding`, `validate_initial_campaign_private_public_final_result_binding`

*(Plus `LogicalExperimentIdentity.logical_key()`, `CandidateExecutionIdentity.logical_key()`, `CandidateExecutionIdentity.execution_key()`, and `JudgeRequest.candidate_identity()`.)*

### 2.4 Historical Test Inventory (`M3_Judge_Contract_Proposal_V2/tests/`)

| Test File | Bytes | Lines | AST Test Defs | Executed Items (`step_2_5_8_regression_results.txt`) | Scope & Coverage |
|---|---:|---:|---:|---:|---|
| `tests/test_common.py` | `2,956` | `117` | `8` | `33` | `StrictContract`, `PortableId`, `Sha256Hex`, numeric domains |
| `tests/test_common_hardening.py` | `8,269` | `249` | `19` | `92` | Windows reserved IDs, strict JSON coercion blocks |
| `tests/test_identity.py` | `8,477` | `247` | `16` | `61` | Logical/execution keys & initial-campaign bounds |
| `tests/test_artifact.py` | `13,241` | `351` | `14` | `88` | Canonical URI & path safety grammar |
| `tests/test_identity_policy_hardening.py` | `17,422` | `466` | `17` | `28` | Cross-boundary subclass anti-widening |
| `tests/test_judge_request.py` | `18,079` | `525` | `22` | `133` | `JudgeRequest` validation & specialization |
| `tests/test_metrics_envelope.py` | `16,776` | `445` | `19` | `103` | `JudgeMetricsEnvelope` & request binding |
| `tests/test_gate_result.py` | `12,280` | `358` | `24` | `126` | `G01`–`G14`, `GateContextEntry`, `GateOutcome` |
| `tests/test_judge_feedback.py` | `34,473` | `918` | `30` | `142` | `JudgeFeedback` & request binding |
| `tests/test_judge_feedback_hardening.py` | `34,727` | `835` | `13` | `37` | Hardened JSON/tuple feedback boundary checks |
| `tests/test_judge_gateway.py` | `66,502` | `1,646` | `47` | `220` | Gateway acknowledgements, retrievals, redaction |
| `tests/test_frozen_candidates.py` | `64,893` | `1,619` | `39` | `330` | `FrozenChampion`/`FrozenBaseline`, UTC dates, 0.5 threshold |
| `tests/test_final_evaluation.py` | `90,410` | `2,326` | `34` | `741` | `FinalEvaluationRequest`, private/public records, 22 gates, 49 leaked fields blocked |
| **Total** | — | — | **`302`** | **`2,134`** | Historical `step_2_5_8` run: `2134 passed in 2.58s` |

---

## 3. Workspace 2 — Hardened Synthetic Foundation (`M3_A17_1_Independent_Judge_Foundation_Hardening/`)

### 3.1 Directory Structure & Configuration

```text
M3_A17_1_Independent_Judge_Foundation_Hardening/
  pyproject.toml                     # judge-foundation-synthetic v0.1.0, requires-python >=3.11, dependencies=[]
  configs/synthetic_policy.json      # policy_id="synthetic_demo_policy_v1", policy_version="1.0.0-synthetic", synthetic_only=True
  judge_foundation/                  # 12 pure-stdlib Python modules (unidirectional imports rooted at errors.py)
  tests/{unit,security,recovery,integration}/  # 8 pytest suites (41 AST defs -> 126 items)
  scripts/                           # 7 helper/verification/demo scripts
  docs/, matrices/, raw_logs/, reports/, verification/, v1_preserved_evidence/, deliverables/
```

**Configuration (`configs/synthetic_policy.json`):** Declares `"policy_id": "synthetic_demo_policy_v1"`, `"policy_version": "1.0.0-synthetic"`, `"synthetic_only": true`, `"default_threshold": 0.5`, `"require_integrity_pass": true`, `"require_consistency_pass": true`, `4` synthetic metric rules (`syn_min_auroc >= 0.70`, `syn_min_ap >= 0.65`, `syn_max_brier <= 0.30`, optional `syn_min_specificity >= 0.50`), and `1` baseline comparison rule (`syn_beat_dummy_auroc > 0.05` AUROC margin over dummy baseline).

### 3.2 Module Inventory (`judge_foundation/*.py` — `SYNTHETICALLY_VERIFIED`)

| Module | Bytes / Lines | Important Classes & Functions | Key Validation & Behavior |
|---|---:|---|---|
| `__init__.py` | `609` / `22` | Exports package interface (`__all__`) | Package root |
| `errors.py` | `6,845` / `161` | `FoundationErrorCode` (`11` `JF_*` enums), `FoundationError`, `7` subclasses, `InactiveAdapterMappingEntry`, `INACTIVE_ADAPTER_MAPPING_INVENTORY` | All exceptions format `[CODE] (field_id) msg`; maps `JF_*` cleanly to inactive future V5 equivalents. |
| `numeric_validation.py` | `5,413` / `136` | `validate_finite_float`, `validate_threshold`, `validate_binary_labels`, `validate_probabilities`, `validate_binary_inputs` | Strict int `{0, 1}` labels (blocks `bool`/`float`/`str`); finite `[0.0, 1.0]` probs without clipping; zero raw-array leakage in errors. |
| `metrics.py` | `10,559` / `329` | `MetricSummary`, `CalibrationDiagnostics`, `compute_binary_metrics`, `compute_calibration_diagnostics` | `12` binary metrics at `PROVISIONAL_DEFAULT_THRESHOLD=0.5`, confusion matrix `((TN, FP), (FN, TP))`, Wilcoxon tie-aware AUROC, tie-grouped step AP, explicit `None` + `undefined_reasons`, `ECE`/`MCE`/`BSS` diagnostics. |
| `metric_consistency.py` | `11,861` / `315` | `ConsistencyFinding`, `ConsistencyReport`, `verify_metric_consistency` | Checks required/unexpected keys, finite `[0,1]` bounds, exact confusion matrix orientation (`A17-Q05` swaps detected), `1e-6` tolerance. |
| `artifact_integrity.py` | `14,104` / `311` | `TrustedArtifactMetadata`, `ArtifactVerificationResult`, `is_link_or_reparse_point`, `validate_sha256_hex`, `validate_safe_relative_path`, `resolve_contained_path`, `read_bounded_file_snapshot`, `verify_synthetic_file_identity`, `verify_synthetic_manifest` | `\A[a-f0-9]{64}\Z` + `.isascii()` (`A17-F03`); conservative ASCII POSIX path check blocking ADS colons, schemes, reserved stems, `%`, traversal; fail-closed `os.lstat()` & pre/post `(st_dev, st_ino)` FD checks; explicitly `origin_authenticated=False`, `deserialization_authorized=False`. |
| `ledger.py` | `17,069` / `414` | `LedgerState` (`RESERVED`, `RUNNING`, `COMPLETED`, `FAILED`, `INTERRUPTED`, `RECONCILIATION_REQUIRED`), `LedgerOperationRecord`, `ReservationOutcome`, `SyntheticLedger` | SQLite WAL + `BEGIN IMMEDIATE` + `UNIQUE(idempotency_key)` slot accounting, `DUPLICATE_REPLAY` vs `JF_LEDGER_CONFLICT`, `synthetic_audit_events`. |
| `ledger_recovery.py` | `4,746` / `132` | `RecoveryDecision`, `mark_uncertain_operations_for_reconciliation`, `assess_operation_recovery` | Blocks blind retry on `RUNNING` / `INTERRUPTED` states by transitioning to `RECONCILIATION_REQUIRED`. |
| `policy.py` | `13,957` / `306` | `SyntheticPolicyOutcome` (`SYNTHETIC_PASS/FAIL/INCONCLUSIVE/NOT_APPLICABLE`), `PolicyRule`, `BaselineComparisonRule`, `SyntheticPolicyConfig`, `PolicyEvaluationResult`, `evaluate_synthetic_policy` | Requires `synthetic_only=True` and `policy_version="1.0.0-synthetic"`; always sets `official_judge_verdict=False`. |
| `privacy.py` | `14,217` / `285` | `FieldSchemaSpec`, `SYNTHETIC_FIELD_SCHEMA_SPEC` (`14` allowlisted keys), `SYNTHETIC_PUBLIC_ALLOWLIST`, `sanitize_synthetic_summary`, `serialize_sanitized_summary`, `sanitize_exception_message` | Enforces exact key/type/enum/bounds (`observation_count` strict `int` `0..10_000_000`, `summary_metrics` unit `[0,1]` + `bss <= 1.0`, `verification_metadata` max `3` keys, regex guards), `allow_listed` only. |
| `synthetic_fixtures.py` | `4,485` / `119` | `SyntheticBinaryDataset` & `12` deterministic fixture constructors | Harmless deterministic binary datasets, bundles, policies, and leakage payloads. |
| `synthetic_runner.py` | `7,796` / `193` | `SyntheticDemoReport`, `run_end_to_end_synthetic_demo` | Orchestrates synthetic pass, duplicate replay, fail, and interrupted crash-recovery scenarios. |

### 3.3 Internal Foundation Error Taxonomy (`FoundationErrorCode` — `11` Codes)

`JF_INVALID_INPUT`, `JF_UNDEFINED_METRIC`, `JF_METRIC_MISMATCH`, `JF_UNSUPPORTED_CONFIGURATION`, `JF_INTEGRITY_FAILURE`, `JF_PATH_SAFETY_FAILURE`, `JF_LEDGER_CONFLICT`, `JF_DUPLICATE_OPERATION`, `JF_RECONCILIATION_REQUIRED`, `JF_PRIVACY_VIOLATION`, `JF_INTERNAL_VERIFICATION_FAILURE` *(each paired with an explicit `INACTIVE_NOT_IMPLEMENTED` pointer in `INACTIVE_ADAPTER_MAPPING_INVENTORY`)*.

### 3.4 Hardened Synthetic Foundation Test Inventory (`tests/`)

| Test File | Bytes | Lines | AST Defs | Notes (`wp7_consolidated_pytest.log`) |
|---|---:|---:|---:|---|
| `tests/integration/test_synthetic_pipeline_integration.py` | `1,999` | `52` | `3` | End-to-end demo runner, CLI notice, simulated lstat |
| `tests/recovery/test_ledger_and_recovery.py` | `7,164` | `169` | `5` | Capacity, rollback, concurrent threads, subprocess crash recovery |
| `tests/security/test_artifact_integrity_and_path_safety.py` | `8,360` | `261` | `8` | `42` items (`30` unsafe paths, `12` strict SHA-256); `1` OS symlink `SKIPPED` (`QUAL-02`) |
| `tests/security/test_privacy_and_auth_boundary.py` | `6,333` | `173` | `6` | `14`-field allowlist, `17` bad privacy payloads, `6` bad counts, static AST zero-import test |
| `tests/unit/test_metrics.py` | `6,681` | `145` | `6` | Hand-calculated metrics, tied AP step function, combinatorial AUROC, calibration |
| `tests/unit/test_metric_consistency_and_errors.py` | `4,927` | `120` | `5` | Swap detection (`A17-Q05` 5-sample & 6-sample asymmetric fixtures), undefined mismatch |
| `tests/unit/test_numeric_validation.py` | `2,326` | `83` | `4` | Strict bool/float/str/NaN rejections without raw leakage |
| `tests/unit/test_policy_and_fixtures.py` | `5,487` | `150` | `4` | Exact `>=`/`<=` boundaries, precedence, invalid policy configs |
| **Total** | — | — | **`41`** | **`126` collected -> `125 passed, 1 skipped, 0 failed` (`2.94s`)** |

---

## 4. Known Implementation Limitations (Static + Synthetic Scope)

1. **No Live Shared V5 Integration Yet (`CF-11`, `F-A27-04`):** Provisional Judge `v1.0.0` omits `artifact_role`, `artifact_size_bytes`, `production_lineage_eligible`, `ApprovalUsability`, `completed_at_utc`, and `frozen_pair_digest`, which are governed by Gate A (`M3-A07 V1.1`–`M3-A10 V1.1`) and await Gate B Shared V5 (`2.0.0`) authorization.
2. **Eight Unimplemented Production Adapters (`CF-13`):** Operational `JudgeMetricsEnvelope`, `G14`, `StructuredError` mapping, `DEC-14` signed-manifest transfer, `SB-01` contradiction guard, `SB-02` public projection, production policy gates, and `DEC-15` M3 evaluation MLflow tracking are `PROPOSED_NOT_IMPLEMENTED`.
3. **Platform & Reference Qualifications:** Unprivileged Windows `QUAL-02` symlink skip, external post-check TOCTOU (`A17-Q06`), absent `numpy`/`scikit-learn` cross-verification (`QUAL-01`), and unavailable local `ml/integration/judge_adapter.py` source (`M1-SRC-MISSING-9-FIELDS`).
