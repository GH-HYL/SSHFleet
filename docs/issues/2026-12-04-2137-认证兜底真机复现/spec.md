# 认证兜底真机复现：交接文档

- **Status**：done
- **日期**：2026-12-04
- **性质**：一次性交接文档。开发者手上有一次失败执行的 `history/` 拷贝（在另一台机器上），要判定那次失败落在哪一档。这份写清已验证的事实、两处真机缺陷、怎么从零搭环境。
- **判档结果（2026-12-07）**：第一档——`no_method` 加 `attempted methods [none]`，那台 `PasswordAuthentication no` 与 `ChallengeResponseAuthentication no` 都关着，`ssh` 命令行同样登不进去，工具行为对。结论已落 ADR-0069（背景与决定四）。2.1 与 2.2 两处真机缺陷同日修掉，落点见 ADR-0069 的「更新记录」。

## 一句话现状

1.1.0 的键盘交互兜底（ADR-0069）在标准 OpenSSH 上**成立**：`PasswordAuthentication no` + `KbdInteractiveAuthentication yes` 的机器，第一遍 `[none]`、补一次后登得进去。开发者那台机器上这两个开关打开就进、关掉就进不去，账号不过期——**那台到底是「没有 keyboard-interactive」还是「有但被拒」，差别只在报错那一行的环节名，这是接手要判的第一件事**。

## 一、实测结论（2026-12-04）

环境：Ubuntu 22.04.5、`OpenSSH_8.9p1 Ubuntu-3ubuntu0.18`、`UsePAM yes`、Go 1.23.0；二进制由 `4fef4677` 直接 `go build`；工具配置 `encrypt=false`、单节点 `127.0.0.1`、`--yes`。

| 实例 | PasswordAuthentication | KbdInteractiveAuthentication | UsePAM | SSHFleet | `ssh` 客户端 |
| --- | --- | --- | --- | --- | --- |
| :2222 | yes | yes | yes | 连接成功，0.13s | 进得去 |
| :2223 | no | yes | yes | **连接成功，0.17s（两遍握手）** | 进得去 |
| :2224 | yes | no | yes | 连接成功，0.14s | — |
| :2225 | no | no | yes | 失败 `no_method`，`attempted methods [none]` | Permission denied () |
| :2226 | no | yes | no | 失败 `handshake_failed`，`unexpected message type 51 (expected 60)` | Permission denied (keyboard-interactive) |

同一套环境上另两条：

- **:2222 + 密码过期账号**：连接成功、执行失败，分类「密码过期」，错误详情是 `You are required to change your password immediately (administrator enforced).`——密码通道上工具认得出过期。
- **:2223 + 同一个过期账号**：失败 `auth_failed`，`attempted methods [none keyboard-interactive]`，报文里**没有**那句 PAM 提示，分类掉成「身份验证失败」，耗时 3.8 秒（sshd 日志里九次 `Postponed keyboard-interactive/pam`）。

## 二、两处真机缺陷（已复现，未修）

### 2.1 PAM 那句话不在 `instruction` 里

`internal/execute/client.go:260` 的回调只收 `instruction`：

```go
if s := strings.TrimSpace(instruction); s != "" {
    c.interaction = append(c.interaction, s)
}
```

真 sshd 把「密码必须马上改」放在**第一个提问**里，`instruction` 是空串。用 `x/crypto/ssh` 写个探针把三样打出来，过期账号那次是：

```
name="" instruction="" questions=["You are required to change your password immediately (administrator enforced).\nChanging password for sqexp.\nCurrent password: "]
```

只有最后一轮才出现 `instruction="The password has not been changed.\n"`。所以 `interactionText()` 只捞到「没改成」，捞不到「必须改」——ADR-0069 决定三要的那条判据在这条路上不生效。

### 2.2 `UsePAM no` 时把库的内部错误当对外的话

`:2226` 的报文是 `sshfleet.connect.handshake_failed: ssh: handshake failed: ssh: unexpected message type 51 (expected 60)`，分类落到「握手失败 / 链路抖动或中间设备截断」。真实原因是这台 sshd 的 keyboard-interactive 没有后端（`UsePAM no`），不是链路。

### 2.3 为什么单元测试是绿的

`internal/execute/auth_test.go:132` 的 `TestFallbackKeepsExpiredCategory` 盯的是假目标机 `internal/execute/fake_target_test.go:266`：

```go
ch("", "You are required to change your password immediately ...", []string{"Password: "}, []bool{false})
```

句子被塞进 **instruction**，而真 sshd 放在 **questions**；假目标机天生有键盘交互回调、天生接受。测的是自造的形状，没有真机这一维。这条路线以后任何改动，用例必须按真机形状写：question 带话、instruction 空。

## 三、接手要做的事

### 3.1 先判定那台属于哪一档

只有 `terminal-output.txt`、`SSHFleetExec.log`、`results.xlsx` 的「报错原文」能定位；`report.txt` 只有分类名，看不出是哪种，别从那里找。

| 环节名 + 库原文 | 含义 | 下一步 |
| --- | --- | --- |
| `no_method` + `attempted methods [none]` | 服务端一个方法都没接受 | 查那台的 `kbdinteractiveauthentication` / `challengeresponseauthentication` / `usepam` |
| `auth_failed` + `[none keyboard-interactive]` | 兜底真把 kbd 发出去了，被拒 | 查密码材料与账号状态，与这次改动无关 |
| `handshake_failed` + `unexpected message type 51` | kbd 开着但没后端 | 就是 2.2 |

grep（任选其一）：

```powershell
Get-ChildItem -Path "<history 根>" -Recurse -Filter terminal-output.txt |
  Select-String -Pattern 'sshfleet\.connect\.|attempted methods'
```

```bash
grep -rH "sshfleet.connect\|attempted methods" "<history 根>"/*/terminal-output.txt
```

那台上的旁证，一条就够：

```bash
sudo sshd -T | grep -iE '^(passwordauthentication|kbdinteractiveauthentication|challengeresponseauthentication|usepam|authenticationmethods)'
ssh -v 账号@目标 2>&1 | grep -i "can continue"
```

后者列不出 `keyboard-interactive`，兜底就无路可走；同时它也把「工具的问题」和「机器的配置」分开：`ssh` 同样进不去，工具报的就没错。

### 3.2 判完再决定修什么

- **`no_method`**：工具行为对。错在 CHANGELOG「只认 keyboard-interactive 的目标机连得上了」这句没有限定条件——它只在服务端真的提供 keyboard-interactive 时成立。改不改文案由开发者定。
- **`auth_failed`**：工具行为也对，问题在密码材料。
- **`handshake_failed`**：走 2.2，把这条路并进 `no_method` 的口径（说「服务端没有接受本次报出的认证方式」），不要再把库原文递到使用者面前。
- **2.1 单独成立**：与那台是哪一档无关。要把 `questions` 里的文本也作为判据来源，并补一条真机形状的用例。

## 四、从零搭这套环境

```bash
sudo apt-get install -y openssh-server
sudo mkdir -p /run/sshd /tmp/sqsshd
sudo useradd -m -s /bin/bash sqtest && echo 'sqtest:<测试密码>' | sudo chpasswd
sudo useradd -m -s /bin/bash sqexp  && echo 'sqexp:<测试密码>'  | sudo chpasswd
sudo chage -d 0 sqexp                     # 造过期账号
sudo ssh-keygen -q -t ed25519 -N '' -f /tmp/sqsshd/host_ed25519
```

每个实例一份配置，实例之间只改 `Port`、`PidFile` 与那两行开关：

```ini
Port 2223
ListenAddress 127.0.0.1
HostKey /tmp/sqsshd/host_ed25519
PidFile /tmp/sqsshd/B.pid
UsePAM yes
PasswordAuthentication no
KbdInteractiveAuthentication yes
PubkeyAuthentication no
PermitRootLogin no
AllowUsers sqtest sqexp
LogLevel VERBOSE
```

起停：`sudo /usr/sbin/sshd -f /tmp/sqsshd/B.conf -E /tmp/sqsshd/B.log`；`sudo kill $(sudo cat /tmp/sqsshd/B.pid)`。

探针比读代码快：`ssh.Dial` 里挂 `ssh.KeyboardInteractive(func(name, instruction string, questions []string, echos []bool) ([]string, error) { … })`，先按 `ssh.Password` 连一遍，失败后再按「password + kbd」连一遍，把回调收到的三样打出来。

上一轮在**云主机**（Ubuntu 22.04）留了这套：`/home/user/sq-verify` 下有 `src`（Gitee 克隆）、`SSHFleet`（二进制）、`run/`（工具配置与 history）、`probe/`（探针），`/tmp/sqsshd/` 是五份 sshd 配置与日志。新会话若落在同一台可直接用，否则照上面重搭，十分钟。

## 五、代码落点

- `internal/execute/client.go:58` `connect`：两遍式兜底的主流程
- 同文件 `:91` `mayFallback`、`:92` `noneOnly`：方括号里只有 `none` 才补一次
- 同文件 `:214` `authMethods`、`:244` `withKeyboard`：第一遍不挂 kbd，只有兜底那次挂
- 同文件 `:260` `keyboardInteractive`、`:264`：2.1 的落点
- 同文件 `:275` `interactionText`：同一句只留一次的拼接
- `internal/execute/auth_test.go:132`、`internal/execute/fake_target_test.go:266`：假形状用例

## 六、边界

- **ADR-0070 不动**：`-k` 只走密钥、不兜底；加 `-k` 打只认 kbd 的机器，失败是设计。
- **不常挂 keyboard-interactive**（ADR-0069 决定一）：代价会落到每台密码错的机器上。
- **判据仍取协议层事实**：不做整句模糊匹配；取不到方括号就不重连。
- 改代码带 CHANGELOG 条目；版本号只由 `tools/release/release.py` 改，`main.go` 那行不手写。
- Windows 侧跑 `go test` 会多出两类假红，先读 `docs/agents/按需-测试环境.md`。

## 七、建议技能

- `/diagnosing-bugs`：拿到日志后先把那台钉到三档里的一档，再动手。
- `/tdd`：2.1 的修法先写用例，按真机形状（`questions` 带话、`instruction` 空）。
- `/commit-then-diff-review`：提交前后核这一轮改动。

## 八、未决

1. 开发者那台到底属于哪一档（3.1），要等日志到手。
2. `no_method` 这条路要不要在报文里点明「本次报了哪几种方法、服务端一个都没接受」——现在只有库原文，使用者读不出来。
3. 2.1 的取法：把 `questions` 里所有提问都收进判据，还是只在 `instruction` 为空时取第一个提问。前者会把 `Password: ` 这类提示也带进来，后者更窄但要先定「哪一问才算」。由开发者定。
