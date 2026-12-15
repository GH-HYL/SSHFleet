# ADR-0083: `--no-shell` 只剥环境与配置解释器，`sudo` 独立为身份入口，放开 `-s --no-shell`

- **状态**：已接受（accepted）
- **日期**：2026-12-15
- **决策人**：
  - **开发者明示**（2026-12-15 本轮对话）：「我想让 sudo 脱离 noshell」；「sudo 可以改口径，他是 `--sudo` 独有的，他是是否 sudo 的特殊处理，跟 shell 壳没有关系，可以像 `-s` 那样，那种拼接是固定的选择」；「只能多包一层，不然复杂命令处理 sudo 位置太复杂了」；「那就固定你推荐的绝对路径」；「`-s --no-shell` 也算，我倾向于 `sudo ./dev/shm` 这种形式，解释器完全交给远端，想用 sudo 就用 sudo，当然如果为了统一格式，用 sh -c 包裹也行」；「按你的建议走」；`su` 无文件支载荷标记复用「先不改」。
  - **执行者推导**（他未逐条点名）：`Raw + Sudo` 命令支固定 `sudo /bin/sh -c '<原文>'` 与脚本支 `sudo /bin/sh -c 'exec "$1"' _ "$f"` 的具体写法；非 sudo 脚本用 `"$f"` 直执并利用外层 `sh` 对无 shebang 的 `ENOEXEC` 回退；落盘后补 `chmod 700 "$f"`；`/bin/sh` 钉绝对路径的理由；删除 `noShellSudoGate` 及连带提示、留痕与 `IdentityLabel` 条件。

> 原话是证据，不是要求；要遵守的是下面「决定」一节。

## 背景

`--no-shell` 原来的定义把三样捆在一起剥：工具那层 `sh -c`、`export` 环境段、`sudo`（ADR-0031）。这混了两条轴：外壳策略与执行身份。结果出现两处拧着的事：

- `-s --no-shell` 被闸门直接拒，想在不注入环境、不提权的环境里跑脚本，只能把脚本塞进 `-c`。
- `--no-shell` 遇 `sudo` 先弹确认门，确认后按登录用户跑；而闸门判的是有效 `Run.Sudo`，出厂配置 `execution.sudo=true` 下不带 `--sudo` 的裸 `--no-shell` 也会弹门，文案还固定说「`--sudo` 与 `--no-shell` 同时给出」；`--no-shell --su` 也会误撞该门，屏上说「登录用户／不含 sudo」，实际却走 `su`。

`sudo` 只是「是否以 root 执行」的身份处理，不该归外壳策略管；`-s` 要的是脚本先落文件，不是「工具不附加任何东西」这个口号的反例。

## 决定

### 1. `--no-shell` 的射程重定义

`Raw` 外壳策略只剥三样：**环境段、locale 段、配置解释器**。

- 工具那层 `sh -c` 不再按开关一律剥，由段落需要决定：`-c --no-shell` 没有段落需要它，命令原文直接下发交远端登录 shell 解析；`-s --no-shell` 的落文件段与收尾段需要 shell 宿主，保留一层只做落文件与取码清理的 `sh -c`。
- `sudo` 不是被剥的东西。它是 `--sudo` 独有的身份入口，与外壳策略无关，由身份维度单独决定形态。
- `-a` 与 `--no-shell` 仍互斥；上传、下载、批量改密仍拒带 `--no-shell`（没有可剥外壳的执行模式），闸门拒绝文案随之从「只能和 `-c` 一起使用」改为点明 `-c`／`-s`。

### 2. `sudo` 脱离 `--no-shell`

- 删除 `noShellSudoGate` 以及「`--sudo` 与 `--no-shell` 同时给出」「sudo 不生效」的提示、问句、`--yes` 留痕与相关测试；`IdentityLabel` 去掉 `!p.Run.NoShell` 的条件及旧注释。
- 出厂 `execution.sudo=true` 下裸 `--no-shell` 因此也以 root 执行；不想提权给 `--no-sudo` 或把配置 `execution.sudo` 置 `false`。
- `Raw + Sudo` 的固定形态（只看执行核心种类，不按命令是否复合分情况）：
  - `-c --no-shell --sudo`：`sudo /bin/sh -c '<原文>'`，原文经 `criterion.SingleQuoted` 钉单引号，`/bin/sh` 写绝对路径。多包一层是为了让 `;`、`&&`、管道、重定向整条在 root 的 shell 下跑，不处理 `sudo` 该插在复杂命令哪一处。
  - 非 `--no-shell` 的 `--sudo` 不变：只把执行核心置于 root 下（命令支前缀在解释器前；脚本支 `sudo <解释器> "$f"`），环境段与 locale 段仍在 `sudo` 之前外层。
- `su` 的拼装继续忽略 `Sudo`；配置 `sudo=true` 与命令行 `--su` 同真时在确认段先提示，继续后按 `su` 执行（与 `--no-shell` 无关，不属本篇）。

### 3. 放开 `-s --no-shell`：落盘后按路径直执

- 落文件段照旧：探目录、`rm -f` 残留、`umask 077`、`set -C`、写文件、载荷标记、收尾取码再 `rm -f`；落盘后补 `chmod 700 "$f"`（`umask 077` 只给 0600，按路径执行需要可执行位，700 仍只属主可读写执行）。
- 不进环境段、不进 locale 段、不用配置的解释器（`[interpreter]` 不参与）：执行核心按路径跑，解释器交给脚本自带的 shebang，`$0` 是全路径。
- 两个固定执行形态：
  - 不带 `--sudo`：`"$f"`。外层 `sh -c` 宿主会按 shebang 执行；脚本无 shebang 时 `sh` 按 `ENOEXEC` 回退当 sh 脚本跑。
  - 带 `--sudo`：`sudo /bin/sh -c 'exec "$1"' _ "$f"`。与 `-c` 那支的 `sudo /bin/sh -c '<原文>'` 同属身份入口自带壳；路径经 `"$1"` 传入是因为 `$f` 只在外层 shell 里、未 export，内层直接写 `"$f"` 会取空。内层 `exec "$1"` 仍按 shebang 走；无 shebang 时由 `/bin/sh` 兜底，避免 `sudo "$f"` 在无 shebang 时直接 `Exec format error`，与不带 sudo 那支行为不一致。
- 外层 `sh -c` 保留只为落文件与收尾，不设环境。

### 4. 本轮明确不做的

- `sudo` 自身失败的观测（含目标机找不到 `sudo` 命令）：不立身份成功标记、不防它退 1 冒充命令失败，留待另议。
- `-s` 的「落文件」与「执行」拆成两条会话：另议。
- `su` 无文件支把载荷标记兼作「已开跑」的复用：原样保留，黄金串不动。

## 理由

- **两轴分开。** 身份是「以谁跑」，外壳策略是「工具这层壳与环境要不要」。把 `sudo` 挂在 `--no-shell` 的剥除清单里，等于让外壳开关改身份结论；分开后 `--no-shell --sudo` 不再有冲突可判，门自然消失。
- **复杂命令只有一个固定形态。** `sudo` 只提权一条命令；`sudo a; b`、`sudo a | b`、`sudo a > f` 都只覆盖一部分。按命令形态判断 `sudo` 插在哪会引入 shell 语法解析与无穷边角；固定多包一层 `/bin/sh -c` 一次覆盖整条原文。
- **`/bin/sh` 钉绝对路径。** 写 `sh` 时经 `sudo` 执行的命令查找走 sudo 的 `secure_path`（有的话）或登录环境 `PATH`，不同机器 sudoers 不同、结果不可预测；写 `/bin/sh` 不查 `PATH`，与 `su -s /bin/sh` 同先例，同批机器命令串逐字一致。代价是目标机没有 `/bin/sh` 时直接失败——那种机器通常也跑不了正常 POSIX 路径。
- **脚本解释器交给远端。** `--no-shell` 的承诺是「工具不替目标机决定环境与解释器」；按路径执行让 shebang 说话，配置解释器退场；统一用 `sudo /bin/sh -c 'exec "$1"' _ "$f"` 只为 sudo 支消除无 shebang 的不对称，非 sudo 支保留最短的 `"$f"`。
- **补可执行位是直执的前提。** 0600 无可执行位，直执与 `sudo` 都 `Permission denied`；`chmod 700` 保留原隐私口径。

## 影响

- `parse/downlink.go`：`--no-shell` 分支按 ADR-0082 的形状与槽位重写；`-c --no-shell --sudo` 出 `sudo /bin/sh -c '<原文>'`；`-s --no-shell` 出带落盘宿主与路径执行的串；`-c --no-shell` 仍逐字返回原文。
- `parse/argv.go`：`--no-shell` 与 `-s` 不再被互斥检查挡下（`-a`、传输、改密仍拒）；`--no-shell --sudo` 不再走确认门。
- `gate/confirm.go`、`message/confirm_rows.go`、`message/confirm.go`：删除 `noShellSudoGate`、三段提示文案与 `IdentityLabel` 的 `!NoShell`；参数屏「解释器」行在 `--no-shell` 下仍提示「原样下发，本次不生效」（`-c` 与 `-s` 都不读该配置）；出厂 `sudo=true` 时身份显示为 `root`。
- `execute`：`-s --no-shell` 现在有落文件动作，执行站要按事实等载荷标记；不能再靠「`NoShell` 就不等落盘标记」判断（随 ADR-0082 事实读取一起切）。
- 手册与词表：`docs/1-使用手册.md`、`docs/3-进阶配置手册.md`、`docs/4-进阶知识手册.md`、`README.md`、`GLOSSARY.md` 中「`--no-shell` 只和 `-c` 一起用」「剥掉 `sudo`」「脚本不能带 `--no-shell`」的说法同步改；两处手册措辞（外层 `sh -c` 理由、`sh` 可获得性）随之后统一写手册时定。
- ADR-0031、ADR-0073、ADR-0075 的相关段落以更新记录标为不再约束（替代见本篇）；ADR-0075 标记口径文字另行更正，代码与黄金串不动。

## 备选方案

| 备选 | 否掉的原因 |
| --- | --- |
| `--no-shell --sudo` 仍只把 `sudo` 加在原文最前（`sudo <原文>`） | 复合命令、管道、重定向只提权一部分，不满足「给了 `--sudo` 就真的以 root 跑」；按命令形态判 `sudo` 位置又把复杂度引回来 |
| `sudo` 的 shell 写 `sh` 不钉路径 | 经 sudo 的命令查找受 `secure_path` 与目标机 sudoers 影响，同批机器不可预测 |
| 脚本支直执 `sudo "$f"` | 无 shebang 时与不带 sudo 的 `"$f"`（外层 `sh` 有 `ENOEXEC` 回退）行为不一致，且要多写一条失败解释 |
| `-s --no-shell` 仍拒，维持 ADR-0031 | 使用者在裸环境跑脚本只能塞进 `-c`；「剥环境与配置解释器」与「脚本必须先落文件」本不冲突，落文件段需要宿主时保留一层即可 |
| `-s --no-shell` 落盘后用 `/bin/sh "$f"` 或 `. "$f"` | 不走 shebang，脚本声明什么解释器都失效，等于替远端决定了 sh；`$0` 也不是文件全路径 |
| 保留 `noShellSudoGate`，确认后仍按登录用户跑 | 与「`sudo` 是独立身份入口」相悖，且出厂默认配置下裸 `--no-shell` 也弹门、文案不实 |
| 给落盘文件只设 600 不补可执行位 | 路径直执与 `sudo` 都执行不了 |

## 复审

- **实测（2026-12-15，WSL2 Ubuntu 26.04 sshd，`127.0.0.1:2201`，账号 `sshfleet` / NOPASSWD sudo，当前二进制）**：
  - `--no-shell` 下进程环境无 `[env]`：配置里加 `AUDIT_ENV = "present"`，不带 `--no-shell` 时 `echo "$AUDIT_ENV"` 得 `present`，带 `--no-shell` 时 `printenv` 无 `AUDIT_ENV`、`echo` 得空（目标机 `bash` 对未导出的 `$TERM` 自填 `dumb`，原生 `ssh` 会话同样如此，不是工具注入）。
  - `-s --no-shell` 的 `$0` 为 `/dev/shm/<名>` 全路径：脚本打印 `argv0=/dev/shm/perm.sh`，带与不带 `--sudo` 同。
  - `--sudo` 时 `id -u` 为 0：`-c 'id -u'` 与 `-s` 脚本两条路径、带与不带 `--no-shell` 都得 `0`；对照 `--no-sudo` 为 `1001`。
  - `chmod 700` 后非 sudo 与 sudo 两条路径都跑得起来：`-s --no-shell` 脚本内 `stat -c %a "$0"` 得 `700`，非 sudo 与 `--sudo` 均成功；对照普通 `-s` 为 `600`。
  - 带与不带 shebang 各验一次：`#!/bin/sh` 脚本与无 shebang 脚本在 `-s --no-shell` 下、非 sudo 与 `--sudo` 均成功，`$0` 为全路径、uid 分别为 `1001`／`0`。
- 「目标机找不到 `sudo` 命令」是已知会失败的现场，本轮不处理失败观测，只承认它存在；其退出码与命令失败不可分的缺口留待另议。
- `sudo /bin/sh -c 'exec "$1"' _ "$f"` 在目标机无 `/bin/sh` 时失败，属已知前提；这类机器是否还有 sudo 未验证。
- 无 shebang 脚本在 `sudo /bin/sh -c 'exec "$1"' _ "$f"` 下由 `/bin/sh` 兜底：2026-12-15 在 Ubuntu 26.04 的 `/bin/sh`（dash）上实测成功（`$0` 全路径、`id -u` 为 0）；其他发行版未复验。
- 外部 `/etc/sudoers` 的 `secure_path`、`env_reset`、`requiretty` 等限制对 `sudo /bin/sh -c` 的影响沿用 ADR-0024 的取证边界；不逐发行版分档。
