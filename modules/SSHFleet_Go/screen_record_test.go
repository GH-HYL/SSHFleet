package main

// 终端屏幕记录的进程级用例：起真二进制，看 history/SSHFleetScreen.log 里到底有什么。
//
// 接缝用现成的进程出入口（orderBinary / stageOrderDir 这一套）；记录文件与工具日志
// 同住历史根，所以直接读工作目录下的 history/SSHFleetScreen.log。

import (
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

var (
	startMarkerRe   = regexp.MustCompile(`^──── \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} 开始 ────$`)
	confirmMarkerRe = regexp.MustCompile(`^──── \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} 确认执行 ────$`)
	summaryMarkerRe = regexp.MustCompile(`^──── \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} 汇总完成 ────$`)
	datePrefixRe    = regexp.MustCompile(`^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}`)
)

func runScreenProbe(t *testing.T, bin, dir, stdin string, args ...string) (int, string) {
	t.Helper()
	cmd := exec.Command(bin, args...)
	cmd.Dir = dir
	cmd.Env = append(os.Environ(), "MSYS2_ARG_CONV_EXCL=*")
	if stdin != "" {
		cmd.Stdin = strings.NewReader(stdin)
	}
	var buf strings.Builder
	cmd.Stdout = &buf
	cmd.Stderr = &buf
	runErr := cmd.Run()
	out := buf.String()
	if exit, ok := runErr.(*exec.ExitError); ok {
		return exit.ExitCode(), out
	}
	if runErr != nil {
		t.Fatalf("起二进制失败：%v", runErr)
	}
	return 0, out
}

func readScreenRecord(t *testing.T, dir string) (string, []string) {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(dir, "history", "SSHFleetScreen.log"))
	if err != nil {
		t.Fatalf("读不到屏幕记录：%v", err)
	}
	body := string(data)
	trimmed := strings.TrimRight(body, "\n")
	if trimmed == "" {
		return body, nil
	}
	return body, strings.Split(trimmed, "\n")
}

// 交互跑一次：确认屏、开始执行与统计块进记录；执行站逐台结果行与进度面板不进；
// 颜色控制符剥掉；三行时间与执行站去向说明行都在文件里且不上屏。
func TestScreenRecordCapturesToolOutputOnly(t *testing.T) {
	module, err := os.Getwd()
	if err != nil {
		t.Fatalf("取当前目录失败：%v", err)
	}
	bin := orderBinary(t)
	dir := stageOrderDir(t, module, orderRow{})

	code, out := runScreenProbe(t, bin, dir, "y\n", "-c", "id", "-f", "ok.csv")
	if code != 0 {
		t.Fatalf("节点失败也应当退 0，got %d：\n%s", code, out)
	}

	body, lines := readScreenRecord(t, dir)
	for _, want := range []string{
		"SSHFleet - 执行选项/参数确认",
		"以上确认无误，开始执行？",
		"SSHFleet工具开始执行......",
		"节点总数",
	} {
		if !strings.Contains(body, want) {
			t.Fatalf("屏幕记录缺「%s」：\n%s", want, body)
		}
	}
	for _, unwanted := range []string{
		"【192.0.2.10】",
		"\x1b[",
	} {
		if strings.Contains(body, unwanted) {
			t.Fatalf("屏幕记录不该出现 %q：\n%s", unwanted, body)
		}
	}
	if strings.Contains(out, "──── ") {
		t.Fatalf("时间行只进文件、不该上屏：\n%s", out)
	}
	if strings.Contains(out, "不记在本文件") {
		t.Fatalf("说明行只进文件、不该上屏：\n%s", out)
	}
	if !strings.Contains(out, "【192.0.2.10】") {
		t.Fatalf("执行站的逐台结果应照旧上屏：\n%s", out)
	}
	if len(lines) < 3 || !startMarkerRe.MatchString(lines[0]) {
		t.Fatalf("第一行应为开始时间行：%v", lines)
	}
	if !summaryMarkerRe.MatchString(lines[len(lines)-1]) {
		t.Fatalf("最后一行应为汇总完成时间行：%q", lines[len(lines)-1])
	}
	confirmAt, noteAt := -1, -1
	for i, ln := range lines {
		if confirmMarkerRe.MatchString(ln) {
			confirmAt = i
		}
		if strings.Contains(ln, "terminal-output.txt") && strings.Contains(ln, "terminal-output.xlsx") {
			noteAt = i
		}
		if strings.Contains(ln, "SSHFleet工具开始执行......") && datePrefixRe.MatchString(ln) {
			t.Fatalf("普通行不该带时间戳前缀：%q", ln)
		}
	}
	if confirmAt < 0 {
		t.Fatalf("缺确认执行时间行：\n%s", body)
	}
	if noteAt < 0 {
		t.Fatalf("缺执行站输出说明行：\n%s", body)
	}
	if !strings.Contains(lines[noteAt], "history/") {
		t.Fatalf("说明行应指向本次归档目录：%q", lines[noteAt])
	}
}

// 配置没读到的路径（空目录 + 帮助）一个字节都不留：连 history 都不该建。
func TestScreenRecordNotCreatedWithoutConfig(t *testing.T) {
	bin := orderBinary(t)
	dir := t.TempDir()

	code, out := runScreenProbe(t, bin, dir, "", "-h")
	if code == 0 {
		t.Fatalf("空目录没有配置，不该退 0：\n%s", out)
	}
	if !strings.Contains(out, "没有配置文件") {
		t.Fatalf("应报配置缺失：\n%s", out)
	}
	if _, err := os.Stat(filepath.Join(dir, "history")); !os.IsNotExist(err) {
		t.Fatalf("配置没读到时不该建 history：%v", err)
	}
}

// 配置读到但运行被拒的那次也记：拒绝屏进文件，不写汇总完成时间行。
func TestScreenRecordCapturesRefusedRun(t *testing.T) {
	module, err := os.Getwd()
	if err != nil {
		t.Fatalf("取当前目录失败：%v", err)
	}
	bin := orderBinary(t)
	dir := stageOrderDir(t, module, orderRow{})

	code, out := runScreenProbe(t, bin, dir, "", "-c", "ls", "-d", "/etc/passwd")
	if code == 0 {
		t.Fatalf("被拒的运行不该退 0：\n%s", out)
	}
	body, lines := readScreenRecord(t, dir)
	if !strings.Contains(body, "只能指定一个") {
		t.Fatalf("拒绝屏应进屏幕记录：\n%s", body)
	}
	if len(lines) == 0 || !startMarkerRe.MatchString(lines[0]) {
		t.Fatalf("第一行应为开始时间行：%v", lines)
	}
	for _, ln := range lines {
		if summaryMarkerRe.MatchString(ln) {
			t.Fatalf("被拒的运行不该写汇总完成时间行：%q", ln)
		}
	}
}
