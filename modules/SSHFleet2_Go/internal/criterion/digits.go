package criterion

// AllDigits 判一个 token 是不是纯数字（不带符号、小数点或百分号）。
//
// 两个包各要一次（解析站认端口、执行站从 df 输出里取数字 token），尺子只放这一处，
// 不各抄一份（ADR-0051）。
func AllDigits(s string) bool {
	if s == "" {
		return false
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}
