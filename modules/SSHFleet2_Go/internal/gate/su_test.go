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
		{
			name: "代填",
			edit: func(p *contract.Plan) {
				p.Task.Command = &contract.CommandTask{Text: "id"}
				p.Run.Answer = "y,继续"
			},
			want: "--su 不能和 -a 一起用",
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
