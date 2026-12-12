package execute

// `--su` 配 `-a`：一条会话里两件事——先把身份切过去（口令），再给切过去的那个身份代填。
//
// 这一支必须有终端：su 与那个「只有终端里才肯提问」的程序都要一个 tty（ADR-0076 影响）。
// 会话骨架与代填共用 `runPTY`（开会话 → 装钩子 → 起泵 → 驱动 → 计时 → 关闸 → 冲刷），
// 差别只有一处：口令不是「起会话之前先写」，而是等输出出现第一个字节再写，只写一次
// （ADR-0076 决定 2）。

import (
	"context"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/mask"
	"sshfleet2/internal/message"
)

// suPasswordBlindDelay 是「等不到任何输出就直接写」的兜底（ADR-0076 决定 2）：经验值，
// 不是测出来的边界——目标机若在认证前有慢速 PAM 模块，这个数可能不够。
//
// 是变量不是常量：用例要把这三秒压掉才能验「两条路只发一次」，值本身不动。
var suPasswordBlindDelay = 3 * time.Second

// runSuAnswer 跑这一台的 su + 代填分支。
//
// 判定照 su 那一支的三行（身份未切／正文没落盘／命令自己的码），代填的收尾照代填那
// 三条（未送出／表空了还在等／被按停）；两摊报文按「先因后果」排：su 的那句在前。
func (c *client) runSuAnswer(ctx context.Context, p *contract.Plan, res *contract.NodeResult) {
	out := &lockedBuffer{}
	hook := newSuAnswerHook(out, p, c.abortKeywords(p), c.node.SuPassword)

	command := p.Run.Downlink
	if c.node.Downlink != "" {
		command = c.node.Downlink
	}

	// 发送通道要放得下「口令 + 每一条代填 + 中止」：钩子从不阻塞，收手的机会留给驱动那头。
	outcome, ok := c.runPTY(ctx, res, hook, len(p.Answers)+2, command, seconds(p.Run.TimeoutExecute), hook.startBlindTimer)
	if !ok {
		hook.Flush() // 会话没起来：停掉兜底那个计时器，没有东西可写
		return
	}

	// 不是命令输出的那几样（会话上下文信令、落点通知）剥掉，落点记成事实、不上屏。
	raw, dir := hideToolOutput(out.String())
	res.PayloadDir = dir
	// 剥法照 su 那一支，两处的次序都不能反：先剥标记、再剥第 0 字节的提示语（ADR-0073 决定 6）。
	stripped := trimOuterBlankLines(stripPasswordPrompt(stripPayloadMarkers(raw)))
	// 口袋里那把口令万一被终端回显，它就会留在采集文本里——擦掉再交出去。
	stripped = mask.Scrub(stripped, c.node.SuPassword)
	f := endFactsOf(outcome.err, outcome.timedOut, outcome.canceled)
	res.TimedOut, res.Cancelled = f.timedOut, f.cancelled
	// 口令发出去没有：终端那支要等第一个字节，实际发没发只有钩子知道。
	res.SuPasswordSent = hook.sent.Load()
	// 代填的收尾要在超时与中断落到纸上之后判：它读的正是这两格。
	reason := answerFacts(p, res, hook.inner, &outcome)

	v := suVerdictOf(strings.Contains(raw, suPayloadMarker), hook.watch, f, stripped)
	res.Output, res.ExitCode = v.output, v.code
	res.ErrorText = c.noteBeforeHint(v.note, appendText(v.msg, reason))
	res.ErrorText = appendText(res.ErrorText, message.AnswerMissedNote(p.Answers, res.Answer.Missed))
}

// suAnswerHook 代填钩子外面再包一层：第一字节到达时把 su 的口令送出去。
//
// 为什么等第一字节：终端会在 su 读口令之前把已经到达的输入刷掉，先写必失败、还会把口令
// 回显进输出（ADR-0076 理由那一节的实测）。为什么不等提示语：中文、乱码、别的语言都会让
// 输出从空变成非空，认这一个变化就够——等它出声时 su 已经把自己的回显关了。
type suAnswerHook struct {
	inner  *answerHook
	watch  *suWatch
	passwd string
	once   sync.Once
	sent   atomic.Bool // 口令真的交给驱动那一侧了没有：收工时写进结果
	timer  *time.Timer
}

func newSuAnswerHook(out *lockedBuffer, p *contract.Plan, abort []string, passwd string) *suAnswerHook {
	opts := MatchOptions{Regex: p.Run.MatchRegex, CaseSensitive: p.Run.MatchCaseSensitive}
	return &suAnswerHook{
		inner:  newAnswerHook(out, p.Answers, opts, abort),
		watch:  newSuWatch(nil), // 这一支只管观测：字节由 inner 落缓冲
		passwd: passwd,
	}
}

// startBlindTimer 会话真的 Start 出去了才开始数 3 秒（ADR-0076 复审）。
//
// 从建钩子开始数不行：慢链路上那一刻 RequestPty 与 Start 都还没发生，口令会先排进发送
// 通道，退化成「起终端先写口令」那一格——实测 0/8 成功、口令 8/8 进输出。
func (h *suAnswerHook) startBlindTimer() {
	// 兜底：3 秒内没有任何输出就盲写（实测晚写也读得到）。
	// 走 `once` 而不是直接调：两条路只许发出一次口令——第二次落在终端上会被回显，
	// 那正是要躲的那件事。
	h.timer = time.AfterFunc(suPasswordBlindDelay, func() { h.once.Do(h.sendPassword) })
}

// Write 先观测再落缓冲：口令在一切代填之前发出，第一字节那一次也一样。
func (h *suAnswerHook) Write(p []byte) (int, error) {
	h.watch.observe(p)
	h.once.Do(h.sendPassword)
	return h.inner.Write(p)
}

func (h *suAnswerHook) Events() <-chan hookEvent { return h.inner.Events() }

// Flush 收掉兜底那个计时器，再把代填那半截吐完。
//
// 计时器可能根本还没起（会话没 Start 出去就失败了），那时没有可停的东西。
func (h *suAnswerHook) Flush() {
	if h.timer != nil {
		h.timer.Stop()
	}
	h.inner.Flush()
}

// sendPassword 把口令交给驱动那一侧，只交一次。
//
// 空口令不该走到这儿（清单校验挡着），真到了也不发——宁可让 su 自己报认证失败。
func (h *suAnswerHook) sendPassword() {
	if h.passwd == "" {
		return
	}
	h.inner.events <- hookEvent{kind: eventSend, text: h.passwd}
	h.sent.Store(true)
}
