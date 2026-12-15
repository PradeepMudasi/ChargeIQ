#requires -Version 5.1
[CmdletBinding()]
param()
$entry = Join-Path $PSScriptRoot 'run_forecasting.py'
$ErrorActionPreference = 'Continue'
& spark-submit.cmd --master 'local[4]' --driver-memory 3g --conf spark.ui.enabled=false $entry
if ($LASTEXITCODE -ne 0) { throw "Phase 8 forecasting failed with exit code $LASTEXITCODE." }
