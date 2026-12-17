package gate

import (
	"strings"
	"testing"

	"sshfleet/internal/contract"
)

// scriptPaper 造一张脚本模式的纸：事实由调用点给，闸门只照它判。
func scriptPaper(facts contract.ScriptFacts) *contract.Plan {
	return withShape(&contract.Plan{
		Mode:      contract.ModeScript,
		Task:      contract.Task{Script: &contract.ScriptTask{Path: "a.sh", Body: "echo ok", Facts: facts}},
		Run:       contract.RunParams{Yes: true},
		Resources: contract.Resources{Manifest: "ok.csv"},
	})
}

// 脚本体三条：空、超上限、最外层 return，命中就在开跑前拒。
func TestScriptRefusesBadBody(t *testing.T) {
	const atLimit = 10 * 1024 * 1024

	cases := []struct {
		name  string
		facts contract.ScriptFacts
		want  []string
	}{
		{"只有注释", contract.ScriptFacts{Empty: true, Bytes: 12, LimitBytes: 10 << 20}, []string{"没有一条命令"}},
		{"超上限", contract.ScriptFacts{Bytes: 11*1024*1024 + 1, LimitBytes: 10 << 20}, []string{"11534337 字节", "上限 10485760 字节（10.0 MB）", "[script] max_bytes"}},
		{"最外层 return", contract.ScriptFacts{Bytes: 20, LimitBytes: 10 << 20, TopReturn: true}, []string{"最外层写了 return", "-c"}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			r, _ := Run(scriptPaper(c.facts), false)
			if r == nil {
				t.Fatal("应当被拒")
			}
			text := r.Say().Text()
			for _, w := range c.want {
				if !strings.Contains(text, w) {
					t.Fatalf("这一屏该出现 %q：%s", w, text)
				}
			}
		})
	}

	// 正好等于上限不算超：判据是「大于」。
	if r, _ := Run(scriptPaper(contract.ScriptFacts{Bytes: atLimit, LimitBytes: 10 << 20}), false); r != nil {
		t.Fatalf("正好等于上限不该被拦：%s", r.Say().Text())
	}
}

// 函数里的 return（事实为假）与正常脚本不该被这三条拦。
func TestScriptPassesGoodBody(t *testing.T) {
	for _, facts := range []contract.ScriptFacts{
		{Bytes: 30, LimitBytes: 10 << 20},
		{Bytes: 100, LimitBytes: 10 << 20},
	} {
		if r, _ := Run(scriptPaper(facts), false); r != nil {
			t.Fatalf("正常的脚本不该被这三条拦：%s", r.Say().Text())
		}
	}
}

// 别的模式没有这份事实：命令、上传照样放行，不会被零值当成「空脚本」。
func TestScriptFactsIgnoredInOtherModes(t *testing.T) {
	p := &contract.Plan{
		Mode:      contract.ModeCommand,
		Task:      contract.Task{Command: &contract.CommandTask{Text: "uptime"}},
		Run:       contract.RunParams{Yes: true},
		Resources: contract.Resources{Manifest: "ok.csv"},
	}
	if r, _ := Run(p, false); r != nil {
		t.Fatalf("命令模式不该撞上脚本那三条：%s", r.Say().Text())
	}
}
