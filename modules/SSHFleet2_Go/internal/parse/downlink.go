package parse

// 下发行的拼装：交给 SSH 执行的那一条命令行，以及经 stdin 送下去的正文。
//
// 形态逐字照老版 `internal/ssh/command.go`：
//
//	sh -c 'export …; <编码判断> [sudo ]解释器'
//
// 四段各管一件事——外壳只提供「先设环境、再起解释器」的容器；环境段把 `[env]` 导进去；
// 执行身份决定 sudo 加不加；解释器决定命令交给谁。**正文不进命令行**，走 stdin，
// 所以内容不参与 shell 解析，也没有命令行长度上限（`-a` 那一支除外，它必须进命令行）。
//
// 为什么在解析站拼（建站 05 规格第三节）：ADR-0010 的补充要求「参数合规阶段拼一次、存起来，
// 量的串＝发的串」。建站 04 把它放在执行站不是判据，是包归属的连带——老版这个函数长在
// `ssh` 包里，而迁移地图把整个 `ssh` 包判给了执行站。现在搬回来：纸上一格成品串，
// 执行站只发不拼，`-a` 的长度闸门也就量得到真正要发的那条串。
//
// 单点拼装：量的串＝发的串＝日志里那一行。拼法散到两处就会各自漂移。

import (
	"encoding/base64"
	"path/filepath"
	"sort"
	"strings"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/criterion"
)

// sealDownlink 把下发行拼好放进纸里。
//
// 拼不出来只有一种情形：`--no-shell` 的原样下发没有正文可拼（见 `downlinkOf` 那一支）。
// 其余情形一律拼得出来——正文落成文件之后，解释器只读一个文件，不再需要「按语言取程序文本
// 参数」，表外解释器也能跑。
func sealDownlink(p *contract.Plan) {
	// su 那一支的下发串逐台一条：账号取自清单第 5 列，可能每台不同。拼装仍在这里做，
	// 执行站只取成品。
	if p.Run.Su {
		sealSuDownlink(p)
		return
	}
	p.Run.Downlink, p.Run.Stdin = downlinkOf(p)
}

// sealSuDownlink 给每台拼一条带 su 包裹的下发串。
//
// 纸上那个 `Run.Downlink` 只在「全场账号一致」时才填得出来：它是一条串，装不下两个账号。
// 不一致时留空，日志照「每台一条」说——拿第一台的串冒充全场会比空着更误导。
func sealSuDownlink(p *contract.Plan) {
	if len(p.Nodes) == 0 {
		p.Run.Downlink, p.Run.Stdin = suDownlinkOf(p, "")
		return
	}

	first := ""
	same := true
	for i := range p.Nodes {
		command, body := suDownlinkOf(p, p.Nodes[i].SuUser)
		p.Nodes[i].Downlink = command
		p.Run.Stdin = body
		if i == 0 {
			first = command
			continue
		}
		if command != first {
			same = false
		}
	}
	if same {
		p.Run.Downlink = first
	}
}

// suDownlinkOf 一台机器在 su 分支下的下发串与 stdin 正文。
//
// 形态照 ADR-0075 决定 2：外壳是 `su - -s /bin/sh <账号> -c '<内层>'`，`--no-shell` 时就用它；
// 其余分支由 `suWrapped` 在外层再加工具那层 `sh -c`。
// 内层段序：环境段 → 起跑标记 → 落文件 → 载荷标记 → 解释器 → 取码清理。
// 起跑标记在落文件之前不只为了顺序好看：它排在 `cat` 之后就是互锁（ADR-0075 决定 3）。
//
// `-a` 那一支与不开 su 时同形（ADR-0075 决定 9）：正文编成 base64 走命令行、落同一个文件，
// stdin 整条留给口令与代填——切了身份之后那个挑终端的程序照样能问、代填照样能答。
func suDownlinkOf(p *contract.Plan, suUser string) (downlink, stdin string) {
	run := p.Run
	// `--no-shell`：工具的外壳、`[env]` 与编码片段都不塞，正文落在命令行上；
	// su 的包裹与两枚标记照加，**工具那层 `sh -c` 不套**——它就是使用者要剥的那一层。
	if run.NoShell {
		if p.Task.Command == nil {
			return "", ""
		}
		return suCall(suMarker+payloadMarker+p.Task.Command.Text, suUser), ""
	}

	if run.Answer != "" {
		body, name := "", fixedScriptName
		switch {
		case p.Task.Script != nil:
			body, name = p.Task.Script.Body, scriptFileBase(p.Task.Script.Path)
		case p.Task.Command != nil:
			body = p.Task.Command.Text
		}
		inner := suEnvHead(run.Env, run.English) + suMarker + dropHead(name) +
			dropWriteEncoded(base64.StdEncoding.EncodeToString([]byte(body))) +
			payloadMarker + dropRun(run.Interpreter, false)
		return suWrapped(inner, suUser), ""
	}

	if p.Task.Script != nil {
		name := scriptFileBase(p.Task.Script.Path)
		inner := suEnvHead(run.Env, run.English) + suMarker + dropHead(name) +
			dropWriteStdin() + payloadMarker + dropRun(run.Interpreter, false)
		return suWrapped(inner, suUser), p.Task.Script.Body
	}
	if p.Task.Command != nil {
		inner := suEnvHead(run.Env, run.English) + suMarker + payloadMarker + run.Interpreter
		return suWrapped(inner, suUser), p.Task.Command.Text
	}
	return "", ""
}

// suWrapped 把内层那段包成 su 的一次调用，再交给工具那层 `sh -c`。
//
// 那层壳只有非 `--no-shell` 的分支要：它提供的是「先设环境、再起解释器」的容器，
// 而 su 的 `-c` 已经是一个新 shell 了。`--no-shell` 剥的就是它。
func suWrapped(inner, suUser string) string {
	return "sh -c " + criterion.SingleQuoted(suCall(inner, suUser))
}

// suCall 只是 su 那一次调用本身：账号钉单引号、内层整体钉单引号。
func suCall(inner, suUser string) string {
	return "su - -s /bin/sh " + criterion.SingleQuoted(suUser) + " -c " + criterion.SingleQuoted(inner)
}

// 标记的形态：`printf` 用八进制转义 `\036` 打那个 RS 字节，下发行里因此只有可见字符，
// 日志与报告里的「命令行」一行还读得懂。名字住 `contract`，这里只拼头尾。
const (
	markHead = `printf "\036`
	markTail = `\036\n"; `
)

// suMarker 起跑标记：身份切过去了，正文可以送（ADR-0075 决定 2）。
//
// 它在落文件那一段**之前**：排在 `cat > 文件` 之后会互锁——`cat` 等正文、正文等标记。
// 尾随的空格与分号让它可以接在环境段后面，也可以接在 `--no-shell` 的原命令前面。
const suMarker = markHead + contract.MarkerSuStart + markTail

// payloadMarker 载荷标记：文件已经写好，解释器就要启动（ADR-0075 决定 2）。
//
// 它回答的是「正文到底落盘没有」——落文件失败时这一行不会出现，退出码因此置空，
// 不退化成「命令失败(退出码1)」。
const payloadMarker = markHead + contract.MarkerPayload + markTail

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

// downlinkOf 拼这一次的下发行与 stdin 正文。**全场唯一的装配点。**
//
// 四支按「这次要干什么」分派：
//   - `--no-shell`：原样下发，不套外壳、不设环境、不加 sudo，正文也不进 stdin；
//   - 脚本：正文经 stdin 落到远端文件，再由解释器读那个文件（ADR-0075 决定 1）；
//   - 给了 `-a`：正文 base64 编进命令行、远端解码落同一个文件——stdin 整条让给代填；
//   - 命令：正文经 stdin 直接喂给解释器，不落文件（它没有 `$0` 可救）。
func downlinkOf(p *contract.Plan) (downlink, stdin string) {
	run := p.Run
	if run.NoShell {
		// 使用者在明确要求「原样执行」，不该由工具代他决定环境与身份（ADR-0031）。
		// 它只服务命令模式（闸门已把 `-s`／`-u`／`-d` 挡在外面）。
		if p.Task.Command != nil {
			return p.Task.Command.Text, ""
		}
		return "", ""
	}

	if run.Answer != "" {
		body, name := "", fixedScriptName
		switch {
		case p.Task.Script != nil:
			body = p.Task.Script.Body
			name = scriptFileBase(p.Task.Script.Path)
		case p.Task.Command != nil:
			body = p.Task.Command.Text
		}
		encoded := base64.StdEncoding.EncodeToString([]byte(body))
		inner := envHead(run.Env, run.English) + dropHead(name) + dropWriteEncoded(encoded) +
			payloadMarker + dropRun(run.Interpreter, run.Sudo)
		return "sh -c " + criterion.SingleQuoted(inner), ""
	}

	if p.Task.Script != nil {
		inner := envHead(run.Env, run.English) + dropHead(scriptFileBase(p.Task.Script.Path)) +
			dropWriteStdin() + payloadMarker + dropRun(run.Interpreter, run.Sudo)
		return "sh -c " + criterion.SingleQuoted(inner), p.Task.Script.Body
	}
	if p.Task.Command != nil {
		inner := envHead(run.Env, run.English) + sudoPrefix(run.Sudo) + run.Interpreter
		return "sh -c " + criterion.SingleQuoted(inner), p.Task.Command.Text
	}
	return "", ""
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
	dropNoDir  = `[ -n "$d" ] || { ` + markHead + contract.MarkerDirNone + markTail + `exit 1; }; `
	dropNotice = `[ "$d" = /tmp ] && ` + markHead + contract.MarkerDirTmp + markTail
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

// dropRun 起解释器读那个文件，取到退出码后清掉文件。
//
// sudo 只加在解释器上（与它原来的位置一致）：落文件由登录账号做、文件 0600，
// 提权后的解释器照样读得到；反过来把 sudo 套在整段上，`d=` 这类赋值会变成一条命令。
func dropRun(interpreter string, asRoot bool) string {
	return sudoPrefix(asRoot) + interpreter + ` "$f"; r=$?; rm -f "$f"; exit $r`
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

// sudoPrefix 执行身份那一段。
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
