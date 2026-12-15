package execute

// 传输（上传与下载）共用的那几件：环节名、报文的拼法、空间预检、回滚陈述。
//
// 环节名与报文格式照老版 `ssh/stages.go`：判定层按这些字符串认分类，改名等于让那一类
// 失败落到「未归类」。写法纪律同报文那一条——只陈述「哪一步、什么现象」，不下结论。

import (
	"errors"
	"fmt"
	"strconv"
	"strings"

	"sshfleet2/internal/message"

	"github.com/pkg/sftp"
)

// 传输一摊的环节名。
const (
	transferClientFailed      = "client_failed"      // SFTP 子系统建不起来
	transferRemoteMissing     = "remote_missing"     // 远程路径在目标机上不存在
	transferRemoteNotDir      = "remote_not_dir"     // 上传目标不是目录
	transferRemoteUnreachable = "remote_unreachable" // 远程路径访问不了
	transferListFailed        = "list_failed"        // 枚举远程文件失败
	transferNoFiles           = "no_files"           // 路径下没有可传的文件
	transferLocalUnreadable   = "local_unreadable"   // 本地文件不存在或读不了
	transferLocalDirFailed    = "local_dir_failed"   // 本机建落地目录失败
	transferRemoteFileFailed  = "remote_file_failed" // 远端建目录 / 建文件 / 写文件失败
	transferLocalFileFailed   = "local_file_failed"  // 下载侧建本地文件 / 写本地失败
	transferRemoteExists      = "remote_exists"      // 目标机上已有同名文件
	transferTargetSpaceShort  = "target_space_short" // 目标目录所在分区的可用量或 inode 不够
	transferRootSpaceShort    = "root_space_short"   // 根分区 / 的可用量或 inode 不够
	transferSizeMismatch      = "size_mismatch"      // 写完核大小不一致
	transferRolledBack        = "rolled_back"        // 上传失败后，本次写进去的文件已清干净
	transferRollbackPartial   = "rollback_partial"   // 回滚没清干净：还剩哪些路径
	transferTimeout           = "timeout"            // 传输到点，目标机上没有本次留下的东西
	transferTimeoutLeft       = "timeout_left"       // 传输到点，目标机上还留着哪些路径
	transferPartialLeft       = "partial_left"       // 写到一半的文件没删掉（上传，远端）
	transferLocalPartialLeft  = "local_partial_left" // 写到一半的文件没删掉（下载，本机）
)

// abort 一摊的环节名：被中断。两个方向各一句——连上之前被打断与连上之后被打断，
// 排查时问的不是同一件事。
const (
	abortCanceled        = "canceled"         // 会话建立之后被中断
	abortConnectCanceled = "connect_canceled" // 建连途中被中断
)

// appendText 把一段报文追加进报错原文那一格（空的那段不加）。
//
// 顺序固定为**原文在前、报文在后**：原文是权威原文，报文是对这次收尾的陈述。
// 谁都不覆盖谁——盖掉就是吞信息。
func appendText(existing, msg string) string {
	msg = strings.TrimRight(msg, "\n")
	if msg == "" {
		return existing
	}
	existing = strings.TrimRight(existing, "\n")
	if existing == "" {
		return msg
	}
	return existing + "\n" + msg
}

// transferError 一条传输失败：给使用者看的那句，外加原始错误。
//
// 原始错误要留着：判「重来一次有没有意义」看的是 SFTP 状态码，不是那句话的措辞。
type transferError struct {
	text string
	err  error
}

func (e *transferError) Error() string { return e.text }

// Unwrap 让上层能用 `errors.As` 摸到库给的那个状态错误。
func (e *transferError) Unwrap() error { return e.err }

// transferFail 把一次远端失败编成报文，原始错误挂在里面。
func transferFail(stage string, err error) error {
	return &transferError{text: msg(envTransfer, stage, err.Error()), err: err}
}

// permanentError 标注「重来一次还是同一个结果」的失败：本机读不了、本机建不了文件。
//
// 只影响要不要重试，不影响报文——Error() 原样交回里面那句。
type permanentError struct{ err error }

func (e *permanentError) Error() string { return e.err.Error() }

func (e *permanentError) Unwrap() error { return e.err }

// noRetry 把一条失败标成不必重试。
func noRetry(err error) error { return &permanentError{err: err} }

// sizeMismatchMessage 写完核大小不符那句：两个数，不带结论。
func sizeMismatchMessage(local, remote int64) string {
	return msg(envTransfer, transferSizeMismatch, fmt.Sprintf("local %d bytes, remote %d bytes", local, remote))
}

// retryableTransferError 这个失败重来一次有没有意义（ADR-0063 决定 10）。
//
// 按 SFTP 状态码判，不按文案判：没有权限、文件不存在、操作不支持这三类，重试只是把
// 同一个结果再等一遍。目标盘满认不出状态码（协议 v3 只有笼统的 failure），由上层那次
// 空间探测负责挡掉。
func retryableTransferError(err error) bool {
	var perm *permanentError
	if errors.As(err, &perm) {
		return false
	}
	var status *sftp.StatusError
	if !errors.As(err, &status) {
		return true
	}
	switch status.Code {
	case uint32(sftp.ErrSSHFxNoSuchFile), uint32(sftp.ErrSSHFxPermissionDenied), uint32(sftp.ErrSSHFxOpUnsupported):
		return false
	}
	return true
}

// openFailureText 开传输通道失败时进报错原文的那句。
//
// 提权探测那几种失败自己就是报文（探不到、sudo 拒绝）；库给的原始错误才需要补上环节名。
func openFailureText(err error) string {
	reason := err.Error()
	if isMessage(reason) {
		return reason
	}
	return msg(envTransfer, transferClientFailed, reason)
}

// removedSentence 「删了几个、还留着哪些」那句正文。
//
// 回滚与超时两块报文共用这一处：格式串与清单分隔符都只有一份，改措辞不必记两个地方。
func removedSentence(removed, total int, left []string) string {
	s := fmt.Sprintf("%d of %d written files removed", removed, total)
	if len(left) == 0 {
		return s
	}
	return s + ", left: " + strings.Join(left, " ")
}

// rollbackMessage 上传回滚之后那句陈述。
//
// 三种情形都说话——删干净了也要说，使用者在下次撞上「远程文件已存在」时要能回头看出
// 上次到底清没清。零个文件被写过时返回空串：那时目标机本来就没留下东西。
func rollbackMessage(written, removed int, left []string) string {
	if written == 0 {
		return ""
	}
	stage := transferRolledBack
	if len(left) > 0 {
		stage = transferRollbackPartial
	}
	return msg(envTransfer, stage, removedSentence(removed, written, left))
}

// partialLeft 上传侧「半成品没删掉」那句。
func partialLeft(paths []string) string {
	if len(paths) == 0 {
		return ""
	}
	return msg(envTransfer, transferPartialLeft, "half-written file left: "+strings.Join(paths, ", "))
}

// localPartialLeft 下载侧的同一条陈述。
func localPartialLeft(paths []string) string {
	if len(paths) == 0 {
		return ""
	}
	return msg(envTransfer, transferLocalPartialLeft, "half-written file left: "+strings.Join(paths, ", "))
}

// timeoutNoLeft 传输到点，目标机上没有本次留下的东西。
func timeoutNoLeft(secs int) string {
	return msg(envTransfer, transferTimeout, fmt.Sprintf("%ds exceeded; no file left", secs))
}

// timeoutLeftNotAttempted 传输到点、来不及清理：报全，不假装删过。
func timeoutLeftNotAttempted(left []string) string {
	return msg(envTransfer, transferTimeoutLeft, "cleanup not attempted, left: "+strings.Join(left, " "))
}

// timeoutLeft 传输到点、清理跑过但没删干净：删了几个、还留着哪些。
func timeoutLeft(removed, total int, left []string) string {
	return msg(envTransfer, transferTimeoutLeft, removedSentence(removed, total, left))
}

// dedupePaths 残留清单按路径去重：单文件重试期间到点会把同一个路径交上来两遍。
func dedupePaths(groups ...[]string) []string {
	seen := make(map[string]bool)
	var out []string
	for _, g := range groups {
		for _, p := range g {
			if p == "" || seen[p] {
				continue
			}
			seen[p] = true
			out = append(out, p)
		}
	}
	return out
}

// —— 空间预检（ADR-0026、ADR-0081） ——

// spaceInfo 一次测量拿到的分区余量：可写字节与空闲 inode。
//
// inodesKnown 为 false 表示服务端没报 inode 数（例如某些文件系统的 Files 为 0），
// 这时只判字节、不拿 0 当成 inode 耗尽。
type spaceInfo struct {
	availBytes  int64
	freeInodes  int64
	inodesKnown bool
}

// spaceNeed 本次要写的量：总字节与还要建的文件数。
type spaceNeed struct {
	bytes  int64
	inodes int64
}

// spaceShort 问一次某个分区：字节或 inode 装不下就给出该发的那条报文，够就一个字都不说。
//
// stage 决定报文前缀（目标分区或根分区）；只有目标分区这一侧参与常规预检与失败复测，
// 根分区只在 SFTP 通道没建起来时由命令通道量（见 channelSpaceShort）。
// beforeWrite 区分两种场景：预检（一个文件都没写，报文里要声明这一点）与失败后再查
// （已经写过——探测发生在回滚之前，那时文件还在，只说还差多少）。
func spaceShort(probe func(string, bool) (spaceInfo, bool), stage, remotePath string, asRoot bool, need spaceNeed, beforeWrite bool) string {
	info, ok := probe(remotePath, asRoot)
	if !ok {
		return ""
	}
	return spaceShortInfo(info, stage, remotePath, need, beforeWrite)
}

// spaceShortInfo 按一次测量结果决定要不要发报文；先判字节，再判 inode。
func spaceShortInfo(info spaceInfo, stage, remotePath string, need spaceNeed, beforeWrite bool) string {
	if need.bytes > 0 && info.availBytes < need.bytes {
		return msg(envTransfer, stage, spaceShortDetail(remotePath, info.availBytes, need.bytes, beforeWrite))
	}
	if need.inodes > 0 && info.inodesKnown && info.freeInodes < need.inodes {
		return msg(envTransfer, stage, inodeShortDetail(remotePath, info.freeInodes, need.inodes, beforeWrite))
	}
	return ""
}

// trimSpacePath 去掉目标路径尾部的 "/"：-p /opt/ 那种写法在报文里别写成 "/opt/:"。
func trimSpacePath(p string) string {
	if trimmed := strings.TrimRight(p, "/"); trimmed != "" {
		return trimmed
	}
	return p
}

// shortageDetail 报文正文骨架：路径 + 两个数（执行侧只陈述事实）。
//
// 字节与 inode 共用这一处：avail 形如「51.33 MB」或「0 inodes」，need 形如「70 MB」或「1」；
// left 是失败后再量时那个尾（left to send／left to create），预检时统一写 no file written。
func shortageDetail(p, avail, need, left string, beforeWrite bool) string {
	p = trimSpacePath(p)
	if beforeWrite {
		return fmt.Sprintf("%s: %s available, %s needed; no file written", p, avail, need)
	}
	return fmt.Sprintf("%s: %s available, %s %s", p, avail, need, left)
}

// spaceShortDetail 报文正文：路径 + 字节两个数。
func spaceShortDetail(p string, avail, need int64, beforeWrite bool) string {
	return shortageDetail(p, message.BytesExact(avail), message.BytesExact(need), "left to send", beforeWrite)
}

// inodeShortDetail 报文正文：路径 + inode 两个数。与字节不足共用一个骨架与同一个分类。
func inodeShortDetail(p string, free, need int64, beforeWrite bool) string {
	return shortageDetail(p,
		strconv.FormatInt(free, 10)+" inodes", strconv.FormatInt(need, 10), "left to create", beforeWrite)
}

// sftpAvail 问一次某条路径所在分区还能用多少字节与 inode；探不出来就返回 false。
//
// 取哪个字段由「谁在写」决定：以 root 写时 root 能用保留块（Bfree）与 Ffree，
// 普通账号只能用 Bavail 与 Favail。块大小按 Frsize 算，有的实现只填 Bsize 时退回它。
func sftpAvail(client *sftpConn, p string, asRoot bool) (spaceInfo, bool) {
	st, err := client.StatVFS(p)
	if err != nil {
		return spaceInfo{}, false
	}
	unit := st.Frsize
	if unit == 0 {
		unit = st.Bsize
	}
	blocks := st.Bavail
	inodes := st.Favail
	if asRoot {
		blocks = st.Bfree
		inodes = st.Ffree
	}
	return spaceInfo{
		availBytes:  int64(blocks) * int64(unit),
		freeInodes:  int64(inodes),
		inodesKnown: st.Files > 0,
	}, true
}

// sftpProbe 把这条连接的探测包成 spaceShort 要的函数值。
func sftpProbe(client *sftpConn) func(string, bool) (spaceInfo, bool) {
	return func(p string, asRoot bool) (spaceInfo, bool) { return sftpAvail(client, p, asRoot) }
}

// buildTransferOutput 传输明细文本：头部统计 + 逐文件行。
//
// 逐文件行只剩「出过事的那几个」——失败与符号链接跳过；逐个成功不再逐行列出。
func buildTransferOutput(total, success, failed int, lines []string) string {
	header := fmt.Sprintf("total_files=%d, success_files=%d, failed_files=%d", total, success, failed)
	if len(lines) == 0 {
		return header
	}
	return header + "\n" + strings.Join(lines, "\n")
}

// fileEntry 一次传输里的一个文件（上传用本机路径、下载用远端相对路径，字段各取所需）。
type fileEntry struct {
	Path string // 本机路径（上传侧读它）
	Rel  string // 相对路径（上传：相对上传根；下载：相对下载根，POSIX 斜杠）
	Size int64
}
