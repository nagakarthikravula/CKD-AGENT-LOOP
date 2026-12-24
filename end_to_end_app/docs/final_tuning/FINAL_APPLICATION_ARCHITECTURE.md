# FINAL APPLICATION ARCHITECTURE

- **Frontend:** React 19 + TypeScript + Vite (`127.0.0.1:5173`), cookie JWT + CSRF, `PredictionScoreCard` single-score horizontal scale, clean staff & admin portals.
- **Backend:** FastAPI + SQLAlchemy 2.x + SQLite + Alembic (`127.0.0.1:8000`, head `e5f6a7b8c9d0`).
- **Embedded Evaluator:** `backend/app/research_model/` (`model_bundle.json`, `evaluator.py`, `risk_classification.py`, `published_model_feature_dictionary.json`).
- **Persistence:** Segregated `research_predictions` table (`primary_model_probability`, `prediction_score_percent`, `risk_category`, `risk_band_version`, `source_digest`). `predictions` and `explanations` remain at `0` rows.
