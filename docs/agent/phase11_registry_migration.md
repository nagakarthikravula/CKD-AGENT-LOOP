# Phase 11 SQLite Registry Migration (v1.4.0 -> v1.5.0)

`REGISTRY_SCHEMA_VERSION` is updated from `"1.4.0"` to `"1.5.0"`.
`SUPPORTED_MIGRATABLE_SCHEMA_VERSIONS` supports `"1.0.0"`, `"1.1.0"`, `"1.2.0"`, `"1.3.0"`, `"1.4.0"`, and `"1.5.0"`.

## New Schema v1.5.0 Tables

1. `synthetic_final_authorizations` (`authorization_id PK`, partial unique index `idx_unique_active_final_auth_campaign` ensuring at most one non-`REVOKED` authorization per `campaign_id` while preserving revoked historical rows).
2. `synthetic_holdout_allowances` (`allowance_key PK`, `synthetic_holdout_id UNIQUE`, `authorization_id UNIQUE`, `evaluation_op_id UNIQUE`).
3. `synthetic_final_operations` (`evaluation_op_id PK`, `campaign_id UNIQUE`, `authorization_id UNIQUE`, `allowance_key UNIQUE`, `invocation_count CHECK(0..1)`).
4. `synthetic_final_private_results` (`private_result_id PK`, `evaluation_op_id UNIQUE`, `campaign_id UNIQUE`, `authorization_id UNIQUE`).
5. `synthetic_final_public_results` (`public_result_id PK`, `evaluation_op_id UNIQUE`, `private_result_id UNIQUE`, `campaign_id UNIQUE`).
6. `mock_approved_references` (`approval_id PK`, `campaign_id UNIQUE`, `authorization_id UNIQUE`, `evaluation_op_id UNIQUE`, `freeze_id UNIQUE`, `public_result_id UNIQUE`).
7. `synthetic_final_decisions` (`decision_id PK`, `campaign_id UNIQUE`).

## Migration Guarantees

- Atomic `BEGIN IMMEDIATE` migration from `1.0.0..1.4.0 -> 1.5.0`; injected crash rolls back cleanly preserving prior `schema_version`.
- Historical campaigns and Phase 10 `frozen_champions` remain intact; NO synthetic authorizations or holdout allowances are fabricated for pre-existing freezes.
- Unsupported future `schema_version` values fail closed (`PersistenceError`).
- Note: Co-locating `synthetic_final_private_results` and `synthetic_final_public_results` inside one local SQLite file is a mock-runtime persistence boundary only and is NOT OS/network-enforced production access isolation.
