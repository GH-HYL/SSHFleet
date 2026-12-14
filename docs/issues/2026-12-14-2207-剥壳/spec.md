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

## Testing Decisions

- 目标机：Windows 开发机 + WSL2 的 Ubuntu 26.04 sshd（`127.0.0.1:2201`，`sshfleet` / NOPASSWD sudo）。
- 验收至少能看出三件事：`--no-shell` 下目标进程环境里没有 `[env]` 那几条；脚本的 `$0` 是全路径；`--sudo` 生效时 `id -u` 为 0。

## Out of Scope

- `-s` 的「落文件」与「执行」要不要拆成两条会话——另议，不落 ADR，也不进本轮改动。
- 上传、下载、批量改密三条路。
- 交互/终端那一支（`-a`）。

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
