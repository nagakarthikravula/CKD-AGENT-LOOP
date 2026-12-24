$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $AppRoot ".venv\Scripts\python.exe"

Write-Host "=== Jatayuu CKD Evaluation Demo Readiness Check ===" -ForegroundColor Cyan

@'
import urllib.error, urllib.request

checks = [
    ("Backend Health", "http://127.0.0.1:8000/api/v1/health", 200),
    ("Database Readiness", "http://127.0.0.1:8000/api/v1/health/db", 200),
    ("Approved Model (Fail-Closed)", "http://127.0.0.1:8000/api/v1/models/approved", 503),
    ("Clinical Frontend", "http://127.0.0.1:5173/", 200),
]

all_ok = True
for name, url, expected in checks:
    try:
        r = urllib.request.urlopen(url, timeout=4)
        status = r.status
    except urllib.error.HTTPError as e:
        status = e.code
    except Exception as exc:
        status = f"ERR:{type(exc).__name__}"
    ok = (status == expected)
    if not ok:
        all_ok = False
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: HTTP {status} (expected {expected})")

try:
    r = urllib.request.urlopen("http://127.0.0.1:8765/", timeout=3)
    print(f"[PASS] Unified Evaluation Dashboard (optional): HTTP {r.status}")
except Exception:
    print("[INFO] Unified Evaluation Dashboard (127.0.0.1:8765) is not currently running.")

raise SystemExit(0 if all_ok else 1)
'@ | & $VenvPython -
