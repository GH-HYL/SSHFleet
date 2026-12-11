package criterion

// 匹配的尺子：一条触发词会不会在某段文本上响，响在哪。
//
// 住这里而不是各站各写一份：「一条判据被两个以上的包要用时落 criterion」（ADR-0051）。
// 闸门拿它判「触发词撞不撞 su 的提示语」，执行站拿它推进逐块匹配的游标——两处必须是
// 同一把尺子，否则闸门放行的那一条到执行站会响，或者反过来静默不响。

import (
	"regexp"
	"strings"
)

// Needle 一条待匹配的触发词：口径定死，正则只编译一次。
//
// 执行站每个字节都要过它，所以编译放在造它的时候；闸门只判一次，用 `Matches` 就够。
type Needle struct {
	trigger string
	regex   bool
	fold    bool // 不区分大小写：只折叠 ASCII
	re      *regexp.Regexp
}

// NewNeedle 造一条待匹配的触发词。
//
// 正则写坏时 `re` 留空、`Find` 一律不命中：写坏的正则由解析站报，这里不重复报。
func NewNeedle(trigger string, regex, caseSensitive bool) Needle {
	n := Needle{trigger: trigger, regex: regex, fold: !caseSensitive}
	if !regex || trigger == "" {
		return n
	}
	pattern := trigger
	if !caseSensitive {
		pattern = "(?i)" + pattern
	}
	if re, err := regexp.Compile(pattern); err == nil {
		n.re = re
	}
	return n
}

// Find 这条触发词在 text 里最先出现的位置；没命中交回 (-1, -1)。
//
// 零宽命中（`a*` 这类）不算：执行站拿它推进游标，零宽会原地打转，它也不可能是提示文本。
func (n Needle) Find(text string) (start, end int) {
	if n.trigger == "" {
		return -1, -1
	}
	if n.regex {
		if n.re == nil {
			return -1, -1
		}
		idx := n.re.FindStringIndex(text)
		if idx == nil || idx[1] <= idx[0] {
			return -1, -1
		}
		return idx[0], idx[1]
	}
	if n.fold {
		i := strings.Index(FoldASCII(text), FoldASCII(n.trigger))
		if i < 0 {
			return -1, -1
		}
		return i, i + len(n.trigger)
	}
	i := strings.Index(text, n.trigger)
	if i < 0 {
		return -1, -1
	}
	return i, i + len(n.trigger)
}

// Matches 一条触发词会不会在 text 上响：`Find` 的布尔形态，闸门那条判据用它。
func Matches(trigger, text string, regex, caseSensitive bool) bool {
	start, end := NewNeedle(trigger, regex, caseSensitive).Find(text)
	return start >= 0 && end > start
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
