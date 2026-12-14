#requires -Version 5.1
<#
.SYNOPSIS
Runs the ChargeIQ warehouse in the installed Hive CLI and verifies Hive-generated outputs.
#>
[CmdletBinding()]
param()
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
foreach ($variable in @('JAVA_HOME', 'HADOOP_HOME', 'HIVE_HOME')) {
    if (-not [Environment]::GetEnvironmentVariable($variable)) { throw "Set $variable for the existing installation." }
}
$java = (Resolve-Path -LiteralPath (Join-Path $env:JAVA_HOME 'bin/java.exe')).Path
$hadoop = (Get-Command hadoop.cmd -CommandType Application | Select-Object -First 1).Source
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$classpath = & $hadoop classpath
if ($LASTEXITCODE -ne 0 -or @($classpath).Count -ne 1 -or $classpath -notmatch 'hadoop.*common') {
    throw 'The Hadoop launcher did not supply its classpath.'
}
if (-not (Test-Path -LiteralPath (Join-Path $env:HIVE_HOME 'lib/hive-cli-4.0.1.jar') -PathType Leaf)) {
    throw 'The expected Hive 4.0.1 CLI JAR is missing.'
}
$arguments = @('-B', (Join-Path $root 'hive/run_warehouse.py'), '--java', $java,
               '--hadoop-classpath', $classpath, '--hive-home', $env:HIVE_HOME)
& $python @arguments
if ($LASTEXITCODE -ne 0) { throw "Hive warehouse orchestration exited with status $LASTEXITCODE." }