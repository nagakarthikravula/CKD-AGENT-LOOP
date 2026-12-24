# Package 3 Role-Action Authorization Matrix

| Endpoint Group | Anonymous | Pending / Rejected / Disabled | Approved `ADMIN` | Approved `CLINICAL_STAFF` | CSRF Required (Mutations) |
| --- | --- | --- | --- | --- | --- |
| `GET /api/v1/health`, `/health/db` | Allow (`200`) | Allow (`200`) | Allow (`200`) | Allow (`200`) | N/A |
| `GET /api/v1/models/approved` | `503` (Unavailable) | `503` | `503` | `503` | N/A |
| `GET /api/v1/admin/*`, `POST /api/v1/admin/*` | `401` | `401`/`403` | Allow | `403 FORBIDDEN` | Yes (`X-CSRF-Token`) |
| `GET /api/v1/clinical/dashboard`, `/observation-catalog` | `401` | `401`/`403` | `403 FORBIDDEN` | Allow | N/A |
| `GET/POST/PATCH /api/v1/patients/*` | `401` | `401`/`403` | `403 FORBIDDEN` | Allow (shared synthetic cohort) | Yes (`X-CSRF-Token`) |
| `GET/POST /api/v1/patients/{id}/observations`, `/trends` | `401` | `401`/`403` | `403 FORBIDDEN` | Allow (active patient for `POST`) | Yes (`X-CSRF-Token`) |
| `GET/POST/PATCH /api/v1/assessments/*` | `401` | `401`/`403` | `403 FORBIDDEN` | Allow (active patient; immutable after submit) | Yes (`X-CSRF-Token`) |

## Policy Notes
- **Shared Synthetic Cohort**: All approved `CLINICAL_STAFF` accounts share access to the synthetic demonstration cohort in this MVP; object-level cross-patient observation mismatches (`obs.patient_id != target_patient_id`) are rejected server-side (`404`/`422`).
- **Admin Separation**: `ADMIN` accounts manage staff access and audit logs and do not automatically receive clinical mutation privileges (`403 FORBIDDEN`).
