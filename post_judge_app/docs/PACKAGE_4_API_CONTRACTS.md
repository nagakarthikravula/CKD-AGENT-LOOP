# Package 4 API Contracts (`APP-A13` – `APP-A16`)

All endpoints require an authenticated, `APPROVED` `CLINICAL_STAFF` session cookie (`jatayuu_access_token`). `POST` endpoints require `X-CSRF-Token` matching `jatayuu_csrf_token`.

- `GET /api/v1/assessments/{assessment_id}/results` -> `AssessmentResultResponse`: returns immutable snapshot patient/observations, clearly separated `current_patient`, `report_eligible`, `model_available=false`, `prediction_executed=false`, `explanation_available=false`, and `status_notice`.
- `GET /api/v1/assessments/{assessment_id}/explanations` -> `ExplanationAvailabilityResponse`: returns `prediction_executed=false`, `explanation_available=false`, `model_available=false`, `reason_code` (`MODEL_UNAVAILABLE` | `ASSESSMENT_NOT_SUBMITTED`), `predicted_outcome=null`, `feature_contributions=null`.
- `POST /api/v1/assessments/{assessment_id}/reports` -> `201 AssessmentReportResponse`: generates versioned A4 PDF report for `SUBMITTED_AWAITING_MODEL` assessments with valid snapshot (`409` otherwise).
- `GET /api/v1/reports` (`search`, `patient_id`, `assessment_id`, `status`, `date_from`, `date_to`, `limit<=100`, `offset`) -> `AssessmentReportListResponse`.
- `GET /api/v1/reports/{report_id}` -> `AssessmentReportResponse`.
- `GET /api/v1/reports/{report_id}/download` -> `200 application/pdf` (`Content-Disposition: attachment; filename="jatayuu-assessment-report-{short_id}.pdf"`, `Cache-Control: private, no-store`).
- `GET /api/v1/reports/{report_id}/preview` -> `200 application/pdf` (`Content-Disposition: inline; filename="jatayuu-assessment-report-{short_id}.pdf"`, `Cache-Control: private, no-store`).
