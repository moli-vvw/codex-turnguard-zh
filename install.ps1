[CmdletBinding()]
param(
    [string]$CodexHome = "",
    [switch]$UseSharedCodexHome,
    [string]$InstallRoot = "",
    [string]$BundleRoot = "",
    [string]$PackageSource = "",
    [string]$PackageZip = "",
    [string]$PackageZipUrl = "",
    [string]$ExpectedZipSha256 = "",
    [string]$TempDir = "",
    [switch]$NoTurnGuard,
    [string]$PythonExe = "",
    [switch]$AddToPath,
    [int]$CompactAt = 90,
    [int]$PrecomputeAt = 80,
    [switch]$SkipIntegrityCheck
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Write-Utf8NoBom([string]$Path, [string]$Text) {
    $enc = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Text, $enc)
}

function Write-Utf8Bom([string]$Path, [string]$Text) {
    $enc = New-Object System.Text.UTF8Encoding($true)
    [System.IO.File]::WriteAllText($Path, $Text, $enc)
}

function Get-CleanHeaderText([string]$Line) {
    if ($null -eq $Line) { return '' }
    $t = $Line.Trim()
    $hashIdx = $t.IndexOf('#')
    if ($hashIdx -gt 0) { $t = $t.Substring(0, $hashIdx).Trim() }
    return $t
}

function Test-IsHeaderLine([string]$Line) {
    $t = Get-CleanHeaderText $Line
    if (-not $t.StartsWith('[')) { return $false }
    if (-not $t.EndsWith(']')) { return $false }
    if ($t.Contains('=')) { return $false }
    $idx = 1
    if ($t.Length -gt 1 -and $t.Substring(1, 1) -eq '[') { $idx = 2 }
    if ($t.Length -le ($idx + 1)) { return $false }
    $code = [int][char]$t.Substring($idx, 1)
    $isLetter = ($code -ge 65 -and $code -le 90) -or ($code -ge 97 -and $code -le 122)
    return ($isLetter -or $code -eq 95)
}

function Get-SectionName([string]$HeaderLine) {
    $t = Get-CleanHeaderText $HeaderLine
    if ($t.StartsWith('[[') -and $t.EndsWith(']]') -and $t.Length -ge 4) {
        $t = $t.Substring(2, $t.Length - 4)
    } elseif ($t.StartsWith('[') -and $t.EndsWith(']') -and $t.Length -ge 2) {
        $t = $t.Substring(1, $t.Length - 2)
    }
    return ($t.Trim()).Replace('"', '').Replace("'", '')
}

function Test-InSection([string]$CurSec, [string]$SecName) {
    return ($CurSec -eq $SecName)
}

function Test-KeyLineInSection([string]$Line, [string]$Key) {
    if ($null -eq $Line) { return $false }
    if (Test-IsHeaderLine $Line) { return $false }
    $t = $Line.Trim()
    if (-not $t.StartsWith($Key)) { return $false }
    if ($t.Length -le $Key.Length) { return $false }
    $rest = $t.Substring($Key.Length).TrimStart()
    return $rest.StartsWith('=')
}

function Get-BracketDelta([string]$Text) {
    $delta = 0
    $inDq = $false
    $inSq = $false
    $esc = $false
    foreach ($ch in $Text.ToCharArray()) {
        if ($esc) { $esc = $false; continue }
        if ($inDq) {
            if ($ch -eq '\') { $esc = $true }
            elseif ($ch -eq '"') { $inDq = $false }
            continue
        }
        if ($inSq) {
            if ($ch -eq "'") { $inSq = $false }
            continue
        }
        if ($ch -eq '#') { break }
        if ($ch -eq '"') { $inDq = $true; continue }
        if ($ch -eq "'") { $inSq = $true; continue }
        if ($ch -eq '[') { $delta++ }
        elseif ($ch -eq ']') { $delta-- }
    }
    return $delta
}

function Remove-KeysInSection($Lines, [string]$SecName, [string[]]$Keys) {
    $out = New-Object System.Collections.Generic.List[string]
    $curSec = ''
    $i = 0
    while ($i -lt $Lines.Count) {
        $ln = [string]$Lines[$i]
        if (Test-IsHeaderLine $ln) {
            $curSec = (Get-SectionName $ln)
        }
        $hit = $false
        if ((Test-InSection $curSec $SecName)) {
            foreach ($k in $Keys) {
                if (Test-KeyLineInSection $ln $k) { $hit = $true; break }
            }
        }
        if ($hit) {
            $delta = Get-BracketDelta $ln
            $i++
            while ($delta -gt 0 -and $i -lt $Lines.Count -and -not (Test-IsHeaderLine ([string]$Lines[$i]))) {
                $delta += Get-BracketDelta ([string]$Lines[$i])
                $i++
            }
            continue
        }
        $out.Add($ln)
        $i++
    }
    return ,$out
}

function Test-HasKeyInSection($Lines, [string]$SecName, [string]$Key) {
    $curSec = ''
    foreach ($lnObj in $Lines) {
        $ln = [string]$lnObj
        if (Test-IsHeaderLine $ln) { $curSec = (Get-SectionName $ln) }
        elseif ((Test-InSection $curSec $SecName) -and (Test-KeyLineInSection $ln $Key)) { return $true }
    }
    return $false
}

function Remove-TurnGuardSections($Lines) {
    $out = New-Object System.Collections.Generic.List[string]
    $skip = $false
    foreach ($lnObj in $Lines) {
        $ln = [string]$lnObj
        if (Test-IsHeaderLine $ln) {
            $h = Get-SectionName $ln
            if ($h -eq 'mcp_servers.turn-guard' -or $h.StartsWith('mcp_servers.turn-guard.')) {
                $skip = $true
                continue
            } else {
                $skip = $false
            }
        }
        if (-not $skip) { $out.Add($ln) }
    }
    return ,$out
}

function Insert-AfterLine($Lines, [int]$Index, [string[]]$NewLines) {
    $res = New-Object System.Collections.Generic.List[string]
    for ($k = 0; $k -le $Index -and $k -lt $Lines.Count; $k++) { $res.Add([string]$Lines[$k]) }
    foreach ($nl in $NewLines) { $res.Add([string]$nl) }
    for ($k = $Index + 1; $k -lt $Lines.Count; $k++) { $res.Add([string]$Lines[$k]) }
    return ,$res
}

function Add-ManagedSection($Lines, [string]$Header, [string[]]$BodyLines) {
    $list = New-Object System.Collections.Generic.List[string]
    foreach ($l in $Lines) { $list.Add([string]$l) }
    $targetSec = Get-SectionName $Header
    for ($i = 0; $i -lt $list.Count; $i++) {
        if ((Test-IsHeaderLine $list[$i]) -and ((Get-SectionName $list[$i]) -eq $targetSec)) {
            return ,(Insert-AfterLine $list $i $BodyLines)
        }
    }
    if ($list.Count -gt 0 -and $list[$list.Count - 1].Trim() -ne '') { $list.Add('') }
    $list.Add($Header)
    foreach ($b in $BodyLines) { $list.Add($b) }
    return ,$list
}

function Invoke-NativeUtf8([string]$Exe, [string]$ArgString, [string]$WorkDir, [int]$TimeoutSec = 60) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = $ArgString
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $psi.StandardOutputEncoding = $utf8
    $psi.StandardErrorEncoding = $utf8
    $psi.CreateNoWindow = $true
    if ($WorkDir -and (Test-Path -LiteralPath $WorkDir)) { $psi.WorkingDirectory = $WorkDir }
    $p = New-Object System.Diagnostics.Process
    $p.StartInfo = $psi
    try {
        [void]$p.Start()
        $outTask = $p.StandardOutput.ReadToEndAsync()
        $errTask = $p.StandardError.ReadToEndAsync()
        if (-not $p.WaitForExit($TimeoutSec * 1000)) {
            try { $p.Kill() } catch {}
            throw "Offline check timed out after $TimeoutSec s: $Exe $ArgString"
        }
        $out = $outTask.Result
        $err = $errTask.Result
        return [pscustomobject]@{ ExitCode = $p.ExitCode; StdOut = $out; StdErr = $err }
    } finally {
        $p.Dispose()
    }
}

function Find-Python([string]$Explicit) {
    $ErrorActionPreference = 'Continue'
    $cands = New-Object System.Collections.Generic.List[string]
    if ($Explicit -ne '') { $cands.Add($Explicit) }
    $pyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($null -eq $pyLauncher) { $pyLauncher = Get-Command py -ErrorAction SilentlyContinue }
    if ($null -ne $pyLauncher) {
        try {
            $out = & $pyLauncher.Source -3 -c "import sys; assert sys.version_info >= (3,11); print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { return ([string]$out).Trim() }
        } catch {}
    }
    foreach ($name in @('python.exe', 'python', 'python3.exe', 'python3')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($null -ne $cmd -and $cmd.Source) { $cands.Add($cmd.Source) }
    }
    foreach ($exe in $cands) {
        if (-not (Test-Path -LiteralPath $exe)) { continue }
        try {
            $out = & $exe -B -c "import sys, tomllib; assert sys.version_info >= (3,11); print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { return ([string]$out).Trim() }
        } catch {}
    }
    return ''
}

function Assert-TomlValid([string]$FilePath, [string]$Py) {
    if ($Py -ne '') {
        $ErrorActionPreference = 'Continue'
        & $Py -B -c "import sys, tomllib; tomllib.load(open(sys.argv[1], 'rb'))" $FilePath 2>$null
        if ($LASTEXITCODE -ne 0) {
            throw "Generated config.toml failed tomllib validation. Original config was not overwritten."
        }
    }
}

function Get-RunningFromDir([string]$Dir) {
    $prefix = $Dir.TrimEnd('\') + '\'
    $procs = Get-CimInstance Win32_Process -Filter "Name='codex.exe' OR Name='codex-code-mode-host.exe'" -ErrorAction SilentlyContinue
    $hits = New-Object System.Collections.Generic.List[string]
    foreach ($p in $procs) {
        $ep = [string]$p.ExecutablePath
        if ($ep -and $ep.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
            $hits.Add("$($p.ProcessId) ($ep)")
        }
    }
    return ,$hits
}

function Extract-ProviderInheritance([string]$SrcConfigPath) {
    $lines = [System.IO.File]::ReadAllText($SrcConfigPath) -replace "`r`n", "`n" -split "`n"
    $rootKeys = @('model', 'model_provider', 'model_reasoning_effort', 'model_reasoning_summary', 'model_verbosity', 'model_context_window', 'model_auto_compact_token_limit')
    $rootOut = New-Object System.Collections.Generic.List[string]
    $providerOut = New-Object System.Collections.Generic.List[string]
    $curSec = ''
    $copyProv = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        $ln = $lines[$i]
        if (Test-IsHeaderLine $ln) {
            $curSec = (Get-SectionName $ln)
            $copyProv = ($curSec -eq 'model_providers' -or $curSec.StartsWith('model_providers.'))
            if ($copyProv) { $providerOut.Add($ln) }
            continue
        }
        if ($copyProv) {
            $providerOut.Add($ln)
        } elseif ($curSec -eq '') {
            foreach ($k in $rootKeys) {
                if (Test-KeyLineInSection $ln $k) {
                    if ((Get-BracketDelta $ln) -eq 0) { $rootOut.Add($ln) }
                }
            }
        }
    }
    $res = New-Object System.Collections.Generic.List[string]
    foreach ($r in $rootOut) { $res.Add($r) }
    if ($providerOut.Count -gt 0) {
        if ($res.Count -gt 0) { $res.Add('') }
        foreach ($p in $providerOut) { $res.Add($p) }
    }
    return ,$res
}

# ---------------- Main ----------------

if ([string]::IsNullOrWhiteSpace($BundleRoot)) {
    $BundleRoot = $PSScriptRoot
    if ([string]::IsNullOrWhiteSpace($BundleRoot)) { $BundleRoot = (Split-Path -Parent $MyInvocation.MyCommand.Path) }
}
$bundle = [System.IO.Path]::GetFullPath($BundleRoot)
if ([string]::IsNullOrWhiteSpace($TempDir)) { $TempDir = [System.IO.Path]::GetTempPath() }
$tempBase = [System.IO.Path]::GetFullPath($TempDir)
$laDir = $env:LOCALAPPDATA
if ([string]::IsNullOrWhiteSpace($laDir)) { $laDir = [Environment]::GetFolderPath('LocalApplicationData') }
$upDir = $env:USERPROFILE
if ([string]::IsNullOrWhiteSpace($upDir)) { $upDir = [Environment]::GetFolderPath('UserProfile') }
if ($InstallRoot -eq '') { $InstallRoot = Join-Path $laDir 'CodexTurnGuard' }
if ($CodexHome -eq '') {
    if ($UseSharedCodexHome) {
        $CodexHome = Join-Path $upDir '.codex'
    } else {
        $CodexHome = Join-Path $upDir '.codex-turnguard'
    }
}
$CodexHome = [System.IO.Path]::GetFullPath($CodexHome)
$InstallRoot = [System.IO.Path]::GetFullPath($InstallRoot)

# Safety guards on target directories
foreach ($p in @($CodexHome, $InstallRoot, $tempBase)) {
    $root = [System.IO.Path]::GetPathRoot($p)
    if ($p.TrimEnd('\') -eq $root.TrimEnd('\')) { throw "Refusing to use filesystem root as a target directory: $p" }
}
if ($InstallRoot.TrimEnd('\') -ieq $env:USERPROFILE.TrimEnd('\')) { throw "Refusing to use USERPROFILE root as InstallRoot." }
if ($InstallRoot.TrimEnd('\') -ieq $CodexHome.TrimEnd('\')) { throw "InstallRoot and CodexHome must be different directories." }

if ($CompactAt -lt 1 -or $CompactAt -gt 99) { throw "CompactAt must be between 1 and 99 (default 90, below upstream 100 cap)." }
if ($PrecomputeAt -lt 1 -or $PrecomputeAt -gt $CompactAt) { throw "PrecomputeAt must be >=1 and <= CompactAt." }

# Refuse if Codex processes are currently running from target runtime dir (never kill processes)
$pkgDst = Join-Path $InstallRoot 'package'
$runningHits = Get-RunningFromDir $pkgDst
if ($runningHits.Count -gt 0) {
    throw "Codex is currently running from the target install directory ($pkgDst). Close it first, then re-run install.ps1: $($runningHits -join ', ')"
}

# Resolve runtime package source and stage-swap into InstallRoot\package
$resolvedPkgSrc = ''
$extractTmp = ''
$downloadedZipTmp = ''
$stagePkg = ''
$oldPkgBackup = ''
try {
    if ($PackageSource -ne '') {
        $resolvedPkgSrc = [System.IO.Path]::GetFullPath($PackageSource)
    } elseif (Test-Path -LiteralPath (Join-Path $bundle 'package\bin\codex.exe')) {
        $resolvedPkgSrc = Join-Path $bundle 'package'
    } else {
        $tmpZip = ''
        $deleteTmpZip = $false
        if ($PackageZip -ne '') {
            $tmpZip = [System.IO.Path]::GetFullPath($PackageZip)
            if (-not (Test-Path -LiteralPath $tmpZip)) { throw "PackageZip not found: $tmpZip" }
        } elseif ($PackageZipUrl -ne '') {
            New-Item -ItemType Directory -Force -Path $tempBase | Out-Null
            $tmpZip = Join-Path $tempBase ("codex-zh-pkg-" + [guid]::NewGuid().ToString('N') + ".zip")
            $deleteTmpZip = $true
            $downloadedZipTmp = $tmpZip
            Write-Host "Downloading binary package from $PackageZipUrl ..."
            $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
            if ($null -ne $curl) {
                $ErrorActionPreference = 'Continue'
                & curl.exe -L --fail --retry 3 --connect-timeout 30 -o $tmpZip $PackageZipUrl
                $curlRc = $LASTEXITCODE
                $ErrorActionPreference = 'Stop'
                if ($curlRc -ne 0) { throw "curl download failed with exit code $curlRc" }
            } else {
                Invoke-WebRequest -Uri $PackageZipUrl -OutFile $tmpZip -UseBasicParsing -TimeoutSec 1800
            }
        } else {
            throw "Runtime package not found. Put 'package/' next to install.ps1 (full bundle), or pass -PackageZip / -PackageZipUrl."
        }

        if ($ExpectedZipSha256 -ne '') {
            $actualZipHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $tmpZip).Hash.ToLowerInvariant()
            $wantHash = $ExpectedZipSha256.ToLowerInvariant().Replace('sha256:', '').Trim()
            if ($actualZipHash -ne $wantHash) {
                throw "Package ZIP SHA256 mismatch: expected $wantHash, actual $actualZipHash"
            }
            Write-Host "Package ZIP SHA256 verified: $actualZipHash"
        }
        New-Item -ItemType Directory -Force -Path $tempBase | Out-Null
        $extractTmp = Join-Path $tempBase ("codex-zh-extract-" + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Force -Path $extractTmp | Out-Null
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Compression.ZipFile]::ExtractToDirectory($tmpZip, $extractTmp)
        if ($deleteTmpZip -and (Test-Path -LiteralPath $tmpZip)) {
            Remove-Item -LiteralPath $tmpZip -Force -ErrorAction SilentlyContinue
        }
        if (Test-Path -LiteralPath (Join-Path $extractTmp 'package\bin\codex.exe')) {
            $resolvedPkgSrc = Join-Path $extractTmp 'package'
        } elseif (Test-Path -LiteralPath (Join-Path $extractTmp 'bin\codex.exe')) {
            $resolvedPkgSrc = $extractTmp
        } else {
            throw "Extracted ZIP does not contain package/bin/codex.exe (or bin/codex.exe)."
        }
    }

    if (-not (Test-Path -LiteralPath (Join-Path $resolvedPkgSrc 'bin\codex.exe'))) {
        throw "Invalid package source (missing bin/codex.exe): $resolvedPkgSrc"
    }

    # Optional SHA256SUMS.txt integrity verification for bundled files that are present locally
    $sumsFile = Join-Path $bundle 'SHA256SUMS.txt'
    if ((-not $SkipIntegrityCheck) -and (Test-Path -LiteralPath $sumsFile)) {
        foreach ($line in ([System.IO.File]::ReadAllLines($sumsFile))) {
            $t = $line.Trim()
            if ($t -eq '') { continue }
            $parts = $t -split '\s+', 2
            if ($parts.Count -lt 2) { continue }
            $expected = $parts[0].ToLowerInvariant()
            $rel = $parts[1].Trim().TrimStart('*').Replace('/', '\')
            $fp = Join-Path $bundle $rel
            if (Test-Path -LiteralPath $fp) {
                $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $fp).Hash.ToLowerInvariant()
                if ($actual -ne $expected) { throw "Integrity check failed for bundled file: $rel" }
            }
        }
        Write-Host "SHA256SUMS.txt integrity check passed."
    }

    New-Item -ItemType Directory -Force -Path $CodexHome | Out-Null
    New-Item -ItemType Directory -Force -Path $InstallRoot | Out-Null

    $stagePkg = Join-Path $InstallRoot ("package.new-" + $PID)
    if (Test-Path -LiteralPath $stagePkg) { Remove-Item -LiteralPath $stagePkg -Recurse -Force }
    Copy-Item -LiteralPath $resolvedPkgSrc -Destination $stagePkg -Recurse -Force
    if (Test-Path -LiteralPath $pkgDst) {
        $oldPkgBackup = Join-Path $InstallRoot ("package.prev-" + [DateTime]::Now.ToString('yyyyMMddHHmmss'))
        Move-Item -LiteralPath $pkgDst -Destination $oldPkgBackup -Force
    }
    try {
        Move-Item -LiteralPath $stagePkg -Destination $pkgDst -Force
        $stagePkg = ''
        if ($oldPkgBackup -ne '' -and (Test-Path -LiteralPath $oldPkgBackup)) {
            Remove-Item -LiteralPath $oldPkgBackup -Recurse -Force -ErrorAction SilentlyContinue
            $oldPkgBackup = ''
        }
    } catch {
        if (-not (Test-Path -LiteralPath $pkgDst) -and $oldPkgBackup -ne '' -and (Test-Path -LiteralPath $oldPkgBackup)) {
            Move-Item -LiteralPath $oldPkgBackup -Destination $pkgDst -Force
        }
        throw
    }
} finally {
    if ($extractTmp -ne '' -and (Test-Path -LiteralPath $extractTmp)) {
        Remove-Item -LiteralPath $extractTmp -Recurse -Force -ErrorAction SilentlyContinue
    }
    if ($downloadedZipTmp -ne '' -and (Test-Path -LiteralPath $downloadedZipTmp)) {
        Remove-Item -LiteralPath $downloadedZipTmp -Force -ErrorAction SilentlyContinue
    }
    if ($stagePkg -ne '' -and (Test-Path -LiteralPath $stagePkg)) {
        Remove-Item -LiteralPath $stagePkg -Recurse -Force -ErrorAction SilentlyContinue
    }
}

$installedExe = Join-Path $pkgDst 'bin\codex.exe'

# 2) Language pack & theme into default CODEX_HOME locations
$langSrc = Join-Path $bundle 'resources\languages\zh-CN'
$langDst = Join-Path $CodexHome 'ccu\languages\zh-CN'
if (-not (Test-Path -LiteralPath (Join-Path $langSrc 'manifest.json'))) { throw "Missing bundled language pack at $langSrc" }
New-Item -ItemType Directory -Force -Path $langDst | Out-Null
Copy-Item -LiteralPath (Join-Path $langSrc 'manifest.json') -Destination (Join-Path $langDst 'manifest.json') -Force
Copy-Item -LiteralPath (Join-Path $langSrc 'messages.ftl') -Destination (Join-Path $langDst 'messages.ftl') -Force

$themeSrc = Join-Path $bundle 'resources\themes\rainbow_color\theme.json'
$themeDstDir = Join-Path $CodexHome 'ccu\themes\rainbow_color'
if (-not (Test-Path -LiteralPath $themeSrc)) { throw "Missing bundled rainbow_color theme: $themeSrc" }
New-Item -ItemType Directory -Force -Path $themeDstDir | Out-Null
Copy-Item -LiteralPath $themeSrc -Destination (Join-Path $themeDstDir 'theme.json') -Force

Write-Utf8NoBom (Join-Path $CodexHome 'ui-language') "zh-CN`n"
Write-Utf8NoBom (Join-Path $CodexHome 'ui-theme') "rainbow_color`n"
Write-Utf8NoBom (Join-Path $CodexHome 'ui-statusline-preset') "rainbow_color`n"

# 3) Python detection and Turn Guard installation
$pyExe = ''
if (-not $NoTurnGuard) {
    $pyExe = Find-Python $PythonExe
}
$tgEnabled = ($pyExe -ne '')

$tgRoot = Join-Path $CodexHome 'turn-guard'
if ($tgEnabled) {
    $tgBundleSrc = Join-Path $bundle 'turn-guard'
    if (-not (Test-Path -LiteralPath (Join-Path $tgBundleSrc 'plugins\turn-guard\mcp\statusline_server.py'))) {
        throw "Bundle is missing turn-guard plugin files under $tgBundleSrc"
    }
    $stageTg = Join-Path $CodexHome ("turn-guard.new-" + $PID)
    if (Test-Path -LiteralPath $stageTg) { Remove-Item -LiteralPath $stageTg -Recurse -Force }
    Copy-Item -LiteralPath $tgBundleSrc -Destination $stageTg -Recurse -Force
    Get-ChildItem -LiteralPath $stageTg -Recurse -Force -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    $oldTg = Join-Path $CodexHome ("turn-guard.prev-" + [DateTime]::Now.ToString('yyyyMMddHHmmss'))
    if (Test-Path -LiteralPath $tgRoot) {
        Move-Item -LiteralPath $tgRoot -Destination $oldTg -Force
    }
    Move-Item -LiteralPath $stageTg -Destination $tgRoot -Force
    if (Test-Path -LiteralPath $oldTg) { Remove-Item -LiteralPath $oldTg -Recurse -Force -ErrorAction SilentlyContinue }
    $serverPy = Join-Path $tgRoot 'plugins\turn-guard\mcp\statusline_server.py'
    $ErrorActionPreference = 'Continue'
    & $pyExe -B -c "import sys, tomllib, ast; ast.parse(open(sys.argv[1], encoding='utf-8').read())" $serverPy 2>$null
    $astRc = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($astRc -ne 0) { throw "Turn Guard server syntax check failed under $pyExe" }
} elseif (-not $NoTurnGuard) {
    Write-Host "NOTE: Python 3.11+ was not found. Installing Chinese UI + native statusline + compaction WITHOUT Turn Guard MCP." -ForegroundColor Yellow
    Write-Host "      To enable model-reply counter / cache / TTFT / TPS later: install Python 3.12+ (e.g. winget install --id Python.Python.3.12 -e), then re-run install.ps1." -ForegroundColor Yellow
}

# 4) Build & atomically write config.toml, roll back on smoke/strict-config failure
$cfgPath = Join-Path $CodexHome 'config.toml'
$cfgExisted = (Test-Path -LiteralPath $cfgPath)
$cfgBackup = ''
try {
    $lines = New-Object System.Collections.Generic.List[string]
    if ($cfgExisted) {
        $stamp = [DateTime]::Now.ToString('yyyyMMddHHmmss')
        $cfgBackup = Join-Path $CodexHome ("config.toml.bak-turnguard-" + $stamp)
        Copy-Item -LiteralPath $cfgPath -Destination $cfgBackup -Force
        $rawCfg = ([System.IO.File]::ReadAllText($cfgPath)) -replace "`r`n", "`n"
        $rawCfg = $rawCfg.TrimEnd("`n")
        if ($rawCfg -ne '') {
            foreach ($l in ($rawCfg -split "`n")) { $lines.Add([string]$l) }
        }
    } else {
        # Fresh CODEX_HOME: optionally inherit auth.json + model/provider settings from default ~/.codex
        $origHome = Join-Path $env:USERPROFILE '.codex'
        if (-not $UseSharedCodexHome -and ($origHome.TrimEnd('\') -ne $CodexHome.TrimEnd('\'))) {
            $origAuth = Join-Path $origHome 'auth.json'
            $dstAuth = Join-Path $CodexHome 'auth.json'
            if ((Test-Path -LiteralPath $origAuth) -and (-not (Test-Path -LiteralPath $dstAuth))) {
                Copy-Item -LiteralPath $origAuth -Destination $dstAuth -Force
                Write-Host "Copied login auth.json from original ~/.codex into new CODEX_HOME (original untouched)."
            }
            $origCfg = Join-Path $origHome 'config.toml'
            if (Test-Path -LiteralPath $origCfg) {
                $inherited = Extract-ProviderInheritance $origCfg
                foreach ($l in $inherited) { $lines.Add($l) }
                if ($lines.Count -gt 0) { $lines.Add('') }
            }
        }
    }

    $hasStatusLine = Test-HasKeyInSection $lines 'tui' 'status_line'

    $curList = $lines
    $curList = Remove-TurnGuardSections $curList
    $curList = Remove-KeysInSection $curList '' @('model_reply_compact_precompute_threshold', 'model_reply_compact_threshold')
    $curList = Remove-KeysInSection $curList 'features' @('tui_extensions_statusline', 'async_compaction')
    $tuiRemove = @('status_line_use_colors', 'status_line_provider')
    if (-not $hasStatusLine) { $tuiRemove += 'status_line' }
    $curList = Remove-KeysInSection $curList 'tui' $tuiRemove

    # Insert root compaction thresholds right before first section header (TOML root table)
    $firstSec = $curList.Count
    for ($i = 0; $i -lt $curList.Count; $i++) {
        if (Test-IsHeaderLine ([string]$curList[$i])) { $firstSec = $i; break }
    }
    $rootLines = @(
        '# Reply-count auto-compaction thresholds (trigger before upstream 100 model-reply cap)',
        "model_reply_compact_precompute_threshold = $PrecomputeAt",
        "model_reply_compact_threshold = $CompactAt"
    )
    $tmpList = New-Object System.Collections.Generic.List[string]
    for ($i = 0; $i -lt $firstSec; $i++) { $tmpList.Add([string]$curList[$i]) }
    if ($firstSec -lt $curList.Count -and $firstSec -gt 0 -and ([string]$curList[$firstSec - 1]).Trim() -ne '') { $tmpList.Add('') }
    foreach ($rl in $rootLines) { $tmpList.Add($rl) }
    if ($firstSec -lt $curList.Count) { $tmpList.Add('') }
    for ($i = $firstSec; $i -lt $curList.Count; $i++) { $tmpList.Add([string]$curList[$i]) }
    $curList = $tmpList

    $curList = Add-ManagedSection $curList '[features]' @(
        'tui_extensions_statusline = true',
        'async_compaction = true'
    )

    $tuiItems = '["model-with-reasoning", "context-tokens", "context-progress", "session-timing", "total-input-tokens", "total-output-tokens", "thread-id", "run-state"]'
    $tuiLines = @('status_line_use_colors = true')
    if (-not $hasStatusLine) {
        $tuiLines += "status_line = $tuiItems"
    }
    if ($tgEnabled) {
        $tuiLines += 'status_line_provider = { server = "turn-guard", tool = "statusline" }'
    }
    $curList = Add-ManagedSection $curList '[tui]' $tuiLines

    if ($tgEnabled) {
        $serverPy = Join-Path $tgRoot 'plugins\turn-guard\mcp\statusline_server.py'
        $tgPluginsCwd = Join-Path $tgRoot 'plugins'
        $toFwd = { param($p) ([string]$p).Replace('\', '/') }
        $pyFwd = (& $toFwd $pyExe)
        $srvFwd = (& $toFwd $serverPy)
        $cwdFwd = (& $toFwd $tgPluginsCwd)
        $homeFwd = (& $toFwd $CodexHome)
        $curList.Add('')
        $curList.Add('[mcp_servers.turn-guard]')
        $curList.Add('command = "' + $pyFwd + '"')
        $curList.Add('args = ["-u", "-X", "utf8", "' + $srvFwd + '"]')
        $curList.Add('cwd = "' + $cwdFwd + '"')
        $curList.Add('startup_timeout_sec = 30')
        $curList.Add('')
        $curList.Add('[mcp_servers.turn-guard.env]')
        $curList.Add('CODEX_HOME = "' + $homeFwd + '"')
        $curList.Add('TURN_GUARD_LIMIT = "100"')
        $curList.Add('TURN_GUARD_WARN_AT = "85"')
        $curList.Add('TURN_GUARD_CRITICAL_AT = "95"')
        $curList.Add('TURN_GUARD_NOTIFY = "1"')
    }

    $outText = ($curList -join "`n").TrimEnd("`n") + "`n"
    $tmpCfg = Join-Path $CodexHome ("config.toml.new-" + $PID + ".toml")
    try {
        Write-Utf8NoBom $tmpCfg $outText
        Assert-TomlValid $tmpCfg $pyExe
        Move-Item -LiteralPath $tmpCfg -Destination $cfgPath -Force
    } finally {
        if (Test-Path -LiteralPath $tmpCfg) { Remove-Item -LiteralPath $tmpCfg -Force -ErrorAction SilentlyContinue }
    }

    # 5) Launchers in InstallRoot\bin (ANSI .cmd; UTF-8 BOM .ps1)
    $binDir = Join-Path $InstallRoot 'bin'
    New-Item -ItemType Directory -Force -Path $binDir | Out-Null
    $chHome = $CodexHome.TrimEnd('\')
    $langRoot = Join-Path $chHome 'ccu\languages'
    $themeRoot = Join-Path $chHome 'ccu\themes'

    $cmdLines = @(
        '@echo off',
        'setlocal',
        ('set "CODEX_HOME=' + $chHome + '"'),
        ('set "CODEX_CCU_LANGUAGE_PACK_ROOT=' + $langRoot + '"'),
        ('set "CODEX_CCU_THEME_PACK_ROOT=' + $themeRoot + '"'),
        'set "CODEX_CCU_THEME=rainbow_color"',
        ('"' + $installedExe + '" %*'),
        'exit /b %ERRORLEVEL%'
    )
    $cmdPath = Join-Path $binDir 'codex-zh.cmd'
    [System.IO.File]::WriteAllText($cmdPath, (($cmdLines -join "`r`n") + "`r`n"), [System.Text.Encoding]::Default)

    $psLines = @(
        ('$env:CODEX_HOME = ' + "'" + $chHome.Replace("'", "''") + "'"),
        ('$env:CODEX_CCU_LANGUAGE_PACK_ROOT = ' + "'" + $langRoot.Replace("'", "''") + "'"),
        ('$env:CODEX_CCU_THEME_PACK_ROOT = ' + "'" + $themeRoot.Replace("'", "''") + "'"),
        "`$env:CODEX_CCU_THEME = 'rainbow_color'",
        (('& ' + "'" + $installedExe.Replace("'", "''") + "'") + ' @args'),
        'exit $LASTEXITCODE'
    )
    $ps1Path = Join-Path $binDir 'codex-zh.ps1'
    Write-Utf8Bom $ps1Path (($psLines -join "`r`n") + "`r`n")

    if ($AddToPath) {
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        if ($null -eq $userPath) { $userPath = '' }
        $parts = $userPath -split ';' | Where-Object { $_ -ne '' }
        $already = $false
        foreach ($p in $parts) { if ($p.TrimEnd('\') -ieq $binDir.TrimEnd('\')) { $already = $true } }
        if (-not $already) {
            $newPath = ($parts + $binDir) -join ';'
            [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
            Write-Host "Added $binDir to User PATH (open a new terminal to use 'codex-zh')."
        }
    }

    # Offline smoke checks on installed binary (never starts model turns, never calls model APIs)
    $smokeEnvLang = $env:CODEX_CCU_LANGUAGE_PACK_ROOT
    $smokeEnvTheme = $env:CODEX_CCU_THEME_PACK_ROOT
    $smokeEnvThemeId = $env:CODEX_CCU_THEME
    $smokeEnvHome = $env:CODEX_HOME
    try {
        $env:CODEX_HOME = $CodexHome
        $env:CODEX_CCU_LANGUAGE_PACK_ROOT = $langRoot
        $env:CODEX_CCU_THEME_PACK_ROOT = $themeRoot
        $env:CODEX_CCU_THEME = 'rainbow_color'
        $vr = Invoke-NativeUtf8 $installedExe '--version' $CodexHome 60
        if ($vr.ExitCode -ne 0) { throw "codex --version failed: $($vr.StdOut) $($vr.StdErr)" }
        $ir = Invoke-NativeUtf8 $installedExe '--i18n-self-check' $CodexHome 60
        if ($ir.ExitCode -ne 0) { throw "codex --i18n-self-check failed: $($ir.StdOut) $($ir.StdErr)" }
        $i18nJson = $ir.StdOut.Trim() | ConvertFrom-Json
        if (-not $i18nJson.active -or -not ([string]$i18nJson.locale).StartsWith('zh')) {
            throw "i18n self-check did not activate zh locale: $($i18nJson | ConvertTo-Json -Compress)"
        }
        $cr = Invoke-NativeUtf8 $installedExe 'app-server --print-startup-config' $CodexHome 60
        if ($cr.ExitCode -ne 0) { throw "codex config load check failed (app-server --print-startup-config exit $($cr.ExitCode)). Rolling back config.toml." }
        $sr = Invoke-NativeUtf8 $installedExe 'app-server --strict-config --print-startup-config' $CodexHome 60
        $strictRc = $sr.ExitCode
        Write-Host ("Installed codex version: " + $vr.StdOut.Trim()) -ForegroundColor Green
        Write-Host ("i18n self-check: active=" + $i18nJson.active + " locale=" + $i18nJson.locale) -ForegroundColor Green
        Write-Host "Config load check: passed" -ForegroundColor Green
        if ($strictRc -ne 0) {
            Write-Host "NOTE: strict-schema (--strict-config) check reported non-fatal extra/extension keys; normal mode loads this config fine." -ForegroundColor Yellow
        } else {
            Write-Host "Strict config check: passed" -ForegroundColor Green
        }
    } finally {
        $env:CODEX_CCU_LANGUAGE_PACK_ROOT = $smokeEnvLang
        $env:CODEX_CCU_THEME_PACK_ROOT = $smokeEnvTheme
        $env:CODEX_CCU_THEME = $smokeEnvThemeId
        $env:CODEX_HOME = $smokeEnvHome
        $ErrorActionPreference = 'Stop'
    }
} catch {
    # Roll back config.toml so a failed install never leaves an invalid config behind
    if ($cfgExisted -and $cfgBackup -ne '' -and (Test-Path -LiteralPath $cfgBackup)) {
        Copy-Item -LiteralPath $cfgBackup -Destination $cfgPath -Force
    } elseif (-not $cfgExisted -and (Test-Path -LiteralPath $cfgPath)) {
        Remove-Item -LiteralPath $cfgPath -Force -ErrorAction SilentlyContinue
    }
    throw
}

Write-Host ""
Write-Host "INSTALL_OK"
Write-Host "CODEX_HOME=$CodexHome"
Write-Host "INSTALL_ROOT=$InstallRoot"
Write-Host "LAUNCHER_CMD=$cmdPath"
Write-Host "LAUNCHER_PS1=$ps1Path"
Write-Host "TURN_GUARD_ENABLED=$($tgEnabled.ToString().ToLowerInvariant())"
Write-Host "PYTHON_EXE=$pyExe"
Write-Host "CONFIG_PATH=$cfgPath"
Write-Host "CONFIG_BACKUP=$cfgBackup"
Write-Host ""
Write-Host "Start the Chinese + Turn Guard Codex with:"
Write-Host "  $cmdPath"
Write-Host "Or in PowerShell:"
Write-Host "  & '$ps1Path'"
Write-Host "Note: the Chinese UI lives in the custom codex.exe binary. Always launch via codex-zh (or codex-zh.ps1),"
Write-Host "not the official npm 'codex' binary. Original 'codex' and %USERPROFILE%\.codex are untouched unless -UseSharedCodexHome was passed."
