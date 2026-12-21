package console

import (
	"bytes"
	"io"
	"os"
	"testing"
	"time"

	"sshfleet/internal/message"
)

// captureStdout 把标准输出临时接到管道上，交回读回内容的函数。
func captureStdout(t *testing.T, fn func()) string {
	t.Helper()
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatalf("起管道失败：%v", err)
	}
	old := os.Stdout
	os.Stdout = w
	fn()
	_ = w.Close()
	os.Stdout = old
	data, rerr := io.ReadAll(r)
	_ = r.Close()
	if rerr != nil {
		t.Fatalf("读回失败：%v", rerr)
	}
	return string(data)
}

// 挂上记录目标后，Print 的同一段字剥掉颜色码写进记录；屏幕那份保持原样。
func TestPrintRecordsStrippedCopy(t *testing.T) {
	var rec bytes.Buffer
	RecordTo(&rec)
	defer StopRecord()

	say := message.CancelLine()
	screen := captureStdout(t, func() { Print(say) })

	if screen != say.Text() {
		t.Errorf("屏幕应保持原样：want %q, got %q", say.Text(), screen)
	}
	if rec.String() != "操作已取消\n" {
		t.Errorf("记录应为剥掉颜色码的同一段字：got %q", rec.String())
	}
}

// 执行站走的 Writer 那条流不挂记录：写进去的字节不进记录。
func TestWriterOutputNotRecorded(t *testing.T) {
	var rec bytes.Buffer
	RecordTo(&rec)
	defer StopRecord()

	_ = captureStdout(t, func() {
		_, _ = io.WriteString(Writer(), "【192.0.2.10】 连接: 成功 - 0.123s\n")
	})

	if rec.Len() != 0 {
		t.Fatalf("Writer 的输出不该进记录：%q", rec.String())
	}
}

// RecordNote 只写记录、不上屏，控制符同样剥掉。
func TestRecordNoteWritesOnlyToRecord(t *testing.T) {
	var rec bytes.Buffer
	RecordTo(&rec)
	defer StopRecord()

	at := time.Date(2026, 12, 21, 10, 30, 0, 0, time.Local)
	screen := captureStdout(t, func() {
		RecordNote(message.ScreenRecordStart(at))
		RecordNote(message.ScreenRecordOutputNote("history/x/terminal-output.txt", "terminal-output.xlsx"))
	})

	if screen != "" {
		t.Fatalf("RecordNote 不该上屏：%q", screen)
	}
	want := "──── 2026-12-21 10:30:00 开始 ────\n" +
		"（执行站的逐台结果、命令输出与进度面板不记在本文件：见 history/x/terminal-output.txt 与 terminal-output.xlsx）\n"
	if rec.String() != want {
		t.Fatalf("记录内容不对：want %q, got %q", want, rec.String())
	}
}

// 摘掉记录目标后，Print 不再写记录。
func TestStopRecordStopsWriting(t *testing.T) {
	var rec bytes.Buffer
	RecordTo(&rec)
	StopRecord()

	_ = captureStdout(t, func() { Print(message.CancelLine()) })

	if rec.Len() != 0 {
		t.Fatalf("停止后不该再写记录：%q", rec.String())
	}
}
