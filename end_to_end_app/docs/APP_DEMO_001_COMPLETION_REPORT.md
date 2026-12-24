# APP-DEMO-001 — Coordinated Project Demonstration Completion Report

## 1. Executive Summary
- **Assignment:** `APP-DEMO-001` — Unified Project Demonstration Configuration, Execution, and Evaluation Readiness.
- **Disposition:** `UNIFIED_DEMONSTRATION_PARTIALLY_VERIFIED` (Clinical Application, Data Engineering documentation/evidence, ML Evaluation Demo, Unified Dashboard Launcher, and Judge Synthetic Foundation Demo are verified; external recipient-restricted `M2_Agent_Demo.zip` and `M3_Judge_Demo.zip` packages remain `COMPONENT_PACKAGE_REQUIRED` / pending transfer confirmation, and approved model inference remains disabled).
- **Governance Posture:** `Gate A` `CLOSED` (spec only), `Gate B` `OPEN`, `DEC-14` `OPEN`, `DEC-15` `OPEN`, `Shared V5` `NOT_COLLECTIVELY_APPROVED`, `Controlled R2 release` `WITHHELD`, `M1-A28` `INACTIVE`, `PREDICTION_ENABLED=false`, `GET /api/v1/models/approved` returns HTTP `503`.

## 2. Pinned Component Revisions
- **Data Engineering (`origin/feature/0-data-engineering`):** `8384a37ab6d4065dc012155e59cf35a584fd1d39`
- **ML Pipeline (`origin/feature/1-ml-pipeline`):** `e2987eea19b7919166dffcc4f99e6de9fe1b7e71`
- **Autonomous Agent (`origin/feature/2-agent-loop`):** `ec18868b164367fbf41395f89ec8058829b94ff4`
- **Independent Judge (`origin/feature/3-judge`):** `caa246bd0612f02bca21432c2761366661803d41`
- **Clinical Application (`origin/feature/post-judge-app`):** `943ab9cfcbfd167324ea6b1811ab548389ac0942`

## 3. Application-Owned Helpers & Verification
- Added `post_judge_app/demo/`:
  - `START_DEMO.ps1` (verifies `.venv`, checks ports `8000`/`5173`/`8765`, launches only missing services without terminating unrelated processes).
  - `CHECK_DEMO.ps1` (verifies `/api/v1/health` HTTP `200`, `/api/v1/health/db` HTTP `200`, `/api/v1/models/approved` HTTP `503`, and frontend `200`).
  - `DEMO_README.md` & `components.local.example.json`.
- Verified live clinical app (`127.0.0.1:8000`, `127.0.0.1:5173`), Member 1 `ML_Evaluation_Demo.py` (exit `0`), Member 1 `launcher.py` (`127.0.0.1:8765`, `/api/health` = `200`, `/api/state` = `200`), and Member 3 `judge/synthetic_foundation/scripts/run_synthetic_demo.py` (exit `0`).
