# APP-DEMO-001 — Startup Guide

## 1. Clinical Application (`post_judge_app/`)
From `post_judge_app/`:
```powershell
.\demo\START_DEMO.ps1
.\demo\CHECK_DEMO.ps1
```
Manual equivalent:
- Backend: `$env:PYTHONPATH = "backend"; .\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000`
- Frontend: `cd frontend; npm run dev -- --host 127.0.0.1 --port 5173 --strictPort`

## 2. Unified Evaluation Dashboard (Isolated Materialized Workspace)
```powershell
.\.venv\Scripts\python.exe -B "<EVALUATION_WORKSPACE>\ml_eval\evaluation\unified_demo\launcher.py" --no-browser
```
- URL: `http://127.0.0.1:8765`
- ML CLI Demo: `.\.venv\Scripts\python.exe -B "<EVALUATION_WORKSPACE>\ml_eval\evaluation\ml_demo\ML_Evaluation_Demo.py"`
- Judge Synthetic Foundation Demo: `$env:PYTHONPATH="<EVALUATION_WORKSPACE>\judge_foundation\judge\synthetic_foundation"; .\.venv\Scripts\python.exe -B "<EVALUATION_WORKSPACE>\judge_foundation\judge\synthetic_foundation\scripts\run_synthetic_demo.py"`
