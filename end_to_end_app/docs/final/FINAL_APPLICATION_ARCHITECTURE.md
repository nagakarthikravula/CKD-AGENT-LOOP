# FINAL APPLICATION ARCHITECTURE — Jatayuu CKD

## Runtime Components
1. **Frontend (`post_judge_app/frontend`)**: React 19 + TypeScript + Vite (`127.0.0.1:5173`), cookie-based auth + CSRF (`X-CSRF-Token`), shared `ClinicalMeasurementForm`, Recharts trends, Admin & Staff portals.
2. **Backend (`post_judge_app/backend`)**: FastAPI + SQLAlchemy 2.x + SQLite + Alembic (`127.0.0.1:8000`, head `d4e5f6a7b8c9`).
3. **Portable Published-Model Evaluator (`backend/app/research_model/`)**:
   - `model_bundle.json` (immutable SHA-256 `3bbb3e014c32760deb9cfe18b405c77d9f201d46daf201285ea02fffd01a4102`)
   - `evaluator.py` (embedded stdlib evaluator, numerical parity `< 1e-12` vs `gh-pages` `app.js`)
   - `published_model_feature_dictionary.json` (23-feature contract)
4. **Segregated Persistence**:
   - `research_predictions` table stores synthetic published-model outputs with `classification = 'SYNTHETIC_RESEARCH_INFERENCE_ONLY'`, `source_digest`, and `model_bundle_sha256`.
   - `predictions` and `explanations` remain strictly reserved for future Judge-approved clinical models.
5. **PDF Reporting (`backend/app/services/pdf_report_service.py`)**: ReportLab generator rendering synthetic assessment inputs, approved-model unavailability, and persisted research model output when present.
