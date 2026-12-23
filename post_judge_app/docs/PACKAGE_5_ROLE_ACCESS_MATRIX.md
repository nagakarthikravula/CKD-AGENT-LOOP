# Package 5 — Role & Access Matrix

| Endpoint Group | Anonymous | Pending / Rejected / Disabled | Approved `CLINICAL_STAFF` (Owner) | Approved `CLINICAL_STAFF` (Other User) | `ADMIN` |
|---|---|---|---|---|---|
| `GET /api/v1/worklists/current/*` | `401` | `401` / `403` | Allowed (own worklist only) | Allowed (own empty/separate worklist) | `403` |
| `POST/PATCH/DELETE /api/v1/worklists/current/items*` | `401` / `403` (CSRF) | `401` / `403` | Allowed on owned items (`X-CSRF-Token`) | `403` on other user's `item_id` | `403` |
| `PATCH /api/v1/worklists/current/capacity` | `401` / `403` (CSRF) | `401` / `403` | Allowed (`X-CSRF-Token`) | Scoped to caller's own setting | `403` |
| `GET /api/v1/analytics/overview` | `401` | `401` / `403` | Allowed (shared synthetic clinical + own worklist) | Allowed (own worklist scoped) | `403` |
| `PATCH /api/v1/users/me` | `401` / `403` (CSRF) | `401` / `403` | Allowed (`display_name` only, `X-CSRF-Token`) | Scoped to caller (`me`) | Allowed (`me` only, `X-CSRF-Token`) |
| `GET/PATCH /api/v1/users/me/settings` | `401` / `403` (CSRF) | `401` / `403` | Allowed (`X-CSRF-Token` on `PATCH`) | Scoped to caller (`me`) | Allowed (`X-CSRF-Token` on `PATCH`) |
