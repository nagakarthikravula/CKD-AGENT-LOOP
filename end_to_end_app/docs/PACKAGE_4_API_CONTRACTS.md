# Package 4 — API Contracts

Authoritative implemented endpoints for Package 4 (`APP-A13` to `APP-A16`):

| Method | Path | Auth & CSRF | Purpose |
|---|---|---|---|
| `GET` | `/api/v1/assessments/{assessment_id}/results` | `require_clinical_staff` | Return immutable snapshot results and inactive prediction status (`prediction_executed=false`). |
| `GET` | `/api/v1/assessments/{assessment_id}/explanations` | `require_clinical_staff` | Return inactive explainability status (`explanation_available=false`, `items=[]`). |
| `POST` | `/api/v1/assessments/{assessment_id}/reports` | `require_clinical_staff` + `X-CSRF-Token` | Generate versioned immutable synthetic PDF report for a `SUBMITTED_AWAITING_MODEL` assessment (`201 Created`). |
| `GET` | `/api/v1/reports` | `require_clinical_staff` | Paginated, filterable listing of generated synthetic assessment reports. |
| `GET` | `/api/v1/reports/{report_id}` | `require_clinical_staff` | Retrieve persisted metadata and SHA-256 digest for a report. |
| `GET` | `/api/v1/reports/{report_id}/preview` | `require_clinical_staff` | Stream verified PDF bytes with `Content-Disposition: inline` and `Cache-Control: private, no-store`. |
| `GET` | `/api/v1/reports/{report_id}/download` | `require_clinical_staff` | Stream verified PDF bytes with `Content-Disposition: attachment` and `Cache-Control: private, no-store`. |

> Note (`P4-Q01`): `POST /api/v1/reports/{report_id}/archive` is **not** implemented in Package 4; generated reports are immutable records (`GENERATED`).
