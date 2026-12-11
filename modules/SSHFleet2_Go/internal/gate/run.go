package gate

import (
	"strings"

	"sshfleet2/internal/archive"
	"sshfleet2/internal/ask"
	"sshfleet2/internal/contract"
	"sshfleet2/internal/criterion"
	"sshfleet2/internal/message"
)

// 闸门的唯一口子：递一张纸，收「一个拒绝」（nil 表示放行）。
//
// 它只管裁量：参数搭配、互斥、取值、危险命令、使用者当场喊停。它不读文件、不读配置、
// 不读判据表——纸上前一站给什么它就判什么。它也不打屏、不拼句子：每条判据只交事实
// （哪一条没过、哪个选项、哪段原文），句子由 message 造，屏由塔尖或 ask 打出去
// （ADR-0034 决定八、ADR-0028 决定一）。

// Run 判这张纸放不放行。
//
// skipConfirm 是「这次别出屏」：解析站带上来一条延后的「起不来」时，塔尖把它递进来——
// 这一趟注定要退，第七层确认段整段走不到（屏、`--yes` 那行、上传内容树、并发建议都不出）。
// 闸门不知道那条失败是什么，也不需要知道：它只认「这一趟不问人」这一件事实
// （ADR-0052 决定五）。
//
// **这一棒等宽，不造新纸**：放行时塔尖把递进来的同一张 `contract.Plan` 交给执行站，
// 闸门既不新增数据格，也不另外包一层。它按纪律一格数据都不许加，放行又没实质结论，
// 正是 ADR-0032 决定三那条边界的原句——「两张纸一样宽……就不该造两次，直接递上一份」；
// ADR-0035 末尾 2026-11-02 的更新记录把这一棒钉成「等宽」，决定一那句「造成一张新纸」
// 对闸门不再约束（换口径的执行→结算、结算→报告两棒仍各自新造）。
//
// 第二个返回值是「留给日志的一句话」：非交互（--yes）跳过危险命令确认时要留痕，而日志句柄
// 在塔尖手里（闸门不持有它），所以闸门把这个事实交上去，由塔尖落盘。
//
// 判的先后照 ADR-0052 决定二那张表：词法、结构、搭配取值必填、判决、人点头。同一份命令里
// 错两处时，使用者先看到哪一句由这个顺序定。
func Run(p *contract.Plan, skipConfirm bool) (Refusal, message.Line) {
	if r := parseRefusal(p); r != nil {
		return r, message.Line{}
	}
	if r := modeRefusal(p); r != nil {
		return r, message.Line{}
	}
	if r := argumentRefusal(p); r != nil {
		return r, message.Line{}
	}
	if r := valueRefusal(p); r != nil {
		return r, message.Line{}
	}
	if r := manifestRefusal(p); r != nil {
		return r, message.Line{}
	}
	// 第三层收尾：脚本后缀没配到解释器时那一问。它的答案改变下发行（回退到哪个解释器），
	// 所以它是取值的一部分，排在判决之前（ADR-0052 决定二）。
	if r, note := fallbackQuestion(p); r != nil || note.Text() != "" {
		return r, note
	}
	// 判决：禁止档是结论（当场退），提醒档是结论后紧跟一问。**它的留痕不能提前返回**——
	// 提醒档在 --yes 下放行之后还要往下走，走到确认段那半句「跳过确认」；早先这里
	// 一 `return` 就丢了一行（审计 D 族）。
	var notes message.Line
	if r, note := dangerRefusal(p); r != nil {
		return r, note
	} else {
		notes = message.JoinLines(notes, note)
	}
	// 材料那一层（ADR-0052 决定二的第五、六层）：脚本体空、太大、最外层写了 return。
	// 排在判决之后——判决那一层用得到正文，先由它说；三种脚本只要命中一条就跑不出正确结果，
	// 所以都在开跑前拒，一个节点都不连。
	if r := scriptRefusal(p); r != nil {
		return r, notes
	}
	// 信封合法性排在最后一道：前面几条判的都是「这次给的东西对不对」，
	// 这一条判的是「纸本身有没有被造错」——它不该抢在人的毛病前面报。
	if r := envelopeRefusal(p); r != nil {
		return r, notes
	}
	// 一至四层都过了：工具对这次输入做过的事，现在说得出口了（ADR-0052 决定九）。
	// 放在「别出屏」之前——那关的是确认段，不是这些事实。
	showNotices(p)
	if skipConfirm {
		return nil, notes
	}
	r, note := confirmRefusal(p)
	return r, message.JoinLines(notes, note)
}

// scriptRefusal 脚本体那三条：空、超上限、最外层 return（ADR-0075 决定 7、8）。
//
// 三条都照解析站量好的事实判（`p.Task.Script.Facts`），闸门不看脚本文本、也不读文件。
// 同一次只报头一条：修好它重跑，才看得见下一条。
func scriptRefusal(p *contract.Plan) Refusal {
	s := p.Task.Script
	if s == nil {
		return nil
	}
	switch {
	case s.Facts.Empty:
		return refuse(message.RefuseScriptEmpty())
	case s.Facts.LimitMB > 0 && s.Facts.Bytes > s.Facts.LimitMB*1024*1024:
		return refuse(message.RefuseScriptTooLarge(s.Facts.Bytes, s.Facts.LimitMB))
	case s.Facts.TopReturn:
		return refuse(message.RefuseScriptTopReturn())
	}
	return nil
}

// envelopeRefusal 验信封：标签说是哪一种活，载荷就得是那一份、而且只有那一份。
//
// 这条只在纸被造错时才响（写着命令、装的却是脚本），正常使用撞不上——所以它的话说得直白，
// 不往使用者身上推。算「输入不合规」那一类，不另立一类（ADR-0035 决定七）。
func envelopeRefusal(p *contract.Plan) Refusal {
	// 五种载荷的称呼向 `message` 要（模式名字表一处成形，ADR-0013 决定三）：闸门自己抄一遍，
	// 改叫法时这一屏就会与确认屏、报告各说各的。
	set := make([]string, 0, 5)
	for _, one := range []struct {
		mode    contract.Mode
		present bool
	}{
		{contract.ModeCommand, p.Task.Command != nil},
		{contract.ModeScript, p.Task.Script != nil},
		{contract.ModeUpload, p.Task.Upload != nil},
		{contract.ModeDownload, p.Task.Download != nil},
		{contract.ModePasswd, p.Task.Passwd != nil},
	} {
		if one.present {
			set = append(set, message.LogName(one.mode))
		}
	}
	if len(set) > 1 {
		return refuse(message.RefuseEnvelopeMulti(set))
	}

	want := message.LogName(p.Mode)
	if want == "" {
		return nil // 模式零个／多个由上一条判据报，这里不抢
	}
	if len(set) == 0 {
		return refuse(message.RefuseEnvelopeEmpty(want))
	}
	if set[0] != want {
		return refuse(message.RefuseEnvelopeWrong(want, set[0]))
	}
	return nil
}

// confirmRefusal 是闸门的最后一道：把这次要做什么摊给使用者看，问一句。
//
// 三道门与出屏的次序、以及「答了否算不算停」，全在 confirm.go 那一段里。这里只把结论
// 接上闸门的出口：拒绝就是拒绝，放行就是放行。
func confirmRefusal(p *contract.Plan) (Refusal, message.Line) {
	return confirmFlow(p)
}

// refuse 把一句正文交给终端：走 stderr，老版那副 [ERROR] 外壳，末尾附日志路径。
//
// **两格一起造**：屏幕那句带外壳与日志路径，日志那句只有正文（外壳与 `[cli]` 标签由日志包
// 补）——两者不是「同一句话的两个色码版本」，是两种形态。老版这一族全走 `fatal`，
// 屏幕上既然报了日志路径，日志里就得有这一行；漏掉它是审计 `a3` 那处差异的根。
func refuse(body message.FatalBody) Refusal {
	return newRefusalLogged(
		message.Fatal(contract.WhereCLI, body, archive.ToolLogPath(contract.HistoryDir)),
		message.TraceRefusal(body),
	)
}

// parseRefusal 解析层那三条：认不出的选项、带值选项缺值、多出来的位置参数。
//
// 三条都排在合规之前，对位老版：pflag 先报解析错，`fs.Args()` 再查多余段，
// 然后才进 CheckArguments。
func parseRefusal(p *contract.Plan) Refusal {
	for _, pr := range p.Problems {
		switch pr.Kind {
		case contract.ProblemUnknownOption:
			return refuse(message.RefuseUnknownOption(pr.Option))
		case contract.ProblemMissingValue:
			return refuse(message.RefuseMissingValue(pr.Option))
		case contract.ProblemExtraArgs:
			return refuse(message.RefuseExtraArgs(pr.Option, pr.Raw))
		}
	}
	return nil
}

// modeRefusal 模式零个或多个。多个先判：零个与多个到纸面时是互斥的，先判哪个不影响结论。
func modeRefusal(p *contract.Plan) Refusal {
	for _, pr := range p.Problems {
		if pr.Kind == contract.ProblemMultiMode {
			return refuse(message.RefuseModeMultiple())
		}
	}
	if p.Mode == contract.ModeNone {
		return refuse(message.RefuseModeNone())
	}
	return nil
}

// argumentRefusal 逐条搭配检查，顺序逐字照老版 CheckArguments。
func argumentRefusal(p *contract.Plan) Refusal {
	command := p.Task.Command
	script := p.Task.Script
	upload := p.Task.Upload
	download := p.Task.Download
	passwd := p.Task.Passwd
	path := p.Task.Path

	// --no-shell 只能和 -c 一起用（上传下载不拼下发命令，没有外壳可剥）。
	if p.Run.NoShell && (script != nil || upload != nil || download != nil) {
		return refuse(message.RefuseNoShellWithOtherMode())
	}

	// `--su` 的射程只到命令与脚本：撞上传、下载、批量改密各说一句话。
	// 与 `-a` 不再互斥——正文落文件之后 stdin 只剩口令与代填，两条分得开（ADR-0076 决定 1）。
	// 排在改密那一段之前——同一次给了 `--su` 与 `--change-password` 时，要说的是这两者
	// 互斥，而不是改密的哪一条附带判据。
	if p.Run.Su {
		switch {
		case upload != nil:
			return refuse(message.RefuseSuWithTransfer("-u"))
		case download != nil:
			return refuse(message.RefuseSuWithTransfer("-d"))
		case passwd != nil:
			return refuse(message.RefuseSuWithPasswd())
		}
	}

	// 改密与四个批量参数互斥：老版把这一段放在进任何模式分支之前（顺序也照它）。
	if passwd != nil {
		switch {
		case p.Run.Answer != "":
			return refuse(message.RefusePasswdWithAnswer())
		case path != "":
			return refuse(message.RefusePasswdWithPath())
		case p.Run.Key:
			return refuse(message.RefusePasswdWithKey())
		case p.Run.NoShell:
			return refuse(message.RefuseNoShellWithOtherMode())
		case p.Run.SudoGiven:
			// 只在命令行上**真的给了**身份开关时报：配置默认是 root 不算「给了」。
			return refuse(message.RefusePasswdWithSudo())
		}
	}

	// -p：上传时是服务器上的目录（判远端形态、要以 / 收尾）；命令与脚本用不到它。
	if path != "" {
		if upload != nil {
			if r := checkRemotePath("-p", "上传目录", path, true); r != nil {
				return r
			}
		} else if command != nil || script != nil {
			return refuse(message.RefusePathWithCommand())
		}
	}

	// -d：必须配 -p，且 -d 恒为远端路径（本机目录读不读得到归解析的材料自检）。
	if download != nil {
		if path == "" {
			return refuse(message.RefuseDownloadNeedsPath())
		}
		if r := checkRemotePath("-d", "远程路径", download.RemotePath, false); r != nil {
			return r
		}
	}

	// -u：必须配 -p（源文件读不读得到归解析的材料自检）。
	if upload != nil && path == "" {
		return refuse(message.RefuseUploadNeedsPath())
	}

	// 执行身份：三个开关两两互斥，同时给两个就是自相矛盾。事实由解析站记（纸上只有一个
	// 结论字段，装不下「两个都给」），这里只照那条事实下结论；三对各自指名是哪两个。
	for _, pair := range []string{contract.FlagPairSudo, contract.FlagPairSudoSu, contract.FlagPairNoSuSu} {
		if flagConflict(p, pair) {
			return refuse(message.RefuseIdentityConflict(pair))
		}
	}

	// -c 给了但只有空白（给空串算没给，落进「模式零个」那一条）。
	if command != nil && strings.TrimSpace(command.Text) == "" {
		return refuse(message.RefuseCommandEmpty())
	}

	// 改密的新密码只有空白（形态与解密由解析站判，闸门只管这一句）。
	if passwd != nil && strings.TrimSpace(passwd.Raw) == "" {
		return refuse(message.RefusePasswdEmpty())
	}

	// 下面两条是 `-a` 的：老版把它们放在材料自检之后（`-s` 那一段读完才轮到代填），
	// 所以位置也在这段末尾。
	if p.Run.Answer != "" {
		// 三条互斥：同一条会话该长什么样，冲突时明确报错、说明原因，不静默忽略。
		switch {
		case p.Run.NoShell:
			return refuse(message.RefuseAnswerWithNoShell())
		case upload != nil:
			return refuse(message.RefuseAnswerWithUpload())
		case download != nil:
			return refuse(message.RefuseAnswerWithDownload())
		}
		// `--su` 时再加一条：触发词不许命中 su 的口令提示语，否则那条代填会抢在口令前面
		// 往 su 的提示里写一条不相干的内容（ADR-0076 决定 4）。
		if p.Run.Su {
			if trigger, prompt, hit := suPromptCollision(p); hit {
				return refuse(message.RefuseAnswerHitsSuPrompt(trigger, prompt))
			}
		}
		// 长度：量的是**整条下发行**（老版上限 98304 字节，写死不开放配置）。
		// 理由：整条远端命令行是 sshd 以 `$SHELL -c "<整条>"` 交给内核 execve 的单个 argv 串，
		// 受 MAX_ARG_STRLEN 约束；留 25% 余量，不把线算死。
		//
		// su 那一路的串逐台一条（账号取自清单），全场一致时才填进纸上那一格——所以这里
		// 取最长的那条量，不能因为纸上空着就放过。
		if line := longestDownlink(p); line > answerLimit {
			return refuse(message.RefuseAnswerTooLong(answerBody(p), line, answerLimit))
		}
	}
	return nil
}

// suPromptCollision 代填的触发词与 su 的提示语撞车：命中就交回那条触发词与那句提示语。
//
// 判法是「把提示语当输出看，这条触发词会不会在它上面响」——尺子与执行站同一个
// （`criterion.Matches`），不在这里另写一份（ADR-0076 决定 4）。
// 候选表里没有的形态，这一步拦不住（ADR-0076 复审已记）。
func suPromptCollision(p *contract.Plan) (trigger, prompt string, hit bool) {
	for _, a := range p.Answers {
		for _, t := range a.Triggers {
			for _, y := range p.Tables.SuPrompts {
				if criterion.Matches(t, y, p.Run.MatchRegex, p.Run.MatchCaseSensitive) {
					return t, y, true
				}
			}
		}
	}
	return "", "", false
}

// longestDownlink 这次要发出去的最长那条下发串。
//
// su 分支的串逐台一条，纸上那一格只在全场账号一致时才有；两处取最大，量到的就是真要发的那一条。
func longestDownlink(p *contract.Plan) int {
	longest := len(p.Run.Downlink)
	for _, n := range p.Nodes {
		if len(n.Downlink) > longest {
			longest = len(n.Downlink)
		}
	}
	return longest
}

// answerLimit 是 `-a` 下发行的字节上限（写死，不开放配置）。
const answerLimit = 98304

// answerBody 是那一格「正文多少字节」：命令取命令原文，脚本取脚本体。
//
// 它只进报错那一句（让人知道限的是哪一头），判据量的是整条下发行。
func answerBody(p *contract.Plan) int {
	switch {
	case p.Task.Script != nil:
		return len(p.Task.Script.Body)
	case p.Task.Command != nil:
		return len(p.Task.Command.Text)
	}
	return 0
}

// flagConflict 报「这一对开关同时给了」。事实在解析站记着（那里看得见命令行原样），
// 闸门只认这条事实、自己不再比较选项——纸上没有那两格可比。
func flagConflict(p *contract.Plan, options string) bool {
	for _, pr := range p.Problems {
		if pr.Kind == contract.ProblemFlagConflict && pr.Option == options {
			return true
		}
	}
	return false
}

// checkRemotePath 判一个远端路径的形态：先从 / 写起、不含回车换行；上传的目录还要求以 / 收尾。
// 上传与下载共用这一份，`what` 只决定那句话怎么称呼这个位置。
func checkRemotePath(flag, what, value string, needDirSlash bool) Refusal {
	path := strings.TrimSpace(value)
	if !strings.HasPrefix(path, "/") {
		return refuse(message.RefuseRemotePathNotAbsolute(flag, what, path))
	}
	if strings.ContainsAny(path, "\r\n") {
		return refuse(message.RefuseRemotePathHasNewline(flag, what, path))
	}
	if needDirSlash && !strings.HasSuffix(path, "/") {
		return refuse(message.RefuseUploadDirNeedsSlash(path))
	}
	return nil
}

// valueRefusal 三个数值选项的取值：老版放在整段检查的最后。
func valueRefusal(p *contract.Plan) Refusal {
	for _, pr := range p.Problems {
		if pr.Kind == contract.ProblemBadValue {
			return refuse(message.RefuseBadPositiveInt(pr.Option, pr.Subject, pr.Raw))
		}
	}
	return nil
}

// manifestRefusal 缺清单：`-f` 是必填，这一次连它都没给。
//
// 属第三层必填的末尾——取值都过了，才轮得到「连清单都没有」。它不是清单校验：那一刻
// 清单还不存在，谈不上校验（ADR-0052 决定二；ADR-0032 决定一不动）。
func manifestRefusal(p *contract.Plan) Refusal {
	if p.Resources.Manifest != "" {
		return nil
	}
	return refuse(message.RefuseManifestMissing())
}

// dangerRefusal 危险命令：禁止档直接拒，提醒档问人，答否算当场喊停。
func dangerRefusal(p *contract.Plan) (Refusal, message.Line) {
	source, isScript, scriptPath := dangerSource(p)
	if strings.TrimSpace(source) == "" {
		return nil, message.Line{}
	}
	report := analyze(source, p.Tables.Danger)
	report.IsScript = isScript
	report.ScriptPath = scriptPath
	if len(report.Matches) == 0 {
		return nil, message.Line{}
	}

	if report.Matches[0].Level == contract.RiskForbidden {
		// 屏幕给框、日志留一行——老版两处都写，跳过哪一处都是改行为。
		return newRefusal(message.DangerBox(report, true)), message.TraceForbidden(report.Matches[0].Content)
	}

	answer := ask.Ask(message.DangerBox(report, false), p.Run.Yes, false)
	switch answer {
	case ask.NoInput:
		// 屏幕上「输入结束，操作已取消」已经由 ask 打过，这里不再叠一句。
		return newRefusal(message.Line{}), message.Line{}
	case ask.No:
		return newRefusal(message.CancelLine()), message.Line{}
	}
	if p.Run.Yes {
		// 非交互跳过确认要留痕：老版由交互器顺手写，本版把这个事实交回塔尖，由塔尖落日志。
		return nil, message.TraceDanger(report.Matches[0])
	}
	// 交互答「是」：老版在这里写 `用户已确认风险继续执行：` + 同一段事实，工具日志与执行日志各一行。
	// 本版原来返回空行，那两行留痕整条丢了（审计 08-4）——回来。
	return nil, message.TraceDangerConfirmed(report.Matches[0])
}

// dangerSource 取出要判的原文：命令模式取 -c，脚本模式取脚本正文。
func dangerSource(p *contract.Plan) (string, bool, string) {
	if p.Task.Command != nil {
		return p.Task.Command.Text, false, ""
	}
	if p.Task.Script != nil {
		return p.Task.Script.Body, true, p.Task.Script.Path
	}
	return "", false, ""
}
