$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$logDirectory = Join-Path $projectRoot 'data\logs'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null

$env:PYTHONIOENCODING = 'utf-8'
$process = Start-Process -FilePath $python -WorkingDirectory $projectRoot `
    -ArgumentList @('-m', 'trip_deal_watcher', 'check', '--scheduled') `
    -RedirectStandardOutput (Join-Path $logDirectory 'scheduler.out.log') `
    -RedirectStandardError (Join-Path $logDirectory 'scheduler.error.log') `
    -WindowStyle Hidden -Wait -PassThru
exit $process.ExitCode
