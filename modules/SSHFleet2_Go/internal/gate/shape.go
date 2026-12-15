package gate

// 搭配冲突读解析站随纸给的形状声明（contract.Shape），不按 Run 上的开关另写组合规则
// （ADR-0082 决定 4）。这里只判「哪一条不成立」；拒绝的话由 message 按纸上的模式选。

import (
	"sshfleet2/internal/contract"
	"sshfleet2/internal/message"
)

// shapeRefusal 按五维形状判能力冲突。
//
//   - 没有下发行的形状（PayloadNone：上传、下载）里，--no-shell／--su／-a 都无从谈起；
//     改密那一条的冲突次序照改密自己的分支，只把 --su 那一句先在这里拦下（与老次序同）。
//   - 有下发行时，-a 要占整条会话 stdin（正文只能进命令行落文件），与 --no-shell 的原文直下互斥。
func shapeRefusal(p *contract.Plan) Refusal {
	sh := p.Shape
	if sh.Payload == contract.PayloadNone {
		if p.Task.Passwd != nil {
			if sh.Identity == contract.IdentitySu {
				return refuse(message.RefuseSuWithPasswd())
			}
			return nil
		}
		switch {
		case sh.Shell == contract.ShellRaw:
			return refuse(message.RefuseNoShellWithOtherMode())
		case sh.Identity == contract.IdentitySu:
			return refuse(suOtherModeRefusal(p))
		case sh.Interact == contract.InteractionAnswers:
			return refuse(answerOtherModeRefusal(p))
		}
		return nil
	}
	if sh.Interact == contract.InteractionAnswers && sh.Shell == contract.ShellRaw {
		return refuse(message.RefuseAnswerWithNoShell())
	}
	return nil
}

// suOtherModeRefusal `--su` 撞上传或下载时那一句（改密有一套自己的那句，不在这里）。
func suOtherModeRefusal(p *contract.Plan) message.FatalBody {
	if p.Task.Upload != nil {
		return message.RefuseSuWithTransfer("-u")
	}
	return message.RefuseSuWithTransfer("-d")
}

// answerOtherModeRefusal `-a` 撞上传或下载时那一句（改密那一句由改密分支自己说）。
func answerOtherModeRefusal(p *contract.Plan) message.FatalBody {
	if p.Task.Upload != nil {
		return message.RefuseAnswerWithUpload()
	}
	return message.RefuseAnswerWithDownload()
}
