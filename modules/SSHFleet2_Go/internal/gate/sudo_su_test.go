package gate

import (
	"strings"
	"testing"

	"sshfleet2/internal/contract"
)

// 配置 execution.sudo = true 撞上命令行 --su：--yes 自动按默认 y 继续并留痕，
// 留痕与提示不得出现与 su 不符的「登录用户」「不含 sudo」。
func TestSuWithConfigSudoUnderYesContinues(t *testing.T) {
	plan := planOf(contract.ModeCommand, func(p *contract.Plan) {
		p.Task.Command = &contract.CommandTask{Text: "id"}
		p.Run.Su = true
		p.Run.Sudo = true
		p.Nodes = []contract.Node{{IP: "192.0.2.1", SuUser: "ops"}}
	})
	r, note := Run(plan, false)
	if r != nil {
		t.Fatalf("不该拒：%s", r.Say().Text())
	}
	text := note.Text()
	if !strings.Contains(text, "su 会让配置 execution.sudo 的 sudo 失效") {
		t.Fatalf("没留「su 让 sudo 失效」的痕：%q", text)
	}
	if strings.Contains(text, "登录用户") || strings.Contains(text, "不含 sudo") {
		t.Fatalf("措辞不能写登录用户/不含 sudo：%q", text)
	}
}

// 配置 execution.sudo = false 时给 --su 不弹这道门，照常跳过确认。
func TestSuWithoutConfigSudoSkipsGate(t *testing.T) {
	plan := planOf(contract.ModeCommand, func(p *contract.Plan) {
		p.Task.Command = &contract.CommandTask{Text: "id"}
		p.Run.Su = true
		p.Run.Sudo = false
		p.Nodes = []contract.Node{{IP: "192.0.2.1", SuUser: "ops"}}
	})
	r, note := Run(plan, false)
	if r != nil {
		t.Fatalf("不该拒：%s", r.Say().Text())
	}
	if strings.Contains(note.Text(), "su 会让") {
		t.Fatalf("配置 sudo = false 不该出这道门的留痕：%q", note.Text())
	}
}
