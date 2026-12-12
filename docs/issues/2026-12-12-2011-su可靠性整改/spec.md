# su 可靠性整改

Status: in_progress

## Problem Statement

2026-12-12 的 `--su` 故障注入测试查出五处：

1. 红帽系 6/7 的改密问答打 `(current) UNIX password:`，工具的入场信号只有 `Current password:` 与 `Changing password for`，于是过期账号白等满执行超时，报「su 认证阶段超时」。
2. 账号本身过期（`chage -E 0`）没有分类：Ubuntu 落「su 认证失败」、CentOS 落「su 身份切换异常」，原文里的 `Your account has expired` 无人认领。
3. 口令遮罩在分类之前执行，口令与关键词撞字时把分类判据一起遮掉（1 位口令 `x` 让「账号不存在」变成「身份切换异常」）。
4. 超时到点只关会话、不杀远端进程，而关会话是同步的：远端写进程不放手时，`-t 2` 的批次 22～30 秒才收场。
5. 清单第 4、6、7 列的凭据被 `TrimSpace`，口令首尾空格被吞，认证必失败。

中文本地化环境不在本轮：开发者 2026-12-12 明示「中文环境暂时不用管」，日后自行补配置。

## Solution

入场信号补 RHEL 的三句；新增「su 目标账号已过期」一类，排在「su 目标账号不存在」之前；分类用未遮原文算、写出去之前再遮；超时收场把结果先交出、关会话放后台；凭据原值照发，只按「去空白后是否为空」判缺。

## User Stories

1. As an 运维, I want 红帽系 6/7 上的过期账号几秒内落进「su 目标账号口令已过期」, so that 不必为每台白等一个执行超时。
2. As an 运维, I want 账号过期与口令过期分开报, so that 我知道该去改到期日还是催改密。
3. As an 运维, I want 短口令或常见词口令不影响输出可读性与分类, so that 输出还能当证据用。
4. As an 运维, I want 超时的那一台不拖住整批, so that `-n` 的有效并发不塌。
5. As an 运维, I want 口令首尾带空格也能切过去, so that 别人给的怪口令不至于整批失败。

## Implementation Decisions

**入场信号。** `suExpireMarks` 增三条：`(current) UNIX password:`、`You are required to change your password immediately`、`(root enforced)`。不加裸 `New password:`——目标账号的 profile 打一句同形文字就会误判成过期并关会话。

**账号过期。** `keywords_error.conf` 的 `[[category_su]]` 新增一类，关键词 `Your account has expired`、`User account has expired`；位置必须在「su 目标账号不存在」之前，因为「su 认证失败」「su 身份切换异常」都能在同一段原文上命中，谁在前谁胜。

**遮罩与分类。** 分类仍在执行站的 `closeNode` 里算，但用未遮原文；算完再擦 `Output`、`ErrorText` 与「认不出时用原文当分类名」的那一格。`ranClean` 也在擦之前算——否则口令恰好是 `run` 一类的词时，`sshfleet.run.…` 会被遮成非报文。

**超时收场。** 到点与退出时的 `session.Close()` 都改成后台执行，节点结果先返回；底层连接随后关闭，会把后台那次 Close 解开。

**凭据原值。** 清单列的 `rawPass` 只用来判空，`resolveSecret` 收原串。加密模式下 `resolveSecret` 自己 trim 路径，行为不变。

## Testing Decisions

单测站在既有接缝上：`suWatch.observe`（递字节，看 `hasExpired`）、`categoryOf`（递一条结果，看分类名）、`closeNode`（递一张纸，看分类与擦除后的两格）、`readManifest`（递一份清单，看节点上的口令原值）。

真机 integration 走执行站入口 `execute.Run`：`--su` 切到登录账号自己跑 `id -un`；`-t 1` 的 `sleep 8` 在 5 秒内返回。缺 `SSHFLEET_TEST_HOST` 整批 skip。

## Out of Scope

- 中文本地化：开发者自理配置。
- 远端进程的强制终止：SSH exec 通道不保证，外面套 `timeout` 会改使用者命令的语义。
- 目标机没有 `su` 的专门分类、CSV 口令含双引号时的提示文案。
