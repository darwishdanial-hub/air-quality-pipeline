<#
.SYNOPSIS
    Registers a daily Windows Task Scheduler job that runs the pipeline.

.DESCRIPTION
    Creates (or replaces) a task for the current user. No administrator rights needed.
    The task runs scripts\run_pipeline.ps1 daily, and catches up after a missed run
    (for example if the PC was off at the scheduled time).

.EXAMPLE
    .\scripts\register_task.ps1                 # daily at 08:00
    .\scripts\register_task.ps1 -Time 06:30     # daily at 06:30

.NOTES
    Run now:   Start-ScheduledTask -TaskName MalaysiaAirQualityPipeline
    Check:     Get-ScheduledTaskInfo -TaskName MalaysiaAirQualityPipeline
    Remove:    Unregister-ScheduledTask -TaskName MalaysiaAirQualityPipeline -Confirm:$false
#>
param(
    [string]$Time = '08:00',
    [string]$TaskName = 'MalaysiaAirQualityPipeline'
)

$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$RunScript = Join-Path $PSScriptRoot 'run_pipeline.ps1'
$PowerShellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'

$action = New-ScheduledTaskAction `
    -Execute $PowerShellExe `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$RunScript`"" `
    -WorkingDirectory $ProjectRoot

$trigger = New-ScheduledTaskTrigger -Daily -At $Time

$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1)

# Run as the current user, only while logged on: no stored password, no admin rights
$principal = New-ScheduledTaskPrincipal `
    -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Description 'Daily Malaysia air quality ETL: Open-Meteo -> transform -> PostgreSQL' `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Force | Out-Null

Write-Output "Registered task '$TaskName' to run daily at $Time."
Get-ScheduledTask -TaskName $TaskName | Get-ScheduledTaskInfo |
    Select-Object TaskName, NextRunTime, LastRunTime, LastTaskResult
