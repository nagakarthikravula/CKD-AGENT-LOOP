# APP-PRE6-002 Requirements Traceability Matrix

## 1. Existing Application Audit (`PRE6-02.01`)

| Capability | Classification | Source Evidence |
|---|---|---|
| Stable patient identifiers (`SYN-XXXXXX`) | `IMPLEMENTED_AND_VERIFIED` | `backend/app/services/patient_service.py::_allocate_patient_code` |
| Patient details & age | `IMPLEMENTED_AND_VERIFIED` | `backend/app/models/entities.py::Patient` |
| Diabetes & hypertension history (`YES`/`NO`/`UNKNOWN`) | `IMPLEMENTED_BUT_QUALIFIED` | `Patient.diabetes_history`, `hypertension_history` (strict `0`/`1` gating needed at inference) |
| Observation timestamps (`observed_at` UTC / IST display) | `IMPLEMENTED_AND_VERIFIED` | `backend/app/schemas/clinical.py`, `frontend/src/utils/datetime.ts` |
| Original & canonical measurement values + conversion | `IMPLEMENTED_AND_VERIFIED` | `backend/app/core/clinical_catalog.py` (`ref-conv-v1`) |
| Missing-value representation (never zero-imputed) | `IMPLEMENTED_AND_VERIFIED` | `ClinicalObservation.is_missing`, `numeric_value` |
| Cutoff-filtered historical observation retrieval | `IMPLEMENTED_AND_VERIFIED` | `backend/app/services/observation_service.py::list_patient_observations_as_of` |
| Patient operational status & registration completeness | `IMPLEMENTED_AND_VERIFIED` | `backend/app/services/patient_service.py` (`ACTIVE`/`INACTIVE`/`ARCHIVED`, `COMPLETE`/`INCOMPLETE`) |
| Immutable assessment snapshots | `IMPLEMENTED_AND_VERIFIED` | `backend/app/services/assessment_service.py::_build_snapshot` |
| Auth, RBAC, CSRF & Audit events | `IMPLEMENTED_AND_VERIFIED` | `backend/app/api/deps.py`, `AuditEventRepository` |
| Model metadata, Prediction, Explanation & Upstream tables | `IMPLEMENTED_BUT_QUALIFIED` | `entities.py` (`model_metadata`, `predictions`, `explanations`, `upstream_integration_records`) — schema present, serving disabled |
| Approved model availability check (`/api/v1/models/approved`) | `IMPLEMENTED_AND_VERIFIED` | `backend/app/api/routes/models.py` (HTTP `503` fail-closed) |
| PDF report generation | `IMPLEMENTED_AND_VERIFIED` | `backend/app/services/pdf_report_service.py` |
| Authoritative 37-feature mapper & longitudinal formulas | `DEPENDENT_ON_FINAL_CONTRACT` | Pending Member 1 derivation specs & Shared V5 |
| Urine albumin (`ug/mL`) & urine creatinine (`mg/dL`) | `MISSING` | Deferred until authoritative contract release (`PRE6-02.03`) |

## 2. PRE6-02.02 – PRE6-02.12 Dispositions

| ID | Status | Evidence |
|---|---|---|
| `PRE6-02.01` | `COMPLETE` | Section 1 above |
| `PRE6-02.02` | `COMPLETE` | `docs/APP_PRE6_002_PROVISIONAL_FEATURE_MAPPING.csv` |
| `PRE6-02.03` | `COMPLETE` | `docs/APP_PRE6_002_CLINICAL_DATA_READINESS.md` |
| `PRE6-02.04` | `COMPLETE` | `observation_service.py::list_patient_observations_as_of` + `APP_PRE6_002_CLINICAL_DATA_READINESS.md` |
| `PRE6-02.05` | `COMPLETE` | `backend/app/services/inference_boundary.py` (`FailClosedInferenceProvider`) |
| `PRE6-02.06` | `COMPLETE` | `inference_boundary.py::verify_provisional_release_metadata` + `APP_PRE6_002_RELEASE_VERIFICATION_DESIGN.md` |
| `PRE6-02.07` | `COMPLETE` | `inference_boundary.py::assess_provisional_input_eligibility` |
| `PRE6-02.08` | `COMPLETE` | `observationValidation.ts`, `RegisterPatientPage.tsx`, `BulkObservationForm.tsx`, `ref2.spec.ts` |
| `PRE6-02.09` | `COMPLETE` | `docs/APP_PRE6_002_RUNTIME_COMPATIBILITY_PLAN.md` |
| `PRE6-02.10` | `COMPLETE` | `docs/APP_PRE6_002_FINAL_WORKFLOW_DESIGN.md` |
| `PRE6-02.11` | `PRESERVED` | `FINAL-01` through `FINAL-08` preserved in `APP_PRE6_002_DEFERRED_DECISION_REGISTER.md` |
| `PRE6-02.12` | `COMPLETE` | `backend/tests/test_pre6_002_integration_boundary.py` + `APP_PRE6_002_INTEGRATION_TEST_PLAN.md` |
