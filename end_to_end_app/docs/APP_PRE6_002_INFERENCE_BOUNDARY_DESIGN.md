# APP-PRE6-002 Provisional Inference Boundary Design

**Implementation:** `backend/app/services/inference_boundary.py`

## 1. Separated Responsibilities

1. **Clinical Input Retrieval:** `observation_service.list_patient_observations_as_of(session, patient_id, cutoff_at)`
2. **Input Eligibility (`assess_provisional_input_eligibility`):** Checks patient operational status (`ARCHIVED` -> `BLOCKED_ARCHIVED_PATIENT`), non-missing observations up to cutoff (`INSUFFICIENT_CLINICAL_INPUTS` if empty), and preserves `UNKNOWN` medical history without substituting `NO`. Returns `UNDETERMINED_AWAITING_CONTRACT` while upstream contracts remain unapproved.
3. **Release Verification (`verify_provisional_release_metadata`):** Evaluates all 12 verification categories and fails closed (`is_authorized=False`).
4. **Inference Provider (`InferenceProviderProtocol` / `FailClosedInferenceProvider`):** Abstract boundary; default implementation always raises `ModelUnavailableError` and never loads `.joblib`/`.pkl` artifacts or emits numeric probabilities.
5. **Result Interpretation:** Preserves target semantics (`simulated_decline_5pct_12m`, 12-month simulated eGFR >=5% decline research target — not CKD diagnosis or staging).
6. **Prediction & Explanation Persistence:** Existing `Prediction` and `Explanation` tables remain empty (`0` rows) until Package 6 activation.
