package parse

// 改密逐台读清单第 5 列：裸开关、逐行预检（明文/密文、缺失、解不开、形态）、列事实与提示。

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"sshfleet/internal/contract"
	"sshfleet/internal/message"
)

const (
	testMasterKey = "sshfleet-test-master-key-0123456789"
	testCipher    = "../credential/testdata/password.enc"
	testPlain     = "Sshfleet#2026"
)

// cryptoConfig 在临时目录里造一份配置，把 encrypt 开关换成要的取值并切过去。
func cryptoConfig(t *testing.T, encrypt bool) string {
	t.Helper()
	dir := writeTempConfig(t)
	path := filepath.Join(dir, configPath)
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("读临时配置失败：%v", err)
	}
	body := strings.Replace(string(data), "encrypt = false", "encrypt = "+boolLit(encrypt), 1)
	if encrypt {
		// 开了加密之后，配置里的凭据字段一律要绝对路径：这里指向凭据包那份密文样本。
		abs, err := filepath.Abs(testCipher)
		if err != nil {
			t.Fatalf("算绝对路径失败：%v", err)
		}
		body = strings.Replace(body, `password = "pw"`, `password = "`+abs+`"`, 1)
		body = strings.Replace(body, `secret_dir = ""`, `secret_dir = "`+dir+`"`, 1)
	}
	if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
		t.Fatalf("写临时配置失败：%v", err)
	}
	return dir
}

func boolLit(b bool) string {
	if b {
		return "true"
	}
	return "false"
}

// passwdBuild 只跑改密那一段：造配置、调 buildNodes。
func passwdBuild(t *testing.T, encrypt bool, rows [][]string) ([]contract.Node, *contract.CannotStart) {
	t.Helper()
	cryptoConfig(t, encrypt)
	cfg, err := load()
	if err != nil {
		t.Fatalf("临时配置读不通：%v", err)
	}
	return buildNodes(rows, cfg, contract.ModePasswd, false, false)
}

// 裸开关认成改密模式；带值的旧写法按多余参数拒。
func TestChangePasswordBareSwitch(t *testing.T) {
	dir := writeTempConfig(t)
	manifest := writeFile(t, dir, "nodes.csv", "10.0.0.1,22,root,pw,NewPass#1\n")

	cfg, err := load()
	if err != nil {
		t.Fatalf("临时配置读不通：%v", err)
	}
	s := scan([]string{"sshfleet", "-f", manifest, "--change-password"})
	p, _, fail := buildPlan(cfg, s)
	if fail != nil {
		t.Fatalf("裸开关不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	if p.Mode != contract.ModePasswd || p.Task.Passwd == nil {
		t.Fatalf("没认成改密模式：mode=%q task=%v", p.Mode, p.Task)
	}
	if len(p.Nodes) != 1 || p.Nodes[0].NewPassword != "NewPass#1" {
		t.Fatalf("第 5 列没进节点新密码：%+v", p.Nodes)
	}

	// 旧写法 `--change-password "新密码"` 不再合法：新密码那一段被当成多余参数。
	s = scan([]string{"sshfleet", "-f", manifest, "--change-password", "NewPass#1"})
	p, _, fail = buildPlan(cfg, s)
	if fail != nil {
		t.Fatalf("多余参数应交给闸门拒，不该在这里起不来：%s", message.CannotStartBody(*fail).Text())
	}
	found := false
	for _, pr := range p.Problems {
		if pr.Kind == contract.ProblemExtraArgs {
			found = true
		}
	}
	if !found {
		t.Fatalf("旧写法没被记成多余参数：%+v", p.Problems)
	}

	// 等号写法同样不合法，不能静默丢掉后面的值。
	s = scan([]string{"sshfleet", "-f", manifest, "--change-password=NewPass#1"})
	p, _, fail = buildPlan(cfg, s)
	if fail != nil {
		t.Fatalf("等号旧写法应交给闸门拒，不该在这里起不来：%s", message.CannotStartBody(*fail).Text())
	}
	found = false
	for _, pr := range p.Problems {
		if pr.Kind == contract.ProblemExtraArgs {
			found = true
		}
	}
	if !found {
		t.Fatalf("等号旧写法没被拒：%+v", p.Problems)
	}
}

// 第 5 列明文与密文路径（绝对/相对凭据目录）都解成各台新密码。
func TestPasswdManifestColumnPlainAndEncrypted(t *testing.T) {
	abs, err := filepath.Abs(testCipher)
	if err != nil {
		t.Fatalf("算绝对路径失败：%v", err)
	}
	// 明文：不裁剪、每台各自。
	nodes, fail := passwdBuild(t, false, [][]string{
		{"10.0.0.1", "22", "root", "pw", "NewPass#1"},
		{"10.0.0.2", "22", "root", "pw", "NewPass#2"},
	})
	if fail != nil {
		t.Fatalf("不该报错：%s", message.CannotStartBody(*fail).Text())
	}
	if nodes[0].NewPassword != "NewPass#1" || nodes[1].NewPassword != "NewPass#2" {
		t.Fatalf("逐台新密码不对：%q / %q", nodes[0].NewPassword, nodes[1].NewPassword)
	}

	// 加密：绝对路径与相对路径都解出同一份明文（样本的明文是 Sshfleet#2026）。
	dir := cryptoConfig(t, true)
	if err := os.Link(abs, filepath.Join(dir, "pw.enc")); err != nil {
		// 跨盘不能硬链时退回复制。
		data, rerr := os.ReadFile(abs)
		if rerr != nil {
			t.Fatalf("读密文样本失败：%v", rerr)
		}
		if werr := os.WriteFile(filepath.Join(dir, "pw.enc"), data, 0o600); werr != nil {
			t.Fatalf("复制密文样本失败：%v", werr)
		}
	}
	t.Setenv("SSHFLEET_KEY", testMasterKey)
	cfg, err := load()
	if err != nil {
		t.Fatalf("临时配置读不通：%v", err)
	}
	nodes, fail = buildNodes([][]string{
		{"10.0.0.1", "22", "root", abs, abs},
		{"10.0.0.2", "22", "root", abs, "pw.enc"},
	}, cfg, contract.ModePasswd, false, false)
	if fail != nil {
		t.Fatalf("密文路径不该报错：%s", message.CannotStartBody(*fail).Text())
	}
	for i, n := range nodes {
		if n.NewPassword != testPlain {
			t.Fatalf("第 %d 台解出来不对：%q", i+1, n.NewPassword)
		}
	}
}

// 改密第 5 列预检的报错行号是文件物理行号（注释与表头之后仍对得上文件）。
func TestPasswdPrecheckUsesFileLineNumbers(t *testing.T) {
	dir := writeTempConfig(t)
	manifest := writeFile(t, dir, "nodes.csv", "# 改密清单\nip,port,user,password,newpassword\n10.0.0.1,22,root,pw,\n")
	cfg, err := load()
	if err != nil {
		t.Fatalf("临时配置读不通：%v", err)
	}
	m, fail := readManifest(manifest)
	if fail != nil {
		t.Fatalf("读清单失败：%s", message.CannotStartBody(*fail).Text())
	}
	_, fail = buildNodesAt(m.rows, m.lines, cfg, contract.ModePasswd, false, false)
	if fail == nil {
		t.Fatal("第 5 列缺值应当起不来")
	}
	if say := message.CannotStartBody(*fail).Text(); !strings.Contains(say, "行 3 (IP: 10.0.0.1)") {
		t.Fatalf("预检行号该是文件第 3 行：%s", say)
	}
}

// 缺值、文件不存在、密文解不开、形态两条各自按行报出；两行同时坏时两行都在同一屏。
func TestPasswdManifestColumnPrecheck(t *testing.T) {
	cfg := &settings{account: account{Port: 22, User: "root", Password: "pw"}}

	// 明文下：缺新密码、换行、首尾空白、全空白一次收全。
	_, fail := buildNodes([][]string{
		{"10.0.0.1", "22", "root", "pw", ""},
		{"10.0.0.2", "22", "root", "pw", "abc\ndef"},
		{"10.0.0.3", "22", "root", "pw", " abc"},
		{"10.0.0.4", "22", "root", "pw", "   "},
	}, cfg, contract.ModePasswd, false, false)
	if fail == nil {
		t.Fatal("四行坏新密码应当起不来")
	}
	say := message.CannotStartBody(*fail).Text()
	for _, want := range []string{
		"行 1 (IP: 10.0.0.1): 新密码为空：清单第 5 列没写",
		"行 2 (IP: 10.0.0.2): 清单第 5 列的新密码里有换行符或回车",
		"行 3 (IP: 10.0.0.3): 清单第 5 列的新密码开头或结尾有空白",
		"行 4 (IP: 10.0.0.4): 新密码为空：清单第 5 列没写",
	} {
		if !strings.Contains(say, want) {
			t.Fatalf("少了这一段：%q\n实际：%s", want, say)
		}
	}
	if strings.Contains(say, "--change-password 的值") {
		t.Fatalf("文案不该再写「--change-password 的值」：%s", say)
	}

	// 加密下：文件不存在与解不开按行带出；缺主密钥归解不开一类。
	abs, err := filepath.Abs(testCipher)
	if err != nil {
		t.Fatalf("算绝对路径失败：%v", err)
	}
	cryptoConfig(t, true)
	cfg, err = load()
	if err != nil {
		t.Fatalf("临时配置读不通：%v", err)
	}
	t.Setenv("SSHFLEET_KEY", "")
	_, fail = buildNodes([][]string{
		{"10.0.0.1", "22", "root", abs, filepath.Join(t.TempDir(), "no-such-newpw.enc")},
		{"10.0.0.2", "22", "root", abs, abs},
	}, cfg, contract.ModePasswd, false, false)
	if fail == nil {
		t.Fatal("密文路径坏应当起不来")
	}
	say = message.CannotStartBody(*fail).Text()
	for _, want := range []string{
		"行 1 (IP: 10.0.0.1): 第 5 列新密码文件不存在",
		"行 2 (IP: 10.0.0.2): 第 5 列新密码文件不是有效的密文",
	} {
		if !strings.Contains(say, want) {
			t.Fatalf("少了这一段：%q\n实际：%s", want, say)
		}
	}
}
