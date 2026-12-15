package message

import (
	"testing"

	"sshfleet2/internal/contract"
)

// 执行身份：要了 root 就是 root（--no-shell 不削 sudo），其余都算登录用户；
// 加了 --su 是第三态，账号取自清单那一列。
// 确认屏那一行与执行期日志那两处共用这一条，所以只在被测包测一次。

func TestIdentityLabel(t *testing.T) {
	for _, c := range []struct {
		sudo, noShell bool
		want          string
	}{
		{true, false, "root"},
		{true, true, "root"},   // --no-shell 不剥 sudo
		{false, false, "登录用户"}, // 没要 root
		{false, true, "登录用户"},
	} {
		plan := &contract.Plan{Run: contract.RunParams{Sudo: c.sudo, NoShell: c.noShell}}
		if got := IdentityLabel(plan); got != c.want {
			t.Errorf("sudo=%v noShell=%v：得到 %q，想要 %q", c.sudo, c.noShell, got, c.want)
		}
	}
}

// su 那一态：全场一个账号就写它；不止一个时写「多账号」，不拿第一台冒充全场。
func TestIdentityLabelSu(t *testing.T) {
	cases := []struct {
		name  string
		nodes []contract.Node
		want  string
	}{
		{"一个账号", []contract.Node{{SuUser: "ops"}, {SuUser: "ops"}}, "su:ops"},
		{"两个账号", []contract.Node{{SuUser: "ops"}, {SuUser: "dba"}}, "su:多账号"},
		{"没有节点", nil, "su:（未取到账号）"},
	}
	for _, c := range cases {
		plan := &contract.Plan{Run: contract.RunParams{Su: true}, Nodes: c.nodes}
		if got := IdentityLabel(plan); got != c.want {
			t.Errorf("%s：得到 %q，想要 %q", c.name, got, c.want)
		}
	}
}

// 命令与脚本模式不加 --su 时不出「执行身份」行；加了才出，写的是 su:账号。
func TestConfirmIdentityRowOnlyWithSu(t *testing.T) {
	base := &contract.Plan{
		Mode:  contract.ModeCommand,
		Task:  contract.Task{Command: &contract.CommandTask{Text: "id"}},
		Run:   contract.RunParams{Interpreter: "bash", Downlink: "sh -c id", Stdin: "id"},
		Nodes: []contract.Node{{SuUser: "ops"}},
	}

	rows := confirmRows(base, "nodes.csv", "", false)
	if _, ok := rowValue(rows, "执行身份"); ok {
		t.Fatalf("没加 --su 不该出这一行：%v", rows)
	}

	base.Run.Su = true
	rows = confirmRows(base, "nodes.csv", "", false)
	got, ok := rowValue(rows, "执行身份")
	if !ok || got != "su:ops" {
		t.Fatalf("加了 --su 要出「执行身份 / su:ops」：%v", rows)
	}
}

// rowValue 在确认屏那张表里取一行的值。
func rowValue(rows [][2]string, label string) (string, bool) {
	for _, r := range rows {
		if r[0] == label {
			return r[1], true
		}
	}
	return "", false
}
