[CmdletBinding(SupportsShouldProcess)]
param()

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$taskName = 'TripDealWatcher'
$taskPath = '\'
$description = "Trip Deal Watcher ($projectRoot)"
if (-not $PSCmdlet.ShouldProcess($taskName, 'Unregister scheduled travel deal checks')) {
    return
}

$task = $null
try {
    $task = Get-ScheduledTask -TaskName $taskName -TaskPath $taskPath
} catch {
    if ($_.CategoryInfo.Category -ne 'ObjectNotFound') {
        throw
    }
}
if ($null -eq $task) {
    Write-Output "Scheduled task $taskName was not found."
    return
}
if ($task.Description -ne $description) {
    throw 'A different task uses the name TripDealWatcher.'
}

Unregister-ScheduledTask -TaskName $taskName -TaskPath $taskPath -Confirm:$false
Write-Output "Unregistered $taskName."
