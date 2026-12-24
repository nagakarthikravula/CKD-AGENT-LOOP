# FINAL INSTALLATION GUIDE

## Prerequisites
- Windows 10/11 with PowerShell 5.1+
- Python 3.12 (`post_judge_app/.venv`)
- Node.js 24 LTS & npm

## Fresh Machine Setup
```powershell
cd post_judge_app
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Push-Location frontend; npm ci; Pop-Location
```

## Database Initialization & Optional Demo Fixtures
```powershell
cd post_judge_app\backend
..\.venv\Scripts\alembic.exe upgrade head
# Optional (isolated synthetic demo DB):
# $env:DATABASE_URL="sqlite:///./data/jatayuu_demo.db"
# ..\.venv\Scripts\alembic.exe upgrade head
# ..\.venv\Scripts\python.exe -m app.cli.seed_research_demo
```

## One-Command Startup & Safe Shutdown
```powershell
cd post_judge_app
.\START_JATAYUU.ps1        # Starts backend (8000) and frontend (5173), verifies bundle SHA-256
.\STOP_JATAYUU.ps1         # Stops only PIDs tracked in .jatayuu_pids.json
```
