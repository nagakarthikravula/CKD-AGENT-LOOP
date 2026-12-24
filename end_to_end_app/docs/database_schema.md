# Database Schema (`APP-A04`)

## Overview

The Jatayuu – CKD backend uses SQLAlchemy 2.x synchronous ORM with SQLite (`PRAGMA foreign_keys=ON` enabled on every connection) and Alembic migrations. All timestamps are stored as timezone-aware UTC datetimes.

## Implemented Tables (11 Application Tables + `alembic_version`)

1. **`users`**
   - `id` (`String(36)`, PK), `email` (`String(320)`, unique, indexed, normalized lowercase), `display_name` (`String(120)`), `password_hash` (`String(255)`), `role` (`ADMIN` | `CLINICAL_STAFF`), `account_status` (`PENDING` | `APPROVED` | `REJECTED` | `DISABLED`), `approved_by_user_id` (FK -> `users.id`, `ON DELETE SET NULL`), `approved_at`, `created_at`, `updated_at`.
2. **`staff_access_requests`**
   - `id` (`String(36)`, PK), `requesting_user_id` (FK -> `users.id`, `ON DELETE RESTRICT`), `reviewer_user_id` (FK -> `users.id`, `ON DELETE SET NULL`), `request_status` (`PENDING` | `APPROVED` | `REJECTED` | `CANCELLED`), `rejection_reason`, `requested_at`, `reviewed_at`, `created_at`, `updated_at`.
3. **`patients`**
   - `id` (`String(36)`, PK), `patient_code` (`String(64)`, unique, indexed), `display_name` (`String(120)`), `synthetic_age_years` (`0..120`), `synthetic_sex` (`FEMALE` | `MALE` | `OTHER` | `UNKNOWN`), `is_synthetic` (`CheckConstraint is_synthetic = 1`), `is_active`, `created_by_user_id` (FK -> `users.id`, `ON DELETE SET NULL`), `created_at`, `updated_at`.
4. **`clinical_observations`**
   - `id` (`String(36)`, PK), `patient_id` (FK -> `patients.id`, `ON DELETE RESTRICT`), `observation_type` (`String(64)`), `observed_at`, `numeric_value` (nullable `Float`), `is_missing` (`Boolean`), `unit` (`String(32)`), `source` (`String(64)`), `is_synthetic` (`CheckConstraint is_synthetic = 1`), `created_at`.
   - Composite index `(patient_id, observation_type, observed_at)`.
   - Check constraint ensures `is_missing = 1` implies `numeric_value IS NULL`.
5. **`assessments`**
   - `id` (`String(36)`, PK), `patient_id` (FK -> `patients.id`, `ON DELETE RESTRICT`), `created_by_user_id` (FK -> `users.id`, `ON DELETE SET NULL`), `assessment_cutoff_at`, `assessment_status` (`DRAFT` | `UNAVAILABLE` | `READY_FOR_MODEL` | `COMPLETED`), `input_schema_version`, `synthetic_provenance`, `is_synthetic`, `created_at`, `updated_at`.
6. **`model_metadata`**
   - `id` (`String(36)`, PK), `model_name`, `model_version`, unique `(model_name, model_version)`, `artifact_uri`, `approval_authority_ref` (provisional), `local_registration_status` (`UNVERIFIED` | `PENDING_VERIFICATION` | `REVOKED`), `provenance_notes`, `created_at`, `updated_at`.
   - Does not confer serving authorization.
7. **`predictions`**
   - `id` (`String(36)`, PK), `assessment_id` (FK -> `assessments.id`, `ON DELETE RESTRICT`, unique), `model_metadata_id` (FK -> `model_metadata.id`, `ON DELETE RESTRICT`), `model_identity`, `model_version`, `probability` (`CheckConstraint 0.0 <= probability <= 1.0`), `prediction_horizon`, `prediction_cutoff_at`, `run_provenance`, `created_at`.
8. **`explanations`**
   - `id` (`String(36)`, PK), `prediction_id` (FK -> `predictions.id`, `ON DELETE RESTRICT`), `explanation_method`, `feature_name`, `signed_contribution`, `contribution_scale`, `explanation_version`, `created_at`.
   - Unique `(prediction_id, explanation_method, feature_name)`.
9. **`worklist_items`**
   - `id` (`String(36)`, PK), `patient_id` (FK -> `patients.id`, `ON DELETE RESTRICT`), `assessment_id` (FK -> `assessments.id`, `ON DELETE SET NULL`), `assigned_to_user_id` (FK -> `users.id`, `ON DELETE SET NULL`), `queue_capacity` (`100` | `200` | `300`), `review_status` (`QUEUED` | `IN_REVIEW` | `REVIEWED` | `DEFERRED`), `queue_position` (`>= 1`), `created_at`, `updated_at`.
10. **`audit_events`**
    - `id` (`String(36)`, PK), `actor_user_id` (FK -> `users.id`, `ON DELETE SET NULL`), `event_type`, `entity_type`, `entity_id`, `outcome` (`SUCCESS` | `FAILURE` | `DENIED`), `request_id`, `summary`, `occurred_at`.
11. **`upstream_integration_records`**
    - `id` (`String(36)`, PK), `record_category` (`EXPERIMENT_METADATA` | `AGENT_EVENT` | `JUDGE_DECISION`), `upstream_run_id`, `upstream_source`, `event_timestamp`, `payload_summary`, `is_authoritative_upstream`, `ingested_at`.
    - Unique `(record_category, upstream_run_id, upstream_source)`.

## Provisional / Upstream-Dependent Fields

- `assessments.input_schema_version` (`provisional-v0`): awaits authoritative ML feature schema.
- `model_metadata.approval_authority_ref`: awaits upstream Judge/artifact signing contract.
- `upstream_integration_records.payload_summary`: provisional read-only placeholder until upstream Agent/Judge schemas are finalized.
