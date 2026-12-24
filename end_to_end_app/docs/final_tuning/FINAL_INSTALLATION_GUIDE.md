# FINAL INSTALLATION GUIDE

```powershell
cd post_judge_app
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Push-Location frontend; npm ci; Pop-Location
Push-Location backend; ..\.venv\Scripts\alembic.exe upgrade head; Pop-Location
.\START_JATAYUU.ps1
```
