package execute

// 工具自己打在合并流上的两样不该上屏：`/tmp` 兜底通知与载荷标记。
//
// 它们只回答维护者的问题（某台为什么慢）与「文件写好没有」，写进输出就跟着进归档、
// 报告与分类匹配面（ADR-0075 决定 3、5）。

import (
	"strings"
	"testing"
)

func TestStripToolNotices(t *testing.T) {
	notice := "\x1eSSHFLEET.DIR.TMP\x1e"
	marker := "\x1eSSHFLEET.SU.GO\x1e"

	cases := []struct {
		name       string
		raw        string
		expect     bool
		want       string
		wantTmp    bool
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
			raw:        notice + "\r\n" + marker + "\r\nhi\r\n",
			expect:     true,
			want:       "hi\r\n",
			wantTmp:    true,
			wantLanded: true,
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
			got, tmp, landed := stripToolNotices(c.raw, c.expect)
			if got != c.want {
				t.Fatalf("输出不对：得到 %q，想要 %q", got, c.want)
			}
			if tmp != c.wantTmp {
				t.Fatalf("「落到 /tmp」这一格不对：得到 %v，想要 %v", tmp, c.wantTmp)
			}
			if landed != c.wantLanded {
				t.Fatalf("「正文落盘」这一格不对：得到 %v，想要 %v", landed, c.wantLanded)
			}
			if strings.Contains(got, marker) || strings.Contains(got, notice) {
				t.Fatalf("剥完还留着工具自己的标记：%q", got)
			}
		})
	}
}
