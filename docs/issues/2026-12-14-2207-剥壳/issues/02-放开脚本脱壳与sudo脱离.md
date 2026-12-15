# 02: 放开 `-s --no-shell`，`sudo` 脱离 `--no-shell`

**要做的**：使用者能同时给 `-s` 与 `--no-shell` 跑脚本（先落盘、再按路径直执，解释器交给脚本自带的 shebang），也能在 `--no-shell` 下用 `--sudo` 真的以 root 执行；两者不再互斥，也不再弹「sudo 不生效」的确认门。

- **闸门**（`internal/gate/run.go`）：`--no-shell` 与 `-s` 不再被拒；`-a`、上传、下载、批量改密仍拒，`message.RefuseNoShellWithOtherMode` 的文案改为点明 `--no-shell` 只和 `-c`／`-s` 一起用。`internal/gate/confirm.go` 删除 `noShellSudoGate`；`internal/message/confirm_rows.go` 删除 `NoShellDropsSudoNotice`、`NoShellDropsSudoPrompt`、`NoShellDropsSudoTrace` 及对应测试；`message.IdentityLabel` 去掉 `!p.Run.NoShell`，出厂 `execution.sudo = true` 下 `--no-shell` 的身份就是 `root`，不想提权用 `--no-sudo`。参数屏「解释器」行在 `--no-shell` 下仍提示「原样下发，本次不生效」（`-c` 与 `-s` 都不读该配置）。`gate/confirm.go` 里已过时的解释器回退注释一并改准。
- **解析站新形态**（接五维形状与固定槽位）：`Raw` 只剥环境段、locale 段与配置解释器；`sudo` 不在剥除范围，由身份维度定形态。
  - `-c --no-shell`：原文直下；带 `--sudo` 固定为 `sudo /bin/sh -c '<原文>'`，原文经 `criterion.SingleQuoted`，`/bin/sh` 写绝对路径，不按命令是否复合分情况。
  - `-s --no-shell`：落文件段与收尾段照旧，外层 `sh -c` 只为这两段留宿主；落盘后补 `chmod 700 "$f"`；执行核心不带 `--sudo` 是 `"$f"`（外层 `sh` 对无 shebang 走 `ENOEXEC` 回退），带 `--sudo` 是 `sudo /bin/sh -c 'exec "$1"' _ "$f"`（`$f` 未 export，经 `"$1"` 传，内层 `exec "$1"` 仍按 shebang 走、无 shebang 由 `/bin/sh` 兜底）；`$0` 是全路径；`[interpreter]` 不参与。
  - `su` 的组合不变：`su - -s /bin/sh` 自带的那层壳不算 `--no-shell` 要剥的外壳，`-c --no-shell --su` 的下发行照旧。
- **执行站落盘判定**（`internal/execute/run_command.go`、`run_answer.go`）：改读形状事实里的「等文件落好标记」，`landsPayload` 不再以 `p.Run.NoShell` 直接判 false——`-s --no-shell` 现在有落盘动作；落盘失败仍报「未落盘」并把退出码置空，不冒充「命令失败(退出码1)」。`su` 两支的判定方式不动。

**Blocked by:** 01

**Status:** done

- [x] `bash tools/test.sh ./internal/gate/ ./internal/parse/ ./internal/execute/ ./internal/message/` 全绿；闸门新增用例：`-s --no-shell` 放行；出厂配置 `execution.sudo = true` 下 `--no-shell` 与 `-c --no-shell --sudo` 不再弹「sudo 不生效」的门；`--no-shell -a` 仍拒且文案点明 `-c`／`-s`；`--change-password --no-shell` 与上传、下载带 `--no-shell` 仍拒。
- [x] 解析站黄金串：`-c --no-shell --sudo` 为 `sudo /bin/sh -c '<原文>'`（原文含单引号时按 `criterion.SingleQuoted` 转义）；`-s --no-shell` 含探目录、落盘、`chmod 700 "$f"`、载荷标记、`"$f"`、取码清理；带 `--sudo` 的执行核心为 `sudo /bin/sh -c 'exec "$1"' _ "$f"`；未受影响的既有黄金串逐字节不变。
- [x] 真机（Windows 开发机 + WSL2 Ubuntu 26.04 sshd，`127.0.0.1:2201`）：`-c 'id -u' --no-shell --sudo --yes` 输出 `0`；`-c 'env' --no-shell --no-sudo --yes` 的输出里没有 `[env]` 配的那几条；一个 `echo "$0"; id -u` 的脚本以 `-s --no-shell --no-sudo --yes` 跑出 `/dev/shm/<名>` 全路径与登录账号 uid；同一脚本加 `--no-shell --sudo --yes` 的 `id -u` 为 `0`；带 shebang（`#!/bin/sh`）与不带 shebang 的脚本各跑一次都成功。
- [x] `-s --no-shell` 落盘失败（目标机 `/dev/shm` 与 `/tmp` 都不可写）时，屏上/归档里是「未落盘」类报文，不是「命令失败(退出码1)」。
- [x] `bash tools/check.sh --docs` 通过。

## Comments

- 2026-12-15：工单落地；`bash tools/test.sh ./...` 全绿；WSL Ubuntu 26.04 sshd 真机验过 `-c id -u --no-shell --sudo` 输出 0、`--no-shell --no-sudo` 不注入 `TERM=dumb`、`-s --no-shell` 带/不带 sudo 与带/不带 shebang 均跑通且 `$0` 为 `/dev/shm/echo.sh`；落盘失败由 `settleSession` 单测覆盖「退出码置空 + 未落盘报文」。
