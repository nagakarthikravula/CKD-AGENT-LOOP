# Package 5 — Verification Report (V2 Qualification Closure)

- **Python Interpreter:** `post_judge_app/.venv/Scripts/python.exe` (Python 3.12.0)
- **Dependency Integrity:** `pip check` -> `No broken requirements found.`
- **Backend Pytest:**
  - Baseline: `51 passed, 1 warning in 14.46s` (`p5_baseline_pytest.txt`).
  - V1 Closure: `55 passed, 1 warning in 18.09s` (`p5_final_pytest.txt`).
  - V2 Final Qualification: **`56 passed, 1 warning in 19.50s`** (`p5_v2_pytest.txt`).
- **Frontend Verification (`p5_v2_frontend_checks.txt`):**
  - `npm run lint`: passed (0 errors).
  - `npx tsc -b`: passed (0 errors).
  - `npm run build`: passed; baseline `780.02 kB` (`222.48 kB` gzip) -> V1 `289.31 kB` (`90.97 kB` gzip) -> V2 **`289.35 kB` (`91.00 kB` gzip)** with **0** Vite `>500 kB` chunk warnings.
- **Playwright Chromium:**
  - Baseline: `7 passed (14.8s)`; V1: `8 passed (18.4s)`; V2 Final: **`8 passed (19.3s)`** (`p5_v2_playwright.txt`) at `1280x800` desktop and `390x844` mobile.
- **Full Legacy Migration Preservation (`p5_v2_migration_evidence.txt`):** `7ca67947a9bd -> a1b2c3d4e5f6 (head)`, all 8 legacy domain tables + PDF SHA-256 preserved (`exact_match: True`, `fk_violations: 0`, `integrity_check: ok`).
- **V2 Authenticated Clean-Room (`p5_v2_clean_room.txt`):** 204-file canonical manifest (`75ecc2cffb0203345629999582a672720237e0ae2bf754e1d11d125f111279ec`), `56 passed, 1 warning in 17.72s`, `temp_report_files_created: 1`, `PRE_COUNTS/POST_COUNTS predictions=0 explanations=0`, `models/approved=503`.
