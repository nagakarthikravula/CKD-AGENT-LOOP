# Package 5 — Database Migration Report

- **Migration Revision:** `a1b2c3d4e5f6` (`package5_worklists_and_settings`)
- **Down Revision:** `7ca67947a9bd` (`package4_assessment_reports`)
- **Schema Additions:**
  - New `user_settings` table (`id`, `user_id` unique FK `users.id` ON DELETE CASCADE, `worklist_capacity IN (100, 200, 300)`, `default_page_size IN (10, 20, 50)`, `compact_density`, `created_at`, `updated_at`).
  - Extended `worklist_items` via `batch_alter_table`: `notes` (`Text`, nullable), `is_active` (`Boolean`, default `1`), and partial unique index `uq_worklist_active_owner_patient` on `(assigned_to_user_id, patient_id) WHERE is_active = 1`.
- **Full-Baseline Preservation Verification (`p5_migration_evidence.txt`):**
  - Before (`7ca67947a9bd`): `patients=20`, `observations=320`, `worklist_items=1`, `reports=1`, digest `ca1127357dc2faf3b0aba38c14875ca1de5177c419502df794867c775bedf232`.
  - After (`a1b2c3d4e5f6 (head)`): `patients=20`, `observations=320`, `worklist_items=1`, `reports=1`, digest `ca1127357dc2faf3b0aba38c14875ca1de5177c419502df794867c775bedf232` (`exact_match: True`).
  - `PRAGMA foreign_keys = 1`, `PRAGMA foreign_key_check` = `0` violations, `PRAGMA integrity_check = ok`, invalid FK and invalid capacity (`150`) rejected at DB level.
