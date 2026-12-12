package execute

// su 那一支：先喂口令，见到起跑标记再喂正文，收场时按标记判「命令开跑没有」。
//
// 为什么要标记：su 认证失败退 1，命令自己失败也常退 1，退出码分不开（ADR-0074）。标记是
// 一条不依赖语言的硬信号——它出现之后那一台的退出码才是命令的码，不出现就不是。
//
// 为什么分两次写 stdin：口令过期时 su 不报错，而是当场转成改密问答；一次写完的话，排在
// 口令后面的正文会被那个问答当口令读走（ADR-0073 决定 1）。

import (
	"bytes"
	"context"
	"io"
	"strings"
	"sync"
	"time"

	"golang.org/x/crypto/ssh"

	"sshfleet2/internal/contract"
)

const (
	// suStartMarker 起跑标记的可见形态：身份切过去了，正文可以送。
	suStartMarker = markByte + contract.MarkerSuStart + markByte

	// suPayloadMarker 载荷标记的可见形态：文件已经写好，解释器就要启动（ADR-0075 决定 2）。
	suPayloadMarker = markByte + contract.MarkerPayload + markByte

	// suPasswordPrompt 是 su 的提示语：合并流第 0 字节那一截，剥掉它，它就不进输出与分类面。
	suPasswordPrompt = "Password: "

	// suWatchTail 盯着看的那一截尾巴的长度：几个待认的串都短，留够余量就不必每次扫全文。
	suWatchTail = 256
)

// suExpireMarks 是改密问答的入场信号：见到任一条就认定「目标账号口令已过期」。
//
// 两句一组，按发行版分：新 util-linux 先打 `Changing password for`、再问 `Current password:`；
// 红帽系 6/7 先打 PAM 那句「必须立刻改密」，再问 `(current) UNIX password:`，而
// `Changing password for` 要等当前口令输进去才出现——只认前两句的话，那一路会一直等下去，
// 最后按「su 认证阶段超时」收场（2026-12-12 真机，CentOS 7.9 等满 60 秒）。
//
// 不收裸 `New password:`：目标账号的 profile 打一句同形文字就会被当成改密问答、直接关会话。
var suExpireMarks = [][]byte{
	[]byte("Changing password for"),
	[]byte("Current password:"),
	[]byte("(current) UNIX password:"),
	[]byte("You are required to change your password immediately"),
	[]byte("(root enforced)"),
}

// suWatch 一边盯输出，一边记两件事：起跑标记出现没有、改密问答开始了没有。
//
// 载荷标记不在这里认——它决定的是「文件写好没有」，收工时手上就有完整输出，
// 全文搜一次比逐块猜准（同一条判据别处也是这么判的）。
// 改密问答只在起跑标记之前认——标记之后那句话是命令自己的。
//
// 它只管观测（`observe`），写往哪里由调用方定：不加代填那一路直接裹住输出缓冲，
// 加了代填那一路裹住代填的钩子（`suAnswerHook`）。
type suWatch struct {
	out *lockedBuffer // 走代填那一路为 nil：那里字节由代填的钩子落缓冲，它只负责观测

	mu       sync.Mutex
	tail     []byte
	started  bool
	expiring bool

	startedCh  chan struct{}
	expiringCh chan struct{}
}

func newSuWatch(out *lockedBuffer) *suWatch {
	return &suWatch{
		out:        out,
		startedCh:  make(chan struct{}),
		expiringCh: make(chan struct{}),
	}
}

// Write 是「不走代填」那一路的用法：先落缓冲，再观测。走代填那一路不调它（`out` 为 nil）。
func (w *suWatch) Write(p []byte) (int, error) {
	if w.out == nil {
		w.observe(p)
		return len(p), nil
	}
	n, err := w.out.Write(p)
	w.observe(p)
	return n, err
}

// observe 看这一段字节：起跑标记到了没有、改密问答开始了没有。
//
// 它只回答「看到了什么」，不写任何东西——写这一半取决于走哪条会话（ADR-0076 决定 2）。
func (w *suWatch) observe(p []byte) {
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.expiring || w.started {
		return
	}
	w.tail = append(w.tail, p...)
	if len(w.tail) > suWatchTail {
		w.tail = w.tail[len(w.tail)-suWatchTail:]
	}
	if bytes.Contains(w.tail, []byte(suStartMarker)) {
		w.started = true
		close(w.startedCh)
		return
	}
	for _, mark := range suExpireMarks {
		if bytes.Contains(w.tail, mark) {
			w.expiring = true
			close(w.expiringCh)
			break
		}
	}
}

func (w *suWatch) hasMarker() bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.started
}

func (w *suWatch) hasExpired() bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.expiring
}

// runSuCommand 跑这一台的 su 分支。
func (c *client) runSuCommand(ctx context.Context, p *contract.Plan, res *contract.NodeResult) {
	session, err := c.conn.NewSession()
	if err != nil {
		res.ErrorText = c.mergeBanner(msg(envSession, sessionCreateFailed, err.Error()))
		return
	}
	defer closeSession(session)

	out := &lockedBuffer{}
	watch := newSuWatch(out)
	session.Stdout = watch
	session.Stderr = watch

	w, werr := session.StdinPipe()
	if werr != nil {
		res.ErrorText = c.mergeBanner(msg(envSession, sessionChannelFailed, werr.Error()))
		return
	}

	command := p.Run.Downlink
	if c.node.Downlink != "" {
		command = c.node.Downlink
	}

	// 先把会话起起来，再写口令：`Run` 是「起 + 等」一步到底，而 stdin 管道在会话起来之前
	// 没有读者——那一刻写进去的字节会一直挂在管道上，连口令都发不出去。
	start := time.Now()
	if err := session.Start(command); err != nil {
		f := endFactsOf(err, false, false)
		res.Cost = time.Since(start)
		res.ExitCode = nil
		res.ErrorText = c.noteBeforeHint(deref(f.errText),
			msg(envRun, runSuNotStarted, "session did not start, identity not switched"))
		return
	}

	// 先只写口令：正文等标记到了再写。
	if _, werr := io.WriteString(w, c.node.SuPassword+"\n"); werr == nil {
		res.SuPasswordSent = true
	}

	stop := make(chan struct{})
	defer close(stop)
	go feedSuBody(watch, w, session, p.Run.Stdin, stop)

	err, timedOut, cancelled := waitSession(ctx, session, seconds(p.Run.TimeoutExecute))
	res.Cost = time.Since(start)

	f := endFactsOf(err, timedOut, cancelled)
	res.TimedOut, res.Cancelled = f.timedOut, f.cancelled

	// 不是命令输出的那几样（会话上下文信令、落点通知）剥掉，落点记成事实、不上屏。
	raw, dir := hideToolOutput(out.String())
	res.PayloadDir = dir
	// 剥法两支共用：先剥标记、再剥第 0 字节的提示语（次序不能反）。
	landed := strings.Contains(raw, suPayloadMarker)
	// 口令的擦除不在这里：分类要拿未遮的原文去匹配，擦由执行站收口那一处统一做。
	stripped := trimOuterBlankLines(stripPasswordPrompt(stripPayloadMarkers(raw)))
	v := suVerdictOf(landed, watch, f, stripped)
	res.Output, res.ExitCode = v.output, v.code
	res.ErrorText = c.noteBeforeHint(v.note, v.msg)
}

// suVerdictFacts 一次 su 执行按判定表落下来的三样：命令输出、退出码、报错那一段。
//
// output 为空表示这一支不该写输出（口令过期、身份没切）：那时给人看的是握手原文。
type suVerdictFacts struct {
	output string
	code   *int
	note   string // 报错第一段：远端原文，或握手原文
	msg    string // 这一支的报文；判出命令自己开跑的那一支不说话
}

// suVerdictOf su 的判定表（ADR-0075 决定 3）：两枚标记与改密问答 → 退出码与报错。
//
// 判据只有这一份，su 的两支（不带代填、带代填）都照它落；差别全在额外那句报文上。
// 载荷标记由调用方全文搜一次传进来——它决定「文件写好没有」，收工时手上就有完整输出。
func suVerdictOf(landed bool, w *suWatch, f endFacts, stripped string) suVerdictFacts {
	var v suVerdictFacts
	switch {
	case landed:
		// 文件写好了、命令开跑了：退出码是命令自己的，输出剥干净之后就是命令的输出。
		v = suVerdictFacts{output: stripped, code: f.exitCode, note: deref(f.errText)}
	case w.hasMarker():
		// 身份切过去了、正文没落盘：写文件那条命令的退出码不算本次任务的码。
		v = suVerdictFacts{
			output: stripped,
			note:   deref(f.errText),
			msg:    payloadNotDeliveredNote(f.timedOut),
		}
	case w.hasExpired():
		// 口令过期：已经关了会话，一个字节的输入都不补（ADR-0074 决定 6）。
		v = suVerdictFacts{
			note: strings.TrimSpace(stripped),
			msg:  msg(envRun, runSuPasswordExpired, "change-password conversation detected, session closed"),
		}
	default:
		// 没有起跑标记：身份没切过去，su 的 1 不是命令的 1——退出码置空，握手原文留着给人看。
		v = suVerdictFacts{
			note: strings.TrimSpace(stripped),
			msg:  suNotStartedNote(f.timedOut),
		}
	}
	// 被按停那台补中止封皮：与非 su 的命令路、代填那一路同口径（`abortMessage(true)` 那句
	// 说的是「会话建立之后才断的」）。不补的话，取消只能靠 `context canceled` 那几个字认。
	if f.cancelled {
		v.note = appendText(v.note, abortMessage(true))
	}
	return v
}

// feedSuBody 等标记到了再写正文与关 stdin；标记之前先见到改密问答，就把会话关掉。
//
// stop 在这一次执行收场后关闭：认证失败的那一路两个事件都不会来，不靠它退出这条协程会一直挂着。
func feedSuBody(watch *suWatch, w io.WriteCloser, session *ssh.Session, body string, stop <-chan struct{}) {
	select {
	case <-watch.startedCh:
		if body != "" {
			_, _ = io.WriteString(w, body)
		}
		_ = w.Close()
	case <-watch.expiringCh:
		// 不喂任何输入：不喂旧口令、不喂新口令、不转交改密、不重试。
		_ = session.Close()
	case <-stop:
	}
}

// stripPayloadMarkers 剥掉两枚标记（按搜索，位置不限），连同它们各自那个换行。
//
// 剥标记要在剥 `Password: ` 之前：标记紧跟在提示语后面，先剥前缀的话那一截不在第 0 字节，
// 于是漏掉（ADR-0073 决定 6）。
func stripPayloadMarkers(s string) string {
	return cutMarker(cutMarker(s, suStartMarker), suPayloadMarker)
}

// cutMarker 把一处标记连同紧随的换行摘掉；没有就原样返回。
//
// 换行连 `\r` 一起吃：终端下的输出是 `\x1e…\x1e\r\n`，只摘 `\n` 会把 `\r` 留在原位，
// 后面归一成空行、跟着进日志与分类匹配面（ADR-0076 影响）。
func cutMarker(s, marker string) string {
	i := strings.Index(s, marker)
	if i < 0 {
		return s
	}
	rest := strings.TrimPrefix(s[i+len(marker):], "\r\n")
	rest = strings.TrimPrefix(rest, "\n")
	return s[:i] + rest
}

// stripPasswordPrompt 剥第 0 字节处一次精确的 `Password: `（含尾随空格）。
func stripPasswordPrompt(s string) string {
	return strings.TrimPrefix(s, suPasswordPrompt)
}
