package execute

// 建连与认证这一摊：把 Go 与系统给的原始错误**无损翻译**成报文（ADR-0021 决定第 8 条）。
//
// 这里只做翻译、不下结论：环节名说的是「哪一步、什么现象」（refused / handshake_timeout /
// auth_failed），不是「这算哪一类」。叫它「拒绝网络连接」还是「端口没开」是判据表里那条
// 分类的事；冒号后面仍然是原始错误的原样文本——那是权威原文，含混信息一律不吞（决定第 6 条）。
//
// 搬自老版 `internal/ssh/connect_message.go`，环节名一个字没改：判定与配置按这几个字符串
// 认人，改名等于让那一类失败落到「未归类」。

import (
	"context"
	"errors"
	"strings"
)

// 建连这一摊的环节名。判定层与判据表只认这几个字符串。
const (
	connectRefused          = "refused"
	connectTimeout          = "timeout"
	connectNoRoute          = "no_route"
	connectDialFailed       = "dial_failed"
	connectHandshakeTimeout = "handshake_timeout"
	connectAuthFailed       = "auth_failed"
	connectNoMethod         = "no_method"
	connectHandshakeFailed  = "handshake_failed"
	connectKeyParseFailed   = "key_parse_failed"
	connectKeyNoPassphrase  = "key_passphrase_missing"
)

// connectStageOfDialError 拨号失败（TCP 都还没连上）的环节名。
//
// 取消不给名字：调用方按 ctx 判出「被取消」后自己记那一格事实，
// 这里把它归到通用的 dial_failed，免得被读成「端口没开」。
func connectStageOfDialError(err error) string {
	if err == nil || errors.Is(err, context.Canceled) {
		return connectDialFailed
	}
	text := strings.ToLower(err.Error())
	switch {
	case strings.Contains(text, "connection refused"),
		strings.Contains(text, "actively refused"),
		strings.Contains(text, "connection reset"):
		return connectRefused
	case strings.Contains(text, "no route to host"),
		strings.Contains(text, "network is unreachable"),
		strings.Contains(text, "host is unreachable"):
		return connectNoRoute
	// 没有 dns_failed：清单只收 IP，不发域名解析请求（老版 2026-10-20 定）。
	// 真出现 "no such host" 也只可能是别处转来的文本，按通用拨号失败报。
	case strings.Contains(text, "i/o timeout"), strings.Contains(text, "timeout"):
		return connectTimeout
	default:
		return connectDialFailed
	}
}

// connectStageOfHandshakeError 握手阶段（TCP 通了、SSH 协议没谈成）的环节名。
func connectStageOfHandshakeError(err error) string {
	if err == nil {
		return connectHandshakeFailed
	}
	text := err.Error()
	// 排在认证失败之前：这一形态的原文里也带着「no supported methods remain」，
	// 先判它才分得开「一个方法都没发出去」与「发出去了被拒」（ADR-0069 决定四）。
	if noneOnly(text) {
		return connectNoMethod
	}
	// 目标机收了 keyboard-interactive、却拿不出后端（sshd 的 `UsePAM no`）：库报的是协议号，
	// 与「服务端拒绝」不是一回事，但对使用者是同一个结论——本次报出的认证方式没走通。
	// 落到 `handshake_failed` 会把人指去查链路，方向就错了。
	if kbdNoBackend(text) {
		return connectNoMethod
	}
	lower := strings.ToLower(text)
	if strings.Contains(lower, "unable to authenticate") ||
		strings.Contains(lower, "no supported methods remain") {
		return connectAuthFailed
	}
	return connectHandshakeFailed
}

// noneOnly 报「attempted methods [...] 里只有 none」——一个方法都没发出去。
//
// 这是兜底唯一的判据（ADR-0069 决定二）：出现过任何方法名（`[none password]`）就是发出去了
// 被拒，重连只会多记一次失败；取不到方括号（库换措辞）按不重连处理——宁可不救，不能多试。
func noneOnly(text string) bool {
	const key = "attempted methods ["
	i := strings.Index(text, key)
	if i < 0 {
		return false
	}
	rest := text[i+len(key):]
	j := strings.Index(rest, "]")
	if j < 0 {
		return false
	}
	list := strings.Fields(rest[:j])
	return len(list) == 1 && list[0] == "none"
}

// kbdNoBackend 报「目标机收了 keyboard-interactive，却拿不出后端」——sshd 把 `UsePAM` 关了
// 就是这种：它照样通告这条方法，等客户端真发上来，回应用的是 `SSH_MSG_USERAUTH_INFO_RESPONSE`
// 以外的报文（协议号 51），库把它当意外报文丢出来。
func kbdNoBackend(text string) bool {
	return strings.Contains(text, "unexpected message type 51")
}

// noMethodMessage 是「一个方法都没被接受」那一格的正文：工具自己那句在前，库原文接在后面。
//
// 库原文一个字不改（ADR-0021 决定第 8 条、ADR-0069 决定四）；那句与原文之间的「；原文：」
// 也只在这里拼一次——分几处拼，改一处就跟别的支走形了。
func noMethodMessage(reported []string, noBackend bool, raw string) string {
	return noMethodFact(reported, noBackend) + "；原文：\n" + raw
}

// noMethodFact 是那句工具自己的话：本次报了哪几种、目标机一种都不接受、往哪走。
//
// 库那句只说「没有可报的」，不说我们报过什么；照着它去查密码，查不出东西。
//
// noBackend 是「对方没有后端」那一支：它确实收了键盘交互，只是拿不出后端，说法与
// 「一种都不接受」不同——这一支要指向 `UsePAM`，别指去查密码。
func noMethodFact(reported []string, noBackend bool) string {
	if len(reported) == 0 {
		return "本次没有可报的认证方式，目标机一种都不接受；请先在清单或配置里给出密码或私钥"
	}
	head := "本次报了" + strings.Join(reported, "与")
	if noBackend {
		return head + "，目标机收了键盘交互却没有后端（多为目标机关着 UsePAM）；改用密钥请在第 4 列写私钥路径并加 -k，或把目标机的 UsePAM 打开"
	}
	advice := "改用密钥请在第 4 列写私钥路径并加 -k，或确认目标机开着密码认证或键盘交互登录"
	for _, name := range reported {
		if name == authNameKey {
			advice = "请确认目标机允许这把公钥登录"
			break
		}
	}
	return head + "，目标机一种都不接受；" + advice
}

// connectMessage 把一个已定好环节名的错误写成报文。
func connectMessage(stage string, err error) string {
	if err == nil {
		return msg(envConnect, stage, "")
	}
	return msg(envConnect, stage, err.Error())
}
