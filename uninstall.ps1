[CmdletBinding()]
param(
    [string]$CodexHome = "",
    [switch]$UseSharedCodexHome,
    [string]$InstallRoot = "",
    [string]$RestoreConfigBackup = "",
    [switch]$KeepRuntime,
    [switch]$KeepTurnGuardDir,
    [switch]$KeepUiFiles,
    [switch]$KeepCompaction,
    [switch]$RemoveUserPathEntry
)

$ErrorActionPreference = 'Stop'

function Write-Utf8NoBom([string]$Path, [string]$Text) {
    $enc = New-Object System.Text.UTF8Encoding($false)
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

function Remove-KeysInSection($Lines, [string]$SecName, [string[]]$Keys, [string]$MustContain = "") {
    $out = New-Object System.Collections.Generic.List[string]
    $curSec = ''
    $i = 0
    while ($i -lt $Lines.Count) {
        $ln = [string]$Lines[$i]
        if (Test-IsHeaderLine $ln) { $curSec = Get-SectionName $ln }
        $hit = $false
        if ($curSec -eq $SecName) {
            foreach ($k in $Keys) {
                if (Test-KeyLineInSection $ln $k) {
                    if ($MustContain -eq '' -or $ln.Contains($MustContain)) { $hit = $true; break }
                }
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

function Test-HasKeyInSection($Lines, [string]$SecName, [string]$Key) {
    $curSec = ''
    foreach ($lnObj in $Lines) {
        $ln = [string]$lnObj
        if (Test-IsHeaderLine $ln) { $curSec = Get-SectionName $ln }
        elseif ($curSec -eq $SecName -and (Test-KeyLineInSection $ln $Key)) { return $true }
    }
    return $false
}

function Find-AnyPython311 {
    $ErrorActionPreference = 'Continue'
    foreach ($name in @('python.exe', 'python', 'python3.exe', 'python3')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($null -eq $cmd -or -not $cmd.Source) { continue }
        & $cmd.Source -B -c "import sys, tomllib; assert sys.version_info >= (3,11)" 2>$null
        if ($LASTEXITCODE -eq 0) { return $cmd.Source }
    }
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($null -ne $py) {
        $out = & $py.Source -3 -c "import sys, tomllib; assert sys.version_info >= (3,11); print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { return ([string]$out).Trim() }
    }
    return ''
}

function Assert-TomlValid([string]$FilePath, [string]$Py) {
    if ($Py -ne '') {
        $ErrorActionPreference = 'Continue'
        & $Py -B -c "import sys, tomllib; tomllib.load(open(sys.argv[1], 'rb'))" $FilePath 2>$null
        $rc = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($rc -ne 0) { throw "TOML validation failed for $FilePath. Existing config.toml was not overwritten." }
    }
}

function Assert-SafeTargetDir([string]$Path, [string]$Label) {
    $full = [System.IO.Path]::GetFullPath($Path)
    $root = [System.IO.Path]::GetPathRoot($full)
    if ($full.TrimEnd('\') -eq $root.TrimEnd('\')) { throw "Refusing filesystem root for $Label`: $full" }
    foreach ($bad in @($env:USERPROFILE, $env:LOCALAPPDATA, $env:APPDATA, $env:WINDIR, $env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if ($bad) {
            if ($full.TrimEnd('\') -ieq ([System.IO.Path]::GetFullPath($bad)).TrimEnd('\')) {
                throw "Refusing system/profile root directory for $Label`: $full"
            }
        }
    }
    return $full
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

if ($InstallRoot -eq '') { $InstallRoot = Join-Path $env:LOCALAPPDATA 'CodexTurnGuard' }
if ($CodexHome -eq '') {
    if ($UseSharedCodexHome) {
        $CodexHome = Join-Path $env:USERPROFILE '.codex'
    } else {
        $CodexHome = Join-Path $env:USERPROFILE '.codex-turnguard'
    }
}
$CodexHome = Assert-SafeTargetDir $CodexHome 'CodexHome'
$InstallRoot = Assert-SafeTargetDir $InstallRoot 'InstallRoot'
if ($InstallRoot -ieq $CodexHome) { throw "InstallRoot and CodexHome must be different directories." }

$pkgDst = Join-Path $InstallRoot 'package'
$binDir = Join-Path $InstallRoot 'bin'
$pyForToml = Find-AnyPython311

# 1) Refuse to delete runtime if processes are running from it (never kill processes)
if (-not $KeepRuntime) {
    $hits = Get-RunningFromDir $pkgDst
    if ($hits.Count -gt 0) {
        throw "Codex is currently running from $pkgDst. Close those Codex windows first, then re-run uninstall.ps1: $($hits -join ', ')"
    }
}

# 2) Clean config.toml (with timestamped backup and TOML validation)
$cfgPath = Join-Path $CodexHome 'config.toml'
$cfgBackup = ''
if (Test-Path -LiteralPath $cfgPath) {
    $stamp = [DateTime]::Now.ToString('yyyyMMddHHmmss')
    $cfgBackup = Join-Path $CodexHome ("config.toml.bak-uninstall-" + $stamp)
    Copy-Item -LiteralPath $cfgPath -Destination $cfgBackup -Force

    if ($RestoreConfigBackup -ne '') {
        $rb = [System.IO.Path]::GetFullPath($RestoreConfigBackup)
        if (-not (Test-Path -LiteralPath $rb)) { throw "RestoreConfigBackup not found: $rb" }
        Assert-TomlValid $rb $pyForToml
        $tmpCfg = Join-Path $CodexHome ("config.toml.restore-" + $PID + ".toml")
        Copy-Item -LiteralPath $rb -Destination $tmpCfg -Force
        Move-Item -LiteralPath $tmpCfg -Destination $cfgPath -Force
        Write-Host "Restored config.toml from backup: $rb"
    } else {
        $raw = ([System.IO.File]::ReadAllText($cfgPath)) -replace "`r`n", "`n"
        $raw = $raw.TrimEnd("`n")
        $lines = New-Object System.Collections.Generic.List[string]
        if ($raw -ne '') { foreach ($l in ($raw -split "`n")) { $lines.Add([string]$l) } }

        $cur = Remove-TurnGuardSections $lines
        $cur = Remove-KeysInSection $cur 'tui' @('status_line_provider') 'turn-guard'
        if (-not (Test-HasKeyInSection $cur 'tui' 'status_line_provider')) {
            $cur = Remove-KeysInSection $cur 'features' @('tui_extensions_statusline')
        }
        if (-not $KeepCompaction) {
            $cur = Remove-KeysInSection $cur '' @('model_reply_compact_precompute_threshold', 'model_reply_compact_threshold')
            $cur = Remove-KeysInSection $cur 'features' @('async_compaction')
        }
        $outText = ($cur -join "`n").TrimEnd("`n")
        if ($outText -ne '') { $outText += "`n" }
        $tmpCfg = Join-Path $CodexHome ("config.toml.uninstall-" + $PID + ".toml")
        Write-Utf8NoBom $tmpCfg $outText
        Assert-TomlValid $tmpCfg $pyForToml
        Move-Item -LiteralPath $tmpCfg -Destination $cfgPath -Force
        Write-Host "Cleaned managed keys from config.toml (backup: $cfgBackup)"
    }
} else {
    Write-Host "No config.toml found at $cfgPath (nothing to clean in config)."
}

# 3) Remove Turn Guard directory (only if it has the plugin marker we installed)
$tgRoot = Join-Path $CodexHome 'turn-guard'
$tgMarker = Join-Path $tgRoot 'plugins\turn-guard\mcp\statusline_server.py'
if ((-not $KeepTurnGuardDir) -and (Test-Path -LiteralPath $tgMarker)) {
    Remove-Item -LiteralPath $tgRoot -Recurse -Force
    Write-Host "Removed Turn Guard directory: $tgRoot"
}

# 4) Remove UI locale/theme files written by installer (only exact values we write)
if (-not $KeepUiFiles) {
    $expectedFiles = @{
        'ui-language' = 'zh-CN'
        'ui-theme' = 'rainbow_color'
        'ui-statusline-preset' = 'rainbow_color'
    }
    foreach ($name in $expectedFiles.Keys) {
        $fp = Join-Path $CodexHome $name
        if (Test-Path -LiteralPath $fp) {
            $v = ([System.IO.File]::ReadAllText($fp)).Trim()
            if ($v -eq $expectedFiles[$name]) {
                Remove-Item -LiteralPath $fp -Force
            }
        }
    }
    $langDir = Join-Path $CodexHome 'ccu\languages\zh-CN'
    $themeDir = Join-Path $CodexHome 'ccu\themes\rainbow_color'
    if (Test-Path -LiteralPath (Join-Path $langDir 'messages.ftl')) { Remove-Item -LiteralPath $langDir -Recurse -Force }
    if (Test-Path -LiteralPath (Join-Path $themeDir 'theme.json')) { Remove-Item -LiteralPath $themeDir -Recurse -Force }
    foreach ($parent in @((Join-Path $CodexHome 'ccu\languages'), (Join-Path $CodexHome 'ccu\themes'), (Join-Path $CodexHome 'ccu'))) {
        if (Test-Path -LiteralPath $parent) {
            if (@(Get-ChildItem -LiteralPath $parent -Force).Count -eq 0) {
                Remove-Item -LiteralPath $parent -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

# 5) Remove runtime package and launchers
if (-not $KeepRuntime) {
    if (Test-Path -LiteralPath $pkgDst) { Remove-Item -LiteralPath $pkgDst -Recurse -Force }
    if (Test-Path -LiteralPath $binDir) { Remove-Item -LiteralPath $binDir -Recurse -Force }
    if (Test-Path -LiteralPath $InstallRoot) {
        if (@(Get-ChildItem -LiteralPath $InstallRoot -Force).Count -eq 0) {
            Remove-Item -LiteralPath $InstallRoot -Force -ErrorAction SilentlyContinue
        }
    }
}

if ($RemoveUserPathEntry) {
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ($userPath) {
        $kept = @($userPath -split ';' | Where-Object { $_ -ne '' -and ($_.TrimEnd('\') -ine $binDir.TrimEnd('\')) })
        [Environment]::SetEnvironmentVariable('Path', ($kept -join ';'), 'User')
        Write-Host "Removed $binDir from User PATH."
    }
}

Write-Host ""
Write-Host "UNINSTALL_OK"
Write-Host "CODEX_HOME=$CodexHome"
Write-Host "INSTALL_ROOT=$InstallRoot"
Write-Host "CONFIG_BACKUP=$cfgBackup"
Write-Host "Kept intact: auth.json, sessions/history, other MCP servers, and all unmanaged config keys."
Write-Host "Note: the official 'codex' command (npm) was never replaced by this installer."
