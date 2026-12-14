# 磁盘满就是磁盘满：上传失败的分类口径

- **Status**：needs-triage
- **日期**：2026-12-14
- **关联**：ADR-0026（磁盘满改由上传前预检判定，部分被 ADR-0063 取代）、ADR-0022（上传失败即回滚）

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

## 代码里读到的现状

- **三个判据点**：开工前预检（按本次总字节判，报文带 `no file written`）；写失败后再测一次（需要量按「总量减已传字节」）；通道建不起来时（`openSFTP` 失败，**完全不测**，直接发 `client_failed`）。
- **测量只读块**：`sftpAvail` 取 `StatVFS` 的 `Bavail`／`Bfree` 乘 `Frsize`。inode 与配额不在这份结构里，协议也不给。
- **测量在删半成品之后**：`putFile` 失败时先删掉自己的半成品再返回，上层才测量，腾出来的空间被算成可用。
- **分类顺序即优先级**：`keywords_error.conf` 里「上传失败已回滚」排在「目标磁盘已满」之前，判定层命中即停。

## 目标（已定）

**分类由测量结果决定，不由失败发生在哪一步决定。**

| 测量结果 | 分类 |
| --- | --- |
| 量得到，且不够 | 目标磁盘已满（不管断在建通道、写第一个字节还是传了一半） |
| 量得到，且够 | 维持原判据 |
| 量不到 | 只说观察到的事（「通道没建起来」），不写成「不支持」 |

不新增分类，统计块不变长。

## 待定（明天定）

- **路线一**：复刻旧 Python 版预检（算本次总大小 + 查目标可用；走中转时再查中转可用）。当前已有「总量 vs 目标可用」，实际增量是开工前的覆盖度：inode 满现在完全不判，配额满不判。
- **路线二**：修测量顺序与分类顺序（块满即可判出）+ 两处出口各补一次 `df`（写失败且块够时、通道没建起来时）。
- 两条不互斥：路线一管「开工前拦」，路线二管「失败后说清」。
- **要一并定的约束**：路线二在通道已死时只能走命令通道，与 ADR-0026 决定 1「不给命令通道 `df` 留兜底」相反。
- **小问号**：通道死时量哪几块盘（`/`？`-p` 那一块？）。现场满的是根分区，目标目录不一定在同一块盘上。

## 未证实

- 「根分区满 → 那批节点 SFTP 起不来」：现场陈述，本仓库未复现（WSL 根盘没填满）。日志里错误详情的尾巴可区分：`subsystem request failed` / `sudo refused to run sftp-server: …` / `connection lost`。
- 配额满：无测量手段，无样本。
- 非 OpenSSH 服务端支不支持 `statvfs@openssh.com`：只有 OpenSSH 10.x 样本。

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

- 旧 Python 版预检是开发者 2026-12-14 的陈述，本仓库没有那份代码，未复核。
- 本次排查未改代码与配置，未提交。2026-12-15 换环境，昨天那批沙盒不作数，以本文件的复现配方为准。
