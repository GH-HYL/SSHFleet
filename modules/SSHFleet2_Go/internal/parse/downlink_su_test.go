package parse

// su 那一支的下发串：外层仍是工具那层 `sh -c`，里面是 `su - -s /bin/sh <账号> -c '<内层>'`。
//
// 期望串手写死：形态由 ADR-0073 决定 2 钉住，段序与不加 su 时一致（`[env]` → 编码片段 →
// 起跑标记 → 解释器），PATH 不进 `export`。

import (
	"encoding/base64"
	"strings"
	"testing"

	"sshfleet2/internal/contract"
)

// unescapeQuote 把下发串里那种单引号转义还原成单引号：断言按形态写，不必逐个数反斜杠。
func unescapeQuote(s string) string {
	// 两层包裹就有两层转义（`sh -c` 一层、`su -c` 一层）：剥到不再变为止。
	for strings.Contains(s, `'\''`) {
		s = strings.ReplaceAll(s, `'\''`, `'`)
	}
	return s
}

// suPlan 造一张 su 分支的纸：命令模式、解释器 bash、出厂那段 `[env]`。
func suPlan(suUser, text string) *contract.Plan {
	p := &contract.Plan{
		Mode: contract.ModeCommand,
		Task: contract.Task{Command: &contract.CommandTask{Text: text}},
		Run: contract.RunParams{
			Su:          true,
			Interpreter: "bash",
			Env:         factoryEnv,
		},
		Nodes: []contract.Node{{IP: "10.0.0.1", SuUser: suUser}},
	}
	return p
}

// TestSuDownlinkShape 命令模式：账号被单引号包住、PATH 不导出、标记紧贴 bash。
func TestSuDownlinkShape(t *testing.T) {
	p := suPlan("ops", "id")
	sealDownlink(p)

	got := unescapeQuote(p.Nodes[0].Downlink)
	if !strings.HasPrefix(got, "sh -c ") {
		t.Fatalf("外层仍是工具那层 sh -c：%q", got)
	}
	if !strings.Contains(got, `su - -s /bin/sh 'ops' -c `) {
		t.Fatalf("su 的包裹不对：%q", got)
	}
	if strings.Contains(got, "PATH=") {
		t.Fatalf("PATH 归目标账号，不该出现在 export 里：%q", got)
	}
	if !strings.Contains(got, `TERM="dumb"`) {
		t.Fatalf("TERM 该照旧导出：%q", got)
	}
	if !strings.Contains(got, `printf "\036SSHFLEET.SU.OK\036\n"; printf "\036SSHFLEET.SU.GO\036\n"; bash`) {
		t.Fatalf("命令模式两枚标记该相邻打出：%q", got)
	}
	if p.Run.Stdin != "id" {
		t.Fatalf("命令正文该走 stdin：%q", p.Run.Stdin)
	}
}

// TestSuDownlinkScriptLandsInFile 脚本模式：起跑标记在落文件之前，解释器读那个文件。
func TestSuDownlinkScriptLandsInFile(t *testing.T) {
	p := &contract.Plan{
		Mode: contract.ModeScript,
		Task: contract.Task{Script: &contract.ScriptTask{Path: "/tmp/deploy.sh", Body: "echo hi"}},
		Run:  contract.RunParams{Su: true, Interpreter: "bash", Env: factoryEnv},
		Nodes: []contract.Node{
			{SuUser: "ops"},
		},
	}
	sealDownlink(p)

	got := unescapeQuote(p.Nodes[0].Downlink)
	if !strings.Contains(got, `f="$d"/'deploy.sh'`) {
		t.Fatalf("脚本名没落进文件路径：%q", got)
	}
	if !strings.Contains(got, `printf "\036SSHFLEET.SU.GO\036\n"; bash "$f"`) {
		t.Fatalf("载荷标记该在解释器之前：%q", got)
	}
	// 起跑标记排在落文件之前，否则 cat 等正文、正文等标记，互锁到超时（ADR-0075 决定 3）。
	if strings.Index(got, "SSHFLEET.SU.OK") > strings.Index(got, `f="$d"`) {
		t.Fatalf("起跑标记必须在落文件之前：%q", got)
	}
	if strings.Contains(got, "/dev/stdin") {
		t.Fatalf("不该再有 source /dev/stdin：%q", got)
	}
	if p.Run.Stdin != "echo hi" {
		t.Fatalf("脚本体该走 stdin：%q", p.Run.Stdin)
	}
}

// TestSuDownlinkNoShell  --no-shell 加 --su：不塞环境与编码片段，正文进命令行，标记照加，
// 工具那层 `sh -c` 剥掉。
func TestSuDownlinkNoShell(t *testing.T) {
	p := &contract.Plan{
		Mode: contract.ModeCommand,
		Task: contract.Task{Command: &contract.CommandTask{Text: "id"}},
		Run:  contract.RunParams{Su: true, NoShell: true, Interpreter: "bash", Env: factoryEnv},
		Nodes: []contract.Node{
			{SuUser: "ops"},
		},
	}
	sealDownlink(p)

	got := unescapeQuote(p.Nodes[0].Downlink)
	if strings.HasPrefix(got, "sh -c ") {
		t.Fatalf("--no-shell 剥的就是工具那层壳，它还套着：%q", got)
	}
	if !strings.HasPrefix(got, "su - -s /bin/sh ") {
		t.Fatalf("su 的包裹要照留，串首该是 su 调用：%q", got)
	}
	if strings.Contains(got, "export ") || strings.Contains(got, "locale charmap") {
		t.Fatalf("--no-shell 不塞环境与编码片段：%q", got)
	}
	if !strings.Contains(got, `printf "\036SSHFLEET.SU.OK\036\n"; printf "\036SSHFLEET.SU.GO\036\n"; id`) {
		t.Fatalf("标记照加、正文在命令行上：%q", got)
	}
	if p.Run.Stdin != "" {
		t.Fatalf("这一支 stdin 只有口令，不该有正文：%q", p.Run.Stdin)
	}
}

// TestSuDownlinkAnswerEncodesScript `--su` 配 `-a`：正文编成 base64 走命令行、落脚本原名那个
// 文件，stdin 整条留给口令与代填（ADR-0075 决定 9）。
func TestSuDownlinkAnswerEncodesScript(t *testing.T) {
	p := &contract.Plan{
		Mode: contract.ModeScript,
		Task: contract.Task{Script: &contract.ScriptTask{Path: "/tmp/deploy.sh", Body: "echo hi"}},
		Run:  contract.RunParams{Su: true, Interpreter: "bash", Env: factoryEnv, Answer: "y,继续"},
		Nodes: []contract.Node{
			{SuUser: "ops"},
		},
	}
	sealDownlink(p)

	got := unescapeQuote(p.Nodes[0].Downlink)
	encoded := base64.StdEncoding.EncodeToString([]byte("echo hi"))
	if !strings.Contains(got, `printf %s `+encoded+` | base64 -d > "$f") || exit 1;`) {
		t.Fatalf("正文没按 base64 落到文件：%q", got)
	}
	if strings.Contains(got, "echo hi") {
		t.Fatalf("脚本文本不该出现在命令行里：%q", got)
	}
	if !strings.Contains(got, `f="$d"/'deploy.sh'`) {
		t.Fatalf("落点该是脚本原名：%q", got)
	}
	if !strings.Contains(got, `su - -s /bin/sh 'ops' -c `) {
		t.Fatalf("su 的包裹不对：%q", got)
	}
	if p.Run.Stdin != "" {
		t.Fatalf("给了 -a 时 stdin 只有口令与代填，不该有正文：%q", p.Run.Stdin)
	}
	if strings.Index(got, "SSHFLEET.SU.OK") > strings.Index(got, `f="$d"`) {
		t.Fatalf("起跑标记必须在落文件之前：%q", got)
	}
	if !strings.Contains(got, `printf "\036SSHFLEET.SU.GO\036\n"; bash "$f"`) {
		t.Fatalf("载荷标记该在解释器之前：%q", got)
	}
}

// TestSuDownlinkAnswerCommandUsesFixedName 命令模式没有脚本名：落点用固定名，解释器读它。
func TestSuDownlinkAnswerCommandUsesFixedName(t *testing.T) {
	p := suPlan("ops", "install.sh")
	p.Run.Answer = "y,是否继续"
	sealDownlink(p)

	got := unescapeQuote(p.Nodes[0].Downlink)
	if !strings.Contains(got, fixedScriptName) {
		t.Fatalf("命令模式该用固定名落盘：%q", got)
	}
	if !strings.Contains(got, `bash "$f"; r=$?; rm -f "$f"; exit $r`) {
		t.Fatalf("解释器该读那个文件：%q", got)
	}
	if p.Run.Stdin != "" {
		t.Fatalf("给了 -a 时 stdin 不该有正文：%q", p.Run.Stdin)
	}
}

// TestSuDownlinkPerNode 账号逐台不同：每台一条串；全场一致时纸上那一格也填得出来。
func TestSuDownlinkPerNode(t *testing.T) {
	p := suPlan("ops", "id")
	p.Nodes = []contract.Node{{SuUser: "ops"}, {SuUser: "dba"}}
	sealDownlink(p)

	if p.Nodes[0].Downlink == p.Nodes[1].Downlink {
		t.Fatal("两台账号不同，串不该一样")
	}
	if !strings.Contains(unescapeQuote(p.Nodes[1].Downlink), `'dba'`) {
		t.Fatalf("第二台没按自己的账号拼：%q", p.Nodes[1].Downlink)
	}
	if p.Run.Downlink != "" {
		t.Fatalf("账号不一致时纸上那一格该留空：%q", p.Run.Downlink)
	}

	// 全场一致：那一格填得上，日志与本机排查都有一条串可看。
	p2 := suPlan("ops", "id")
	p2.Nodes = []contract.Node{{SuUser: "ops"}, {SuUser: "ops"}}
	sealDownlink(p2)
	if p2.Run.Downlink != p2.Nodes[0].Downlink {
		t.Fatalf("一致时纸上那一格该等于各台那条：%q", p2.Run.Downlink)
	}
}
