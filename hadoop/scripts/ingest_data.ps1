#requires -Version 5.1
<#
.SYNOPSIS
Uploads and verifies the original ChargeIQ CSV in the configured HDFS namespace.
.DESCRIPTION
Run as the Hadoop account that owns /chargeiq. Existing files are reused only
when their size and the SHA-256 of a retrieved copy match the local CSV.
#>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$sourceRelativePath = 'data/raw/EVChargingStationUsage.csv'
$sourcePath = Join-Path $projectRoot $sourceRelativePath
$reportPath = Join-Path $projectRoot 'outputs/hdfs_ingestion_report.json'
$hdfsRoot = '/chargeiq'
$children = @('raw', 'processed', 'rejected', 'analytics', 'forecasts', 'benchmarks' |
    ForEach-Object { "$hdfsRoot/$_" })
$destination = "$hdfsRoot/raw/EVChargingStationUsage.csv"
$hdfs = (Get-Command hdfs.cmd -CommandType Application | Select-Object -First 1).Source
$yarn = (Get-Command yarn.cmd -CommandType Application | Select-Object -First 1).Source

function Invoke-Hadoop {
    param([string]$Executable, [string[]]$Arguments, [switch]$AllowMissing)

    # Windows Hadoop launchers can return zero after a failed Java command.
    $ErrorActionPreference = 'Continue'
    $lines = @(& $Executable @Arguments 2>&1 | ForEach-Object { "$_" })
    $exitCode = $LASTEXITCODE
    $operation = $Arguments[0]
    if ($operation -in @('dfs', 'dfsadmin', 'node')) {
        $operation = $Arguments[1].TrimStart('-')
    }
    $errorPattern = '^(?:' + [regex]::Escape($operation) +
        '|hdfs(?: dfs)?|yarn|Error):(?!/)|^Exception in thread'
    $errors = @($lines | Where-Object { $_ -match $errorPattern })
    if ($AllowMissing -and $errors.Count -eq 1 -and
        $errors[0] -match '^ls: .+: No such file or directory$') {
        return
    }
    if ($exitCode -ne 0 -or $errors.Count -gt 0) {
        $detail = if ($errors.Count) { $errors -join ' ' } else { "exit code $exitCode" }
        throw "Hadoop $operation failed ($detail)"
    }
    $lines
}

function Get-HdfsEntries {
    param([string[]]$Paths, [switch]$AllowMissing)

    $arguments = @('dfs', '-ls', '-d') + $Paths
    $lines = @(Invoke-Hadoop $hdfs $arguments -AllowMissing:$AllowMissing)
    if ($AllowMissing -and $lines.Count -eq 0) {
        return
    }
    $pattern = '^(?<mode>[d-][rwxstST-]{9})(?<acl>\+?)\s+(?<repl>\d+|-)\s+' +
        '(?<owner>\S+)\s+\S+\s+(?<size>\d+)\s+\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}\s+(?<path>/.+)$'
    $entries = @(
        foreach ($line in $lines) {
            if ($line -match $pattern) {
                [pscustomobject]@{
                    path = $Matches.path
                    mode = $Matches.mode
                    extended_acl = $Matches.acl -eq '+'
                    owner = $Matches.owner
                    size_bytes = [long]$Matches.size
                    replication = if ($Matches.repl -ne '-') { [int]$Matches.repl }
                }
            }
        }
    )
    if ($entries.Count -ne $Paths.Count -or @(Compare-Object $Paths $entries.path).Count) {
        throw 'HDFS directory listing did not return the expected paths.'
    }
    $entries
}

function Set-PrivateHdfsEntries {
    param([object[]]$Entries, [string]$Permissions, [string]$ExpectedMode)

    foreach ($entry in $Entries) {
        if ($entry.owner -cne $hdfsUser -or $entry.mode[0] -ne $ExpectedMode[0]) {
            throw "Unexpected HDFS owner or path type at $($entry.path)."
        }
        if ($entry.extended_acl) {
            if ($entry.mode.StartsWith('d')) {
                Invoke-Hadoop $hdfs @('dfs', '-setfacl', '-k', $entry.path) | Out-Null
            }
            Invoke-Hadoop $hdfs @('dfs', '-setfacl', '-b', $entry.path) | Out-Null
        }
    }
    $changes = @($Entries | Where-Object { $_.mode -ne $ExpectedMode -or $_.extended_acl })
    if ($changes.Count) {
        Invoke-Hadoop $hdfs (@('dfs', '-chmod', $Permissions) + $changes.path) | Out-Null
    }
    foreach ($entry in (Get-HdfsEntries -Paths $Entries.path)) {
        if ($entry.mode -ne $ExpectedMode -or $entry.extended_acl -or
            $entry.owner -cne $hdfsUser) {
            throw "Owner-only permissions could not be verified at $($entry.path)."
        }
        $entry
    }
}

function Get-VerifiedHdfsHash {
    param([pscustomobject]$Entry)

    if ($Entry.mode[0] -ne '-' -or $Entry.size_bytes -ne $sourceSize) {
        throw "HDFS file type or size differs from the local CSV at $($Entry.path)."
    }

    $tempParent = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
    $tempName = 'chargeiq-ingestion-' + [guid]::NewGuid().ToString('N')
    $tempPath = Join-Path $tempParent $tempName
    $tempDirectory = New-Item -ItemType Directory -Path $tempPath
    try {
        $acl = Get-Acl -LiteralPath $tempDirectory.FullName
        $acl.SetAccessRuleProtection($true, $false)
        $rule = [Security.AccessControl.FileSystemAccessRule]::new(
            [Security.Principal.WindowsIdentity]::GetCurrent().User,
            'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow'
        )
        $acl.AddAccessRule($rule)
        Set-Acl -LiteralPath $tempDirectory.FullName -AclObject $acl

        $download = Join-Path $tempDirectory.FullName 'verification.csv'
        Invoke-Hadoop $hdfs @('dfs', '-get', $Entry.path, $download) | Out-Null
        $downloadSize = (Get-Item -LiteralPath $download).Length
        $downloadHash = (Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($downloadSize -ne $sourceSize -or $downloadHash -ne $sourceHash) {
            throw "HDFS file size or SHA-256 differs from the local CSV at $($Entry.path)."
        }
        $downloadHash
    }
    finally {
        $resolvedTemp = (Resolve-Path -LiteralPath $tempPath).Path
        $expectedTemp = [IO.Path]::GetFullPath((Join-Path $tempParent $tempName))
        if ($resolvedTemp -ne $expectedTemp) {
            throw 'Temporary verification directory resolved outside its expected path.'
        }
        Remove-Item -LiteralPath $resolvedTemp -Recurse -Force
    }
}

function Get-HdfsStorage {
    param([string]$Path)

    foreach ($line in (Invoke-Hadoop $hdfs @('dfs', '-du', '-s', $Path))) {
        if ($line -match '^\s*(\d+)\s+(\d+)\s+(/.+)$' -and $Matches[3] -ceq $Path) {
            return [ordered]@{
                path = $Path
                logical_bytes = [long]$Matches[1]
                consumed_bytes_with_replication = [long]$Matches[2]
            }
        }
    }
    throw "HDFS storage consumption could not be verified for $Path."
}

$defaultFs = (Invoke-Hadoop $hdfs @('getconf', '-confKey', 'fs.defaultFS') | Select-Object -Last 1).Trim()
$permissionsEnabled = (Invoke-Hadoop $hdfs @('getconf', '-confKey', 'dfs.permissions.enabled') |
    Select-Object -Last 1).Trim()
$authentication = (Invoke-Hadoop $hdfs @('getconf', '-confKey', 'hadoop.security.authentication') |
    Select-Object -Last 1).Trim()
if ($defaultFs -notmatch '^hdfs://' -or $permissionsEnabled -cne 'true') {
    throw 'The configured filesystem must be HDFS with permission checks enabled.'
}
Invoke-Hadoop $hdfs @('dfs', '-ls', '-d', '/') | Out-Null
$groups = Invoke-Hadoop $hdfs @('groups')
if (($groups -join [Environment]::NewLine) -notmatch '(?m)^(\S+)\s*:') {
    throw 'Could not determine the effective Hadoop user.'
}
$hdfsUser = $Matches[1]
$safeMode = Invoke-Hadoop $hdfs @('dfsadmin', '-safemode', 'get')
if ($safeMode -notcontains 'Safe mode is OFF') {
    throw 'The NameNode must be out of safe mode.'
}
$dataNodeReport = Invoke-Hadoop $hdfs @('dfsadmin', '-report', '-live')
if (($dataNodeReport -join [Environment]::NewLine) -notmatch '(?m)^Live datanodes \((\d+)\):' -or
    [int]$Matches[1] -lt 1) {
    throw 'No live HDFS DataNode could be verified.'
}
$liveDataNodes = [int]$Matches[1]
$yarnReport = Invoke-Hadoop $yarn @('node', '-list')
if (($yarnReport -join [Environment]::NewLine) -notmatch '(?m)^\s*Total Nodes:\s*(\d+)' -or
    [int]$Matches[1] -lt 1) {
    throw 'No YARN nodes could be verified.'
}
$listedYarnNodes = [int]$Matches[1]
$runningYarnNodes = @($yarnReport | Where-Object { $_ -match '^\s*\S+\s+RUNNING\s+' }).Count
if ($runningYarnNodes -lt 1) {
    throw 'No running YARN NodeManager could be verified.'
}
Write-Output "HDFS is accessible with $liveDataNodes live DataNode(s) and $runningYarnNodes running YARN node(s)."

# Prevent writes to the local CSV between hashing and uploading it.
$localFile = [IO.File]::Open($sourcePath, 'Open', 'Read', 'Read')
try {
    $sourceSize = $localFile.Length
    $sourceHash = (Get-FileHash -InputStream $localFile -Algorithm SHA256).Hash.ToLowerInvariant()

    $rootEntry = Get-HdfsEntries -Paths $hdfsRoot -AllowMissing
    if (-not $rootEntry) {
        Invoke-Hadoop $hdfs @('dfs', '-mkdir', '-p', $hdfsRoot) | Out-Null
        $rootEntry = Get-HdfsEntries -Paths $hdfsRoot
    }
    Set-PrivateHdfsEntries @($rootEntry) '700' 'drwx------' | Out-Null
    Invoke-Hadoop $hdfs (@('dfs', '-mkdir', '-p') + $children) | Out-Null
    $layout = @(Get-HdfsEntries -Paths (@($hdfsRoot) + $children))
    $privateDirectories = @(Set-PrivateHdfsEntries $layout '700' 'drwx------')

    $existing = Get-HdfsEntries -Paths $destination -AllowMissing
    if ($existing) {
        if ($existing.owner -cne $hdfsUser) {
            throw "Unexpected HDFS owner at $destination."
        }
        $remoteHash = Get-VerifiedHdfsHash $existing
        $remoteFile = Set-PrivateHdfsEntries @($existing) '600' '-rw-------'
        $action = 'reused_existing'
    }
    else {
        $stage = "$hdfsRoot/raw/.ingest-$([guid]::NewGuid().ToString('N'))"
        try {
            Invoke-Hadoop $hdfs @('dfs', '-put', $sourcePath, $stage) | Out-Null
            $stageFile = Set-PrivateHdfsEntries @(Get-HdfsEntries -Paths $stage) '600' '-rw-------'
            Get-VerifiedHdfsHash $stageFile | Out-Null
            Invoke-Hadoop $hdfs @('dfs', '-mv', $stage, $destination) | Out-Null
            $remoteFile = Get-HdfsEntries -Paths $destination
            $remoteHash = Get-VerifiedHdfsHash $remoteFile
            $action = 'uploaded'
        }
        finally {
            # Remove only this invocation's unique staging file and its Hadoop temporary path.
            Invoke-Hadoop $hdfs @('dfs', '-rm', '-f', '-skipTrash', $stage, "$stage._COPYING_") | Out-Null
        }
    }
    if ($remoteFile.mode -ne '-rw-------' -or $remoteFile.extended_acl -or
        $remoteFile.owner -cne $hdfsUser) {
        throw "Owner-only file permissions could not be verified at $destination."
    }

    $blockSizeConfig = Invoke-Hadoop $hdfs @('getconf', '-confKey', 'dfs.blocksize')
    $defaultBlockSize = [long]($blockSizeConfig | Select-Object -Last 1)
    $fsck = Invoke-Hadoop $hdfs @('fsck', $destination, '-files', '-blocks', '-locations')
    $blocks = @(
        foreach ($line in $fsck) {
            if ($line -match '^\s*(\d+)\.\s+\S*:(blk_\d+_\d+)\s+len=(\d+)\s+Live_repl=(\d+)') {
                [ordered]@{
                    index = [int]$Matches[1]
                    block_id = $Matches[2]
                    length_bytes = [long]$Matches[3]
                    live_replicas = [int]$Matches[4]
                }
            }
        }
    )
    $healthy = @($fsck | Where-Object { $_ -match '^\s*Status:\s*HEALTHY\s*$' }).Count -gt 0
    $blockBytes = ($blocks | ForEach-Object { $_.length_bytes } | Measure-Object -Sum).Sum
    if (-not $healthy -or -not $blocks.Count -or $defaultBlockSize -le 0 -or
        $blockBytes -ne $sourceSize -or
        @($blocks | Where-Object { $_.live_replicas -lt $remoteFile.replication }).Count) {
        throw 'HDFS block health, length or replication could not be verified.'
    }

    $fileStorage = Get-HdfsStorage $destination
    $projectStorage = Get-HdfsStorage $hdfsRoot
    if ($fileStorage.logical_bytes -ne $sourceSize -or
        $fileStorage.consumed_bytes_with_replication -ne ($sourceSize * $remoteFile.replication)) {
        throw 'HDFS file storage accounting does not match the verified size and replication.'
    }

    $report = [ordered]@{
        schema_version = 1
        status = 'verified'
        action = $action
        verified_at_utc = [DateTime]::UtcNow.ToString('o')
        source = [ordered]@{ path = $sourceRelativePath; size_bytes = $sourceSize; sha256 = $sourceHash }
        hadoop = [ordered]@{
            filesystem = $defaultFs
            namenode_safe_mode = $false
            live_datanodes = $liveDataNodes
            listed_yarn_nodes = $listedYarnNodes
            running_yarn_nodes = $runningYarnNodes
            hdfs_permission_checks_enabled = $true
            authentication = $authentication
        }
        directories = @(
            $privateDirectories | ForEach-Object {
                [ordered]@{ path = $_.path; permissions_octal = '700'; symbolic_mode = $_.mode }
            }
        )
        hdfs_file = [ordered]@{
            path = $remoteFile.path
            permissions_octal = '600'
            symbolic_mode = $remoteFile.mode
            size_bytes = $remoteFile.size_bytes
            desired_replication = $remoteFile.replication
        }
        verification = [ordered]@{
            listing_verified = $true
            size_matches = $true
            retrieved_copy_sha256 = $remoteHash
            sha256_matches = $true
            fsck_status = 'HEALTHY'
            default_hdfs_block_size_bytes = $defaultBlockSize
            block_count = $blocks.Count
            blocks = $blocks
            file_storage = $fileStorage
            project_storage = $projectStorage
        }
    }

    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $reportPath))
    $reportTemp = "$reportPath.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        $json = $report | ConvertTo-Json -Depth 10
        [IO.File]::WriteAllText($reportTemp, $json + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
        if ([IO.File]::Exists($reportPath)) {
            [IO.File]::Replace($reportTemp, $reportPath, [NullString]::Value)
        }
        else {
            [IO.File]::Move($reportTemp, $reportPath)
        }
    }
    finally {
        [IO.File]::Delete($reportTemp)
    }
    Write-Output "$action $destination ($sourceSize bytes, SHA-256 verified, $($blocks.Count) healthy block(s))."
    Write-Output 'Wrote outputs/hdfs_ingestion_report.json.'
}
finally {
    $localFile.Dispose()
}