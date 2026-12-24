# JudgeFeedback Targeted Regression Hardening (M3-DEV-007-H01)

## 1. Assignment Scope
- **Phase / Step:** Phase 2 — Step 2.5.5 (`JudgeFeedback` targeted regression hardening, reference **M3-DEV-007-H01**).
- **Objective:** Close the test coverage gaps identified in **M3-DEV-007-E01** (`M3-JF-001` / `M3-JF-002`) without modifying `contracts/judge_feedback.py`, any previously accepted contracts, existing regression tests, or existing documentation, and without beginning Step 2.5.6 or Phase 3.

---

## 2. Original Baseline
- **Existing combined baseline:** 806 passing tests across 9 test modules (`test_common.py`, `test_common_hardening.py`, `test_identity.py`, `test_artifact.py`, `test_identity_policy_hardening.py`, `test_judge_request.py`, `test_metrics_envelope.py`, `test_gate_result.py`, `test_judge_feedback.py`).
- **Original `tests/test_judge_feedback.py` baseline:** 142 collected pytest items across 30 test functions (14 parameterized -> 126 items; 16 non-parameterized -> 16 items).

---

## 3. New Regression Categories (`tests/test_judge_feedback_hardening.py`)
- **Category A — JSON tuple reconstruction:** General & initial JSON round trips with explicit `isinstance(..., tuple)` checks on `feedback_codes`, `gate_results`, and nested `safe_context`, nested type checks (`GateResult`, `GateContextEntry`, `InitialCampaign*`), immutability checks, and empty `safe_context` / `gate_results` round trips.
- **Category B — Strict Python-mode collection enforcement:** Explicit rejection of Python `list`, `dict`, `str`, and invalid tuple members on `feedback_codes`, `gate_results`, and nested `safe_context` via both constructor and `model_validate`, confirming JSON normalization does not leak into Python mode.
- **Category C — Adversarial JSON reconstruction:** 21 single-field JSON mutations verifying rejection of unknown gate IDs, unknown outcomes, invalid `blocking` types, unknown gate feedback codes, invalid/malformed/duplicate `safe_context` keys/values, unknown top-level and nested fields, unknown/duplicate `feedback_codes`, duplicate `gate_results` IDs, and malformed JSON collection types.
- **Category D — Initial campaign JSON enforcement:** JSON acceptance of attempts `1` and `2`, rejection of attempts `3` and `10000` (while preserving general acceptance), rejection of `bool`/`str`/`float` attempts, and rejection of invalid nested artifact/metrics-envelope attempts.
- **Category E — Corrupted nested object protection:** All 10 `model_construct`/`model_copy` corruption scenarios across `JudgeFeedback`, `InitialCampaignJudgeFeedback`, `FeedbackWrapper`, `validate_judge_feedback`, and `validate_initial_campaign_judge_feedback`, including nested identity/artifact/envelope/gate/context corruption and no-widening enforcement.
- **Category F — Decision consistency isolation:** Targeted `PASS`, `FAIL`, `INCONCLUSIVE`, `REJECTED`, and `FAILED` cases, including `PASS` with nonblocking `FAIL`/`INCONCLUSIVE` gates, `REJECTED` with agreeing gate/aggregate codes and `metrics_envelope`, and positive retention of `PASS` with `eligible_for_champion_selection=False`.
- **Category G — Binding boundary regression:** Request-to-feedback, feedback-to-metrics, initial-campaign attempt `10000` rejection on both inputs, corrupted nested envelope rejection through feedback binding, non-model rejection, and static non-leaking mismatch assertions.
- **Category H — Governance characterization:** Explicit characterization that structural validity and serialization do not prove gate completeness, trusted `blocking` flags, dummy exclusion, content integrity, disclosure authorization, optimization closure, or final holdout approval.

---

## 4. Mapping of Missing Coverage (from M3-DEV-007-E01) to New Test Functions
| Gap Identified in M3-DEV-007-E01 | Covered By (`tests/test_judge_feedback_hardening.py`) |
| :--- | :--- |
| Explicit `isinstance(..., tuple)` assertions after JSON round trip | `test_cat_a_general_and_initial_json_round_trip_preserves_tuples_and_immutability`, `test_cat_a_empty_safe_context_and_empty_gate_results_json_round_trip` |
| Python-mode `list` rejection for `feedback_codes` and nested `safe_context` | `test_cat_b_python_mode_rejects_lists_dicts_strings_and_invalid_members` |
| Invalid nested gate/context rejection during JSON reconstruction | `test_cat_c_adversarial_json_reconstruction_rejects_single_field_mutations` |
| Unknown top-level and nested JSON field rejection | `test_cat_c_adversarial_json_reconstruction_rejects_single_field_mutations` |
| Initial campaign JSON `attempt=10000` rejection | `test_cat_d_initial_campaign_json_rejects_attempts_3_and_10000_while_general_accepts` |
| Direct corrupted `InitialCampaignJudgeMetricsEnvelope` and `CandidateExecutionIdentity` inside `JudgeFeedback` tests | `test_cat_e_corrupted_nested_objects_rejected_across_boundaries` |
| Explicit `PASS` with nonblocking `FAIL` / `INCONCLUSIVE` gate carrying a failure code | `test_cat_f_pass_isolation_and_nonblocking_failure_cases` |

---

## 5. Negative Test Isolation Strategy
Each negative test starts from a complete valid synthetic baseline (`valid_pass_dict`, `valid_pass_json`, or valid constructed records) and mutates one targeted condition at a time. Where appropriate, `exc_info.value.errors()` location prefixes (`loc`) or controlled `JudgeFeedbackValidationError` assertions verify which field or boundary rejected the input.

---

## 6. Overlapping Validation Restrictions
- **PASS with blocking or nonblocking `FAIL` / `INCONCLUSIVE` gate:** Under the current `GateResult` vocabulary, `FAIL` and `INCONCLUSIVE` gates **must** carry a non-null `feedback_code` (cannot be `None`), and `JudgeFeedback` requires every non-null gate `feedback_code` to appear in `feedback_codes`. Because `PASS` currently enforces the conservative sole-success-code rule (`feedback_codes == ("ALL_REQUIRED_GATES_PASSED",)`), any `PASS` containing a `FAIL` or `INCONCLUSIVE` gate necessarily violates both the gate-outcome rule (if blocking) and the sole-success-code rule simultaneously. These two checks cannot be isolated cleanly without changing the provisional `GateResult` / `JudgeFeedback` coexistence rules (`M3-JF-004`).
- **Duplicate `feedback_codes` and `gate_results` IDs in JSON:** Model-level `@model_validator(mode="after")` raises a root `ValidationError` (`loc == ()`) rather than a field-specific location.

---

## 7. JSON vs. Python-Mode Behavior
`JudgeFeedback._prevent_unsafe_feedback_widening` checks `info.mode == "json"` before converting JSON-parsed `list` containers on `feedback_codes`, `gate_results`, and `safe_context` into `tuple`s. In Python mode (`JudgeFeedback(**...)` or `JudgeFeedback.model_validate({...})`), `info.mode == "python"`, so Python `list`, `dict`, and `str` values supplied for tuple fields are strictly rejected.

---

## 8. Nested Corruption Safeguards
`model_construct` and `model_copy(update=...)` create unvalidated instances in memory and must **never** be treated as trusted validation boundaries. Whenever such objects cross `JudgeFeedback(...)`, `model_validate(...)`, a wrapper model (`StrictContract` with `revalidate_instances="always"`), `validate_judge_feedback`, `validate_initial_campaign_judge_feedback`, `validate_request_feedback_binding`, or `validate_initial_campaign_request_feedback_binding`, Pydantic revalidates the entire nested tree and `mode="wrap"` prevents specialized subclasses from silently widening into valid parent types.

---

## 9. Initial Campaign Enforcement
- General `JudgeFeedback` supports attempts `1..10000`.
- `InitialCampaignJudgeFeedback`, `validate_initial_campaign_judge_feedback`, and `validate_initial_campaign_request_feedback_binding` enforce attempts `1..2`.
- JSON payloads carry no Python class tags (type erasure); therefore, the trusted application boundary must select initial-campaign validation using trusted campaign configuration rather than caller-supplied class choice.

---

## 10. Error Sanitization Limitations
Controlled mismatch helpers (`validate_request_feedback_binding`, `validate_initial_campaign_request_feedback_binding`) raise `JudgeFeedbackValidationError` with static messages free of raw identifiers or digests. However, native Pydantic `ValidationError` objects raised by `model_validate` / `model_validate_json` still retain `input_value` internally. Complete public error sanitization (`StructuredError` integration, `M3-JF-007`) remains pending authoritative V4 inspection.

---

## 11. Outstanding Architectural & Semantic Findings (Preserved)
- **M3-MG-001:** Caller-selectable `blocking` status.
- **M3-MG-002:** Unverified gate applicability.
- **M3-MG-003:** Incomplete gate-specific feedback mapping.
- **M3-MG-004:** Potential contradictory safe context.
- **M3-MG-005:** Unverified actual metrics report bytes.
- **M3-MG-006:** Private evidence disclosure risk.
- **M3-JF-003:** Dedicated empirical gate identifiers remain pending.
- **M3-JF-004:** Nonblocking warnings/failures and `PASS` coexistence requires taxonomy coordination.
- **M3-JF-007:** Public error sanitization and `StructuredError` compatibility remain pending.

---

## 12. Remaining Test & Verification Limitations
- All tests use synthetic values only and do not verify actual V4 wire compatibility, actual artifact/manifest SHA-256 bytes, runtime filesystem security, persistent authorization/budget ledgers, or feedback-release authorization.
