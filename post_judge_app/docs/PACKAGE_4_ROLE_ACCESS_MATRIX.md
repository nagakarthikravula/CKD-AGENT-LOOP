# Package 4 Role-Action Authorization Matrix

| Action / Endpoint | Anonymous | Pending / Rejected / Disabled | Approved `ADMIN` | Approved `CLINICAL_STAFF` | CSRF Required |
| --- | --- | --- | --- | --- | --- |
| `GET /api/v1/assessments/{id}/results` | `401` | `401`/`403` | `403 FORBIDDEN` | Allow | N/A |
| `GET /api/v1/assessments/{id}/explanations` | `401` | `401`/`403` | `403 FORBIDDEN` | Allow | N/A |
| `POST /api/v1/assessments/{id}/reports` | `401` | `401`/`403` | `403 FORBIDDEN` | Allow (finalized only) | Yes (`X-CSRF-Token`) |
| `GET /api/v1/reports`, `/reports/{id}` | `401` | `401`/`403` | `403 FORBIDDEN` | Allow | N/A |
| `GET /api/v1/reports/{id}/preview`, `/download` | `401` | `401`/`403` | `403 FORBIDDEN` | Allow | N/A |
