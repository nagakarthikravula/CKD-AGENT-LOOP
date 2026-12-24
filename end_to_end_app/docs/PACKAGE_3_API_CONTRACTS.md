# Package 3 API Contracts (`APP-A08` – `APP-A11`)

All endpoints require an authenticated, `APPROVED` `CLINICAL_STAFF` session cookie (`jatayuu_access_token`). State-changing `POST` and `PATCH` endpoints also require `X-CSRF-Token` matching `jatayuu_csrf_token`.

## APP-A08 — Clinical Dashboard
- `GET /api/v1/clinical/dashboard` -> `ClinicalDashboardResponse`: live `total_patients`, `active_patients`, `archived_patients`, `total_observations`, `total_assessments`, `draft_assessments`, `submitted_assessments`, `recent_patients`, `recent_observations`, `recent_assessments`, `model_available=false`, `prediction_enabled=false`, `synthetic_only=true`.
- `GET /api/v1/clinical/observation-catalog` -> `list[ObservationCatalogItem]`: supported application observation keys, display labels, and required units.

## APP-A09 — Patient Management
- `GET /api/v1/patients` (`search`, `status=active|archived|all`, `limit<=100`, `offset`) -> `PatientListResponse`
- `POST /api/v1/patients` (`PatientCreateRequest`, `extra="forbid"`) -> `201 PatientRecordResponse` (duplicate `patient_code` -> `409`)
- `GET /api/v1/patients/{patient_id}` -> `PatientRecordResponse` (`404` if missing)
- `PATCH /api/v1/patients/{patient_id}` (`PatientUpdateRequest`, `extra="forbid"`) -> `PatientRecordResponse` (`409` if archived)
- `GET /api/v1/patients/{patient_id}/summary` -> `PatientSummaryResponse`
- `POST /api/v1/patients/{patient_id}/archive` -> `PatientRecordResponse` (`is_active=false`, preserves history)
- `POST /api/v1/patients/{patient_id}/restore` -> `PatientRecordResponse` (`is_active=true`)

## APP-A10 — Clinical Observations & Health Trends
- `GET /api/v1/patients/{patient_id}/observations` (`observation_type`, `date_from`, `date_to`, `limit<=200`, `offset`) -> `ObservationListResponse`
- `POST /api/v1/patients/{patient_id}/observations` (`ObservationCreateRequest`, finite `>= 0` or `is_missing=true` with `numeric_value=null`) -> `201 ObservationRecordResponse` (`409` if archived or duplicate timestamp)
- `GET /api/v1/patients/{patient_id}/observations/{observation_id}` -> `ObservationRecordResponse` (`404` on cross-patient mismatch)
- `GET /api/v1/patients/{patient_id}/trends` (`observation_type`, `date_from`, `date_to`) -> `PatientTrendsResponse` (chronological points; missing values stay `null`)

## APP-A11 — Structured CKD Assessments
- `POST /api/v1/assessments` -> `201 AssessmentRecordResponse` (`DRAFT`, rejects archived patients `409` and cross-patient observations `422`)
- `GET /api/v1/assessments` (`patient_id`, `status`, `limit<=100`, `offset`) -> `AssessmentListResponse`
- `GET /api/v1/assessments/{assessment_id}` -> `AssessmentRecordResponse`
- `PATCH /api/v1/assessments/{assessment_id}` -> `AssessmentRecordResponse` (`409` if `SUBMITTED_AWAITING_MODEL` or `CANCELLED`)
- `POST /api/v1/assessments/{assessment_id}/validate` -> `AssessmentRecordResponse` (`VALIDATED`, captures `input_snapshot`)
- `POST /api/v1/assessments/{assessment_id}/submit` -> `AssessmentRecordResponse` (`SUBMITTED_AWAITING_MODEL`, `prediction_status="NOT_EXECUTED"`, `prediction_executed=false`, `model_available=false`)
- `POST /api/v1/assessments/{assessment_id}/cancel` -> `AssessmentRecordResponse` (`CANCELLED`)
- `GET /api/v1/patients/{patient_id}/assessments` -> `AssessmentListResponse`
