<#
.SYNOPSIS
    One-command startup for the Jatayuu - CKD synthetic research application.
.DESCRIPTION
    Verifies Python .venv, Node.js, database migrations, and published model bundle
    SHA-256 integrity, then launches the backend (127.0.0.1:8000) and frontend
    (127.0.0.1:5173) without touching unrelated processes or temporary brain paths.
#>
param(
    [switch]$NoBrowser,
    [switch]$SeedDemo
)

$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $AppRoot "backend"
$FrontendDir = Join-Path $AppRoot "frontend"
$PythonExe = Join-Path $AppRoot ".venv\Scripts\python.exe"
$AlembicExe = Join-Path $AppRoot ".venv\Scripts\alembic.exe"
$BundlePath = Join-Path $BackendDir "app\research_model\model_bundle.json"
$ExpectedSha = "3bbb3e014c32760deb9cfe18b405c77d9f201d46daf201285ea02fffd01a4102"

Write-Host "=== Jatayuu - CKD Synthetic Research Application Startup ===" -ForegroundColor Green

if (-not (Test-Path $PythonExe)) {
    throw "Virtual environment not found at $PythonExe. Run backend setup first."
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "Node.js / npm is required on PATH."
}
if (-not (Test-Path $BundlePath)) {
    throw "Published model_bundle.json missing at $BundlePath."
}

$ActualSha = (Get-FileHash -Path $BundlePath -Algorithm SHA256).Hash.ToLower()
if ($ActualSha -ne $ExpectedSha) {
    throw "Published model bundle SHA-256 mismatch! Expected $ExpectedSha, got $ActualSha."
}
Write-Host "[OK] Published model_bundle.json SHA-256 verified ($($ActualSha.Substring(0,12))...)" -ForegroundColor Cyan

Push-Location $BackendDir
try {
    & $AlembicExe upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Alembic migration failed." }
    Write-Host "[OK] Database schema at Alembic head." -ForegroundColor Cyan

    if ($SeedDemo) {
        & $PythonExe -m app.cli.seed_research_demo
        if ($LASTEXITCODE -ne 0) { throw "Demo fixture seeding failed." }
        Write-Host "[OK] Synthetic demonstration fixtures verified." -ForegroundColor Cyan
    }
}
finally {
    Pop-Location
}

function Test-PortHealthy([string]$Url) {
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
        return ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400)
    }
    catch {
        return $false
    }
}

$PidFile = Join-Path $AppRoot ".jatayuu_pids.json"
$Pids = @{}
if (Test-Path $PidFile) {
    try { $Pids = Get-Content $PidFile -Raw | ConvertFrom-Json -AsHashtable } catch { $Pids = @{} }
}

if (Test-PortHealthy "http://127.0.0.1:8000/api/v1/health") {
    Write-Host "[OK] Backend already healthy on http://127.0.0.1:8000" -ForegroundColor Yellow
}
else {
    $beProc = Start-Process -FilePath $PythonExe -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port 8000" -WorkingDirectory $BackendDir -PassThru
    $Pids["backend_pid"] = $beProc.Id
    Write-Host "[START] Backend started (PID $($beProc.Id)) on http://127.0.0.1:8000" -ForegroundColor Green
}

if (Test-PortHealthy "http://127.0.0.1:5173/") {
    Write-Host "[OK] Frontend already healthy on http://127.0.0.1:5173" -ForegroundColor Yellow
}
else {
    $feProc = Start-Process -FilePath "npm.cmd" -ArgumentList "run dev -- --host 127.0.0.1 --port 5173" -WorkingDirectory $FrontendDir -PassThru
    $Pids["frontend_pid"] = $feProc.Id
    Write-Host "[START] Frontend started (PID $($feProc.Id)) on http://127.0.0.1:5173" -ForegroundColor Green
}

$Pids | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

for ($i = 0; $i -lt 20; $i++) {
    if ((Test-PortHealthy "http://127.0.0.1:8000/api/v1/health") -and (Test-PortHealthy "http://127.0.0.1:5173/")) {
        break
    }
    Start-Sleep -Milliseconds 500
}

Write-Host ""
Write-Host "Application URL : http://127.0.0.1:5173" -ForegroundColor Green
Write-Host "Backend API URL : http://127.0.0.1:8000/api/v1/health" -ForegroundColor Green
Write-Host "Notice          : SYNTHETIC RESEARCH INFERENCE ONLY · NOT JUDGE-APPROVED · NOT CLINICALLY VALIDATED" -ForegroundColor Yellow

if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:5173"
}
