#requires -Version 5.1
# 装 SSHFleet（Windows）：全新安装与节点升级共用这一个脚本。
# 解压后：powershell -ExecutionPolicy Bypass -File .\setup-自动化安装脚本.ps1 [工作目录]
# 回滚：  powershell -ExecutionPolicy Bypass -File .\setup-自动化安装脚本.ps1 --rollback <记录文件>
#
# 发布包里这份脚本由 tools/release/release.py 按选项表填好占位符再放进包。

try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }

$ErrorActionPreference = 'Stop'

$script:APP = 'SSHFleet'
$script:EXE = 'SSHFleet.exe'
$script:SCRIPT_PATH = $MyInvocation.MyCommand.Path
$script:PKG_DIR = [IO.Path]::GetFullPath((Split-Path -Parent $script:SCRIPT_PATH)).TrimEnd([char[]]@('\', '/'))
$script:SYSROOT = [string]$env:SSHFLEET_SETUP_SYSROOT
$script:USER_NAME = [Environment]::UserName

if ($script:SYSROOT) {
    $sr = [IO.Path]::GetFullPath($script:SYSROOT)
    $script:LOCAL_APPDATA = Join-Path $sr 'LocalAppData'
    $script:PROGRAM_FILES = Join-Path $sr 'ProgramFiles'
    $script:USER_PROFILE = Join-Path $sr 'UserProfile'
    $script:PROFILE_51 = Join-Path $sr 'profiles\WindowsPowerShell\Microsoft.PowerShell_profile.ps1'
    $script:PROFILE_7 = Join-Path $sr 'profiles\PowerShell\Microsoft.PowerShell_profile.ps1'
    $script:USER_PATH_FILE = Join-Path $sr 'env\user-path.txt'
    $script:MACHINE_PATH_FILE = Join-Path $sr 'env\machine-path.txt'
} else {
    $script:LOCAL_APPDATA = [Environment]::GetFolderPath('LocalApplicationData')
    if (-not $script:LOCAL_APPDATA) { $script:LOCAL_APPDATA = $env:LOCALAPPDATA }
    $script:PROGRAM_FILES = [Environment]::GetFolderPath('ProgramFiles')
    if (-not $script:PROGRAM_FILES) { $script:PROGRAM_FILES = $env:ProgramFiles }
    $script:USER_PROFILE = $env:USERPROFILE
    $script:PROFILE_51 = Join-Path $script:USER_PROFILE 'Documents\WindowsPowerShell\Microsoft.PowerShell_profile.ps1'
    $script:PROFILE_7 = Join-Path $script:USER_PROFILE 'Documents\PowerShell\Microsoft.PowerShell_profile.ps1'
    $script:USER_PATH_FILE = ''
    $script:MACHINE_PATH_FILE = ''
}

$script:KEYWORDS = @('keywords_dangerous.conf', 'keywords_error.conf', 'keywords_passwd.conf')
$script:CONFIG_FILES = @('SSHFleet.conf', 'keywords_dangerous.conf', 'keywords_error.conf', 'keywords_passwd.conf')
$script:COMP_FILE_NAME = 'SSHFleet.completion.ps1'
$script:COMP_MARKER = '# SSHFleet：加载命令补全'
$script:RB_STEPS = @('BIN', 'OTHER_OLD', 'DOCS', 'COMP', 'PROFILES', 'PATH', 'CONFIG', 'BASELINE', 'CREATED_DIRS')

$script:WORK_TMP = ''
$script:RECORD_FILE = ''
$script:REC_ORDER = New-Object System.Collections.ArrayList
$script:REC = @{}
$script:CREATED_DIRS = New-Object System.Collections.ArrayList
$script:IN_ROLLBACK = $false
$script:S = @{}
$script:ASK_ANSWER = ''

function Say([string]$s) { [Console]::Out.WriteLine($s) }
function SayErr([string]$s) { [Console]::Error.WriteLine($s) }
function Die([string]$s) { SayErr $s; exit 1 }

function Show-Usage {
    SayErr '用法：'
    SayErr '  .\setup-自动化安装脚本.ps1 [工作目录]               全新安装或升级；不给工作目录时会提问'
    SayErr '  .\setup-自动化安装脚本.ps1 --rollback <记录文件>    按记录回滚一次安装或更新'
}

function Cancel-Exit {
    if ($script:IN_ROLLBACK) { Say '已取消回滚，未做任何改动。' }
    else { Say '已取消，未做任何改动。' }
    exit 0
}

function Ask-Yn([string]$prompt, [string]$def) {
    while ($true) {
        [Console]::Out.Write($prompt + ' ')
        $line = [Console]::In.ReadLine()
        if ($null -eq $line) { [Console]::Out.WriteLine(''); Cancel-Exit }
        $ans = $line.Trim()
        if ($ans -eq '') { return ($def -eq 'y') }
        $low = $ans.ToLowerInvariant()
        if ($low -eq 'y' -or $low -eq 'yes' -or $ans -eq '是') { return $true }
        if ($low -eq 'n' -or $low -eq 'no' -or $ans -eq '否') { return $false }
        Say '请输入 y 或 n。'
    }
}

function Ask-Line([string]$prompt) {
    [Console]::Out.Write($prompt)
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { [Console]::Out.WriteLine(''); Cancel-Exit }
    $script:ASK_ANSWER = $line.Trim()
}

# ── 路径、权限 ─────────────────────────────────────────────

function Test-AbsPath([string]$p) {
    if ([string]::IsNullOrEmpty($p)) { return $false }
    if ($p -match '^[A-Za-z]:[\\/]') { return $true }
    if ($p -match '^\\\\[^\\/]+[\\/][^\\/]+') { return $true }
    return $false
}

function Get-NormPath([string]$p) {
    $full = [IO.Path]::GetFullPath($p)
    if ($full.Length -gt 3) { $full = $full.TrimEnd([char[]]@('\', '/')) }
    return $full
}

function Test-PathEq([string]$a, [string]$b) {
    return ((Get-NormPath $a).ToLowerInvariant() -eq (Get-NormPath $b).ToLowerInvariant())
}

function Get-NearestExistingDir([string]$p) {
    while ($p -and -not (Test-Path -LiteralPath $p -PathType Container)) {
        $parent = [IO.Path]::GetDirectoryName($p)
        if ([string]::IsNullOrEmpty($parent) -or $parent -eq $p) { return '' }
        $p = $parent
    }
    if ($p -and (Test-Path -LiteralPath $p -PathType Container)) { return $p }
    return ''
}

function Test-DirWritable([string]$d) {
    if (-not (Test-Path -LiteralPath $d -PathType Container)) { return $false }
    $probe = Join-Path $d ('.sshfleet-wtest-' + [guid]::NewGuid().ToString('N'))
    try {
        $fs = [IO.File]::Open($probe, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        $fs.Close()
        [IO.File]::Delete($probe)
        return $true
    } catch { return $false }
}

function Test-DirOrAncestorWritable([string]$d) {
    if (Test-Path -LiteralPath $d -PathType Container) { return (Test-DirWritable $d) }
    $a = Get-NearestExistingDir $d
    if ([string]::IsNullOrEmpty($a)) { return $false }
    return (Test-DirWritable $a)
}

function Test-FileWritable([string]$f) {
    if (-not (Test-Path -LiteralPath $f -PathType Leaf)) { return $false }
    try {
        $fs = [IO.File]::Open($f, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::ReadWrite)
        $fs.Close()
        return $true
    } catch { return $false }
}

function Perm-Die([string]$d) {
    Die "当前账号（$($script:USER_NAME)）对 $d 没有写权限：请以管理员身份重新打开 PowerShell，或换一个有权限的目录。"
}

function Test-Admin {
    if ($script:SYSROOT) { return ([string]$env:SSHFLEET_SETUP_TEST_ADMIN -eq '1') }
    try {
        $id = [Security.Principal.WindowsIdentity]::GetCurrent()
        $pr = New-Object System.Security.Principal.WindowsPrincipal($id)
        return $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch { return $false }
}

function New-Dir([string]$d) {
    try {
        if (-not (Test-Path -LiteralPath $d -PathType Container)) { [void][IO.Directory]::CreateDirectory($d) }
        return $true
    } catch { return $false }
}

function Ensure-Dir([string]$d) {
    if (Test-Path -LiteralPath $d -PathType Container) { return $true }
    $missing = New-Object System.Collections.ArrayList
    $p = $d
    while ($p -and -not (Test-Path -LiteralPath $p -PathType Container)) {
        [void]$missing.Add($p)
        $parent = [IO.Path]::GetDirectoryName($p)
        if ([string]::IsNullOrEmpty($parent) -or $parent -eq $p) { break }
        $p = $parent
    }
    try { [void][IO.Directory]::CreateDirectory($d) } catch { return $false }
    for ($i = $missing.Count - 1; $i -ge 0; $i--) { [void]$script:CREATED_DIRS.Add($missing[$i]) }
    return $true
}

function Put-File([string]$src, [string]$dst) {
    $dir = [IO.Path]::GetDirectoryName($dst)
    if ($dir -and -not (Test-Path -LiteralPath $dir -PathType Container)) {
        try { [void][IO.Directory]::CreateDirectory($dir) } catch { return $false }
    }
    $tmp = Join-Path $dir ('.' + [IO.Path]::GetFileName($dst) + '.sshfleet-tmp-' + $PID + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    try {
        Copy-Item -LiteralPath $src -Destination $tmp -Force -ErrorAction Stop
        if (Test-Path -LiteralPath $dst -PathType Leaf) {
            try {
                [IO.File]::Replace($tmp, $dst, $null)
            } catch {
                Copy-Item -LiteralPath $tmp -Destination $dst -Force -ErrorAction Stop
                Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
            }
        } else {
            [IO.File]::Move($tmp, $dst)
        }
        return $true
    } catch {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
        return $false
    }
}

function Copy-Backup([string]$src, [string]$dst) {
    try {
        $d = [IO.Path]::GetDirectoryName($dst)
        if ($d -and -not (Test-Path -LiteralPath $d -PathType Container)) { [void][IO.Directory]::CreateDirectory($d) }
        Copy-Item -LiteralPath $src -Destination $dst -Force -ErrorAction Stop
        return $true
    } catch { return $false }
}

function Test-FilesBytesEqual([string]$a, [string]$b) {
    try {
        $ba = [IO.File]::ReadAllBytes($a)
        $bb = [IO.File]::ReadAllBytes($b)
        if ($ba.Length -ne $bb.Length) { return $false }
        for ($i = 0; $i -lt $ba.Length; $i++) { if ($ba[$i] -ne $bb[$i]) { return $false } }
        return $true
    } catch { return $false }
}

function Get-DiffCounts([string]$oldFile, [string]$newFile) {
    $a = 0; $b = 0
    try {
        $oldLines = @([IO.File]::ReadAllLines($oldFile, [Text.Encoding]::UTF8))
        $newLines = @([IO.File]::ReadAllLines($newFile, [Text.Encoding]::UTF8))
        $diff = @(Compare-Object -ReferenceObject $oldLines -DifferenceObject $newLines -SyncWindow 1)
        foreach ($d in $diff) {
            if ([string]$d.SideIndicator -eq '=>') { $a++ }
            elseif ([string]$d.SideIndicator -eq '<=') { $b++ }
        }
    } catch { }
    return @{ Added = $a; Deleted = $b }
}

function Get-LineCount([string]$f) {
    try {
        $t = [IO.File]::ReadAllText($f, [Text.Encoding]::UTF8)
        if ($t.Length -eq 0) { return 0 }
        $n = ([regex]::Matches($t, "`n")).Count
        if (-not $t.EndsWith("`n")) { $n++ }
        return $n
    } catch { return 0 }
}

# ── 记录文件 ────────────────────────────────────────────────

function Reset-Record {
    $script:REC_ORDER = New-Object System.Collections.ArrayList
    $script:REC = @{}
}

function Load-Record([string]$file) {
    Reset-Record
    $lines = @([IO.File]::ReadAllLines($file, [Text.Encoding]::UTF8))
    foreach ($line in $lines) {
        if ($line -eq '' -or $line.StartsWith('#')) { continue }
        $idx = $line.IndexOf('=')
        if ($idx -lt 1) { continue }
        $k = $line.Substring(0, $idx)
        $v = $line.Substring($idx + 1)
        $script:REC[$k] = $v
        [void]$script:REC_ORDER.Add($k)
    }
}

function Save-Record {
    if (-not $script:RECORD_FILE) { return $true }
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append("# SSHFleet 安装更新记录；--rollback 按它以第一个等号分 KEY=VALUE 读取`n")
    foreach ($k in $script:REC_ORDER) {
        [void]$sb.Append($k + '=' + [string]$script:REC[$k] + "`n")
    }
    try {
        [IO.File]::WriteAllText($script:RECORD_FILE, $sb.ToString(), (New-Object System.Text.UTF8Encoding($false)))
        return $true
    } catch { return $false }
}

function Set-Record([string]$k, [string]$v) {
    if (-not $script:REC.ContainsKey($k)) { [void]$script:REC_ORDER.Add($k) }
    $script:REC[$k] = [string]$v
    return (Save-Record)
}

function Get-Rec([string]$k) {
    if ($script:REC.ContainsKey($k)) { return [string]$script:REC[$k] }
    return ''
}

function Flush-CreatedDirs {
    if (-not (Set-Record 'CREATED_DIRS_COUNT' ([string]$script:CREATED_DIRS.Count))) { return $false }
    for ($i = 0; $i -lt $script:CREATED_DIRS.Count; $i++) {
        if (-not (Set-Record "CREATED_DIR_$($i + 1)" ([string]$script:CREATED_DIRS[$i]))) { return $false }
    }
    return $true
}

# ── PATH 与 PowerShell profile ──────────────────────────────

function Send-EnvChange {
    if ($script:SYSROOT) { return }
    try {
        if (-not ('SSHFleetWin32.Native' -as [type])) {
            Add-Type -Namespace SSHFleetWin32 -Name Native -MemberDefinition '[DllImport("user32.dll", CharSet=CharSet.Unicode, SetLastError=true)] public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);'
        }
        $r = [UIntPtr]::Zero
        [void][SSHFleetWin32.Native]::SendMessageTimeout([IntPtr]0xffff, 0x001A, [UIntPtr]::Zero, 'Environment', 2, 5000, [ref]$r)
    } catch { }
}

function Get-RegKey([string]$scope, [bool]$writable) {
    if ($scope -eq 'user') {
        return [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $writable)
    }
    return [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey('SYSTEM\CurrentControlSet\Control\Session Manager\Environment', $writable)
}

function Get-PathKind([string]$scope) {
    try {
        $key = Get-RegKey $scope $false
        if ($null -eq $key) { return [Microsoft.Win32.RegistryValueKind]::ExpandString }
        try { return $key.GetValueKind('Path') } finally { $key.Close() }
    } catch { return [Microsoft.Win32.RegistryValueKind]::ExpandString }
}

function Read-PathRaw([string]$scope) {
    if ($scope -eq 'none') { return '' }
    if ($script:SYSROOT) {
        $f = $script:USER_PATH_FILE
        if ($scope -eq 'machine') { $f = $script:MACHINE_PATH_FILE }
        if (-not (Test-Path -LiteralPath $f -PathType Leaf)) { return '' }
        try { return ([IO.File]::ReadAllText($f, [Text.Encoding]::UTF8)).TrimEnd([char[]]@("`r", "`n")) } catch { return '' }
    }
    try {
        $key = Get-RegKey $scope $false
        if ($null -eq $key) { return '' }
        try { $v = $key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames) } finally { $key.Close() }
        if ($null -eq $v) { return '' }
        return [string]$v
    } catch { return '' }
}

function Write-PathRaw([string]$scope, [string]$val) {
    if ($script:SYSROOT) {
        $f = $script:USER_PATH_FILE
        if ($scope -eq 'machine') { $f = $script:MACHINE_PATH_FILE }
        $dir = [IO.Path]::GetDirectoryName($f)
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { [void][IO.Directory]::CreateDirectory($dir) }
        [IO.File]::WriteAllText($f, $val, (New-Object System.Text.UTF8Encoding($false)))
        return $true
    }
    try {
        $kind = Get-PathKind $scope
        $key = Get-RegKey $scope $true
        if ($null -eq $key) { return $false }
        try { $key.SetValue('Path', $val, $kind) } finally { $key.Close() }
        Send-EnvChange
        return $true
    } catch { return $false }
}

function Test-PathTargetWritable([string]$scope) {
    if ($scope -eq 'none') { return $true }
    if ($scope -eq 'machine' -and -not (Test-Admin)) { return $false }
    if ($script:SYSROOT) {
        $f = $script:USER_PATH_FILE
        if ($scope -eq 'machine') { $f = $script:MACHINE_PATH_FILE }
        if (Test-Path -LiteralPath $f -PathType Leaf) { return (Test-FileWritable $f) }
        return (Test-DirOrAncestorWritable ([IO.Path]::GetDirectoryName($f)))
    }
    try {
        $key = Get-RegKey $scope $true
        if ($null -eq $key) { return $false }
        $key.Close()
        return $true
    } catch { return $false }
}

function Test-PathSegEquals([string]$seg, [string]$entry, [string]$dir) {
    $s = $seg.Trim()
    if ($s -eq '') { return $false }
    if ($s.Length -gt 3) { $s = $s.TrimEnd([char[]]@('\', '/')) }
    $e = $entry.Trim()
    if ($e.Length -gt 3) { $e = $e.TrimEnd([char[]]@('\', '/')) }
    $d = $dir.Trim()
    if ($d.Length -gt 3) { $d = $d.TrimEnd([char[]]@('\', '/')) }
    if ($s -eq $e) { return $true }
    if ($s -eq $d) { return $true }
    $expS = $s
    $expE = $e
    try { $expS = [Environment]::ExpandEnvironmentVariables($s) } catch { }
    try { $expE = [Environment]::ExpandEnvironmentVariables($e) } catch { }
    if ($expS.Length -gt 3) { $expS = $expS.TrimEnd([char[]]@('\', '/')) }
    if ($expE.Length -gt 3) { $expE = $expE.TrimEnd([char[]]@('\', '/')) }
    if ($expS -eq $expE) { return $true }
    if ($expS -eq $d) { return $true }
    return $false
}

function Test-PathHasEntry([string]$raw, [string]$entry, [string]$dir) {
    if ($raw -eq '') { return $false }
    foreach ($seg in ($raw -split ';')) {
        if (Test-PathSegEquals $seg $entry $dir) { return $true }
    }
    return $false
}

function Add-PathEntry([string]$scope, [string]$entry) {
    $raw = Read-PathRaw $scope
    if ($raw.Length -gt 0 -and -not $raw.EndsWith(';')) { $new = $raw + ';' + $entry }
    else { $new = $raw + $entry }
    return (Write-PathRaw $scope $new)
}

function Remove-PathEntry([string]$scope, [string]$entry, [string]$dir) {
    $raw = Read-PathRaw $scope
    if ($raw -eq '') { return $true }
    $keep = New-Object System.Collections.ArrayList
    foreach ($seg in ($raw -split ';')) {
        if (-not (Test-PathSegEquals $seg $entry $dir)) { [void]$keep.Add($seg) }
    }
    $new = ($keep.ToArray()) -join ';'
    if ($new -eq $raw) { return $true }
    return (Write-PathRaw $scope $new)
}

function Test-InProcessPath([string]$dir) {
    $raw = [string]$env:Path
    if (-not $raw) { return $false }
    foreach ($seg in ($raw -split ';')) {
        if ($seg.Trim() -eq '') { continue }
        try {
            if (Test-PathSegEquals $seg $dir $dir) { return $true }
        } catch { }
    }
    return $false
}

function Get-Profiles {
    $list = New-Object System.Collections.ArrayList
    [void]$list.Add(@{ Key = '51'; Path = $script:PROFILE_51 })
    if (Get-Command pwsh -ErrorAction SilentlyContinue) {
        [void]$list.Add(@{ Key = '7'; Path = $script:PROFILE_7 })
    }
    return ,$list
}

function Test-ProfileLinked([string]$p, [string]$compPath) {
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { return $false }
    try {
        $lines = @([IO.File]::ReadAllLines($p))
        $dot = '. "' + $compPath + '"'
        for ($i = 0; $i -lt $lines.Length; $i++) {
            if ($lines[$i].Trim() -eq $script:COMP_MARKER) {
                if (($i + 1) -lt $lines.Length -and $lines[$i + 1].Trim() -eq $dot) { return $true }
            }
        }
        return $false
    } catch { return $false }
}

function Add-ProfileLink([string]$p, [string]$compPath) {
    $nl = "`r`n"
    $marker = $script:COMP_MARKER
    $dot = '. "' + $compPath + '"'
    try {
        if (Test-Path -LiteralPath $p -PathType Leaf) {
            $existing = [IO.File]::ReadAllText($p)
            $prefix = ''
            if ($existing.Length -gt 0 -and -not $existing.EndsWith("`n")) { $prefix = $nl }
            $text = $prefix + $marker + $nl + $dot + $nl
            [IO.File]::AppendAllText($p, $text, (New-Object System.Text.UTF8Encoding($false)))
        } else {
            $dir = [IO.Path]::GetDirectoryName($p)
            if ($dir -and -not (Test-Path -LiteralPath $dir -PathType Container)) {
                if (-not (Ensure-Dir $dir)) { return $false }
            }
            $text = $marker + $nl + $dot + $nl
            [IO.File]::WriteAllText($p, $text, (New-Object System.Text.UTF8Encoding($true)))
        }
        return $true
    } catch { return $false }
}

# ── 命令补全内容（占位符由 release.py 替换） ───────────────

function Get-CompletionContent {
@'
# SSHFleet 的命令补全，由安装脚本生成。
# 互斥关系与 internal/gate/run.go 的 argumentRefusal 对应：那边改了，这里一起改。

$global:_sshfleetLongFlat = @( @ALIAS_MAP@ )
$global:_sshfleetOptions = '@OPTIONS@' -split ' '
$global:_sshfleetModes = '@MODES@' -split ' '
$global:_sshfleetBatch = '@BATCH@' -split ' '
$global:_sshfleetKeytools = '@KEYTOOLS@' -split ' '

function global:_sshfleetLongOf([string]$a) {
    for ($i = 0; $i + 1 -lt $global:_sshfleetLongFlat.Count; $i += 2) {
        if ($global:_sshfleetLongFlat[$i] -ceq $a) { return $global:_sshfleetLongFlat[$i + 1] }
    }
    return $a
}

function global:_sshfleetClash([string]$a, [string]$b) {
    $g = _sshfleetLongOf $a
    $c = _sshfleetLongOf $b
    if ($g -ceq $c) { return $true }

    if ((@($global:_sshfleetModes) -ccontains $g) -and (@($global:_sshfleetModes) -ccontains $c)) { return $true }

    if ((@($global:_sshfleetKeytools) -ccontains $g) -and ((@($global:_sshfleetKeytools) -ccontains $c) -or (@($global:_sshfleetBatch) -ccontains $c))) { return $true }
    if ((@($global:_sshfleetKeytools) -ccontains $c) -and (@($global:_sshfleetBatch) -ccontains $g)) { return $true }

    if ($g -ceq '--change-password') {
        if (@('--answer', '--path', '--key', '--no-shell', '--sudo', '--no-sudo', '--su') -ccontains $c) { return $true }
    } elseif ($g -ceq '--no-shell') {
        if (@('--script', '--upload', '--download', '--change-password') -ccontains $c) { return $true }
    } elseif ($g -ceq '--script') {
        if (@('--path', '--no-shell', '--answer') -ccontains $c) { return $true }
    } elseif ($g -ceq '--upload' -or $g -ceq '--download') {
        if (@('--no-shell', '--answer') -ccontains $c) { return $true }
    } elseif ($g -ceq '--answer') {
        if (@('--upload', '--download', '--no-shell', '--change-password') -ccontains $c) { return $true }
    } elseif ($g -ceq '--command') {
        if (@('--path') -ccontains $c) { return $true }
    } elseif ($g -ceq '--path') {
        if (@('--command', '--script', '--change-password') -ccontains $c) { return $true }
    } elseif ($g -ceq '--key') {
        if ($c -ceq '--change-password') { return $true }
    } elseif ($g -ceq '--sudo') {
        if (@('--no-sudo', '--change-password') -ccontains $c) { return $true }
    } elseif ($g -ceq '--no-sudo') {
        if (@('--sudo', '--change-password') -ccontains $c) { return $true }
    } elseif ($g -ceq '--su') {
        if ($c -ceq '--change-password') { return $true }
    }
    return $false
}

function global:_sshfleetComplete([string]$wordToComplete, $commandAst, [int]$cursorPosition) {
    $results = New-Object System.Collections.ArrayList
    $before = ''
    $hadSpace = $false
    if ($null -ne $commandAst -and $null -ne $commandAst.Extent) {
        $start = $commandAst.Extent.StartOffset
        $end = $commandAst.Extent.EndOffset
        $text = $commandAst.Extent.Text
        if ($cursorPosition -gt $end) {
            $before = $text
            $hadSpace = $true
        } else {
            $len = $cursorPosition - $start
            if ($len -lt 0) { $len = 0 }
            if ($len -gt $text.Length) { $len = $text.Length }
            $before = $text.Substring(0, $len)
            $hadSpace = ($before.Length -eq 0) -or ($before -match '\s$')
        }
    } else {
        $hadSpace = $true
    }
    $trimmed = $before.TrimEnd()
    $parts = @()
    if ($trimmed.Length -gt 0) { $parts = @($trimmed -split '\s+') }

    $argsDone = New-Object System.Collections.ArrayList
    $cur = ''
    if ($parts.Count -gt 1) {
        if ($hadSpace) {
            for ($i = 1; $i -lt $parts.Count; $i++) { [void]$argsDone.Add($parts[$i]) }
        } else {
            $lastIdx = $parts.Count - 1
            for ($i = 1; $i -lt $lastIdx; $i++) { [void]$argsDone.Add($parts[$i]) }
            $cur = $parts[$lastIdx]
        }
    } elseif ($parts.Count -eq 1 -and -not $hadSpace) {
        return $results
    }
    if ($argsDone.Count -eq 0 -and $cur -eq '') { return $results }

    $prev = ''
    if ($argsDone.Count -gt 0) { $prev = $argsDone[$argsDone.Count - 1] }

    $fileParams = @('-s', '--script', '-u', '--upload', '-f', '--csv-file', '--convert-secret', '-a', '--answer')
    $freeParams = @('-c', '--command', '-d', '--download', '-p', '--path', '-r', '--remark', '-t', '--timeout', '-T', '--connect-timeout', '-n', '--number')

    if ($fileParams -ccontains $prev) {
        $pat = $cur.Trim('"').Trim("'")
        try {
            $items = @(Get-ChildItem -Path ($pat + '*') -ErrorAction SilentlyContinue)
            foreach ($it in $items) {
                $full = $it.FullName
                $disp = $it.Name
                [void]$results.Add([System.Management.Automation.CompletionResult]::new($full, $disp, 'ProviderItem', $full))
            }
        } catch { }
        return $results
    }
    if ($freeParams -ccontains $prev) { return $results }

    $given = New-Object System.Collections.ArrayList
    foreach ($w in $argsDone) {
        if ($w.StartsWith('-')) { [void]$given.Add($w) }
    }
    foreach ($o in $global:_sshfleetOptions) {
        $bad = $false
        foreach ($w in $given) {
            if (_sshfleetClash $w $o) { $bad = $true; break }
        }
        if ($bad) { continue }
        if ($cur -eq '' -or $o.StartsWith($cur, [StringComparison]::OrdinalIgnoreCase)) {
            [void]$results.Add([System.Management.Automation.CompletionResult]::new($o, $o, 'ParameterName', $o))
        }
    }
    return $results
}

Register-ArgumentCompleter -Native -CommandName SSHFleet,SSHFleet.exe -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    _sshfleetComplete $wordToComplete $commandAst $cursorPosition
}

# Windows PowerShell 5.1 的 TabExpansion2 遇到以单横线开头的词（如 SSHFleet -）不会调用原生补全器；
# PowerShell 7 在原补全器没有候选时会回落到列文件。两边都在 TabExpansion2 外包一层：
# 只接管命令行以 SSHFleet 开头的补全，其余原样交给原函数。
if (-not ('SSHFleetCompletionFactory' -as [type])) {
    $csLines = @(
        'using System.Collections.Generic;',
        'using System.Collections.ObjectModel;',
        'using System.Management.Automation;',
        'using System.Reflection;',
        '',
        'public static class SSHFleetCompletionFactory',
        '{',
        '    public static CommandCompletion Make(object matches, int replacementIndex, int replacementLength)',
        '    {',
        '        var col = new Collection<CompletionResult>();',
        '        var list = matches as System.Collections.IEnumerable;',
        '        if (list != null)',
        '        {',
        '            foreach (var item in list)',
        '            {',
        '                var m = item as CompletionResult;',
        '                if (m != null)',
        '                {',
        '                    col.Add(m);',
        '                }',
        '            }',
        '        }',
        '        var ctors = typeof(CommandCompletion).GetConstructors(BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);',
        '        return (CommandCompletion)ctors[0].Invoke(new object[] { col, -1, replacementIndex, replacementLength });',
        '    }',
        '}'
    )
    Add-Type -TypeDefinition ($csLines -join "`n")
}

function global:_sshfleetTryTab([string]$inputScript, [int]$cursorColumn) {
    if ($null -eq $inputScript) { return $null }
    $limit = $cursorColumn
    if ($limit -lt 0) { $limit = 0 }
    if ($limit -gt $inputScript.Length) { $limit = $inputScript.Length }
    $before = $inputScript.Substring(0, $limit)
    $trimStart = $before.TrimStart()
    if ($trimStart -notmatch '^(?i:SSHFleet(?:\.exe)?)(\s|$)') { return $null }
    $curWord = ''
    if (-not ($before.EndsWith(' ') -or $before.EndsWith("`t") -or $before.EndsWith("`n"))) {
        $m = [regex]::Match($before, '(\S*)$')
        if ($m.Success) { $curWord = $m.Groups[1].Value }
    }
    $tokens = $null
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($before, [ref]$tokens, [ref]$errors)
    $found = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.CommandAst] }, $true))
    if ($found.Count -eq 0) { return $null }
    $cmdAst = $found[0]
    $cmdName = $cmdAst.GetCommandName()
    if (-not $cmdName) { return $null }
    if ($cmdName -notmatch '^(?i:SSHFleet(?:\.exe)?)$') { return $null }
    $results = @(_sshfleetComplete $curWord $cmdAst $before.Length)
    $repIndex = $before.Length
    $repLen = 0
    if ($curWord -ne '') { $repIndex = $before.Length - $curWord.Length; $repLen = $curWord.Length }
    return [SSHFleetCompletionFactory]::Make($results, $repIndex, $repLen)
}

if (-not $global:__sshfleetTabWrapped) {
    $global:__sshfleetTabWrapped = $true
    $global:__sshfleetOrigTabExpansion2 = $function:TabExpansion2
    if ($global:__sshfleetOrigTabExpansion2) {
        function global:TabExpansion2 {
            [CmdletBinding(DefaultParameterSetName = 'ScriptInputSet')]
            param(
                [Parameter(ParameterSetName = 'ScriptInputSet', Mandatory = $true, Position = 0)]
                [string]$inputScript,
                [Parameter(ParameterSetName = 'ScriptInputSet', Mandatory = $true, Position = 1)]
                [int]$cursorColumn,
                [Parameter(ParameterSetName = 'AstInputSet', Mandatory = $true, Position = 0)]
                [System.Management.Automation.Language.Ast]$ast,
                [Parameter(ParameterSetName = 'AstInputSet', Mandatory = $true, Position = 1)]
                [System.Management.Automation.Language.Token[]]$tokens,
                [Parameter(ParameterSetName = 'AstInputSet', Mandatory = $true, Position = 2)]
                [System.Management.Automation.Language.IScriptPosition]$positionOfCursor,
                [Parameter(ParameterSetName = 'ScriptInputSet', Position = 2)]
                [Parameter(ParameterSetName = 'AstInputSet', Position = 3)]
                [Hashtable]$options = $null
            )
            if ($PSCmdlet.ParameterSetName -eq 'ScriptInputSet') {
                try {
                    $res = _sshfleetTryTab $inputScript $cursorColumn
                    if ($null -ne $res) { return $res }
                } catch { }
                return (& $global:__sshfleetOrigTabExpansion2 -inputScript $inputScript -cursorColumn $cursorColumn -options $options)
            }
            return (& $global:__sshfleetOrigTabExpansion2 -ast $ast -tokens $tokens -positionOfCursor $positionOfCursor -options $options)
        }
    }
}
'@
}

function Check-Materials {
    $missing = New-Object System.Collections.ArrayList
    $needed = @($script:EXE, 'config\SSHFleet.conf', 'config\keywords_dangerous.conf', 'config\keywords_error.conf', 'config\keywords_passwd.conf', 'README.md', 'CHANGELOG.md')
    foreach ($m in $needed) {
        if (-not (Test-Path -LiteralPath (Join-Path $script:PKG_DIR $m) -PathType Leaf)) { [void]$missing.Add($m) }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $script:PKG_DIR 'docs') -PathType Container)) { [void]$missing.Add('docs\') }
    if ($missing.Count -gt 0) {
        SayErr '安装包不完整，缺少：'
        foreach ($m in $missing) { SayErr "  - $m" }
        exit 1
    }
}

# ── 配置合并 ────────────────────────────────────────────────

function New-OrdinalDict {
    $d = New-Object 'System.Collections.Generic.Dictionary[string,object]'
    return ,$d
}

function Get-KvId([string]$sec, [string]$key) { return $sec + [char]1 + $key }

function Get-TrimWs([string]$s) {
    if ($null -eq $s) { return '' }
    return $s.Trim([char[]]@(' ', "`t", "`r"))
}

function Remove-ConfComment([string]$line) {
    $q = [char]0
    for ($i = 0; $i -lt $line.Length; $i++) {
        $c = $line[$i]
        if ($q -ne [char]0) {
            if ($c -eq $q) { $q = [char]0 }
            continue
        }
        if ($c -eq '"' -or $c -eq "'") { $q = $c; continue }
        if ($c -eq '#') { return $line.Substring(0, $i) }
    }
    return $line
}

function Remove-ConfQuotes([string]$v) {
    if ($v.Length -ge 2) {
        $c = $v[0]
        if (($c -eq '"' -or $c -eq "'") -and $v[$v.Length - 1] -eq $c) {
            return $v.Substring(1, $v.Length - 2)
        }
    }
    return $v
}

function Get-ConfLabel([string]$sec, [string]$key) {
    if ($key.StartsWith('.')) { return $sec + $key }
    return $sec + '.' + $key
}

function Test-OpenSection([string]$sec) {
    return ($sec -eq 'env' -or $sec -eq 'interpreter.script')
}

function Replace-ConfValue([string]$raw, [string]$newval) {
    $stripped = Remove-ConfComment $raw
    $eqPos = $stripped.IndexOf('=')
    if ($eqPos -lt 0) { return $raw }
    $after = $stripped.Substring($eqPos + 1)
    $leadLen = 0
    while ($leadLen -lt $after.Length -and ($after[$leadLen] -eq ' ' -or $after[$leadLen] -eq "`t")) { $leadLen++ }
    $lead = $after.Substring(0, $leadLen)
    $rest = $after.Substring($leadLen)
    $trailStart = $rest.Length
    while ($trailStart -gt 0 -and ($rest[$trailStart - 1] -eq ' ' -or $rest[$trailStart - 1] -eq "`t")) { $trailStart-- }
    $trail = $rest.Substring($trailStart)
    $comment = $raw.Substring($stripped.Length)
    return $raw.Substring(0, $eqPos + 1) + $lead + $newval + $trail + $comment
}

function Merge-Config([string]$oldPath, [string]$basePath, [string]$newPath, [string]$outPath, [string]$reportPath) {
    $hasBase = ($basePath -ne '') -and (Test-Path -LiteralPath $basePath -PathType Leaf)
    $oldLines = @([IO.File]::ReadAllLines($oldPath))
    $newLines = @([IO.File]::ReadAllLines($newPath))
    $baseLines = @()
    if ($hasBase) { $baseLines = @([IO.File]::ReadAllLines($basePath)) }

    $nEntries = New-Object System.Collections.ArrayList
    $nHas = New-OrdinalDict
    $nSeen = New-OrdinalDict
    $nHdr = New-OrdinalDict
    $nLastKv = New-OrdinalDict
    $oVal = New-OrdinalDict
    $oRaw = New-OrdinalDict
    $oOrder = New-OrdinalDict
    $oSeen = New-OrdinalDict
    $oSecOrder = New-Object System.Collections.ArrayList
    $bVal = New-OrdinalDict
    $reportLines = New-Object System.Collections.ArrayList

    $parseFile = {
        param([string]$which, [string[]]$lines)
        $label = '基线'
        if ($which -eq 'O') { $label = '旧配置' }
        elseif ($which -eq 'N') { $label = '新版配置模板' }
        $csec = ''
        for ($ln = 0; $ln -lt $lines.Length; $ln++) {
            $line = $lines[$ln]
            $fno = $ln + 1
            $stripped = Remove-ConfComment $line
            $t = Get-TrimWs $stripped
            if ($t -eq '') {
                if ($which -eq 'N') { [void]$nEntries.Add(@{ Type = 'other'; Line = $line; Sec = ''; Key = ''; Val = '' }) }
                continue
            }
            $isSec = $false
            $sname = ''
            if ($t.Length -ge 4 -and $t.StartsWith('[[') -and $t.EndsWith(']]')) {
                $isSec = $true
                $sname = Get-TrimWs ($t.Substring(2, $t.Length - 4))
            } elseif ($t.Length -ge 2 -and $t.StartsWith('[') -and $t.EndsWith(']')) {
                $isSec = $true
                $sname = Get-TrimWs ($t.Substring(1, $t.Length - 2))
            }
            if ($isSec) {
                if ($sname -eq '') { throw "解析失败|$label|$fno|节名为空" }
                $csec = $sname
                if ($which -eq 'N') {
                    [void]$nEntries.Add(@{ Type = 'section'; Line = $line; Sec = $sname; Key = ''; Val = '' })
                    $idx = $nEntries.Count - 1
                    $nHdr[$sname] = $idx
                    if (-not $nSeen.ContainsKey($sname)) { $nSeen[$sname] = $true }
                }
                if ($which -eq 'O') {
                    if (-not $oSeen.ContainsKey($sname)) {
                        $oSeen[$sname] = $true
                        [void]$oSecOrder.Add($sname)
                    }
                }
                continue
            }
            $eqPos = $t.IndexOf('=')
            if ($eqPos -lt 1) {
                if ($eqPos -eq 0) { throw "解析失败|$label|$fno|键名为空" }
                throw "解析失败|$label|$fno|既不是节也不是键值对：$t"
            }
            if ($csec -eq '') { throw "解析失败|$label|$fno|键写在节之前：$t" }
            $kraw = Get-TrimWs ($t.Substring(0, $eqPos))
            if ($kraw -eq '') { throw "解析失败|$label|$fno|键名为空" }
            $key = Remove-ConfQuotes $kraw
            $val = Get-TrimWs ($t.Substring($eqPos + 1))
            $id = Get-KvId $csec $key
            if ($which -eq 'O') {
                if ($oVal.ContainsKey($id)) { throw "解析失败|$label|$fno|重复键 $key（[$csec]）" }
                $oVal[$id] = $val
                $oRaw[$id] = $line
                if (-not $oOrder.ContainsKey($csec)) { $oOrder[$csec] = (New-Object System.Collections.ArrayList) }
                [void]$oOrder[$csec].Add($key)
            } elseif ($which -eq 'B') {
                if ($bVal.ContainsKey($id)) { throw "解析失败|$label|$fno|重复键 $key（[$csec]）" }
                $bVal[$id] = $val
            } else {
                if ($nHas.ContainsKey($id)) { throw "解析失败|$label|$fno|重复键 $key（[$csec]）" }
                $nHas[$id] = $true
                [void]$nEntries.Add(@{ Type = 'kv'; Line = $line; Sec = $csec; Key = $key; Val = $val })
                $nLastKv[$csec] = $nEntries.Count - 1
            }
        }
    }

    try {
        & $parseFile 'O' $oldLines
        if ($hasBase) { & $parseFile 'B' $baseLines }
        & $parseFile 'N' $newLines
    } catch {
        $msg = $_.Exception.Message
        if ($msg.StartsWith('解析失败|')) {
            $parts = $msg.Split('|')
            SayErr "配置解析失败：$($parts[1]) 第 $($parts[2]) 行：$($parts[3])"
            return $false
        }
        throw
    }

    $nFinal = @{}
    $nSkip = @{}
    $lastKept = New-OrdinalDict
    $afterLines = New-OrdinalDict

    for ($i = 0; $i -lt $nEntries.Count; $i++) {
        $e = $nEntries[$i]
        if ($e.Type -ne 'kv') { $nFinal[$i] = $e.Line; continue }
        $sec = $e.Sec; $key = $e.Key; $nv = $e.Val
        $id = Get-KvId $sec $key
        $label = Get-ConfLabel $sec $key
        if ($oVal.ContainsKey($id)) {
            $o = [string]$oVal[$id]
            if ($o -ceq $nv) {
                $nFinal[$i] = $e.Line
            } elseif ($bVal.ContainsKey($id) -and $o -ceq [string]$bVal[$id]) {
                $nFinal[$i] = $e.Line
            } else {
                $nFinal[$i] = Replace-ConfValue $e.Line $o
                [void]$reportLines.Add("KEEP`t$label = $o")
                if ($bVal.ContainsKey($id) -and $nv -cne [string]$bVal[$id]) {
                    [void]$reportLines.Add("DEF`t$label：你的值 $o，新默认 $nv")
                }
            }
        } else {
            if ((Test-OpenSection $sec) -and $bVal.ContainsKey($id)) {
                $nSkip[$i] = $true
                [void]$reportLines.Add("DELBY`t$label")
            } else {
                $nFinal[$i] = $e.Line
                [void]$reportLines.Add("ADD`t$label = $nv")
            }
        }
    }

    for ($i = 0; $i -lt $nEntries.Count; $i++) {
        $e = $nEntries[$i]
        if ($e.Type -eq 'kv' -and -not $nSkip.ContainsKey($i)) { $lastKept[$e.Sec] = $i }
        if ($e.Type -ne 'kv') { $nFinal[$i] = $e.Line }
    }

    foreach ($sec in $oSecOrder) {
        $keys = $oOrder[$sec]
        foreach ($key in $keys) {
            $id = Get-KvId $sec $key
            if ($nHas.ContainsKey($id)) { continue }
            $o = [string]$oVal[$id]
            $label = Get-ConfLabel $sec $key
            if ((Test-OpenSection $sec) -and $nSeen.ContainsKey($sec)) {
                if ($bVal.ContainsKey($id) -and $o -ceq [string]$bVal[$id]) {
                    [void]$reportLines.Add("DEL`t$label = $o")
                } else {
                    $idx = -1
                    if ($lastKept.ContainsKey($sec)) { $idx = [int]$lastKept[$sec] }
                    elseif ($nHdr.ContainsKey($sec)) { $idx = [int]$nHdr[$sec] }
                    if ($idx -ge 0) {
                        if (-not $afterLines.ContainsKey($idx)) { $afterLines[$idx] = (New-Object System.Collections.ArrayList) }
                        [void]$afterLines[$idx].Add([string]$oRaw[$id])
                    }
                    [void]$reportLines.Add("SELF`t$label = $o")
                }
            } else {
                [void]$reportLines.Add("DEL`t$label = $o")
            }
        }
    }

    $out = New-Object System.Collections.ArrayList
    for ($i = 0; $i -lt $nEntries.Count; $i++) {
        if (-not $nSkip.ContainsKey($i)) { [void]$out.Add([string]$nFinal[$i]) }
        if ($afterLines.ContainsKey($i)) {
            foreach ($al in $afterLines[$i]) { [void]$out.Add($al) }
        }
    }
    $outText = ''
    if ($out.Count -gt 0) { $outText = ($out.ToArray()) -join "`n" }
    if ($outText.Length -gt 0) { $outText = $outText + "`n" }
    try {
        [IO.File]::WriteAllText($outPath, $outText, (New-Object System.Text.UTF8Encoding($false)))
        $repText = ''
        if ($reportLines.Count -gt 0) { $repText = ($reportLines.ToArray() -join "`n") + "`n" }
        [IO.File]::WriteAllText($reportPath, $repText, (New-Object System.Text.UTF8Encoding($false)))
    } catch { return $false }
    return $true
}

function Show-MergeReport([string]$reportPath) {
    $adds = New-Object System.Collections.ArrayList
    $dels = New-Object System.Collections.ArrayList
    $keeps = New-Object System.Collections.ArrayList
    $defs = New-Object System.Collections.ArrayList
    $delbys = New-Object System.Collections.ArrayList
    $selfs = New-Object System.Collections.ArrayList
    if (Test-Path -LiteralPath $reportPath -PathType Leaf) {
        foreach ($line in [IO.File]::ReadAllLines($reportPath)) {
            if ($line -eq '') { continue }
            $tab = $line.IndexOf("`t")
            if ($tab -lt 1) { continue }
            $cat = $line.Substring(0, $tab)
            $text = $line.Substring($tab + 1)
            if ($cat -eq 'ADD') { [void]$adds.Add($text) }
            elseif ($cat -eq 'DEL') { [void]$dels.Add($text) }
            elseif ($cat -eq 'KEEP') { [void]$keeps.Add($text) }
            elseif ($cat -eq 'DEF') { [void]$defs.Add($text) }
            elseif ($cat -eq 'DELBY') { [void]$delbys.Add($text) }
            elseif ($cat -eq 'SELF') { [void]$selfs.Add($text) }
        }
    }
    if ($adds.Count -eq 0 -and $dels.Count -eq 0 -and $keeps.Count -eq 0 -and $defs.Count -eq 0 -and $delbys.Count -eq 0 -and $selfs.Count -eq 0) {
        Say '  配置与新版模板一致，没有要列的变化。'
        return
    }
    if ($adds.Count -gt 0) {
        Say '  新增（新版模板里的新键，已补默认值）：'
        foreach ($x in $adds) { Say "    - $x" }
    }
    if ($dels.Count -gt 0) {
        Say '  删除（新版模板里没有的旧键，已从配置剔除）：'
        foreach ($x in $dels) { Say "    - $x（旧值）" }
    }
    if ($keeps.Count -gt 0) {
        Say '  保留你的值（你改过，新版默认没变）：'
        foreach ($x in $keeps) { Say "    - $x" }
    }
    if ($defs.Count -gt 0) {
        Say '  新版默认也变了（保留你的值，同时列出新默认）：'
        foreach ($x in $defs) { Say "    - $x" }
    }
    if ($delbys.Count -gt 0) {
        Say '  按你的删除保留（新版模板里有，你删过，没有补回）：'
        foreach ($x in $delbys) { Say "    - $x" }
    }
    if ($selfs.Count -gt 0) {
        Say '  保留你自加的行（已追加到对应段末尾）：'
        foreach ($x in $selfs) { Say "    - $x" }
    }
    if ($dels.Count -gt 0 -and $adds.Count -gt 0) {
        Say '  疑似改名（新版删了一些键、又加了一些键；如果只是改了名，把旧值搬到新键上即可）：'
        foreach ($x in $dels) { Say "    - 旧键 $x" }
        foreach ($x in $adds) { Say "    - 新键 $x" }
    }
}

# ── 回滚动作 ────────────────────────────────────────────────

function Restore-One([string]$tgt, [string]$bak) {
    if ($bak -ne '') {
        if (-not (Test-Path -LiteralPath $bak -PathType Leaf)) {
            Say "回滚失败：找不到备份文件 $bak"
            return $false
        }
        $dir = [IO.Path]::GetDirectoryName($tgt)
        if ($dir -and -not (Test-Path -LiteralPath $dir -PathType Container)) {
            if (-not (New-Dir $dir)) { return $false }
        }
        if (-not (Put-File $bak $tgt)) { return $false }
        return $true
    }
    try {
        if (Test-Path -LiteralPath $tgt -PathType Leaf) { [IO.File]::Delete($tgt) }
        return $true
    } catch { return $false }
}

function Invoke-RbBin {
    $dest = Get-Rec 'BIN_DEST'; $backup = Get-Rec 'BIN_BACKUP'; $existed = Get-Rec 'BIN_EXISTED'
    if ($dest -eq '') { return $true }
    if ($backup -ne '') {
        return (Restore-One $dest $backup)
    }
    if ($existed -eq 'no') {
        try { if (Test-Path -LiteralPath $dest -PathType Leaf) { [IO.File]::Delete($dest) } } catch { return $false }
    }
    return $true
}

function Invoke-RbOtherOld {
    $count = 0
    [void][int]::TryParse((Get-Rec 'OTHER_OLD_COUNT'), [ref]$count)
    for ($i = 1; $i -le $count; $i++) {
        $orig = Get-Rec "OTHER_OLD_${i}_ORIG"
        $bak = Get-Rec "OTHER_OLD_${i}_BACKUP"
        if ($orig -eq '') { continue }
        if ($bak -ne '' -and (Test-Path -LiteralPath $bak -PathType Leaf)) {
            $dir = [IO.Path]::GetDirectoryName($orig)
            if ($dir -and -not (Test-Path -LiteralPath $dir -PathType Container)) {
                if (-not (New-Dir $dir)) { return $false }
            }
            try {
                if (Test-Path -LiteralPath $orig -PathType Leaf) { [IO.File]::Delete($orig) }
                [IO.File]::Move($bak, $orig)
            } catch {
                if (-not (Copy-Backup $bak $orig)) { return $false }
                try { [IO.File]::Delete($bak) } catch { }
            }
        } elseif (-not (Test-Path -LiteralPath $orig)) {
            Say "回滚失败：找不到被移走的旧程序备份 $bak"
            return $false
        }
    }
    return $true
}

function Invoke-RbListStep([string]$prefix) {
    $count = 0
    [void][int]::TryParse((Get-Rec "${prefix}_COUNT"), [ref]$count)
    $wd = Get-Rec 'WORKDIR'
    for ($i = 1; $i -le $count; $i++) {
        $name = Get-Rec "${prefix}_${i}_NAME"
        $bak = Get-Rec "${prefix}_${i}_BACKUP"
        if ($name -eq '') { continue }
        $tgt = Join-Path $wd $name
        if (-not (Restore-One $tgt $bak)) { return $false }
    }
    return $true
}

function Invoke-RbComp {
    $state = Get-Rec 'COMP_FILE_STATE'
    $path = Get-Rec 'COMP_FILE_PATH'
    $bak = Get-Rec 'COMP_FILE_BACKUP'
    if ($path -eq '' -or $state -eq '' -or $state -eq 'none') { return $true }
    if ($state -eq 'installed') {
        try { if (Test-Path -LiteralPath $path -PathType Leaf) { [IO.File]::Delete($path) } } catch { return $false }
        return $true
    }
    if ($state -eq 'updated') {
        if (-not (Test-Path -LiteralPath $bak -PathType Leaf)) {
            Say "回滚失败：找不到旧补全的备份 $bak"
            return $false
        }
        $dir = [IO.Path]::GetDirectoryName($path)
        if ($dir -and -not (Test-Path -LiteralPath $dir -PathType Container)) { [void](New-Dir $dir) }
        return (Put-File $bak $path)
    }
    return $true
}

function Invoke-RbProfiles {
    $count = 0
    [void][int]::TryParse((Get-Rec 'PROFILE_COUNT'), [ref]$count)
    for ($i = 1; $i -le $count; $i++) {
        $path = Get-Rec "PROFILE_${i}_PATH"
        $created = Get-Rec "PROFILE_${i}_CREATED"
        $bak = Get-Rec "PROFILE_${i}_BACKUP"
        if ($path -eq '') { continue }
        if ($created -eq 'yes') {
            try { if (Test-Path -LiteralPath $path -PathType Leaf) { [IO.File]::Delete($path) } } catch { return $false }
        } elseif ($bak -ne '') {
            if (-not (Test-Path -LiteralPath $bak -PathType Leaf)) {
                Say "回滚失败：找不到 profile 的备份 $bak"
                return $false
            }
            $dir = [IO.Path]::GetDirectoryName($path)
            if ($dir -and -not (Test-Path -LiteralPath $dir -PathType Container)) { [void](New-Dir $dir) }
            if (-not (Put-File $bak $path)) { return $false }
        }
    }
    return $true
}

function Invoke-RbPath {
    $changed = Get-Rec 'PATH_CHANGED'
    $scope = Get-Rec 'PATH_SCOPE'
    $entry = Get-Rec 'PATH_ENTRY'
    if ($changed -ne 'yes' -or $scope -eq '' -or $scope -eq 'none' -or $entry -eq '') { return $true }
    $dir = Get-Rec 'BIN_DEST'
    if ($dir -ne '') { $dir = [IO.Path]::GetDirectoryName($dir) }
    return (Remove-PathEntry $scope $entry $dir)
}

function Invoke-RbBaseline {
    $written = Get-Rec 'BASELINE_WRITTEN'
    $path = Get-Rec 'BASELINE_PATH'
    $before = Get-Rec 'BASELINE_BEFORE'
    if ($path -eq '' -or $written -ne 'yes') { return $true }
    if ($before -ne '') { return (Restore-One $path $before) }
    try { if (Test-Path -LiteralPath $path -PathType Leaf) { [IO.File]::Delete($path) } } catch { return $false }
    return $true
}

function Invoke-RbCreatedDirs {
    $count = 0
    [void][int]::TryParse((Get-Rec 'CREATED_DIRS_COUNT'), [ref]$count)
    for ($i = $count; $i -ge 1; $i--) {
        $d = Get-Rec "CREATED_DIR_$i"
        if ($d -eq '') { continue }
        if (Test-Path -LiteralPath $d -PathType Container) {
            try { [IO.Directory]::Delete($d, $false) } catch { }
        }
    }
    return $true
}

function Invoke-RbStep([string]$step) {
    if ($step -eq 'BIN') { return (Invoke-RbBin) }
    if ($step -eq 'OTHER_OLD') { return (Invoke-RbOtherOld) }
    if ($step -eq 'DOCS') { return (Invoke-RbListStep 'DOC') }
    if ($step -eq 'COMP') { return (Invoke-RbComp) }
    if ($step -eq 'PROFILES') { return (Invoke-RbProfiles) }
    if ($step -eq 'PATH') { return (Invoke-RbPath) }
    if ($step -eq 'CONFIG') { return (Invoke-RbListStep 'CFG') }
    if ($step -eq 'BASELINE') { return (Invoke-RbBaseline) }
    if ($step -eq 'CREATED_DIRS') { return (Invoke-RbCreatedDirs) }
    return $true
}

function Apply-Rollback {
    foreach ($step in $script:RB_STEPS) {
        $st = Get-Rec "RB_$step"
        if ($st -eq 'done') { continue }
        if (Invoke-RbStep $step) {
            [void](Set-Record "RB_$step" 'done')
        } else {
            [void](Set-Record 'ROLLBACK_FAILED' $step)
            Say "回滚在「$step」这一步没做成，其余项没有继续。修好权限后可以再执行同一回滚命令，已完成的项会跳过。"
            return $false
        }
    }
    return $true
}

function Invoke-Rollback([string]$recPath) {
    $script:IN_ROLLBACK = $true
    $script:RECORD_FILE = $recPath
    if (-not (Test-Path -LiteralPath $recPath -PathType Leaf)) {
        Die "找不到记录文件：$recPath"
    }
    try { Load-Record $recPath } catch { Die "读不了记录文件：$recPath" }

    $missing = ''
    foreach ($key in @('ACTION', 'WORKDIR', 'BIN_DEST')) {
        if ((Get-Rec $key) -eq '') { $missing = $missing + ' ' + $key }
    }
    if ($missing -ne '') { Die "记录文件不完整（$recPath）：缺少$missing" }
    $action = Get-Rec 'ACTION'
    if ($action -ne 'install' -and $action -ne 'update') { Die "记录文件里的动作认不出：$action" }
    $workdir = Get-Rec 'WORKDIR'
    if (-not (Test-AbsPath $workdir)) { Die "记录文件里的工作目录不是绝对路径：$workdir" }
    $binDest = Get-Rec 'BIN_DEST'
    if (-not (Test-AbsPath $binDest)) { Die "记录文件里的程序路径不是绝对路径：$binDest" }
    $backupDir = Get-Rec 'BACKUP_DIR'
    if ($backupDir -ne '') {
        if (-not (Test-AbsPath $backupDir)) { Die "记录文件里的备份目录不是绝对路径：$backupDir" }
        if (-not (Test-Path -LiteralPath $backupDir -PathType Container)) { Die "记录文件里的备份目录已经不在了：$backupDir" }
    }
    if ((Get-Rec 'ROLLED_BACK') -eq '1') {
        Say "这份记录对应的改动已经回滚过了（$recPath），无需重复。"
        exit 0
    }

    $what = '首次安装'
    if ($action -eq 'update') { $what = '更新' }
    Say "记录文件：$recPath"
    $t = Get-Rec 'TIME'; if ($t -eq '') { $t = '未知' }
    $pkg = Get-Rec 'PKG_DIR'; if ($pkg -eq '') { $pkg = '未知' }
    Say "对应那次${what}（时间 $t）：包目录 $pkg，工作目录 $workdir"
    if ($backupDir -ne '') { Say "备份目录：$backupDir" }
    else { Say '备份目录：无（那次没有旧文件被改动）' }
    Say '回滚会把程序、配置、文档、补全、PowerShell profile 与 PATH、合并基线恢复到那次操作之前；那次新装的会删掉。'
    if (-not (Ask-Yn '确认回滚？[y/N]' 'n')) { Cancel-Exit }

    # 恢复目标的可写检查
    $binDir = [IO.Path]::GetDirectoryName($binDest)
    if (Test-Path -LiteralPath $binDir -PathType Container) {
        if (-not (Test-DirWritable $binDir)) { Perm-Die $binDir }
    } elseif (-not (Test-DirOrAncestorWritable $binDir)) {
        Perm-Die (Get-NearestExistingDir $binDir)
    }
    if (Test-Path -LiteralPath $workdir -PathType Container) {
        if (-not (Test-DirWritable $workdir)) { Perm-Die $workdir }
    } elseif (-not (Test-DirOrAncestorWritable $workdir)) {
        Perm-Die (Get-NearestExistingDir $workdir)
    }
    $compPath = Get-Rec 'COMP_FILE_PATH'
    $compState = Get-Rec 'COMP_FILE_STATE'
    if ($compPath -ne '' -and $compState -ne '' -and $compState -ne 'none') {
        $d = [IO.Path]::GetDirectoryName($compPath)
        if (-not (Test-DirOrAncestorWritable $d)) { Perm-Die (Get-NearestExistingDir $d) }
    }
    $pcount = 0
    [void][int]::TryParse((Get-Rec 'PROFILE_COUNT'), [ref]$pcount)
    for ($i = 1; $i -le $pcount; $i++) {
        $pp = Get-Rec "PROFILE_${i}_PATH"
        if ($pp -eq '') { continue }
        $d = [IO.Path]::GetDirectoryName($pp)
        if (-not (Test-DirOrAncestorWritable $d)) { Perm-Die (Get-NearestExistingDir $d) }
    }
    $scope = Get-Rec 'PATH_SCOPE'
    $entry = Get-Rec 'PATH_ENTRY'
    if ((Get-Rec 'PATH_CHANGED') -eq 'yes' -and $scope -ne '' -and $scope -ne 'none' -and $entry -ne '') {
        if ($scope -eq 'machine' -and -not (Test-Admin)) {
            Die '回滚系统级 PATH 需要管理员权限：请以管理员身份重新打开 PowerShell 再运行本脚本。'
        }
        if (-not (Test-PathTargetWritable $scope)) {
            if ($script:SYSROOT) { Perm-Die (Get-NearestExistingDir ([IO.Path]::GetDirectoryName($script:USER_PATH_FILE))) }
            else { Die "当前账号（$($script:USER_NAME)）对 $scope PATH 没有写权限：请以管理员身份重新打开 PowerShell。" }
        }
    }

    if (-not (Apply-Rollback)) { exit 1 }
    if (-not (Set-Record 'ROLLED_BACK' '1')) {
        Die "已恢复文件，但没写进记录文件（$recPath），请手工记一下。"
    }
    Say '已回滚。'
    exit 0
}

# ── 旧程序探测 ──────────────────────────────────────────────

function Get-OldPrograms {
    $list = New-Object System.Collections.ArrayList
    $seen = New-Object System.Collections.ArrayList
    $cands = New-Object System.Collections.ArrayList
    [void]$cands.Add((Join-Path $script:LOCAL_APPDATA 'Programs\SSHFleet\SSHFleet.exe'))
    [void]$cands.Add((Join-Path $script:PROGRAM_FILES 'SSHFleet\SSHFleet.exe'))
    try {
        $cmds = @(Get-Command $script:EXE -CommandType Application -ErrorAction SilentlyContinue)
        foreach ($c in $cmds) { if ($c.Source) { [void]$cands.Add([string]$c.Source) } }
    } catch { }
    foreach ($cand in $cands) {
        if (-not (Test-Path -LiteralPath $cand -PathType Leaf)) { continue }
        $rp = $cand
        try { $rp = Get-NormPath $cand } catch { }
        $dup = $false
        foreach ($s in $seen) {
            if ($s.ToLowerInvariant() -eq $rp.ToLowerInvariant()) { $dup = $true; break }
        }
        if (-not $dup) {
            [void]$seen.Add($rp)
            [void]$list.Add(@{ Path = $cand; Real = $rp })
        }
    }
    return ,$list
}

# ── 安装 / 更新 ─────────────────────────────────────────────

function Need-Backup {
    if (Test-Path -LiteralPath $script:S['BIN_DEST'] -PathType Leaf) { return $true }
    if ($script:S['MOVE_OLD'] -eq 'yes' -and $script:S['MOVE_OLD_ORIG'].Count -gt 0) { return $true }
    if ($script:S['MODE'] -eq 'update') { return $true }
    if ($script:S['MODE'] -eq 'install') {
        foreach ($f in $script:CONFIG_FILES) {
            if (Test-Path -LiteralPath (Join-Path $script:S['WORKDIR'] "config\$f") -PathType Leaf) { return $true }
        }
    }
    if ($script:S['DOCS_UPDATE'] -eq 'yes') {
        foreach ($f in $script:S['DOC_FILES']) {
            if (Test-Path -LiteralPath (Join-Path $script:S['WORKDIR'] $f) -PathType Leaf) { return $true }
        }
    }
    if ($script:S['COMP_FILE_ACTION'] -eq 'updated') { return $true }
    foreach ($p in $script:S['PROFILES_PLAN']) {
        if (Test-Path -LiteralPath $p.Path -PathType Leaf) { return $true }
    }
    if (Test-Path -LiteralPath (Join-Path $script:S['WORKDIR'] '.sshfleet-baseline.conf') -PathType Leaf) { return $true }
    return $false
}

function Fail-Apply([string]$msg) {
    Say $msg
    Say '将按记录文件自动回滚到本次操作之前……'
    if (Apply-Rollback) {
        [void](Set-Record 'ROLLED_BACK' '1')
        Say '已自动回滚到本次操作之前。'
        $bd = Get-Rec 'BACKUP_DIR'
        if ($bd -ne '') { Say "备份目录留在：$bd" }
        Say "记录文件：$($script:RECORD_FILE)"
    } else {
        Say "自动回滚没有全部完成，请按记录文件手工处理：$($script:RECORD_FILE)"
        $bd = Get-Rec 'BACKUP_DIR'
        if ($bd -ne '') { Say "备份目录：$bd" }
    }
    exit 1
}

function Show-Summary {
    $S = $script:S
    $mode = $S['MODE']; $workdir = $S['WORKDIR']; $binDest = $S['BIN_DEST']; $backupDir = $S['BACKUP_DIR']
    $docsUpdate = $S['DOCS_UPDATE']; $docBacked = $S['DOC_BACKED']
    $compPath = $S['COMP_FILE_PATH']; $compAction = $S['COMP_FILE_ACTION']; $profilesPlan = $S['PROFILES_PLAN']
    $kwMsgs = $S['KW_MSGS']
    Say ''
    if ($mode -eq 'update') { Say '════════ SSHFleet 更新完成 ════════' }
    else { Say '════════ SSHFleet 安装完成 ════════' }
    Say "程序：$binDest"
    if ($S['BIN_EXISTED'] -eq 'yes') {
        Say "  （旧程序已备份到 $backupDir\bin\$($script:EXE)）"
    }
    if ($backupDir -ne '') { Say "备份：$backupDir" }
    else { Say '备份：本次没有旧文件被改动，未建备份目录' }

    if ($mode -eq 'install') {
        Say '配置：已按首次安装拷入新版（config\SSHFleet.conf 与 keywords_*.conf）'
    } else {
        Say '配置：config\SSHFleet.conf 已按三方合并写回：'
        Show-MergeReport $S['MERGE_REPORT']
    }
    foreach ($m in $kwMsgs) { Say "  $m" }

    if ($docsUpdate -eq 'yes') {
        if ($docBacked -eq 'yes') {
            Say '文档：已更新 docs\、README.md、CHANGELOG.md（被覆盖的旧文件在备份里，docs\ 里的其他文件没动）'
        } else {
            Say '文档：已更新 docs\、README.md、CHANGELOG.md（原来没有旧文档要备份，docs\ 里的其他文件没动）'
        }
    } else {
        Say '文档：未更新'
    }

    if ($compAction -eq 'installed') {
        Say "命令补全：已安装到 $compPath"
        if ($profilesPlan.Count -gt 0) {
            foreach ($p in $profilesPlan) { Say "  已接入 profile：$($p.Path)" }
            Say "提示：新开一个 PowerShell 窗口生效，或执行 . `"$compPath`""
        } else {
            Say "提示：新开一个 PowerShell 窗口生效，或执行 . `"$compPath`""
        }
    } elseif ($compAction -eq 'updated') {
        Say "命令补全：已更新到 $compPath"
        if ($profilesPlan.Count -gt 0) {
            foreach ($p in $profilesPlan) { Say "  已接入 profile：$($p.Path)" }
        }
        Say "提示：新开一个 PowerShell 窗口生效，或执行 . `"$compPath`""
    } elseif ($S['COMP_LATEST'] -eq 'yes') {
        Say '命令补全：已是最新，未改动'
    } else {
        Say '命令补全：未改动'
    }

    $scope = $S['PATH_SCOPE']
    if ($scope -eq 'none') {
        if (-not (Test-InProcessPath $S['BIN_DIR'])) {
            Say "提示：$($S['BIN_DIR']) 不在当前 PATH 里，用 SSHFleet 前请先把它加进 PATH。"
        }
    } else {
        if ($S['PATH_CHANGED'] -eq 'yes') {
            $scopeName = '用户级 PATH'
            if ($scope -eq 'machine') { $scopeName = '系统级 PATH' }
            $entry = $S['PATH_ENTRY']
            Say "PATH：已把 $entry 追加到$scopeName，新开的终端生效；当前这个窗口要立刻用，执行：`$env:Path += ';$($S['BIN_DIR'])'"
        } else {
            if (-not (Test-InProcessPath $S['BIN_DIR'])) {
                Say "提示：$($S['BIN_DIR']) 已在 PATH 里，新开一个终端生效。"
            }
        }
    }
    Say "记录：$($script:RECORD_FILE)"
    Say "要回滚本次改动，执行：powershell -ExecutionPolicy Bypass -File `"$($script:SCRIPT_PATH)`" --rollback `"$($script:RECORD_FILE)`""
}

function Apply-All {
    $S = $script:S
    $workdir = $S['WORKDIR']; $workdirCreated = $S['WORKDIR_CREATED']; $mode = $S['MODE']
    $binDir = $S['BIN_DIR']; $binDest = $S['BIN_DEST']; $binExisted = $S['BIN_EXISTED']
    $backupDir = $S['BACKUP_DIR']; $docsUpdate = $S['DOCS_UPDATE']
    $docFiles = $S['DOC_FILES']; $moveOldOrig = $S['MOVE_OLD_ORIG']; $moveOld = $S['MOVE_OLD']
    $compPath = $S['COMP_FILE_PATH']; $compAction = $S['COMP_FILE_ACTION']
    $profilesPlan = $S['PROFILES_PLAN']
    $docBacked = 'no'
    $kwMsgs = $S['KW_MSGS']

    # 1) 新建工作目录
    if ($workdirCreated -eq 'yes') {
        if (-not (Ensure-Dir $workdir)) { Fail-Apply "没能新建工作目录 $workdir。" }
        if (-not (Flush-CreatedDirs)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
    }

    # 2) 备份目录，顺手把包里配置模板留一份
    if ($backupDir -ne '') {
        $newCfgDir = Join-Path $backupDir 'new-config'
        if (-not (New-Dir $newCfgDir)) { Fail-Apply "没能建备份目录 $backupDir。" }
        foreach ($f in $script:CONFIG_FILES) {
            $src = Join-Path $script:PKG_DIR "config\$f"
            if (-not (Copy-Backup $src (Join-Path $newCfgDir $f))) {
                Fail-Apply "没能把包里的配置模板备份到 $newCfgDir\。"
            }
        }
    }

    # 3) 程序
    if (-not (Test-Path -LiteralPath $binDir -PathType Container)) {
        if (-not (Ensure-Dir $binDir)) { Fail-Apply "没能建目录 $binDir。" }
        if (-not (Flush-CreatedDirs)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
    }
    if ($binExisted -eq 'yes') {
        if (-not (New-Dir (Join-Path $backupDir 'bin'))) { Fail-Apply "没能建 $backupDir\bin。" }
        $binBak = Join-Path $backupDir "bin\$($script:EXE)"
        if (-not (Copy-Backup $binDest $binBak)) { Fail-Apply "没能备份旧程序 $binDest。" }
        if (-not (Set-Record 'BIN_BACKUP' $binBak)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
    }
    if (-not (Put-File (Join-Path $script:PKG_DIR $script:EXE) $binDest)) {
        Fail-Apply "没能写入 $binDest。确认磁盘空间和权限后重试。"
    }

    # 4) 别处的旧程序
    if ($moveOld -eq 'yes' -and $moveOldOrig.Count -gt 0) {
        if (-not (New-Dir (Join-Path $backupDir 'bin\other'))) { Fail-Apply "没能建 $backupDir\bin\other。" }
        $idx = 0
        foreach ($f in $moveOldOrig) {
            $idx++
            $dst = Join-Path $backupDir ("bin\other\old-$idx-" + [IO.Path]::GetFileName($f))
            if (-not (Copy-Backup $f $dst)) { Fail-Apply "没能把 $f 移进备份。" }
            if (-not (Set-Record 'OTHER_OLD_COUNT' ([string]$idx))) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Set-Record "OTHER_OLD_${idx}_ORIG" $f)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Set-Record "OTHER_OLD_${idx}_BACKUP" $dst)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            try { [IO.File]::Delete($f) } catch { Fail-Apply "没能移除旧位置的程序 $f。" }
        }
    }

    # 5) 文档
    if ($docsUpdate -eq 'yes') {
        $idx = 0
        foreach ($rel in $docFiles) {
            $idx++
            $src = Join-Path $script:PKG_DIR $rel
            $dst = Join-Path $workdir $rel
            $bak = ''
            if (Test-Path -LiteralPath $dst -PathType Leaf) {
                $bak = Join-Path $backupDir $rel
                if (-not (Copy-Backup $dst $bak)) { Fail-Apply "没能备份旧文档 $dst。" }
                $docBacked = 'yes'
            }
            if (-not (Set-Record 'DOC_COUNT' ([string]$idx))) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Set-Record "DOC_${idx}_NAME" $rel)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Set-Record "DOC_${idx}_BACKUP" $bak)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            $d = [IO.Path]::GetDirectoryName($dst)
            if ($d -and -not (Test-Path -LiteralPath $d -PathType Container)) {
                if (-not (Ensure-Dir $d)) { Fail-Apply "没能建目录 $d。" }
                if (-not (Flush-CreatedDirs)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            }
            if (-not (Put-File $src $dst)) { Fail-Apply "没能写入 $dst。" }
        }
    }
    $S['DOC_BACKED'] = $docBacked

    # 6) 补全与 profile
    if ($compAction -eq 'updated') {
        $compBakDir = Join-Path $backupDir 'completion'
        if (-not (New-Dir $compBakDir)) { Fail-Apply "没能建 $compBakDir。" }
        $compBak = Join-Path $compBakDir $script:COMP_FILE_NAME
        if (-not (Copy-Backup $compPath $compBak)) { Fail-Apply "没能备份旧补全 $compPath。" }
        if (-not (Set-Record 'COMP_FILE_BACKUP' $compBak)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
    }
    if ($compAction -ne 'none') {
        if (-not (Set-Record 'COMP_FILE_STATE' $compAction)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        if (-not (Put-File (Join-Path $script:WORK_TMP 'completion.expected') $compPath)) {
            Fail-Apply "没能写入 $compPath。"
        }
    }
    $pIdx = 0
    foreach ($p in $profilesPlan) {
        $pIdx++
        $pp = [string]$p.Path
        $created = 'no'
        $pBak = ''
        if (Test-Path -LiteralPath $pp -PathType Leaf) {
            $compBakDir = Join-Path $backupDir 'completion'
            if (-not (New-Dir $compBakDir)) { Fail-Apply "没能建 $compBakDir。" }
            $pBak = Join-Path $compBakDir ("profile-$($p.Key).ps1")
            if (-not (Copy-Backup $pp $pBak)) { Fail-Apply "没能备份旧 profile $pp。" }
        } else {
            $created = 'yes'
        }
        if (-not (Set-Record 'PROFILE_COUNT' ([string]$pIdx))) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        if (-not (Set-Record "PROFILE_${pIdx}_PATH" $pp)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        if (-not (Set-Record "PROFILE_${pIdx}_CREATED" $created)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        if (-not (Set-Record "PROFILE_${pIdx}_BACKUP" $pBak)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        if (-not (Set-Record "PROFILE_${pIdx}_ADDED" 'yes')) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        $pdir = [IO.Path]::GetDirectoryName($pp)
        if ($pdir -and -not (Test-Path -LiteralPath $pdir -PathType Container)) {
            if (-not (Ensure-Dir $pdir)) { Fail-Apply "没能建目录 $pdir。" }
            if (-not (Flush-CreatedDirs)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        }
        if (-not (Add-ProfileLink $pp $compPath)) { Fail-Apply "没能写入 profile $pp。" }
    }

    # 7) PATH
    if ($S['PATH_ADD_PLAN'] -eq $true) {
        if (-not (Set-Record 'PATH_CHANGED' 'yes')) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        $S['PATH_CHANGED'] = 'yes'
        if (-not (Add-PathEntry $S['PATH_SCOPE'] $S['PATH_ENTRY'])) {
            Fail-Apply "没能把 $($S['PATH_ENTRY']) 加进 $($S['PATH_SCOPE']) PATH。"
        }
    } else {
        if (-not (Set-Record 'PATH_CHANGED' 'no')) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        $S['PATH_CHANGED'] = 'no'
    }

    # 8) 配置与判据文件
    $cfgRoot = Join-Path $workdir 'config'
    if ($mode -eq 'install') {
        if (-not (Ensure-Dir $cfgRoot)) { Fail-Apply "没能建目录 $cfgRoot。" }
        if (-not (Flush-CreatedDirs)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        $idx = 0
        foreach ($f in $script:CONFIG_FILES) {
            $idx++
            $src = Join-Path $script:PKG_DIR "config\$f"
            $dst = Join-Path $cfgRoot $f
            $bak = ''
            if (Test-Path -LiteralPath $dst -PathType Leaf) {
                $bakDir = Join-Path $backupDir 'config'
                if (-not (New-Dir $bakDir)) { Fail-Apply "没能建 $bakDir。" }
                $bak = Join-Path $bakDir $f
                if (-not (Copy-Backup $dst $bak)) { Fail-Apply "没能备份旧配置 $dst。" }
                if (-not (Test-FilesBytesEqual $src $dst)) {
                    $dc = Get-DiffCounts $dst $src
                    [void]$kwMsgs.Add("$f 有更新（新增 $($dc.Added) 行 / 删除 $($dc.Deleted) 行），旧文件已备份在 $backupDir\config\，已直接换用新版")
                }
            }
            if (-not (Set-Record 'CFG_COUNT' ([string]$idx))) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Set-Record "CFG_${idx}_NAME" "config\$f")) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Set-Record "CFG_${idx}_BACKUP" $bak)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Put-File $src $dst)) { Fail-Apply "没能写入 $dst。" }
        }
    } else {
        if (-not (New-Dir (Join-Path $backupDir 'config'))) { Fail-Apply "没能建 $backupDir\config。" }
        $idx = 1
        $dst = Join-Path $cfgRoot 'SSHFleet.conf'
        $bak = Join-Path $backupDir 'config\SSHFleet.conf'
        if (-not (Copy-Backup $dst $bak)) { Fail-Apply "没能备份旧配置 $dst。" }
        if (-not (Set-Record 'CFG_COUNT' '1')) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        if (-not (Set-Record 'CFG_1_NAME' 'config\SSHFleet.conf')) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        if (-not (Set-Record 'CFG_1_BACKUP' $bak)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
        if (-not (Put-File (Join-Path $script:WORK_TMP 'merged.conf') $dst)) { Fail-Apply "没能写入 $dst。" }
        foreach ($f in $script:KEYWORDS) {
            $src = Join-Path $script:PKG_DIR "config\$f"
            $dst = Join-Path $cfgRoot $f
            $bak = ''
            if ((Test-Path -LiteralPath $dst -PathType Leaf) -and (Test-FilesBytesEqual $src $dst)) { continue }
            $idx++
            if (Test-Path -LiteralPath $dst -PathType Leaf) {
                $bakDir = Join-Path $backupDir 'config'
                if (-not (New-Dir $bakDir)) { Fail-Apply "没能建 $bakDir。" }
                $bak = Join-Path $bakDir $f
                if (-not (Copy-Backup $dst $bak)) { Fail-Apply "没能备份旧判据文件 $dst。" }
                $dc = Get-DiffCounts $dst $src
                [void]$kwMsgs.Add("$f 有更新（新增 $($dc.Added) 行 / 删除 $($dc.Deleted) 行），旧文件已备份在 $backupDir\config\，已直接换用新版")
            } else {
                $cnt = Get-LineCount $src
                [void]$kwMsgs.Add("$f 原本没有，已拷入新版（新增 $cnt 行）")
            }
            if (-not (Set-Record 'CFG_COUNT' ([string]$idx))) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Set-Record "CFG_${idx}_NAME" "config\$f")) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Set-Record "CFG_${idx}_BACKUP" $bak)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
            if (-not (Put-File $src $dst)) { Fail-Apply "没能写入 $dst。" }
        }
    }

    # 9) 基线备份与自检
    $baselinePath = Join-Path $workdir '.sshfleet-baseline.conf'
    if (Test-Path -LiteralPath $baselinePath -PathType Leaf) {
        if (-not (New-Dir $backupDir)) { Fail-Apply "没能建 $backupDir。" }
        $baselineBak = Join-Path $backupDir 'baseline-before.conf'
        if (-not (Copy-Backup $baselinePath $baselineBak)) { Fail-Apply "没能备份旧基线。" }
        if (-not (Set-Record 'BASELINE_BEFORE' $baselineBak)) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
    }
    $scdir = Join-Path $script:WORK_TMP 'selfcheck'
    if (-not (New-Dir (Join-Path $scdir 'config'))) { Fail-Apply "没能建自检临时目录。" }
    if (-not (Copy-Backup (Join-Path $cfgRoot 'SSHFleet.conf') (Join-Path $scdir 'config\SSHFleet.conf'))) {
        Fail-Apply "没能准备自检配置。"
    }
    $scOut = ''
    $scRc = 1
    try {
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $binDest
        $psi.Arguments = '-h'
        $psi.WorkingDirectory = $scdir
        $psi.UseShellExecute = $false
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $psi.CreateNoWindow = $true
        $psi.StandardOutputEncoding = [Text.Encoding]::UTF8
        $psi.StandardErrorEncoding = [Text.Encoding]::UTF8
        $proc = New-Object System.Diagnostics.Process
        $proc.StartInfo = $psi
        [void]$proc.Start()
        $outTask = $proc.StandardOutput.ReadToEndAsync()
        $errTask = $proc.StandardError.ReadToEndAsync()
        $proc.WaitForExit()
        $scOut = [string]$outTask.Result + [string]$errTask.Result
        $scRc = [int]$proc.ExitCode
    } catch {
        $scOut = $_.Exception.Message
        $scRc = 1
    }
    if ($scRc -ne 0) {
        [void](Set-Record 'SELFCHECK' 'failed')
        Say "自检没有通过：新程序读到合并后的配置后拒绝启动（退出码 $scRc）。输出如下："
        Say ($scOut.TrimEnd([char[]]@("`r", "`n")))
        Fail-Apply '自检失败，开始自动回滚。'
    }
    if (-not (Set-Record 'SELFCHECK' 'passed')) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
    if (-not (Set-Record 'BASELINE_WRITTEN' 'yes')) { Fail-Apply "写不了记录文件 $($script:RECORD_FILE)。" }
    if (-not (Put-File (Join-Path $script:PKG_DIR 'config\SSHFleet.conf') $baselinePath)) {
        Fail-Apply "没能写入基线文件 $baselinePath。"
    }

    Show-Summary
}

function Main {
    $script:WORK_TMP = Join-Path ([IO.Path]::GetTempPath()) ('sshfleet-setup-' + [guid]::NewGuid().ToString('N'))
    try { [void][IO.Directory]::CreateDirectory($script:WORK_TMP) } catch { Die '建不了临时目录。' }

    $argv = @($script:ARGV)
    $argPath = ''
    if ($argv.Count -ge 1 -and $argv[0] -eq '--rollback') {
        if ($argv.Count -ne 2) { Show-Usage; exit 2 }
        Invoke-Rollback $argv[1]
    }
    if ($argv.Count -gt 1) { Show-Usage; exit 2 }
    if ($argv.Count -eq 1) {
        if ($argv[0].StartsWith('-')) { Show-Usage; exit 2 }
        $argPath = $argv[0]
    }

    Check-Materials
    $completionText = Get-CompletionContent
    $compExpectedFile = Join-Path $script:WORK_TMP 'completion.expected'
    try {
        [IO.File]::WriteAllText($compExpectedFile, ($completionText + "`n"), (New-Object System.Text.UTF8Encoding($true)))
    } catch { Die '生成补全内容失败。' }

    # ── 工作目录 ──
    $fromArg = ($argPath -ne '')
    $workdir = ''
    $workdirCreated = 'no'
    while ($true) {
        if ($fromArg) {
            $p = $argPath
        } else {
            Ask-Line '请输入 SSHFleet 工作目录的绝对路径：'
            $p = $script:ASK_ANSWER
            if ($p -eq '') {
                Say '路径不能为空，请重新输入。'
                continue
            }
        }
        if (-not (Test-AbsPath $p)) {
            $msg = "「$p」不是绝对路径，请写以盘符（如 C:\）或 \\服务器\共享 开头的完整路径。"
            if ($fromArg) { Die $msg } else { Say $msg; continue }
        }
        $exists = Test-Path -LiteralPath $p
        if ($exists) {
            if (-not (Test-Path -LiteralPath $p -PathType Container)) {
                $msg = "「$p」不是目录。"
                if ($fromArg) { Die $msg } else { Say $msg; continue }
            }
            $rp = Get-NormPath $p
            if ($rp.ToLowerInvariant() -eq $script:PKG_DIR.ToLowerInvariant()) {
                Die '目标目录是安装包解压出来的目录本身。把工作区放在包里，下一次解压或升级会覆盖你的配置。请先把包解压到别处，再把脚本指到真正的工作目录。'
            }
            if (-not (Test-DirWritable $rp)) { Perm-Die $rp }
            $workdir = $rp
            $workdirCreated = 'no'
            break
        } else {
            $rp = Get-NormPath $p
            if ($rp.ToLowerInvariant() -eq $script:PKG_DIR.ToLowerInvariant()) {
                Die '目标目录是安装包解压出来的目录本身。把工作区放在包里，下一次解压或升级会覆盖你的配置。请先把包解压到别处，再把脚本指到真正的工作目录。'
            }
            if (-not (Ask-Yn "路径 $rp 不存在。是要把它新建为 SSHFleet 的工作目录吗？只会建这一个目录。[y/N]" 'n')) {
                if ($fromArg) {
                    Say "未新建 $rp，已退出。"
                    exit 1
                } else {
                    Say '请重新输入工作目录的绝对路径。'
                    continue
                }
            }
            $anc = Get-NearestExistingDir $rp
            if ($anc -eq '' -or -not (Test-DirWritable $anc)) { Perm-Die $anc }
            $workdir = $rp
            $workdirCreated = 'yes'
            break
        }
    }

    # ── 首次安装还是升级 ──
    $mode = 'update'
    if (-not (Test-Path -LiteralPath (Join-Path $workdir 'config\SSHFleet.conf') -PathType Leaf)) {
        $mode = 'install'
        if (-not (Ask-Yn "$workdir 里没有发现已有配置（config\SSHFleet.conf），将按首次安装处理：拷入新版配置、安装程序、配置命令补全。继续？[y/N]" 'n')) {
            Cancel-Exit
        }
    }

    # ── 程序装到哪里 ──
    $oldPrograms = Get-OldPrograms
    $binDest = ''
    $binScope = 'none'
    $pathEntry = ''
    if ($oldPrograms.Count -eq 1) {
        if (Ask-Yn "检测到旧版程序在 $($oldPrograms[0].Path)，本次继续装到这个位置吗？[Y/n]" 'y') {
            $binDest = $oldPrograms[0].Real
        }
    } elseif ($oldPrograms.Count -gt 1) {
        Say '检测到多处旧版程序：'
        $i = 1
        foreach ($op in $oldPrograms) { Say "  $i) $($op.Path)"; $i++ }
        $otherChoice = $i
        Say "  $i) 都不沿用，另选位置"
        while ($true) {
            Ask-Line "请输入编号（1-$otherChoice）："
            $ans = $script:ASK_ANSWER
            $num = 0
            if ([int]::TryParse($ans, [ref]$num) -and $num -ge 1 -and $num -le $otherChoice) {
                if ($num -eq $otherChoice) { break }
                $binDest = $oldPrograms[$num - 1].Real
                break
            }
            Say "请输入 1 到 $otherChoice 之间的编号。"
        }
    }

    $binDir = ''
    if ($binDest -eq '') {
        Say '程序装到哪里？'
        Say '  1) 仅当前账号   %LOCALAPPDATA%\Programs\SSHFleet，并把该目录加进用户级 PATH（不需要管理员）'
        Say '  2) 所有账号     %ProgramFiles%\SSHFleet，并把该目录加进系统级 PATH（需要管理员）'
        Say '  3) 自己指定目录  不动 PATH，只在装完后提示怎么自己加'
        while ($true) {
            Ask-Line '请输入 1、2 或 3：'
            $ans = $script:ASK_ANSWER
            if ($ans -eq '1') {
                $binDir = Join-Path $script:LOCAL_APPDATA 'Programs\SSHFleet'
                $binScope = 'user'
                $pathEntry = '%LOCALAPPDATA%\Programs\SSHFleet'
                break
            } elseif ($ans -eq '2') {
                $binDir = Join-Path $script:PROGRAM_FILES 'SSHFleet'
                $binScope = 'machine'
                $pathEntry = '%ProgramFiles%\SSHFleet'
                break
            } elseif ($ans -eq '3') {
                while ($true) {
                    Ask-Line '请输入程序所在目录的绝对路径（须已存在）：'
                    $d = $script:ASK_ANSWER
                    if (-not (Test-AbsPath $d)) {
                        Say "「$d」不是绝对路径，请重新输入："
                        continue
                    }
                    if (-not (Test-Path -LiteralPath $d -PathType Container)) {
                        Say "「$d」不存在或不是目录，请重新输入："
                        continue
                    }
                    $binDir = Get-NormPath $d
                    break
                }
                $binScope = 'none'
                break
            } else {
                Say '请输入 1、2 或 3。'
            }
        }
        $binDest = Join-Path $binDir $script:EXE
    } else {
        $binDir = [IO.Path]::GetDirectoryName($binDest)
        $userBin = Join-Path $script:LOCAL_APPDATA 'Programs\SSHFleet\SSHFleet.exe'
        $machineBin = Join-Path $script:PROGRAM_FILES 'SSHFleet\SSHFleet.exe'
        if ((Test-PathEq $binDir (Join-Path $script:LOCAL_APPDATA 'Programs\SSHFleet')) -and $binDest.ToLowerInvariant() -eq $userBin.ToLowerInvariant()) {
            $binScope = 'user'; $pathEntry = '%LOCALAPPDATA%\Programs\SSHFleet'
        } elseif ($binDest.ToLowerInvariant() -eq $machineBin.ToLowerInvariant()) {
            $binScope = 'machine'; $pathEntry = '%ProgramFiles%\SSHFleet'
        } else {
            $binScope = 'none'
        }
    }
    $binDest = Get-NormPath $binDest
    $binDir = Get-NormPath $binDir

    # ── 权限：程序与 PATH 落点 ──
    if ($binScope -eq 'machine' -and -not (Test-Admin)) {
        Die '选「所有账号」需要管理员权限：请以管理员身份重新打开 PowerShell 再运行本脚本。'
    }
    if (Test-Path -LiteralPath $binDir -PathType Container) {
        if (-not (Test-DirWritable $binDir)) { Perm-Die $binDir }
        if ((Test-Path -LiteralPath $binDest -PathType Leaf) -and -not (Test-FileWritable $binDest)) { Perm-Die $binDest }
    } else {
        if (-not (Test-DirOrAncestorWritable $binDir)) { Perm-Die (Get-NearestExistingDir $binDir) }
    }
    $pathAddPlan = $false
    if ($binScope -ne 'none') {
        $rawPath = Read-PathRaw $binScope
        if (-not (Test-PathHasEntry $rawPath $pathEntry $binDir)) {
            $pathAddPlan = $true
            if (-not (Test-PathTargetWritable $binScope)) {
                if ($binScope -eq 'machine') {
                    Die "当前账号（$($script:USER_NAME)）对系统 PATH 没有写权限：请以管理员身份重新打开 PowerShell 再运行本脚本。"
                }
                if ($script:SYSROOT) { Perm-Die (Get-NearestExistingDir ([IO.Path]::GetDirectoryName($script:USER_PATH_FILE))) }
                Die "当前账号（$($script:USER_NAME)）对用户级 PATH 没有写权限：请以管理员身份重新打开 PowerShell，或换一个有权限的目录。"
            }
        }
    }
    $binExisted = 'no'
    if (Test-Path -LiteralPath $binDest -PathType Leaf) { $binExisted = 'yes' }

    # 别处还有旧程序：问一句要不要挪走
    $moveOldOrig = New-Object System.Collections.ArrayList
    $moveOld = 'no'
    foreach ($op in $oldPrograms) {
        if ($op.Real.ToLowerInvariant() -ne $binDest.ToLowerInvariant()) { [void]$moveOldOrig.Add($op.Path) }
    }
    if ($moveOldOrig.Count -gt 0) {
        Say '以下位置还有旧版本程序：'
        foreach ($op in $moveOldOrig) { Say "  $op" }
        if (Ask-Yn '要不要移进本次备份（免得 PATH 里新旧并存）？[y/N]' 'n') { $moveOld = 'yes' }
    }

    # ── 文档 ──
    $docsUpdate = 'no'
    if (Ask-Yn '是否更新文档与手册（docs\、README.md、CHANGELOG.md）？[y/N]' 'n') { $docsUpdate = 'yes' }
    $docFiles = New-Object System.Collections.ArrayList
    $docsDir = Join-Path $script:PKG_DIR 'docs'
    if (Test-Path -LiteralPath $docsDir -PathType Container) {
        foreach ($f in @(Get-ChildItem -LiteralPath $docsDir -File -ErrorAction SilentlyContinue)) {
            if ($f.Name -match '^[0-9]-.*\.md$') { [void]$docFiles.Add('docs\' + $f.Name) }
        }
    }
    [void]$docFiles.Add('README.md')
    [void]$docFiles.Add('CHANGELOG.md')

    # ── 命令补全与 profile ──
    $profiles = Get-Profiles
    $compPath = Join-Path $binDir $script:COMP_FILE_NAME
    $compExists = Test-Path -LiteralPath $compPath -PathType Leaf
    $compSame = $false
    if ($compExists) { $compSame = (Test-FilesBytesEqual $compExpectedFile $compPath) }
    $profilesNeed = New-Object System.Collections.ArrayList
    foreach ($p in $profiles) {
        if (-not (Test-ProfileLinked $p.Path $compPath)) { [void]$profilesNeed.Add($p) }
    }
    $compAction = 'none'
    $profilesPlan = New-Object System.Collections.ArrayList
    $compLatest = $false
    if ($compExists -and $compSame -and $profilesNeed.Count -eq 0) {
        Say '命令补全已是最新，无需处理。'
        $compLatest = $true
    } elseif ($compExists) {
        Say '检测到旧版的命令补全：'
        if (-not $compSame) { Say "  $compPath" }
        foreach ($p in $profilesNeed) { Say "  $($p.Path)" }
        if (Ask-Yn '是否更新？[y/N]' 'n') {
            if (-not $compSame) { $compAction = 'updated' }
            foreach ($p in $profilesNeed) { [void]$profilesPlan.Add($p) }
        }
    } else {
        if (Ask-Yn '未检测到 SSHFleet 的命令补全（PowerShell），是否安装？[y/N]' 'n') {
            $compAction = 'installed'
            foreach ($p in $profilesNeed) { [void]$profilesPlan.Add($p) }
        }
    }
    if ($compAction -ne 'none') {
        if (Test-Path -LiteralPath $binDir -PathType Container) {
            if (-not (Test-DirWritable $binDir)) { Perm-Die $binDir }
        } elseif (-not (Test-DirOrAncestorWritable $binDir)) {
            Perm-Die (Get-NearestExistingDir $binDir)
        }
    }
    foreach ($p in $profilesPlan) {
        $pp = [string]$p.Path
        if (Test-Path -LiteralPath $pp -PathType Leaf) {
            if (-not (Test-FileWritable $pp)) { Perm-Die $pp }
        } else {
            $pd = [IO.Path]::GetDirectoryName($pp)
            if (-not (Test-DirOrAncestorWritable $pd)) { Perm-Die (Get-NearestExistingDir $pd) }
        }
    }

    # ── 要改的目标都先验可写 ──
    if ($workdirCreated -eq 'no') {
        $cfgDir = Join-Path $workdir 'config'
        if (Test-Path -LiteralPath $cfgDir -PathType Container) {
            if (-not (Test-DirWritable $cfgDir)) { Perm-Die $cfgDir }
        } else {
            if (-not (Test-DirWritable $workdir)) { Perm-Die $workdir }
        }
        if ($docsUpdate -eq 'yes') {
            $wdDocs = Join-Path $workdir 'docs'
            if (Test-Path -LiteralPath $wdDocs -PathType Container) {
                if (-not (Test-DirWritable $wdDocs)) { Perm-Die $wdDocs }
            } else {
                if (-not (Test-DirWritable $workdir)) { Perm-Die $workdir }
            }
            if (-not (Test-DirWritable $workdir)) { Perm-Die $workdir }
        }
        if ((Test-Path -LiteralPath (Join-Path $workdir '.sshfleet-baseline.conf') -PathType Leaf) -and -not (Test-DirWritable $workdir)) {
            Perm-Die $workdir
        }
    }

    # ── 合并配置（升级时先在临时目录算出结果） ──
    $mergedFile = Join-Path $script:WORK_TMP 'merged.conf'
    $mergeReport = Join-Path $script:WORK_TMP 'merge-report.txt'
    if ($mode -eq 'update') {
        $baseFile = ''
        $wdBase = Join-Path $workdir '.sshfleet-baseline.conf'
        if (Test-Path -LiteralPath $wdBase -PathType Leaf) { $baseFile = $wdBase }
        if (-not (Merge-Config (Join-Path $workdir 'config\SSHFleet.conf') $baseFile (Join-Path $script:PKG_DIR 'config\SSHFleet.conf') $mergedFile $mergeReport)) {
            Say '配置合并失败，未做任何改动。'
            exit 1
        }
    }

    $S = $script:S
    $S['WORKDIR'] = $workdir
    $S['WORKDIR_CREATED'] = $workdirCreated
    $S['MODE'] = $mode
    $S['BIN_DIR'] = $binDir
    $S['BIN_DEST'] = $binDest
    $S['BIN_EXISTED'] = $binExisted
    $S['PATH_SCOPE'] = $binScope
    $S['PATH_ENTRY'] = $pathEntry
    $S['PATH_ADD_PLAN'] = $pathAddPlan
    $S['PATH_CHANGED'] = 'no'
    $S['MOVE_OLD'] = $moveOld
    $S['MOVE_OLD_ORIG'] = $moveOldOrig
    $S['DOCS_UPDATE'] = $docsUpdate
    $S['DOC_FILES'] = $docFiles
    $S['DOC_BACKED'] = 'no'
    $S['COMP_FILE_PATH'] = $compPath
    $S['COMP_FILE_ACTION'] = $compAction
    $S['COMP_LATEST'] = $compLatest
    $S['PROFILES_PLAN'] = $profilesPlan
    $S['MERGE_REPORT'] = $mergeReport
    $S['KW_MSGS'] = New-Object System.Collections.ArrayList
    $S['BACKUP_DIR'] = ''

    # ── 要不要建备份目录 ──
    $now = Get-Date -Format 'yyyy-MM-dd_HHmmss'
    $backupDir = ''
    if (Need-Backup) {
        $candidate = Join-Path $workdir "backup\$now"
        $n = 2
        while (Test-Path -LiteralPath $candidate) {
            $candidate = Join-Path $workdir "backup\$now-$n"
            $n++
        }
        $backupDir = $candidate
    }
    $S['BACKUP_DIR'] = $backupDir

    # ── 写记录文件（动手前） ──
    $cwdAbs = (Get-Location).Path
    $recName = "SSHFleet-安装更新记录-$now.txt"
    $recPath = Join-Path $cwdAbs $recName
    $recTry = 2
    while (Test-Path -LiteralPath $recPath) {
        $recPath = Join-Path $cwdAbs ("SSHFleet-安装更新记录-$now-$recTry.txt")
        $recTry++
    }
    try {
        $fs = [IO.File]::Open($recPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        $fs.Close()
    } catch {
        Die "当前目录 $cwdAbs 写不了记录文件：换一个有写权限的目录再运行本脚本（先 cd 过去），本次未做任何改动。"
    }
    $script:RECORD_FILE = $recPath
    Reset-Record
    $initKeys = [ordered]@{
        ACTION = $mode; TIME = $now; PKG_DIR = $script:PKG_DIR; WORKDIR = $workdir
        WORKDIR_CREATED = $workdirCreated; BACKUP_DIR = $backupDir; BIN_DEST = $binDest
        BIN_EXISTED = $binExisted; BIN_BACKUP = ''; MOVE_OLD = $moveOld; OTHER_OLD_COUNT = '0'
        DOCS_UPDATE = $docsUpdate; DOC_COUNT = '0'; CFG_COUNT = '0'
        COMP_FILE_PATH = $compPath; COMP_FILE_STATE = 'none'; COMP_FILE_BACKUP = ''
        PROFILE_COUNT = '0'
        PATH_SCOPE = $binScope; PATH_ENTRY = $pathEntry; PATH_CHANGED = 'no'
        BASELINE_PATH = (Join-Path $workdir '.sshfleet-baseline.conf'); BASELINE_BEFORE = ''; BASELINE_WRITTEN = 'no'
        SELFCHECK = 'skipped'; ROLLED_BACK = '0'; CREATED_DIRS_COUNT = '0'
    }
    foreach ($k in $initKeys.Keys) { $script:REC[$k] = [string]$initKeys[$k]; [void]$script:REC_ORDER.Add($k) }
    foreach ($st in $script:RB_STEPS) { $script:REC["RB_$st"] = 'todo'; [void]$script:REC_ORDER.Add("RB_$st") }
    if (-not (Save-Record)) { Die "写不了记录文件 $recPath，本次未做任何改动。" }

    Apply-All
}

$script:ARGV = @($args)
try {
    Main
} finally {
    if ($script:WORK_TMP -and (Test-Path -LiteralPath $script:WORK_TMP)) {
        Remove-Item -LiteralPath $script:WORK_TMP -Recurse -Force -ErrorAction SilentlyContinue
    }
}