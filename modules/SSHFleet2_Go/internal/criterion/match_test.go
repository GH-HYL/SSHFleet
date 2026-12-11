package criterion

// 匹配的尺子：两站共用一份，所以这里钉的是口径本身。

import "testing"

func TestMatches(t *testing.T) {
	cases := []struct {
		name          string
		trigger       string
		text          string
		regex         bool
		caseSensitive bool
		want          bool
	}{
		{"子串命中", "Password: ", "Password: ", false, false, true},
		{"只命中一截", "assword", "Password: ", false, false, true},
		{"不在里面", "是否继续", "Password: ", false, false, false},
		{"不区分大小写：只折叠 ASCII", "PASSWORD", "password", false, false, true},
		{"区分大小写时不折叠", "PASSWORD", "password", false, true, false},
		{"正则命中", `Pass.*:`, "Password: ", true, false, true},
		{"正则不命中", `^Pass$`, "Password: ", true, false, false},
		{"零宽命中不算", `a*`, "bbb", true, false, false},
		{"正则写坏当不命中", `(`, "Password: ", true, false, false},
		{"空触发词不命中", "", "任何文本", false, false, false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			if got := Matches(c.trigger, c.text, c.regex, c.caseSensitive); got != c.want {
				t.Fatalf("得到 %v，想要 %v", got, c.want)
			}
		})
	}
}

// 折叠只动 ASCII 大写：别的字符原样留着，字节长度不变。
func TestFoldASCII(t *testing.T) {
	if got := FoldASCII("PassWord 密码："); got != "password 密码：" {
		t.Fatalf("折叠结果不对：%q", got)
	}
	if got := FoldASCII("already-lower"); got != "already-lower" {
		t.Fatalf("没有大写时该原样返回：%q", got)
	}
}
