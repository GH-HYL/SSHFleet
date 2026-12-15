package parse

// 五维形状声明（ADR-0082 决定 1、4）：解析站算好写回纸上，闸门与合成器读同一份。

import (
	"testing"

	"sshfleet2/internal/contract"
)

func TestShapeDeclaredOnPaper(t *testing.T) {
	cases := []struct {
		name string
		plan *contract.Plan
		want contract.Shape
	}{
		{
			name: "普通命令：PosixHost + 程序调用 + stdin 直喂",
			plan: &contract.Plan{
				Mode: contract.ModeCommand,
				Task: contract.Task{Command: &contract.CommandTask{Text: "id"}},
				Run:  contract.RunParams{Interpreter: "bash"},
			},
			want: contract.Shape{Payload: contract.PayloadStdinDirect, Core: contract.CoreInvoke},
		},
		{
			name: "命令带代填：正文进命令行落文件，整条受额度限制",
			plan: &contract.Plan{
				Mode: contract.ModeCommand,
				Task: contract.Task{Command: &contract.CommandTask{Text: "install.sh"}},
				Run:  contract.RunParams{Interpreter: "bash", Answer: "y,继续"},
			},
			want: contract.Shape{
				Payload: contract.PayloadArgvFile, Interact: contract.InteractionAnswers,
				Core: contract.CoreInvoke, SizeLimited: true,
			},
		},
		{
			name: "命令 --no-shell --sudo：RawText + Sudo，不套宿主",
			plan: &contract.Plan{
				Mode: contract.ModeCommand,
				Task: contract.Task{Command: &contract.CommandTask{Text: "id"}},
				Run:  contract.RunParams{Interpreter: "bash", NoShell: true, Sudo: true},
			},
			want: contract.Shape{
				Payload: contract.PayloadRawInline, Identity: contract.IdentitySudo,
				Shell: contract.ShellRaw, Core: contract.CoreRawText,
			},
		},
		{
			name: "脚本 --no-shell --su：StdinFile + Su + Raw",
			plan: &contract.Plan{
				Mode: contract.ModeScript,
				Task: contract.Task{Script: &contract.ScriptTask{Path: "a.sh", Body: "echo hi"}},
				Run:  contract.RunParams{Interpreter: "bash", NoShell: true, Su: true},
			},
			want: contract.Shape{
				Payload: contract.PayloadStdinFile, Identity: contract.IdentitySu,
				Shell: contract.ShellRaw, Core: contract.CoreInvoke,
			},
		},
		{
			name: "上传没有下发行：形状只带身份，Payload 留空",
			plan: &contract.Plan{
				Mode: contract.ModeUpload,
				Task: contract.Task{Upload: &contract.UploadTask{Source: "."}},
				Run:  contract.RunParams{Sudo: true},
			},
			want: contract.Shape{Identity: contract.IdentitySudo},
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			sealDownlink(c.plan)
			if got := c.plan.Shape; got != c.want {
				t.Fatalf("形状不对\n期望：%+v\n实际：%+v", c.want, got)
			}
		})
	}
}

// 没有下发行的模式（上传、下载、改密）合成器不碰：纸上那两格留空，不拼出壳与空解释器。
func TestNonExecModeHasNoDownlink(t *testing.T) {
	p := &contract.Plan{
		Mode: contract.ModeUpload,
		Task: contract.Task{Upload: &contract.UploadTask{Source: "."}},
		Run:  contract.RunParams{Interpreter: "bash", Sudo: true, English: true, Env: factoryEnv},
	}
	sealDownlink(p)
	if p.Run.Downlink != "" || p.Run.Stdin != "" {
		t.Fatalf("上传没有下发行，不该拼出串：downlink=%q stdin=%q", p.Run.Downlink, p.Run.Stdin)
	}
}
