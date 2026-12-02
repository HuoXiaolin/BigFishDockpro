param([Parameter(Mandatory=$true)][string]$JobFile)
$ErrorActionPreference = 'Stop'
$jobDir = [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($JobFile))
$root = [IO.Directory]::GetParent($jobDir).FullName
$job = Get-Content -LiteralPath $JobFile -Raw -Encoding UTF8 | ConvertFrom-Json
$package = [IO.Path]::GetFullPath($job.path)
$target = [IO.Path]::GetFullPath($job.target)
$folder = [IO.Path]::GetDirectoryName($target)
$resultFile = Join-Path $root 'last-result.json'
$token = [Guid]::NewGuid().ToString('N')
$staged = Join-Path $folder ('.dock-' + $token + '.tmp')
$rollback = Join-Path $folder ('.dock-' + $token + '.bak')
$replaced = $false
$created = $false
$released = $false
$started = $false
$stream = $null

function Get-StreamDigest([IO.Stream]$reader) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($reader)).Replace('-','') }
    finally { $sha.Dispose() }
}

function Get-FileDigest([string]$path) {
    $reader = [IO.File]::OpenRead($path)
    try { return Get-StreamDigest $reader }
    finally { $reader.Dispose() }
}

function Clear-Download {
    for ($attempt=0; $attempt -lt 8; $attempt++) {
        try {
            if (![IO.File]::Exists($package)) { return }
            if ((Get-FileDigest $package) -ne $job.sha256) { throw 'Downloaded file changed after the update.' }
            [IO.File]::Delete($package)
            return
        } catch [IO.IOException] {
            if ($attempt -eq 7) { throw }
            [Threading.Thread]::Sleep(200)
        }
    }
}

function Save-Outcome([string]$state, [string]$detail) {
    $outcome = @{state=$state; version=$job.version; detail=$detail; package=$package}
    if ([IO.File]::Exists($rollback) -and ($job.backup -or $state -eq 'failed')) { $outcome.backup = $rollback }
    $temp = Join-Path $root ($token + '.json')
    [IO.File]::WriteAllText($temp, ($outcome | ConvertTo-Json -Compress))
    if ([IO.File]::Exists($resultFile)) { [IO.File]::Replace($temp,$resultFile,[NullString]::Value) }
    else { [IO.File]::Move($temp,$resultFile) }
}

function Check-Program([string]$path, [bool]$setup, [bool]$matchVersion) {
    $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($path)
    $actual = '{0}.{1}.{2}' -f $info.FileMajorPart,$info.FileMinorPart,$info.FileBuildPart
    if ($info.CompanyName.Trim() -ne 'HuoXiaolin' -or
        (!$setup -and $info.InternalName -ne 'BigFishDockpro') -or
        ($setup -and $info.FileDescription.Trim() -notlike '* Setup') -or
        ($matchVersion -and $actual -ne $job.version)) {
        throw "Product or version mismatch: $path ($actual)"
    }
}

function Start-Dock([string]$path) {
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $path
    $info.WorkingDirectory = [IO.Path]::GetDirectoryName($path)
    $info.UseShellExecute = $false
    $info.EnvironmentVariables['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    $child = [Diagnostics.Process]::Start($info)
    $child.Dispose()
}

function Wait-ForDock([int]$processId) {
    if ($processId -le 0) { return }
    $dockProcess = Get-Process -Id $processId -ErrorAction SilentlyContinue
    if (!$dockProcess) { return }
    try {
        if ($job.previous -and $dockProcess.Path -ne $job.previous) { return }
        if (!$dockProcess.WaitForExit(60000)) { throw 'The Dock is still running.' }
    } finally { $dockProcess.Dispose() }
}

try {
    Wait-ForDock $job.pid
    Wait-ForDock $job.launcherPid
    $released = $true
    if ([IO.Path]::GetDirectoryName($package) -ne (Join-Path $root 'downloads') -or
        [IO.Path]::GetExtension($package) -ne '.exe' -or $package -eq $target) {
        throw 'Invalid update location.'
    }
    $setup = $job.kind -eq 'installer'
    # Keep the verified bytes read-only until the installer exits or the copy is complete.
    $stream = [IO.File]::OpenRead($package)
    if ((Get-StreamDigest $stream) -ne $job.sha256) {
        throw 'SHA-256 mismatch.'
    }
    Check-Program $package $setup $true
    if ([IO.File]::Exists($target)) { Check-Program $target $false $false }
    if ($setup) {
        $info = New-Object Diagnostics.ProcessStartInfo
        $info.FileName = $package
        $info.Arguments = '/SP- /SILENT /NORESTART /NOCLOSEAPPLICATIONS /RESTARTEXITCODE=3010 /DIR="' + $folder + '"'
        $info.UseShellExecute = $false
        $installer = [Diagnostics.Process]::Start($info)
        try { $installer.WaitForExit(); $code = $installer.ExitCode }
        finally { $installer.Dispose() }
        if ($code -eq 2 -or $code -eq 5) { throw [OperationCanceledException]::new('Installation cancelled.') }
        if ($code -ne 0) { throw "Installer exit code $code." }
    } else {
        [IO.File]::Copy($package,$staged)
        if ([IO.File]::Exists($target)) {
            try { [IO.File]::Replace($staged,$target,$rollback) }
            catch [IO.IOException] {
                # FAT/exFAT may lack ReplaceFile. Both renames stay on the target volume.
                if (($_.Exception.GetBaseException().HResult -band 65535) -notin 1,50,120) { throw }
                [IO.File]::Move($target,$rollback)
                try { [IO.File]::Move($staged,$target) }
                catch { [IO.File]::Move($rollback,$target); throw }
            }
            $replaced = $true
        } else {
            [IO.File]::Move($staged,$target)
            $created = $true
        }
        if ((Get-FileDigest $target) -ne $job.sha256) {
            throw 'Portable replacement verification failed.'
        }
    }
    Check-Program $target $false $true
    $stream.Dispose()
    $stream = $null
    Save-Outcome 'success' ''
    Start-Dock $target
    $started = $true
    if ($replaced -and !$job.backup) { [IO.File]::Delete($rollback) }
    # Remove only the verified asset downloaded for this transaction.
    Clear-Download
} catch {
    $problem = $_.Exception
    if ($started) {
        Save-Outcome 'cleanup' $problem.Message
        exit 0
    }
    $state = if ($problem -is [OperationCanceledException]) { 'cancelled' } else { 'failed' }
    if ($replaced -and [IO.File]::Exists($rollback)) {
        try {
            # Both paths belong to this attempt; use same-volume renames for USB media too.
            [IO.File]::Move($target,$staged)
            [IO.File]::Move($rollback,$target)
        }
        catch { $problem = $_.Exception }
    } elseif ($created -and [IO.File]::Exists($target)) {
        [IO.File]::Delete($target)
    }
    Save-Outcome $state $problem.Message
    if ($released -and $job.previous -and [IO.File]::Exists($job.previous)) { Start-Dock $job.previous }
    exit 1
} finally {
    if ($stream) { $stream.Dispose() }
    if ([IO.File]::Exists($staged)) { [IO.File]::Delete($staged) }
    [IO.File]::Delete($JobFile)
    [IO.File]::Delete($PSCommandPath)
    [IO.Directory]::Delete($jobDir,$false)
}
