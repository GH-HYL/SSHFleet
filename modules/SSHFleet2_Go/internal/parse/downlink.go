package parse

// 下发行的拼装：交给 SSH 执行的那一条命令行，以及经 stdin 送下去的正文。
//
// 拼装只有一处：`synthesize` 按五维形状（见 shape.go）与固定槽位调用段落，产出
// `(下发行, 正文, 形状事实)`。槽位与层序固定为：
//
//	环境段 → locale 段 → 身份起跑标记 → 落文件段 → 载荷标记 → 执行核心 → 收尾段
//
// 段落各自写自己的正文、只拿自己声明的输入；谁排在哪、和谁拼由槽位决定。`Su` 不是前缀，
// 而是开一个新作用域把整段包进 `su - -s /bin/sh <账号> -c '<内层>'`；`Sudo` 按执行核心
// 定形态；外壳策略只管最外层（ADR-0082、ADR-0083）。
//
// 为什么在解析站拼（建站 05 规格第三节）：ADR-0010 的补充要求「参数合规阶段拼一次、存起来，
// 量的串＝发的串」。纸上的 `Run.Downlink`／`Run.Stdin` 与事实两格由同一次合成填出。

import (
	"encoding/base64"
	"path/filepath"
	"sort"
	"strings"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/criterion"
)

// sealDownlink 把下发行、stdin 正文与形状事实一起拼好放进纸里。
func sealDownlink(p *contract.Plan) {
	// su 那一支的下发串逐台一条：账号取自清单第 5 列，可能每台不同。拼装仍在这里做，
	// 执行站只取成品。
	if p.Run.Su {
		sealSuDownlink(p)
		return
	}
	out := synthesizeOut(p, "")
	p.Run.Downlink, p.Run.Stdin, p.RunFacts = out.downlink, out.stdin, out.facts
}

// sealSuDownlink 给每台拼一条带 su 包裹的下发串。
//
// 纸上那个 `Run.Downlink` 只在「全场账号一致」时才填得出来：它是一条串，装不下两个账号。
// 不一致时留空，日志照「每台一条」说——拿第一台的串冒充全场会比空着更误导。
// 正文与账号无关，只在首台填一次；同账号的拼装结果复用。
func sealSuDownlink(p *contract.Plan) {
	if len(p.Nodes) == 0 {
		out := synthesizeOut(p, "")
		p.Run.Downlink, p.Run.Stdin, p.RunFacts = out.downlink, out.stdin, out.facts
		return
	}

	first := ""
	same := true
	cache := map[string]synthOut{}
	var first0 synthOut
	for i := range p.Nodes {
		user := p.Nodes[i].SuUser
		out, ok := cache[user]
		if !ok {
			out = synthesizeOut(p, user)
			cache[user] = out
		}
		p.Nodes[i].Downlink = out.downlink
		if i == 0 {
			first0 = out
			first = out.downlink
			p.Run.Stdin = out.stdin
			continue
		}
		if out.downlink != first {
			same = false
		}
	}
	if same {
		p.Run.Downlink = first
	}
	// 纸面两格以 Run 上那两格为准：账号不一致时 Downlink 留空，事实也跟着留空。
	facts := first0.facts
	facts.Downlink, facts.Stdin = p.Run.Downlink, p.Run.Stdin
	p.RunFacts = facts
}

// synthOut 是一次合成交出来的三样东西。
type synthOut struct {
	downlink string
	stdin    string
	facts    contract.RunFacts
}

// synthesize 是合成器的唯一出口：输入纸与本次 su 账号，输出下发行、正文与事实。
func synthesizeOut(p *contract.Plan, suUser string) synthOut {
	sh := shapeOf(p)
	out := synthOut{facts: factsOf(sh)}
	out.stdin = payloadStdinOf(p, sh)

	inner := scopeText(p, sh)
	call := inner
	if sh.identity == identitySu {
		call = suCall(inner, suUser)
	}
	// 外层宿主：PosixHost 一律套；Raw 下只有需要落地文件、又没有 su -c 当宿主时才留一层
	// （`-s --no-shell` 的落文件段与收尾段要它）；命令原文直下时不套。
	hosted := sh.shell == shellPosixHost || (sh.hasFile() && sh.identity != identitySu)
	if hosted {
		out.downlink = hostShell(call)
	} else {
		out.downlink = call
	}
	out.facts.Downlink, out.facts.Stdin = out.downlink, out.stdin
	return out
}

// payloadStdinOf 这次经 stdin 送下去的正文：只有 StdinDirect 与 StdinFile 两种载荷有正文；
// ArgvFile 的正文在命令行上，RawInline 也没有正文。
func payloadStdinOf(p *contract.Plan, sh execShape) string {
	switch sh.payload {
	case payloadStdinDirect:
		if p.Task.Command != nil {
			return p.Task.Command.Text
		}
	case payloadStdinFile:
		if p.Task.Script != nil {
			return p.Task.Script.Body
		}
	}
	return ""
}

// scopeText 一个 shell 作用域内的槽位正文。su 的作用域是 `su -c` 的内层，其余就是唯一那层。
func scopeText(p *contract.Plan, sh execShape) string {
	var b strings.Builder
	if sh.shell == shellPosixHost {
		b.WriteString(envSegment(p.Run, sh.identity == identitySu))
	}
	if sh.identity == identitySu {
		b.WriteString(suMarker)
	}
	if sh.hasFile() {
		b.WriteString(dropFileSegment(p, sh))
	}
	if sh.hasFile() || sh.identity == identitySu {
		b.WriteString(payloadMarker)
	}
	b.WriteString(coreSegment(p, sh))
	if sh.hasFile() {
		b.WriteString(teardownSegment)
	}
	return b.String()
}

// envSegment 环境段与 locale 段：只有 PosixHost 注入；su 的作用域里环境在 `su -c` 内导出且
// 跳过 PATH（归目标账号的 profile），登录与 sudo 两支照常导出。
func envSegment(run contract.RunParams, asSu bool) string {
	if asSu {
		return suEnvHead(run.Env, run.English)
	}
	return envHead(run.Env, run.English)
}

// dropFileSegment 落文件段：探目录、清残留、写文件（`-s` 走 stdin，`-a` 走命令行上的
// base64）；`--no-shell` 下要按路径直执，写好后补 `chmod 700 "$f"`。
func dropFileSegment(p *contract.Plan, sh execShape) string {
	name := fixedScriptName
	if p.Task.Script != nil {
		name = scriptFileBase(p.Task.Script.Path)
	}
	var b strings.Builder
	b.WriteString(dropHead(name))
	if sh.payload == payloadArgvFile {
		body := ""
		switch {
		case p.Task.Script != nil:
			body = p.Task.Script.Body
		case p.Task.Command != nil:
			body = p.Task.Command.Text
		}
		b.WriteString(dropWriteEncoded(base64.StdEncoding.EncodeToString([]byte(body))))
	} else {
		b.WriteString(dropWriteStdin())
	}
	if sh.shell == shellRaw {
		b.WriteString(`chmod 700 "$f"; `)
	}
	return b.String()
}

// teardownSegment 收尾段：先取任务核心的退出码，再清掉落盘文件，不把清理的码当任务的码。
const teardownSegment = `; r=$?; rm -f "$f"; exit $r`

// coreSegment 执行核心。
//
//   - `RawText`：命令原文；`--no-shell` 下带 sudo 时套身份入口自带的壳
//     `sudo /bin/sh -c '<原文>'`（/bin/sh 钉绝对路径，原文单引号转义）。
//   - `Invoke`：一条程序调用。PosixHost 下是 `[sudo ]解释器 ["$f"]`；`Raw` 下按路径直执——
//     不带 sudo 是 `"$f"`（外层 sh 对无 shebang 有 ENOEXEC 回退），带 sudo 是
//     `sudo /bin/sh -c 'exec "$1"' _ "$f"`（`$f` 未 export，经 `"$1"` 传进 root 的 /bin/sh）。
func coreSegment(p *contract.Plan, sh execShape) string {
	switch sh.core {
	case coreRawText:
		text := ""
		if p.Task.Command != nil {
			text = p.Task.Command.Text
		}
		if sh.identity == identitySudo {
			// 整条原文进 root 的 /bin/sh，复合命令、管道、重定向一起提权，不按命令形态找位置。
			return "sudo /bin/sh -c " + criterion.SingleQuoted(text)
		}
		return text
	case coreInvoke:
		if sh.shell == shellRaw {
			if sh.identity == identitySudo {
				return `sudo /bin/sh -c 'exec "$1"' _ "$f"`
			}
			return `"$f"`
		}
		prog := p.Run.Interpreter
		if sh.hasFile() {
			return sudoPrefix(sh.identity == identitySudo) + prog + ` "$f"`
		}
		return sudoPrefix(sh.identity == identitySudo) + prog
	}
	return ""
}

// hostShell 外壳策略 PosixHost 的那层 `sh -c`：引号只在这里包一次。
func hostShell(inner string) string {
	return "sh -c " + criterion.SingleQuoted(inner)
}

// suCall 只是 su 那一次调用本身：账号钉单引号、内层整体钉单引号。
//
// `su - -s /bin/sh` 自带的 `/bin/sh` 是身份层的代价，不算工具外壳，`--no-shell` 也不剥它。
func suCall(inner, suUser string) string {
	return "su - -s /bin/sh " + criterion.SingleQuoted(suUser) + " -c " + criterion.SingleQuoted(inner)
}

// suMarker 与 payloadMarker 是解析站打进下发行的 `printf` 片段，字节形态单点在 `contract`。
const (
	suMarker      = contract.MarkerSuStartPrintf
	payloadMarker = contract.MarkerPayloadPrintf
)

// suEnvHead su 分支的环境段：与 `envHead` 同序，只是 PATH 不导出。
//
// PATH 归目标账号的 profile：工具拿标准目录盖过去，目标机 profile 里加的目录就没了，
// 命令会找不到。其余变量只有工具设，没有裁决问题。
func suEnvHead(env map[string]string, english bool) string {
	if len(env) == 0 {
		return envHead(nil, english)
	}
	rest := make(map[string]string, len(env))
	for name, value := range env {
		if name == "PATH" {
			continue
		}
		rest[name] = value
	}
	return envHead(rest, english)
}

// 落文件那一段的四个片子，顺序定死（ADR-0075 决定 4、5）：
// 探目录 → （退到 /tmp 时打一行通知）→ 定路径 → 清残留 → 写 → 起解释器 → 取码清理。
//
// 为什么探测在吃 stdin 之前：正文是一条流，读到一半不能改投别处。
// 为什么先 `rm -f`：同名残留属自己时先清掉，`set -C` 才不会挡住重跑；属别人时删不掉，
// 紧接着的写就失败——静默覆盖变成显式失败，正是要的。
// 为什么 `umask 077`：文件落成 0600。裸写实测给 `-rw-rw-r--`，同机任何用户都读得到脚本文本。
const (
	dropProbe = `d=; for x in /dev/shm /tmp; do [ -w "$x" ] && { d=$x; break; }; done; `
	// 两个目录都不可写：打一枚「哪都没落下」的标记再退。执行站据此在日志里写清断在哪一步，
	// 不必再靠「载荷标记没出现」反推（ADR-0075 决定 5）。
	dropNoDir  = `[ -n "$d" ] || { ` + contract.MarkerDirNonePrintf + `exit 1; }; `
	dropNotice = `[ "$d" = /tmp ] && ` + contract.MarkerDirTmpPrintf
	dropClear  = `rm -f "$f"; `
	dropWrite  = `(umask 077; set -C; `
)

// fixedScriptName 是取不到干净脚本名时的落点：`filepath.Base` 给出空、`.`、`..` 或根时用它。
const fixedScriptName = "sshfleet-script"

// dropHead 探测目录、定下文件路径，并清掉同名残留。
func dropHead(name string) string {
	return dropProbe + dropNoDir + dropNotice + `f="$d"/` + criterion.SingleQuoted(name) + `; ` + dropClear
}

// dropWriteStdin 把 stdin 原样抄进文件（`-s`）：`cat` 干的就是这件，零转义。
func dropWriteStdin() string {
	return dropWrite + `cat > "$f") || exit 1; `
}

// dropWriteEncoded 把命令行上那串 base64 解码进文件（`-a`）：正文只能走命令行，
// stdin 整条让给代填。防护与 `-s` 同一步（`rm -f`／`umask 077`／`set -C`）。
func dropWriteEncoded(encoded string) string {
	return dropWrite + `printf %s ` + encoded + ` | base64 -d > "$f") || exit 1; `
}

// scriptFileBase 脚本落到目标机上的文件名。
//
// 取不到干净基名（`/`、`.`、`..`、空）时用固定名：那是内核的路径解析，不是 shell 的语法，
// 转义救不回来（ADR-0075 影响）。
func scriptFileBase(path string) string {
	base := filepath.Base(path)
	switch base {
	case "", ".", "..", "/", `\`:
		return fixedScriptName
	}
	return base
}

// sudoPrefix 执行身份那一段：PosixHost 下 Sudo 只把执行核心置于 root 下，加个前缀。
func sudoPrefix(asRoot bool) string {
	if asRoot {
		return "sudo "
	}
	return ""
}

// envHead 下发行开头的环境段（含尾随空格）：`[env]` 的 export 在前，locale 片段在后。
// export 段为空时只剩片段，免得拼出多余空格。
func envHead(env map[string]string, english bool) string {
	frag := localeFragment(english)
	if prefix := exportPrefix(env); prefix != "" {
		return prefix + " " + frag + " "
	}
	return frag + " "
}

// exportPrefix 把 `[env]` 拼成那段 `export …;`（空配置返回空串）。
//
// 出厂配置只给「一组标准 PATH + 哑终端」两条，理由照老版：非交互拉起命令时 PATH 常只剩
// /usr/bin:/bin，sudo 与 python3 会 command not found；靠登录 shell 读 profile 要求目标机
// 有 bash、认 -l、profile 语法可解析，三样都不保证。TERM=dumb 则抑制彩色与转义序列。
//
// 键名排序：同一份配置每次拼出的串一样，日志与 A/B 比对才不会出现无端差异。
func exportPrefix(env map[string]string) string {
	if len(env) == 0 {
		return ""
	}
	names := make([]string, 0, len(env))
	for name := range env {
		names = append(names, name)
	}
	sort.Strings(names)

	var b strings.Builder
	b.WriteString("export ")
	for i, name := range names {
		if i > 0 {
			b.WriteByte(' ')
		}
		b.WriteString(name)
		b.WriteByte('=')
		b.WriteString(quoteEnvValue(env[name]))
	}
	b.WriteByte(';')
	return b.String()
}

// encodingFragment 下发行里那段「让目标机按字符算」的判断，POSIX sh，不含单引号。
//
// 判据是**白名单**，不是「不等于 UTF-8」：只有目标机当前 charmap 确知是单字节
// （C／POSIX／ANSI_X3.4-1968／US-ASCII），且机器上确实有 C.UTF-8／en_US.UTF-8 可选时，
// 才 export LC_CTYPE。zh_CN.GB18030、GBK、Big5 都是多字节 locale，换掉反而退化——
// 字节流在 C.utf8 下不是合法 UTF-8，`cut -c` 会从「切完整字」变成「切半个字」。
//
// 三条不变式：只动 LC_CTYPE（字符语义与提示语语言是两个轴）；永不降级（白名单外不动、
// 候选不存在不动）；永不告警（外部命令全部 2>/dev/null，不设 LC_ALL）。
//
// 候选用 `set --` 落在位置参数上、不留具名变量：sh 没有 local，用户 `[env]` 里若有同名
// 变量，赋值会连带改掉它导出的值。位置在 `[env]` 之后、解释器之前——判的是最终生效的 locale。
const encodingFragment = `case "$(locale charmap 2>/dev/null)" in C|POSIX|ANSI_X3.4-1968|US-ASCII) set -- $(locale -a 2>/dev/null | grep -Eixm1 "c\.utf-?8|en_us\.utf-?8" 2>/dev/null); [ -n "$1" ] && export LC_CTYPE="$1";; esac;`

// localeFragment 下发行里的 locale 片段：编码判断恒在，语言开关开了才多一句。
//
// 编码部分没有开关（使用者看不见，也不该让他关掉）。语言只留 `english` 这一个开关：
// 真则加一句 `export LC_MESSAGES=C`，目标机上**命令自己**的提示语统一说英文。
//
// 边界要写清：`LC_MESSAGES` 只管得到本地程序的 gettext，改不到远端 `sshd`／`pam` 那种
// **服务端**报文——分类表里那两条中文关键词就是服务端吐的，开关开了它们仍旧是中文，
// 所以中英两套都得留在表里。
func localeFragment(english bool) string {
	if english {
		return encodingFragment + " export LC_MESSAGES=C;"
	}
	return encodingFragment
}

// quoteEnvValue 把环境变量的**值**包成可直接下发的写法：一律双引号包裹，值里的双引号
// 转义成 \"。只做这一件转义。
//
// 双引号拦不住 `$`、`$(…)` 与反引号——那是**故意的**：值的语义就是交目标节点在导入时展开。
// 唯一的例外是值以 `\` 结尾，那个反斜杠会吃掉收尾引号、整条下发串变成语法错；这类值在
// 启动期就被 config 校验拦下，这里不再兜。
func quoteEnvValue(v string) string {
	return `"` + strings.ReplaceAll(v, `"`, `\"`) + `"`
}

// —— 解释器 ——
//
// 表住解析站一处：一行一个名字，只带一格机器要的东西——是不是 shell 家族。闸门那条
// 「最外层 `return`」要它；其余各格随正文落文件一起退场（ADR-0075 影响）。
//
// 表里不放句子、也不放显示顺序——面向使用者的解释器名单只剩这一张表。

// interpreterInfo 解释器登记项。
type interpreterInfo struct {
	name  string // 归一后的标准名，也是查表的 key
	shell bool   // 是否 shell 家族：闸门用它判「最外层 return」那一格
}

// interpreterTable 全工具认的解释器。
var interpreterTable = []interpreterInfo{
	{"bash", true},
	{"sh", true},
	{"dash", true},
	{"ksh", true},
	{"zsh", true},
	{"mksh", true},
	{"ash", true},
	{"python", false},
	{"luajit", false},
	{"lua", false},
	{"node", false},
	{"nodejs", false},
	{"perl", false},
	{"ruby", false},
	{"php", false},
}

// interpreterInfoOf 按归一后的标准名查表：`/bin/sh`、`zsh5`、`perl -w`、`php8.1` 都认。
func interpreterInfoOf(interpreter string) (interpreterInfo, bool) {
	name := criterion.InterpreterBaseName(interpreter)
	if name == "" {
		return interpreterInfo{}, false
	}
	for _, it := range interpreterTable {
		if it.name == name {
			return it, true
		}
	}
	return interpreterInfo{}, false
}

// isShellFamily 解释器是不是 shell 家族：归一后查表。
func isShellFamily(interpreter string) bool {
	it, ok := interpreterInfoOf(interpreter)
	return ok && it.shell
}
