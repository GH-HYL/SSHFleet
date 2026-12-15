package execute

// `--su` 配 `-a`：一条会话里两件事——先把身份切过去（口令），再给切过去的那个身份代填。
//
// 这一支必须有终端：su 与那个「只有终端里才肯提问」的程序都要一个 tty（ADR-0076 影响）。
// 会话骨架与代填共用 `runPTY`（开会话 → 装钩子 → 起泵 → 驱动 → 计时 → 关闸 → 冲刷），
// 差别只有一处：口令不是「起会话之前先写」，而是等输出出现第一个字节再写，只写一次
// （ADR-0076 决定 2）。

import (
	"sync"
	"sync/atomic"
	"time"

	"sshfleet2/internal/contract"
)

// suPasswordBlindDelay 是「等不到任何输出就直接写」的兜底（ADR-0076 决定 2）：经验值，
// 不是测出来的边界——目标机若在认证前有慢速 PAM 模块，这个数可能不够。
//
// 是变量不是常量：用例要把这三秒压掉才能验「两条路只发一次」，值本身不动。
var suPasswordBlindDelay = 3 * time.Second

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
