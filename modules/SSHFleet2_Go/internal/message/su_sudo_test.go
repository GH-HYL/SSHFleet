package message

import (
	"strings"
	"testing"
)

// 配置 sudo 撞 --su 那一段话：说清 su 会让 sudo 失效，措辞不写与 su 不符的登录用户/不含 sudo。
func TestSuOverridesSudoWording(t *testing.T) {
	notice := SuOverridesSudoNotice().Text()
	for _, want := range []string{"--su", "execution.sudo = true", "sudo 失效"} {
		if !strings.Contains(notice, want) {
			t.Fatalf("提示缺 %q：%s", want, notice)
		}
	}
	for _, banned := range []string{"登录用户", "不含 sudo"} {
		if strings.Contains(notice, banned) {
			t.Fatalf("提示里不能出现 %q：%s", banned, notice)
		}
	}
	if !strings.Contains(SuOverridesSudoPrompt().Text(), "继续执行") {
		t.Fatalf("问句不对：%s", SuOverridesSudoPrompt().Text())
	}
	trace := SuOverridesSudoTrace().Text()
	if !strings.Contains(trace, "su 会让配置 execution.sudo 的 sudo 失效") {
		t.Fatalf("留痕不对：%s", trace)
	}
	for _, banned := range []string{"登录用户", "不含 sudo"} {
		if strings.Contains(trace, banned) {
			t.Fatalf("留痕里不能出现 %q：%s", banned, trace)
		}
	}
}
