# Database Migrations and Seeding (`APP-A04`)

## Configuration

- Default SQLite path: `data/jatayuu_ckd.db` (resolved relative to `post_judge_app/`).
- Override via `DATABASE_URL` in `.env` or process environment (process environment takes precedence).
- Only SQLite URLs (`sqlite:///...`) are supported.
- Foreign keys are enforced on every connection (`PRAGMA foreign_keys=ON`).
- Tables are never created on module import, and migrations never run automatically on startup.

## Reproducible Migration Commands

Run from `post_judge_app/backend` with `.venv` activated (or `..\.venv\Scripts\python.exe`):

```cmd
..\.venv\Scripts\alembic.exe upgrade head
..\.venv\Scripts\alembic.exe current
```

To target a disposable test database without touching the development database:

```cmd
..\.venv\Scripts\alembic.exe -x database_url=sqlite:///./data/test_disposable.db upgrade head
..\.venv\Scripts\alembic.exe -x database_url=sqlite:///./data/test_disposable.db downgrade base
..\.venv\Scripts\alembic.exe -x database_url=sqlite:///./data/test_disposable.db upgrade head
```

## Synthetic Development Seed

Run from `post_judge_app/backend`:

```cmd
..\.venv\Scripts\python.exe -m app.database.seed
```

- Idempotent and deterministic.
- Creates 20 synthetic patients (`SYN-CKD-0001` through `SYN-CKD-0020`) and 320 longitudinal observations (`serum_creatinine`, `egfr`, `uacr`, `systolic_bp` across 4 timepoints, including explicit missing observations with `is_missing=True` and `numeric_value=None`).
- Does not create user accounts, predictions, SHAP explanations, approved models, or Agent/Judge records.

## Database Readiness Endpoint

- `GET /api/v1/health/db` (and `GET /api/health/db`):
  - Returns HTTP `200` with `{"status": "ready", "database": "connected", "schema_ready": true, "detail": "Database connection and schema are ready."}` when SQLite is reachable and all Alembic-managed tables exist.
  - Returns HTTP `503` when the database is unreachable or uninitialized, without exposing filesystem paths or connection strings.

## Testing

From `post_judge_app/backend`:

```cmd
..\.venv\Scripts\python.exe -m pytest -v
```

All database tests use isolated temporary SQLite databases under pytest `tmp_path`.
