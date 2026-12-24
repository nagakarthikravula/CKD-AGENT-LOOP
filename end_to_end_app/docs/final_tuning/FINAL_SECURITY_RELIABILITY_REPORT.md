# FINAL SECURITY & RELIABILITY REPORT

- Cookie JWT + CSRF (`X-CSRF-Token`), RBAC (`ADMIN` vs `CLINICAL_STAFF`), rate limiting, and session `token_version` revocation verified.
- `PREDICTION_ENABLED=false` and `GET /api/v1/models/approved` -> HTTP `503` preserved.
- `research_inference_url` restricted to `embedded://` or `localhost`/`127.0.0.1`.
- Idempotent `research_predictions` persistence prevents duplicate records on refresh/retry; stale snapshots return HTTP `409 STALE_ASSESSMENT_SOURCE`.
