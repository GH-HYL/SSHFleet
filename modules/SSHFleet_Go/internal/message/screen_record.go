package message

// 终端屏幕记录里的时间行与执行站去向说明行：只写进记录文件、不上屏，字仍由本包一处成形。

import "time"

// ScreenRecordStart 是记录开头的开始时间行。
func ScreenRecordStart(now time.Time) Line { return screenTimeLine(now, "开始") }

// ScreenRecordConfirmed 是确认通过后的确认执行时间行。
func ScreenRecordConfirmed(now time.Time) Line { return screenTimeLine(now, "确认执行") }

// ScreenRecordSummary 是汇总完成后的收尾时间行。
func ScreenRecordSummary(now time.Time) Line { return screenTimeLine(now, "汇总完成") }

// screenTimeLine 是时间行的统一版式：前后各四个横线夹住「时间 事件」。
func screenTimeLine(now time.Time, event string) Line {
	return Line{s: "──── " + now.Format("2006-01-02 15:04:05") + " " + event + " ────\n"}
}

// ScreenRecordOutputNote 说明执行站的逐台结果、命令输出与进度面板不进屏幕记录、去哪看。
func ScreenRecordOutputNote(terminalPath, xlsxName string) Line {
	return Line{s: "（执行站的逐台结果、命令输出与进度面板不记在本文件：见 " + terminalPath + " 与 " + xlsxName + "）\n"}
}
