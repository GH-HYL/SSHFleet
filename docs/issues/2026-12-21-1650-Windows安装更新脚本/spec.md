# Windows 安装更新脚本：setup-自动化安装脚本.ps1 与 PowerShell 命令补全

Status: done

- **日期**：2026-12-21

## Problem Statement

Linux 节点已经有 `setup-自动化安装脚本.sh`：一条命令完成备份、配置三方合并、判据文件差异提示、文档更新、自检、失败自动回滚与 `--rollback`。Windows 节点现在还停在「解压即用」：把 `SSHFleet.exe` 放哪儿、PATH 怎么配、补全怎么装、升级时旧配置里改过的值怎么搬，全靠人肉；改坏了也没有留底。Windows 10 及以上同时带着两个 PowerShell 宿主——系统自带的 Windows PowerShell 5.1（蓝色那个）和另行安装的 PowerShell 7（`pwsh`），脚本与补全都得两边都能用。

## Solution

Windows 包多一个 `setup-自动化安装脚本.ps1`，与 Linux 的 sh 版同一套流程与提示口径：收工作目录并确认、问装到哪个范围（仅当前账号或所有账号）并据此改用户级/系统级 PATH、问文档与补全、备份旧文件、三方合并配置、判据文件有差异提示后换新、装完在临时目录用新程序自检、失败自动回滚、在当前目录留记录文件并打印 `--rollback` 命令。

命令补全由 `release.py` 从同一张选项表生成一份 PowerShell 版 `SSHFleet.completion.ps1`，装到程序目录，并在当前用户已有的 PowerShell profile（5.1 与 7 各自一份，存在哪个装哪个）末尾按标记追加一行 dot-source。

## User Stories

1. As 运维, I want 在 Windows 包解压目录执行 `powershell -ExecutionPolicy Bypass -File .\setup-自动化安装脚本.ps1` 完成首次安装或升级, so that 不用手工搬程序、配 PATH、装补全。
2. As 运维, I want 选「仅当前账号」时程序装到 `%LOCALAPPDATA%\Programs\SSHFleet` 并把该目录加进用户级 PATH（不需要管理员）, so that 普通账号就能装好且新开终端能直接敲 `SSHFleet`。
3. As 运维, I want 选「所有账号」时程序装到 `%ProgramFiles%\SSHFleet` 并加进系统级 PATH，当前不是管理员就明确退出提示以管理员身份重开 PowerShell, so that 全机共用时不会写一半。
4. As 运维, I want 选「自己指定目录」时不动 PATH、只在汇总里提示该目录不在 PATH 里, so that 放在自定义位置的程序不被强塞进 PATH。
5. As 运维, I want 升级时旧程序、旧配置、旧判据文件、旧文档、旧补全与旧 profile 先备份到 `<工作目录>\backup\<日期_时间>\`, so that 出问题能原样找回。
6. As 运维, I want `config\SSHFleet.conf` 与上次安装时的模板做三方合并并打印清单（新增、删除、保留你的值、新版默认也变了、按你的删除保留、自加行、疑似改名）, so that 个性化不丢、新必填键补上、旧键剔除。
7. As 运维, I want `keywords_*.conf` 有差异时提示增删行数与备份位置后直接换用新版、原本没有的拷入新版, so that 判据文件跟程序版本对齐。
8. As 运维, I want 是否更新文档、是否安装或更新补全都先问再动, so that 熟手可以不要手册。
9. As 运维, I want 动手前检查各落点是否可写、不够就退出并说明需要管理员或换目录, so that 不会写一半才报错。
10. As 运维, I want 装完在临时目录里用新程序 `-h` 自检，不通过自动回滚, so that 节点不会停在配置错到起不来的状态。
11. As 运维, I want 每次运行在当前目录写 `SSHFleet-安装更新记录-<日期_时间>.txt`，失败与汇总都打印可照敲的 `--rollback` 命令, so that 能一条命令退回本次改动。
12. As 运维, I want `--rollback <记录文件>` 先摘要再确认、逐项恢复、已完成的项再次回滚时跳过, so that 回滚可重入。
13. As 运维, I want 在 Windows PowerShell 5.1 与 PowerShell 7 里都能运行安装脚本并正确显示中文, so that Windows 10 默认环境与装了 pwsh 的机器都不用另装东西。
14. As 运维, I want 在 Windows PowerShell 5.1 与 PowerShell 7 的终端里敲 `SSHFleet -` 按 Tab 有与 Linux 版同源同规则的选项候选（互斥项被剔除）, so that 补全不会随选项表漂移。
15. As 维护者, I want 还原测试钩子把系统落点（路径与 PATH 落点）指到临时目录, so that 测试不碰真实 PATH、profile 与 Program Files。

## Implementation Decisions

### 文件与打包

- 新文件 `tools/release/setup-自动化安装脚本.ps1`（源模板），由 `release.py` 在 `platform == "windows"` 时按选项表替换占位符后写到包顶层 `pkg/setup-自动化安装脚本.ps1`；Linux 包不变，仍只带 `setup-自动化安装脚本.sh`。
- 文件编码 UTF-8 with BOM（Windows PowerShell 5.1 无 BOM 会把中文按 ANSI 读坏），行尾 LF。
- 语法限制在 PowerShell 5.1 与 7 都支持的范围内（不用三元、`??`、`&&`、`||`、`ForEach-Object -Parallel` 等 7 专属写法）；入口声明 `#requires -Version 5.1`。
- 调用：`setup-自动化安装脚本.ps1 [工作目录]`、`setup-自动化安装脚本.ps1 --rollback <记录文件>`；参数自己解析（不靠 `param()` 强绑定），`--rollback` 缺参、多参、未知参数打印用法并退出 2；工作目录参数规则同 sh（只收绝对路径：盘符开头如 `C:\...` 或 UNC `\\server\share\...`；来自参数不合规则退出非零，来自提问则重问）。
- 素材一律从脚本所在目录（解压包）取：`SSHFleet.exe`、`config\SSHFleet.conf`、`config\keywords_dangerous.conf`、`config\keywords_error.conf`、`config\keywords_passwd.conf`、`docs\` 里的手册、`README.md`、`CHANGELOG.md`；缺任何一样列出缺的文件并退出非零。
- 系统落点集中为脚本开头的一组变量（LocalAppData、ProgramFiles、用户与系统的 PowerShell profile 路径、PATH 的读写位置），环境变量 `SSHFLEET_SETUP_SYSROOT` 非空时把这些落点与 PATH 读写都指到该目录下的沙盒（`LocalAppData`、`ProgramFiles`、`UserProfile`、`profiles\`、`env\user-path.txt`、`env\machine-path.txt`）；该变量只给测试隔离用，不进帮助、不影响正常运行。
- 管理员判定用当前身份是否在 Administrators 角色且已提权；`SSHFLEET_SETUP_SYSROOT` 非空时改用环境变量 `SSHFLEET_SETUP_TEST_ADMIN`（`1` 视为管理员，其余视为否）供测试模拟两种身份。

### 落点、菜单与 PATH

- 程序装到哪里的菜单三项：
  ```text
  程序装到哪里？
    1) 仅当前账号   %LOCALAPPDATA%\Programs\SSHFleet，并把该目录加进用户级 PATH（不需要管理员）
    2) 所有账号     %ProgramFiles%\SSHFleet，并把该目录加进系统级 PATH（需要管理员）
    3) 自己指定目录  不动 PATH，只在装完后提示怎么自己加
  请输入 1、2 或 3：
  ```
- 选 1：目标目录 `<LocalAppData>\Programs\SSHFleet`，程序 `<该目录>\SSHFleet.exe`；PATH 落点是用户级（注册表 `HKCU:\Environment` 的 `Path`，类型保持原样，未展开的 `%变量%` 原样保留）。目录不存在时看最近一个已存在的上级目录是否可写。
- 选 2：目标目录 `<ProgramFiles>\SSHFleet`，PATH 落点是系统级（`HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment` 的 `Path`）；不是管理员或 PATH 不可写 → 退出非零并提示「请以管理员身份重新打开 PowerShell 再运行」。目录不存在时看最近一个已存在的上级目录是否可写。
- 选 3：再问「请输入程序所在目录的绝对路径（须已存在）：」，不存在或不是目录提示「<输入> 不存在或不是目录，请重新输入：」并重问；不动 PATH；目录不在当前进程 PATH 里且选的是 3 时，照 sh 的做法在汇总提示「<目录> 不在当前 PATH 里，用 SSHFleet 前请先把它加进 PATH」。
- PATH 追加规则：把对应 PATH 值按 `;` 切开、逐段去掉首尾空白与末尾 `\`、展开环境变量后与目标目录做大小写不敏感比较；已存在就不改也不问，不存在则把 `%LOCALAPPDATA%\Programs\SSHFleet`（选 1）或 `%ProgramFiles%\SSHFleet`（选 2）以字面变量形式追加到末尾并用对应类型写回；`SSHFLEET_SETUP_SYSROOT` 非空时写到 `env\user-path.txt` / `env\machine-path.txt` 而不碰注册表。写注册表后广播 `WM_SETTINGCHANGE`（Environment）。汇总提示「新开的终端生效；当前这个窗口要立刻用，执行：$env:Path += ';<目录>'」；本轮已经加了 PATH 或改了 profile 的另行提示要重开或 dot-source。
- 旧程序探测：依次看 `<LocalAppData>\Programs\SSHFleet\SSHFleet.exe`、`<ProgramFiles>\SSHFleet\SSHFleet.exe`、`Get-Command SSHFleet.exe -CommandType Application` 返回的路径；按完整路径（大小写不敏感、去尾斜杠）去重。恰一处 → 问「检测到旧版程序在 <路径>，本次继续装到这个位置吗？[Y/n]」；答是就用它；答否、多处（列编号加一项「都不沿用，另选位置」）或没有 → 进上面的三选一菜单。选定位置后若别处还有旧程序 → 列出并问「以下位置还有旧版本程序：…要不要移进本次备份（免得 PATH 里新旧并存）？[y/N]」，答是移进 `<备份目录>\bin\other\` 并记原路径。
- 覆盖前目标位置已有程序（无论是否在探测路径里）都先备份到 `<备份目录>\bin\SSHFleet.exe`。

### 工作目录、模式与备份

- 工作目录规则同 sh：只收绝对路径；不存在先问「路径 <路径> 不存在。是要把它新建为 SSHFleet 的工作目录吗？只会建这一个目录。[y/N]」，答是只记待新建、不此刻建；指向脚本所在包目录（解析真实路径后等于包目录，大小写不敏感）退出非零并说明理由；目标目录或路径不存在时的最近已存在上级目录不可写退出非零：「当前账号（<账号>）对 <目录> 没有写权限：请以管理员身份重开 PowerShell，或换一个有权限的目录。」
- 模式按 `<工作目录>\config\SSHFleet.conf` 是否存在判定；不存在按首次安装并先确认，答否打印「已取消，未做任何改动。」退出 0。所有问句、解析与权限检查在写任何文件之前完成。
- 备份目录 `<工作目录>\backup\<YYYY-MM-DD_HHMMSS>\`，同秒重名依次加 `-2`、`-3`；本次没有任何已存在的文件会被覆盖或移动时不建（记录里备份目录留空）；建失败即退出不动其他文件。目录内与 sh 相同：`config\`、`bin\SSHFleet.exe`、`bin\other\`、`docs\`、`README.md`、`CHANGELOG.md`、`completion\`（旧补全文件与旧 profile 备份）、`new-config\`（包里的配置模板四份）、`baseline-before.conf`。
- 合并基线固定为 `<工作目录>\.sshfleet-baseline.conf`，每次成功后写入包里的 `config\SSHFleet.conf` 模板。

### 配置合并与判据文件

- 与 `tools/release/setup-自动化安装脚本.sh` 的既有规则一致：配置格式认 `[段]`、`key = value` 与行尾 `#` 注释（引号里的 `#` 不算注释）；`[env]` 与 `[interpreter.script]` 是开放段；键名先按 `toml.go` 的 `unquote` 去成对首尾引号再比；输出以新版模板为骨架，只换等号到行尾注释之前的值，保留空白与注释与模板的换行符；逐键按 O/B/N 判定产出同样七类清单（新增、删除、保留你的值、新版默认也变了、按你的删除保留、保留你自加的行、疑似改名）与「配置与新版模板一致，没有要列的变化。」；解析失败四类（节名为空、非节非键值、键名为空、键在节前、重复键）报错并不动文件。
- 判据文件规则同 sh：旧文件缺失 → 拷入新版并在汇总写「<文件名> 原本没有，已拷入新版（新增 N 行）」；旧文件与新版一致 → 不动不提示；有差异 → 备份到 `<备份目录>\config\`，汇总写「<文件名> 有更新（新增 A 行 / 删除 B 行），旧文件已备份在 <备份目录>\config\，已直接换用新版」，直接换用新版。
- 文档规则同 sh：两模式都问是否更新文档与手册；答是只覆盖包里带的手册与 `README.md`、`CHANGELOG.md`，`docs\` 里包中没有的文件不动，被覆盖的旧文件备份；答否一行不动也不备份。

### 命令补全（PowerShell）

- `release.py` 从同一张选项表（`modules/SSHFleet_Go/internal/parse/options.go`）生成 `SSHFleet.completion.ps1` 所需内容，脚本模板里的占位符仍为 `@OPTIONS@`、`@MODES@`、`@BATCH@`、`@KEYTOOLS@`、`@ALIAS_MAP@`，其中 `@ALIAS_MAP@` 由 `release.py` 按 PowerShell 哈希字面量形态填（短名到长名）；互斥规则（五种模式互斥、三条密钥命令互相及与批量执行参数互斥、各选项的互斥对）与 bash 版一致，任何一边改规则另一边同步改。
- 补全用 `Register-ArgumentCompleter -Native -CommandName SSHFleet,SSHFleet.exe -ScriptBlock { ... }` 注册；Windows PowerShell 5.1 对单横线开头的词不会调用原生补全器，PowerShell 7 在原生补全器没有候选时会回落到文件补全，因此补全脚本在 `TabExpansion2` 外包一层：只接管命令行以 `SSHFleet` 或 `SSHFleet.exe` 开头的补全，其余命令原样交给原函数。按命令行已输入的最后一个词与倒数第二个词判断：文件类参数（`-s/--script`、`-u/--upload`、`-f/--csv-file`、`--convert-secret`、`-a/--answer`）列本机文件路径；自由填写位置（`-c/--command`、`-d/--download`、`-p/--path`、`-r/--remark`、`-t/--timeout`、`-T/--connect-timeout`、`-n/--number`）不出候选；其余位置按已给选项剔除重复与互斥项后给出长名与短名候选；候选前缀匹配当前输入。
- 补全文件写到程序目录 `<程序目录>\SSHFleet.completion.ps1`（UTF-8 BOM）。要接入的 profile 路径按宿主探测：Windows PowerShell 5.1 恒为 `Documents\WindowsPowerShell\Microsoft.PowerShell_profile.ps1`；PowerShell 7 仅在 `Get-Command pwsh` 找得到时算存在，路径为 `Documents\PowerShell\Microsoft.PowerShell_profile.ps1`。每个 profile 里识别标记注释行 `# SSHFleet：加载命令补全`，其后紧跟一行 `. "<补全文件绝对路径>"`；接入时文件不存在就新建（并记「本次新建」），存在则只在末尾按标记追加，不动已有其他内容。
  - 补全文件不存在且探测到的 profile 都没有标记 → 问「未检测到 SSHFleet 的命令补全（PowerShell），是否安装？[y/N]」；答是则把补全文件写进程序目录，并对每个探测到的 profile 追加标记行。
  - 补全文件已存在，且与本次生成的版本一致、探测到的 profile 都已有标记 → 打「命令补全已是最新，无需处理。」；补全文件与新版不同（旧版）或某个探测到的 profile 缺标记 → 列出有差异的落点并问「检测到旧版的命令补全：… 是否更新？[y/N]」，答是只更新有差异的落点：旧补全文件备份到 `<备份目录>\completion\SSHFleet.completion.ps1`，要改的旧 profile 备份到 `<备份目录>\completion\profile-<51 或 7>.ps1`，补全文件换成新版，缺标记的 profile 追加标记行。答否一行不动。
- 汇总列出补全文件路径与本次接入的 profile 路径，提示「新开一个 PowerShell 窗口生效，或执行 `. <补全文件>`」。

### 自检、记录与回滚

- 自检同 sh：在临时目录建 `config\`，拷入合并后的 `config\SSHFleet.conf`，在临时目录运行 `<程序路径> -h`；退出码非 0 打印捕获到的输出与失败说明并自动回滚（与 `--rollback` 同一套动作）退出非零。自检不写工作目录的 `history\`。
- 记录文件写在运行脚本的当前目录：`SSHFleet-安装更新记录-<YYYY-MM-DD_HHMMSS>.txt`，同秒重名加 `-2`；`#` 说明行加每行 `KEY=VALUE`（按第一个 `=` 分割）；写不了退出非零并说「本次未做任何改动」。字段覆盖：动作（install/update）、时间、包目录、工作目录、工作目录是否本次新建、备份目录、程序目标路径及覆盖前是否存在与备份文件、被移进备份的旧程序原路径、配置与判据文件清单及备份、文档是否更新与各文件备份、补全文件路径/动作/备份、各 profile 路径/是否新建/旧备份/本次是否加行、PATH 作用域/追加条目/是否改动、基线路径与旧基线备份、自检是否通过、各回滚步骤状态、是否已回滚。
- `--rollback <记录文件>` 同 sh：校验关键字段（ACTION 为 install/update、WORKDIR 与 BIN_DEST 为绝对路径、BACKUP_DIR 非空时是绝对路径且目录存在）；先打印摘要（哪次安装或更新、时间、包目录、工作目录、备份目录、将恢复/删除哪些）再问「确认回滚？[y/N]」；逐项恢复并在记录里把该步标 `RB_<步骤>=done`，失败写 `ROLLBACK_FAILED=<步骤>` 后可重跑跳过已完成项；回滚步骤：`BIN`、`OTHER_OLD`、`DOCS`、`COMP`、`PROFILES`、`PATH`、`CONFIG`、`BASELINE`、`CREATED_DIRS`；PATH 回滚按记录把本次追加的条目从对应作用域的 PATH 里移除（备份与表达式原样的其他条目不动）；`ROLLED_BACK=1` 后再执行只提示已经回滚过。回滚不要求当时那份解压包还在。

### 给使用者看的文字

- 提示、问句、报错以运维能直接照做为判据，与 sh 版同一口径；「按 y 继续」等细节与 sh 一致；控制台输出不依赖颜色；中文在 5.1 与 7 都不乱码。

## Testing Decisions

- 新增 `tools/release/test_setup_ps.ps1`（自身兼容 5.1 与 7），由它在 Windows 本机用隔离沙盒跑场景：`SSHFLEET_SETUP_SYSROOT` 指到 `build\` 下临时目录，`SSHFLEET_SETUP_TEST_ADMIN` 模拟管理员/非管理员；测试不碰真实注册表 PATH、真实 profile、`Program Files`。
- 同一套场景在 `pwsh`（PowerShell 7）与 `powershell.exe`（Windows PowerShell 5.1）各跑一遍：生成链路（Windows 包产出 `setup-自动化安装脚本.ps1`、无 `install.sh`、占位符全替换、UTF-8 BOM、补全脚本可被两套宿主加载并给出互斥正确的候选）、首次安装与回滚、升级三方合并全量断言与回滚、无基线合并、文档答否、判据文件差异与缺失、程序路径三选一与多点旧程序、PATH 追加/去重/回滚、profile 标记追加与回滚、自检失败自动回滚、解析失败不动文件、拒绝与重问、非管理员选全局退出提示、`--rollback` 幂等。
- 生成链路测试在 Linux 侧（WSL）也能验证 `release.py` 的 Windows 包产出（不依赖 Windows 宿主）。
- 验收命令：`pwsh -NoProfile -File tools/release/test_setup_ps.ps1` 与 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/release/test_setup_ps.ps1` 各自退出 0；文档改动跑 `bash tools/check.sh --docs`。

## Out of Scope

- Bash 版 `setup-自动化安装脚本.sh` 的既有行为不改（除本文档同步与两处共用文案的更正外）。
- 不做 cmd 批处理的 Tab 补全（cmd 没有补全机制），只提供 PowerShell 补全。
- 不做 MSI 安装包、不做卸载器、不做自更新、不改 Windows 包「解压即用」的基本形态（脚本就在包顶层，用户主动执行才安装）。
- 不处理符号链接/重解析点作为程序目录的情况（按普通目录处理）。
- 不改 Go 程序行为。

## Further Notes

- Linux 的 `tools/release/setup-自动化安装脚本.sh` 与 Windows 的 `setup-自动化安装脚本.ps1` 各自独立实现同一套流程，规则变更要成对改；两者的验收以各自的场景测试脚本为准。