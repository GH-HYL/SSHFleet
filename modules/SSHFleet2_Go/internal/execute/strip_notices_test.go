package execute

// 工具自己打在合并流上的那几样不该上屏：两行落点通知与载荷标记。
//
// 它们只回答维护者的问题（某台为什么慢、某台为什么没落地）与「文件写好没有」，
// 写进输出就跟着进归档、报告与分类匹配面（ADR-0075 决定 3、5）。

import (
	"strings"
	"testing"

	"sshfleet2/internal/contract"
)

func TestStripToolNotices(t *testing.T) {
	tmpNotice := "\x1eSSHFLEET.DIR.TMP\x1e"
	noneNotice := "\x1eSSHFLEET.DIR.NONE\x1e"
	marker := "\x1eSSHFLEET.SU.GO\x1e"

	cases := []struct {
		name       string
		raw        string
		expect     bool
		want       string
		wantDir    contract.PayloadDir
		wantLanded bool
	}{
		{
			name:       "标记剥掉、输出原样",
			raw:        marker + "\r\nhello\r\n",
			expect:     true,
			want:       "hello\r\n",
			wantLanded: true,
		},
		{
			name:       "没有标记就是没落盘",
			raw:        "hello\r\n",
			expect:     true,
			want:       "hello\r\n",
			wantLanded: false,
		},
		{
			name:       "落到 /tmp 那一行整行摘掉",
			raw:        tmpNotice + "\r\n" + marker + "\r\nhi\r\n",
			expect:     true,
			want:       "hi\r\n",
			wantDir:    contract.PayloadDirTmp,
			wantLanded: true,
		},
		{
			name:    "两个目录都不可写：那一行也摘掉，落点记成「哪都没落下」",
			raw:     noneNotice + "\r\nhi\r\n",
			expect:  true,
			want:    "hi\r\n",
			wantDir: contract.PayloadDirNone,
		},
		{
			name:       "--no-shell 不等标记",
			raw:        "hi\r\n",
			expect:     false,
			want:       "hi\r\n",
			wantLanded: true,
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got, dir, landed := stripToolNotices(c.raw, c.expect)
			if got != c.want {
				t.Fatalf("输出不对：得到 %q，想要 %q", got, c.want)
			}
			if dir != c.wantDir {
				t.Fatalf("「脚本落在哪」这一格不对：得到 %q，想要 %q", dir, c.wantDir)
			}
			if landed != c.wantLanded {
				t.Fatalf("「正文落盘」这一格不对：得到 %v，想要 %v", landed, c.wantLanded)
			}
			if strings.Contains(got, marker) || strings.Contains(got, tmpNotice) || strings.Contains(got, noneNotice) {
				t.Fatalf("剥完还留着工具自己的标记：%q", got)
			}
		})
	}
}

// OSC 3008：目标机的 pam_systemd 开会话时写在终端上的那一段，认它收尾是 ST 还是 BEL 两种都算。
func TestStripTerminalContext(t *testing.T) {
	start := "\x1b]3008;start=0123;user=sa;comm=su;targetuser=saok;type=session"
	cases := []struct {
		name string
		in   string
		want string
	}{
		{"ST 收尾", start + "\x1b\\hello", "hello"},
		{"BEL 收尾", start + "\x07hello", "hello"},
		{"收尾那一行", "hi\x1b]3008;end=0123\x1b\\", "hi"},
		{"一段里两处", start + "\x1b\\mid" + start + "\x1b\\tail", "midtail"},
		{"首行就是它", start + "\x1b\\是否继续 yes/no: yes", "是否继续 yes/no: yes"},
		{"没有就原样", "plain output", "plain output"},
		{"别的 OSC 不动", "\x1b]0;title\x07hello", "\x1b]0;title\x07hello"},
		{"截断的那一段留着", "hi" + start, "hi" + start},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			if got := stripTerminalContext(c.in); got != c.want {
				t.Fatalf("得到 %q，想要 %q", got, c.want)
			}
		})
	}
}
