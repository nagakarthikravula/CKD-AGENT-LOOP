# Package 5 — API Contracts

| Method | Path | Auth & CSRF | Purpose |
|---|---|---|---|
| `GET` | `/api/v1/worklists/current/items` | `require_clinical_staff` | List active items on the current staff member's personal worklist with search, status filter, sort, pagination, and capacity summary. |
| `POST` | `/api/v1/worklists/current/items` | `require_clinical_staff` + `X-CSRF-Token` | Add an active synthetic patient to the owner's worklist with atomic capacity and duplicate checks (`201 Created`). |
| `PATCH` | `/api/v1/worklists/current/items/{item_id}` | `require_clinical_staff` + `X-CSRF-Token` | Update manual operational `review_status` (`QUEUED`, `IN_REVIEW`, `REVIEWED`, `DEFERRED`) and/or `notes` for an owned item. |
| `DELETE` | `/api/v1/worklists/current/items/{item_id}` | `require_clinical_staff` + `X-CSRF-Token` | Deactivate worklist membership (`204 No Content`) while preserving underlying patient, observation, assessment, and report records. |
| `GET` | `/api/v1/worklists/current/capacity` | `require_clinical_staff` | Retrieve configured capacity (`100`/`200`/`300`), active occupancy, remaining slots, and utilization percentage. |
| `PATCH` | `/api/v1/worklists/current/capacity` | `require_clinical_staff` + `X-CSRF-Token` | Update configured worklist capacity (`100`/`200`/`300`); rejects (`409`) if current occupancy exceeds requested capacity. |
| `GET` | `/api/v1/worklists/current/summary` | `require_clinical_staff` | Retrieve capacity summary and per-status operational counts for the owner's worklist. |
| `GET` | `/api/v1/analytics/overview` | `require_clinical_staff` | Consolidated bounded descriptive operational analytics (`range=7d|30d|90d|all` or `date_from`/`date_to`). |
| `PATCH` | `/api/v1/users/me` | `get_current_user` + `X-CSRF-Token` | Update permitted self-profile fields (`display_name`); email is read-only; rejects unknown/privileged fields (`422`). |
| `GET` | `/api/v1/users/me/settings` | `get_current_user` | Retrieve persisted per-user preferences (`worklist_capacity`, `default_page_size`, `compact_density`). |
| `PATCH` | `/api/v1/users/me/settings` | `get_current_user` + `X-CSRF-Token` | Update persisted per-user preferences (delegating capacity updates to atomic occupancy validation). |
