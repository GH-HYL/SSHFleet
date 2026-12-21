package message

import (
	"strconv"
	"strings"

	"sshfleet/internal/contract"
	"sshfleet/internal/criterion"
)

// 确认屏：按确认之前，把这次要做什么摊开给人看。版式逐字照老版 confirm 那一屏——
// 使用者按下回车之前看的就是它，差一个空格都会被当成「工具改版了」。
//
// 事实从纸上来（模式、命令、清单、台数、并发、超时、备注），排版只在这一处成形。

// modeRowLabel 是「执行模式」这一格的标签：确认屏的表头与 `report.txt` 的同一行都用它。
//
// 一处成形——两处各写一次，改叫法就要改两处，而它们印的是同一件事。
const modeRowLabel = "执行模式"

// 那一屏用到的颜色（老版 common/color.go 的取值，一个不改）。
const (
	ansiBrightCyan   = "\x1b[96m"
	ansiBrightOrange = "\x1b[38;5;214m"
	ansiBold         = "\x1b[1m"
	ansiBrightYellow = "\x1b[93m"
)

// confirmTitle 是横幅里那行字。前后各留的空格与老版一致，边框长度按它的显示宽度算。
const confirmTitle = "           SSHFleet - 执行选项/参数确认           "

// ConfirmScreen 是确认那一屏：横幅 + 一张两列表。
//
// manifest 是**已经遮过**的：内联清单里就写着密码，不能原样上屏。遮法住 mask，由调用方
// （闸门）取一次递进来——`message` 的依赖白名单里只有契约，不新开一条叶子之间的边。
func ConfirmScreen(p *contract.Plan, manifest string, concurrencyAdopted bool) Line {
	border := strings.Repeat("═", len([]rune(confirmTitle))+10)

	var b strings.Builder
	b.WriteString("\n" + ansiCyan + "╔" + border + "╗" + ansiReset + "\n")
	b.WriteString(ansiCyan + "║  " + confirmTitle + "  ║" + ansiReset + "\n")
	b.WriteString(ansiCyan + "╚" + border + "╝" + ansiReset + "\n\n")
	b.WriteString(infoTable(confirmRows(p, manifest, concurrencyAdopted)))
	return Line{s: b.String()}
}

// confirmRow 是确认屏表格里的一行。styled 表示 value 已自带颜色（例如填写状态行），
// 排版时原样输出；普通参数值一律由表格套橙色，不看内容长什么样。
type confirmRow struct {
	label  string
	value  string
	styled bool
}

// confirmRows 是那张表的行，次序照老版：模式与内容 → 清单与台数 → 执行参数。
//
// 空的一行（两列都空）在排版里落成一个换行，用来把表分块。
func confirmRows(p *contract.Plan, manifest string, concurrencyAdopted bool) []confirmRow {
	var t []confirmRow
	add := func(label, value string) { t = append(t, confirmRow{label: label, value: value}) }

	// 执行身份行只在上传／下载／改密出现，外加命令与脚本加了 `--su` 的那一趟：
	// 那三种模式的身份恒与登录用户或 root 有关，摆一行没有信息量（老版 2026-10-28 定）；
	// `--su` 不一样——切到哪个账号是这次要确认的事，不写出来按下回车才知道跑错了。
	switch p.Mode {
	case contract.ModeUpload, contract.ModeDownload, contract.ModePasswd:
		add("执行身份", IdentityLabel(p))
	case contract.ModeCommand, contract.ModeScript:
		if p.Run.Su {
			add("执行身份", IdentityLabel(p))
		}
	}

	// 解释器行只在命令／脚本模式出现，且只在解释器不是 bash 时占一行——默认值不必提醒。
	// 这一格问的是「是不是那个默认值 bash」，不是「是不是 shell 家族」——后者是解析站查表的事
	// （`sh`、`dash` 也算 shell 家族，但它们不是默认值，仍要占一行）。
	// 配置的解释器这次参不参与，按形状取（`DeliveryOf` 的 `InterpreterOff`），不按开关猜。
	switch p.Mode {
	case contract.ModeCommand, contract.ModeScript:
		if p.Run.Interpreter != "" && criterion.InterpreterBaseName(p.Run.Interpreter) != "bash" {
			value := p.Run.Interpreter
			if off := DeliveryOf(p).InterpreterOff; off != "" {
				value = off
			}
			add("解释器", value)
		}
	}

	switch p.Mode {
	case contract.ModeCommand:
		// 标签用「命令内容」不用「执行命令」：-c 收的是一段命令文本，后者两种读法都通，
		// 把文件名误敲给 -c 时扫一眼就过去了（老版 2026-10 定的措辞）。
		add(modeRowLabel, modeTitle(p.Mode))
		add("命令内容", p.Task.Command.Text)
		add("", "")
	case contract.ModeScript:
		add(modeRowLabel, modeTitle(p.Mode))
		add("脚本路径", p.Task.Script.Path)
		add("", "")
	case contract.ModeUpload:
		add(modeRowLabel, modeTitle(p.Mode))
		add("本地路径", p.Task.Upload.Source)
		add("远程路径", p.Task.Path)
		add("", "")
	case contract.ModeDownload:
		add(modeRowLabel, modeTitle(p.Mode))
		add("远程路径", p.Task.Download.RemotePath)
		add("本地路径", p.Task.Path)
		add("", "")
	case contract.ModePasswd:
		// 新密码逐台在清单第 5 列，不再有单值行；由下方 `清单列义` 行的「新密码」列体现。
		add(modeRowLabel, modeTitle(p.Mode))
	}

	for _, r := range answerRows(p) {
		add(r[0], r[1])
	}
	legend, status := manifestColumnRows(p)
	add("节点清单", manifest)
	add("清单列义", legend)
	t = append(t, confirmRow{label: "填写状态", value: status, styled: status != ""})
	add("节点数量", strconv.Itoa(len(p.Nodes)))
	concurrency, styled := concurrencyText(p, concurrencyAdopted)
	t = append(t, confirmRow{label: "并发数", value: concurrency, styled: styled})
	add("", "")
	if p.Run.TimeoutConnect != 0 {
		add("连接超时", strconv.Itoa(p.Run.TimeoutConnect)+"s")
	}
	// 值按模式取：上传下载印的是传输超时那一格，命令/脚本/改密印执行超时那一格。
	if secs := TimeoutSeconds(p.Mode, p.Run.TimeoutExecute, p.Run.TimeoutTransfer); secs != 0 {
		add(timeoutLabel(p.Mode), strconv.Itoa(secs)+"s")
	}
	if p.Run.Remark != "" {
		add("备注", strings.TrimSpace(p.Run.Remark))
	}
	return t
}

// answerRows 参数屏里的代填行：每条一行，含内容与它的全部触发词（顺序同命令行）。
//
// 代填会直接改远端行为，按下确认之前得看得见这次配了什么。
func answerRows(p *contract.Plan) [][2]string {
	rows := make([][2]string, 0, len(p.Answers))
	for i, entry := range p.Answers {
		rows = append(rows, [2]string{"代填 " + strconv.Itoa(i+1), AnswerDescribe(entry)})
	}
	return rows
}

// IdentityLabel 「执行身份」那一格的值：这次实际以谁的身份跑。
//
// 确认屏那一行、执行期日志那两处是同一个判断，只在这里成形；老版也只有一处。
// 第三态是 su：账号逐台不同，所以要看纸上的节点——全场一致才写得出一个账号名。
func IdentityLabel(p *contract.Plan) string {
	if p.Run.Su {
		return suIdentity(p)
	}
	if p.Run.Sudo {
		return "root"
	}
	return "登录用户"
}

// suIdentity 第三态的那一格：`su:<账号>`；同一次里账号不止一个时写「su:多账号」，
// 不拿第一台冒充全场。
func suIdentity(p *contract.Plan) string {
	first := ""
	multi := false
	for _, n := range p.Nodes {
		if n.SuUser == "" {
			continue
		}
		if first == "" {
			first = n.SuUser
			continue
		}
		if n.SuUser != first {
			multi = true
		}
	}
	switch {
	case multi:
		return "su:多账号"
	case first != "":
		return "su:" + first
	}
	// 到了这里说明纸上一个账号都没有：写裸 `su` 看不出缺的是哪一格，把缺的那一格说出来
	return "su:（未取到账号）"
}

// Delivery 是「这次怎么交付」的几句现成话：由形状算出一次，日志与参数屏各取自己那一句。
//
// 为什么住这里：这几句说的都是合成器按五维形状拼出来的那件事（套不套外壳、原文由谁解析、
// 配置解释器参不参与、命令交给谁），而站里不拼句子。取的是 `Shape`，**不按命令行开关再推一遍**
// ——`116c9dbc` 那次三处说法与实际下发的形态不符，正是各自按开关推了一遍的结果。
//
// 四格各自只有一处用地：前三格进执行期日志，最后一格上参数屏。空串表示这一句这次用不上。
type Delivery struct {
	// ParseWho 是 `--no-shell` 下这行原文由谁解析：登录 shell、sudo 的 `/bin/sh`、su 的 `/bin/sh`。
	ParseWho string

	// Runner 是脚本体落成目标机上的文件之后，由谁读这个文件执行。
	Runner string

	// Command 是「这条命令交给谁执行」那半句。
	Command string

	// InterpreterOff 是配置的解释器这次不参与执行时，参数屏那一格的说法；参与时是空串。
	InterpreterOff string
}

// DeliveryOf 按形状算这一次的交付说法。
//
// 判据全在 `Shape` 上：身份看 `Identity`，套不套外壳看 `Shell`，正文走哪条路看 `Payload`。
// `Run.Interpreter` 只是配置里的那个值——它参不参与由 `Shell` 定，不由有没有给 `--no-shell` 猜。
func DeliveryOf(p *contract.Plan) Delivery {
	d := Delivery{}

	// `--no-shell` 下各层自己的 /bin/sh 接过去解析（ADR-0083 决定二、三）。
	switch p.Shape.Identity {
	case contract.IdentitySudo:
		d.ParseWho = "命令原文经 sudo 的 /bin/sh 以 " + IdentityLabel(p) + " 身份解析、不经 stdin"
	case contract.IdentitySu:
		d.ParseWho = "命令原文经 su 的 /bin/sh 以 " + IdentityLabel(p) + " 身份解析、不经 stdin"
	default:
		d.ParseWho = "命令原文交给目标机的登录 shell 解析、不经 stdin"
	}

	switch p.Shape.Identity {
	case contract.IdentitySudo:
		d.Command = "交给 root 身份的 " + p.Run.Interpreter + "（sudo）执行"
	case contract.IdentityLogin:
		d.Command = "交给登录用户的 " + p.Run.Interpreter + " 执行"
	default:
		// su 的显示名自带 `su:` 前缀，谓语不再缀「（su）」——否则落成日志是
		// 「su:ops 身份的 bash（su）执行」。
		d.Command = "交给 " + IdentityLabel(p) + " 身份的 " + p.Run.Interpreter + " 执行"
	}

	if p.Shape.Shell == contract.ShellRaw {
		// 解释器由脚本自己的 shebang 定，配置里那个不参与（ADR-0083 决定三）。
		d.Runner = "再按路径执行，解释器取脚本的 shebang"
		if p.Shape.Payload == contract.PayloadRawInline {
			// -c 的原文直接下发，没有文件可读，配置的解释器整条都不生效。
			d.InterpreterOff = "原样下发，本次不生效"
		} else {
			// -s 的正文落成文件后按路径跑。
			d.InterpreterOff = "脚本按 shebang 执行，本次不生效"
		}
	} else {
		d.Runner = "再由 " + p.Run.Interpreter + " 读这个文件执行"
	}
	return d
}

// concurrencyText 是并发数那一格：没指定 -n 时补一句「全部并行」，让人知道这个数从哪来。
//
// 老版在出屏之前就把 args.Number 填成节点数，所以屏上写的是个数、外加一句解释。
func concurrencyText(p *contract.Plan, adopted bool) (string, bool) {
	v := concurrencyValue(p.Run.Concurrency, len(p.Nodes))
	// 采纳了并发建议：这一行加粗并注明，别让人以为原值本来就是这个数（ADR-0040 决定三）。
	if adopted {
		return ansiBold + ansiBrightOrange + strconv.Itoa(v) + "（已按建议修改）" + ansiReset, true
	}
	return strconv.Itoa(v) + suffixForUnset(p.Run.Concurrency), false
}

// concurrencyValue 是**实际生效**的并发数：没指定 -n（0）就是全部并行＝节点数；
// 指定了但比台数还多，也只能起这么多（2026-11-10，审计 05-F11）。
//
// 确认屏、`report.txt`、执行期日志三处读同一个换法。改前这里只换 0、不封顶，于是
// `-n 100` 配三台时屏上印 100、报告印 5、实际起 5——同一次运行两个并发数。
func concurrencyValue(n, total int) int {
	if n == 0 || n > total {
		return total
	}
	return n
}

// suffixForUnset 没指定 -n 时补的那半句；指定了就是空串。
func suffixForUnset(n int) string {
	if n != 0 {
		return ""
	}
	return "（全部并行）"
}

// infoTable 把两列表排成对齐的文本：标签按显示宽度补齐，值一律亮橙。
//
// 对齐用显示宽度而不是字符数——「并发数」三个汉字占六列，按 rune 数补会错位。
func infoTable(rows []confirmRow) string {
	maxLabel := 0
	for _, r := range rows {
		if w := DisplayWidth(r.label); w > maxLabel {
			maxLabel = w
		}
	}

	var b strings.Builder
	for _, r := range rows {
		if r.label == "" && r.value == "" {
			b.WriteString("\n")
			continue
		}
		label := r.label + strings.Repeat(" ", maxLabel-DisplayWidth(r.label))
		// 值默认套橙色；只有明确标记已自带样式的格子（并发建议与填写状态行）原样输出，
		// 不由值的内容猜——使用者写的命令或路径以转义字符开头时也必须照常套橙色。
		value := ansiBrightOrange + r.value + ansiReset
		if r.styled {
			value = r.value
		}
		b.WriteString(ansiBrightCyan + "▶ " + label + "-→" + ansiReset + "   " + value + "\n")
	}
	return b.String()
}

// ExecConfirmPrompt 是确认屏之后那句问句：先一条 60 个等号的分隔线，再问一句。
//
// 方括号与冒号由 ask 补（它按缺省是是还是否决定写 [Y/n] 还是 [y/N]），这里只给问句。
func ExecConfirmPrompt() Line {
	s := "\n" + strings.Repeat("═", 60) + "\n\n" +
		ansiBrightYellow + "以上确认无误，开始执行？" + ansiReset
	return Line{s: s}
}

// ConfirmSkippedLine 是非交互（--yes）跳过确认时上屏的那一行。
//
// 老版此时**不打参数屏**，只打这一行——`--yes` 是替人回答了「y」，不是替人看了屏。
func ConfirmSkippedLine() Line {
	return Line{s: ansiYellow + " [非交互模式] 跳过执行选项/参数确认环节，直接执行" + ansiReset + "\n\n"}
}

// ConfirmSkippedTrace 是跳过确认写进工具日志的那一句。
func ConfirmSkippedTrace() Line {
	return Line{s: "非交互模式（--yes）跳过执行选项/参数确认，直接执行"}
}

// StartLine 是用户按下 y 之后那两行「开始执行」。
func StartLine() Line {
	return Line{s: "SSHFleet工具" + "\x1b[34m" + "开始执行" + ansiReset + "......\n" +
		strings.Repeat("=", 50) + "\n"}
}

// CancelTrace 是确认屏上答否时写进工具日志的那一句（老版 logger.Warn 的原话）。
func CancelTrace() Line {
	return Line{s: "执行已取消，SSHFleet工具已退出"}
}

// refuseEnvelope 是「标签与载荷对不上」那一句的外壳。
//
// 正常用不到：它只在纸被造错时才出现（写着命令、装的却是脚本）。真要撞上就是内部缺陷，
// 所以话说清是「这次要做什么与装的东西不一致」，不往使用者身上推。
//
// 括号里那截由下面三个具名构造点给：闸门只交事实（有哪几份、标签是什么、装的是什么），
// 句子在这里成形（ADR-0034 决定八）。
func refuseEnvelope(what string) FatalBody {
	return bodyOf(HeadCompliance + "：这次要做什么与它的载荷对不上（" + what + "）")
}

// RefuseEnvelopeMulti 一次装了不止一份载荷：labels 是那几份的称呼。
func RefuseEnvelopeMulti(labels []string) FatalBody {
	return refuseEnvelope("同时装了" + strings.Join(labels, "、"))
}

// RefuseEnvelopeEmpty 标签说是哪一种活，载荷却是空的。
func RefuseEnvelopeEmpty(want string) FatalBody {
	return refuseEnvelope("标签是" + want + "，载荷却是空的")
}

// RefuseEnvelopeWrong 标签与载荷对不上：标签是 want，装的是 got。
func RefuseEnvelopeWrong(want, got string) FatalBody {
	return refuseEnvelope("标签是" + want + "，装的是" + got)
}
