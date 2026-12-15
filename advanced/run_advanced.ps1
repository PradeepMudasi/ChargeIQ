#requires -Version 5.1
[CmdletBinding()]
param(
    [ValidateRange(100, 2000)][int]$GridMeters = 400,
    [ValidateRange(100, 5000)][int]$RadiusMeters = 800,
    [hashtable]$Weights
)
$entry = Join-Path $PSScriptRoot 'run_advanced.py'
$arguments = @($entry, '--grid-meters', $GridMeters, '--radius-meters', $RadiusMeters)
if ($Weights) {
    # Pass the object without embedded quotes in the Windows batch arguments.
    $weightValues = @('demand', 'occupancy', 'distance', 'infrastructure_scarcity', 'positive_trend', 'coverage')
    if ($Weights.Count -ne $weightValues.Count) { throw 'Provide six named expansion weights.' }
    $pairs = foreach ($name in $weightValues) {
        if (-not $Weights.ContainsKey($name)) { throw "Missing weight $name." }
        '{0}={1}' -f $name, ([double]$Weights[$name]).ToString([Globalization.CultureInfo]::InvariantCulture)
    }
    $arguments += @('--weight-pairs', ($pairs -join ','))
}
$ErrorActionPreference = 'Continue'
& spark-submit.cmd --master 'local[4]' --driver-memory 3g --conf spark.ui.enabled=false @arguments
if ($LASTEXITCODE -ne 0) { throw "Phase 9A failed with exit code $LASTEXITCODE." }
