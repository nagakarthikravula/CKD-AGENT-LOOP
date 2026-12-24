# APP-PRE6-002 Integration Test Plan

## 1. Implemented Synthetic Boundary Tests (`backend/tests/test_pre6_002_integration_boundary.py`)

- `test_pre6_release_verification_always_fails_closed`: verifies `PREDICTION_ENABLED=false`, all 12 release verification categories, checksum-alone rejection, and `REVOKED` rejection.
- `test_pre6_cutoff_retrieval_eligibility_and_fail_closed_provider`: verifies `/api/v1/models/approved` returns `503`, `list_patient_observations_as_of` excludes future observations and preserves genuine `0.0` values, `assess_provisional_input_eligibility` preserves `UNKNOWN` medical history, `FailClosedInferenceProvider.predict` raises `ModelUnavailableError`, and `0` `Prediction`/`Explanation` rows exist.
- Browser test (`frontend/tests/ref2.spec.ts`): verifies invalid measurement (`999` mg/dL) blocks `Continue to Review`, shows `#wiz-err-serum_creatinine` + summary banner with permitted interval `0.05–30 mg/dL`, clears on valid input, and advances to Review.

## 2. Future Golden-Vector Verification Specification (Pending Member 1 Release)

Upon controlled release of `pipeline.joblib` + `manifest.json` + golden test vectors:
1. Verify SHA-256 of `pipeline.joblib` and `manifest.json` + all 12 release verification categories.
2. Feed Member 1's raw golden 37-feature rows through the isolated Python `3.11.9` inference service.
3. Assert predicted positive-class probabilities match Member 1's reference outputs within `1e-6` (or documented tolerance).
