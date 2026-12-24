# Package 3 Verification Report (`APP-A08` – `APP-A12`)

## 1. Backend Regression (`post_judge_app\.venv\Scripts\python.exe`)
- **Python Executable**: `C:\Users\ASUS\OneDrive\Documents\VSCode,Note\project\CKD-AGENT-LOOP\post_judge_app\.venv\Scripts\python.exe` (Python `3.12.0`)
- **`pip check`**: `No broken requirements found.`
- **Final Pytest Suite (`python -m pytest -v`)**: `47 collected, 47 passed, 0 failed, 0 skipped, 0 deselected, 1 warning` (`9.74s`).
  - Historical V1 timing reconciliation: initial clean-room `pytest` ran in `9.69s` (46 tests) and V1 archive log capture ran in `10.07s` (46 tests); post-remediation V2 suite with the added `test_assessment_stale_snapshot_archived_submit_and_status_injection_guards` test ran `47 passed` in `9.74s`.
  - Warning: `StarletteDeprecationWarning` on `httpx` in `fastapi/testclient.py:1` (documented technical debt).

## 2. Frontend & Playwright Verification
- `npm run lint`: passed (`0` errors).
- `npx tsc -b`: passed (`0` errors).
- `npm run build`: passed (`vite build`, `dist/` generated cleanly).
- `npx playwright test --reporter=list`: `5 passed, 0 failed` (`11.9s`) in Chromium against isolated disposable SQLite (`pw_test.db`) and isolated test servers (`127.0.0.1:5175` / `127.0.0.1:8015`).

## 3. Database Migration & Authenticated Clean-Room Reproduction
- Full-baseline incremental migration `e10a1b8e3d44` -> `05464d525cfc`: `Exact Match: True` (`patients=20`, `clinical_observations=320`, `fk_on=1`, `fk_violations=0`, `integrity_check=ok`).
- Authenticated clean-room workflow (`P3-Q05`): fresh `.venv`, `pip install -r backend/requirements.txt`, `alembic upgrade head`, `seed`, approved synthetic staff login, `GET /api/v1/clinical/dashboard` (`200`), `GET /api/v1/patients` (`200`), `POST /observations` (`201`), `POST /assessments` (`201`), `POST /validate` (`200`), `POST /submit` (`200`, `prediction_executed=False`), `GET /api/v1/models/approved` (`503`), `Settings(prediction_enabled=True)` (`ValidationError`).
