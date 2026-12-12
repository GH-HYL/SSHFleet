package execute

// 跑一条命令：开会话、把正文经 stdin 喂下去、收输出、收退出码、按纸上那个超时收场。
//
// 只写事实：退出码、输出原文、超时与取消两个标志、报错原文。**「这一台算成功还是失败」
// 不在这一层**——分类由 `visit` 收齐事实之后统一定（本包 `verdict.go`），成败由结算站
// 拿分类解释（ADR-0035 决定四）。

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"strings"
	"sync"
	"time"

	"golang.org/x/crypto/ssh"

	"sshfleet2/internal/contract"
)

// lockedBuffer 带锁缓冲：stdout 与 stderr 合并写入、保持顺序。
//
// 两个流合并到一个缓冲是老版的口径：使用者看到的是一台机器的输出，不是两份交错的流；
// 顺序按到达先后，而到达先后已经是目标机实际写出的顺序能给出的最好近似。
type lockedBuffer struct {
	mu  sync.Mutex
	buf bytes.Buffer
}

func (w *lockedBuffer) Write(p []byte) (int, error) {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.buf.Write(p)
}

func (w *lockedBuffer) String() string {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.buf.String()
}

// runCommand 在一台已有连接上跑这次的任务，把事实写进 res。
//
// 会话开不起来、拿不到输入通道：两件事分开报（老版同口径）——前者是目标机不给开会话，
// 后者是会话开了但 stdin 通道没拿到，排查方向不同。
func (c *client) runCommand(ctx context.Context, p *contract.Plan, res *contract.NodeResult) {
	// `--su` 配 `-a`：一条终端会话里两件事——切身份、再代填（ADR-0076 决定 1）。
	// 排在另外两支之前：它既不是纯代填（还要先写口令），也不是纯 su（还要应答提问）。
	if p.Run.Su && p.Run.Answer != "" {
		c.runSuAnswer(ctx, p, res)
		return
	}
	// 给了 `-a` 就走交互分支：一次会话只有一条 stdin，代填要独占它（11 号单）。
	if p.Run.Answer != "" {
		c.runAnswer(ctx, p, res)
		return
	}
	// `--su`：stdin 归 su 的口令与正文，写法与其余分支差在「分两次写」，单列一支。
	if p.Run.Su {
		c.runSuCommand(ctx, p, res)
		return
	}
	session, err := c.conn.NewSession()
	if err != nil {
		res.ErrorText = c.mergeBanner(msg(envSession, sessionCreateFailed, err.Error()))
		return
	}
	defer closeSession(session)

	out := &lockedBuffer{}
	session.Stdout = out
	session.Stderr = out

	// 下发行与 stdin 正文都是纸上那一格（解析站拼好，本包只发不拼——建站 05 的 02 号单）。
	command, stdin := p.Run.Downlink, p.Run.Stdin
	if stdin != "" {
		w, werr := session.StdinPipe()
		if werr != nil {
			res.ErrorText = c.mergeBanner(msg(envSession, sessionChannelFailed, werr.Error()))
			return
		}
		go func() {
			_, _ = io.WriteString(w, stdin)
			_ = w.Close()
		}()
	}

	start := time.Now()
	err, timedOut, cancelled := runWithTimeout(ctx, session, command, seconds(p.Run.TimeoutExecute))
	res.Cost = time.Since(start)
	// 工具自己打在合并流上的那几样（落点通知、载荷标记）不上屏，只变成事实。
	var delivered bool
	res.Output, res.PayloadDir, delivered = stripToolNotices(out.String(), landsPayload(p))
	res.Output = trimOuterBlankLines(res.Output)

	// 结束信号 → 事实字段（单点在 endFactsOf）。
	f := endFactsOf(err, timedOut, cancelled)
	res.ExitCode = f.exitCode
	res.TimedOut = f.timedOut
	res.Cancelled = f.cancelled
	// 服务端提示无条件附上：密码过期那类提示伴随的是成功的连接，分类要靠它认出来。
	// 跑到一半被喊停：说清「会话已经建立之后才断的」，与还没连上那一档分开。这句夹在
	// 原文与提示之间（老版次序：原文 → 报文 → 提示），拼法在 noteBeforeHint 那一处。
	note := ""
	if f.cancelled {
		note = abortMessage(true)
	}
	// 正文该落盘却没落成：写文件那条命令的退出码不是本次任务的码，置空并记一条报文。
	// 中断不往这一格塞——那件的现场是「跑到一半被按停」，另有标志说；到点收场要报，
	// 但报的是另一条（见 `payloadNotDeliveredNote`）。
	if !delivered && !f.cancelled {
		res.ExitCode = nil
		note = payloadNotDeliveredNote(f.timedOut)
	}
	res.ErrorText = c.noteBeforeHint(deref(f.errText), note)
}

// payloadNotDeliveredNote 「正文没落盘」那一条报文，三支共用（`-s`／`-a`／su 的两支）。
//
// 到点与写不进去分开说：超时的现场是「送到一半到点了」，该去查网络与超时配置；
// 没超时才是「目标机写不进去」，该去查盘与权限。两条都落无码组——写文件那条命令的
// 退出码不是本次任务的码（ADR-0075 决定 3）。
func payloadNotDeliveredNote(timedOut bool) string {
	if timedOut {
		return msg(envRun, runPayloadTimeout, "payload write cut off by timeout, script never landed")
	}
	return msg(envRun, runPayloadNotDelivered, "no payload marker seen, script never landed")
}

// suNotStartedNote 「身份没切过去」那一条报文，su 的两支共用。
//
// 到点与失败分开说：到点时起跑标记还没出现，多半卡在口令或 PAM 上；没超时才轮到
// 「su 回了话但没切过去」那一类。两种都置空退出码——su 的 1 不是命令的 1（ADR-0074）。
func suNotStartedNote(timedOut bool) string {
	if timedOut {
		return msg(envRun, runSuTimeout, "timeout before startup marker, su did not finish")
	}
	return msg(envRun, runSuNotStarted, "no startup marker seen, identity not switched")
}

// landsPayload 这一趟要不要等载荷标记：正文落成文件的两种模式才等（`-s` 与 `-a`）。
func landsPayload(p *contract.Plan) bool {
	if p.Run.NoShell {
		return false
	}
	return p.Task.Script != nil || p.Run.Answer != ""
}

// stripToolNotices 剥掉不是命令输出的那几样，交回「脚本落在哪」与「正文落盘没有」。
//
// 几样都在工具这边写、也只有工具这边要：落点通知只对维护者有用（某台为什么慢、
// 某台为什么没落地），载荷标记只回答「文件写好没有」，那串会话上下文信令只服务认得
// 它的终端——它们都不该出现在命令输出里，更不该跟着进归档与分类面（ADR-0075 决定 3、5）。
//
// expect 为假时不找标记（`--no-shell` 那一路根本没有落文件那一段），落盘就当成立。
func stripToolNotices(raw string, expect bool) (out string, dir contract.PayloadDir, landed bool) {
	out, dir = hideToolOutput(raw)
	landed = true
	if expect {
		out = cutMarker(out, suPayloadMarker)
		landed = strings.Contains(raw, suPayloadMarker)
	}
	return out, dir, landed
}

// hideToolOutput 剥掉「不是命令输出」的那几样，四支共用：系统那串会话上下文信令、工具自己
// 打的落点通知。载荷标记归 `stripToolNotices` 与 `stripPayloadMarkers` 各按自己的形态收，
// 不在这里。
func hideToolOutput(raw string) (out string, dir contract.PayloadDir) {
	return stripDirNotices(stripTerminalContext(raw))
}

// oscContextPrefix 是 systemd／UAPI 那串「分层上下文信令」的开头：`ESC ] 3008 ;`。
//
// 它由目标机的 `pam_systemd` 在开会话与收会话时写到终端上（`type=session`、`comm=su`、
// `targetuser=…` 那些字段都是它带的），认得它的终端会吃掉、画分界；不认的终端——包括
// 把字节当文本收的我们——就原样吐出来。它不是命令输出，却会跟着进 `terminal-output.txt`
// 与分类匹配面。
const oscContextPrefix = "\x1b]3008;"

// stripTerminalContext 摘掉 OSC 3008 那几段：从开头到 ST（`ESC \`）或 BEL 为止。
//
// **只认 3008**：别的 OSC 是命令自己的（改标题、设颜色），一动就把 `--no-shell` 的原样
// 下发也削了。没见到收尾的那一段（流被截断）原样留着——宁可露出乱码，也不吞掉它后面的
// 真输出。
func stripTerminalContext(s string) string {
	if !strings.Contains(s, oscContextPrefix) {
		return s
	}
	var b strings.Builder
	for {
		i := strings.Index(s, oscContextPrefix)
		if i < 0 {
			b.WriteString(s)
			return b.String()
		}
		b.WriteString(s[:i])
		rest := s[i+len(oscContextPrefix):]
		end := oscContextEnd(rest)
		if end < 0 {
			b.WriteString(oscContextPrefix)
			b.WriteString(rest)
			return b.String()
		}
		s = rest[end:]
	}
}

// oscContextEnd 找这一段的收尾在哪：ST 或 BEL，谁先到算谁；都不见到返回 -1。
func oscContextEnd(rest string) int {
	st := strings.Index(rest, "\x1b\\")
	bel := strings.IndexByte(rest, 0x07)
	switch {
	case st < 0 && bel < 0:
		return -1
	case st < 0:
		return bel + 1
	case bel < 0 || st < bel:
		return st + 2
	default:
		return bel + 1
	}
}

// markByte 标记两侧包着的那个 RS 字节；名字住 `contract`，两端各自拼形态。
const markByte = "\x1e"

// 落点通知的两枚标记：内存盘不可写退了 `/tmp`、两个目录都不可写（形状在解析站的
// `dropNotice` 与 `dropNoDir`）。
const (
	payloadDirTmpNotice  = markByte + contract.MarkerDirTmp + markByte
	payloadDirNoneNotice = markByte + contract.MarkerDirNone + markByte
)

// stripDirNotices 把落点通知那几行从输出里整行摘掉，交回「脚本落在哪」。
//
// 摘掉的原因它不属于命令的输出：留着会跟着进终端、`terminal-output.txt` 与分类匹配面。
// 换成事实再走日志，是因为它只对维护者有用，且两千台逐台上屏会刷屏。
// 两枚都见到时以「哪都没落下」为准——那一台根本没跑起来。
func stripDirNotices(s string) (string, contract.PayloadDir) {
	dir := contract.PayloadDir("")
	switch {
	case strings.Contains(s, payloadDirNoneNotice):
		dir = contract.PayloadDirNone
	case strings.Contains(s, payloadDirTmpNotice):
		dir = contract.PayloadDirTmp
	}
	if dir == "" {
		return s, ""
	}
	lines := strings.Split(s, "\n")
	kept := lines[:0]
	for _, line := range lines {
		if strings.Contains(line, payloadDirTmpNotice) || strings.Contains(line, payloadDirNoneNotice) {
			continue
		}
		kept = append(kept, line)
	}
	return strings.Join(kept, "\n"), dir
}

// runWithTimeout 执行超时与外部取消两条路，后两个返回值把「到点收场 / 被喊停」
// 报给调用方写进事实标志——这两个事实不该再靠辨认报错文案反推。
//
// 超时经 context 表达：到点就关会话，远端那条命令随之收手。
func runWithTimeout(parent context.Context, session *ssh.Session, command string, timeout time.Duration) (err error, timedOut bool, cancelled bool) {
	ctx, cancel := context.WithTimeout(parent, timeout)
	defer cancel()

	done := make(chan error, 1)
	go func() { done <- session.Run(command) }()

	return waitDone(parent, ctx, session, done, timeout)
}

// waitSession 与 runWithTimeout 同一条收场逻辑，只是命令已经 Start 出去了：
// su 那一支要先拿到 stdin 管道里那行口令的写权限，所以不能一步 Run 到底。
func waitSession(parent context.Context, session *ssh.Session, timeout time.Duration) (err error, timedOut bool, cancelled bool) {
	ctx, cancel := context.WithTimeout(parent, timeout)
	defer cancel()

	done := make(chan error, 1)
	go func() { done <- session.Wait() }()

	return waitDone(parent, ctx, session, done, timeout)
}

// waitDone 等一次执行收场：正常返回、到点收场、被外部喊停三条路。
//
// 超时经 context 表达：到点就关会话。**关会话不等远端**——exec 通道的 Close 要等对面把
// 通道关掉，远端写进程不放手时会把整批拖住（2026-12-12：`-t 2` 的脚本批次 22～30 秒才收场）。
// 结果先交出去，底层连接随后关闭，会把后台那次 Close 解开。
func waitDone(parent, ctx context.Context, session *ssh.Session, done <-chan error, timeout time.Duration) (error, bool, bool) {
	select {
	case err := <-done:
		return err, false, false
	case <-ctx.Done():
		closeSession(session)
		if parent.Err() != nil {
			// 外部喊停（Ctrl+C / 上级取消）：不是这台机器自己的毛病。
			return parent.Err(), false, true
		}
		return errors.New(msg(envRun, runTimeout, fmt.Sprintf("exceeded %v", timeout))), true, false
	}
}

// endFacts 一次执行的结束信号 → 事实字段。
//
//   - 干净收场（err==nil）     → 退出码 0
//   - 非超时非中断的异常        → 拿得到退出码就用它，拿不到就把远端原文记为报错
//   - 超时 / 中断              → 记原文，两个标志置真
//
// 顺序要紧：超时与中断同样在 err 上带一个错误值，先走非超时分支会把「到点」这件事说成
// 远端的原因。故由两个标志把关。
type endFacts struct {
	exitCode  *int
	errText   *string
	timedOut  bool
	cancelled bool
}

func endFactsOf(err error, timedOut, cancelled bool) endFacts {
	f := endFacts{timedOut: timedOut, cancelled: cancelled}
	switch {
	case err == nil:
		code := 0
		f.exitCode = &code
	case !timedOut && !cancelled:
		if code := extractExitCode(err); code != nil {
			f.exitCode = code
		} else if isExitMissing(err) {
			// 库已经说了「会话结束了、没收到退出状态」——这本身就是分类依据，
			// 翻成报文，不再退化成靠关键词匹配库提示原文。
			f.errText = strPtr(msg(envSession, sessionExitMissing, err.Error()))
		} else if isCommandRejected(err) {
			// 库已经说了「目标机拒了这次请求」：命令没跑，没有退出码可给。
			f.errText = strPtr(msg(envRun, runRejected, err.Error()))
		} else {
			f.errText = strPtr(err.Error())
		}
	default:
		f.errText = strPtr(err.Error())
	}
	return f
}

// extractExitCode 只有 *ssh.ExitError（命令以非 0 退出）带真实退出码；
// 超时、中断这类非命令执行错误没有码可给。
func extractExitCode(err error) *int {
	var exitErr *ssh.ExitError
	if errors.As(err, &exitErr) {
		code := exitErr.ExitStatus()
		return &code
	}
	return nil
}

// isExitMissing 库说「会话结束了、但没收到退出状态」。
func isExitMissing(err error) bool {
	var missing *ssh.ExitMissingError
	return errors.As(err, &missing)
}

// isCommandRejected 库说「目标机不接受这次会话 / 命令请求」。
//
// 这是「连上了、会话也开了，但对方拒绝执行」那一类：命令根本没跑，因此没有退出码，
// 也不能靠库的提示原文去认（措辞一变就静默失效）。
func isCommandRejected(err error) bool {
	var openErr *ssh.OpenChannelError
	return errors.As(err, &openErr)
}

// trimOuterBlankLines 远端输出写进 Output 前的整备：只去掉**最前与最后**的空白行，
// 中间原样——中间的空行与每行行首缩进都是输出自身的结构。
//
// 为什么不能 TrimSpace：那等于把「块首」当成「行首」——`who -b` 只有一行，行首的对齐
// 空格落在块首，会被当首部空白一起吃掉，看起来像「随机丢缩进」。
//
// 为什么先把 CR 归一：远端回 CRLF 或孤立 CR 是常态（`--no-shell` 原样下发时尤其如此）。
// CR 留到终端会被当成「回到行首」的控制指令，行中间那个会把行首覆盖成空白，孤立的那些
// 会把整行吃掉——屏幕上看着是空行，归档文件里字字都在。归一只管「行怎么断」，
// 不动任何可见字符，三处去向拿到的是同一份已经断好行的文本。
func trimOuterBlankLines(s string) string {
	s = strings.ReplaceAll(s, "\r\n", "\n")
	s = strings.ReplaceAll(s, "\r", "\n")
	lines := strings.Split(s, "\n")
	start, end := 0, len(lines)
	for start < end && strings.TrimSpace(lines[start]) == "" {
		start++
	}
	for end > start && strings.TrimSpace(lines[end-1]) == "" {
		end--
	}
	return strings.Join(lines[start:end], "\n")
}

func strPtr(s string) *string { return &s }

func deref(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

// closeSession 在后台把会话关掉，不等远端退出。
//
// 正常收场与超时收场都走它：Close 要等对面关通道，远端进程还在写、还在睡的时候，
// 等它就等于让整批陪着等。会话所属的连接在 step 返回后关闭，后台这次 Close 随之解开。
func closeSession(s *ssh.Session) {
	go func() { _ = s.Close() }()
}
