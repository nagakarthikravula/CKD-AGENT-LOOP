# Administrator Module (`APP-A07`)

## Capabilities

- **Dashboard (`GET /api/v1/admin/dashboard`)**: Live database counts (`total_staff`, `pending_requests`, `approved_staff`, `rejected_or_disabled_staff`, `synthetic_patient_count`), database readiness, model unavailability (`approved_model_available=false`, `prediction_enabled=false`), and recent audit events.
- **Staff Requests (`GET /api/v1/admin/staff/requests`, `POST .../approve`, `POST .../reject`)**: Atomic approval/rejection of `StaffAccessRequest` and `User.account_status`, preventing repeated or invalid state transitions.
- **Staff Management (`GET /api/v1/admin/staff`, `POST .../disable`, `POST .../enable`)**: Searchable/filterable directory with non-destructive disable/re-enable and safety guards preventing disabling self or the last active `ADMIN`.
- **Audit Log (`GET /api/v1/admin/audit`)**: Paginated, outcome-filterable audit trail excluding passwords, tokens, and raw request bodies.
