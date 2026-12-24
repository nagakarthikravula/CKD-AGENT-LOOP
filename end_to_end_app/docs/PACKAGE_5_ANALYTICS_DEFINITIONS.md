# Package 5 — Operational Analytics Definitions

- **Endpoint:** `GET /api/v1/analytics/overview`
- **Date Filtering:** `range` (`7d`, `30d`, `90d`, `all`) or bounded custom `date_from` + `date_to` (normalized to UTC, max span `366` days; reversed or incomplete ranges return `400`).
- **Query Semantics (Zero Join Duplication):**
  - `patients`: Direct query on `patients` (`created_at` bounded); reports `total`, `active`, `archived`, `by_sex`, and daily `registrations_trend`.
  - `observations`: Direct query on `clinical_observations` (`observed_at` bounded); distinguishes `recorded_count` (`is_missing = False`) from `missing_count` (`is_missing = True`) without converting missing values to `0`.
  - `assessments`: Direct query on `assessments` (`created_at` bounded); counts `draft`, `validated`, `submitted_awaiting_model`, `cancelled`.
  - `reports`: Direct query on `assessment_reports` (`created_at` bounded); separates `total_report_versions` from `distinct_assessments_reported`.
  - `worklist`: Owner-scoped (`assigned_to_user_id == staff_user.id`, `is_active = True`) capacity, occupancy, remaining, utilization %, and status counts.
- **Prohibited Analytics:** Zero CKD risk distributions, diagnostic stages, or ML model metrics (`model_analytics_available = false`, `prediction_executed = false`).
