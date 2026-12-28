$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$env:PYTHONPATH = Join-Path $root "src"

Write-Host "Starting ChurnPulse API on http://127.0.0.1:8000 ..." -ForegroundColor Green
$api = Start-Process -FilePath (Join-Path $root ".venv\Scripts\python.exe") `
    -ArgumentList "-m", "uvicorn", "churnpulse.api.app:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $root -PassThru

Write-Host "Starting ChurnPulse UI on http://127.0.0.1:5173 ..." -ForegroundColor Green
$web = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev" `
    -WorkingDirectory (Join-Path $root "frontend") -PassThru

Write-Host "Both services launched. Press Ctrl+C or close windows to stop."
Write-Host "API PID: $($api.Id) | Web PID: $($web.Id)"
