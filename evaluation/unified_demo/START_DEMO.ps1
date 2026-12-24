$ErrorActionPreference = "Stop"
$py = if ($env:CKD_ML_PYTHON) { $env:CKD_ML_PYTHON } else { "python" }
& $py -B (Join-Path $PSScriptRoot "launcher.py") @args
