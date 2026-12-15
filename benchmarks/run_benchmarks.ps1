#requires -Version 5.1
[CmdletBinding()]
param([ValidateRange(1, 3)][int]$Trials = 3)
$ErrorActionPreference = 'Stop'
$java = Join-Path $env:JAVA_HOME 'bin/java.exe'
$classpath = & hadoop.cmd classpath
if ($LASTEXITCODE -ne 0 -or @($classpath).Count -ne 1) { throw 'Hadoop classpath discovery failed.' }
$spark = (Get-Command spark-submit.cmd -CommandType Application).Source
$ErrorActionPreference = 'Continue'
& python.exe -B (Join-Path $PSScriptRoot 'run_benchmarks.py') --java $java --hadoop-classpath $classpath `
    --hive-home $env:HIVE_HOME --spark-submit $spark --trials $Trials
if ($LASTEXITCODE -ne 0) { throw "Phase 7 benchmark exited with code $LASTEXITCODE." }
