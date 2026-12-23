package execute

import (
	"context"
	"net"
	"path/filepath"
	"strings"
	"testing"

	"sshfleet/internal/contract"
	"sshfleet/internal/message"
)

// passwdFakePlan 造一张走假目标的改密计划：一台机器、一张只认过期与改密两类的判据表。
func passwdFakePlan(t *testing.T, ft *fakeTarget) *contract.Plan {
	t.Helper()
	host, port, err := net.SplitHostPort(ft.addr)
	if err != nil {
		t.Fatalf("拆假目标地址失败：%v", err)
	}
	p := passwdTestPlan()
	p.Nodes = []contract.Node{{IP: host, Port: port, User: "tester", Password: "secret", NewPassword: "newsecret"}}
	p.Run = contract.RunParams{TimeoutExecute: 10, Interpreter: "bash"}
	p.RunFacts = contract.RunFacts{SuPassword: contract.SuPasswordNotSent}
	steps := p.Tables.PasswdSteps
	p.Tables = passwdTables()
	p.Tables.PasswdSteps = steps
	p.Tables.Categories = append([]contract.Category{{
		Name:     message.CategoryPasswdExpired,
		Keywords: []string{"password expired"},
	}}, p.Tables.Categories...)
	p.Tables.Categories = append(p.Tables.Categories, contract.Category{
		Name:     "会话被中断",
		Keywords: []string{"sshfleet.session.exit_missing"},
	})
	return p
}

func runPasswdOnFake(t *testing.T, p *contract.Plan) contract.NodeResult {
	t.Helper()
	dir := t.TempDir()
	paper, fail := Run(context.Background(), p, contract.Landings{
		Terminal: filepath.Join(dir, "terminal-output.txt"),
		ExecLog:  filepath.Join(dir, "SSHFleetExec.log"),
	}, nil)
	if fail != nil {
		t.Fatalf("不该起不来：%+v", fail)
	}
	if len(paper.Items) != 1 {
		t.Fatalf("应当交回一台结果，实际 %d 台", len(paper.Items))
	}
	return paper.Items[0]
}

// 会话跑到一半断了、没拿到冒号步骤的退出码，也没见过过期信号：这不是「干净收场」，
// 不能往报错原文追加「密码未过期」，也不能归到「密码未过期」那一类。
func TestRunPasswdMissingExitStatusIsNotNotExpired(t *testing.T) {
	ft := startFakeTarget(t)
	ft.omitExitStatus()

	item := runPasswdOnFake(t, passwdFakePlan(t, ft))

	if !item.Connected {
		t.Fatalf("这台该连上了，错误原文 %q", item.ErrorText)
	}
	if item.ExitCode != nil {
		t.Fatalf("改密没有目的命令，退出码该空着，实际 %v", *item.ExitCode)
	}
	if strings.Contains(item.ErrorText, "sshfleet.passwd.not_expired") {
		t.Fatalf("会话没拿到退出码，不该被说成「密码未过期」：%q", item.ErrorText)
	}
	if !strings.Contains(item.ErrorText, "sshfleet.session.exit_missing") {
		t.Fatalf("该保留会话没拿到退出码的原文：%q", item.ErrorText)
	}
	if item.Category != "会话被中断" {
		t.Fatalf("该按会话被中断归类，实际 %q（错误原文 %q）", item.Category, item.ErrorText)
	}
}

// 对照：真正干净收场且没见过过期信号（较真的「本来不用改」）仍归「密码未过期」。
func TestRunPasswdCleanWithoutSignalStaysNotExpired(t *testing.T) {
	ft := startFakeTarget(t)

	item := runPasswdOnFake(t, passwdFakePlan(t, ft))

	if item.TimedOut || item.Cancelled {
		t.Fatalf("干净收场的这台不该带超时/取消：%+v", item)
	}
	if !strings.Contains(item.ErrorText, "sshfleet.passwd.not_expired: no password-expiry prompt seen") {
		t.Fatalf("没见过过期信号该照实说「密码未过期」：%q", item.ErrorText)
	}
	if item.Category != "密码未过期" {
		t.Fatalf("干净但没过期该归「密码未过期」，实际 %q", item.Category)
	}
}

// 提示词用完、远端仍在追问：工具自己关掉会话早收场。这一步不是干净收场，不能算改密成功，
// 该照实说「改密未完成 / 提示词用完」。
func TestRunPasswdPromptExhaustedIsNotSuccess(t *testing.T) {
	ft := startFakeTarget(t)
	ft.exhaustPasswdPrompts()

	item := runPasswdOnFake(t, passwdFakePlan(t, ft))

	if !item.Connected {
		t.Fatalf("这台该连上了，错误原文 %q", item.ErrorText)
	}
	if item.Category != "改密未完成" {
		t.Fatalf("答完仍被追问该归「改密未完成」，实际 %q（错误原文 %q，步骤 %+v）", item.Category, item.ErrorText, item.Steps)
	}
	if !strings.Contains(item.ErrorText, "sshfleet.passwd.give_up") {
		t.Fatalf("该写「提示词用完仍被追问」那句报文：%q", item.ErrorText)
	}
	for _, s := range item.Steps {
		if s.Name == contract.StepPasswd && s.ExitCode != nil && *s.ExitCode == 0 {
			t.Fatalf("早收场的冒号步骤不该记成退出码 0：%+v", item.Steps)
		}
	}
}

// 改密收场三态矩阵：连接、超时、取消、冒号步骤的退出码与是否见过信号逐格钉住。
func TestPasswdEndingStates(t *testing.T) {
	zero := contract.Step{Name: contract.StepPasswd, ExitCode: intPtr(0)}
	nonzero := contract.Step{Name: contract.StepPasswd, ExitCode: intPtr(1)}
	noCode := contract.Step{Name: contract.StepPasswd}
	cases := []struct {
		name      string
		res       contract.NodeResult
		sawExpiry bool
		want      passwdEnd
	}{
		{"未连上", contract.NodeResult{Steps: []contract.Step{zero}}, true, passwdFailed},
		{"超时", contract.NodeResult{Connected: true, TimedOut: true, Steps: []contract.Step{zero}}, true, passwdFailed},
		{"取消", contract.NodeResult{Connected: true, Cancelled: true, Steps: []contract.Step{zero}}, true, passwdFailed},
		{"没有冒号步骤", contract.NodeResult{Connected: true}, true, passwdFailed},
		{"冒号步骤没拿到退出码", contract.NodeResult{Connected: true, Steps: []contract.Step{noCode}}, true, passwdFailed},
		{"冒号步骤退出码非 0", contract.NodeResult{Connected: true, Steps: []contract.Step{nonzero}}, true, passwdFailed},
		{"干净但没见过信号", contract.NodeResult{Connected: true, Steps: []contract.Step{zero}}, false, passwdCleanUnsignaled},
		{"干净且见过信号", contract.NodeResult{Connected: true, Steps: []contract.Step{zero}}, true, passwdCleanSignaled},
	}
	for _, c := range cases {
		if got := passwdEnding(&c.res, c.sawExpiry); got != c.want {
			t.Errorf("%s：got %v want %v", c.name, got, c.want)
		}
	}
}

// 成功分类只认「干净且见过信号」那一态，不再靠报错原文为空来推。
func TestCategoryOfPasswdCleanSignaledIsSuccess(t *testing.T) {
	tables := passwdTables()
	res := contract.NodeResult{Connected: true, Steps: []contract.Step{{Name: contract.StepPasswd, ExitCode: intPtr(0)}}}

	if got := categoryOf(contract.ModePasswd, tables, &res, "", true); got != "改密成功" {
		t.Fatalf("干净且见过信号该算成功，实际 %q", got)
	}
	if got := categoryOf(contract.ModePasswd, tables, &res, "", false); got == "改密成功" {
		t.Fatalf("没见过信号不该算成功，实际 %q", got)
	}
}
