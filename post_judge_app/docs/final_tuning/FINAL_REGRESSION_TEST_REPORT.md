# FINAL REGRESSION TEST REPORT

- **Backend Pytest (`post_judge_app/.venv/Scripts/python.exe -m pytest tests -q --tb=short`):** `86 passed, 1 warning` (`40.96s`).
- **Frontend ESLint + `tsc -b` + `vite build`:** passed (`543ms`).
- **Playwright Chromium (`npx playwright test`):** `12 passed` (`31.4s`).
- **3-Band Cloned DB + PDF Check (`pypdf`):** `SYN-DEMO-3256` (`19.90%`, Low Risk, `5525` bytes), `SYN-DEMO-7221` (`62.87%`, Moderate Risk, `5542` bytes), `SYN-DEMO-2330` (`81.34%`, High Risk, `5530` bytes), `clutter=False`.
