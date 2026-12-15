package execute

// 会话驱动：执行站跑一台机器只有一条路——读解析站随纸给出的形状事实，决定要不要终端、
// 要不要驱动代填、口令何时写、等哪枚标记、怎么收尾（ADR-0082 决定 4）。
//
// 普通命令、代填、su、su + 代填四个入口收在 runCommand 这一个入口里。两种会话形态各有
// 自己的开法：要终端走 runPTY（Start + 事件循环，边跑边应答），不要终端走管道路
// （runWithTimeout／waitSession）。结果字段与收尾判定只在 settleSession 成形一次，
// 不再由四个入口各拼一遍。

import (
	"context"
	"io"
	"strings"
	"time"

	"golang.org/x/crypto/ssh"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/message"
)

// sessionRun 一次会话跑下来的原始结果，交给 settleSession 统一成 NodeResult。
type sessionRun struct {
	raw     string
	outcome interactiveOutcome // PTY 路的事件结果；管道路为零值
	f       endFacts
	watch   *suWatch
	hook    *answerHook
	suSent  bool
}

// runCommand 在一台已有连接上跑这次的任务，把事实写进 res。
//
// 读形状事实，不看 Run 上的展示开关：要终端、要代填、口令送法、等哪枚标记、发哪条串。
// 会话开不起来、输入通道拿不到仍分开报（老版同口径）。
func (c *client) runCommand(ctx context.Context, p *contract.Plan, res *contract.NodeResult) {
	facts := p.RunFacts
	command := sessionDownlink(facts.Downlink, c.node.Downlink)

	var (
		run sessionRun
		ok  bool
	)
	if facts.NeedsPTY {
		run, ok = c.runPTYSession(ctx, p, facts, command, res)
	} else {
		run, ok = c.runPipeSession(ctx, p, facts, command, res)
	}
	if !ok {
		return
	}
	c.settleSession(p, facts, res, run)
}

// sessionDownlink 这一台实际发出去的下发行：su 逐台一条时节点上那份优先，其余用事实里的。
func sessionDownlink(plan, node string) string {
	if node != "" {
		return node
	}
	return plan
}

// runPTYSession 要终端的会话：代填由钩子驱动，su 口令见首个输出字节再写（3 秒兜底）。
func (c *client) runPTYSession(ctx context.Context, p *contract.Plan, facts contract.RunFacts, command string, res *contract.NodeResult) (sessionRun, bool) {
	out := &lockedBuffer{}
	var (
		hook    ptyHook
		answerH *answerHook
		watch   *suWatch
		suHook  *suAnswerHook
	)
	if facts.SuPassword == contract.SuPasswordOnFirstOutput {
		suHook = newSuAnswerHook(out, p, c.abortKeywords(p), c.node.SuPassword)
		hook = suHook
		answerH = suHook.inner
		watch = suHook.watch
	} else {
		answerH = newAnswerHook(out, p.Answers, MatchOptions{Regex: p.Run.MatchRegex, CaseSensitive: p.Run.MatchCaseSensitive}, c.abortKeywords(p))
		hook = answerH
	}

	// 发送通道要放得下「口令 + 每一条代填 + 中止」：钩子从不阻塞，收手的机会留给驱动那头。
	sendCap := len(p.Answers) + 1
	var onStart func()
	if suHook != nil {
		sendCap++
		onStart = suHook.startBlindTimer
	}
	outcome, ok := c.runPTY(ctx, res, hook, sendCap, command, seconds(p.Run.TimeoutExecute), onStart)
	if !ok {
		hook.Flush() // 会话没起来：停掉兜底那个计时器，没有东西可写
		return sessionRun{}, false
	}
	return sessionRun{
		raw:     out.String(),
		outcome: outcome,
		f:       endFactsOf(outcome.err, outcome.timedOut, outcome.canceled),
		watch:   watch,
		hook:    answerH,
		suSent:  suHook != nil && suHook.sent.Load(),
	}, true
}

// runPipeSession 不要终端的会话：下发行经 session.Run／Start 下发，正文走 stdin 管道。
//
// su 走 Start + waitSession（要先起会话再写口令）；其余走 runWithTimeout（Run 一步到底）。
func (c *client) runPipeSession(ctx context.Context, p *contract.Plan, facts contract.RunFacts, command string, res *contract.NodeResult) (sessionRun, bool) {
	session, err := c.conn.NewSession()
	if err != nil {
		res.ErrorText = c.mergeBanner(msg(envSession, sessionCreateFailed, err.Error()))
		return sessionRun{}, false
	}
	defer closeSession(session)

	out := &lockedBuffer{}
	var watch *suWatch
	if facts.WaitIdentityMarker {
		watch = newSuWatch(out)
		session.Stdout = watch
		session.Stderr = watch
	} else {
		session.Stdout = out
		session.Stderr = out
	}

	var w io.WriteCloser
	if facts.WaitIdentityMarker || facts.Stdin != "" {
		var werr error
		w, werr = session.StdinPipe()
		if werr != nil {
			res.ErrorText = c.mergeBanner(msg(envSession, sessionChannelFailed, werr.Error()))
			return sessionRun{}, false
		}
	}

	if facts.WaitIdentityMarker {
		return c.runPipeSu(ctx, p, facts, command, session, w, out, watch, res)
	}

	if facts.Stdin != "" {
		go func() {
			_, _ = io.WriteString(w, facts.Stdin)
			_ = w.Close()
		}()
	}

	start := time.Now()
	err, timedOut, cancelled := runWithTimeout(ctx, session, command, seconds(p.Run.TimeoutExecute))
	res.Cost = time.Since(start)
	return sessionRun{raw: out.String(), f: endFactsOf(err, timedOut, cancelled)}, true
}

// runPipeSu su 的管道路：先 Start 再写口令一次；正文等起跑标记到了再送（feedSuBody）。
func (c *client) runPipeSu(ctx context.Context, p *contract.Plan, facts contract.RunFacts, command string, session *ssh.Session, w io.WriteCloser, out *lockedBuffer, watch *suWatch, res *contract.NodeResult) (sessionRun, bool) {
	start := time.Now()
	if err := session.Start(command); err != nil {
		f := endFactsOf(err, false, false)
		res.Cost = time.Since(start)
		res.ExitCode = nil
		res.ErrorText = c.noteBeforeHint(deref(f.errText),
			msg(envRun, runSuNotStarted, "session did not start, identity not switched"))
		return sessionRun{}, false
	}

	sent := false
	if _, werr := io.WriteString(w, c.node.SuPassword+"\n"); werr == nil {
		sent = true
	}

	stop := make(chan struct{})
	defer close(stop)
	go feedSuBody(watch, w, session, facts.Stdin, stop)

	err, timedOut, cancelled := waitSession(ctx, session, seconds(p.Run.TimeoutExecute))
	res.Cost = time.Since(start)
	return sessionRun{raw: out.String(), f: endFactsOf(err, timedOut, cancelled), watch: watch, suSent: sent}, true
}

// settleSession 把一次会话的原始结果收成 NodeResult：脱标记、算退出码、拼报文。
//
// su 的判定表只有 suVerdictOf 一份；非 su 的普通路与代填路共用一份落盘判定与收尾。
func (c *client) settleSession(p *contract.Plan, facts contract.RunFacts, res *contract.NodeResult, run sessionRun) {
	f := run.f
	res.TimedOut, res.Cancelled = f.timedOut, f.cancelled

	if facts.WaitIdentityMarker {
		res.SuPasswordSent = run.suSent
		raw, dir := hideToolOutput(run.raw)
		res.PayloadDir = dir
		landed := strings.Contains(raw, suPayloadMarker)
		stripped := trimOuterBlankLines(stripPasswordPrompt(stripPayloadMarkers(raw)))
		v := suVerdictOf(landed, run.watch, f, stripped)
		res.Output, res.ExitCode = v.output, v.code
		reason := ""
		if facts.DrivesAnswers {
			reason = answerFacts(p, res, run.hook, &run.outcome)
		}
		res.ErrorText = c.noteBeforeHint(v.note, appendText(v.msg, reason))
		if facts.DrivesAnswers {
			res.ErrorText = appendText(res.ErrorText, message.AnswerMissedNote(p.Answers, res.Answer.Missed))
		}
		return
	}

	var delivered bool
	res.Output, res.PayloadDir, delivered = stripToolNotices(run.raw, facts.WaitPayloadMarker)
	res.Output = trimOuterBlankLines(res.Output)
	res.ExitCode = f.exitCode

	note := ""
	if facts.DrivesAnswers {
		note = answerFacts(p, res, run.hook, &run.outcome)
	} else if f.cancelled {
		note = abortMessage(true)
	}
	if !delivered && !f.cancelled {
		res.ExitCode = nil
		note = appendText(payloadNotDeliveredNote(f.timedOut), note)
	}
	res.ErrorText = c.noteBeforeHint(deref(f.errText), note)
	if facts.DrivesAnswers {
		res.ErrorText = appendText(res.ErrorText, message.AnswerMissedNote(p.Answers, res.Answer.Missed))
	}
}
