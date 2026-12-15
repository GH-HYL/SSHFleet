package parse

// 段落与段落契约（ADR-0082 决定 2）。
//
// 一个段落是一块只在合成器里拼进下发行的文字：它只拿自己声明的输入（不进整张纸、不进完整
// 形状），写不出「如果是某组合就……」；它决定不了自己排在哪、和谁拼——那是合成器
// （downlink.go 的 scopeSegments）的事。
//
// 每段声明自己要什么：占不占会话 stdin、要不要 POSIX sh、落不落文件、打哪几枚标记、
// 受不受 98304 额度限制。合成器照着这些声明定宿主壳、收尾段、正文通道、要等的标记与额度。

import (
	"encoding/base64"
	"strings"

	"sshfleet2/internal/contract"
)

// segDecl 一个段落对自己那几格的声明。
type segDecl struct {
	stdin bool     // 占会话 stdin（正文经 stdin 送下去）
	sh    bool     // 需要 POSIX sh
	file  bool     // 落文件
	marks []string // 打哪几枚标记（contract.Marker* 名字）
	sized bool     // 受 98304 额度限制
}

// segment 一段可拼进下发行的文字。
type segment interface {
	decl() segDecl
	text() string
}

// stdinSegment 是声明占会话 stdin 的段落：顺带交出经 stdin 送下去的那份正文。
type stdinSegment interface {
	segment
	stdinBody() string
}

// envSegment 环境段与 locale 段（PosixHost 下登录与 sudo 两支）。只拿 Env 与 English。
type envSegment struct {
	env     map[string]string
	english bool
}

func (envSegment) decl() segDecl { return segDecl{sh: true} }

func (s envSegment) text() string { return envHead(s.env, s.english) }

// suEnvSegment su 作用域里的环境段：与 envSegment 同序，只是 PATH 不导出（归目标账号的 profile）。
// 也只拿 Env 与 English。
type suEnvSegment struct {
	env     map[string]string
	english bool
}

func (suEnvSegment) decl() segDecl { return segDecl{sh: true} }

func (s suEnvSegment) text() string { return suEnvHead(s.env, s.english) }

// suMarkerSegment 身份起跑标记：身份切过去了，正文可以送。
type suMarkerSegment struct{}

func (suMarkerSegment) decl() segDecl {
	return segDecl{sh: true, marks: []string{contract.MarkerSuStart}}
}

func (suMarkerSegment) text() string { return contract.MarkerSuStartPrintf }

// payloadMarkerSegment 载荷标记：文件已经写好（su 无文件支沿用同一枚标记兼作已开跑）。
type payloadMarkerSegment struct{}

func (payloadMarkerSegment) decl() segDecl {
	return segDecl{sh: true, marks: []string{contract.MarkerPayload}}
}

func (payloadMarkerSegment) text() string { return contract.MarkerPayloadPrintf }

// dropFileSegment 落文件段：探目录、清残留、写文件。
//
// inline 时正文经命令行上的 base64 写进文件（-a），否则正文走 stdin（-s）；
// pathExec 时落盘后补 chmod 700（--no-shell 按路径直执要用可执行位）。
type dropFileSegment struct {
	name     string
	inline   bool
	body     string
	pathExec bool
}

func (s dropFileSegment) decl() segDecl {
	return segDecl{
		stdin: !s.inline,
		sh:    true,
		file:  true,
		marks: []string{contract.MarkerDirTmp, contract.MarkerDirNone},
		sized: s.inline,
	}
}

func (s dropFileSegment) text() string {
	var b strings.Builder
	b.WriteString(dropHead(s.name))
	if s.inline {
		b.WriteString(dropWriteEncoded(base64.StdEncoding.EncodeToString([]byte(s.body))))
	} else {
		b.WriteString(dropWriteStdin())
	}
	if s.pathExec {
		b.WriteString(`chmod 700 "$f"; `)
	}
	return b.String()
}

func (s dropFileSegment) stdinBody() string { return s.body }

// invokeSegment PosixHost 下的执行核心：一条程序调用 `[sudo ]解释器 ["$f"]`。
// file 为真时程序读落盘文件，否则正文经 stdin 交给它。
type invokeSegment struct {
	prog     string
	asRoot   bool
	file     bool
	stdinCmd string
}

func (s invokeSegment) decl() segDecl { return segDecl{stdin: !s.file} }

func (s invokeSegment) text() string {
	if s.file {
		return sudoPrefix(s.asRoot) + s.prog + ` "$f"`
	}
	return sudoPrefix(s.asRoot) + s.prog
}

func (s invokeSegment) stdinBody() string { return s.stdinCmd }

// rawInvokeSegment Raw 下的执行核心：按路径直执 `"$f"`；带 sudo 时经身份入口的壳转一道。
type rawInvokeSegment struct {
	asRoot bool
}

func (rawInvokeSegment) decl() segDecl { return segDecl{sh: true} }

func (s rawInvokeSegment) text() string {
	if s.asRoot {
		return sudoIdentityShell(`exec "$1"`) + ` _ "$f"`
	}
	return `"$f"`
}

// rawTextSegment Raw 下的执行核心：命令原文直下；带 sudo 时套身份入口的壳。
type rawTextSegment struct {
	cmd    string
	asRoot bool
}

func (rawTextSegment) decl() segDecl { return segDecl{} }

func (s rawTextSegment) text() string {
	if s.asRoot {
		return sudoIdentityShell(s.cmd)
	}
	return s.cmd
}

// teardownSegment 收尾段：先取任务核心的退出码，再清掉落盘文件，不把清理的码当任务的码。
type teardownSegment struct{}

func (teardownSegment) decl() segDecl { return segDecl{sh: true} }

func (teardownSegment) text() string { return teardownText }
