package parse

// 一次执行的五维形状：载荷、交互、身份、外壳策略、执行核心。
//
// 形状类型与取值住在 contract，解析站从纸上的参数算出它、写回纸上：闸门读同一份声明判
// 搭配冲突，合成器按它摆固定槽位（ADR-0082 决定 1、3、4）。
//
// 事实不在这里另算一套：哪枚标记要等，直接问合成器摆出的段落声明（segments.go）。

import "sshfleet2/internal/contract"

// shapeOf 从纸上的参数算出这一次的形状。
//
// 零值是「没有下发行」：只有命令与脚本两种模式会填 Payload（上传、下载、改密留 PayloadNone，
// 合成器不碰它们）。
func shapeOf(p *contract.Plan) contract.Shape {
	sh := contract.Shape{}
	// 身份：su 优先；命令行同给 --sudo 与 --su 已由闸门拒，这里不会出现两真。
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
	return sh
}

// hasFile 这次合成要不要落文件：StdinFile 与 ArgvFile 都要。
func hasFile(sh contract.Shape) bool {
	return sh.Payload == contract.PayloadStdinFile || sh.Payload == contract.PayloadArgvFile
}

// factsOf 从形状与这次摆出的段落声明算出执行站要读的事实（ADR-0082 决定 4）。
//
// 等哪枚标记直接问段落的声明，不在这里另记一份组合规则：正文落文件由落文件段声明，
// 身份起跑标记由身份起跑标记段声明（su 无文件支沿用载荷标记，也由那一段声明）。
func factsOf(sh contract.Shape, segs []segment) contract.RunFacts {
	f := contract.RunFacts{}
	if sh.Interact == contract.InteractionAnswers {
		f.NeedsPTY = true
		f.DrivesAnswers = true
	}
	if sh.Identity == contract.IdentitySu {
		if sh.Interact == contract.InteractionAnswers {
			f.SuPassword = contract.SuPasswordOnFirstOutput
		} else {
			f.SuPassword = contract.SuPasswordBeforeStart
		}
	} else {
		f.SuPassword = contract.SuPasswordNotSent
	}
	for _, s := range segs {
		for _, m := range s.decl().marks {
			switch m {
			case contract.MarkerSuStart:
				f.WaitIdentityMarker = true
			case contract.MarkerPayload:
				f.WaitPayloadMarker = true
			}
		}
	}
	return f
}
