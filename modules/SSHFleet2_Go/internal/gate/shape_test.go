package gate

// 手工造纸的辅助：按解析站的口径把纸面参数折成五维形状（ADR-0082 决定 1）。真纸上的
// Shape 由解析站算好带上来；闸门单测造的是手工纸，闸门读的就是这一份声明。

import "sshfleet2/internal/contract"

// withShape 把纸面参数折成形状写回纸上（与解析站 shapeOf 同口径：命令/脚本才有下发行）。
func withShape(p *contract.Plan) *contract.Plan {
	sh := contract.Shape{}
	switch {
	case p.Run.Su:
		sh.Identity = contract.IdentitySu
	case p.Run.Sudo:
		sh.Identity = contract.IdentitySudo
	}
	if p.Run.NoShell {
		sh.Shell = contract.ShellRaw
	}
	if p.Run.Answer != "" {
		sh.Interact = contract.InteractionAnswers
	}
	switch {
	case p.Task.Script != nil:
		if sh.Interact == contract.InteractionAnswers {
			sh.Payload = contract.PayloadArgvFile
		} else {
			sh.Payload = contract.PayloadStdinFile
		}
		sh.Core = contract.CoreInvoke
	case p.Task.Command != nil:
		switch {
		case sh.Interact == contract.InteractionAnswers:
			sh.Payload = contract.PayloadArgvFile
			sh.Core = contract.CoreInvoke
		case sh.Shell == contract.ShellRaw:
			sh.Payload = contract.PayloadRawInline
			sh.Core = contract.CoreRawText
		default:
			sh.Payload = contract.PayloadStdinDirect
			sh.Core = contract.CoreInvoke
		}
	}
	sh.SizeLimited = sh.Payload == contract.PayloadArgvFile
	p.Shape = sh
	return p
}
