package execute

// SFTP 通道没建起来时的空间测量（ADR-0081）。
//
// 这时没法走 SFTP 的 `statvfs`，只能挂在同一条 SSH 连接上另开命令通道量。取数优先用
// `stat -f -c`：一行三个数字，不依赖表格列宽，也不会被设备名折行拆开。没有 GNU stat
// 的机器退回 `df`，但只认数据行里的纯数字 token——设备名折行、挂载点带空格都不影响
// 取到第 3 个纯数字（块可用量或可用 inode）。量不到一律返回 false，不猜数。

import (
	"strconv"
	"strings"

	"sshfleet2/internal/criterion"
)

// channelSpaceShort 在 SFTP 通道没建起来时量一次：先看根分区，再看目标路径。
//
// 根分区不够归「根目录已满」；根分区够或量不到时再看目标路径，不够归「目标磁盘已满」；
// 两侧都不够或量不到时返回空串，让既有通道失败分类兜底。
func (c *client) channelSpaceShort(clock *transferClock, target string, useSudo bool, need spaceNeed) (string, armEnd) {
	rootInfo, ok, end := c.shellSpace(clock, "/", useSudo)
	if !end.ran() {
		return "", end
	}
	if ok {
		if m := spaceShortInfo(rootInfo, transferRootSpaceShort, "/", need, true); m != "" {
			return m, armRan
		}
	}
	if target != "/" {
		targetInfo, ok, end := c.shellSpace(clock, target, useSudo)
		if !end.ran() {
			return "", end
		}
		if ok {
			if m := spaceShortInfo(targetInfo, transferTargetSpaceShort, target, need, true); m != "" {
				return m, armRan
			}
		}
	}
	return "", armRan
}

// shellSpace 经命令通道量一条路径所在分区；量不到就返回 false。
//
// useSudo 时先按 root 口径试（sudo -n + 空闲块总数），sudo 起不来再退回登录用户口径；
// 普通上传只试登录用户口径。stat 失败（非 GNU 工具链）时退回 df。
func (c *client) shellSpace(clock *transferClock, p string, useSudo bool) (spaceInfo, bool, armEnd) {
	modes := []bool{false}
	if useSudo {
		modes = []bool{true, false}
	}
	quotedPath := criterion.SingleQuoted(p)
	for _, asRoot := range modes {
		wrap := func(cmd string) string {
			if asRoot {
				return sudoShell(cmd)
			}
			return cmd
		}

		out, ok, end := c.runSpaceProbe(clock, wrap(statSpaceCommand(asRoot, p)))
		if !end.ran() {
			return spaceInfo{}, false, end
		}
		if ok {
			if info, parsed := parseStatFS(out); parsed {
				return info, true, armRan
			}
		}

		var blockOut string
		var blockOK bool
		for _, cmd := range []string{
			dfSpaceCommand("-Pk", quotedPath),
			dfSpaceCommand("-k", quotedPath),
		} {
			out, ok, end = c.runSpaceProbe(clock, wrap(cmd))
			if !end.ran() {
				return spaceInfo{}, false, end
			}
			if ok {
				blockOut, blockOK = out, true
				break
			}
		}
		if !blockOK {
			continue
		}
		avail, ok := parseDFBlocks(blockOut)
		if !ok {
			continue
		}
		info := spaceInfo{availBytes: avail}
		for _, cmd := range []string{
			dfSpaceCommand("-Pi", quotedPath),
			dfSpaceCommand("-k -i", quotedPath),
		} {
			out, ok, end = c.runSpaceProbe(clock, wrap(cmd))
			if !end.ran() {
				return spaceInfo{}, false, end
			}
			if !ok {
				continue
			}
			if free, known, parsed := parseDFInodes(out); parsed {
				info.freeInodes, info.inodesKnown = free, known
				break
			}
		}
		return info, true, armRan
	}
	return spaceInfo{}, false, armRan
}

// runSpaceProbe 跑一条测量命令；通道没跑起来、命令非 0 都算这一次没量到。
func (c *client) runSpaceProbe(clock *transferClock, command string) (string, bool, armEnd) {
	out, err, end := c.execArmed(clock, command, true)
	if !end.ran() {
		return "", false, end
	}
	if err != nil {
		return "", false, armRan
	}
	return out, true, armRan
}

// statSpaceCommand 拼 stat -f 命令：root 口径取 %f（f_bfree），普通账号取 %a（f_bavail）。
//
// 输出四个空格分隔的整数：可用块数、基本块大小、总 inode 数、空闲 inode 数。
func statSpaceCommand(asRoot bool, p string) string {
	blocks := "%a"
	if asRoot {
		blocks = "%f"
	}
	format := blocks + " %S %c %d"
	return "stat -f -c " + criterion.SingleQuoted(format) + " -- " + criterion.SingleQuoted(p)
}

// dfSpaceCommand 拼一条 df 测量命令：统一带 LC_ALL=C 与 `--`，路径由调用方定好引号。
//
// -P 不支持时的回退（-k／-k -i）走同一个拼法，`LC_ALL`、`--` 与路径只在这里拼一次。
func dfSpaceCommand(flags, quotedPath string) string {
	return "LC_ALL=C df " + flags + " -- " + quotedPath
}

// parseStatFS 解析 stat -f 的四列输出；总 inode 为 0 视为服务端不报 inode，跳过 inode 判断。
func parseStatFS(out string) (spaceInfo, bool) {
	fields := strings.Fields(out)
	if len(fields) < 4 {
		return spaceInfo{}, false
	}
	availBlocks, err := strconv.ParseInt(fields[0], 10, 64)
	if err != nil || availBlocks < 0 {
		return spaceInfo{}, false
	}
	unit, err := strconv.ParseInt(fields[1], 10, 64)
	if err != nil || unit <= 0 {
		return spaceInfo{}, false
	}
	totalInodes, err := strconv.ParseInt(fields[2], 10, 64)
	if err != nil || totalInodes < 0 {
		return spaceInfo{}, false
	}
	freeInodes, err := strconv.ParseInt(fields[3], 10, 64)
	if err != nil || freeInodes < 0 {
		return spaceInfo{}, false
	}
	return spaceInfo{
		availBytes:  availBlocks * unit,
		freeInodes:  freeInodes,
		inodesKnown: totalInodes > 0,
	}, true
}

// dfNumbers 取 df 输出数据行里的纯数字 token。
//
// 不按列位置、不按固定行：设备名超过列宽时会被拆到上一行，数值行仍然只有纯数字；
// 挂载点里带空格也只会多出非纯数字 token。第一行是表头，跳过。
func dfNumbers(out string) []int64 {
	lines := strings.Split(out, "\n")
	skippedHeader := false
	var vals []int64
	for _, raw := range lines {
		line := strings.TrimSpace(raw)
		if line == "" {
			continue
		}
		if !skippedHeader {
			skippedHeader = true
			continue
		}
		for _, field := range strings.Fields(line) {
			if !criterion.AllDigits(field) {
				continue
			}
			if v, err := strconv.ParseInt(field, 10, 64); err == nil {
				vals = append(vals, v)
			}
		}
	}
	return vals
}

// parseDFBlocks 取 df -Pk／df -k 的第 3 个纯数字（Available，1024 字节块）并换成字节。
func parseDFBlocks(out string) (int64, bool) {
	vals := dfNumbers(out)
	if len(vals) < 3 || vals[2] < 0 {
		return 0, false
	}
	return vals[2] * 1024, true
}

// parseDFInodes 取 df -Pi／df -k -i 的第 3 个纯数字（IFree）；第 1 个（Inodes）为 0 表示不报 inode。
func parseDFInodes(out string) (free int64, known bool, ok bool) {
	vals := dfNumbers(out)
	if len(vals) < 3 || vals[2] < 0 {
		return 0, false, false
	}
	return vals[2], vals[0] > 0, true
}
