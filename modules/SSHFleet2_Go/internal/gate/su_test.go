package gate

// su 那几个开关在闸门这一层的样子：三对互斥各指名两个开关；`--su` 撞上传、下载、改密、
// 代填各说一句自己的话。
//
// 期望值只钉问题那一句（`firstLine`），与本案既有的搭配用例同一口径。

import (
	"strings"
	"testing"

	"sshfleet2/internal/contract"
)

// TestIdentityConflictNamesThePair 三个身份开关两两互斥，报的是「哪两个」。
func TestIdentityConflictNamesThePair(t *testing.T) {
	cases := []struct {
		name string
		pair string
		want string
	}{
		{"sudo 与 no-sudo", contract.FlagPairSudo, "--sudo 与 --no-sudo 只能给一个"},
		{"sudo 与 su", contract.FlagPairSudoSu, "--su 与 --sudo 只能给一个"},
		{"no-sudo 与 su", contract.FlagPairNoSuSu, "--su 与 --no-sudo 只能给一个"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			p := planOf(contract.ModeCommand, func(p *contract.Plan) {
				p.Task.Command = &contract.CommandTask{Text: "id"}
				p.Problems = append(p.Problems, contract.Problem{
					Kind:   contract.ProblemFlagConflict,
					Option: c.pair,
				})
			})
			r, _ := Run(p, true)
			if r == nil {
				t.Fatal("两个身份开关同时给，应当被拒")
			}
			if got := firstLine(t, r.Say()); !strings.Contains(got, c.want) {
				t.Fatalf("话不对：%q", got)
			}
		})
	}
}

// TestSuWithOtherMode `--su` 只服务命令与脚本：撞上传、下载、改密、代填各一句。
func TestSuWithOtherMode(t *testing.T) {
	cases := []struct {
		name string
		edit func(*contract.Plan)
		want string
	}{
		{
			name: "上传",
			edit: func(p *contract.Plan) {
				p.Mode = contract.ModeUpload
				p.Task.Upload = &contract.UploadTask{Source: "./a"}
				p.Task.Path = "/opt/app/"
			},
			want: "--su 不能和 -u 一起用",
		},
		{
			name: "下载",
			edit: func(p *contract.Plan) {
				p.Mode = contract.ModeDownload
				p.Task.Download = &contract.DownloadTask{RemotePath: "/var/log/app"}
				p.Task.Path = "./logs"
			},
			want: "--su 不能和 -d 一起用",
		},
		{
			name: "改密",
			edit: func(p *contract.Plan) {
				p.Mode = contract.ModePasswd
				p.Task.Passwd = &contract.PasswdTask{Raw: "New#Pass1"}
			},
			want: "--su 不能和 --change-password 一起用",
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			p := planOf(contract.ModeCommand, func(p *contract.Plan) {
				p.Run.Su = true
				c.edit(p)
			})
			r, _ := Run(p, true)
			if r == nil {
				t.Fatalf("--su 撞 %s 应当被拒", c.name)
			}
			if got := firstLine(t, r.Say()); !strings.Contains(got, c.want) {
				t.Fatalf("话不对：%q", got)
			}
		})
	}
}

// TestSuAlonePasses 光给 `--su` 不拦：命令模式的搭配这一层不该为它多出判据。
func TestSuAlonePasses(t *testing.T) {
	p := planOf(contract.ModeCommand, func(p *contract.Plan) {
		p.Task.Command = &contract.CommandTask{Text: "id"}
		p.Run.Su = true
		p.Resources.Manifest = "ok.csv"
	})
	if r, _ := Run(p, true); r != nil {
		t.Fatalf("不该被拒：%s", firstLine(t, r.Say()))
	}
}

// TestSuWithAnswerPasses `--su` 配 `-a` 不再互斥（ADR-0076 决定 1）：触发词离 su 的提示语
// 够远就放行。
func TestSuWithAnswerPasses(t *testing.T) {
	p := planOf(contract.ModeCommand, func(p *contract.Plan) {
		p.Task.Command = &contract.CommandTask{Text: "install.sh"}
		p.Run.Su = true
		p.Run.Answer = "y,是否继续"
		p.Answers = []contract.Answer{{Value: "y", Triggers: []string{"是否继续"}}}
		p.Tables.SuPrompts = []string{"Password: ", "密码："}
	})
	if r, _ := Run(p, true); r != nil {
		t.Fatalf("触发词不碰 su 的提示语，不该被拒：%s", firstLine(t, r.Say()))
	}
}

// TestRefuseAnswerHitsSuPrompt `--su -a` 的触发词命中 su 的口令提示语：开跑前拒。
//
// 命中的后果不是报错，而是那条代填抢在口令前面往 su 的提示里写东西（ADR-0076 决定 4）。
func TestRefuseAnswerHitsSuPrompt(t *testing.T) {
	cases := []struct {
		name    string
		trigger string
		want    string
	}{
		{
			name:    "英文形态整条",
			trigger: "Password: ",
			want:    "选项/参数合规性检查未通过：--su 不能和这条代填一起用：触发词 \"Password: \" 会命中 su 的口令提示语 \"Password: \"",
		},
		{
			name:    "只命中一截也算",
			trigger: "assword",
			want:    "选项/参数合规性检查未通过：--su 不能和这条代填一起用：触发词 \"assword\" 会命中 su 的口令提示语 \"Password: \"",
		},
		{
			name:    "中文形态",
			trigger: "密码：",
			want:    "选项/参数合规性检查未通过：--su 不能和这条代填一起用：触发词 \"密码：\" 会命中 su 的口令提示语 \"密码：\"",
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			p := planOf(contract.ModeCommand, func(p *contract.Plan) {
				p.Task.Command = &contract.CommandTask{Text: "install.sh"}
				p.Run.Su = true
				p.Run.Answer = "y," + c.trigger
				p.Answers = []contract.Answer{{Value: "y", Triggers: []string{c.trigger}}}
				p.Tables.SuPrompts = []string{"Password: ", "密码："}
			})
			r, _ := Run(p, true)
			if r == nil {
				t.Fatal("撞上 su 的提示语，应当开跑前拒")
			}
			if got := firstLine(t, r.Say()); got != c.want {
				t.Fatalf("话不对：\n got  %q\n want %q", got, c.want)
			}
		})
	}
}

// 不开 `--su` 时同一条触发词不拦：那时流里没有 su 的提示语，撞不上。
func TestAnswerHitsSuPromptOnlyUnderSu(t *testing.T) {
	p := planOf(contract.ModeCommand, func(p *contract.Plan) {
		p.Task.Command = &contract.CommandTask{Text: "install.sh"}
		p.Run.Answer = "y,Password: "
		p.Answers = []contract.Answer{{Value: "y", Triggers: []string{"Password: "}}}
		p.Tables.SuPrompts = []string{"Password: "}
	})
	if r, _ := Run(p, true); r != nil {
		t.Fatalf("不开 --su 不该按这条拒：%s", firstLine(t, r.Say()))
	}
}

// TestSuWithNoShellPasses `--su` 配 `--no-shell` 不互斥（ADR-0072 决定 4 的射程表）：
// 两个开关说的是两件事，一条命剥壳、一条命换身份，闸门不该把它们凑成一对。
func TestSuWithNoShellPasses(t *testing.T) {
	p := planOf(contract.ModeCommand, func(p *contract.Plan) {
		p.Task.Command = &contract.CommandTask{Text: "id"}
		p.Run.Su = true
		p.Run.NoShell = true
		p.Resources.Manifest = "ok.csv"
	})
	if r, _ := Run(p, true); r != nil {
		t.Fatalf("不该被拒：%s", firstLine(t, r.Say()))
	}
}

// TestSuWithKeyPasses `--su` 配 `-k` 放行：密钥登录之后照样能切账号（ADR-0072 决定 5）。
func TestSuWithKeyPasses(t *testing.T) {
	p := planOf(contract.ModeCommand, func(p *contract.Plan) {
		p.Task.Command = &contract.CommandTask{Text: "id"}
		p.Run.Su = true
		p.Run.Key = true
		p.Resources.Manifest = "ok.csv"
	})
	if r, _ := Run(p, true); r != nil {
		t.Fatalf("不该被拒：%s", firstLine(t, r.Say()))
	}
}
