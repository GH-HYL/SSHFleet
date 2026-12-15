package execute

// 认证那一摊：材料分开（ADR-0070）与只补一次的重连（ADR-0069）。
//
// 这几条都站在「假目标机 + Run」这个口子上——认证在握手期，服务端看得见来了几次连接，
// 所以「补了一次」与「一次都没多重试」用连接数判，不去看客户端内部怎么写的。

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/pem"
	"errors"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"golang.org/x/crypto/ssh"

	"sshfleet2/internal/contract"
)

// authPlan 造一张连假目标机的命令模式纸。
func authPlan(t *testing.T, ft *fakeTarget, node contract.Node) *contract.Plan {
	t.Helper()
	host, port, err := net.SplitHostPort(ft.addr)
	if err != nil {
		t.Fatalf("拆地址失败：%v", err)
	}
	node.IP, node.Port = host, port
	node.User = "tester"
	return &contract.Plan{
		Mode:     contract.ModeCommand,
		Task:     contract.Task{Command: &contract.CommandTask{Text: "echo hi"}},
		Nodes:    []contract.Node{node},
		Run:      contract.RunParams{Downlink: "echo hi", TimeoutExecute: 30, Interpreter: "bash"},
		RunFacts: contract.RunFacts{Downlink: "echo hi", SuPassword: contract.SuPasswordNotSent},
		Tables: contract.Tables{Categories: []contract.Category{
			{Name: "密码过期", Keywords: []string{"You are required to change your password immediately"}},
			// 与 config/keywords_error.conf 同形：`no_method` 挂在「身份验证失败」下，
			// 分类名不动，只有报文那一句不同。
			{Name: "身份验证失败", Keywords: []string{
				"sshfleet.connect.auth_failed", "sshfleet.connect.no_method",
			}},
		}},
	}
}

// onlyRun 跑一张纸，返回唯一那条事实。
func onlyRun(t *testing.T, p *contract.Plan) contract.NodeResult {
	t.Helper()
	paper, fail := runPlan(t, context.Background(), p)
	if fail != nil {
		t.Fatalf("不该起不来：%+v", fail)
	}
	if len(paper.Items) != 1 {
		t.Fatalf("应造一条事实，实际 %d 条", len(paper.Items))
	}
	return paper.Items[0]
}

// writeTempKey 落一把能在本地解析的私钥，返回路径。
func writeTempKey(t *testing.T) string {
	t.Helper()
	_, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatalf("造私钥失败：%v", err)
	}
	block, err := ssh.MarshalPrivateKey(priv, "")
	if err != nil {
		t.Fatalf("私钥转 PEM 失败：%v", err)
	}
	path := filepath.Join(t.TempDir(), "id_ed25519")
	if err := os.WriteFile(path, pem.EncodeToMemory(block), 0o600); err != nil {
		t.Fatalf("写私钥失败：%v", err)
	}
	return path
}

// 正常节点：握手一次，认证路径与今天逐字相同（多出的那条方法不在清单里，库不会去试）。
func TestPasswordNodeConnectsOnce(t *testing.T) {
	ft := startFakeTarget(t)
	it := onlyRun(t, authPlan(t, ft, contract.Node{Password: "secret"}))

	if !it.Connected {
		t.Fatalf("该连上：%q", it.ErrorText)
	}
	if got := ft.connCount(); got != 1 {
		t.Fatalf("正常节点只该握手一次，实际来了 %d 条连接", got)
	}
	if it.AuthMethod != "密码" {
		t.Fatalf("登录方式该记密码，实际 %q", it.AuthMethod)
	}
}

// 只认 keyboard-interactive 的机器：补一次重连就登得上，分类是成功。
func TestKeyboardOnlyFallsBackOnce(t *testing.T) {
	ft := startFakeTargetAuth(t, authKeyboardOnly)
	it := onlyRun(t, authPlan(t, ft, contract.Node{Password: "secret"}))

	if !it.Connected {
		t.Fatalf("补一次 kbd 后该连上：%q", it.ErrorText)
	}
	if got := ft.connCount(); got != 2 {
		t.Fatalf("该正好补一次（共 2 条连接），实际 %d 条", got)
	}
	if it.Category != "执行成功" {
		t.Fatalf("分类该是执行成功，实际 %q（错误原文 %q）", it.Category, it.ErrorText)
	}
}

// 密码真错：方法发出去了被拒，一次都不多重试——这是「常挂 kbd」被否掉的那份代价。
func TestWrongPasswordDoesNotRetry(t *testing.T) {
	ft := startFakeTargetAuth(t, authRejectAll)
	it := onlyRun(t, authPlan(t, ft, contract.Node{Password: "wrong"}))

	if it.Connected {
		t.Fatal("密码被拒却记成连上了")
	}
	if got := ft.connCount(); got != 1 {
		t.Fatalf("密码错不该重连，实际来了 %d 条连接", got)
	}
	if !strings.Contains(it.ErrorText, "attempted methods [none password]") {
		t.Fatalf("错误原文该是「发出去被拒」那一形态，实际 %q", it.ErrorText)
	}
	if it.Category != "身份验证失败" {
		t.Fatalf("分类该是身份验证失败，实际 %q", it.Category)
	}
}

// 目标机一种都不接受（密码认证与键盘交互都关着的机器）：报文要说清本次报了哪几种。
//
// 只甩库原文时，那句 `attempted methods [none]` 读起来像「工具一个方法都没发」——
// 实际它发了两遍。使用者照着查密码，查不出东西。
func TestNoMethodSaysWhatWeReported(t *testing.T) {
	ft := startFakeTargetAuth(t, authPublicKeyOnly)
	it := onlyRun(t, authPlan(t, ft, contract.Node{Password: "secret"}))

	if it.Connected {
		t.Fatalf("目标机一种都不认，却记成连上了：%q", it.ErrorText)
	}
	if got := ft.connCount(); got != 2 {
		t.Fatalf("该补一次（共 2 条连接），实际 %d 条", got)
	}
	if !strings.Contains(it.ErrorText, "本次报了密码与键盘交互") {
		t.Fatalf("报文该说清报了哪几种，实际 %q", it.ErrorText)
	}
	if !strings.Contains(it.ErrorText, "attempted methods [none]") {
		t.Fatalf("库原文该原样留着，实际 %q", it.ErrorText)
	}
	if it.Category != "身份验证失败" {
		t.Fatalf("分类该是身份验证失败，实际 %q", it.Category)
	}
}

// 兜底那次 PAM 说的话要参与判据：过期账号在 kbd 里说「密码必须马上改」，分类不能掉。
func TestFallbackKeepsExpiredCategory(t *testing.T) {
	ft := startFakeTargetAuth(t, authKbdExpired)
	it := onlyRun(t, authPlan(t, ft, contract.Node{Password: "secret"}))

	if it.Connected {
		t.Fatal("过期账号不该连上")
	}
	if !strings.Contains(it.ErrorText, "You are required to change your password immediately") {
		t.Fatalf("PAM 那句话没进错误原文：%q", it.ErrorText)
	}
	if it.Category != "密码过期" {
		t.Fatalf("分类该是密码过期，实际 %q", it.Category)
	}
	if got := ft.connCount(); got != 2 {
		t.Fatalf("该正好补一次，实际来了 %d 条连接", got)
	}
}

// 目标机收了 keyboard-interactive 却没后端（sshd 的 `UsePAM no`）：库只给一句协议号，
// 归到「一个方法都没被接受」那一档——别让它落成「握手失败」，把人指去查链路。
func TestKbdNoBackendBecomesNoMethod(t *testing.T) {
	raw := "ssh: handshake failed: ssh: unexpected message type 51 (expected 60)"
	if got := connectStageOfHandshakeError(errors.New(raw)); got != connectNoMethod {
		t.Fatalf("该归到 no_method，实际 %q", got)
	}
	fact := noMethodFact([]string{"密码", "键盘交互"}, true)
	if !strings.Contains(fact, "没有后端") {
		t.Fatalf("报文该点明没有后端，实际 %q", fact)
	}
}

// 加了 -k 就只有密钥：目标机不认这把公钥时，不许被纸上的密码救回去（ADR-0070）。
func TestKeyNodeDoesNotFallBackToPassword(t *testing.T) {
	ft := startFakeTarget(t) // 这台只认密码
	it := onlyRun(t, authPlan(t, ft, contract.Node{Password: "secret", Key: writeTempKey(t)}))

	if it.Connected {
		t.Fatalf("密钥被拒却靠密码连上了：%q", it.ErrorText)
	}
	if got := ft.connCount(); got != 1 {
		t.Fatalf("不加兜底（-k 不参与）该只来一条连接，实际 %d 条", got)
	}
	if !strings.HasPrefix(it.ErrorText, "sshfleet.connect.no_method: ") {
		t.Fatalf("原文该是「一个方法都没被接受」那条报文，实际 %q", it.ErrorText)
	}
	if it.Category != "身份验证失败" {
		t.Fatalf("分类名不该跟着换，实际 %q", it.Category)
	}
}

// 兜底的判据：方括号里只有 none 才命中，其余一律不命中（库改措辞时宁可不救）。
func TestNoneOnly(t *testing.T) {
	cases := []struct {
		text string
		want bool
	}{
		{"ssh: unable to authenticate, attempted methods [none], no supported methods remain", true},
		{"attempted methods [none password], no supported methods remain", false},
		{"attempted methods [none publickey], no supported methods remain", false},
		{"attempted methods [none publickey password], no supported methods remain", false},
		{"attempted methods [none keyboard-interactive], no supported methods remain", false},
		{"ssh: handshake failed: EOF", false},
		{"attempted methods [none", false}, // 方括号没闭合：取不到就按不重连
	}
	for _, c := range cases {
		if got := noneOnly(c.text); got != c.want {
			t.Errorf("noneOnly(%q) = %v，want %v", c.text, got, c.want)
		}
	}
}
