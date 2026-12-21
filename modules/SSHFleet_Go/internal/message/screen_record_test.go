package message

import (
	"testing"
	"time"
)

// 时间行与说明行的版式按规格写死，期望值是字面量。
func TestScreenRecordLines(t *testing.T) {
	at := time.Date(2026, 12, 21, 10, 30, 1, 0, time.Local)
	cases := []struct {
		name string
		got  string
		want string
	}{
		{"开始", ScreenRecordStart(at).Text(), "──── 2026-12-21 10:30:01 开始 ────\n"},
		{"确认执行", ScreenRecordConfirmed(at).Text(), "──── 2026-12-21 10:30:01 确认执行 ────\n"},
		{"汇总完成", ScreenRecordSummary(at).Text(), "──── 2026-12-21 10:30:01 汇总完成 ────\n"},
		{"说明", ScreenRecordOutputNote("history/2026-12-21_10-30-00_command_id/terminal-output.txt", "terminal-output.xlsx").Text(),
			"（执行站的逐台结果、命令输出与进度面板不记在本文件：见 history/2026-12-21_10-30-00_command_id/terminal-output.txt 与 terminal-output.xlsx）\n"},
	}
	for _, c := range cases {
		if c.got != c.want {
			t.Errorf("%s 版式不对\n got=%q\nwant=%q", c.name, c.got, c.want)
		}
	}
}
