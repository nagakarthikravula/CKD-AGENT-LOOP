param(
    [string]$UnifiedLauncherRoot = ""
)

$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $AppRoot ".venv\Scripts\python.exe"
$BackendDir = Join-Path $AppRoot "backend"
$FrontendDir = Join-Path $AppRoot "frontend"

Write-Host "=== Jatayuu CKD Coordinated Evaluation Demo Startup ===" -ForegroundColor Green

if (-not (Test-Path $VenvPython)) {
    throw "Missing application Python interpreter at $VenvPython"
}

function Test-PortListening([int]$Port) {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return [bool]$conn
}

if (Test-PortListening 8000) {
    Write-Host "[OK] Backend already listening on http://127.0.0.1:8000"
} else {
    Write-Host "[START] Launching FastAPI backend on http://127.0.0.1:8000 ..."
    Start-Process -FilePath $VenvPython `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
        -WorkingDirectory $BackendDir `
        -WindowStyle Minimized | Out-Null
}

if (Test-PortListening 5173) {
    Write-Host "[OK] Frontend already listening on http://127.0.0.1:5173"
} else {
    Write-Host "[START] Launching Vite frontend on http://127.0.0.1:5173 ..."
    Start-Process -FilePath "npm.cmd" `
        -ArgumentList "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173", "--strictPort" `
        -WorkingDirectory $FrontendDir `
        -WindowStyle Minimized | Out-Null
}

if ($UnifiedLauncherRoot -and (Test-Path (Join-Path $UnifiedLauncherRoot "launcher.py"))) {
    if (Test-PortListening 8765) {
        Write-Host "[OK] Unified Launcher already listening on http://127.0.0.1:8765"
    } else {
        Write-Host "[START] Launching Unified Evaluation Dashboard on http://127.0.0.1:8765 ..."
        Start-Process -FilePath $VenvPython `
            -ArgumentList "-B", "launcher.py" `
            -WorkingDirectory $UnifiedLauncherRoot `
            -WindowStyle Minimized | Out-Null
    }
}

Write-Host ""
Write-Host "Service URLs:" -ForegroundColor Cyan
Write-Host "  Clinical Portal (Frontend): http://127.0.0.1:5173"
Write-Host "  Clinical API (Backend):     http://127.0.0.1:8000/api/v1/health"
if ($UnifiedLauncherRoot) {
    Write-Host "  Unified Dashboard:          http://127.0.0.1:8765"
}
Write-Host "Run .\demo\CHECK_DEMO.ps1 to verify service health and fail-closed model status."
