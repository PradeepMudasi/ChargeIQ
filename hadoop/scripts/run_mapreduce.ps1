#requires -Version 5.1
<#
.SYNOPSIS
Runs, validates and publishes the four ChargeIQ Hadoop Streaming jobs in YARN.
#>
[CmdletBinding()]
param([string]$PythonPath = $env:PYSPARK_PYTHON, [string]$PreprocessingReport)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$code = Join-Path $root 'hadoop/mapreduce'
$out = Join-Path $root 'outputs'
if (-not $PreprocessingReport) { $PreprocessingReport = Join-Path $out 'preprocessing_report.json' }
$phase4Path = (Resolve-Path -LiteralPath $PreprocessingReport).Path
$inputPath = 'hdfs:///chargeiq/processed/sessions_csv'
$inputGlob = "$inputPath/part-*.csv"
$analytics = '/chargeiq/analytics'
$publicationRoot = "$analytics/mapreduce"
$jobs = @('station_energy', 'daily_demand', 'hourly_patterns', 'station_duration')
$lock = "$analytics/.phase5-lock"
$runId = [guid]::NewGuid().ToString('N')
$staging = "$analytics/.phase5-$runId"
$temp = Join-Path ([IO.Path]::GetTempPath()) "chargeiq-mapreduce-$runId"

if (-not $env:HADOOP_HOME -or -not $env:JAVA_HOME) {
    throw 'Set HADOOP_HOME and JAVA_HOME for the existing Hadoop installation.'
}
$hadoop = (Get-Command hadoop.cmd -CommandType Application | Select-Object -First 1).Source
$yarn = (Get-Command yarn.cmd -CommandType Application | Select-Object -First 1).Source
$java = (Resolve-Path -LiteralPath (Join-Path $env:JAVA_HOME 'bin/java.exe')).Path
if (-not $PythonPath) {
    $PythonPath = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
}
$PythonPath = (Resolve-Path -LiteralPath $PythonPath).Path
if ($PythonPath -match '\s') {
    $PythonPath = (New-Object -ComObject Scripting.FileSystemObject).GetFile($PythonPath).ShortPath
}
if ($PythonPath -match '\s') {
    throw 'Provide a space-free Python executable path that is accessible to the NodeManager.'
}
$taskPython = $PythonPath.Replace('\', '/')
$jarDirectory = Join-Path $env:HADOOP_HOME 'share/hadoop/tools/lib'
$jars = @(Get-ChildItem -LiteralPath $jarDirectory -Filter 'hadoop-streaming-*.jar' -File)
if ($jars.Count -ne 1) {
    throw 'Expected one Hadoop Streaming JAR in HADOOP_HOME/share/hadoop/tools/lib.'
}
$jar = $jars[0].FullName

function Invoke-Native {
    param([string]$Executable, [string[]]$Arguments, [string]$Operation,
          [switch]$Progress, [switch]$AllowMissing)

    # Hadoop writes progress to stderr. Preserve the native exit code separately.
    $ErrorActionPreference = 'Continue'
    $lines = @(& $Executable @Arguments 2>&1 | ForEach-Object {
        foreach ($line in ("$_" -split '\r?\n')) {
            if ($Progress -and $line -match 'Submitted application |Running job:|map \d+% reduce \d+%|completed successfully') {
                Write-Host $line
            }
            $line
        }
    })
    $exitCode = $LASTEXITCODE
    if ($AllowMissing -and ($lines -join ' ') -match 'ls: .+: No such file or directory') { return }
    if ($exitCode -ne 0) {
        $detail = ($lines | Select-Object -Last 12) -join [Environment]::NewLine
        throw "$Operation failed with exit code $exitCode. $detail"
    }
    [pscustomobject]@{ lines = $lines; exit_code = $exitCode }
}

$classpathResult = Invoke-Native $hadoop @('classpath') 'Hadoop classpath discovery'
$classpath = ($classpathResult.lines | Where-Object { $_ -match 'hadoop.*common.*;' } | Select-Object -Last 1)
if (-not $classpath) { throw 'Hadoop did not return its runtime classpath.' }
$pythonCheck = Invoke-Native $PythonPath @('-c', 'import sys; assert sys.version_info[:2] == (3, 10); print(sys.version.split()[0])') 'Python 3.10 check'
Write-Host "Hadoop Streaming JAR $($jars[0].Name) with Python $($pythonCheck.lines[-1])."

function Invoke-Hdfs {
    param([string[]]$Arguments, [switch]$AllowMissing)
    $native = @('-cp', $classpath, 'org.apache.hadoop.fs.FsShell') + $Arguments
    Invoke-Native $java $native "HDFS $($Arguments[0])" -AllowMissing:$AllowMissing
}

function Get-HdfsUsage {
    param([string]$Path)
    $usage = Invoke-Hdfs @('-du', '-s', $Path)
    foreach ($line in $usage.lines) {
        if ($line -match '^\s*(\d+)\s+(\d+)\s+\S+\s*$') {
            return [ordered]@{ logical_bytes = [long]$Matches[1]; hdfs_storage_bytes = [long]$Matches[2] }
        }
    }
    throw "Could not verify HDFS storage for $Path."
}

function Get-InputChecksums {
    $checksum = Invoke-Hdfs @('-checksum', $inputGlob)
    $entries = @($checksum.lines | Where-Object { $_ -match '^\S+/part-\S+\.csv\s+\S+\s+[a-f0-9]+$' } |
        Sort-Object)
    if (-not $entries.Count) { throw 'Could not read processed HDFS part-file checksums.' }
    $entries
}

function Read-Counters {
    param([string[]]$Lines)
    $groups = [ordered]@{}
    $group = $null
    $reading = $false
    foreach ($line in $Lines) {
        if ($line -match 'Counters: \d+\s*$') { $reading = $true; continue }
        if (-not $reading) { continue }
        if ($line -match '^\s+(.+?)\s*=(-?\d+)\s*$' -and $null -ne $group) {
            $groups[$group][$Matches[1].Trim()] = [long]$Matches[2]
        }
        elseif ($line -match '^\s+(\S.*?)\s*$') {
            $group = $Matches[1]
            $groups[$group] = [ordered]@{}
        }
        else { $reading = $false }
    }
    foreach ($name in @('Job Counters', 'Map-Reduce Framework', 'ChargeIQ')) {
        if (-not $groups.Contains($name)) { throw "Streaming did not return the $name counter group." }
    }
    $groups
}

function Confirm-Output {
    param([string]$Path)
    Invoke-Hdfs @('-ls', '-d', "$Path/_SUCCESS") | Out-Null
    $parts = Invoke-Hdfs @('-ls', "$Path/part-*")
    if (@($parts.lines | Where-Object { $_ -match '^-.* /chargeiq/.+/part-\S+$' }).Count -ne 1) {
        throw "Expected one reducer output part at $Path."
    }
    Get-HdfsUsage $Path
}

function Start-AnalyticalJob {
    param([string]$Name, [string]$Files)
    $stageOutput = "$staging/$Name"
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $arguments = @(
        '-cp', $classpath, 'org.apache.hadoop.util.RunJar', $jar,
        '-D', 'mapreduce.framework.name=yarn',
        '-D', "mapreduce.job.name=ChargeIQ-Phase5-$Name",
        '-D', 'mapreduce.job.reduces=1',
        '-D', 'mapreduce.job.ubertask.enable=false',
        '-D', 'mapreduce.fileoutputcommitter.marksuccessfuljobs=true',
        '-D', 'stream.non.zero.exit.is.failure=true',
        '-files', $Files, '-input', $inputGlob, '-output', $stageOutput,
        '-mapper', "$taskPython -u mapper.py $Name",
        '-combiner', "$taskPython -u reducer.py $Name --combine",
        '-reducer', "$taskPython -u reducer.py $Name"
    )
    $result = Invoke-Native $java $arguments "Streaming job $Name" -Progress
    $timer.Stop()
    $log = $result.lines -join [Environment]::NewLine
    if ($log -notmatch 'Submitted application (application_\d+_\d+)') { throw "No YARN application ID for $Name." }
    $applicationId = $Matches[1]
    if ($log -notmatch 'Job (job_\d+_\d+) completed successfully') { throw "No MapReduce success for $Name." }
    $jobId = $Matches[1]
    if ($jobId -ne $applicationId.Replace('application_', 'job_')) {
        throw "Reported YARN and MapReduce IDs do not correspond for $Name."
    }
    $yarnResult = Invoke-Native $yarn @('application', '-status', $applicationId) "YARN status for $Name"
    $status = $yarnResult.lines -join [Environment]::NewLine
    if ($status -notmatch '(?m)^\s*Application-Type\s*:\s*MAPREDUCE\s*$' -or
        $status -notmatch '(?m)^\s*State\s*:\s*FINISHED\s*$' -or
        $status -notmatch '(?m)^\s*Final-State\s*:\s*SUCCEEDED\s*$') {
        throw "YARN did not confirm successful MAPREDUCE completion for $Name."
    }
    $startMatch = [regex]::Match($status, '(?m)^\s*Start-Time\s*:\s*(\d+)')
    $finishMatch = [regex]::Match($status, '(?m)^\s*Finish-Time\s*:\s*(\d+)')
    if (-not $startMatch.Success -or -not $finishMatch.Success) { throw "YARN timing unavailable for $Name." }
    $elapsedMs = [long]$finishMatch.Groups[1].Value - [long]$startMatch.Groups[1].Value
    if ($elapsedMs -le 0) { throw "YARN returned an invalid execution interval for $Name." }
    $usage = Confirm-Output $stageOutput
    [ordered]@{
        name = $Name
        application_id = $applicationId
        job_id = $jobId
        yarn_state = 'FINISHED'
        yarn_final_state = 'SUCCEEDED'
        yarn_execution_seconds = [math]::Round($elapsedMs / 1000, 3)
        client_execution_seconds = [math]::Round($timer.Elapsed.TotalSeconds, 3)
        process_exit_code = $result.exit_code
        counters = Read-Counters $result.lines
        success_marker_verified = $true
        output_path = "$publicationRoot/$Name"
        staged_path = $stageOutput
        logical_bytes = $usage.logical_bytes
        hdfs_storage_bytes = $usage.hdfs_storage_bytes
    }
}

$phase4 = Get-Content -LiteralPath $phase4Path -Encoding UTF8 -Raw | ConvertFrom-Json
$contract = Get-Content -LiteralPath (Join-Path $code 'sessions_csv_schema.json') -Encoding UTF8 -Raw | ConvertFrom-Json
if ($phase4.csv_header -or ($phase4.csv_column_order -join ',') -cne ($contract -join ',')) {
    throw 'The Phase 4 report and the mapper CSV contract disagree.'
}
$runningNodes = Invoke-Native $yarn @('node', '-list') 'YARN node check'
$runningCount = @($runningNodes.lines | Where-Object { $_ -match '^\s*\S+\s+RUNNING\s+' }).Count
if (-not $runningCount) { throw 'No running YARN NodeManager was found.' }
$analyticsListing = Invoke-Hdfs @('-ls', '-d', $analytics)
if (-not ($analyticsListing.lines -match '^drwx------\s+.* /chargeiq/analytics$')) {
    throw 'The existing ChargeIQ analytics directory must have owner-only permissions.'
}
$checksumsBefore = @(Get-InputChecksums)
$inputUsage = Get-HdfsUsage $inputPath
if ($inputUsage.logical_bytes -ne $phase4.hdfs_outputs.csv.logical_bytes -or
    $checksumsBefore.Count -ne $phase4.hdfs_outputs.csv.data_files) {
    throw 'Processed HDFS input size or part-file count disagrees with Phase 4.'
}

$localFiles = @('mapper.py', 'reducer.py', 'sessions_csv_schema.json')
$fileUris = ($localFiles | ForEach-Object { ([uri](Join-Path $code $_)).AbsoluteUri }) -join ','
$metadataFile = Join-Path $temp 'job_metadata.json'
$reportNames = @('mapreduce_report.json', 'mapreduce_report.txt')
$backup = [ordered]@{}
$installed = @()
$leaveRecovery = $false
Invoke-Hdfs @('-mkdir', $lock) | Out-Null
try {
    Invoke-Hdfs @('-mkdir', $staging) | Out-Null
    Invoke-Hdfs @('-chmod', '700', $staging) | Out-Null
    [void][IO.Directory]::CreateDirectory($temp)
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $results = @(foreach ($name in $jobs) { Start-AnalyticalJob $name $fileUris })
    $checksumsAfter = @(Get-InputChecksums)
    if (($checksumsBefore -join [Environment]::NewLine) -cne ($checksumsAfter -join [Environment]::NewLine)) {
        throw 'The processed HDFS input changed while the jobs were running.'
    }
    $metadata = [ordered]@{
        schema_version = 1
        execution = [ordered]@{
            framework = 'Hadoop MapReduce via YARN'
            running_yarn_nodes = $runningCount
            streaming_jar = $jars[0].Name
            python = $pythonCheck.lines[-1]
            elapsed_through_jobs_seconds = [math]::Round($timer.Elapsed.TotalSeconds, 3)
        }
        input = [ordered]@{
            path = $inputPath
            logical_bytes = $inputUsage.logical_bytes
            data_files = $checksumsBefore.Count
            hdfs_part_checksums_match_after_jobs = $true
        }
        jobs = $results
    }
    [IO.File]::WriteAllText($metadataFile, ($metadata | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
    $verifyArguments = @(
        (Join-Path $code 'validate_outputs.py'), '--java', $java, '--classpath', $classpath,
        '--phase4', $phase4Path, '--metadata', $metadataFile, '--output-directory', $temp
    )
    & $PythonPath @verifyArguments
    if ($LASTEXITCODE -ne 0) {
        throw 'Independent group-level validation failed. Published outputs have not been replaced.'
    }
    $checksumsValidated = @(Get-InputChecksums)
    if (($checksumsBefore -join [Environment]::NewLine) -cne ($checksumsValidated -join [Environment]::NewLine)) {
        throw 'The processed HDFS input changed during read-back validation.'
    }

    Invoke-Hdfs @('-mkdir', '-p', $publicationRoot) | Out-Null
    try {
        foreach ($job in $results) {
            $target = $job.output_path
            $old = Invoke-Hdfs @('-ls', '-d', $target) -AllowMissing
            if ($old) {
                if (-not ($old.lines -match '^d')) { throw "Existing target is not a directory at $target." }
                $backupPath = "$staging/previous-$($job.name)"
                Invoke-Hdfs @('-mv', $target, $backupPath) | Out-Null
                $backup[$job.name] = $backupPath
            }
            Invoke-Hdfs @('-mv', $job.staged_path, $target) | Out-Null
            $installed += $job
            $publishedUsage = Confirm-Output $target
            if ($publishedUsage.logical_bytes -ne $job.logical_bytes -or
                $publishedUsage.hdfs_storage_bytes -ne $job.hdfs_storage_bytes) {
                throw "Published HDFS storage differs from the validated output at $target."
            }
        }
    }
    catch {
        $publishError = $_
        try {
            foreach ($job in $installed) { Invoke-Hdfs @('-mv', $job.output_path, $job.staged_path) | Out-Null }
            foreach ($name in $backup.Keys) { Invoke-Hdfs @('-mv', $backup[$name], "$publicationRoot/$name") | Out-Null }
        }
        catch {
            $leaveRecovery = $true
            throw "Phase 5 rollback was incomplete. Recover previous outputs from $staging before removing $lock."
        }
        throw $publishError
    }

    [void][IO.Directory]::CreateDirectory($out)
    foreach ($reportName in $reportNames) {
        [IO.File]::Copy((Join-Path $temp $reportName), (Join-Path $out $reportName), $true)
    }
    Write-Host 'Published four validated Hadoop outputs and both reports.'
}
finally {
    try {
        if (-not $leaveRecovery) {
            # Both paths are reserved for this invocation or the Phase 5 lock.
            try { Invoke-Hdfs @('-rm', '-r', '-f', '-skipTrash', $staging) | Out-Null }
            finally { Invoke-Hdfs @('-rmdir', $lock) | Out-Null }
        }
    }
    finally {
        foreach ($name in @('job_metadata.json') + $reportNames) { [IO.File]::Delete((Join-Path $temp $name)) }
        if ([IO.Directory]::Exists($temp)) { [IO.Directory]::Delete($temp) }
    }
}