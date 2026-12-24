# CKD-AGENT-LOOP (Jatayuu – CKD)

**Autonomous Feedback-Driven Machine Learning Agent, Independent Judge, Synthetic Longitudinal Data Pipeline, and Full-Stack Clinical Research Application for Chronic Kidney Disease (CKD) Progression Prediction.**

> **Research Prototype Disclaimer:** This repository is an academic and research prototype built on **synthetic/simulated patient data**. It is **not** clinically validated, **not** intended for real-world medical diagnosis or treatment, and does **not** include restricted evaluation datasets or raw clinical records in version control.

---

## 1. Project Overview

`CKD-AGENT-LOOP` integrates five collaborative engineering components into a unified research platform for predicting 12-month simulated estimated glomerular filtration rate (eGFR) decline (`simulated_decline_5pct_12m`) in Chronic Kidney Disease patients:

1. **Synthetic Data Engineering & Longitudinal Timeline Pipeline (`timeline/`, `scripts/phase_*.py`)** — Generates statistically grounded synthetic patient cohorts and leak-free landmark timelines from public reference distributions (NHANES / UCI CKD).
2. **ML Training & Evaluation Pipeline (`ml/`, `evaluation/`, `runtime/`)** — Implements patient-grouped cross-validation, train-partition-only preprocessing, Logistic Regression, Random Forest, and XGBoost models, plus a read-only evaluation dashboard (`evaluation/unified_demo`).
3. **Autonomous Agent Loop (`agent/`, `shared/`, `synthetic_adapters/`)** — Implements an autonomous optimization, hyperparameter search (Optuna), experiment tracking (MLflow), recovery, and selection controller over mock/synthetic adapters.
4. **Independent Judge (`judge/`)** — Enforces strict schema contracts (`contracts_proposal_v2`), data/artifact isolation, and hardened synthetic evaluation gates (`synthetic_foundation`).
5. **Jatayuu – CKD Full-Stack Web Application (`end_to_end_app/`)** — A FastAPI + SQLite/Alembic + React/TypeScript web application for staff/admin workflows, patient risk assessments, analytics, and PDF report generation using a portable published research model bundle.

---

## 2. Problem Statement

Chronic Kidney Disease progression is nonlinear and heterogeneous across patients. Building trustworthy ML models for longitudinal risk prediction faces three core challenges:
- **Data Privacy & Scarcity:** Real longitudinal clinical records are restricted and difficult to share across teams.
- **Temporal Data Leakage:** Naive row-level splitting or post-cutoff feature inclusion invalidates progression models.
- **Unverified Model Selection:** Automated tuning loops can overfit or leak validation/holdout signals without an independent evaluation boundary.

---

## 3. Project Objectives

- Generate privacy-preserving, statistically realistic synthetic longitudinal CKD cohorts with strict temporal cutoff enforcement.
- Build reproducible, leakage-free ML training and evaluation pipelines with patient-grouped cross-validation.
- Design an autonomous agent loop capable of planning, optimizing, and selecting candidate models under budget and safety constraints.
- Enforce an independent Judge boundary to validate candidate artifacts without exposing holdout/final evaluation data.
- Deliver an end-to-end web interface for clinical research staff to record assessments, run risk scoring, and generate patient-oriented PDF reports.

---

## 4. Key Features

### Implemented Features
- **Synthetic Data & Timeline Engine:** 11-phase data pipeline (`scripts/phase_01_inspection.py` through `phase_11f_ml_handover.py`) using Gaussian Copula synthesis, Monte Carlo longitudinal simulation, landmarking at months `{0, 6, 12}`, and automated leakage/red-team validation.
- **ML Pipeline & Evaluation Dashboard:** Patient-grouped 5-fold `StratifiedGroupKFold`, separate linear/tree preprocessing pipelines, Logistic Regression, Random Forest, and XGBoost training workers, plus standalone read-only evaluation demos (`evaluation/ml_demo/ML_Evaluation_Demo.py` and `evaluation/unified_demo/launcher.py`).
- **Autonomous Agent Loop:** Planner, budget manager, Optuna search-space optimizer, MLflow tracking integration, persistent state/recovery, and synthetic adapter isolation guards.
- **Independent Judge:** Strict Pydantic v2 contracts (`judge/contracts_proposal_v2`) and synthetic evaluation foundation (`judge/synthetic_foundation`) separating validation feedback from final evaluation records.
- **Full-Stack Web App (`end_to_end_app/`):** Role-based authentication (Argon2 + JWT/CSRF), patient registration & worklists, 4-step clinical assessment workflow, risk gauge & trend visualizations (Recharts), and automated PDF report generation (ReportLab / PyPDF).

### Planned / Pending Integration Features
- Live cross-component runtime binding between the real ML worker, Agent controller, and Independent Judge (currently isolated behind synthetic/mock adapters and package contracts).
- Upstream live model-artifact synchronization into `end_to_end_app` (currently uses a portable `model_bundle.json` research model).
- Deployment with external production databases (e.g., PostgreSQL) and clinical EHR standards (FHIR).

---

## 5. Technology Stack

| Layer | Technologies |
|---|---|
| **Data Engineering** | Python 3.12, Pandas, NumPy, SciPy, Scikit-learn, Matplotlib, Seaborn |
| **Machine Learning** | Scikit-learn, XGBoost, Joblib, MLflow, Pydantic, PyYAML |
| **Autonomous Agent** | Optuna, MLflow, Pydantic, PyYAML |
| **Independent Judge** | Python, Pydantic v2, Pytest |
| **Web Backend** | FastAPI, Uvicorn, SQLAlchemy, Alembic, Argon2-cffi, PyJWT, ReportLab, PyPDF |
| **Web Frontend** | React 19, TypeScript 6, Vite 8, React Router 7, Recharts, Lucide React |
| **Testing & QA** | Pytest, ESLint, TypeScript (`tsc`), Playwright |

---

## 6. System Architecture

```text
+-------------------------------------------------------------------------+
|                        CKD-AGENT-LOOP Architecture                      |
+-------------------------------------------------------------------------+
|                                                                         |
|  [1. Data Engineering] (timeline/, scripts/phase_*.py)                  |
|     NHANES/UCI Refs -> Gaussian Copula -> Longitudinal Sim -> Landmarks |
|                                  |                                      |
|                                  v                                      |
|  [2. ML Pipeline] (ml/, evaluation/)                                    |
|     Grouped CV -> Preprocessing -> LR / RF / XGBoost -> Candidate       |
|                                  ^                        |             |
|                                  |                        v             |
|  [3. Autonomous Agent] (agent/)  |   [4. Independent Judge] (judge/)    |
|     Planner + Optuna + MLflow ---+--> Contracts & Gate Evaluation       |
|                                                                         |
|  [5. Jatayuu-CKD Web App] (end_to_end_app/)                             |
|     React/Vite UI <---> FastAPI + SQLAlchemy/SQLite + Published Bundle  |
|                                                                         |
+-------------------------------------------------------------------------+
```

---

## 7. Project Directory Structure

```text
CKD-AGENT-LOOP/
├── agent/                  # Autonomous CKD agent loop, planner, Optuna, tracking
├── configs/                # YAML configurations (ML development & agent configs)
├── demo/                   # Agent demonstration scripts and guides
├── docs/                   # Cross-component documentation (data, ml, agent, judge, shared)
├── end_to_end_app/         # Jatayuu-CKD full-stack web application
│   ├── backend/            # FastAPI backend, Alembic migrations, SQLAlchemy models, tests
│   ├── frontend/           # React + TypeScript + Vite frontend, Playwright tests
│   ├── START_JATAYUU.ps1   # Windows launcher for backend + frontend
│   └── STOP_JATAYUU.ps1    # Windows stop script
├── evaluation/             # Portable ML & unified evaluation dashboards
├── integration_tests/      # Agent cross-module integration tests
├── judge/                  # Independent Judge contracts & synthetic evaluation foundation
├── ml/                     # Member 1 ML training, CV, preprocessing, and verification
├── reports/                # Published evaluation reports & figures
├── runtime/                # Isolated ML runtime helpers
├── scripts/                # Data engineering phases (01-11f), ML & agent runner scripts
├── shared/                 # Shared contracts/utilities for agent & adapters
├── synthetic_adapters/     # Synthetic adapters for agent loop testing
├── synthetic_fixtures/     # Synthetic fixtures for agent loop verification
├── tests/                  # Root test suites (data pipeline, ML phases, agent, shared)
├── timeline/               # Longitudinal timeline, landmark, and leakage modules
├── .env.example            # Root environment variable template
├── .gitignore              # Repository-wide ignore rules
├── requirements.txt        # Consolidated Python dependencies (Data/ML/Agent/Judge)
├── requirements.in         # ML pipeline direct dependencies
├── requirements-agent.txt  # Agent loop direct dependencies
└── README.md               # This file
```

---

## 8. Prerequisites

- **Python**: 3.11+ (3.11.9 recommended for `ml/` strict environment checks; 3.12 supported for `end_to_end_app/`, `timeline/`, `agent/`, and `judge/`).
- **Node.js**: 20+ / 24 LTS and **npm** (for `end_to_end_app/frontend`).
- **Git**: For repository management.

---

## 9. Installation Instructions

### A. Core Python Components (Data Engineering, ML, Agent, Judge)

```bash
# Create and activate a virtual environment
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

# Install consolidated Python dependencies
pip install -r requirements.txt
```

*(Optional)* For strict component-pinned environments, use `requirements-lock.txt` (ML) or `requirements-agent-lock.txt` (Agent).

### B. Full-Stack Web Application (`end_to_end_app`)

The web backend uses its own virtual environment to isolate FastAPI/SQLAlchemy/PDF dependencies:

```bash
cd end_to_end_app
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt

cd frontend
npm install
```

---

## 10. Environment Configuration

Never commit `.env` files, API keys, or credentials.

1. **Root (optional):** Copy `.env.example` to `.env` if setting `MLFLOW_TRACKING_URI`.
2. **Web Backend:** Copy `end_to_end_app/.env.example` to `end_to_end_app/.env` and set a strong `SECRET_KEY`.
3. **Web Frontend:** Copy `end_to_end_app/frontend/.env.example` to `end_to_end_app/frontend/.env` (defaults `VITE_API_BASE_URL=http://127.0.0.1:8000`).

---

## 11. Database Setup (`end_to_end_app`)

From `end_to_end_app/backend` (with `end_to_end_app/.venv` activated):

```bash
python -m alembic upgrade head
python -m app.database.seed
python -m app.cli.create_admin
```

*(Optional)* Seed synthetic research demo records:
```bash
python -m app.cli.seed_research_demo
```

---

## 12. Running Each Component

### 1. ML Evaluation & Unified Dashboard (Read-Only, Zero Training)
```bash
# CLI summary demo
python -B evaluation/ml_demo/ML_Evaluation_Demo.py

# Localhost web dashboard (http://127.0.0.1:8765)
python -B evaluation/unified_demo/launcher.py
```

### 2. Autonomous Agent Standalone Demo
```bash
python run_standalone_demo.py --workspace ./demo_workspace
```

### 3. Data Engineering Pipeline
Requires raw reference datasets placed under `data/` (excluded from Git):
```bash
python scripts/phase_01_inspection.py
# Subsequent phases: phase_02a through phase_11f
```

### 4. End-to-End Web Application (`end_to_end_app`)
Start Backend (`http://127.0.0.1:8000`) from `end_to_end_app/backend`:
```bash
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
Start Frontend (`http://127.0.0.1:5173`) from `end_to_end_app/frontend`:
```bash
npm run dev
```
Or on Windows, run the complete application with:
```powershell
cd end_to_end_app
.\START_JATAYUU.ps1
```

---

## 13. Testing Instructions

### Judge Suites
```bash
# Judge Contracts v2
cd judge/contracts_proposal_v2
PYTHONPATH=. pytest tests -q

# Judge Synthetic Foundation (from repo root)
PYTHONPATH=judge/synthetic_foundation pytest judge/synthetic_foundation/tests -q
```

### Agent Loop & Shared Suites
```bash
pytest tests/agent tests/shared integration_tests -q
```

### ML Pipeline Suites
```bash
pytest tests/test_phase1_inspection.py tests/test_phase2_contracts.py tests/test_phase3_config.py -q
```
*(Note: `test_phase3_environment.py` checks for Python 3.11, and `test_phase5_*` / `test_phase6_*` require `data/schema/feature_schema.json` generated by the data pipeline.)*

### Data Engineering Suites
Requires generated `outputs/` from `scripts/phase_01..11f`:
```bash
pytest tests/test_data_pipeline.py tests/test_timeline_builder.py -q
```

### Full-Stack Web App Suites
```bash
# Backend (using end_to_end_app/.venv)
cd end_to_end_app/backend
..\..\end_to_end_app\.venv\Scripts\python.exe -m pytest tests -q

# Frontend Lint & Build
cd end_to_end_app/frontend
npm run lint
npm run build
```

---

## 14. Team Contributions

| Component | Branch | Primary Contributor |
|---|---|---|
| Data Engineering & Timeline Pipeline | `feature/0-data-engineering` | `Prasad264-hit` |
| ML Pipeline & Evaluation Dashboard | `feature/1-ml-pipeline` | `nagakarthikravula` |
| Autonomous Agent Loop | `feature/2-agent-loop` | `venkat-070` |
| Independent Judge & Contracts | `feature/3-judge` | `ppraveenkumar1921` |
| Jatayuu – CKD Full-Stack Web App | `dashboard_ui/end_to_end_app` | `dhamodhar-agni` |

---

## 15. Current Limitations

- **Synthetic Data Only:** All models, timelines, and web app assessments operate on synthetic/simulated CKD data (`simulated_decline_5pct_12m`), not real clinical outcomes.
- **Data-Dependent Tests:** Data pipeline tests and ML Phase 5–6 tests require locally generated `data/` and `outputs/` artifacts that are excluded from Git.
- **Environment Split:** `ml/` targets Python 3.11.9, while `end_to_end_app/` targets Python 3.12 + Node.js 24 LTS.
- **Component Isolation:** Cross-member integration currently uses contract adapters and portable bundles rather than a live unified orchestration daemon.

---

## 16. Future Enhancements

- Connect the live ML training worker, Agent controller, and Independent Judge into an automated end-to-end orchestration pipeline.
- Automate model artifact promotion from the Judge gate into `end_to_end_app` via `MODEL_ARTIFACT_PATH`.
- Add Docker Compose configuration for one-command multi-service startup.
- Calibrate predicted probabilities and add longitudinal explainability (SHAP/feature attribution) in the clinical research UI.
