# Package 4 Manual Verification Guide

1. **Start Backend** (from `post_judge_app\backend` using `.venv`):
   ```powershell
   ..\.venv\Scripts\alembic.exe upgrade head
   ..\.venv\Scripts\python.exe -m app.database.seed
   ..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```
2. **Start Frontend** (from `post_judge_app\frontend`):
   ```powershell
   npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
   ```
3. **Sign In**: Log in at `http://127.0.0.1:5173/login` as an approved Clinical Staff account (or register at `/register` and approve via an Admin account provisioned with `python -m app.cli.create_admin`).
4. **Create Assessment**: Open **New Assessment**, select a synthetic patient and recorded observations, validate, and submit (`SUBMITTED_AWAITING_MODEL`).
5. **View Results & Explanations**: Open **Assessment History** -> **View** (or `/staff/assessments/:id/results`) to inspect the immutable snapshot and the inactive **Prediction & Model Explainability** panel (`MODEL_UNAVAILABLE`).
6. **Generate, Preview & Download PDF**: Click **Generate PDF Report**, then **Preview Report** (`/staff/reports/:id`) or **Download PDF**; also browse all generated reports under **Reports** (`/staff/reports`).
7. **Inspect Storage Safely**: Report metadata is stored in SQLite table `assessment_reports` (`data/jatayuu_ckd.db`); PDF bytes are stored in `data/reports/{report_id}.pdf` (configurable via `REPORT_STORAGE_DIR`).
