package parse

import (
	"testing"

	"sshfleet2/internal/contract"
)

// TestRunFactsFollowShape 每个形状合成出来的事实：六格与纸上的两格成品同一次产出。
func TestRunFactsFollowShape(t *testing.T) {
	base := contract.RunParams{Interpreter: "bash"}
	with := func(f func(*contract.RunParams)) contract.RunParams {
		r := base
		f(&r)
		return r
	}

	cases := []struct {
		name string
		plan *contract.Plan
		want contract.RunFacts
	}{
		{
			name: "普通命令：不落盘、无标记、不送口令",
			plan: &contract.Plan{
				Mode: contract.ModeCommand,
				Task: contract.Task{Command: &contract.CommandTask{Text: "id"}},
				Run:  base,
			},
			want: contract.RunFacts{Stdin: "id", SuPassword: contract.SuPasswordNotSent},
		},
		{
			name: "脚本：落盘，等载荷标记",
			plan: &contract.Plan{
				Mode: contract.ModeScript,
				Task: contract.Task{Script: &contract.ScriptTask{Path: "/tmp/a.sh", Body: "echo hi"}},
				Run:  base,
			},
			want: contract.RunFacts{Stdin: "echo hi", SuPassword: contract.SuPasswordNotSent, WaitPayloadMarker: true},
		},
		{
			name: "脚本带代填：要终端、要驱动代填、等载荷标记",
			plan: &contract.Plan{
				Mode: contract.ModeScript,
				Task: contract.Task{Script: &contract.ScriptTask{Path: "/tmp/a.sh", Body: "echo hi"}},
				Run:  with(func(r *contract.RunParams) { r.Answer = "y,继续" }),
			},
			want: contract.RunFacts{
				NeedsPTY: true, DrivesAnswers: true,
				SuPassword: contract.SuPasswordNotSent, WaitPayloadMarker: true,
			},
		},
		{
			name: "命令带代填：正文进命令行落文件，stdin 无正文",
			plan: &contract.Plan{
				Mode: contract.ModeCommand,
				Task: contract.Task{Command: &contract.CommandTask{Text: "install.sh"}},
				Run:  with(func(r *contract.RunParams) { r.Answer = "y,继续" }),
			},
			want: contract.RunFacts{
				NeedsPTY: true, DrivesAnswers: true,
				SuPassword: contract.SuPasswordNotSent, WaitPayloadMarker: true,
			},
		},
		{
			name: "su 命令：开跑前先写口令，等起跑标记与载荷标记",
			plan: &contract.Plan{
				Mode:  contract.ModeCommand,
				Task:  contract.Task{Command: &contract.CommandTask{Text: "id"}},
				Run:   with(func(r *contract.RunParams) { r.Su = true }),
				Nodes: []contract.Node{{SuUser: "ops"}},
			},
			want: contract.RunFacts{
				Stdin: "id", SuPassword: contract.SuPasswordBeforeStart,
				WaitIdentityMarker: true, WaitPayloadMarker: true,
			},
		},
		{
			name: "su 脚本：落盘，口令开跑前先写",
			plan: &contract.Plan{
				Mode:  contract.ModeScript,
				Task:  contract.Task{Script: &contract.ScriptTask{Path: "/tmp/a.sh", Body: "echo hi"}},
				Run:   with(func(r *contract.RunParams) { r.Su = true }),
				Nodes: []contract.Node{{SuUser: "ops"}},
			},
			want: contract.RunFacts{
				Stdin: "echo hi", SuPassword: contract.SuPasswordBeforeStart,
				WaitIdentityMarker: true, WaitPayloadMarker: true,
			},
		},
		{
			name: "su 带代填：要终端、要驱动代填、口令见首输出再写",
			plan: &contract.Plan{
				Mode:  contract.ModeCommand,
				Task:  contract.Task{Command: &contract.CommandTask{Text: "passwd"}},
				Run:   with(func(r *contract.RunParams) { r.Su = true; r.Answer = "y,继续" }),
				Nodes: []contract.Node{{SuUser: "ops"}},
			},
			want: contract.RunFacts{
				NeedsPTY: true, DrivesAnswers: true,
				SuPassword:         contract.SuPasswordOnFirstOutput,
				WaitIdentityMarker: true, WaitPayloadMarker: true,
			},
		},
		{
			name: "no-shell 命令：原文直下，不落盘不送口令",
			plan: &contract.Plan{
				Mode: contract.ModeCommand,
				Task: contract.Task{Command: &contract.CommandTask{Text: "echo a; echo b"}},
				Run:  with(func(r *contract.RunParams) { r.NoShell = true }),
			},
			want: contract.RunFacts{SuPassword: contract.SuPasswordNotSent},
		},
	}

	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			sealDownlink(c.plan)
			got := c.plan.RunFacts
			if got.Downlink != c.plan.Run.Downlink || got.Stdin != c.plan.Run.Stdin {
				t.Fatalf("事实里的成品与纸上的两格不一致：facts=(%q,%q) run=(%q,%q)",
					got.Downlink, got.Stdin, c.plan.Run.Downlink, c.plan.Run.Stdin)
			}
			want := c.want
			want.Downlink = c.plan.Run.Downlink
			if got != want {
				t.Fatalf("事实不对\n期望：%+v\n实际：%+v", want, got)
			}
		})
	}
}

// TestSuFactsStayAlignedWithPerNodeDownlink 账号不一致时纸上的下发行留空，事实也留着空；
// 一致时两处同值。
func TestSuFactsStayAlignedWithPerNodeDownlink(t *testing.T) {
	p := suPlan("ops", "id")
	p.Nodes = []contract.Node{{SuUser: "ops"}, {SuUser: "dba"}}
	sealDownlink(p)
	if p.RunFacts.Downlink != "" || p.Run.Downlink != "" {
		t.Fatalf("账号不一致时两处都该留空：facts=%q run=%q", p.RunFacts.Downlink, p.Run.Downlink)
	}

	p2 := suPlan("ops", "id")
	p2.Nodes = []contract.Node{{SuUser: "ops"}, {SuUser: "ops"}}
	sealDownlink(p2)
	if p2.RunFacts.Downlink != p2.Run.Downlink || p2.RunFacts.Downlink != p2.Nodes[0].Downlink {
		t.Fatalf("账号一致时事实、纸上、逐台三处该同值：%q %q %q",
			p2.RunFacts.Downlink, p2.Run.Downlink, p2.Nodes[0].Downlink)
	}
}
