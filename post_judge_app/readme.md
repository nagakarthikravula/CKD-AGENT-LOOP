
# Jatayuu – CKD

A full-stack synthetic-data research application for the CKD Agent Loop project.

## Project Status

Independent application development.

Approved-model integration is pending upstream completion and authorization.

## Prerequisites

- Python 3.12
- Node.js 24 LTS
- npm
- Git

## Backend Setup

From the project root:

```cmd
py -3.12 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r backend\requirements.txt
cd backend
python -m alembic upgrade head
python -m app.database.seed
python -m app.cli.create_admin
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Backend: http://127.0.0.1:8000

API documentation: http://127.0.0.1:8000/docs

Database readiness: http://127.0.0.1:8000/api/v1/health/db

## Frontend Setup

Open a separate terminal from the project root:

```cmd
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Frontend: http://127.0.0.1:5173

## Backend Tests

With the virtual environment activated, from the project root:

```cmd
cd backend
python -m pytest tests -v
```

## Frontend Verification

```cmd
cd frontend
npm run lint
npm run build
```

## Safety and Scope

This application is a synthetic-data research prototype. It is not a clinically validated diagnostic system.

Model predictions remain disabled until an independently approved artifact is authorized for integration.

No upstream model training, Agent execution or Judge evaluation is performed by the application during this phase.
