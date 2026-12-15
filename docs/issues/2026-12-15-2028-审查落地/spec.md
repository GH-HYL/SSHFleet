# 审查落地：报错不崩、文字跟形状走、判据表少一份循环

Status: done

- **日期**：2026-12-15
- **关联**：ADR-0067（动结构只认未用依赖与真发生过的「改了 A 不得不改 B」）、ADR-0044（纸只装事实、句子归 message）、ADR-0032（依赖方向与写盘归属）、ADR-0034（拒绝与「起不来」是两种失败）、ADR-0012（收益只算业务正确性、改动面、维护成本）

## Problem Statement

2026-12-15 的架构审查提了五处，逐条回到源码与提交历史核过，三处成立、一处不成立、一处只剩产品决定。成立的三处，落到运维身上是这样：

1. **「起不来」可能崩在正要报错的那一刻。** 每条原因一个类别，模板按类别在 `message` 里一对一写；漏一条，程序就在拼这句话的时候 panic。全仓没有 `recover()`，所以真撞上时使用者看到的是进程崩掉，日志也留不下——而他本来只是想看那句「配置第几行写错了」。
2. **执行日志与参数屏说的交付形态，是按命令行开关再推一遍的。** 真正发下去的那条串由合成器按五维形状算出；而「原文交给谁解析」「配置的解释器这次生不生效」「这条命令交给谁执行」三处文字，各自拿 `--no-shell`／`--sudo`／`--su` 再推一次。`116c9dbc` 就是推错了：`--no-shell` 放开之后，帮助、参数屏、执行日志三处说法没跟上实际形态。其中 `commandWho` 更脆——它拿 `message.IdentityLabel` 的显示名比字符串（`"root"`／`"登录用户"`），`message` 一改措辞，它就静默滑进 else 分支，日志照写、分类照跑，只是说的话不对。
3. **判据表的分类校验写了两份。** 名字非空、同块不许重名、关键词不许空项这三条，`buildCategories` 与改密表 `category` 的那段循环各写一遍，只有类别名与 Place 不同。两份一旦漂移，同一种配置写错会报出两个不同的名字，运维按日志里的名字去翻手册就翻不到。

## Solution

缺模板时不再崩，给一句带类别标识的兜底，并有一条测试在没有模板时当场红；「交付形态」这些话由形状算出一次，日志与参数屏各取，不再按开关各推一遍；判据表的分类循环合成一处，两边只交类别与位置，屏上的措辞一字不改。

## User Stories

1. As an 运维, I want 任何一份配置写坏都出一句话而不是进程崩掉, so that 我能照着那句话去改。
2. As an 运维, I want 执行日志与参数屏说的交付形态和真正发下去的那条命令一致, so that 事后翻日志不会被错误说明带偏。
3. As an 运维, I want 同一种配置写错只有一个名字, so that 我按日志里的名字就能搜到手册里那一段。
4. As an 维护者, I want 加一条新原因却漏写模板时当场被测试抓住, so that 不是我上线之后撞见崩溃。
5. As an 维护者, I want 交付形态只有一处算法, so that 改形态规则时不必记着三处文字。

## Implementation Decisions

**缺模板不崩。** `internal/message/cannot_start.go` 的 `reasonText` 与 `rowItemText` 末尾两处 `panic(...)` 换成兜底句。兜底句 MUST 带 `string(r.Kind)`，不带格式化动词，**不包装成使用者语**——按 `docs/agents/按需-给使用者看的文字.md`，这是程序缺陷那一类，保留现场。

**对账测试用源码枚举。** `internal/message/cannot_start_test.go` 读 `internal/contract/cannot_start.go`，用 go/parser 收集全部 `CannotStartKind` 常量，逐个递 `message.CannotStartBody`，断言正文**不以兜底句的前缀开头**。手写名单自己也要人维护，等于把要防的事换了个地方；用源码枚举才真的对得上账。`modules/SSHFleet2_Go/exec_log_test.go` 已有用 go/parser 读源码的先例。

**交付形态归一处。** `internal/message` 新增一个读 `contract.Shape` 出片段的函数，管两件事：原文由谁解析（登录 shell／sudo 的 `/bin/sh`／su 的 `/bin/sh`）、配置解释器这次生不生效（`-c` 原样下发、`-s` 按 shebang）。片段只是半句，整行的版式仍归调用方。

- `internal/execute/log_session.go` 的 `noShellParse`、`commandWho`、`scriptBlock` 里「再由 X 读这个文件执行」那一支都取它。
- `internal/message/confirm.go` 的解释器行取同一处，不再自己 switch `Run.NoShell` 与模式。
- `commandWho` 的判据从显示名改成 `Shape.Identity`，显示名只用来填那半句。
- **不新增包依赖**：`execute` 已依赖 `message`，`message` 已依赖 `contract`，ADR-0032 的权限表一行都不用动。

**判据表只抽分类循环。** `internal/parse/tables.go` 的 `buildCategories` 收节名、Place、三条错名（外加「空项那条要不要带条目序号」），改密表的 `category` 块改成调它。`KeywordsCat*` 与 `PasswdCat*` 两套错名都留着——屏上措辞不同，句子仍归 `message`。

**不动的三样。** 帮助屏的 `--no-shell` 说明（静态选项说明，打帮助屏时还没有纸）；危险规则表的逐条验（六键、四档等级、正则编译、列宽，与分类表不是一件事）；读文件／分词／认键／空节那四步（三份表各不相同，合成通用装载层要挂回调，正是 ADR-0067 判过的那种壳）。

## Testing Decisions

**接缝三处，都是现成的，不新开：**

1. 横切包 `message` 的那一件事——递一张「起不来」纸、收一屏字（`CannotStartBody`）。对账测试与兜底都经这里观察。
2. 站的入口——`execute` 包内 `logSessionHead` 一族，既有 `TestLogSession*` 已按字面量钉住日志行。
3. `message.ConfirmScreen`，既有 `TestConfirmScreenInterpreterLineForNoShell` 与 `...ForNoShellScript` 已钉住参数屏那一行。

**不测私有函数**：`reasonText`、`commandWho`、`buildCategories` 都不直接调；一律经上面三个入口。

**期望值独立于被测代码**：断言的字面量照现有屏与日志上的原话抄，不由被测代码再算一遍。

**既有用例补了什么**：只补 `Shape` 那一格（真跑时它由解析站算好随纸来，测试里原先没有），期望字面量一字未改——这样「屏与日志的字节没动」仍由它们钉着。

**现状**：`bash tools/test.sh ./internal/message/ ./internal/parse/ ./internal/gate/ ./internal/execute/` 与 `bash tools/check.sh --docs` 在 2026-12-15 原样跑过，全绿——这是本轮三条工单的起点基线；收尾时 `bash tools/test.sh ./...` 也全绿。

## Out of Scope

- **身份三层不合并。** `Run.Su`／`Run.Sudo`／`Run.NoShell` 与 `Shape`、`RunFacts` 同时住在纸上，审查提议只留算完的那一层。不做，理由是那道要判「配置里的 sudo 默认碰上 `--su`」的门（`internal/gate/confirm.go` 的 `suOverridesSudoGate`）读的正是 `Run.Sudo` 这个「配置默认」的载体；开关撤下纸，它就没有东西可判，只能再加一格派生事实——纸变宽，不是变窄。按 ADR-0067 的尺子，这里既没有未用依赖，加 `--su` 那两次提交也是「加一个新能力」必然的多点改动，不是「改了 A 不得不改 B」。开发者 2026-12-15 定了「不搞」，理由与重开条件记在 ADR-0084。
- **拒绝屏分不分。** 闸门拒绝与「起不来」在屏幕上共用一个 `[ERROR]` 壳，与 ADR-0034 把两者分成两种失败的类型不一致。这是使用者可见面的产品决定，等开发者拍板；另开工单。附带一条：闸门取 `archive.ToolLogPath` **不是**问题——ADR-0032 写明「路径只能从 `archive` 拿」，`archive` 是横切包不是站，它不是「站伸手到归档布局」。
- **按族把一百多个类别收成四条模板。** 会把一副一句的具体措辞压成四句通用话（例如「改密配置第 N 条 step 缺少 keywords（提示原文）」这类指示就没了），撞 ADR-0044 与「屏字节不变」的底线。
- **把运行日志整段句子搬进 `message`。** 运行日志是给开发者看的现场，按 `docs/agents/按需-给使用者看的文字.md` 就该留在站里；搬过去还要改 ADR-0032 的权限表。本轮只搬「交付形态」这一处派生事实，不搬版式与其余措辞。
- **判据表装载做成通用规格。** 见 Implementation Decisions 末段。

## Further Notes

- **核对结论（2026-12-15，源码与提交历史，未跑 A/B、未真机）**：契约里一百一十二个类别常量、`message` 里一百一十一个 `case`（`CannotStartKeyGenFailed` 与 `CannotStartKeyEncryptFailed` 共用一个），今天一条不漏，所以那条 panic 是潜在风险、不是现成缺陷；全仓没有 `recover()`。
- **审查报告里四处对不上源码或查不到出处**，本轮不据它们下判断：「近三百次提交、cannot_start 两份是最热的生产文件」（仓库一千零六十六次提交，最热是 `guard/redline.go`、`main.go`、`parse/argv.go`、`gate/run.go`）；「执行站中文字面量七十行、其余四站合计三行」（实测一百零九行与三十六行，`parse` 一台就三十一行）；「只有两个类别用得上逃生格」（三个读 `Key`、两个用 `Rows`）；「上一轮 2026-11-23 已提拒绝屏」「`gate/run.go:131` 的注释在解释这件事」（仓库里查不到那条记录，131 行是判断语句不是注释）。
- **运行日志里的中文句子数量不是缺陷。** 它按口径就该留在执行站，`109` 这个数只用来驳报告的口径，不是本轮要处理的东西。