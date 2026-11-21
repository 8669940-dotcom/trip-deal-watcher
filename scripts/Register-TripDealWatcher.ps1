[CmdletBinding(SupportsShouldProcess)]
param()

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create the project .venv and install the dependencies first. See README.md.'
}

Push-Location -LiteralPath $projectRoot
try {
    $scheduleJson = & $python -m trip_deal_watcher schedule
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not read the schedule in config/trip.yaml.'
    }
    $schedule = $scheduleJson | ConvertFrom-Json
} finally {
    Pop-Location
}

$culture = [Globalization.CultureInfo]::InvariantCulture
$kstOffset = [TimeSpan]::FromHours(9)
$now = [DateTimeOffset]::UtcNow.ToOffset($kstOffset)
$cutoff = [DateTimeOffset]::Parse($schedule.cutoff_kst, $culture).ToOffset($kstOffset)
$starts = @(
    foreach ($time in $schedule.times) {
        $slot = [TimeSpan]::ParseExact($time, 'hh\:mm', $culture)
        $start = [DateTimeOffset]::new($now.Date.Add($slot), $kstOffset)
        if ($start -lt $now) {
            $start = $start.AddDays(1)
        }
        if ($start -le $cutoff) {
            $start
        }
    }
)
if ($starts.Count -eq 0) {
    throw 'There are no remaining scheduled checks before the KST cutoff.'
}

$taskName = 'TripDealWatcher'
$taskPath = '\'
$description = "Trip Deal Watcher ($projectRoot)"
$label = ($starts | ForEach-Object { $_.ToString('HH:mm', $culture) }) -join ', '
if (-not $PSCmdlet.ShouldProcess("$taskName ($label KST)", 'Register scheduled travel deal checks')) {
    return
}

$existing = $null
try {
    $existing = Get-ScheduledTask -TaskName $taskName -TaskPath $taskPath
} catch {
    if ($_.CategoryInfo.Category -ne 'ObjectNotFound') {
        throw
    }
}
if ($existing -and $existing.Description -ne $description) {
    throw 'A different task already uses the name TripDealWatcher.'
}

$boundaryFormat = "yyyy-MM-dd'T'HH:mm:sszzz"
$endBoundary = [DateTimeOffset]::Parse($schedule.stop_kst, $culture).ToString($boundaryFormat, $culture)
$triggers = @(
    foreach ($start in $starts) {
        $trigger = New-ScheduledTaskTrigger -Daily -At $start.LocalDateTime
        $trigger.StartBoundary = $start.ToString($boundaryFormat, $culture)
        $trigger.EndBoundary = $endBoundary
        $trigger
    }
)

$runner = Join-Path $PSScriptRoot 'Invoke-TripDealWatcher.ps1'
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$action = New-ScheduledTaskAction -Execute $powershell -WorkingDirectory $projectRoot -Argument (
    '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}"' -f $runner
)
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $taskName -TaskPath $taskPath -Description $description -Action $action `
    -Trigger $triggers -Principal $principal -Settings $settings -Force:([bool]$existing) | Out-Null
Write-Output "Registered $taskName ($label KST)."
