package parse

import (
	"strings"
	"testing"

	"sshfleet2/internal/contract"
)

// TestDownCommandNoShellFixedForms `--no-shell` 的命令形态：不带 sudo 原文直下，带 sudo 固定套
// `sudo /bin/sh -c '<原文>'`（/bin/sh 绝对路径、原文单引号转义，不按命令是否复合分情况）。
func TestDownCommandNoShellFixedForms(t *testing.T) {
	cases := []struct {
		name string
		text string
		sudo bool
		want string
	}{
		{
			name: "不带 sudo：原文直下",
			text: "echo a; echo b | cat",
			sudo: false,
			want: "echo a; echo b | cat",
		},
		{
			name: "带 sudo：简单命令也套 /bin/sh -c",
			text: "id",
			sudo: true,
			want: `sudo /bin/sh -c 'id'`,
		},
		{
			name: "带 sudo：原文里的单引号按 SingleQuoted 转义",
			text: "echo 'x' && id | cat",
			sudo: true,
			want: `sudo /bin/sh -c 'echo '\''x'\'' && id | cat'`,
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			plan := &contract.Plan{
				Mode: contract.ModeCommand,
				Task: contract.Task{Command: &contract.CommandTask{Text: c.text}},
				Run: contract.RunParams{
					Interpreter: "bash", Env: factoryEnv, English: true,
					Sudo: c.sudo, NoShell: true,
				},
			}
			got, stdin := sealedDownlink(plan)
			if got != c.want {
				t.Fatalf("下发行不对\n期望：%s\n实际：%s", c.want, got)
			}
			if stdin != "" {
				t.Fatalf("原文进了命令行，stdin 不该有正文：%q", stdin)
			}
		})
	}
}

// TestScriptNoShellRunsByPath `-s --no-shell`：只剥环境段、locale 段与配置解释器；落盘后补
// chmod 700，再按路径直执 `"$f"`，外层 sh -c 只为落文件与收尾留着。
func TestScriptNoShellRunsByPath(t *testing.T) {
	plan := &contract.Plan{
		Mode: contract.ModeScript,
		Task: contract.Task{Script: &contract.ScriptTask{Path: "/tmp/deploy.sh", Body: "echo hi"}},
		Run: contract.RunParams{
			Interpreter: "bash", Env: factoryEnv, English: true, NoShell: true,
		},
	}
	sealDownlink(plan)
	got := unescapeQuote(plan.Run.Downlink)

	if !strings.HasPrefix(got, "sh -c ") {
		t.Fatalf("落文件段与收尾段要一层 sh -c 宿主：%q", got)
	}
	for _, banned := range []string{"export ", "locale charmap", "bash"} {
		if strings.Contains(got, banned) {
			t.Fatalf("不该出现 %q：%q", banned, got)
		}
	}
	if strings.Contains(got, "echo hi") {
		t.Fatalf("脚本文本不该出现在命令行里：%q", got)
	}
	wantTail := `(umask 077; set -C; cat > "$f") || exit 1; chmod 700 "$f"; printf "\036SSHFLEET.SU.GO\036\n"; "$f"; r=$?; rm -f "$f"; exit $r`
	if !strings.Contains(got, wantTail) {
		t.Fatalf("落盘—补权限—载荷标记—按路径直执—取码清理 不对：\n%q", got)
	}
	if plan.Run.Stdin != "echo hi" {
		t.Fatalf("脚本体应走 stdin：%q", plan.Run.Stdin)
	}
	if !plan.RunFacts.WaitPayloadMarker {
		t.Fatal("`-s --no-shell` 有落盘动作，事实要等载荷标记")
	}
}

// TestScriptNoShellSudoUsesIdentityShell 带 `--sudo` 的 `-s --no-shell`：经 `"$1"` 把未 export
// 的 `$f` 传进 root 的 /bin/sh，内层 exec 仍按 shebang 走。
func TestScriptNoShellSudoUsesIdentityShell(t *testing.T) {
	plan := &contract.Plan{
		Mode: contract.ModeScript,
		Task: contract.Task{Script: &contract.ScriptTask{Path: "/tmp/deploy.sh", Body: "id -u"}},
		Run: contract.RunParams{
			Interpreter: "bash", Env: factoryEnv, Sudo: true, NoShell: true,
		},
	}
	sealDownlink(plan)
	got := unescapeQuote(plan.Run.Downlink)

	wantTail := `chmod 700 "$f"; printf "\036SSHFLEET.SU.GO\036\n"; sudo /bin/sh -c 'exec "$1"' _ "$f"; r=$?; rm -f "$f"; exit $r`
	if !strings.Contains(got, wantTail) {
		t.Fatalf("sudo 支的固定形态不对：%q", got)
	}
	if strings.Contains(got, "bash") || strings.Contains(got, "export ") {
		t.Fatalf("--no-shell 不读配置解释器、不注入环境：%q", got)
	}
	if plan.Run.Stdin != "id -u" {
		t.Fatalf("脚本体应走 stdin：%q", plan.Run.Stdin)
	}
}

// TestScriptNoShellWithSu `-s --no-shell --su`：作用域在 su -c 内，不带外层 sh -c，也不注入
// 环境与配置解释器；执行核心按路径直执。
func TestScriptNoShellWithSu(t *testing.T) {
	plan := &contract.Plan{
		Mode: contract.ModeScript,
		Task: contract.Task{Script: &contract.ScriptTask{Path: "/tmp/deploy.sh", Body: "echo hi"}},
		Run: contract.RunParams{
			Su: true, Interpreter: "bash", Env: factoryEnv, NoShell: true,
		},
		Nodes: []contract.Node{{SuUser: "ops"}},
	}
	sealDownlink(plan)
	got := unescapeQuote(plan.Nodes[0].Downlink)

	if strings.HasPrefix(got, "sh -c ") {
		t.Fatalf("su 的 -c 已是宿主，不该再套工具外壳：%q", got)
	}
	if !strings.HasPrefix(got, "su - -s /bin/sh 'ops' -c ") {
		t.Fatalf("su 包裹不对：%q", got)
	}
	for _, banned := range []string{"export ", "locale charmap", "bash"} {
		if strings.Contains(got, banned) {
			t.Fatalf("不该出现 %q：%q", banned, got)
		}
	}
	wantTail := `chmod 700 "$f"; printf "\036SSHFLEET.SU.GO\036\n"; "$f"; r=$?; rm -f "$f"; exit $r`
	if !strings.Contains(got, wantTail) {
		t.Fatalf("内层执行核心不对：%q", got)
	}
	if plan.Run.Stdin != "echo hi" {
		t.Fatalf("脚本体应走 stdin：%q", plan.Run.Stdin)
	}
	if plan.RunFacts.SuPassword != contract.SuPasswordBeforeStart || !plan.RunFacts.WaitPayloadMarker {
		t.Fatalf("事实不对：%+v", plan.RunFacts)
	}
}
