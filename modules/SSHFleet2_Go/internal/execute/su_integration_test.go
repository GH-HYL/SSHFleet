//go:build integration

package execute

// su 那一路的真机用例：切身份跑一条命令；超时到点及时返回。
//
// 红帽系的改密问答时序（`(current) UNIX password:`）仍靠单测喂真实字节——真机是 Ubuntu 时
// 走不到那一路；换 CentOS 7.9 目标时这两条照跑，`--su` 成功那条会顺带覆盖 util-linux 2.23 的
// su 实现。

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/parse"
)

// suPlanFor 造一张走 `--su` 的真纸：清单六列，第 5、6 列是登录账号自己与同一个口令。
//
// 切到自己也走完整的 su 认证与 `-c` 包裹，不额外造账号——集成用例不该要求目标机预先
// 铺好第二个账号。
func suPlanFor(t *testing.T, args ...string) *contract.Plan {
	t.Helper()
	host, port, user, pass := integrationCore(t)

	dir := t.TempDir()
	body := strings.ReplaceAll(testConfig, "@USER@", user)
	body = strings.ReplaceAll(body, "@PASS@", pass)
	writeTestConfig(t, dir, body)

	manifest := filepath.Join(dir, "nodes.csv")
	line := fmt.Sprintf("%s,%s,%s,%s,%s,%s\n", host, port, user, pass, user, pass)
	if err := os.WriteFile(manifest, []byte(line), 0o644); err != nil {
		t.Fatalf("写临时清单失败：%v", err)
	}

	t.Chdir(dir)
	_, plan, _, fail, _ := parse.Run(append([]string{"sshfleet2", "-f", manifest, "--su"}, args...), "integration")
	if fail != nil {
		t.Fatalf("解析站起不来：%+v", fail)
	}
	if plan == nil {
		t.Fatal("解析站既没给纸也没说起不来")
	}
	return plan
}

// TestRunSuOnRealTarget 切到登录账号自己跑 `id -un`：干净成功，输出就是那个账号，
// 执行日志里有本台 su 账号与「已向 su 提交口令」两行。
func TestRunSuOnRealTarget(t *testing.T) {
	_, _, user, _ := integrationCore(t)
	p := suPlanFor(t, "-c", "id -un")

	item, _, execLog := runOneInto(t, context.Background(), p)
	if item.Category != "执行成功" {
		t.Fatalf("切身份跑一条干净命令该成功，实际 %q（%s）", item.Category, item.ErrorText)
	}
	if got := strings.TrimSpace(item.Output); got != user {
		t.Fatalf("切过去之后应当是 %q，实际 %q", user, got)
	}

	logText := readFileString(t, execLog)
	for _, want := range []string{"su 目标账号 " + user, "已向 su 提交口令（账号：" + user + "）"} {
		if !strings.Contains(logText, want) {
			t.Fatalf("执行日志里没有 %q", want)
		}
	}
}

// TestRunSuTimeoutReturnsPromptly 超时到点就交结果，不等远端那条命令自己退出。
//
// 远端 `sleep 8`、执行超时 1 秒：改前关会话是同步的，整批跟着远端的时长走；改后要求
// 5 秒内返回，且分类仍是「执行超时」（两枚标记都到了，取的是工具自己的超时报文）。
func TestRunSuTimeoutReturnsPromptly(t *testing.T) {
	p := suPlanFor(t, "-c", "sleep 8", "-t", "1")

	start := time.Now()
	item, _, _ := runOneInto(t, context.Background(), p)
	elapsed := time.Since(start)

	if elapsed > 5*time.Second {
		t.Fatalf("1 秒超时却用了 %v 才返回——关会话又被远端拖住了", elapsed)
	}
	if !item.TimedOut || item.Category != "执行超时" {
		t.Fatalf("该按超时收场，实际 TimedOut=%v 分类=%q（%s）", item.TimedOut, item.Category, item.ErrorText)
	}
}

// readFileString 读一份小文件，失败就把测试停掉。
func readFileString(t *testing.T, path string) string {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("读 %s 失败：%v", path, err)
	}
	return string(data)
}
