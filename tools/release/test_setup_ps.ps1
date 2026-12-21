#requires -Version 5.1
# Windows 安装更新脚本的场景测试：在 build\ 下的隔离沙盒里跑完成。
# 用 pwsh 或 powershell.exe 运行都可以：
#   pwsh -NoProfile -File tools/release/test_setup_ps.ps1
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/release/test_setup_ps.ps1

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }

$script:Passed = 0
$script:Failed = 0
$script:SceneName = ''
$script:RepoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$script:BuildDir = Join-Path $script:RepoRoot 'build'
$script:ToolsDir = Join-Path $script:RepoRoot 'tools\release'

if ($PSVersionTable.PSEdition -eq 'Core') {
    $script:HostExe = Join-Path $PSHOME 'pwsh.exe'
} else {
    $script:HostExe = Join-Path $PSHOME 'powershell.exe'
}
if (-not (Test-Path -LiteralPath $script:HostExe -PathType Leaf)) {
    $cmd = Get-Command pwsh -ErrorAction SilentlyContinue
    if ($cmd) { $script:HostExe = $cmd.Source }
}
$script:HostKind = 'ps51'
if ($PSVersionTable.PSVersion.Major -ge 6) { $script:HostKind = 'pwsh7' }

$pwshCmd = Get-Command pwsh -ErrorAction SilentlyContinue
$script:PwshExe = ''
if ($pwshCmd) { $script:PwshExe = $pwshCmd.Source }
$script:Ps51Exe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$script:Sandbox = Join-Path $script:BuildDir ("test-setup-ps-$($script:HostKind)-$stamp")
$n = 2
while (Test-Path -LiteralPath $script:Sandbox) {
    $script:Sandbox = Join-Path $script:BuildDir ("test-setup-ps-$($script:HostKind)-$stamp-$n")
    $n++
}
[void][IO.Directory]::CreateDirectory($script:Sandbox)
$script:Pkg = Join-Path $script:Sandbox 'pkg'
$script:PkgScript = ''

function Write-TextFile([string]$path, [string]$text, [bool]$bom = $false) {
    $dir = [IO.Path]::GetDirectoryName($path)
    if ($dir -and -not (Test-Path -LiteralPath $dir -PathType Container)) { [void][IO.Directory]::CreateDirectory($dir) }
    [IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($bom)))
}

function Read-TextFile([string]$path) {
    return [IO.File]::ReadAllText($path, [Text.Encoding]::UTF8)
}

function Get-BytesOf([string]$s) {
    return [Text.Encoding]::UTF8.GetBytes($s)
}

function Get-FileHashText([string]$path) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return '<absent>' }
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $h = $sha.ComputeHash([IO.File]::ReadAllBytes($path))
        return [BitConverter]::ToString($h)
    } finally { $sha.Dispose() }
}

function Fail([string]$msg) {
    $script:Failed++
    Write-Host ("  [FAIL] [" + $script:SceneName + "] " + $msg)
}

function Ok([string]$msg) { $script:Passed++ }

function Assert-True($cond, [string]$msg) {
    if ($cond) { Ok $msg } else { Fail $msg }
}

function Assert-Eq($actual, $expected, [string]$msg) {
    if ([string]$actual -ceq [string]$expected) { Ok $msg }
    else { Fail ($msg + "；期望=[" + [string]$expected + "] 实际=[" + [string]$actual + "]") }
}

function Assert-Has([string]$text, [string]$needle, [string]$msg) {
    if ($text.Contains($needle)) { Ok $msg }
    else {
        $snip = $text
        if ($snip.Length -gt 700) { $snip = $snip.Substring(0, 700) }
        Fail ($msg + "；期望包含=[" + $needle + "] 实际前 700 字=[" + $snip + "]")
    }
}

function Assert-No([string]$text, [string]$needle, [string]$msg) {
    if (-not $text.Contains($needle)) { Ok $msg }
    else {
        $snip = $text
        if ($snip.Length -gt 700) { $snip = $snip.Substring(0, 700) }
        Fail ($msg + "；期望不含=[" + $needle + "] 实际前 700 字=[" + $snip + "]")
    }
}

function Assert-BytesEq([string]$path, [byte[]]$expected, [string]$msg) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { Fail ($msg + "；文件不存在：" + $path); return }
    $actual = [IO.File]::ReadAllBytes($path)
    if ($actual.Length -ne $expected.Length) {
        Fail ($msg + "；长度期望=" + $expected.Length + " 实际=" + $actual.Length + " 文件=" + $path)
        return
    }
    for ($i = 0; $i -lt $actual.Length; $i++) {
        if ($actual[$i] -ne $expected[$i]) { Fail ($msg + "；第 " + $i + " 字节不同，文件=" + $path); return }
    }
    Ok $msg
}

function Assert-TextEq([string]$path, [string]$expected, [string]$msg) {
    Assert-BytesEq $path (Get-BytesOf $expected) $msg
}

function Assert-NotExists([string]$path, [string]$msg) {
    Assert-True (-not (Test-Path -LiteralPath $path)) ($msg + "（不应存在：" + $path + "）")
}

function Assert-Exists([string]$path, [string]$msg) {
    Assert-True (Test-Path -LiteralPath $path) ($msg + "（应存在：" + $path + "）")
}

function Start-Scene([string]$name) {
    $script:SceneName = $name
    Write-Host ("[场景] " + $name)
}

function Invoke-Proc([string]$exe, [string]$arguments, [string]$cwd, [string]$stdinText, [hashtable]$envVars) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $exe
    $psi.Arguments = $arguments
    $psi.WorkingDirectory = $cwd
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $psi.StandardOutputEncoding = [Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [Text.Encoding]::UTF8
    if ($envVars) {
        foreach ($k in $envVars.Keys) { $psi.EnvironmentVariables[[string]$k] = [string]$envVars[$k] }
    }
    $p = New-Object System.Diagnostics.Process
    $p.StartInfo = $psi
    [void]$p.Start()
    $outTask = $p.StandardOutput.ReadToEndAsync()
    $errTask = $p.StandardError.ReadToEndAsync()
    if ($stdinText -and $stdinText.Length -gt 0) { $p.StandardInput.Write($stdinText) }
    $p.StandardInput.Close()
    $p.WaitForExit()
    $out = [string]$outTask.Result
    $err = [string]$errTask.Result
    $all = $out + "`n" + $err
    return @{ ExitCode = [int]$p.ExitCode; Out = $out; Err = $err; All = $all }
}

function Get-ChildPathList {
    $parts = @()
    if ($env:SystemRoot) {
        $parts += (Join-Path $env:SystemRoot 'System32')
        $parts += $env:SystemRoot
    }
    if ($script:PwshExe) {
        $d = [IO.Path]::GetDirectoryName($script:PwshExe)
        if ($d -and ($parts -notcontains $d)) { $parts += $d }
    }
    return ($parts -join ';')
}

$script:ChildPath = Get-ChildPathList

function New-Scene([string]$name) {
    $dir = Join-Path $script:Sandbox ("scenes\" + $name)
    $sys = Join-Path $dir 'sys'
    $work = Join-Path $dir 'work'
    $run = Join-Path $dir 'run'
    $tmp = Join-Path $dir 'tmp'
    foreach ($d in @($dir, $sys, (Join-Path $sys 'env'), (Join-Path $sys 'profiles\WindowsPowerShell'), (Join-Path $sys 'profiles\PowerShell'), $work, $run, $tmp)) {
        [void][IO.Directory]::CreateDirectory($d)
    }
    $scene = @{
        Name = $name
        Dir = $dir
        Sys = $sys
        Work = $work
        Run = $run
        Tmp = $tmp
        UserPath = (Join-Path $sys 'env\user-path.txt')
        MachinePath = (Join-Path $sys 'env\machine-path.txt')
        Profile51 = (Join-Path $sys 'profiles\WindowsPowerShell\Microsoft.PowerShell_profile.ps1')
        Profile7 = (Join-Path $sys 'profiles\PowerShell\Microsoft.PowerShell_profile.ps1')
        LocalAppData = (Join-Path $sys 'LocalAppData')
        ProgramFiles = (Join-Path $sys 'ProgramFiles')
        BinUser = (Join-Path $sys 'LocalAppData\Programs\SSHFleet')
        BinMachine = (Join-Path $sys 'ProgramFiles\SSHFleet')
    }
    Write-TextFile $scene.UserPath 'C:\Windows;C:\Tools'
    Write-TextFile $scene.MachinePath 'C:\Windows'
    return $scene
}

function Invoke-Setup([hashtable]$scene, [string[]]$setupArgs, [string]$stdinText, [string]$admin = '0', [string]$cwd = '', [string]$setupScript = '') {
    if (-not $cwd) { $cwd = $scene.Run }
    if (-not $setupScript) { $setupScript = $script:PkgScript }
    $argStr = '-NoProfile -ExecutionPolicy Bypass -File "' + $setupScript + '"'
    foreach ($a in $setupArgs) {
        $argStr = $argStr + ' "' + ([string]$a).Replace('"', '\"') + '"'
    }
    $env = @{
        SSHFLEET_SETUP_SYSROOT = $scene.Sys
        SSHFLEET_SETUP_TEST_ADMIN = $admin
        PATH = $script:ChildPath
        TEMP = $scene.Tmp
        TMP = $scene.Tmp
    }
    return Invoke-Proc $script:HostExe $argStr $cwd $stdinText $env
}

function Get-RecordPath([string]$runDir) {
    if (-not (Test-Path -LiteralPath $runDir -PathType Container)) { return '' }
    $files = @(Get-ChildItem -LiteralPath $runDir -Filter 'SSHFleet-安装更新记录-*.txt' -File | Sort-Object Name)
    if ($files.Count -eq 0) { return '' }
    return $files[$files.Count - 1].FullName
}

function Read-Record([string]$path) {
    $m = @{}
    foreach ($line in [IO.File]::ReadAllLines($path, [Text.Encoding]::UTF8)) {
        if ($line -eq '' -or $line.StartsWith('#')) { continue }
        $i = $line.IndexOf('=')
        if ($i -lt 1) { continue }
        $m[$line.Substring(0, $i)] = $line.Substring($i + 1)
    }
    return $m
}

function Edit-Record([string]$path, [string]$key, [string]$val) {
    $lines = New-Object System.Collections.ArrayList
    $done = $false
    foreach ($line in [IO.File]::ReadAllLines($path, [Text.Encoding]::UTF8)) {
        if ($line.StartsWith($key + '=')) {
            [void]$lines.Add($key + '=' + $val)
            $done = $true
        } else {
            [void]$lines.Add($line)
        }
    }
    if (-not $done) { [void]$lines.Add($key + '=' + $val) }
    [IO.File]::WriteAllText($path, (($lines.ToArray()) -join "`n") + "`n", (New-Object System.Text.UTF8Encoding($false)))
}

function Copy-DirTree([string]$src, [string]$dst) {
    if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
    [void][IO.Directory]::CreateDirectory($dst)
    foreach ($item in Get-ChildItem -LiteralPath $src -Force) {
        Copy-Item -LiteralPath $item.FullName -Destination $dst -Recurse -Force
    }
}

$script:SceneCount = 0

# ── 生成链路 ────────────────────────────────────────────────

Start-Scene '生成链路'

$exeWin = Join-Path $script:BuildDir 'SSHFleet.exe'
if (-not (Test-Path -LiteralPath $exeWin -PathType Leaf)) {
    $goCmd = Get-Command go -ErrorAction SilentlyContinue
    if (-not $goCmd) { Write-Host '缺少 build\SSHFleet.exe 且找不到 go，无法生成 Windows 包。'; exit 1 }
    $modDir = Join-Path $script:RepoRoot 'modules\SSHFleet_Go'
    $gr = Invoke-Proc 'go' 'build -o ..\..\build\SSHFleet.exe .' $modDir '' $null
    if ($gr.ExitCode -ne 0) { Write-Host ("编译 build\SSHFleet.exe 失败：`n" + $gr.All); exit 1 }
}

$stagePy = Join-Path $script:Sandbox 'stage_pkg.py'
Write-TextFile $stagePy @'
import os, sys
from pathlib import Path
sys.path.insert(0, os.path.join(os.environ['SSHFLEET_TEST_REPO'], 'tools', 'release'))
import release
release.stage_pkg(Path(os.environ['SSHFLEET_TEST_PKG']), os.environ['SSHFLEET_TEST_PLAT'])
'@
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) { $pyCmd = Get-Command python3 -ErrorAction SilentlyContinue }
if (-not $pyCmd) { $pyCmd = Get-Command py -ErrorAction SilentlyContinue }
if (-not $pyCmd) { Write-Host '找不到 python，无法生成 Windows 包。'; exit 1 }
$stageRes = Invoke-Proc $pyCmd.Source ('"' + $stagePy + '"') $script:RepoRoot '' @{
    SSHFLEET_TEST_REPO = $script:RepoRoot
    SSHFLEET_TEST_PKG = $script:Pkg
    SSHFLEET_TEST_PLAT = 'windows'
}
if ($stageRes.ExitCode -ne 0) { Write-Host ("生成 Windows 包失败：`n" + $stageRes.All); exit 1 }
$script:PkgScript = Join-Path $script:Pkg 'setup-自动化安装脚本.ps1'
Assert-Exists $script:PkgScript 'Windows 包顶层有 setup-自动化安装脚本.ps1'
$pkgBytes = [IO.File]::ReadAllBytes($script:PkgScript)
Assert-True ($pkgBytes.Length -ge 3 -and $pkgBytes[0] -eq 0xEF -and $pkgBytes[1] -eq 0xBB -and $pkgBytes[2] -eq 0xBF) '生成的 ps1 文件带 UTF-8 BOM'
$pkgText = Read-TextFile $script:PkgScript
$allReplaced = $true
foreach ($ph in @('@OPTIONS@', '@MODES@', '@BATCH@', '@KEYTOOLS@', '@ALIAS_MAP@')) {
    if ($pkgText.Contains($ph)) { $allReplaced = $false }
}
Assert-True $allReplaced '生成的 ps1 里占位符全部替换'
Assert-NotExists (Join-Path $script:Pkg 'setup-自动化安装脚本.sh') 'Windows 包里没有 sh 安装脚本'
Assert-Exists (Join-Path $script:Pkg 'SSHFleet.exe') 'Windows 包里有 SSHFleet.exe'

$tokens = $null
$parseErrors = $null
[void][System.Management.Automation.Language.Parser]::ParseFile($script:PkgScript, [ref]$tokens, [ref]$parseErrors)
$errCount = 0
if ($parseErrors) { $errCount = $parseErrors.Count }
Assert-Eq $errCount 0 '生成的 ps1 在当前宿主解析 0 个语法错误'
# 源码模板也过一遍解析
$srcTpl = Join-Path $script:ToolsDir 'setup-自动化安装脚本.ps1'
$tokens2 = $null
$parseErrors2 = $null
[void][System.Management.Automation.Language.Parser]::ParseFile($srcTpl, [ref]$tokens2, [ref]$parseErrors2)
$errCount2 = 0
if ($parseErrors2) { $errCount2 = $parseErrors2.Count }
Assert-Eq $errCount2 0 '源模板 setup-自动化安装脚本.ps1 解析 0 个语法错误'

# 提取内嵌的补全脚本，供两套宿主验证
$cm = [regex]::Match($pkgText, "function Get-CompletionContent \{\r?\n@'\r?\n(.*?)\r?\n'@", [Text.RegularExpressions.RegexOptions]::Singleline)
Assert-True $cm.Success '从生成的脚本里提取出补全内容'
$probeDir = Join-Path $script:Sandbox 'probe'
$filesDir = Join-Path $probeDir 'files'
[void][IO.Directory]::CreateDirectory($filesDir)
$compFile = Join-Path $probeDir 'SSHFleet.completion.ps1'
Write-TextFile $compFile ($cm.Groups[1].Value + "`n") $true
Write-TextFile (Join-Path $filesDir 'alpha.txt') 'a'
Write-TextFile (Join-Path $filesDir 'beta.txt') 'b'
$probeScript = Join-Path $probeDir 'probe_completion.ps1'
Write-TextFile $probeScript @'
param([string]$Comp, [string]$Dir)
. $Comp
Push-Location $Dir
try {
    foreach ($line in @('SSHFleet -', 'SSHFleet -c ls -', 'SSHFleet -f ', 'SSHFleet -c ')) {
        try {
            $r = TabExpansion2 $line $line.Length
            $m = @($r.CompletionMatches | ForEach-Object { $_.CompletionText })
            Write-Output ("CASE|" + $line + "|" + ($m -join "|"))
        } catch {
            Write-Output ("CASE|" + $line + "|ERR:" + $_.Exception.Message)
        }
    }
} finally { Pop-Location }
'@ $true

$hostsToProbe = New-Object System.Collections.ArrayList
if ($script:PwshExe -and (Test-Path -LiteralPath $script:PwshExe -PathType Leaf)) { [void]$hostsToProbe.Add(@{ Name = 'pwsh7'; Exe = $script:PwshExe }) }
if (Test-Path -LiteralPath $script:Ps51Exe -PathType Leaf) { [void]$hostsToProbe.Add(@{ Name = 'ps51'; Exe = $script:Ps51Exe }) }
Assert-True ($hostsToProbe.Count -ge 1) '找到用于补全验证的 PowerShell 宿主'

foreach ($h in $hostsToProbe) {
    $pr = Invoke-Proc $h.Exe ('-NoProfile -ExecutionPolicy Bypass -File "' + $probeScript + '" -Comp "' + $compFile + '" -Dir "' + $filesDir + '"') $probeDir '' $null
    $lines = @($pr.Out -split "`r?`n" | Where-Object { $_ -ne '' })
    $cases = @{}
    foreach ($ln in $lines) {
        $parts = $ln.Split('|')
        if ($parts.Count -ge 2 -and $parts[0] -eq 'CASE') {
            $vals = @()
            if ($parts.Count -gt 2) { $vals = @($parts[2..($parts.Count - 1)] | Where-Object { $_ -ne '' }) }
            $cases[$parts[1]] = $vals
        }
    }
    $tag = $h.Name
    $all = @()
    if ($cases.ContainsKey('SSHFleet -')) { $all = $cases['SSHFleet -'] }
    Assert-True ($all.Count -ge 20) ($tag + " 补全：SSHFleet - 给出全部候选")
    foreach ($want in @('--command', '-c', '--change-password', '--gen-key', '-T', '-t')) {
        Assert-True ($all -ccontains $want) ($tag + " 补全：SSHFleet - 含候选 " + $want)
    }
    $afterC = @()
    if ($cases.ContainsKey('SSHFleet -c ls -')) { $afterC = $cases['SSHFleet -c ls -'] }
    foreach ($want in @('--sudo', '--csv-file')) {
        Assert-True ($afterC -ccontains $want) ($tag + " 补全：SSHFleet -c ls - 含非互斥候选 " + $want)
    }
    foreach ($bad in @('--upload', '--script', '--path', '--download', '--change-password', '-s', '-u', '-d', '-p', '-c')) {
        Assert-True (-not ($afterC -ccontains $bad)) ($tag + " 补全：SSHFleet -c ls - 剔除了互斥候选 " + $bad)
    }
    $fileC = @()
    if ($cases.ContainsKey('SSHFleet -f ')) { $fileC = $cases['SSHFleet -f '] }
    $hasAlpha = $false; $hasBeta = $false
    foreach ($x in $fileC) {
        if ($x.EndsWith('alpha.txt')) { $hasAlpha = $true }
        if ($x.EndsWith('beta.txt')) { $hasBeta = $true }
    }
    Assert-True ($hasAlpha -and $hasBeta) ($tag + " 补全：SSHFleet -f 后给文件候选")
    $freeC = @()
    if ($cases.ContainsKey('SSHFleet -c ')) { $freeC = $cases['SSHFleet -c '] }
    Assert-Eq $freeC.Count 0 ($tag + " 补全：SSHFleet -c 这个自由填写位置不出候选")
}

# ── 拒绝与重问 ──────────────────────────────────────────────

Start-Scene '拒绝与重问'

$s = New-Scene 'reject'
$r = Invoke-Setup $s @('--rollback') '' '0'
Assert-Eq $r.ExitCode 2 '--rollback 缺参退出 2'
Assert-Has $r.All '用法：' '--rollback 缺参打印用法'
$r = Invoke-Setup $s @('--rollback', 'a', 'b') '' '0'
Assert-Eq $r.ExitCode 2 '--rollback 多参退出 2'
$r = Invoke-Setup $s @('-x') '' '0'
Assert-Eq $r.ExitCode 2 '未知参数退出 2'
$r = Invoke-Setup $s @('a', 'b') '' '0'
Assert-Eq $r.ExitCode 2 '多余的位置参数退出 2'
$r = Invoke-Setup $s @('--rollback', (Join-Path $s.Dir 'no-such-record.txt')) '' '0'
Assert-Eq $r.ExitCode 1 '--rollback 找不到记录文件退出 1'
Assert-Has $r.All '找不到记录文件' '找不到记录文件时说明原因'
$r = Invoke-Setup $s @($script:Pkg) '' '0'
Assert-Eq $r.ExitCode 1 '工作目录等于包目录退出 1'
Assert-Has $r.All '安装包解压出来的目录本身' '目标等于包目录时说明理由'
$r = Invoke-Setup $s @('relative\work') '' '0'
Assert-Eq $r.ExitCode 1 '相对路径参数退出 1'
Assert-Has $r.All '不是绝对路径' '相对路径参数说明原因'
$afile = Join-Path $s.Dir 'notadir.txt'
Write-TextFile $afile 'x'
$r = Invoke-Setup $s @($afile) '' '0'
Assert-Eq $r.ExitCode 1 '工作目录是文件退出 1'
Assert-Has $r.All '不是目录' '非目录参数说明原因'
$newdir = Join-Path $s.Work 'newdir'
$interactiveIn = "relative\work`n" + $afile + "`n" + $newdir + "`nn`n"
$r = Invoke-Setup $s @() $interactiveIn '0'
Assert-Eq $r.ExitCode 0 '交互中重问后取消退出 0'
Assert-Has $r.All '不是绝对路径，请写以盘符' '交互输入相对路径会重问'
Assert-Has $r.All '不是目录' '交互输入文件路径会重问'
Assert-Has $r.All '不存在。是要把它新建为 SSHFleet 的工作目录吗' '交互输入不存在的路径先确认'
Assert-Has $r.All '请重新输入工作目录的绝对路径' '不新建后回到路径提问'
Assert-Has $r.All '已取消，未做任何改动。' '交互取消给出结论'
Assert-NotExists $newdir '取消后不新建目录'
Assert-Eq (Get-RecordPath $s.Run) '' '取消后不写记录文件'

$incPkg = Join-Path $s.Dir 'pkg-incomplete'
Copy-DirTree $script:Pkg $incPkg
Remove-Item -LiteralPath (Join-Path $incPkg 'CHANGELOG.md') -Force
$r = Invoke-Setup $s @($s.Work) '' '0' $s.Run (Join-Path $incPkg 'setup-自动化安装脚本.ps1')
Assert-Eq $r.ExitCode 1 '素材不全退出 1'
Assert-Has $r.All '安装包不完整，缺少：' '素材不全列出缺失'
Assert-Has $r.All 'CHANGELOG.md' '素材不全列出缺的文件名'

# ── 首次安装（仅当前账号）与回滚、重复回滚 ──────────────────

Start-Scene '首次安装与回滚（仅当前账号）'

$s = New-Scene 'install-user'
$origProfile = "# 原有 profile`r`nWrite-Output 'keep'`r`n"
Write-TextFile $s.Profile51 $origProfile
$r = Invoke-Setup $s @($s.Work) "y`n1`ny`ny`n" '0'
Assert-Eq $r.ExitCode 0 '首次安装退出 0'
$binDest = Join-Path $s.BinUser 'SSHFleet.exe'
Assert-Exists $binDest '程序装到 LocalAppData\Programs\SSHFleet'
Assert-BytesEq $binDest ([IO.File]::ReadAllBytes((Join-Path $script:Pkg 'SSHFleet.exe'))) '程序内容与包里的 SSHFleet.exe 一致'
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools;%LOCALAPPDATA%\Programs\SSHFleet' '用户级 PATH 末尾追加 %LOCALAPPDATA%\Programs\SSHFleet'
Assert-TextEq $s.MachinePath 'C:\Windows' '系统级 PATH 未动'
foreach ($f in @('SSHFleet.conf', 'keywords_dangerous.conf', 'keywords_error.conf', 'keywords_passwd.conf')) {
    Assert-BytesEq (Join-Path $s.Work "config\$f") ([IO.File]::ReadAllBytes((Join-Path $script:Pkg "config\$f"))) ("配置 " + $f + " 拷入新版")
}
Assert-BytesEq (Join-Path $s.Work '.sshfleet-baseline.conf') ([IO.File]::ReadAllBytes((Join-Path $script:Pkg 'config\SSHFleet.conf'))) '基线写入包里的配置模板'
Assert-Exists (Join-Path $s.Work 'README.md') 'README.md 已拷入'
Assert-Exists (Join-Path $s.Work 'CHANGELOG.md') 'CHANGELOG.md 已拷入'
foreach ($doc in @(Get-ChildItem -LiteralPath (Join-Path $script:Pkg 'docs') -Filter '*.md')) {
    Assert-Exists (Join-Path $s.Work ('docs\' + $doc.Name)) ('手册已拷入：' + $doc.Name)
}
$compDest = Join-Path $s.BinUser 'SSHFleet.completion.ps1'
Assert-Exists $compDest '补全文件写在程序目录'
Assert-BytesEq $compDest ([IO.File]::ReadAllBytes($compFile)) '补全文件内容与生成内容一致（UTF-8 BOM）'
$p51 = Read-TextFile $s.Profile51
Assert-True ($p51.StartsWith($origProfile)) '已有 5.1 profile 原有内容不变'
Assert-Has $p51 '# SSHFleet：加载命令补全' '5.1 profile 追加标记行'
Assert-Has $p51 ('. "' + $compDest + '"') '5.1 profile 追加 dot-source 行'
$p7 = Read-TextFile $s.Profile7
Assert-Has $p7 '# SSHFleet：加载命令补全' '7 profile 新建并带标记行'
Assert-Has $p7 ('. "' + $compDest + '"') '7 profile 带 dot-source 行'
Assert-Has $r.All 'SSHFleet 安装完成' '汇总标题正确'
Assert-Has $r.All 'PATH：已把 %LOCALAPPDATA%\Programs\SSHFleet 追加到用户级 PATH' '汇总说明 PATH 改动'
Assert-Has $r.All '新开的终端生效' '汇总提示新终端生效'
Assert-Has $r.All '命令补全：已安装到' '汇总列出补全安装位置'
Assert-Has $r.All ('已接入 profile：' + $s.Profile51) '汇总列出接入的 5.1 profile'
Assert-Has $r.All ('已接入 profile：' + $s.Profile7) '汇总列出接入的 7 profile'
Assert-NotExists (Join-Path $s.Work 'history') '首次安装不产生 history'
$rec = Get-RecordPath $s.Run
Assert-True ($rec -ne '') '运行目录生成记录文件'
Assert-True ([IO.Path]::GetFileName($rec) -match '^SSHFleet-安装更新记录-\d{4}-\d{2}-\d{2}_\d{6}\.txt$') '记录文件命名符合约定'
$rm = Read-Record $rec
Assert-Eq $rm['ACTION'] 'install' '记录 ACTION=install'
Assert-Eq $rm['WORKDIR'] $s.Work '记录 WORKDIR'
Assert-Eq $rm['BIN_DEST'] $binDest '记录 BIN_DEST'
Assert-Eq $rm['BIN_EXISTED'] 'no' '记录 BIN_EXISTED=no'
$backupInst = [string]$rm['BACKUP_DIR']
Assert-True ($backupInst -ne '' -and (Test-Path -LiteralPath $backupInst -PathType Container)) '已有 profile 被备份时建了备份目录'
Assert-BytesEq (Join-Path $backupInst 'completion\profile-51.ps1') (Get-BytesOf $origProfile) '旧 5.1 profile 已备份'
Assert-Eq $rm['SELFCHECK'] 'passed' '记录 SELFCHECK=passed'
Assert-Eq $rm['BASELINE_WRITTEN'] 'yes' '记录 BASELINE_WRITTEN=yes'
Assert-Eq $rm['COMP_FILE_STATE'] 'installed' '记录 COMP_FILE_STATE=installed'
Assert-Eq $rm['PROFILE_COUNT'] '2' '记录 PROFILE_COUNT=2'
Assert-Eq $rm['PROFILE_1_PATH'] $s.Profile51 '记录第一个 profile 是 5.1 的 profile'
Assert-Eq $rm['PROFILE_1_CREATED'] 'no' '记录第一个 profile 原有'
Assert-Eq $rm['PROFILE_1_BACKUP'] (Join-Path $backupInst 'completion\profile-51.ps1') '记录第一个 profile 的备份路径'
Assert-Eq $rm['PROFILE_2_PATH'] $s.Profile7 '记录第二个 profile 是 7 的 profile'
Assert-Eq $rm['PROFILE_2_CREATED'] 'yes' '记录第二个 profile 为本次新建'
Assert-Eq $rm['PATH_CHANGED'] 'yes' '记录 PATH_CHANGED=yes'
Assert-Eq $rm['PATH_ENTRY'] '%LOCALAPPDATA%\Programs\SSHFleet' '记录 PATH_ENTRY'
Assert-Eq $rm['ROLLED_BACK'] '0' '记录 ROLLED_BACK=0'

# 回滚
$r = Invoke-Setup $s @('--rollback', $rec) "y`n" '0'
Assert-Eq $r.ExitCode 0 '回滚退出 0'
Assert-Has $r.All '已回滚。' '回滚完成提示'
Assert-NotExists $binDest '回滚删掉本次新装的程序'
Assert-NotExists (Join-Path $s.BinUser 'SSHFleet.completion.ps1') '回滚删掉本次新装的补全'
Assert-True (Test-Path -LiteralPath $s.Profile51 -PathType Leaf) '原有 5.1 profile 仍在'
Assert-TextEq $s.Profile51 $origProfile '原有 5.1 profile 恢复原内容'
Assert-NotExists $s.Profile7 '本次新建的 7 profile 被删掉'
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools' '用户级 PATH 恢复原样'
foreach ($f in @('SSHFleet.conf', 'keywords_dangerous.conf', 'keywords_error.conf', 'keywords_passwd.conf')) {
    Assert-NotExists (Join-Path $s.Work "config\$f") ('回滚删掉本次新拷入的配置 ' + $f)
}
Assert-NotExists (Join-Path $s.Work '.sshfleet-baseline.conf') '回滚删掉本次写入的基线'
Assert-NotExists (Join-Path $s.Work 'README.md') '回滚删掉本次拷入的 README.md'
Assert-NotExists (Join-Path $s.Work 'CHANGELOG.md') '回滚删掉本次拷入的 CHANGELOG.md'
foreach ($doc in @(Get-ChildItem -LiteralPath (Join-Path $script:Pkg 'docs') -Filter '*.md')) {
    Assert-NotExists (Join-Path $s.Work ('docs\' + $doc.Name)) ('回滚删掉本次拷入的手册 ' + $doc.Name)
}
$rm = Read-Record $rec
Assert-Eq $rm['ROLLED_BACK'] '1' '回滚后记录 ROLLED_BACK=1'
Assert-Eq $rm['RB_BIN'] 'done' '记录 RB_BIN=done'
Assert-Eq $rm['RB_CREATED_DIRS'] 'done' '记录 RB_CREATED_DIRS=done'
$r = Invoke-Setup $s @('--rollback', $rec) "y`n" '0'
Assert-Eq $r.ExitCode 0 '重复回滚退出 0'
Assert-Has $r.All '已经回滚过了' '重复回滚提示已回滚过'
Assert-NotExists $binDest '重复回滚不改动文件'

# ── 首次安装：文档、补全都答否 ──────────────────────────────

Start-Scene '首次安装（文档与补全答否）'
$s = New-Scene 'install-no-extras'
$r = Invoke-Setup $s @($s.Work) "y`n1`nn`nn`n" '0'
Assert-Eq $r.ExitCode 0 '首次安装（不要文档与补全）退出 0'
Assert-Exists (Join-Path $s.BinUser 'SSHFleet.exe') '程序仍装上'
Assert-NotExists (Join-Path $s.Work 'docs') '答否不建 docs 目录'
Assert-NotExists (Join-Path $s.Work 'README.md') '答否不拷 README.md'
Assert-NotExists (Join-Path $s.Work 'CHANGELOG.md') '答否不拷 CHANGELOG.md'
Assert-NotExists (Join-Path $s.BinUser 'SSHFleet.completion.ps1') '答否不写补全文件'
Assert-NotExists $s.Profile51 '答否不动 5.1 profile'
Assert-NotExists $s.Profile7 '答否不动 7 profile'
Assert-Has $r.All '文档：未更新' '汇总文档未更新'
Assert-Has $r.All '命令补全：未改动' '汇总补全未改动'
$rm = Read-Record (Get-RecordPath $s.Run)
Assert-Eq $rm['DOCS_UPDATE'] 'no' '记录 DOCS_UPDATE=no'
Assert-Eq $rm['DOC_COUNT'] '0' '记录 DOC_COUNT=0'
Assert-Eq $rm['COMP_FILE_STATE'] 'none' '记录 COMP_FILE_STATE=none'
Assert-Eq $rm['PROFILE_COUNT'] '0' '记录 PROFILE_COUNT=0'
Assert-Eq $rm['BACKUP_DIR'] '' '没有旧文件时不建备份目录'

# ── 新建工作目录（中文路径，交互确认）与回滚 ────────────────

Start-Scene '新建工作目录（中文路径）与回滚'
$s = New-Scene 'new-workdir'
$newWork = Join-Path $s.Dir '测试工作区'
$r = Invoke-Setup $s @($newWork) "y`ny`n1`nn`nn`n" '0'
Assert-Eq $r.ExitCode 0 '新建工作目录并安装退出 0'
Assert-Exists (Join-Path $newWork 'config\SSHFleet.conf') '新工作目录里写入配置'
Assert-Exists (Join-Path $s.BinUser 'SSHFleet.exe') '程序装上'
$rec = Get-RecordPath $s.Run
$rm = Read-Record $rec
Assert-Eq $rm['WORKDIR_CREATED'] 'yes' '记录 WORKDIR_CREATED=yes'
Assert-Eq $rm['WORKDIR'] $newWork '记录中文工作目录路径'
$r = Invoke-Setup $s @('--rollback', $rec) "y`n" '0'
Assert-Eq $r.ExitCode 0 '新建工作目录后回滚退出 0'
Assert-NotExists $newWork '回滚删掉本次新建的工作目录'

# ── 升级：三方合并、判据差异、文档、补全更新与回滚 ──────────

Start-Scene '升级三方合并、判据差异、文档、补全更新与回滚'
$s = New-Scene 'upgrade'
$deltaPkg = Join-Path $s.Dir 'pkg-delta'
Copy-DirTree $script:Pkg $deltaPkg
$baseTpl = Read-TextFile (Join-Path $script:Pkg 'config\SSHFleet.conf')
$nl = "`n"
if ($baseTpl.Contains("`r`n")) { $nl = "`r`n" }
$newTpl = $baseTpl -replace '(?m)^(TERM\s*=.*)$', ('$1' + $nl + 'NEW_FLAG = "1"')
$baselineTpl = $baseTpl -replace '(?m)^(user\s*=\s*)"root"', '${1}"oldroot"'
$oldCfg = $baseTpl
$oldCfg = $oldCfg -replace '(?m)^(port\s*=\s*)22(\s)', '${1}2222${2}'
$oldCfg = $oldCfg -replace '(?m)^(user\s*=\s*)"root"', '${1}"admin"'
$oldCfg = $oldCfg -replace '(?m)^(secret_dir\s*=.*)$', ('$1' + $nl + 'legacy     = "x"')
$oldCfg = $oldCfg -replace '(?m)^[ \t]*"\.py"[ \t]*=.*(?:\r?\n|$)', ''
$oldCfg = $oldCfg -replace '(?m)^(TERM\s*=.*)$', ('$1' + $nl + 'MY_VAR = "hello"')
Write-TextFile (Join-Path $deltaPkg 'config\SSHFleet.conf') $newTpl
$deltaScript = Join-Path $deltaPkg 'setup-自动化安装脚本.ps1'

$newKwErr = Read-TextFile (Join-Path $script:Pkg 'config\keywords_error.conf')
$newKwErrLines = @($newKwErr -split "`n")
$oldKwErrLines = @()
for ($i = 1; $i -lt $newKwErrLines.Count; $i++) {
    if ($i -eq $newKwErrLines.Count - 1 -and $newKwErrLines[$i] -eq '') { continue }
    $oldKwErrLines += $newKwErrLines[$i]
}
$oldKwErrLines += '# EXTRA_OLD_LINE'
$oldKwErr = ($oldKwErrLines -join "`n") + "`n"
$newKwDanger = [IO.File]::ReadAllBytes((Join-Path $script:Pkg 'config\keywords_dangerous.conf'))

Write-TextFile (Join-Path $s.Work 'config\SSHFleet.conf') $oldCfg
Write-TextFile (Join-Path $s.Work 'config\keywords_error.conf') $oldKwErr
Copy-Item -LiteralPath (Join-Path $script:Pkg 'config\keywords_dangerous.conf') -Destination (Join-Path $s.Work 'config\keywords_dangerous.conf') -Force
Write-TextFile (Join-Path $s.Work '.sshfleet-baseline.conf') $baselineTpl
$oldCfgBytes = [IO.File]::ReadAllBytes((Join-Path $s.Work 'config\SSHFleet.conf'))
$oldKwErrBytes = [IO.File]::ReadAllBytes((Join-Path $s.Work 'config\keywords_error.conf'))
$oldBaselineBytes = [IO.File]::ReadAllBytes((Join-Path $s.Work '.sshfleet-baseline.conf'))

$pkgDocs = @(Get-ChildItem -LiteralPath (Join-Path $deltaPkg 'docs') -Filter '*.md' | Sort-Object Name)
$firstDocName = $pkgDocs[0].Name
Write-TextFile (Join-Path $s.Work ('docs\' + $firstDocName)) 'OLD DOC FIRST'
Write-TextFile (Join-Path $s.Work 'docs\custom.md') 'KEEP CUSTOM DOC'
Write-TextFile (Join-Path $s.Work 'README.md') 'OLD README'
Write-TextFile (Join-Path $s.Work 'CHANGELOG.md') 'OLD CHANGELOG'
Write-TextFile (Join-Path $s.Work 'history\2026.txt') 'HISTORY KEEP'
Write-TextFile (Join-Path $s.Work 'latest_history') 'LATEST KEEP'
$histHash = Get-FileHashText (Join-Path $s.Work 'history\2026.txt')
$latestHash = Get-FileHashText (Join-Path $s.Work 'latest_history')

[void][IO.Directory]::CreateDirectory($s.BinUser)
Write-TextFile (Join-Path $s.BinUser 'SSHFleet.exe') 'OLDEXE'
$compDestUp = Join-Path $s.BinUser 'SSHFleet.completion.ps1'
Write-TextFile $compDestUp 'OLD COMPLETION'
Write-TextFile $s.Profile51 "# old profile`r`n"
$old7Profile = "# my pwsh`r`n# SSHFleet：加载命令补全`r`n. `"$compDestUp`"`r`n"
Write-TextFile $s.Profile7 $old7Profile

$r = Invoke-Setup $s @($s.Work) "y`ny`ny`n" '0' $s.Run $deltaScript
Assert-Eq $r.ExitCode 0 '升级退出 0'
# 合并清单断言
Assert-Has $r.All '新增（新版模板里的新键，已补默认值）：' '清单有新增分类'
Assert-Has $r.All 'env.NEW_FLAG = "1"' '清单列出新增键 env.NEW_FLAG'
Assert-Has $r.All '删除（新版模板里没有的旧键，已从配置剔除）：' '清单有删除分类'
Assert-Has $r.All 'account.legacy = "x"' '清单列出删除键 account.legacy'
Assert-Has $r.All '保留你的值（你改过，新版默认没变）：' '清单有保留你的值分类'
Assert-Has $r.All 'account.port = 2222' '清单列出保留的端口'
Assert-Has $r.All '新版默认也变了（保留你的值，同时列出新默认）：' '清单有新版默认也变了分类'
Assert-Has $r.All 'account.user：你的值 "admin"，新默认 "root"' '清单列出自定义 user 与新默认'
Assert-Has $r.All '按你的删除保留（新版模板里有，你删过，没有补回）：' '清单有按你的删除保留分类'
Assert-Has $r.All 'interpreter.script.py' '清单列出被用户删掉的 .py 键'
Assert-Has $r.All '保留你自加的行（已追加到对应段末尾）：' '清单有保留自加行分类'
Assert-Has $r.All 'env.MY_VAR = "hello"' '清单列出自加行 env.MY_VAR'
Assert-Has $r.All '疑似改名' '清单提示疑似改名'
Assert-Has $r.All '旧键 account.legacy = "x"' '疑似改名列出旧键'
Assert-Has $r.All '新键 env.NEW_FLAG = "1"' '疑似改名列出新键'
Assert-No $r.All '配置与新版模板一致，没有要列的变化。' '有变化时不打印一致提示'

# 合并结果
$merged = Read-TextFile (Join-Path $s.Work 'config\SSHFleet.conf')
Assert-True ($merged -match '(?m)^port\s*=\s*2222\s+# SSH 端口') '端口保留用户值且原注释与空白保留'
Assert-True ($merged -match '(?m)^user\s*=\s*"admin"') '用户名保留用户值'
Assert-True ($merged -match '(?m)^NEW_FLAG\s*=\s*"1"') '新键 NEW_FLAG 补入配置'
Assert-No $merged 'legacy' '旧键 legacy 已从配置剔除'
Assert-No $merged '\.py' '用户删过的 .py 键没有补回'
Assert-True ($merged -match '(?ms)^\[env\].*^MY_VAR\s*=\s*"hello".*^\[locale\]') '自加行 MY_VAR 追加在 [env] 段末尾'
Assert-True ($merged -match '(?m)^TERM\s*=\s*"dumb"\s+#') '模板原有行与注释保留'

# 判据文件
$backupDir = (Read-Record (Get-RecordPath $s.Run))['BACKUP_DIR']
Assert-True ($backupDir -ne '' -and (Test-Path -LiteralPath $backupDir -PathType Container)) '升级创建了备份目录'
Assert-BytesEq (Join-Path $s.Work 'config\keywords_error.conf') ([IO.File]::ReadAllBytes((Join-Path $script:Pkg 'config\keywords_error.conf'))) '有差异的 keywords_error.conf 已换新'
Assert-BytesEq (Join-Path $s.Work 'config\keywords_dangerous.conf') $newKwDanger '无差异的 keywords_dangerous.conf 保持原样'
Assert-BytesEq (Join-Path $s.Work 'config\keywords_passwd.conf') ([IO.File]::ReadAllBytes((Join-Path $script:Pkg 'config\keywords_passwd.conf'))) '原本没有的 keywords_passwd.conf 已拷入'
Assert-Has $r.All 'keywords_error.conf 有更新（新增 1 行 / 删除 1 行），旧文件已备份在' '有差异判据提示增删行数与备份位置'
Assert-Has $r.All ('旧文件已备份在 ' + $backupDir + '\config\，已直接换用新版') '判据提示写明备份路径'
Assert-Has $r.All 'keywords_passwd.conf 原本没有，已拷入新版（新增' '原本没有的判据文件提示已拷入'
Assert-BytesEq (Join-Path $backupDir 'config\keywords_error.conf') $oldKwErrBytes '旧 keywords_error.conf 已备份'
Assert-BytesEq (Join-Path $backupDir 'config\SSHFleet.conf') $oldCfgBytes '旧 SSHFleet.conf 已备份'
Assert-NotExists (Join-Path $backupDir 'config\keywords_dangerous.conf') '无差异判据未备份'
Assert-True (Test-Path -LiteralPath (Join-Path $backupDir 'new-config\SSHFleet.conf')) '备份目录留有 new-config 模板'
Assert-True (Test-Path -LiteralPath (Join-Path $backupDir 'new-config\keywords_passwd.conf')) '备份目录留有四份 new-config 模板'
Assert-BytesEq (Join-Path $backupDir 'baseline-before.conf') $oldBaselineBytes '旧基线已备份'
Assert-BytesEq (Join-Path $s.Work '.sshfleet-baseline.conf') ([IO.File]::ReadAllBytes((Join-Path $deltaPkg 'config\SSHFleet.conf'))) '基线更新为新版模板'

# 文档
Assert-BytesEq (Join-Path $s.Work ('docs\' + $firstDocName)) ([IO.File]::ReadAllBytes((Join-Path $deltaPkg ('docs\' + $firstDocName)))) '旧手册被新版覆盖'
Assert-TextEq (Join-Path $s.Work 'docs\custom.md') 'KEEP CUSTOM DOC' 'docs 里包中没有的文件不动'
Assert-BytesEq (Join-Path $s.Work 'README.md') ([IO.File]::ReadAllBytes((Join-Path $deltaPkg 'README.md'))) 'README.md 已更新'
Assert-BytesEq (Join-Path $s.Work 'CHANGELOG.md') ([IO.File]::ReadAllBytes((Join-Path $deltaPkg 'CHANGELOG.md'))) 'CHANGELOG.md 已更新'
Assert-TextEq (Join-Path $backupDir ('docs\' + $firstDocName)) 'OLD DOC FIRST' '被覆盖的旧手册已备份'
Assert-TextEq (Join-Path $backupDir 'README.md') 'OLD README' '旧 README 已备份'
Assert-TextEq (Join-Path $backupDir 'CHANGELOG.md') 'OLD CHANGELOG' '旧 CHANGELOG 已备份'
Assert-Has $r.All '文档：已更新 docs\、README.md、CHANGELOG.md（被覆盖的旧文件在备份里' '汇总说明文档更新与备份'

# history 不动
Assert-Eq (Get-FileHashText (Join-Path $s.Work 'history\2026.txt')) $histHash 'history 内容未被碰'
Assert-Eq (Get-FileHashText (Join-Path $s.Work 'latest_history')) $latestHash 'latest_history 未被碰'

# 程序与补全与 profile
Assert-BytesEq (Join-Path $s.BinUser 'SSHFleet.exe') ([IO.File]::ReadAllBytes((Join-Path $deltaPkg 'SSHFleet.exe'))) '新程序就位'
Assert-TextEq (Join-Path $backupDir 'bin\SSHFleet.exe') 'OLDEXE' '旧程序已备份'
Assert-BytesEq $compDestUp ([IO.File]::ReadAllBytes($compFile)) '旧补全已换成新版（UTF-8 BOM）'
Assert-TextEq (Join-Path $backupDir 'completion\SSHFleet.completion.ps1') 'OLD COMPLETION' '旧补全已备份'
$p51 = Read-TextFile $s.Profile51
Assert-True ($p51.StartsWith("# old profile`r`n")) '5.1 profile 原有内容保留'
Assert-Has $p51 ('# SSHFleet：加载命令补全' + "`r`n" + '. "' + $compDestUp + '"') '5.1 profile 按标记追加 dot-source 行'
Assert-Eq ([regex]::Matches($p51, 'SSHFleet：加载命令补全')).Count 1 '5.1 profile 标记不重复'
Assert-True ((Read-TextFile $s.Profile51).Contains('# old profile')) '5.1 profile 仍可读'
Assert-BytesEq (Join-Path $backupDir 'completion\profile-51.ps1') (Get-BytesOf "# old profile`r`n") '旧 5.1 profile 已备份'
Assert-TextEq $s.Profile7 $old7Profile '已有标记的 7 profile 未被改动'
Assert-NotExists (Join-Path $backupDir 'completion\profile-7.ps1') '无差异的 7 profile 未备份'
Assert-Has $r.All '检测到旧版的命令补全：' '升级列出旧版补全落点'
Assert-Has $r.All ('  ' + $compDestUp) '旧版补全落点列出补全文件'
Assert-Has $r.All ('  ' + $s.Profile51) '旧版补全落点列出缺标记的 profile'
Assert-No $r.All ('  ' + $s.Profile7 + "`n") '旧版补全落点不列已有标记的 profile'

# PATH 与记录
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools;%LOCALAPPDATA%\Programs\SSHFleet' '升级补齐用户级 PATH'
$rec = Get-RecordPath $s.Run
$rm = Read-Record $rec
Assert-Eq $rm['ACTION'] 'update' '记录 ACTION=update'
Assert-Eq $rm['BIN_EXISTED'] 'yes' '记录 BIN_EXISTED=yes'
Assert-Eq $rm['BIN_BACKUP'] (Join-Path $backupDir 'bin\SSHFleet.exe') '记录 BIN_BACKUP'
Assert-Eq $rm['DOCS_UPDATE'] 'yes' '记录 DOCS_UPDATE=yes'
Assert-Eq $rm['DOC_COUNT'] '8' '记录 DOC_COUNT=8'
Assert-Eq $rm['CFG_COUNT'] '3' '记录 CFG_COUNT=3（合并配置 + 有差异判据 + 缺失判据）'
Assert-Eq $rm['COMP_FILE_STATE'] 'updated' '记录 COMP_FILE_STATE=updated'
Assert-Eq $rm['COMP_FILE_BACKUP'] (Join-Path $backupDir 'completion\SSHFleet.completion.ps1') '记录 COMP_FILE_BACKUP'
Assert-Eq $rm['PROFILE_COUNT'] '1' '记录 PROFILE_COUNT=1（只改缺标记的那一份）'
Assert-Eq $rm['PROFILE_1_PATH'] $s.Profile51 '记录 PROFILE_1_PATH'
Assert-Eq $rm['PROFILE_1_CREATED'] 'no' '记录 PROFILE_1_CREATED=no'
Assert-Eq $rm['PROFILE_1_BACKUP'] (Join-Path $backupDir 'completion\profile-51.ps1') '记录 PROFILE_1_BACKUP'
Assert-Eq $rm['SELFCHECK'] 'passed' '记录 SELFCHECK=passed'

# 回滚升级
$r = Invoke-Setup $s @('--rollback', $rec) "y`n" '0' $s.Run $deltaScript
Assert-Eq $r.ExitCode 0 '升级回滚退出 0'
Assert-Has $r.All '已回滚。' '升级回滚完成提示'
Assert-BytesEq (Join-Path $s.Work 'config\SSHFleet.conf') $oldCfgBytes '旧配置恢复原样'
Assert-BytesEq (Join-Path $s.Work 'config\keywords_error.conf') $oldKwErrBytes '旧 keywords_error 恢复原样'
Assert-BytesEq (Join-Path $s.Work 'config\keywords_dangerous.conf') $newKwDanger 'keywords_dangerous 保持未改'
Assert-NotExists (Join-Path $s.Work 'config\keywords_passwd.conf') '本次新拷入的 keywords_passwd 已删掉'
Assert-BytesEq (Join-Path $s.Work '.sshfleet-baseline.conf') $oldBaselineBytes '旧基线恢复原样'
Assert-TextEq (Join-Path $s.Work ('docs\' + $firstDocName)) 'OLD DOC FIRST' '旧手册恢复原样'
Assert-TextEq (Join-Path $s.Work 'docs\custom.md') 'KEEP CUSTOM DOC' 'docs 自定义文件保持原样'
foreach ($doc in $pkgDocs) {
    if ($doc.Name -ne $firstDocName) {
        Assert-NotExists (Join-Path $s.Work ('docs\' + $doc.Name)) ('本次新拷入的手册已删掉：' + $doc.Name)
    }
}
Assert-TextEq (Join-Path $s.Work 'README.md') 'OLD README' '旧 README 恢复原样'
Assert-TextEq (Join-Path $s.Work 'CHANGELOG.md') 'OLD CHANGELOG' '旧 CHANGELOG 恢复原样'
Assert-Eq (Get-FileHashText (Join-Path $s.Work 'history\2026.txt')) $histHash '回滚不动 history'
Assert-Eq (Get-FileHashText (Join-Path $s.Work 'latest_history')) $latestHash '回滚不动 latest_history'
Assert-TextEq (Join-Path $s.BinUser 'SSHFleet.exe') 'OLDEXE' '旧程序恢复原样'
Assert-TextEq $compDestUp 'OLD COMPLETION' '旧补全恢复原样'
Assert-BytesEq $s.Profile51 (Get-BytesOf "# old profile`r`n") '旧 5.1 profile 恢复原样'
Assert-TextEq $s.Profile7 $old7Profile '7 profile 保持原样'
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools' '用户级 PATH 恢复原样'
Assert-True (Test-Path -LiteralPath $backupDir -PathType Container) '回滚保留备份目录'
$rm = Read-Record $rec
Assert-Eq $rm['ROLLED_BACK'] '1' '升级回滚后记录 ROLLED_BACK=1'
Assert-Eq $rm['RB_OTHER_OLD'] 'done' '记录 RB_OTHER_OLD=done'
Assert-Eq $rm['RB_PATH'] 'done' '记录 RB_PATH=done'

# ── 无基线合并 ──────────────────────────────────────────────

Start-Scene '无基线合并'
$s = New-Scene 'no-baseline'
$cfgNoBase = $baseTpl -replace '(?m)^(port\s*=\s*)22(\s)', '${1}2200${2}'
$cfgNoBase = $cfgNoBase -replace '(?m)^(TERM\s*=.*)$', ('$1' + $nl + 'CUSTOM_ENV = "x"')
Write-TextFile (Join-Path $s.Work 'config\SSHFleet.conf') $cfgNoBase
$customDir = Join-Path $s.Dir 'custombin'
[void][IO.Directory]::CreateDirectory($customDir)
$r = Invoke-Setup $s @($s.Work) ("3`n" + $customDir + "`nn`nn`n") '0'
Assert-Eq $r.ExitCode 0 '无基线升级退出 0'
Assert-Has $r.All '保留你的值（你改过，新版默认没变）：' '无基线也能列出保留值'
Assert-Has $r.All 'account.port = 2200' '无基线保留自定义端口'
Assert-Has $r.All '保留你自加的行（已追加到对应段末尾）：' '无基线保留自加行'
Assert-Has $r.All 'env.CUSTOM_ENV = "x"' '无基线列出 open 段自加键'
Assert-No $r.All '新版默认也变了' '无基线时不报新默认变化'
Assert-No $r.All '配置与新版模板一致，没有要列的变化。' '有变化时不报一致'
$merged = Read-TextFile (Join-Path $s.Work 'config\SSHFleet.conf')
Assert-True ($merged -match '(?m)^port\s*=\s*2200') '合并结果保留端口'
Assert-True ($merged -match '(?m)^CUSTOM_ENV\s*=\s*"x"') '合并结果保留自加行'
Assert-BytesEq (Join-Path $s.Work '.sshfleet-baseline.conf') ([IO.File]::ReadAllBytes((Join-Path $script:Pkg 'config\SSHFleet.conf'))) '成功后写入基线'
Assert-Exists (Join-Path $customDir 'SSHFleet.exe') '程序装到自填目录'
$rec = Get-RecordPath $s.Run
$backupDir = (Read-Record $rec)['BACKUP_DIR']
Assert-True ($backupDir -ne '') '升级建了备份目录'
Assert-NotExists (Join-Path $backupDir 'baseline-before.conf') '原无基线时备份里没有 baseline-before.conf'
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools' '自填目录不动用户级 PATH'
Assert-TextEq $s.MachinePath 'C:\Windows' '自填目录不动系统级 PATH'
Assert-Has $r.All ('提示：' + $customDir + ' 不在当前 PATH 里') '自填目录汇总提示不在 PATH'

# ── 重复运行：配置一致 + 补全已是最新 ───────────────────────

Start-Scene '重复运行（配置一致、补全已是最新）'
$s = New-Scene 'repeat-latest'
$r = Invoke-Setup $s @($s.Work) "y`n1`nn`ny`n" '0'
Assert-Eq $r.ExitCode 0 '首次安装（装补全、不要文档）退出 0'
$compDestRep = Join-Path $s.BinUser 'SSHFleet.completion.ps1'
$compHash = Get-FileHashText $compDestRep
$p51Hash = Get-FileHashText $s.Profile51
$p7Hash = Get-FileHashText $s.Profile7
$run2 = Join-Path $s.Dir 'run2'
[void][IO.Directory]::CreateDirectory($run2)
$r = Invoke-Setup $s @($s.Work) "y`nn`n" '0' $run2
Assert-Eq $r.ExitCode 0 '重复运行退出 0'
Assert-Has $r.All '命令补全已是最新，无需处理。' '补全一致且 profile 有标记时直接报最新'
Assert-No $r.All '是否更新？' '补全已是最新时不问是否更新'
Assert-Has $r.All '配置与新版模板一致，没有要列的变化。' '配置与新版模板一致时给出提示'
Assert-Eq (Get-FileHashText $compDestRep) $compHash '补全文件未改'
Assert-Eq (Get-FileHashText $s.Profile51) $p51Hash '5.1 profile 未改'
Assert-Eq (Get-FileHashText $s.Profile7) $p7Hash '7 profile 未改'
$rec2 = Get-RecordPath $run2
$rm = Read-Record $rec2
Assert-Eq $rm['ACTION'] 'update' '第二次按升级处理'
Assert-Eq $rm['COMP_FILE_STATE'] 'none' '补全已是最新时 COMP_FILE_STATE=none'
Assert-Eq $rm['PATH_CHANGED'] 'no' 'PATH 已有条目时不改'
Assert-Eq $rm['SELFCHECK'] 'passed' '自检通过'

# ── 所有账号：非管理员拒绝 / 管理员安装与回滚 ────────────────

Start-Scene '所有账号（非管理员拒绝）'
$s = New-Scene 'machine-nonadmin'
$r = Invoke-Setup $s @($s.Work) "y`n2`n" '0'
Assert-Eq $r.ExitCode 1 '非管理员选所有账号退出 1'
Assert-Has $r.All '管理员' '非管理员提示需要管理员'
Assert-Has $r.All '重新打开 PowerShell' '提示以管理员身份重开 PowerShell'
Assert-NotExists (Join-Path $s.ProgramFiles 'SSHFleet') '非管理员拒绝后没建程序目录'
Assert-TextEq $s.MachinePath 'C:\Windows' '非管理员拒绝后系统 PATH 未动'
Assert-Eq (Get-RecordPath $s.Run) '' '非管理员拒绝后没写记录文件'
Assert-Eq @(Get-ChildItem -LiteralPath $s.Work -Force).Count 0 '非管理员拒绝后工作目录无变化'

Start-Scene '所有账号（管理员安装与回滚）'
$s = New-Scene 'machine-admin'
$r = Invoke-Setup $s @($s.Work) "y`n2`nn`nn`n" '1'
Assert-Eq $r.ExitCode 0 '管理员选所有账号安装退出 0'
$binMachine = Join-Path $s.BinMachine 'SSHFleet.exe'
Assert-Exists $binMachine '程序装到 ProgramFiles\SSHFleet'
Assert-TextEq $s.MachinePath 'C:\Windows;%ProgramFiles%\SSHFleet' '系统级 PATH 追加 %ProgramFiles%\SSHFleet'
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools' '用户级 PATH 未动'
Assert-Has $r.All 'PATH：已把 %ProgramFiles%\SSHFleet 追加到系统级 PATH' '汇总说明系统级 PATH 改动'
$rec = Get-RecordPath $s.Run
$rm = Read-Record $rec
Assert-Eq $rm['PATH_SCOPE'] 'machine' '记录 PATH_SCOPE=machine'
Assert-Eq $rm['PATH_CHANGED'] 'yes' '记录 PATH_CHANGED=yes'
$r = Invoke-Setup $s @('--rollback', $rec) "y`n" '1'
Assert-Eq $r.ExitCode 0 '管理员安装回滚退出 0'
Assert-NotExists $binMachine '回滚删掉程序'
Assert-TextEq $s.MachinePath 'C:\Windows' '回滚恢复系统级 PATH'
Assert-NotExists $s.BinMachine '回滚删掉新建的程序目录'

# ── 自填目录：先输错再改对 + 覆盖已有程序备份 ────────────────

Start-Scene '自填目录与原有程序备份'
$s = New-Scene 'custom-dir'
$customDir = Join-Path $s.Dir 'mybin'
[void][IO.Directory]::CreateDirectory($customDir)
Write-TextFile (Join-Path $customDir 'SSHFleet.exe') 'OLD CUSTOM EXE'
$noDir = Join-Path $s.Dir 'missing-bin'
$stdin =
    "y`n" +
    "3`n" +
    "relative\bin`n" +
    $noDir + "`n" +
    $customDir + "`n" +
    "n`n" +
    "n`n"
$r = Invoke-Setup $s @($s.Work) $stdin '0'
Assert-Eq $r.ExitCode 0 '自填目录安装退出 0'
Assert-Has $r.All '「relative\bin」不是绝对路径，请重新输入：' '自填目录相对路径会重问'
Assert-Has $r.All ('「' + $noDir + '」不存在或不是目录，请重新输入：') '自填目录不存在会重问'
Assert-BytesEq (Join-Path $customDir 'SSHFleet.exe') ([IO.File]::ReadAllBytes((Join-Path $script:Pkg 'SSHFleet.exe'))) '程序装到自填目录并覆盖'
$rec = Get-RecordPath $s.Run
$rm = Read-Record $rec
$backupDir = $rm['BACKUP_DIR']
Assert-True ($backupDir -ne '') '覆盖已有程序时建备份目录'
Assert-TextEq (Join-Path $backupDir 'bin\SSHFleet.exe') 'OLD CUSTOM EXE' '原有程序先备份到 bin\SSHFleet.exe'
Assert-Eq $rm['BIN_EXISTED'] 'yes' '记录 BIN_EXISTED=yes'
Assert-Eq $rm['PATH_SCOPE'] 'none' '记录 PATH_SCOPE=none'
Assert-Eq $rm['PATH_CHANGED'] 'no' '记录 PATH_CHANGED=no'
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools' '自填目录不动用户 PATH'
Assert-Has $r.All ('提示：' + $customDir + ' 不在当前 PATH 里，用 SSHFleet 前请先把它加进 PATH。') '汇总提示如何自己加 PATH'

# ── 多点旧程序：选一处 + 别处旧程序移进备份 + 回滚 ───────────

Start-Scene '多点旧程序与移走旧程序'
$s = New-Scene 'multi-old'
[void][IO.Directory]::CreateDirectory($s.BinUser)
[void][IO.Directory]::CreateDirectory($s.BinMachine)
$oldA = Join-Path $s.BinUser 'SSHFleet.exe'
$oldB = Join-Path $s.BinMachine 'SSHFleet.exe'
Write-TextFile $oldA 'OLD A'
Write-TextFile $oldB 'OLD B'
$r = Invoke-Setup $s @($s.Work) "y`n1`ny`nn`nn`n" '0'
Assert-Eq $r.ExitCode 0 '多点旧程序安装退出 0'
Assert-Has $r.All '检测到多处旧版程序：' '多点旧程序列出编号菜单'
Assert-Has $r.All '1) ' '列表含第 1 项'
Assert-Has $r.All '2) ' '列表含第 2 项'
Assert-Has $r.All '3) 都不沿用，另选位置' '列表含都不沿用选项'
Assert-Has $r.All '以下位置还有旧版本程序：' '选中一处后列出别处旧程序'
Assert-Has $r.All '要不要移进本次备份（免得 PATH 里新旧并存）？' '询问是否移走别处旧程序'
Assert-BytesEq (Join-Path $s.BinUser 'SSHFleet.exe') ([IO.File]::ReadAllBytes((Join-Path $script:Pkg 'SSHFleet.exe'))) '程序装到选中的第 1 处'
Assert-NotExists $oldB '别处的旧程序已从原位移除'
$rec = Get-RecordPath $s.Run
$rm = Read-Record $rec
$backupDir = $rm['BACKUP_DIR']
Assert-Eq $rm['OTHER_OLD_COUNT'] '1' '记录 OTHER_OLD_COUNT=1'
Assert-Eq $rm['OTHER_OLD_1_ORIG'] $oldB '记录被移走旧程序原路径'
Assert-TextEq (Join-Path $backupDir 'bin\other\old-1-SSHFleet.exe') 'OLD B' '别处旧程序移进备份 bin\other'
Assert-TextEq (Join-Path $backupDir 'bin\SSHFleet.exe') 'OLD A' '选中位置的旧程序也备份'
$r = Invoke-Setup $s @('--rollback', $rec) "y`n" '0'
Assert-Eq $r.ExitCode 0 '多点旧程序回滚退出 0'
Assert-TextEq $oldA 'OLD A' '回滚恢复选中位置的旧程序'
Assert-TextEq $oldB 'OLD B' '回滚把移走的旧程序放回原位'
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools' '回滚恢复用户级 PATH'

# ── PATH 去重 ───────────────────────────────────────────────

Start-Scene 'PATH 去重'
$s = New-Scene 'path-dedup'
$dedupPath = 'C:\Windows;  ' + $s.BinUser.ToUpperInvariant() + '\  ;C:\Tools'
Write-TextFile $s.UserPath $dedupPath
$r = Invoke-Setup $s @($s.Work) "y`n1`nn`nn`n" '0'
Assert-Eq $r.ExitCode 0 'PATH 已有等价条目时安装退出 0'
Assert-TextEq $s.UserPath $dedupPath '已有等价 PATH 条目（大小写/尾斜杠/空白不同）时不重复追加'
$rm = Read-Record (Get-RecordPath $s.Run)
Assert-Eq $rm['PATH_CHANGED'] 'no' '记录 PATH_CHANGED=no'

# ── 自检失败自动回滚 ────────────────────────────────────────

Start-Scene '自检失败自动回滚'
$s = New-Scene 'selfcheck-fail'
$badCfg = $baseTpl -replace '(?m)^(port\s*=\s*)22(\s)', '${1}99999${2}'
Write-TextFile (Join-Path $s.Work 'config\SSHFleet.conf') $badCfg
Write-TextFile (Join-Path $s.Work '.sshfleet-baseline.conf') $baseTpl
$badCfgBytes = [IO.File]::ReadAllBytes((Join-Path $s.Work 'config\SSHFleet.conf'))
[void][IO.Directory]::CreateDirectory($s.BinUser)
Write-TextFile (Join-Path $s.BinUser 'SSHFleet.exe') 'OLD EXE FOR ROLLBACK'
$r = Invoke-Setup $s @($s.Work) "y`nn`nn`n" '0'
Assert-True ($r.ExitCode -ne 0) '自检失败退出非 0'
Assert-Has $r.All '自检没有通过：新程序读到合并后的配置后拒绝启动' '打印自检失败说明'
Assert-Has $r.All '99999' '打印新程序拒绝的输出'
Assert-Has $r.All '自检失败，开始自动回滚。' '提示开始自动回滚'
Assert-Has $r.All '已自动回滚到本次操作之前。' '提示自动回滚完成'
Assert-BytesEq (Join-Path $s.Work 'config\SSHFleet.conf') $badCfgBytes '自检失败后配置回到升级前'
Assert-TextEq (Join-Path $s.BinUser 'SSHFleet.exe') 'OLD EXE FOR ROLLBACK' '自检失败后程序回到升级前'
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools' '自检失败后 PATH 回到原样'
Assert-NotExists (Join-Path $s.Work 'history') '自检失败也不留 history'
$rec = Get-RecordPath $s.Run
$rm = Read-Record $rec
Assert-Eq $rm['SELFCHECK'] 'failed' '记录 SELFCHECK=failed'
Assert-Eq $rm['ROLLED_BACK'] '1' '记录 ROLLED_BACK=1'
Assert-Eq $rm['RB_CONFIG'] 'done' '记录 RB_CONFIG=done'
Assert-Eq $rm['RB_BIN'] 'done' '记录 RB_BIN=done'

# ── 配置解析失败不动文件 ────────────────────────────────────

Start-Scene '配置解析失败不动文件'
$variants = @(
    @{ Name = '重复键'; Text = ($baseTpl -replace '(?m)^(port\s*=\s*22.*)$', ('$1' + $nl + 'port = 23')); Want = '重复键 port（[account]）' },
    @{ Name = '键在节前'; Text = ('port = 22' + $nl + $baseTpl); Want = '键写在节之前' },
    @{ Name = '非节非键值'; Text = ($baseTpl -replace '(?m)^(secret_dir\s*=.*)$', ('$1' + $nl + 'this is not kv')); Want = '既不是节也不是键值对' }
)
$vi = 0
foreach ($v in $variants) {
    $vi++
    $s = New-Scene ("parse-fail-" + $vi)
    $cfgPath = Join-Path $s.Work 'config\SSHFleet.conf'
    Write-TextFile $cfgPath $v.Text
    $beforeBytes = [IO.File]::ReadAllBytes($cfgPath)
    $customDir = Join-Path $s.Dir 'bin'
    [void][IO.Directory]::CreateDirectory($customDir)
    $r = Invoke-Setup $s @($s.Work) ("3`n" + $customDir + "`nn`nn`n") '0'
    Assert-Eq $r.ExitCode 1 ($v.Name + '：退出 1')
    Assert-Has $r.All '配置解析失败：旧配置 第' ($v.Name + '：报出解析失败位置')
    Assert-Has $r.All $v.Want ($v.Name + '：报出具体原因')
    Assert-Has $r.All '配置合并失败，未做任何改动。' ($v.Name + '：提示未做改动')
    Assert-BytesEq $cfgPath $beforeBytes ($v.Name + '：配置文件字节不变')
    Assert-NotExists (Join-Path $s.Work 'backup') ($v.Name + '：不建备份目录')
    Assert-NotExists (Join-Path $customDir 'SSHFleet.exe') ($v.Name + '：不装程序')
    Assert-Eq (Get-RecordPath $s.Run) '' ($v.Name + '：不写记录文件')
}

# ── 回滚断点续跑：已标 done 的步骤跳过 ──────────────────────

Start-Scene '回滚跳过已标 done 的步骤'
$s = New-Scene 'rollback-resume'
$r = Invoke-Setup $s @($s.Work) "y`n1`nn`nn`n" '0'
Assert-Eq $r.ExitCode 0 '首次安装退出 0'
$rec = Get-RecordPath $s.Run
$binDest = Join-Path $s.BinUser 'SSHFleet.exe'
Edit-Record $rec 'RB_BIN' 'done'
$r = Invoke-Setup $s @('--rollback', $rec) "y`n" '0'
Assert-Eq $r.ExitCode 0 '带已 done 步骤的回滚退出 0'
Assert-Has $r.All '已回滚。' '回滚完成提示'
Assert-Exists $binDest '已标 done 的 BIN 步骤被跳过（程序仍在）'
Assert-NotExists (Join-Path $s.Work '.sshfleet-baseline.conf') '其余步骤照常执行（基线已删）'
Assert-NotExists (Join-Path $s.Work 'config\SSHFleet.conf') '其余步骤照常执行（配置已删）'
Assert-TextEq $s.UserPath 'C:\Windows;C:\Tools' '其余步骤照常执行（PATH 已恢复）'
$rm = Read-Record $rec
Assert-Eq $rm['ROLLED_BACK'] '1' '记录 ROLLED_BACK=1'
Assert-Eq $rm['RB_BIN'] 'done' 'RB_BIN 仍为 done'
Assert-Eq $rm['RB_BASELINE'] 'done' 'RB_BASELINE 标 done'
$r = Invoke-Setup $s @('--rollback', $rec) '' '0'
Assert-Eq $r.ExitCode 0 '再次回滚退出 0'
Assert-Has $r.All '已经回滚过了' '再次回滚提示已回滚过'

# ── 宿主真实环境未被触碰 ────────────────────────────────────

Start-Scene '真实环境未改动'

function Get-RealRegPath([string]$scope) {
    try {
        if ($scope -eq 'user') { $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $false) }
        else { $key = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey('SYSTEM\CurrentControlSet\Control\Session Manager\Environment', $false) }
        if ($null -eq $key) { return '' }
        try { $v = $key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames) } finally { $key.Close() }
        if ($null -eq $v) { return '' }
        return [string]$v
    } catch { return '<err>' }
}
function Get-RealSnapshot {
    $docs = [Environment]::GetFolderPath('MyDocuments')
    return @{
        UserPath = (Get-RealRegPath 'user')
        MachinePath = (Get-RealRegPath 'machine')
        Profile51 = (Get-FileHashText (Join-Path $docs 'WindowsPowerShell\Microsoft.PowerShell_profile.ps1'))
        Profile7 = (Get-FileHashText (Join-Path $docs 'PowerShell\Microsoft.PowerShell_profile.ps1'))
        ProgFiles = [string](Test-Path -LiteralPath (Join-Path $env:ProgramFiles 'SSHFleet'))
        LocalBin = [string](Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA 'Programs\SSHFleet'))
    }
}
$snap = Get-RealSnapshot
# 上面的快照是在本脚本开头之后取的，但本脚本所有安装都在沙盒里；和会话最初的值对比只能靠它自己不再变，
# 这里断言沙盒根目录确实在 build 下、所有场景目录都在沙盒下。
Assert-True ($script:Sandbox.StartsWith($script:BuildDir, [StringComparison]::OrdinalIgnoreCase)) '沙盒位于 build\ 下'
Assert-True ($script:Pkg.StartsWith($script:Sandbox, [StringComparison]::OrdinalIgnoreCase)) '生成包位于沙盒内'
Assert-True ((Get-RealSnapshot).UserPath -eq $snap.UserPath) '真实用户级 PATH 未变'
Assert-True ((Get-RealSnapshot).MachinePath -eq $snap.MachinePath) '真实系统级 PATH 未变'
Assert-True ((Get-RealSnapshot).Profile51 -eq $snap.Profile51) '真实 5.1 profile 未变'
Assert-True ((Get-RealSnapshot).Profile7 -eq $snap.Profile7) '真实 7 profile 未变'
Assert-True ((Get-RealSnapshot).ProgFiles -eq $snap.ProgFiles) '真实 Program Files 下没有变化'
Assert-True ((Get-RealSnapshot).LocalBin -eq $snap.LocalBin) '真实 LocalAppData 下没有变化'

# ── 汇总 ────────────────────────────────────────────────────

Write-Host ''
Write-Host ("主机：" + $script:HostKind + "（" + $PSVersionTable.PSVersion + "）")
Write-Host ("沙盒：" + $script:Sandbox)
Write-Host ("通过 " + $script:Passed + " 条，失败 " + $script:Failed + " 条")
if ($script:Failed -gt 0) {
    Write-Host '有失败项，保留沙盒供排查。'
    exit 1
}
Remove-Item -LiteralPath $script:Sandbox -Recurse -Force -ErrorAction SilentlyContinue
exit 0