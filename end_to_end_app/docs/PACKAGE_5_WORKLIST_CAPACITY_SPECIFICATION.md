# Package 5 — Worklist & Capacity Specification

- **Ownership Model:** Personal worklists owned per approved `CLINICAL_STAFF` user (`worklist_items.assigned_to_user_id == current_user.id`). Cross-user item mutations return `403 WORKLIST_FORBIDDEN` and persist a `WORKLIST_ACCESS_DENIED` audit event.
- **Permitted Capacities:** `100` (default), `200`, `300`. Enforced by Pydantic (`extra="forbid"`, boolean rejection) and SQLite `CHECK (worklist_capacity IN (100, 200, 300))`.
- **Occupancy Semantics:** `occupied = COUNT(*) FROM worklist_items WHERE assigned_to_user_id = :uid AND is_active = 1`. All active statuses (`QUEUED`, `IN_REVIEW`, `REVIEWED`, `DEFERRED`) count toward capacity. `remaining = max(0, capacity - occupied)`.
- **Patient Archival Interaction:** Archiving a patient sets `is_active = 0` on active `worklist_items` for that patient, freeing slots while retaining historical rows. Restoring a patient does **not** auto-reactivate worklist memberships.
- **Concurrency Strategy:**
  - `add_worklist_item` updates `user_settings.updated_at` first to acquire SQLite's write lock (`PRAGMA busy_timeout=5000`) before counting active items and inserting, backed by partial unique index `uq_worklist_active_owner_patient` (`WHERE is_active = 1`).
  - `update_worklist_capacity` executes a single atomic conditional `UPDATE user_settings SET worklist_capacity = :new_cap WHERE user_id = :uid AND (SELECT COUNT(*) ...) <= :new_cap`, rejecting excessive reductions with `409 CAPACITY_BELOW_OCCUPANCY`.
