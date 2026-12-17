package parse

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"sshfleet/internal/message"
)

// 最外层 return 那张判定表（ADR-0075 决定 7）：位置对了才算，函数体里、参数位置、引号与
// 注释里都不算——误拦会把正常脚本挡在开跑前。
func TestTopLevelReturn(t *testing.T) {
	cases := []struct {
		name string
		body string
		want bool
	}{
		{"顶层一行", "return 1", true},
		{"行首带缩进", "  return 0", true},
		{"分号之后", "echo a; return 1", true},
		{"&& 之后", "test -f x && return 1", true},
		{"then 之后", "if [ -f x ]; then return 1; fi", true},
		{"else 之后", "if [ -f x ]; then :; else return 1; fi", true},
		{"do 之后", "for i in 1 2; do return 0; done", true},
		{"子 shell 里", "( return 1 )", true},
		{"函数体里", "f() { return 1; }; f", false},
		{"函数体里带 then", "if true; then f() { return 1; }; fi", false},
		{"参数位置", "grep return /etc/passwd", false},
		{"echo 里", "echo return 1", false},
		{"注释里", "# return 1\necho ok", false},
		{"单引号里", "echo 'return 1'", false},
		{"双引号里", "echo \"return 1\"", false},
		{"词的一部分", "my_return=1", false},
		{"没有 return", "echo ok", false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			if got := topLevelReturn(c.body); got != c.want {
				t.Fatalf("topLevelReturn(%q) = %v，应为 %v", c.body, got, c.want)
			}
		})
	}
}

// 「没有一条命令」的两档口径：都只判空白；shell 家族再忽略空行与注释行。
func TestScriptEmpty(t *testing.T) {
	cases := []struct {
		name  string
		body  string
		shell bool
		want  bool
	}{
		{"全空白", "  \n\t\n", true, true},
		{"只有注释", "# 说明\n# 另一行说明", true, true},
		{"注释带缩进", "   # 说明\n", true, true},
		{"有命令", "# 说明\necho ok", true, false},
		{"非 shell 只判空白", "  \n", false, true},
		{"非 shell 不认 #", "# 说明", false, false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			if got := scriptEmpty(c.body, c.shell); got != c.want {
				t.Fatalf("scriptEmpty(%q, shell=%v) = %v，应为 %v", c.body, c.shell, got, c.want)
			}
		})
	}
}

// 纸上那三格事实：一次量齐，非 shell 家族不判 return，注释只对 shell 家族算「空」。
func TestScriptFacts(t *testing.T) {
	f := scriptFacts("return 1", "bash", 10<<20)
	if !f.TopReturn || f.Empty || f.Bytes != len("return 1") || f.LimitBytes != 10<<20 {
		t.Fatalf("shell 家族这一份量错了：%+v", f)
	}
	if f := scriptFacts("return 1", "python3", 10<<20); f.TopReturn {
		t.Fatalf("python 不该判最外层 return：%+v", f)
	}
	if f := scriptFacts("# 说明", "bash", 10<<20); !f.Empty {
		t.Fatalf("只有注释的 shell 脚本应当是空的：%+v", f)
	}
	if f := scriptFacts("# 说明", "python3", 10<<20); f.Empty {
		t.Fatalf("python 的 # 是注释，工具不替它认：%+v", f)
	}
}

// 事实随正文落在纸上，闸门才判得动：只有注释的脚本，纸上那格 Empty 为真、上限取自配置。
func TestScriptFactsOnPaper(t *testing.T) {
	dir := writeTempConfig(t)
	manifest := writeFile(t, dir, "ok.csv", "10.0.0.1,22,root,pw\n")
	script := writeFile(t, dir, "empty.sh", "# 说明\n\n# 另一行说明\n")

	cfg, err := load()
	if err != nil {
		t.Fatalf("临时配置读不通：%v", err)
	}
	p, _, fail := buildPlan(cfg, scan([]string{"sshfleet", "-f", manifest, "-s", script}))
	if fail != nil {
		t.Fatalf("不该走到「起不来」：%v", message.CannotStartBody(*fail).Text())
	}
	facts := p.Task.Script.Facts
	if !facts.Empty {
		t.Fatalf("只有注释的脚本应当是空的：%+v", facts)
	}
	if facts.LimitBytes != 10<<20 {
		t.Fatalf("上限该取自配置 [script] max_bytes（10485760），实际 %d", facts.LimitBytes)
	}
	if facts.Bytes != len(p.Task.Script.Body) {
		t.Fatalf("字节数该是正文那一份的：facts %d，正文 %d", facts.Bytes, len(p.Task.Script.Body))
	}
}

// 配置里删掉 [script]：启动就报缺这一项，与其余必填项同形——没有「取默认」这条路。
func TestScriptLimitIsRequired(t *testing.T) {
	dir := writeTempConfig(t)
	path := filepath.Join(dir, configPath)
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("读临时配置失败：%v", err)
	}
	trimmed := strings.Replace(string(data), "[script]\nmax_bytes = 10485760\n", "", 1)
	if trimmed == string(data) {
		t.Fatal("临时配置里没找到 [script] 段，这一条测不到缺项")
	}
	if err := os.WriteFile(path, []byte(trimmed), 0o644); err != nil {
		t.Fatalf("写回临时配置失败：%v", err)
	}

	_, err = load()
	if err == nil {
		t.Fatal("少了 script.max_bytes 应当起不来")
	}
	if !strings.Contains(err.Error(), "script.max_bytes") {
		t.Fatalf("报的该是缺这一项：%v", err)
	}
}
