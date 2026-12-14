<#
.SYNOPSIS
    Runs the air quality pipeline once. Called daily by Windows Task Scheduler.

.DESCRIPTION
    1. Makes sure the Docker engine is running (starts Docker Desktop if needed).
    2. Makes sure the Postgres container is up and healthy.
    3. Runs the pipeline with the project's .venv Python, retrying on failure.
    Exits with the pipeline's exit code so Task Scheduler records failures.
    Progress is written to logs/scheduler.log; pipeline details to logs/pipeline.log.

    Compatible with Windows PowerShell 5.1, which Task Scheduler uses.
#>
param(
    [int]$MaxAttempts = 3,
    [int]$RetryDelayMinutes = 10
)

$ErrorActionPreference = 'Continue'   # native-command exit codes are checked by hand

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$LogDir = Join-Path $ProjectRoot 'logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir 'scheduler.log'
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'

function Write-Log([string]$Message) {
    $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message.TrimEnd()
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
    Write-Output $line
}

function Test-DockerEngine {
    docker info *> $null
    return ($LASTEXITCODE -eq 0)
}

Write-Log '=== Scheduled run started ==='

# 1. Docker engine
if (-not (Test-DockerEngine)) {
    $dockerDesktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    Write-Log 'Docker engine not running; starting Docker Desktop'
    Start-Process $dockerDesktop
    $deadline = (Get-Date).AddMinutes(3)
    while (-not (Test-DockerEngine)) {
        if ((Get-Date) -gt $deadline) {
            Write-Log 'ERROR: Docker engine did not start within 3 minutes'
            exit 1
        }
        Start-Sleep -Seconds 5
    }
    Write-Log 'Docker engine is running'
}

# 2. Postgres container
$composeOutput = docker compose up -d --wait 2>&1 | Out-String
if ($LASTEXITCODE -ne 0) {
    Write-Log "ERROR: could not start Postgres:`n$composeOutput"
    exit 1
}
Write-Log 'Postgres container is healthy'

# 3. Pipeline, with retries
$exitCode = 1
for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
    Write-Log "Pipeline attempt $attempt of $MaxAttempts"
    $pipelineOutput = & $Python -m src.pipeline 2>&1 | Out-String
    $exitCode = $LASTEXITCODE

    if ($exitCode -eq 0) {
        Write-Log 'Pipeline succeeded'
        break
    }

    Write-Log "Pipeline failed with exit code $exitCode. Output:`n$pipelineOutput"
    if ($attempt -lt $MaxAttempts) {
        Write-Log "Retrying in $RetryDelayMinutes minutes"
        Start-Sleep -Seconds ($RetryDelayMinutes * 60)
    }
}

Write-Log "=== Scheduled run finished (exit code $exitCode) ==="
exit $exitCode
