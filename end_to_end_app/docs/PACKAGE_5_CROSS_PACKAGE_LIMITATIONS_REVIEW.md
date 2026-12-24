# Package 5 — Cross-Package Limitations Review (P4-L01 to P4-L07)

| ID | Prior Limitation | Package 5 Disposition | Details |
|---|---|---|---|
| **P4-L01** | Incomplete OpenAPI evidence | **Corrected** | Full OpenAPI route inventory captured (`p5_openapi_routes.txt`); confirmed `POST /api/v1/reports/{report_id}/archive` is absent and all Package 4/5 routes match docs. |
| **P4-L02** | Grouped requirements traceability | **Corrected** | Created 20-row atomic `PACKAGE_5_REQUIREMENTS_TRACEABILITY.md` with exact routes, test names, assertions, and evidence files. |
| **P4-L03** | Unexplained `temp_report_files_created: 0` | **Corrected & Explained** | Historical script ran `uvicorn` from `backend/` with relative `./data/reports` while checking `work_dir/data/reports`. Package 5 clean-room explicitly sets `REPORT_STORAGE_DIR` and verified `temp_report_files_created: 1` (`006d8e9e-920f-48b2-a7a8-16a8ef7822a8.pdf`, SHA-256 matched). |
| **P4-L04** | Missing source revision in clean-room | **Corrected** | Recorded `candidate_manifest_sha256: 32b7580c2d5fb645095472e2eec1cac32886dd74397324f31e79c6d767339336` in `p5_clean_room.txt`. |
| **P4-L05** | Detailed authorization & storage evidence | **Verified in Current Scope** | Preserved and re-ran all Package 4 report security/integrity/concurrency tests (`55 passed`). |
| **P4-L06** | Playwright workflow mapping mismatch | **Corrected** | Mapped exact `P5-W01`–`P5-W08` identifiers and assertions in `operational.spec.ts` and traceability matrix. |
| **P4-L07** | Deferred warnings (Vite bundle & Starlette HTTPX) | **Partially Resolved / Accepted Debt** | Vite >500 kB chunk warning **resolved** via `React.lazy` code splitting (`780.02 kB -> 289.28 kB`, 0 warnings). Starlette `httpx` deprecation warning remains accepted non-blocking test-client technical debt; Python 3.11 upstream integration remains future Package 6 work. |
