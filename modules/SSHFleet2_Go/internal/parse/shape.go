package parse

// 一次执行的五维形状：载荷、交互、身份、外壳策略、执行核心。
//
// 形状由解析站从纸上的参数算出，是合成器与各段落唯一看得全的东西；段落只拿自己声明的
// 输入，不读形状（ADR-0082）。

import "sshfleet2/internal/contract"

type payloadShape int

const (
	payloadStdinDirect payloadShape = iota // -c：正文走 stdin 交给解释器
	payloadStdinFile                       // -s：正文走 stdin 落远端文件
	payloadArgvFile                        // -a：正文 base64 进命令行、落远端文件
	payloadRawInline                       // --no-shell 的命令原文直接进命令行
)

type interactionShape int

const (
	interactionNone interactionShape = iota
	interactionAnswers
)

type identityShape int

const (
	identityLogin identityShape = iota
	identitySudo
	identitySu
)

type shellShape int

const (
	shellPosixHost shellShape = iota
	shellRaw
)

type coreShape int

const (
	coreInvoke  coreShape = iota // 一条程序调用，如 `bash "$f"`、`"$f"`
	coreRawText                  // 命令原文
)

type execShape struct {
	payload  payloadShape
	interact interactionShape
	identity identityShape
	shell    shellShape
	core     coreShape
}

// shapeOf 从纸上的参数算出这一次的形状。
//
// 命令与脚本两种模式才有下发行；其余模式（上传、下载、改密）不在形状的射程内，合成器也
// 不碰它们。
func shapeOf(p *contract.Plan) execShape {
	sh := execShape{}
	// 身份：su 优先；命令行同给 --sudo 与 --su 已由闸门拒，这里不会出现两真。
	switch {
	case p.Run.Su:
		sh.identity = identitySu
	case p.Run.Sudo:
		sh.identity = identitySudo
	default:
		sh.identity = identityLogin
	}
	if p.Run.NoShell {
		sh.shell = shellRaw
	} else {
		sh.shell = shellPosixHost
	}
	if p.Run.Answer != "" {
		sh.interact = interactionAnswers
	}
	switch {
	case p.Task.Script != nil:
		if sh.interact == interactionAnswers {
			sh.payload = payloadArgvFile
		} else {
			sh.payload = payloadStdinFile
		}
		sh.core = coreInvoke
	case p.Task.Command != nil:
		switch {
		case sh.interact == interactionAnswers:
			sh.payload = payloadArgvFile
			sh.core = coreInvoke
		case sh.shell == shellRaw:
			sh.payload = payloadRawInline
			sh.core = coreRawText
		default:
			sh.payload = payloadStdinDirect
			sh.core = coreInvoke
		}
	}
	return sh
}

// hasFile 这次合成要不要落文件：StdinFile 与 ArgvFile 都要。
func (sh execShape) hasFile() bool {
	return sh.payload == payloadStdinFile || sh.payload == payloadArgvFile
}

// factsOf 从形状算出执行站要读的事实；下发行与正文两格由合成器填进同一次产出。
func factsOf(sh execShape) contract.RunFacts {
	f := contract.RunFacts{}
	if sh.interact == interactionAnswers {
		f.NeedsPTY = true
		f.DrivesAnswers = true
	}
	if sh.identity == identitySu {
		if sh.interact == interactionAnswers {
			f.SuPassword = contract.SuPasswordOnFirstOutput
		} else {
			f.SuPassword = contract.SuPasswordBeforeStart
		}
		f.WaitIdentityMarker = true
	} else {
		f.SuPassword = contract.SuPasswordNotSent
	}
	f.WaitPayloadMarker = sh.hasFile() || sh.identity == identitySu
	return f
}
