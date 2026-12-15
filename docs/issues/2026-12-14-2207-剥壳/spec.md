# 剥壳：`-s` 与 `--no-shell`、`--no-shell` 与 `sudo`

**Status:** needs-triage

## Problem Statement

两处拧着：

- **`-s` 带 `--no-shell` 被闸门直接拒**：`--no-shell 只能和 -c 一起使用`。想在「不注入环境、不提权」的环境里跑脚本，今天只能改成 `-c` 把脚本内容整条塞进命令行。
- **`--no-shell` 遇 `sudo` 会先问「本次丢弃 sudo」**。使用者给了 `--sudo` 本来就是要提权执行，两个都要的人只能二选一。

## Solution

- `-s` 放开 `--no-shell`：落文件照旧——那是 `-s` 的投递，不算外壳；剥掉环境段、locale 片段与 `sudo`，执行部分是 `解释器 全路径`。
- `--no-shell` 与 `sudo` 不再互斥。脚本那支形态清楚；命令那支未解，见 Q2。

## User Stories

1. 作为运维，我希望 `--no-shell` 时工具不注入任何环境预设，命令尽量按原样到目标机执行。
2. 作为运维，我希望 `--no-shell` 下跑脚本时，脚本仍先落成文件再执行，`$0` 是全路径。
3. 作为运维，我希望给了 `--sudo` 就真的以 root 跑，哪怕同时给了 `--no-shell`。
4. 作为运维，我希望脚本落文件失败时看得出来，而不是显示成「命令失败(退出码1)」。

## Implementation Decisions

- 落文件步骤与 `--no-shell` 无关，任何组合下都在：探目录、`rm -f`、`umask 077`、`set -C`、`cat > 文件`、载荷标记、收尾 `rm`。
- 剥的三样：环境段、locale 片段、`sudo`。
- 执行仍在外层 `sh -c` 之内——那层壳留着是因为落文件那几句要用它，不是因为它要设环境。
- 外层 `sh -c` 保留；目标机具备 `sh` 算基础前提，不想依赖它的走 `--no-shell`。

## Testing Decisions

- 目标机：Windows 开发机 + WSL2 的 Ubuntu 26.04 sshd（`127.0.0.1:2201`，`sshfleet` / NOPASSWD sudo）。
- 验收至少能看出三件事：`--no-shell` 下目标进程环境里没有 `[env]` 那几条；脚本的 `$0` 是全路径；`--sudo` 生效时 `id -u` 为 0。

## Out of Scope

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

### Q2 命令那支的 `sudo` 怎么加

`--no-shell` 不再丢 sudo 之后：

- 脚本：`sudo bash /dev/shm/x.sh` 或 `bash /dev/shm/x.sh`，前面加不加 `sudo` 就行，形态清楚。
- 命令：`-c` 的正文今天走 stdin，必须有解释器读它；`--no-shell` 时正文整条进命令行、由 sshd 的登录 shell 解析。要提权就得在命令行最前面加 `sudo`，但那样「正文整条进命令行」的转义、长度上限、日志里那一行的形态都要重新算。开发者原话：「命令那个不好弄啊。命令必须得用解释器包裹住才行，这个还不太好弄。」

**未定，搁置。**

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
- 配置来的 sudo 与 `--su` 同效时：给提示「su 会让 sudo 失效」，问是否继续，y/n，默认 y 继续、n 退出；继续后本次按 `su` 生效，sudo 失效。提示应出在 `noShellSudoGate` 之前。
- 命令行同时输入 `--su` 与 `--sudo`：两开关互斥，照旧拒（不靠提示放行）。
- 待定：非交互 `--yes` 下是自动按默认 y 继续并留痕还是拒绝（现有 `noShellSudoGate` 的 `--yes` 留痕写着「登录用户/不含 sudo」，与实际走 `su` 矛盾）。
