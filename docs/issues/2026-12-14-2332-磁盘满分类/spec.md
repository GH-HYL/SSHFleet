# 磁盘满就是磁盘满：上传失败的分类口径

- **Status**：done
- **日期**：2026-12-14
- **关联**：ADR-0081（通道失败经命令通道量空间、inode 纳入测量、根目录已满单独分类）、ADR-0026（磁盘满改由上传前预检判定，决定 1 由 ADR-0081 取代）、ADR-0022（上传失败即回滚）

## 现场与诉求

2026-12-14 用现版本上传，不同节点给出两种分类，逐台登录看，共同点是磁盘满——**没有一条说磁盘满**。

开发者当天补充（陈述，非本仓库实测）：那批节点满的是根分区。

诉求原话：「磁盘满了就是磁盘满了……因为磁盘满了导致 SFTP 通道没建起来，用户关心这个吗？他不关心，他关心的就是磁盘满了。」

## 实测（2026-12-14，WSL sshd + loop 挂载的 64MB ext4）

| 造的形态 | 错误详情原文 | 分类 |
| --- | --- | --- |
| 70MB 传向只剩 52MB 的卷 | `/mnt/small64/w: 51.33 MB available, 70 MB needed; no file written` | **目标磁盘已满** |
| inode 耗尽（`df -h` 只用了 1%，一个文件也建不出） | `small1.bin: sshfleet.transfer.remote_file_failed: sftp: "Failure" (SSH_FX_FAILURE)` | **目标机写入失败** |
| 预检通过后别的进程把盘吃满（800 个 40KB，边传边抢） | `remote_file_failed: sftp: "Failure" (SSH_FX_FAILURE)` + `target_space_short: /mnt/small64/w: 0 B available, 29.26 MB left to send` + `rolled_back: 33 of 33 written files removed` | **上传失败已回滚** |
| 同一台机器 SFTP 完好，账号没有免密 sudo，加 `--sudo` | `sudo refused to run sftp-server: sudo: a password is required` | **目标机不支持 SFTP** |

第三行是关键：工具**测到了磁盘满、已写进错误详情**，分类名被「上传失败已回滚」抢走。第四行说明「不支持 SFTP」与观察到的现象不对应。

写失败时服务端只回 `SSH_FX_FAILURE`：上面第一行与第二行两种物理状态，原文逐字相同——**加关键词救不了**。

## 排查时的代码现状

- **三个判据点**：开工前预检（按本次总字节判，报文带 `no file written`）；写失败后再测一次（需要量按「总量减已传字节」）；通道建不起来时（`openSFTP` 失败，**完全不测**，直接发 `client_failed`）。
- **测量只读块**：排查时 `sftpAvail` 只取 `StatVFS` 的 `Bavail`／`Bfree` 乘 `Frsize`。`StatVFS` 结构本身还带 `Files`／`Ffree`／`Favail`（OpenSSH 扩展返回包也有 `f_files`／`f_ffree`／`f_favail`），inode 可测；配额不在其中。
- **测量在删半成品之后**：`putFile` 失败时先删掉自己的半成品再返回，上层才测量，腾出来的空间被算成可用。
- **分类顺序即优先级**：`keywords_error.conf` 里「上传失败已回滚」排在「目标磁盘已满」之前，判定层命中即停。

## 目标（已定）

**分类由测量结果决定，不由失败发生在哪一步决定。**

| 测量结果 | 分类 |
| --- | --- |
| 根分区 `/` 不够（通道没建起来时先量它） | 根目录已满 |
| 目标目录所在分区不够（块或 inode） | 目标磁盘已满（不管断在建通道、写第一个字节还是传了一半） |
| 量得到，且够 | 维持原判据；通道建不起来只报「SFTP 通道未建立」，不写成「不支持」 |
| 量不到 | 只说观察到的事（「SFTP 通道未建立」），不写成「不支持」 |

统计块多一条「根目录已满」；其余分类不新增。

## 已定（2026-12-15，开发者选定）

- **不复刻旧 Python 预检**：旧 `transfer_check.perform_pre_checks` 只测 `-p` 目标路径、命令通道 `df`、touch 可写测试与 2 倍余量，既不覆盖根分区满导致建通道失败，也不适用于已撤掉暂存目录的现流程。
- **测量覆盖三处**：开工前预检、写失败复测、通道建不起来时补测。前两处走 SFTP `StatVFS`（同时看字节与 `Files/Ffree/Favail` inode）；第三处只能走 SSH 命令通道，优先 `stat -f -c '%a %S %c %d'`（root 口径用 `%f`），没有 GNU stat 时退回 `df`，只按纯数字 token 取第 3 个数，容忍红帽 6 系默认 `df` 设备名折行与带空格挂载点；量不到一律降级。
- **通道建不起来时先量 `/`、再量目标路径**：`/` 不够归「根目录已满」，目标路径不够归「目标磁盘已满」，都够或量不到归「SFTP 通道未建立」（由原「目标机不支持 SFTP」改名，只陈述观察到的通道失败）。
- **分类顺序**：「上传回滚未清干净」仍排最前；「传输超时」之后、「上传失败已回滚」之前放「根目录已满」「目标磁盘已满」，测出来的具体根因压过只管清理状态的回滚分类。
- **代价/边界**：配额仍测不到；根分区满导致 SFTP 起不来仍未在本仓库真机复现，**通道失败时量空间**的链路已用「无免密 sudo + 目标卷装不下」实测走通。
- **已知边界（2026-12-15，开发者定：不改）**：根分区判满沿用硬比「可用量 < 本次上传总量或 inode 不够」。现场若 `df -h /` 只剩约 20KB、实际已建不了目录，但本次上传总量不超过这点余量时，会判够并落「SFTP 通道未建立」；不加最小门槛。

## 未证实

- 「根分区满 → 那批节点 SFTP 起不来」：现场陈述，本仓库未复现（WSL 根盘没填满）。但通道建不起来时量 `/` 的链路已实测走通（无免密 sudo 的账号建通道失败后经命令通道量到目标卷不足）；日志里错误详情的尾巴可区分：`subsystem request failed` / `sudo refused to run sftp-server: …` / `connection lost`。
- 配额满：无测量手段，无样本。
- 非 OpenSSH 服务端支不支持 `statvfs@openssh.com`：只有 OpenSSH 10.x 样本。
- 红帽 6 系 coreutils 8.4 的 `stat -f -c '%f/%a %S %c %d'` 按源码支持；本仓库只在 CentOS 7.9（coreutils 8.22）与 Ubuntu 26.04 上实跑过 `stat -f`，没有红帽 6 真机样本。

## Out of Scope

- 下载侧。
- 配额的具体测量。
- 暂存（中转）目录：当前 `--sudo` 直接以 root 写最终路径（ADR-0063），没有暂存区，「中转空间不足」这一侧没有对应物。

## 复现配方

以下命令 2026-12-14 原样粘过并跑通。目标机按 `docs/agents/按需-测试环境.md` 起（`127.0.0.1:2201`，账号 `sshfleet`）。

```bash
# 两块小卷 + 一个没有免密 sudo 的账号（root 跑）
dd if=/dev/zero of=/var/tmp/bytes.img bs=1M count=64 status=none; mkfs.ext4 -q -F /var/tmp/bytes.img
mkdir -p /mnt/small64 && mount -o loop /var/tmp/bytes.img /mnt/small64 && mkdir -p /mnt/small64/w && chmod 777 /mnt/small64/w
dd if=/dev/zero of=/var/tmp/inode.img bs=1M count=64 status=none; mkfs.ext4 -q -F -N 256 /var/tmp/inode.img
mkdir -p /mnt/tiny && mount -o loop /var/tmp/inode.img /mnt/tiny && mkdir -p /mnt/tiny/w /mnt/tiny/fill && chmod 777 /mnt/tiny/w
for i in $(seq 1 400); do touch "/mnt/tiny/fill/f$i" 2>/dev/null || break; done   # df -i 100%、df -h 1%
useradd -m -s /bin/bash nosudo && echo 'nosudo:NoSudo#2026' | chpasswd
```

```bash
# 仓库根下：编程序、备配置、造文件
mkdir -p build/repro/config && cp modules/SSHFleet2_Go/config/SSHFleet-for-linux.conf build/repro/config/SSHFleet.conf
cp modules/SSHFleet2_Go/config/keywords_*.conf build/repro/config/
(cd modules/SSHFleet2_Go && go build -o ../../build/repro/sshfleet2 .)
sed -i 's|^port       = 22|port       = 2201|; s|^user       = "root"|user       = "sshfleet"|; s|^password   = .*|password   = "Sshfleet#2026"|; s|^encrypt      = true|encrypt      = false|; s|^sudo             = true|sudo             = false|' build/repro/config/SSHFleet.conf
cd build/repro && truncate -s 70M big70.bin && truncate -s 1M small1.bin
./sshfleet2 -f 127.0.0.1 -u big70.bin  -p /mnt/small64/w/ --yes   # 目标磁盘已满
./sshfleet2 -f 127.0.0.1 -u small1.bin -p /mnt/tiny/w/    --yes   # 目标机写入失败
```

```bash
# 边传边抢盘（本次传 800 个 40KB 文件）
mkdir -p many && (cd many && for i in $(seq 1 800); do head -c 40000 /dev/urandom > "g$i.dat"; done)
( while [ -z "$(ls -A /mnt/small64/w)" ]; do sleep 0.02; done; mkdir -p /mnt/small64/junk
  for i in $(seq 1 60); do dd if=/dev/zero of="/mnt/small64/junk/j$i" bs=1M count=1 status=none 2>/dev/null || break; done ) &
./sshfleet2 -f 127.0.0.1 -u many/ -p /mnt/small64/w/ --yes       # 上传失败已回滚
wait; sed -n 1,8p "$(ls -dt history/*/ | head -1)terminal-output.txt"
# 通道没建起来：config 里 user=nosudo、password=NoSudo#2026、sudo=true，再跑 small1.bin
```

收尾：`umount /mnt/small64 /mnt/tiny`、`userdel -r nosudo`、删掉 `build/repro`（含明文口令，不进版本库）。

## Further Notes

- 旧 Python 预检已查到：在 `history/python-go` / `history/evolution` 分支的 `7d6b8cdb^` 提交里，`modules/SSHFleet_py/src/transfer/transfer_check.py` 的 `perform_pre_checks` 与 `transfer_precheck.py`；未恢复。
- 2026-12-15 复验：70MB→52MB 卷「目标磁盘已满」；inode 耗尽卷由「目标机写入失败」改判「目标磁盘已满」并带 `0 inodes available, 1 needed; no file written`；边传边抢盘由「上传失败已回滚」改判「目标磁盘已满」；无免密 sudo 账号改判「SFTP 通道未建立」；在通道失败路径上把目标卷填满再跑，经命令通道量出目标分区不足并判「目标磁盘已满」。
- 收尾配方里的临时卷与账号按文末命令清理。
