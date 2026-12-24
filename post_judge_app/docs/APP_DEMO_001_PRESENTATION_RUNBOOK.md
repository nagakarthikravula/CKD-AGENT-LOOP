# APP-DEMO-001 — 20-Minute Coordinated Evaluation Presentation Runbook

## Time Allocation
1. **0:00–2:00 — Problem & Architecture:** Predict 12-month ≥5% simulated eGFR decline (`simulated_decline_5pct_12m`) with strict separation between ML training, Agent optimization, Judge evaluation, and Clinical Application inference.
2. **2:00–4:00 — Data Engineering (`feature/0-data-engineering`):** 15,560 NHANES + 400 UCI records → 10,000 synthetic patients, 50,000 longitudinal observations, 98.21% KS similarity, zero patient split overlap.
3. **4:00–8:00 — ML Pipeline (`feature/1-ml-pipeline`):** Run `ML_Evaluation_Demo.py` & Unified Dashboard (`127.0.0.1:8765`) showing 37 predictors → 42 transformed features, 5-fold patient-grouped CV, XGBoost historical OOF AUROC `0.8216`.
4. **8:00–11:00 — Autonomous Agent (`feature/2-agent-loop`):** Explain `M2-A34` synthetic isolation guard, MLflow parent-child tracking, and mock champion freeze (`COMPONENT_PACKAGE_REQUIRED` in public GitHub).
5. **11:00–14:00 — Independent Judge (`feature/3-judge`):** Run `judge_foundation/scripts/run_synthetic_demo.py` demonstrating idempotent WAL ledger, `(st_dev, st_ino)` artifact integrity, 12-metric consistency, and fail-closed `RECONCILIATION_REQUIRED`.
6. **14:00–19:00 — Jatayuu CKD Clinical Application (`127.0.0.1:5173`):**
   - Admin login → staff approval & audit log.
   - Staff login → unified equal-column Patient Registration (name/age validation, unit conversion `mg/dL` ↔ `µmol/L`).
   - Patient Profile → `Patient Assessment Readiness` panel, `Record Clinical Observations` (showing `Previous:` reference & historical date entry), `Longitudinal Health Trends`.
   - Automatic `New Assessment` → review auto-retrieved records → submit → Assessment History → PDF report download.
7. **19:00–20:00 — Integration Governance Conclusion:** Show `GET /api/v1/models/approved` → HTTP `503` (`PREDICTION_ENABLED=false`) explaining that patient data preparation is ready while collective Gate B / `DEC-14` / `DEC-15` / `Shared V5` approval remains pending.
