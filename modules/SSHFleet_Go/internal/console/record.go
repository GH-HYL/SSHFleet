package console

// 终端屏幕记录：把 Print 出去的字（剥掉控制符）另写一份到记录目标，并允许塔尖在关键
// 节点只往记录里补一行（时间行、说明行）。
//
// 记录目标由塔尖设置、退出时停止；只有 Print 与 RecordNote 碰它，受同一把锁罩着，
// 保证记录里的先后与屏幕一致。`Writer()` 那条流不经过这里——执行站的逐台结果、
// 命令输出与进度面板因此不进记录。

import (
	"io"
	"strings"
	"sync"

	"sshfleet/internal/message"
)

var (
	recMu sync.Mutex
	recW  io.Writer
)

// RecordTo 把终端文字出口挂到 w 上：之后 Print 的同一段字剥掉控制符再写一份给 w。
// w 为 nil 等同于 StopRecord。
func RecordTo(w io.Writer) {
	recMu.Lock()
	recW = w
	recMu.Unlock()
}

// StopRecord 摘掉记录目标；幂等。
func StopRecord() {
	RecordTo(nil)
}

// RecordNote 只往记录里写一段字、不上屏，用于关键节点的时间行与说明行。
// 与 Print 一样只收 message 造得出来的那一型；没有记录目标时是空动作。
func RecordNote(l message.Line) {
	writeRecord(l.Text())
}

// record 把 Print 出去的一段字剥掉控制符后写进记录。
func record(s string) {
	writeRecord(s)
}

// writeRecord 是记录文件唯一的写入口：加锁、判空、剥控制符后写进去。
func writeRecord(s string) {
	recMu.Lock()
	defer recMu.Unlock()
	if recW == nil {
		return
	}
	_, _ = io.WriteString(recW, cleanForRecord(s))
}

// cleanForRecord 把一段要进记录文件的字整成纯文本：剥掉 ANSI 转义，去掉除换行与
// 制表以外的控制字符（回车一并丢掉，CRLF 因此落成 LF）。
func cleanForRecord(s string) string {
	s = stripANSI(s)
	var b strings.Builder
	b.Grow(len(s))
	for _, r := range s {
		switch {
		case r == '\n' || r == '\t':
			b.WriteRune(r)
		case r < 0x20 || r == 0x7f || (r >= 0x80 && r <= 0x9f):
			// 其余控制字符不进纯文本
		default:
			b.WriteRune(r)
		}
	}
	return b.String()
}
