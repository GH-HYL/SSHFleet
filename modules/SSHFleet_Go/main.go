// 塔尖：入口所在的包，只做三件事——分叉（认这次走哪条路）、搬（把纸递给下一站）、退（按结论给退出码）。
//
// 五站按固定次序往下走，一站一个包，只把东西交给下一站：
//
//	解析 → 闸门 → 执行 → 结算 → 报告
//
// 塔尖不判参数、不读配置、不拼句子；分叉只依据各站递回来的结局。
// 判据见 ADR-0032 第五条。
package main

import (
	"os"
	"path/filepath"
	"time"

	"sshfleet/internal/archive"
	"sshfleet/internal/console"
	"sshfleet/internal/contract"
	"sshfleet/internal/credential"
	"sshfleet/internal/execute"
	"sshfleet/internal/exitcode"
	"sshfleet/internal/gate"
	"sshfleet/internal/interrupt"
	"sshfleet/internal/keytool"
	"sshfleet/internal/log"
	"sshfleet/internal/message"
	"sshfleet/internal/parse"
	"sshfleet/internal/report"
	"sshfleet/internal/settle"
)

// appVersion 是版本号的唯一出处：发布脚本按这一行改号（release.py 认这个字面量），
// 不自行编号。
const appVersion = "2.0.0"

// timeMarker 是屏幕记录里关键节点的时间行：屏幕原文不带逐行时间戳，只在开始、
// 确认执行、汇总完成各留一行。
func timeMarker(event string) string {
	return "──── " + time.Now().Format("2006-01-02 15:04:05") + " " + event + " ────\n"
}

func main() {
	// 起跑准备 1：摆正控制台。Windows 出厂是 936 码页，我们写出去的是 UTF-8；
	// 退出前由 finish 还回去。
	console.Prepare()

	// 起跑准备 2：日志句柄先声明、后赋值。几个收场口都要用它，而 Close 对 nil 是空动作，
	// 没建起日志的路径也能安全走到收场。
	var lg *log.Logger
	// 终端屏幕记录的句柄，与工具日志同一道门建立；nil 时 Close 同样无害。
	var screenLog *log.Logger

	// finish 是唯一的退场收尾：摘掉屏幕记录、关日志、还码页、按结论退出。
	// os.Exit 不跑 defer，所以每条退出路径都显式走这里。
	finish := func(kind exitcode.Kind) {
		console.StopRecord()
		_ = screenLog.Close()
		_ = lg.Close()
		console.Restore()
		os.Exit(exitcode.Code(kind))
	}

	// 起跑准备 3：登记中断。此刻还没改过任何东西，收到中断就还码页、退 130；
	// 确认屏放行后由 intr.Handoff() 交给执行段，此后中断只取消、不再收场（ADR-0042）。
	intr := interrupt.Begin(func() { finish(exitcode.Interrupted) })

	// ── 1/5 解析站 ────────────────────────────────────────────────────────────
	// 收：argv 与版本常量。交回一种结局，另带一条延后项：
	//   plan  —— 信封，进五站流水线
	//   krun  —— 一条不进流水线的密钥管理小命令
	//   say   —— 一句要打给使用者的话（帮助、空参数）
	//   fail  —— 起不来
	//   later —— 解析时发现、等闸门判完前面几层才报的「起不来」（ADR-0052 决定五）
	say, plan, krun, fail, later := parse.Run(os.Args, appVersion)

	// 建工具日志：只在解析读到了配置（这一趟站在运行根里）时建；配置都没读到的那条路
	// 不该因为跑过一次就在工作目录里长出 history。两格落点由归档包发，本包只递给日志包；
	// 不建时句柄留 nil，下面所有调用都无害。
	toolDir, toolFile := archive.ToolLog(contract.HistoryDir)
	toolPath := archive.ToolLogPath(contract.HistoryDir)
	var err error
	if fail != nil && !fail.ConfigRead {
		toolPath = ""
	} else {
		lg, err = log.Init(toolDir, toolFile)
	}

	// fatal 是「起不来」的统一收尾：落工具日志、打那一屏、按「起不来」退出。
	// 屏由 message 成形，本包只递事实（哪一环、哪句话、带不带日志行）。
	fatal := func(where string, body message.FatalBody, logPath string) {
		lg.Fatal(where, body.Text())
		console.Print(message.Fatal(where, body, logPath))
		finish(exitcode.CannotStart)
	}

	// 日志都建不起来的那条路没有日志可写，直接打屏退出。
	if err != nil {
		console.Print(message.LogInitFailed(err))
		finish(exitcode.CannotStart)
	}
	lg.Startup(toolDir, toolFile)

	// 终端屏幕记录：与工具日志同一道门（读到配置才建），放在历史根、启动即打开——
	// 危险匹配、确认屏这些归档目录建好之前的屏也记得到。打不开按「起不来」处理。
	if toolPath != "" {
		screenDir, screenFile := archive.ScreenLog(contract.HistoryDir)
		screenLog, err = log.InitScreen(screenDir, screenFile)
		if err != nil {
			fatal(contract.WhereOutput, message.CannotStartBody(contract.CannotStart{
				Reason: contract.CannotStartReason{
					Kind:   contract.CannotStartOutputScreen,
					Place:  filepath.Join(screenDir, screenFile),
					Origin: err.Error(),
				},
			}), toolPath)
		}
		console.RecordTo(screenLog)
		console.RecordNote(timeMarker("开始"))
	}

	// 分叉：按解析站交回的结局决定走哪条路。
	switch {
	case fail != nil:
		// 起不来。配置没读到的那一步日志还没建，屏上不带「日志：」行。
		logPath := toolPath
		if fail.NoLog {
			logPath = ""
		}
		fatal(fail.Where, message.CannotStartBody(*fail), logPath)

	case krun != nil:
		// 一条不进流水线的小命令：交给密钥管理包执行，按它交回的结局收场。
		// 塔尖不判断该不该跑——三条密钥命令各自读自己那一小块配置（ADR-0032 第五条）。
		lg.Info(message.KeyModeEntered(krun.Which).Plain())
		if cannot := keytool.Run(*krun, credential.DefaultKeySource()); cannot != nil {
			fatal(cannot.Where, message.CannotStartBody(*cannot), toolPath)
		}

	case plan != nil:
		// 信封：这一趟进五站流水线，下面依次是闸门、执行、结算、报告。

		// 主密钥预检：加密开着才问主密钥齐不齐；不一致只提醒、不拦（ADR-0034 决定六）。
		// 排在闸门之前，先提醒再进确认屏。
		if facts, need := credential.Precheck(plan.Run.Encrypted); need {
			console.Print(message.KeyPrecheckNote(facts))
			lg.Warn(message.KeyPrecheckTrace(facts.State).Plain())
		}

		// ── 2/5 闸门站 ────────────────────────────────────────────────────────
		// 收：解析站的那张纸。交回拒绝（nil 表示放行）与一条留痕。
		// 闸门不碰屏幕、不持日志：拒绝连同要说的话交回塔尖，由塔尖打屏、留痕、退。
		refusal, note := gate.Run(plan, later != nil)
		if note.Text() != "" {
			lg.Warn(note.Text())
		}
		if refusal != nil {
			console.Print(refusal.Say())
			// 拒绝也落日志：屏末报了「日志：<路径>」，日志里就得有那一行。
			// 空正文表示这一拒不留痕（使用者自己答否、危险框上按不继续）。
			if trace := refusal.Trace(); trace.Plain() != "" {
				lg.Fatal(contract.WhereCLI, trace.Plain())
			}
			finish(exitcode.Refused)
		}

		// 放行但带延后项：这一趟注定起不来。排在建归档目录之前——注定不成的不留产物。
		if later != nil {
			fatal(later.Where, message.CannotStartBody(*later), toolPath)
		}

		// 确认屏已过：中断从这里交给执行段，此后按 Ctrl+C 只取消、不直接收场（ADR-0042）。
		intr.Handoff()
		console.RecordNote(timeMarker("确认执行"))

		// 建本次归档目录：本次执行的产物全在它下面，落点字符串由归档包发。
		paths, aerr := archive.Create(contract.HistoryDir, string(plan.Mode), plan.Run.Remark, time.Now())
		if aerr != nil {
			// 站只交事实（哪个目录、系统原话），句子由 message 成形（ADR-0047）。
			fatal(contract.WhereOutput, message.CannotStartBody(contract.CannotStart{
				Reason: contract.CannotStartReason{
					Kind:   contract.CannotStartArchiveDir,
					Place:  paths.Dir,
					Origin: aerr.Error(),
				},
			}), toolPath)
		}
		// 塔尖自己做过的动作自己留痕：归档目录已建、工具日志已轮转。
		lg.Success(message.TraceArchiveCreated(paths.Dir).Plain())
		lg.Info(message.TraceExecLogRotated(paths.ExecLog).Plain())

		// 执行站的逐台结果、命令输出与进度面板不进屏幕记录，这里说明它们去哪了。
		console.RecordNote("（执行站的逐台结果、命令输出与进度面板不记在本文件：见 " +
			paths.Terminal + " 与 " + paths.OutputXlsx + "）\n")

		// 闸门交上来的留痕也写进归档执行日志（--yes 跳过确认、危险命令放行、脚本后缀回退等）。
		// 执行日志是追加打开，这一句先写、落在最前面，标出这一轮怎么开跑的。
		if note.Text() != "" {
			execLog, lerr := log.InitExec(paths.ExecLog)
			if lerr != nil {
				// 开不出执行期日志就不执行，不悄悄吞掉。
				fatal(contract.WhereOutput, message.CannotStartBody(contract.CannotStart{
					Reason: contract.CannotStartReason{
						Kind:   contract.CannotStartOutputLog,
						Place:  paths.ExecLog,
						Origin: lerr.Error(),
					},
				}), toolPath)
			}
			execLog.Warn(note.Text())
			_ = execLog.Close()
		}

		// ── 3/5 执行站 ────────────────────────────────────────────────────────
		// 收：闸门的纸、归档落点、取消信号（同一上下文往下递）。
		// 交回第二张纸（每台的事实）；执行期间刷屏与写执行日志都归它。
		paper, cannot := execute.Run(intr.Context(), plan, contract.Landings{Terminal: paths.Terminal, ExecLog: paths.ExecLog}, nil)
		if cannot != nil {
			fatal(cannot.Where, message.CannotStartBody(*cannot), toolPath)
		}
		// 执行期日志写完，切回工具日志。
		lg.Info(message.TraceExecLogClosed(paths.ExecLog).Plain())

		// ── 4/5 结算站 ────────────────────────────────────────────────────────
		// 收：第二张纸。交回第三张纸（总账），它不打开纸里的明细，原样往下递。
		ledger := settle.Run(paper)

		// 把总账补写进执行期日志的收尾行。执行已结束，开不出来只留痕、不停机。
		if execLog, lerr := log.InitExec(paths.ExecLog); lerr == nil {
			execLog.Info(message.ExecSummaryLog(ledger))
			_ = execLog.Close()
		} else {
			lg.Warn(message.TraceExecLogSummaryLost(paths.ExecLog, lerr.Error()).Plain())
		}

		// 被中断那次多两句：屏幕一句在前、日志一句在后，都排在报告之前。
		// 「被中断」读纸上的事实，不由塔尖自己看上下文（ADR-0042 决定二）。
		if paper.Interrupted {
			console.Print(message.InterruptLine())
			lg.Warn(message.InterruptLog().Text())
		}

		// ── 5/5 报告站 ────────────────────────────────────────────────────────
		// 收：总账与归档落点。屏幕统计块、report.txt、两张表格都由它出；
		// 它交回的 warns 自己打上屏，塔尖只负责落工具日志。
		warns, cannot := report.Run(ledger, paths)
		if cannot != nil {
			fatal(cannot.Where, message.CannotStartBody(*cannot), toolPath)
		}
		for _, w := range warns {
			lg.Warn(w.Plain())
		}
		console.RecordNote(timeMarker("汇总完成"))
		// 收尾：只在真正跑完执行链之后写退出留痕，再补一条与开头同形的分隔线。
		lg.Info(message.TraceExit(filepath.Join(toolDir, toolFile)).Plain())
		lg.Closing()

	default:
		// 一句要打给使用者的话（-h、空参数）：打完即退。
		console.Print(say)
		finish(exitcode.Success)
	}

	// 跑完：有节点失败也退 0。
	finish(exitcode.Success)
}
