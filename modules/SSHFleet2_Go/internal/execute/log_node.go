package execute

// 执行期日志的节点明细：一台跑完之后，写进 `SSHFleetExec.log` 的那几级。
//
// 版式照老版 `output/reporter.go` 的 `logNode`：成功一行；失败五级——连接 → 执行 →
// 错误详情 → 输出明细 → 分类，一级一条，每条都带节点前缀与时间戳。
//
// **为什么不像给使用者看的那一段字一样合成一段**（开发者 2026-11-02 的原话）：
// 「终端输出和 output 是给人看的，当然要一致，log 是记录的」。屏幕与 `terminal-output.txt`
// 一行一台才看得下去；日志是留给维护者的现场——要能按 IP 过滤、要分得清「哪一步、什么
// 现象」，所以一级一条、每行都带前缀。老版就是这么分的，这里照搬。

import (
	"fmt"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/log"
	"sshfleet2/internal/message"
)

// 执行期日志里单个节点的「输出明细」上限：超出只报数，完整内容在 terminal-output.txt。
//
// 为什么要封顶：`cat 大文件` 这类命令能产出上万行，日志不能无上限地长。
const (
	maxOutputLines   = 50
	maxOutputLineLen = 500
)

// logNode 把一台的结果按运行事件写进执行期日志。
//
// 五级顺序与老版一致：连接结果 → 执行结果 → 失败原因原文 → 输出明细 → 分类。成功那条
// 只写一行（目标机常是上千台，铺开五级会把日志刷满）。
func logNode(lg *log.Logger, res contract.NodeResult, mode contract.Mode, termPath, user string) {
	if lg == nil {
		return
	}
	ip := message.NodeTag(res.IP)

	// 落点这两档各留一句：只对维护者有用，不上屏、不进报告。两个目录都不可写那台
	// 说的是「断在哪一步」——没有这句，日志里只剩「载荷标记没出现」，看不出是盘写不进去
	// 还是压根没有能写的目录。
	switch res.PayloadDir {
	case contract.PayloadDirTmp:
		lg.Info(ip + "脚本落在 /tmp（/dev/shm 不可写）")
	case contract.PayloadDirNone:
		lg.Info(ip + "脚本没落盘：/dev/shm 与 /tmp 都不可写")
	}

	// 本台切到哪个账号：只在这台有这一格时写。多账号时屏上只写「su:多账号」，
	// 逐台不记账号，事后就答不出「这台当时拿哪个账号跑的」。
	if res.SuUser != "" {
		lg.Info(ip + "su 目标账号 " + res.SuUser)
	}
	// 口令交出去没有：卡住那台靠这一行分清是没送到，还是送出去了对面没收。
	// 措辞只在这里成形，su 的两支都只置事实。
	if res.SuPasswordSent {
		lg.Info(ip + suPasswordNote(res.SuUser))
	}

	if message.IsSuccess(res, mode) {
		lg.Success(ip + "成功：" + successDetail(res, mode))
		return
	}

	// 一级：连接。连不上那台，报错原文就是唯一的原因来源，逐行写下来。
	//
	// 「用户 xxx」带上：排查时第一个要问的就是「用哪个账号登的」。**登录方式那一截没有**——
	// 老版记的是握手时实际用上的那一种，新版纸里没有这一格，凭「配了密钥没有」推会推错
	// （两个都配时由库自己挑），宁缺不猜。
	if res.Connected {
		lg.Success(fmt.Sprintf("%s连接成功%s，耗时 %s", ip, userNote(user)+authNote(res.AuthMethod), seconds3(res.ConnectCost)))
	} else {
		logMultiline(lg.Error, ip, "连接失败"+userNote(user)+"：", message.UnknownIfEmpty(res.ErrorText))
	}

	// 二级：执行结果。只写失败——成功在上面已经提前 return。
	//
	// 三种句式各表一件事：传输类报「传了几个、共多少字节」（它没有退出码）；改密报
	// 「失败 + 耗时」（它也没有目的命令）；命令与脚本报「失败 + 退出码 + 耗时」。
	if res.Connected {
		switch mode {
		case contract.ModeUpload, contract.ModeDownload:
			note := ""
			write := lg.Success
			if res.Transfer.FailFiles > 0 {
				note, write = fmt.Sprintf("（有失败项 %d 个）", res.Transfer.FailFiles), lg.Warn
			}
			write(fmt.Sprintf("%s%s完成：成功 %d/%d 个文件%s，共 %s，耗时 %s",
				ip, message.ActionName(mode), res.Transfer.SuccessFiles, res.Transfer.TotalFiles,
				note, message.Bytes(res.Transfer.TotalBytes), seconds3(res.Cost)))
		case contract.ModePasswd:
			lg.Error(fmt.Sprintf("%s%s失败，耗时 %s", ip, message.LogName(mode), seconds3(res.Cost)))
		default:
			code := "无"
			if res.ExitCode != nil {
				code = strconv.Itoa(*res.ExitCode)
			}
			lg.Error(fmt.Sprintf("%s%s失败，退出码 %s，耗时 %s", ip, message.LogLabel(mode), code, seconds3(res.Cost)))
		}
	}

	// 三级：失败原因原文。连接失败那一步已经写过，这里补「连上了却没跑成」的原因。
	if res.Connected && res.ErrorText != "" {
		logMultiline(lg.Error, ip, "错误详情：", res.ErrorText)
	}

	// 三级半：中间步骤。日志要的是真实事实——哪一步、那条命令原文、退出码几；给人看的那一面
	// 不摊这些内部名（失败原因由报文说人话，见 `message.StepNote` 的头注释）。
	if note := message.StepNote(res.Steps); note != "" {
		lg.Warn(ip + note)
	}

	// 四级：输出明细。与「错误详情」逐字相同的输出不再重复写一遍。
	if res.Output != "" && !sameAsError(res) {
		logOutputBlock(lg.Warn, ip, res.Output, termPath)
	}

	// 五级：分类。
	lg.Info(ip + "分类: " + res.Category)
}

// suPasswordNote 日志里「已向 su 提交口令」那一行的措辞；账号取不到时只写口令这一句。
func suPasswordNote(suUser string) string {
	if strings.TrimSpace(suUser) == "" {
		return "已向 su 提交口令"
	}
	return "已向 su 提交口令（账号：" + suUser + "）"
}

// userNote 日志里「，用户 xxx」那一截；没给用户时给空串（不占位）。
func userNote(user string) string {
	if strings.TrimSpace(user) == "" {
		return ""
	}
	return "，用户 " + user
}

// successDetail 成功那一行的后半截。
//
// 命令与脚本、改密：「连接 0.029s，执行 0.003s」。传输类多两样——传了几个、共多少字节，
// 因为「成了」对传输是「几个文件都到位了」，不是「一条命令退了 0」。
func successDetail(res contract.NodeResult, mode contract.Mode) string {
	conn := fmt.Sprintf("连接 %s，", seconds3(res.ConnectCost))
	switch mode {
	case contract.ModeUpload, contract.ModeDownload:
		return fmt.Sprintf("%s%s %d/%d 个文件（%s），耗时 %s", conn,
			message.ActionName(mode), res.Transfer.SuccessFiles, res.Transfer.TotalFiles,
			message.Bytes(res.Transfer.TotalBytes), seconds3(res.Cost))
	default:
		return conn + message.ActionName(mode) + " " + seconds3(res.Cost)
	}
}

// authNote 日志里「，登录方式 xxx」那一截；没有答案时给空串（不占位）。
func authNote(authMethod string) string {
	if authMethod == "" {
		return ""
	}
	return "，登录方式 " + authMethod
}

// seconds3 耗时写成 `0.123s`（老版就是三位小数带单位）。
func seconds3(d time.Duration) string {
	return fmt.Sprintf("%.3fs", d.Seconds())
}

// logMultiline 把可能含多行的原文按行写入日志：首行接在 head 后面，续行缩进对齐，
// 每行都带节点前缀——既能按 IP 过滤，也保证每行时间戳齐全。
func logMultiline(fn func(...any), ip, head, text string) {
	lines := splitLines(text)
	if len(lines) == 0 {
		fn(ip + head)
		return
	}
	for i, ln := range lines {
		if i == 0 {
			fn(ip + head + truncateLine(ln))
			continue
		}
		fn(ip + "  " + truncateLine(ln))
	}
}

// logOutputBlock 把失败节点的输出明细按行写入日志（带行数抬头与上限）。
func logOutputBlock(fn func(...any), ip, output, termPath string) {
	lines := splitLines(output)
	if len(lines) == 0 {
		return
	}
	fn(fmt.Sprintf("%s输出明细（%d 行）：", ip, len(lines)))

	shown, rest := lines, 0
	if len(lines) > maxOutputLines {
		shown, rest = lines[:maxOutputLines], len(lines)-maxOutputLines
	}
	for _, ln := range shown {
		fn(ip + "  " + truncateLine(ln))
	}
	if rest > 0 {
		fn(fmt.Sprintf("%s  ……其余 %d 行省略（完整内容见 %s）", ip, rest, termPath))
	}
}

// sameAsError 输出明细与失败原因是否逐字相同（相同就不必再写一遍）。
func sameAsError(res contract.NodeResult) bool {
	if res.ErrorText == "" || res.Output == "" {
		return false
	}
	return strings.Join(splitLines(res.Output), "\n") == strings.Join(splitLines(res.ErrorText), "\n")
}

// splitLines 按行拆分并去掉空行：日志每行都已带前缀与时间戳，空行只会把版面拉稀。
//
// 传输明细首行那条 `total_files=…` 统计头也在这里剔掉——执行结果那一行已经报过同一组数，
// 而它属于 `terminal-output.txt` 与 xlsx，不该占日志的版面（老版 `splitLines` 同一处口径：
// 不分模式、不分位置，见到这个前缀就丢）。
func splitLines(text string) []string {
	raw := strings.Split(strings.ReplaceAll(text, "\r\n", "\n"), "\n")
	out := make([]string, 0, len(raw))
	for _, ln := range raw {
		ln = strings.TrimRight(ln, " \t\r")
		if strings.TrimSpace(ln) == "" || strings.HasPrefix(ln, "total_files=") {
			continue
		}
		out = append(out, ln)
	}
	return out
}

// truncateLine 单行超长时截断（超长行多为 JSON / base64 这类内容）。
func truncateLine(s string) string {
	if utf8.RuneCountInString(s) <= maxOutputLineLen {
		return s
	}
	return string([]rune(s)[:maxOutputLineLen]) + "…"
}
