$ErrorActionPreference = "SilentlyContinue"
$AppRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $AppRoot ".jatayuu_pids.json"

if (-not (Test-Path $PidFile)) {
    Write-Host "No .jatayuu_pids.json found; no tracked project processes to stop." -ForegroundColor Yellow
    exit 0
}

$Pids = Get-Content $PidFile -Raw | ConvertFrom-Json
foreach ($prop in $Pids.PSObject.Properties) {
    $pidVal = $prop.Value
    if ($pidVal -and (Get-Process -Id $pidVal -ErrorAction SilentlyContinue)) {
        Stop-Process -Id $pidVal -Force
        Write-Host "[STOP] Stopped $($prop.Name) (PID $pidVal)" -ForegroundColor Green
    }
}
Remove-Item -Path $PidFile -Force
