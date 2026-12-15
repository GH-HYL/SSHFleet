# 剥壳：`-s` 与 `--no-shell`、`--no-shell` 与 `sudo`

**Status:** done

## Problem Statement

两处拧着：

- **`-s` 带 `--no-shell` 被闸门直接拒**：`--no-shell 只能和 -c 一起使用`。想在「不注入环境、不提权」的环境里跑脚本，今天只能改成 `-c` 把脚本内容整条塞进命令行。
- **`--no-shell` 遇 `sudo` 会先问「本次丢弃 sudo」**。使用者给了 `--sudo` 本来就是要提权执行，两个都要的人只能二选一。

## Solution

- `-s` 放开 `--no-shell`：落文件照旧——那是 `-s` 的投递，不算外壳；剥掉环境段、locale 段与配置解释器，脚本落盘后按路径直执，解释器交给脚本自带 shebang（`--sudo` 时固定 `sudo /bin/sh -c 'exec "$1"' _ "$f"`）。
- `--no-shell` 与 `sudo` 不再互斥：`sudo` 是 `--sudo` 独有的身份入口，与外壳策略无关。命令那支固定为 `sudo /bin/sh -c '<原文>'`（整条原文进 root 的 shell，覆盖复合命令）。

## User Stories

1. 作为运维，我希望 `--no-shell` 时工具不注入任何环境预设，命令尽量按原样到目标机执行。
2. 作为运维，我希望 `--no-shell` 下跑脚本时，脚本仍先落成文件再执行，`$0` 是全路径。
3. 作为运维，我希望给了 `--sudo` 就真的以 root 跑，哪怕同时给了 `--no-shell`。
4. 作为运维，我希望脚本落文件失败时看得出来，而不是显示成「命令失败(退出码1)」。

## Implementation Decisions

- 落文件步骤与 `--no-shell` 无关，任何组合下都在：探目录、`rm -f`、`umask 077`、`set -C`、`cat > 文件`、载荷标记、收尾 `rm`。
- `--no-shell` 剥环境段、locale 段与配置解释器；`sudo` 不在剥的范围内——它是身份入口，身份不随外壳策略开关。工具那层 `sh -c` 不一律剥：`-s --no-shell` 因落文件段与收尾段需要而保留，`-c --no-shell` 没有段落需要便直接下发原文。
- `-s --no-shell` 落盘后补 `chmod 700 "$f"`；执行核心：不带 `--sudo` 用 `"$f"`（外层 `sh` 对无 shebang 有回退），带 `--sudo` 用 `sudo /bin/sh -c 'exec "$1"' _ "$f"`（路径经 `"$1"` 传入，`$f` 未 export）。
- `--no-shell` 下 `sudo` 固定为 `sudo /bin/sh -c '<原文>'`：原文由 `criterion.SingleQuoted` 钉单引号；`/bin/sh` 钉死绝对路径，不查 PATH 与 sudo 的 `secure_path`。不按命令是否复合分情况。
- `noShellSudoGate` 及「sudo 不生效」的提示、问句、`--yes` 留痕一并删除；`IdentityLabel` 去掉 `!p.Run.NoShell`。出厂 `execution.sudo=true` 下裸 `--no-shell` 因此也以 root 执行，不想提权给 `--no-sudo`。
- 执行仍在外层 `sh -c` 之内——那层壳留着是因为落文件那几句要用它，不是因为它要设环境。
- 目标机具备 `sh` 算基础前提；`-c --no-shell` 不经工具 `sh -c`，`-s --no-shell` 因落文件段与收尾段仍要它。
- **拼接框架**：一次执行归为五维形状（载荷 `StdinDirect`/`StdinFile`/`ArgvFile`/`RawInline`、交互 `None`/`Answers`、身份 `Login`/`Sudo`/`Su`、外壳策略 `PosixHost`/`Raw`、执行核心 `Invoke`/`RawText`）。段落各带契约、内部允许各自独有命令、看不见完整形状；槽位与层序固定一处（环境 → locale → 身份起跑标记 → 落文件 → 载荷标记 → 执行核心 → 收尾）；`Su` 开新作用域，`Sudo` 按执行核心种类定形态（`Invoke` 加前缀，`RawText` 套 `sudo /bin/sh -c '<原文>'`）；外壳策略只管最外层。合成器唯一出口产出 `(Downlink, Stdin, 事实)`，替换 `downlinkOf`/`suDownlinkOf` 两份四分支；引号、标记字节各自单点。
- **执行站读事实**：事实类型进 `contract`、由解析站合成器与下发行同一次产出：要终端、要驱动代填、su 口令送法（不送 / 开跑前先写 / 见首个输出字节再写）、等身份起跑标记、等文件落好标记。闸门读同一份形状声明判冲突；执行站只读事实，四入口（普通、代填、su、su+代填）收成一个会话驱动；`Run` 的开关只留给日志、参数屏与报告展示，不再参与执行判断。本轮一起切；接口与填充同轮落地，执行站可拆两条工单（先接口与落盘判定，再收四入口）。

## Testing Decisions

- 目标机：Windows 开发机 + WSL2 的 Ubuntu 26.04 sshd（`127.0.0.1:2201`，`sshfleet` / NOPASSWD sudo）。
- 验收至少能看出三件事：`--no-shell` 下目标进程环境里没有 `[env]` 那几条；脚本的 `$0` 是全路径；`--sudo` 生效时 `id -u` 为 0。

## Out of Scope

- `sudo` 自身失败的观测（含目标机找不到 `sudo` 命令）：本轮不做，不冒充任务失败的约定留待另议。
- `-s` 的「落文件」与「执行」要不要拆成两条会话——另议，不落 ADR，也不进本轮改动。
- 上传、下载、批量改密三条路。

## Further Notes

### Q1 `-s --no-shell` 拼出来是什么

去掉的只有三样，其余原样：

```sh
sh -c 'd=; for x in /dev/shm /tmp; …; f="$d"/'x.sh'; rm -f "$f";
       (umask 077; set -C; cat > "$f") || exit 1;
       printf "\036SSHFLEET.SU.GO\036\n"; bash "$f"; r=$?; rm -f "$f"; exit $r'
```

待确认：外层 `sh -c` 留着的理由要不要一并写进手册（「落文件要用它」）。

**已定（2026-12-15）**：外层 `sh -c` 保留，理由就是落文件段与收尾段需要 shell 宿主，不是要设环境；骨架里的 `bash "$f"` 改为按路径直执——不带 `--sudo` 是 `"$f"`，带 `--sudo` 是 `sudo /bin/sh -c 'exec "$1"' _ "$f"`；写文件后补 `chmod 700 "$f"`。

### Q2 命令那支的 `sudo` 怎么加

`--no-shell` 不再丢 sudo 之后：

- 脚本：`sudo bash /dev/shm/x.sh` 或 `bash /dev/shm/x.sh`，前面加不加 `sudo` 就行，形态清楚。
- 命令：`-c` 的正文今天走 stdin，必须有解释器读它；`--no-shell` 时正文整条进命令行、由 sshd 的登录 shell 解析。要提权就得在命令行最前面加 `sudo`，但那样「正文整条进命令行」的转义、长度上限、日志里那一行的形态都要重新算。开发者原话：「命令那个不好弄啊。命令必须得用解释器包裹住才行，这个还不太好弄。」

**已定（2026-12-15）**：`--no-shell` 下 `sudo` 固定包一层 `/bin/sh -c`，形态为 `sudo /bin/sh -c '<原文>'`，原文经 `criterion.SingleQuoted` 钉单引号；`/bin/sh` 写绝对路径。这样复合命令、管道、重定向整条都在 root 下，不必按命令形态判 `sudo` 该加在哪。脚本那支的身份仍只套在执行核心外。

### Q3 外壳到底有几层

源码事实：

- 除 `--no-shell` 外，工具拼出的下发行恒以 `sh -c '…'` 包一层（`internal/parse/downlink.go` 的 `downlinkOf` 与 `suDownlinkOf`）。
- 这一层之外，sshd 还会用登录用户的 shell 以 `-c` 跑我们发去的整条串——这层我们控制不了，`--no-shell` 也去不掉。

所以：`-c`／`-s` 正常形态是「sshd 的登录 shell -c → 我们的 sh -c → 解释器」三层；`--no-shell` 是「登录 shell -c → 你的命令」两层。

`sh` 的可获得性：POSIX 要求系统提供 `/bin/sh`，主流发行版（含 BusyBox）都有；distroless 一类极简镜像可能没有，那种机器连正常 `-c`／`-s` 都跑不了，`--no-shell` 不受影响。这条要不要进手册，待定。

### Q4 已经发现、尚未有结论的事，别靠记性

本议题的 `Further Notes` 就是清单：讨论中每冒出一条就补一条编号，**不靠会话记忆**。定完的条目在条目末尾标结果（已定 → 写进 `Implementation Decisions` 或对应 ADR；不做 → 写进 `Out of Scope`），不删除。

### Q5 拼接冗余清单（待后续拼接改动一并处理）

2026-12-15 排查并复核过 `parse/downlink.go` 与执行站拼装，**没有**发现「同一段被拼两遍」或拼出来没人用的死拼接；单点拼装成立（`sealDownlink` 仍由 `parse/argv.go` 调用）。以下是确认的重复，先记录，不单独动，等 `--no-shell` 剥什么、`sudo` 怎么加等拼接规则定完后一起看：

- `downlinkOf` 与 `suDownlinkOf` 各写了一遍同形四分支（NoShell → Answer → Script → Command），段序一致；差异为 su 加 `suMarker`、`suEnvHead` 不导 PATH、外层换 `suWrapped`、`sudo` 恒不加；另 Command 分支 su 有 `suMarker`+`payloadMarker`、非 su 两者都无，已被黄金串测试钉住。两支是否合并待定。
- `-a` 取正文与落盘名的 switch 两处等价重复：`internal/parse/downlink.go:94-101` 与 `:189-197`。
- `"sh -c " + criterion.SingleQuoted(...)` 写了四处：`:126`、`:201`、`:207`、`:211`。
- `-a` 的 base64 编码与 `dropWriteEncoded` 两处各写一遍：`:103` 与 `:198-199`。
- 标记插入位置分散：`payloadMarker` 六处（`:91`、`:104`、`:111`、`:115`、`:200`、`:206`），`suMarker` 四处（`:91`、`:102`、`:110`、`:115`）。
- `:91` 与 `:115` 没有文件仍打两枚标记，是按 ADR-0075 决定 2、ADR-0073 决定 7 有意为之；问题是 `landed` 复用同一枚标记，语义拧了，且有「只见到 `suMarker`、没见到 `payloadMarker`」时的边界要复核（`run_su.go` 的 `suVerdictOf`）。
- `sealSuDownlink` 在循环内每台重复赋值 `p.Run.Stdin = body`（`:60`），该值不随账号变，可移出循环；同账号时整条拼装也重复跑。
- 节点 `Downlink` 回落逻辑逐字重复：`internal/execute/run_su.go:152-155` 与 `run_su_answer.go:35-38`。
- 输出剥离管线重复：`run_su.go:185-191` 与 `run_su_answer.go:48-60`；`strings.Contains(raw, suPayloadMarker)` 三处（`run_command.go:164`、`run_su.go:188`、`run_su_answer.go:60`）。
- 标记的 RS 字节形态各拼一份：parse 的 `markHead`/`markTail`（`internal/parse/downlink.go:136-139`）与 execute 的 `markByte` 等（`run_command.go:229`、`run_su.go:26`、`run_su.go:29`），仅名字单点在 `contract`。
- 非 su 的「脚本未落盘」收尾两处重复：`run_command.go:114-117` 与 `run_answer.go:45-48`；`dropWriteStdin`/`dropWriteEncoded` 的收尾字面量、`suMarker`/`payloadMarker` 构造也有小重复。
- `envHead` 与 `suEnvHead` 是委托关系，不算重复。
- 附带：`internal/gate/confirm.go:112` 的注释已过时（解释器回退在解析站已定）；闸门 `longestDownlink` 只量已封字段，无重算；测试为手写黄金串，不重算。

### Q6 配置的 `execution.sudo` 与 `--su`：提示「su 会让 sudo 失效」，命令行同给两开关仍互斥

现状：出厂 `execution.sudo = true`；只给 `--su`（不能同时给 `--no-sudo`，那一对已互斥）时，纸上 `Run.Sudo` 仍为真、`Run.Su` 也为真，与 `parse/argv.go` 里「su 为真时 Sudo 一定是假」的注释不符。`su` 的拼装本身忽略 `Sudo`，但 `--no-shell --su` 会因此触发 `noShellSudoGate`，屏上说的是「`--sudo` 与 `--no-shell` 同时给出」。

**已定（2026-12-15，待改；不论后续 sudo／`--no-shell` 规则怎么定，这条都要改）：**

- 配置里的 `sudo` 与 `--su` 同效、和「命令行同时输入两个开关」是两码事。触发条件写全：仅当 `execution.sudo = true` 且命令行给了 `--su`（不能同给 `--sudo`/`--no-sudo`，会撞互斥）时，纸上才同时 `Run.Sudo=true` 与 `Run.Su=true`；配置 `sudo=false` 时给 `--su` 不弹此提示。
- 配置来的 sudo 与 `--su` 同效时：给提示「su 会让 sudo 失效」，问是否继续，y/n，默认 y 继续、n 退出；继续后本次按 `su` 生效，sudo 失效。提示仍在确认段（`noShellSudoGate` 已随 sudo 脱离 `--no-shell` 删除）。
- 命令行同时输入 `--su` 与 `--sudo`：两开关互斥，照旧拒（不靠提示放行）。
- 已定：非交互 `--yes` 下自动按默认 y 继续并留痕。
