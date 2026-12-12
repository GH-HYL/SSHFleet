package execute

// 一台机器的 SSH 连接：拨号、认证、收服务端提示，然后关掉。
//
// 与老版 `internal/ssh/client.go` 的差别只有两处，都在这一单的纸面上：
//   - 私钥由**路径**读成原文（纸上带的是私钥文件路径，老版在清单那步就读成原文了）；
//   - 超时从纸上「执行参数」那一格取，不在这里写死。
//
// 主机密钥刻意跳过校验（ADR-0001）；服务端提示必须接住（ADR-0005）——账号过期、
// 密码必须修改、`/etc/nologin` 通知都只从 banner 出来，`x/crypto` 在没有回调时会把它整包丢弃。

import (
	"context"
	"errors"
	"fmt"
	"net"
	"os"
	"strings"
	"time"

	"golang.org/x/crypto/ssh"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/message"
)

// handshakeGrace 握手宽限：拨号按纸上那个连接超时，握手再给 2 秒
// （对位老版 `ClientConfig.Timeout` + `time.After(T+2s)` 的双机制，这里用连接 deadline 表达，
// 不起 goroutine 也不起 timer）。
const handshakeGrace = 2 * time.Second

// client 一台机器的连接。有生命周期：connect → 使用 → close。
type client struct {
	node    contract.Node
	timeout time.Duration
	conn    *ssh.Client

	// banner 认证阶段服务端下发的提示原文（SSH_MSG_USERAUTH_BANNER），重连时清空。
	banner string
	// lastBanner 是上一遍收到的那一段：两遍都收到同一段时只留一份。
	lastBanner string

	// interaction 是 keyboard-interactive 那次 PAM 说的话（instruction）。它是判据的第三个
	// 来源：banner 那条路收不到 PAM 在交互里说的话（ADR-0069 决定三）。
	interaction []string

	// expiryPromptSeen 改密那一场里见过「密码必须马上改」那句入场信号。
	// 只有见过它的会话，那句提示才是前提而不是失败原因（ADR-0005 修订段）。
	expiryPromptSeen bool

	// reported 本次 attempt 报出去的认证方式（给人看的名字，按 `authMethods` 的顺序）。
	// 只服务「一个方法都没被接受」那格的报文：那一句要说出报了什么，
	// 否则 `attempted methods [none]` 读起来像工具一个方法都没发。
	reported []string
}

// connect 建立连接：拨号超时 = 纸上那个连接超时，握手宽限 +2 秒；主机密钥跳过校验。
//
// context 真的递到拨号上：传一个已取消的进来，建连立刻失败，不留后台 goroutine。
//
// 认证兜底（ADR-0069）：第一次只按 ADR-0070 的清单报。失败形态是「一个方法都没发出去」
// 时，才拿同一份清单加上 keyboard-interactive 再连一次，且只连一次；其余形态一次都不多重试。
func (c *client) connect(ctx context.Context) error {
	addr := net.JoinHostPort(c.node.IP, c.node.Port)
	c.banner = ""       // 重连时清掉上一次的提示，避免叠加
	c.interaction = nil // 兜底那一次的 PAM 文本，也是从零开始记

	methods, err := c.authMethods(false)
	if err != nil {
		return err
	}
	err = c.attempt(ctx, addr, methods)
	if err == nil {
		return nil
	}
	if !c.mayFallback(err) {
		return err
	}

	c.interaction = nil
	fallback, ferr := c.authMethods(true)
	if ferr != nil {
		return err // 走不到：兜底只在手上有密码时才来
	}
	if rerr := c.attempt(ctx, addr, fallback); rerr != nil {
		// 报第二遍那次的原文——那才是最后失败的形态；PAM 在这次说的话接在后面，
		// 判定层靠它认得出「密码过期」（ADR-0069 决定三）。
		return errors.New(appendText(rerr.Error(), c.interactionText()))
	}
	return nil
}

// mayFallback 这一台该不该补一次：没加 -k、手上有密码、且失败形态是「一个方法都没发出去」。
//
// -k 的节点不参与：兜底要补的是 password 这条方法，而 ADR-0070 已把它排除在这一台的认证之外。
func (c *client) mayFallback(err error) bool {
	return !c.keyOnly() && c.node.Password != "" && noneOnly(err.Error())
}

// keyOnly 这一台是「加了 -k」的那一档：解析站只在加了 -k 时才填私钥路径，
// 所以纸上有路径就等于这次是密钥登录。认证清单、登录方式、兜底三处都按它判。
func (c *client) keyOnly() bool { return c.node.Key != "" }

// attempt 连一次：拨号、握手。失败时交回的原文由调用方决定怎么报。
//
// 提示不清：第一遍若收到过服务端提示，兜底那次仍留着给判据（connect 只在开头清一次）。
func (c *client) attempt(ctx context.Context, addr string, authMethods []ssh.AuthMethod) error {
	// 一次握手里提示可能来好几段，先攒在本地；整次收完再交给 client——两遍都收到同一段时
	// 只留一份（noteBanner 认的是「与上一遍一模一样」）。
	var banner string
	sshCfg := &ssh.ClientConfig{
		User:            c.node.User,
		Auth:            authMethods,
		HostKeyCallback: ssh.InsecureIgnoreHostKey(), // ADR-0001：刻意跳过
		// 接住服务端提示（ADR-0005）。回调在握手阶段被调用，即使紧接着连接被服务端断开
		// （账号过期就是这种），提示也已经到手。
		BannerCallback: func(text string) error {
			banner += text
			return nil
		},
	}

	dialer := net.Dialer{Timeout: c.timeout}
	rawConn, err := dialer.DialContext(ctx, "tcp", addr)
	if err != nil {
		return errors.New(connectMessage(connectStageOfDialError(err), err))
	}

	// 握手阶段限时（拨号 + 宽限）；成功后清掉 deadline，免得影响后续会话。
	_ = rawConn.SetDeadline(time.Now().Add(c.timeout + handshakeGrace))
	sshConn, chans, reqs, err := ssh.NewClientConn(rawConn, addr, sshCfg)
	c.noteBanner(banner) // 成败都要：失败路径上它也是判据的来源
	if err != nil {
		_ = rawConn.Close()
		if errors.Is(err, context.DeadlineExceeded) || isTimeout(err) {
			return errors.New(msg(envConnect, connectHandshakeTimeout,
				fmt.Sprintf("handshake not completed within %v", c.timeout+handshakeGrace)))
		}
		stage := connectStageOfHandshakeError(err)
		if stage == connectNoMethod {
			// 这一格除了库原文，还要有工具自己的事实：报了哪几种、一条都没被接受。
			err = errors.New(noMethodMessage(c.reported, kbdNoBackend(err.Error()), err.Error()))
		}
		return errors.New(connectMessage(stage, err))
	}
	_ = rawConn.SetDeadline(time.Time{})
	c.conn = ssh.NewClient(sshConn, chans, reqs)
	return nil
}

// close 关闭连接（幂等），**不等**它关完。
//
// `ssh.Client.Close` 要等通道都收干净；远端进程还在睡、还在写的时候，等它就等于让整批
// 陪着等（2026-12-12：`-t 2` 的脚本批次 22～30 秒才收场）。这里把连接摘下来交给后台，
// 节点结果先交出去；进程退出时内核会把剩下的套接字收掉。
func (c *client) close() {
	if c.conn != nil {
		conn := c.conn
		c.conn = nil
		go func() { _ = conn.Close() }()
	}
}

// errorText 是这一台进「报错原文」那一格的文本：原始错误在前、服务端提示在后。
//
// 为什么提示并进这一格、不另立一格：`contract.NodeResult.ErrorText` 的注释写着「工具自己
// 那条报文、远端原话、服务端提示都原样在里面」，判定按这一格撞关键词就能认出「账号过期」
// 这类原因；而屏幕上只在失败行显示它（正常行不显示）——与老版把 `Error` 与 `ServerBanner`
// 合成显示的观感一致，只是两者从此只有一个载体。
func (c *client) errorText(err error) string {
	if err == nil {
		return c.mergeBanner("")
	}
	return c.mergeBanner(err.Error())
}

// mergeBanner 把服务端提示接在一段文本后面，两者都空时给空串。
//
// 顺序固定为**原文在前、提示在后**：原文是权威原文，提示是目标机附带说的话。
// 谁都不覆盖谁——盖掉就是吞信息（ADR-0021 决定第 6 条）。
func (c *client) mergeBanner(text string) string {
	parts := make([]string, 0, 2)
	if text != "" {
		parts = append(parts, text)
	}
	if hint := strings.TrimSpace(c.banner); hint != "" {
		parts = append(parts, hint)
	}
	return strings.Join(parts, "\n")
}

// noteBanner 收下一次握手收到的提示。与上一遍一字不差的丢掉一份——兜底那两遍指的是同一件事，
// 留着两份会让报错原文里同一句话出现两次。
func (c *client) noteBanner(text string) {
	t := strings.TrimSpace(text)
	if t == "" || t == c.lastBanner {
		return
	}
	c.lastBanner = t
	c.banner = appendText(c.banner, t)
}

// ignoredHint 判定层不必拿它匹配的那段提示：改密且已见过入场信号时，那句提示是改密的前提
// 而不是失败原因（ADR-0005 修订段）。其余情形一律递空——「账号过期」那一档的关键词只有
// 这句 PAM 提示一个来源，递空就把那一档认成原文了。
func (c *client) ignoredHint() string {
	if c.expiryPromptSeen {
		return c.banner
	}
	return ""
}

// noteBeforeHint 拼一份失败原因：原文在前、工具那条报文居中、服务端提示在最后（老版次序）。
// 中断那几档都要这一种次序，拼法只留这一处。
func (c *client) noteBeforeHint(text, note string) string {
	return c.mergeBanner(appendText(text, note))
}

// 认证方式的名字：给人看的叫法只在这里拼。
//
// 报文那句「本次报了…」与执行期日志的「登录方式」都读它——两处各写一份，改名那天只会改到一处，
// 另一处静默留着旧名。
const (
	authNameKey      = "密钥"
	authNamePassword = "密码"
	authNameKeyboard = "键盘交互"
	authNameNone     = "未配置"
)

// authMethods 认证方法列表：密钥就只走密钥，密码就只走密码（ADR-0070）。
//
// 私钥解析失败即失败——**不回退密码**：配了密钥却在背后偷偷用密码登录，会让人以为密钥是好的，
// 直到密码也失效那天才发现。
//
// 私钥文件读不到也挂 `key_parse_failed`：名字说的是「哪一步、什么现象」，私钥拿不到就是这把
// 私钥用不成；不新造环节名，免得判据表里那张关键词认不出它、把这一类落到「未归类」。
// （老版在清单那步就把 PEM 读出来验过，报得比这里早一环；见本单 `## Comments` 的已知差异。）
//
// withKeyboard 只服务兜底那一次：同一份清单再加上 keyboard-interactive（ADR-0069 决定一）。
func (c *client) authMethods(withKeyboard bool) ([]ssh.AuthMethod, error) {
	var methods []ssh.AuthMethod

	if c.keyOnly() {
		keyBytes, err := os.ReadFile(c.node.Key)
		if err != nil {
			return nil, errors.New(connectMessage(connectKeyParseFailed, err))
		}
		var signer ssh.Signer
		if c.node.KeyPassword != "" {
			signer, err = ssh.ParsePrivateKeyWithPassphrase(keyBytes, []byte(c.node.KeyPassword))
		} else {
			signer, err = ssh.ParsePrivateKey(keyBytes)
		}
		if err != nil {
			var missing *ssh.PassphraseMissingError
			if errors.As(err, &missing) {
				return nil, errors.New(msg(envConnect, connectKeyNoPassphrase,
					"the private key is encrypted but no passphrase was given"))
			}
			return nil, errors.New(connectMessage(connectKeyParseFailed, err))
		}
		methods = append(methods, ssh.PublicKeys(signer))
		c.reported = []string{authNameKey}
		// 加了 -k 就只有密钥：清单第 4 列这一趟装的是私钥路径，不是密码（ADR-0072 决定 5），
		// 所以这一格本来就是空的，没有「留着当旧密码」那种事。
		return methods, nil
	}

	if c.node.Password != "" {
		methods = append(methods, ssh.Password(c.node.Password))
		c.reported = []string{authNamePassword}
		if withKeyboard {
			methods = append(methods, c.keyboardInteractive())
			c.reported = append(c.reported, authNameKeyboard)
		}
	}

	if len(methods) == 0 {
		// 老版原话，一个字不改：这一句不是报文（它没有环节名好挂），是工具在说「没法开认证」。
		c.reported = nil
		return nil, errors.New(message.NoAuthMethod())
	}
	return methods, nil
}

// keyboardInteractive 兜底那次补上的那条方法：每一问都填同一枚密码。
//
// 顺带把 PAM 说的话记下来——过期的账号在「认证阶段就被拒」这条路上，原因只出现在这里
// （banner 收不到）。真 sshd 有两种写法：新一些的把话放 `instruction`，OpenSSH 8.9 系
// 放在**第一问**里、`instruction` 是空串。所以 instruction 为空时取第一问，两种都收得到；
// 不把每一问都收进来，是因为后面几问只有 `New password:` 这类照答提示，进原文只是噪音。
// 两段式认证（密码 + 令牌）走不通：第二段必然被填成同一个值。
func (c *client) keyboardInteractive() ssh.AuthMethod {
	return ssh.KeyboardInteractive(
		func(name, instruction string, questions []string, echos []bool) ([]string, error) {
			c.noteInteraction(instruction, questions)
			answers := make([]string, len(questions))
			for i := range answers {
				answers[i] = c.node.Password
			}
			return answers, nil
		})
}

// noteInteraction 记下这一轮 PAM 说的话：优先取 instruction，空的才退到第一问。
func (c *client) noteInteraction(instruction string, questions []string) {
	if s := strings.TrimSpace(instruction); s != "" {
		c.interaction = append(c.interaction, s)
		return
	}
	if len(questions) > 0 {
		if s := strings.TrimSpace(questions[0]); s != "" {
			c.interaction = append(c.interaction, s)
		}
	}
}

// interactionText 把 PAM 说过的话接成一段；同一句只说一次（PAM 会把「密码没改成」重复几轮）。
func (c *client) interactionText() string {
	seen := make(map[string]bool, len(c.interaction))
	var out []string
	for _, s := range c.interaction {
		if s == "" || seen[s] {
			continue
		}
		seen[s] = true
		out = append(out, s)
	}
	return strings.Join(out, "\n")
}

// authMethodDesc 握手实际会用上的登录方式（给执行期日志留痕，不参与分类）。
//
// 材料分开之后（ADR-0070）一台只有一种：有私钥就是密钥，没有就是密码——`authMethods` 只挂
// 那一条，所以「实际用的」与「配置里有的」是同一个值，不必在握手过程里打点。
func (c *client) authMethodDesc() string {
	switch {
	case c.keyOnly():
		return authNameKey
	case c.node.Password != "":
		return authNamePassword
	}
	return authNameNone
}

// isTimeout 判一个错误是不是「到点了」。
func isTimeout(err error) bool {
	var netErr net.Error
	return errors.As(err, &netErr) && netErr.Timeout()
}
