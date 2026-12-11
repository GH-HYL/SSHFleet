package execute

// `--su` 配 `-a` 那一支的钩子：口令只发一次。
//
// 这是上一轮口令泄漏的根：第一字节与兜底计时器各发一次，第二条落在 su 已经恢复回显的
// 终端上，口令被打进输出（ADR-0076 复审）。

import (
	"testing"
	"time"

	"sshfleet2/internal/contract"
)

// countSendEvents 数事件通道里现成的发送事件，顺手把口令那几条认出来。
func countSendEvents(h *suAnswerHook) (all int, password int) {
	for {
		select {
		case ev := <-h.Events():
			if ev.kind != eventSend {
				continue
			}
			all++
			if ev.text == "s3cret" {
				password++
			}
		default:
			return all, password
		}
	}
}

// TestSuAnswerHookSendsPasswordOnce 第一字节与兜底计时器只许合起来发一次口令。
func TestSuAnswerHookSendsPasswordOnce(t *testing.T) {
	old := suPasswordBlindDelay
	suPasswordBlindDelay = 5 * time.Millisecond
	defer func() { suPasswordBlindDelay = old }()

	h := newSuAnswerHook(&lockedBuffer{}, &contract.Plan{}, nil, "s3cret")
	h.startBlindTimer()

	// 第一字节先到：口令从这条路发出去。
	if _, err := h.Write([]byte("Password: ")); err != nil {
		t.Fatalf("写钩子不该失败：%v", err)
	}
	// 再等过兜底那一点时间，让计时器那一支也跑到：它不该再发第二条。
	time.Sleep(30 * time.Millisecond)
	h.Flush()

	all, password := countSendEvents(h)
	if password != 1 {
		t.Fatalf("口令应当只发一次，实际 %d 次（事件共 %d 条）", password, all)
	}
}

// TestSuAnswerHookSendsPasswordWhenSilent 一直没有输出时，兜底那一支照样把口令发出去：
// su 不吭声（慢速 PAM）时不能干等到执行超时。
func TestSuAnswerHookSendsPasswordWhenSilent(t *testing.T) {
	old := suPasswordBlindDelay
	suPasswordBlindDelay = 5 * time.Millisecond
	defer func() { suPasswordBlindDelay = old }()

	h := newSuAnswerHook(&lockedBuffer{}, &contract.Plan{}, nil, "s3cret")
	h.startBlindTimer()
	time.Sleep(30 * time.Millisecond)
	h.Flush()

	if _, password := countSendEvents(h); password != 1 {
		t.Fatalf("一个字都没输出时，兜底该发一次口令，实际 %d 次", password)
	}
}

// 空口令不发：宁可让 su 自己报认证失败，也不往它嘴里灌一个空行。
func TestSuAnswerHookSkipsEmptyPassword(t *testing.T) {
	h := newSuAnswerHook(&lockedBuffer{}, &contract.Plan{}, nil, "")
	if _, err := h.Write([]byte("Password: ")); err != nil {
		t.Fatalf("写钩子不该失败：%v", err)
	}
	h.Flush()

	if all, _ := countSendEvents(h); all != 0 {
		t.Fatalf("空口令不该发任何东西，实际 %d 条", all)
	}
}
