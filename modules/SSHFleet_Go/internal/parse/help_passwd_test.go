package parse

import (
	"strings"
	"testing"
)

// 帮助里 --change-password 是裸开关，示例不带值，说明指向清单第 5 列。
func TestHelpChangePasswordBare(t *testing.T) {
	writeTempConfig(t)
	cfg, err := load()
	if err != nil {
		t.Fatalf("读随包配置失败：%v", err)
	}
	got := helpScreenText("PROG", "TEST", cfg.Execution)
	if !strings.Contains(got, "PROG -f nodes.csv --change-password\n") {
		t.Fatalf("示例不是裸开关：\n%s", got)
	}
	if strings.Contains(got, `--change-password "`) {
		t.Fatalf("帮助示例还带着新密码值：\n%s", got)
	}
	if !strings.Contains(got, "清单第 5 列写的各自新密码") {
		t.Fatalf("帮助说明没指向清单第 5 列：\n%s", got)
	}
}
