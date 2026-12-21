package mask

import (
	"strings"

	"sshfleet/internal/criterion"
)

// 内联清单（`-f 10.0.0.1,22,root,密码,私钥路径,口令`）的遮法。
//
// 与 `Secret` 同一形态——都是「前 2 + `****` + 后 2」，四个字符以内整段抹。区别只在这条要
// 按 CSV 读、只遮凭据那几段：IP、端口、用户名、私钥路径都要留着，使用者靠它们认出是哪台机器。
//
// 按 CSV 字段读、按 CSV 写回：值可能像 Excel 导出那样整段带引号，引号里也可能包着逗号，
// 按裸逗号切会把段号切错、把密码漏在外面。读不成一条记录时原样返回——那是取值判定那头
// 该拒绝的东西，不在这里猜。

// InlineRecord 遮一条内联节点记录里本次要遮的列（`columns` 由解析站随纸给）。
//
// 遮出来与 `Secret` 同一个样子：整个工程只有一种遮法（建站 07 规格第六节）。
//
// encrypted 是配置 `[credential] encrypt` 的原值：开着时那几段装的是**密文文件的路径**，
// 不是密码——路径不是秘密，遮掉它反而让屏与报告里认不出用的是哪份凭据文件（ADR-0009
// 的更新记录）。关着时那几段就是明文，照遮。
func InlineRecord(s string, columns []int, encrypted bool) string {
	if encrypted {
		return s
	}
	fields, ok := singleRecord(s)
	if !ok {
		return s
	}
	maskCredentialFields(fields, columns)
	out, err := joinCSV(fields)
	if err != nil {
		return s
	}
	return out
}

// InlineRecordIf 是内联清单就遮，否则原样返回（调用方不必自己判形状）。
func InlineRecordIf(s string, columns []int, encrypted bool) string {
	if looksLikeInlineList(s, columns) {
		return InlineRecord(s, columns, encrypted)
	}
	return s
}

// looksLikeInlineList 是不是「带凭据段的内联清单」：恰好一条记录、首列是 IPv4、
// 且本次要遮的列里有一段写了东西。裸 IP 没有凭据可遮，不遮。
//
// 记录的形状（恰好一条、首列是 IPv4）由 `criterion` 判——取值判定用的是同一条；这里只补段号。
func looksLikeInlineList(s string, columns []int) bool {
	fields, ok := criterion.SingleNodeRecord(s)
	if !ok {
		return false
	}
	for _, idx := range columns {
		if idx < len(fields) && strings.TrimSpace(fields[idx]) != "" {
			return true
		}
	}
	return false
}

// singleRecord 把文本读成唯一的一条记录；读不出、或不止一条时返回 false。
//
// 读法与取值判定同一份（`criterion.ReadCSVRows`），不另开口径。
func singleRecord(text string) ([]string, bool) {
	rows, _, err := criterion.ReadCSVRows(text)
	if err != nil || len(rows) != 1 {
		return nil, false
	}
	return rows[0], true
}
