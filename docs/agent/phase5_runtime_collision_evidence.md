# Phase 5 Case-Insensitive Runtime Collision Evidence

## 1. Shared Schema Policy vs Runtime Policy
- Per M1-M2-015 / V4 architectural agreement, `shared.validators.validate_identifier()` continues to permit mixed-case portable identifiers at the schema layer (so legacy serialized mixed-case identifiers validate consistently across OS boundaries, accounting for the 1 remaining schema-only failure `test_stage_c_case_insensitive_identifier_collision_risk_windows` in the 83-test independent audit).
- Phase 5 implements the agreed **runtime identity collision control** inside the persistent campaign registry (`agent/registry.py` and `agent/storage/sqlite_registry.py`) so mixed-case / case-folded collisions cannot overwrite artifacts or bypass uniqueness on Windows case-insensitive filesystems.

## 2. Database & Application Enforcement
1. **`campaigns` table**: Stores `campaign_id_casefold TEXT NOT NULL UNIQUE`. `CampaignRegistry.initialize_campaign()` rejects non-lowercase new `campaign_id` values (`ValueError`) and rejects any case-variant colliding on `campaign_id_casefold` (`IdentityCollisionError`).
2. **`logical_experiments` table**: Stores `experiment_id_casefold TEXT NOT NULL` with `UNIQUE(campaign_id, experiment_id_casefold)`. `CampaignRegistry.reserve_execution()` rejects non-lowercase new `experiment_id` values and raises `IdentityCollisionError` on any case-insensitive collision (including retry lookups or concurrent claims across case variants).
3. **Executable Test Evidence**:
   - `tests/agent/test_registry.py::test_case_insensitive_campaign_and_mixed_case_rejection`
   - `tests/agent/test_reservations.py::test_duplicate_commits_audit_despite_exception_and_casefold_experiment_rejected`
   - `tests/agent/test_concurrent_reservations.py::test_concurrent_claim_same_reservation_and_case_variants`
