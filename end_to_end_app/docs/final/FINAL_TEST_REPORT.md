# FINAL TEST REPORT

- **Backend Pytest (`post_judge_app/.venv/Scripts/python.exe -m pytest tests -q --tb=short`):** `85 passed, 1 warning` (41.86s).
- **Frontend ESLint (`npm run lint`):** passed (0 errors).
- **TypeScript (`npx tsc -b`):** passed.
- **Production Build (`vite build`):** passed (`641ms`).
- **Playwright Chromium (`npx playwright test`):** `12 passed` (`31.4s`), including `pre6_005.spec.ts` (Admin/Staff separation, 503 boundary, live prediction, reload persistence, PDF generation, FINAL-27 Profile & Settings).
- **Dependency Check (`pip check`):** `No broken requirements found.`
- **Clean-Room Benchmark:** Alembic head `0.470s`, 20-patient seed `240` observations, search `1.24ms`, prep `2.39ms`, inference+persist `6.83ms`, history retrieval `1.51ms`, PDF generation `30.18ms` (`6047` bytes).
