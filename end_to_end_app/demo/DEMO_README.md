# Jatayuu – CKD Coordinated Evaluation Demonstration

## Quick Start (from `end_to_end_app/`)

1. Start the clinical application (and optionally Member 1's materialized Unified Launcher):
   ```powershell
   .\demo\START_DEMO.ps1
   ```
2. Verify all endpoints and fail-closed model governance:
   ```powershell
   .\demo\CHECK_DEMO.ps1
   ```

## Component Endpoints
- **Clinical Portal (Frontend):** `http://127.0.0.1:5173`
- **Clinical API (Backend):** `http://127.0.0.1:8000`
  - Health: `GET /api/v1/health` → `200` (`prediction_enabled: false`)
  - Database: `GET /api/v1/health/db` → `200` (`schema_ready: true`)
  - Approved Model: `GET /api/v1/models/approved` → `503` (`MODEL_UNAVAILABLE`)
- **Unified Evaluation Launcher (Member 1 `evaluation/unified_demo/launcher.py`):** `http://127.0.0.1:8765`
