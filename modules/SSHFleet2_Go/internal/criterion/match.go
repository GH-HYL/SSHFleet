package criterion

// 匹配的尺子：一条触发词会不会在某段文本上响。
//
// 住这里而不是各站各写一份：「一条判据被两个以上的包要用时落 criterion」（ADR-0051）。
// 闸门拿它判「触发词撞不撞 su 的提示语」，执行站拿它做子串比较——两处口径必须一样，
// 否则闸门放行的那一条到执行站会响，或者反过来静默不响。

import (
	"regexp"
	"strings"
)

// Matches 一条触发词会不会在 text 上响。
//
// 口径与执行站的游标匹配器一致：
//   - 不区分大小写时只折叠 ASCII（Unicode 大小写转换会改变个别非 ASCII 字符的字节长度，
//     匹配游标按字节推进，长度一变就错位）；
//   - 正则模式下按编译后的模式试，写坏的正则由解析站报，这里只当不命中；
//   - 零宽命中（`a*` 这类）不算——执行站也不认它，它不可能是提示文本。
func Matches(trigger, text string, regex, caseSensitive bool) bool {
	if trigger == "" {
		return false
	}
	if regex {
		pattern := trigger
		if !caseSensitive {
			pattern = "(?i)" + pattern
		}
		re, err := regexp.Compile(pattern)
		if err != nil {
			return false
		}
		idx := re.FindStringIndex(text)
		return idx != nil && idx[1] > idx[0]
	}
	if caseSensitive {
		return strings.Contains(text, trigger)
	}
	return strings.Contains(FoldASCII(text), FoldASCII(trigger))
}

// FoldASCII 只折叠 ASCII 大写字母；无大写时原样返回。
//
// 不用 `strings.ToLower`：个别非 ASCII 字符转换后变字节长度，而逐块匹配的游标按字节推进。
func FoldASCII(s string) string {
	var b []byte
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c < 'A' || c > 'Z' {
			continue
		}
		if b == nil {
			b = []byte(s)
		}
		b[i] = c + ('a' - 'A')
	}
	if b == nil {
		return s
	}
	return string(b)
}
