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
	suStartMarker = "\x1eSSHFLEET.SU.OK\x1e"

	// suPayloadMarker 载荷标记的可见形态：文件已经写好，解释器就要启动（ADR-0075 决定 2）。
	suPayloadMarker = "\x1eSSHFLEET.SU.GO\x1e"

	// suPasswordPrompt 是 su 的提示语：合并流第 0 字节那一截，剥掉它，它就不进输出与分类面。
	suPasswordPrompt = "Password: "

	// suWatchTail 盯着看的那一截尾巴的长度：几个待认的串都短，留够余量就不必每次扫全文。
	suWatchTail = 256
)

// suExpireMarks 是改密问答的入场信号：见到任一条就认定「目标账号口令已过期」。
var suExpireMarks = [][]byte{
	[]byte("Changing password for"),
	[]byte("Current password:"),
}

// suWatch 一边把输出写进缓冲，一边盯三件事：起跑标记出现没有、载荷标记出现没有、
// 改密问答开始了没有。
//
// 起跑标记之后仍要继续扫：载荷标记排在它后面，停下就看不见「文件没写好」那一路。
// 改密问答只在起跑标记之前认——标记之后那句话是命令自己的。
type suWatch struct {
	out *lockedBuffer

	mu       sync.Mutex
	tail     []byte
	started  bool
	landed   bool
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

func (w *suWatch) Write(p []byte) (int, error) {
	n, err := w.out.Write(p)

	w.mu.Lock()
	defer w.mu.Unlock()
	if w.expiring || w.landed {
		return n, err
	}
	w.tail = append(w.tail, p...)
	if len(w.tail) > suWatchTail {
		w.tail = w.tail[len(w.tail)-suWatchTail:]
	}
	if !w.started && bytes.Contains(w.tail, []byte(suStartMarker)) {
		w.started = true
		close(w.startedCh)
	}
	if !w.landed && bytes.Contains(w.tail, []byte(suPayloadMarker)) {
		w.landed = true
		return n, err
	}
	if !w.started {
		for _, mark := range suExpireMarks {
			if bytes.Contains(w.tail, mark) {
				w.expiring = true
				close(w.expiringCh)
				break
			}
		}
	}
	return n, err
}

func (w *suWatch) hasMarker() bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.started
}

func (w *suWatch) hasLanded() bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.landed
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
	defer func() { _ = session.Close() }()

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
	_, _ = io.WriteString(w, c.node.SuPassword+"\n")

	stop := make(chan struct{})
	defer close(stop)
	go feedSuBody(watch, w, session, p.Run.Stdin, stop)

	err, timedOut, cancelled := waitSession(ctx, session, seconds(p.Run.TimeoutExecute))
	res.Cost = time.Since(start)

	f := endFactsOf(err, timedOut, cancelled)
	res.TimedOut, res.Cancelled = f.timedOut, f.cancelled

	// 剥法两支共用：先剥标记、再剥第 0 字节的提示语（次序不能反）。
	stripped := stripPasswordPrompt(stripPayloadMarkers(out.String()))
	switch {
	case watch.hasLanded():
		// 文件写好了、命令开跑了：退出码是命令自己的，输出剥干净之后就是命令的输出。
		res.Output = trimOuterBlankLines(stripped)
		res.ExitCode = f.exitCode
		res.ErrorText = c.noteBeforeHint(deref(f.errText), "")
	case watch.hasMarker():
		// 身份切过去了、正文没落盘：写文件那条命令的退出码不算本次任务的码。
		res.Output = trimOuterBlankLines(stripped)
		res.ExitCode = nil
		res.ErrorText = c.noteBeforeHint(deref(f.errText),
			msg(envRun, runPayloadNotDelivered, "no payload marker seen, script never landed"))
	case watch.hasExpired():
		// 口令过期：已经关了会话，一个字节的输入都不补（ADR-0074 决定 6）。
		res.ExitCode = nil
		res.ErrorText = c.noteBeforeHint(strings.TrimSpace(stripped),
			msg(envRun, runSuPasswordExpired, "change-password conversation detected, session closed"))
	default:
		// 没有起跑标记：身份没切过去，su 的 1 不是命令的 1——退出码置空，握手原文留着给人看。
		res.ExitCode = nil
		res.ErrorText = c.noteBeforeHint(strings.TrimSpace(stripped),
			msg(envRun, runSuNotStarted, "no startup marker seen, identity not switched"))
	}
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
func cutMarker(s, marker string) string {
	i := strings.Index(s, marker)
	if i < 0 {
		return s
	}
	rest := strings.TrimPrefix(s[i+len(marker):], "\n")
	return s[:i] + rest
}

// stripPasswordPrompt 剥第 0 字节处一次精确的 `Password: `（含尾随空格）。
func stripPasswordPrompt(s string) string {
	return strings.TrimPrefix(s, suPasswordPrompt)
}
