package gate

import (
	"io"
	"os"
	"strings"
	"testing"

	"sshfleet/internal/contract"
)

func captureStdout(t *testing.T, fn func()) string {
	t.Helper()
	old := os.Stdout
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatalf("建管道失败：%v", err)
	}
	os.Stdout = w
	defer func() { os.Stdout = old }()
	fn()
	_ = w.Close()
	os.Stdout = old
	data, err := io.ReadAll(r)
	if err != nil {
		t.Fatalf("读输出失败：%v", err)
	}
	return string(data)
}

// --yes 跳过确认屏时，未用列的独立提示仍在跳过那行之前打出，且不拦执行。
func TestUnusedColumnNoticeShownWithYes(t *testing.T) {
	p := &contract.Plan{
		Mode:      contract.ModeCommand,
		Task:      contract.Task{Command: &contract.CommandTask{Text: "uptime"}},
		Run:       contract.RunParams{Yes: true, Interpreter: "bash", Downlink: "uptime", Stdin: "uptime"},
		Resources: contract.Resources{Manifest: "ok.csv"},
		Notices: []contract.Notice{{
			Kind: contract.NoticeUnusedColumn, Column: 5,
			Role: contract.ColumnRoleSuUser, Cause: contract.UnusedNoSu, Rows: []int{1},
		}},
	}
	var r Refusal
	out := captureStdout(t, func() {
		r, _ = Run(p, false)
	})
	if r != nil {
		t.Fatalf("--yes 下提示不拦执行，实际被拒：%s", r.Say().Text())
	}
	noticeAt := strings.Index(out, "[提示] 清单第 1 行第 5 列写了 su账号，本次没加 --su，这一台用不到")
	skipAt := strings.Index(out, "跳过执行选项/参数确认")
	if noticeAt < 0 {
		t.Fatalf("--yes 下没打未用列提示：\n%s", out)
	}
	if skipAt < 0 {
		t.Fatalf("--yes 下没打跳过确认那行：\n%s", out)
	}
	if noticeAt > skipAt {
		t.Fatalf("未用列提示要在跳过那行之前：\n%s", out)
	}
}

// 确认屏两行只属于参数确认屏：--yes 跳过时屏上不出现。
func TestColumnRowsNotWithYes(t *testing.T) {
	p := &contract.Plan{
		Mode:      contract.ModeCommand,
		Task:      contract.Task{Command: &contract.CommandTask{Text: "uptime"}},
		Run:       contract.RunParams{Yes: true, Interpreter: "bash", Downlink: "uptime", Stdin: "uptime"},
		Resources: contract.Resources{Manifest: "ok.csv"},
	}
	out := captureStdout(t, func() {
		if r, _ := Run(p, false); r != nil {
			t.Fatalf("--yes 不该被拒：%s", r.Say().Text())
		}
	})
	for _, label := range []string{"清单列义", "填写状态"} {
		if strings.Contains(out, label) {
			t.Fatalf("--yes 跳过确认屏时不该出现 %q：\n%s", label, out)
		}
	}
}
