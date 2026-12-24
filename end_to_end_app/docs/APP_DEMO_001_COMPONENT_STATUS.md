# APP-DEMO-001 — Component Status Matrix

| Component | Branch / Source | Status | Execution / Evidence Mode | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **1. Data Engineering** | `feature/0-data-engineering` (`8384a37`) | `DOCUMENTATION_ONLY` | Verified repo documentation & metrics | 15,560 NHANES + 400 UCI -> 10,000 synthetic patients, 50,000 records, 98.21% KS similarity, 9/9 quality gates, 35/35 tests |
| **2. ML Pipeline** | `feature/1-ml-pipeline` (`e2987ee`) | `VERIFIED` | `ML_Evaluation_Demo.py` + `launcher.py` | Read-only historical Phase 9/10 OOF metrics (XGBoost AUROC `0.8216`); zero `.joblib` deserialization, zero training |
| **3. Autonomous Agent** | `feature/2-agent-loop` (`ec18868`) | `PACKAGE_REQUIRED` | External `M2_Agent_Demo.zip` not in repo | Standalone source `demo/run_m2_a34_eval_demo.py` (`SYNTHETIC_MOCK_DEMONSTRATION_NOT_CLINICAL_OR_PRODUCTION`) |
| **4. Independent Judge** | `feature/3-judge` (`caa246b`) | `TRANSFER_APPROVAL_REQUIRED` | `M3_Judge_Demo.zip` pending transfer; `judge_foundation` demo `VERIFIED` | `run_synthetic_demo.py` executed (`SYNTHETIC_PASS`, `DUPLICATE_REPLAY`, `RECONCILIATION_REQUIRED`) |
| **5. Jatayuu CKD App** | `feature/post-judge-app` (`943ab9c`) | `VERIFIED` | Live FastAPI (`:8000`) + Vite (`:5173`) | 82 backend tests + 11 Playwright tests; `/api/v1/health` `200`, `/api/v1/health/db` `200`, `/api/v1/models/approved` `503` |
