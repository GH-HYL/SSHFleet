package message

import (
	"fmt"
	"strconv"
	"strings"

	"sshfleet/internal/contract"
)

// 解析站路上那几句「说一声就好、不必中断」的提示。
//
// 纸上装的是种类与事实（`contract.Notice`），句子在这里成形——解析站自己不写终端，
// 也不许自己拼一句字塞过去（它拼不出来：`Line` 的字段不导出）。
//
// **印的时机归闸门的确认段**：解析站只把提示放进纸里，闸门在确认段开头交给 `ask.Show`。
// 于是被拒绝的那次、或者这一趟根本不出屏的那次，屏上不会先冒出这些提示（ADR-0052 决定五）。
//
// **`--yes` 只关「问」，不关「说」**（ADR-0052 决定九）：分类的判据是这句话在陈述谁——
//
//   - 陈述「工具对这次输入做了什么、没做什么」的是**事实**，照说（表头被移除、清单里配了
//     私钥但工具这次没拿它）；
//   - 陈述「你以后该怎么做」的是**教学**，`--yes` 下不说。
//
// 新加一条提示时先答这一问再动手；样例现收表头与私钥两条。

// NoticeLine 把纸上那条提示变成一句话。塔尖照 Kind 要，它自己不认识任何一种提示。
func NoticeLine(n contract.Notice, encrypted bool) Line {
	switch n.Kind {
	case contract.NoticeManifestHeader:
		return manifestheaderdropped()
	case contract.NoticeUnusedColumn:
		return unusedColumnNotice(n, encrypted)
	}
	return Line{}
}

// unusedColumnNotice 是「本次用不到的列写了值」那一句。
//
// 第 7 列（私钥口令）没加 -k 沿用原句；其余列写清列号、列名与原因。
func unusedColumnNotice(n contract.Notice, encrypted bool) Line {
	if n.Role == contract.ColumnRoleKeyPassword {
		return unusedkeynotice(n.Rows)
	}
	what := "第 " + strconv.Itoa(n.Column) + " 列写了 " + columnRoleLabel(n.Role, encrypted)
	one, many := "这个模式用不到，这一台忽略", "这个模式用不到，这几台忽略"
	if n.Cause == contract.UnusedNoSu {
		one, many = "本次没加 --su，这一台用不到", "本次没加 --su，这几台用不到"
	}
	return rowNotice(n.Rows, what, one, many)
}

// UnusedKeyNotice 是「清单第 7 列写了私钥口令、这次没加 -k」的那句提示。
func unusedkeynotice(rows []int) Line {
	return rowNotice(rows, "配了私钥口令", "本次没加 -k，这一台会用密码登录", "本次没加 -k，这几台会用密码登录")
}

// rowNotice 两条「清单某几行配了什么」共用的骨架：只说前五行、多于一行的说「共 N 行」——
// 清单可能几百行，一句提示刷满屏没有意义。逐字照老版，不带颜色（老版这一句就是纯文本，
// 没套 [INFO]）。
//
// what 是「配了私钥」／「配了密码」；one／many 是收尾那半句：单行与多行只差收尾，抬头共用一处。
func rowNotice(rows []int, what, one, many string) Line {
	if len(rows) == 0 {
		return Line{}
	}
	const shown = 5
	parts := make([]string, 0, shown)
	for i, r := range rows {
		if i >= shown {
			break
		}
		parts = append(parts, strconv.Itoa(r))
	}
	list := strings.Join(parts, "、")
	tail := many
	if len(rows) > shown {
		list = fmt.Sprintf("共 %d 行%s（如第 %s 行）", len(rows), what, list)
	} else {
		list = "第 " + list + " 行" + what
	}
	if len(rows) == 1 {
		tail = one
	}
	return Line{s: fmt.Sprintf("[提示] 清单%s，%s\n", list, tail)}
}

// UploadSkippedLine 与 `UploadSkippedText` 同一句话，给屏幕用（交互路径上老版在
// 「开始执行」之后补这一行）。
func UploadSkippedLine(names []string) Line {
	return Line{s: UploadSkippedText(names) + "\n"}
}

// UploadSkippedText 是「上传源里有链接被过滤」那一句，进执行期日志（老版记在开头两行之前）。
//
// 名单最多列五个，多的写「等 N 个」——清单可能几百个，一句提示刷满日志没有意义
// （与解析站 collect.summarize 同一条规矩，两处各拼一遍是因为一处给屏幕、一处给日志）。
func UploadSkippedText(names []string) string {
	const shown = 5
	parts := make([]string, 0, shown)
	for i, n := range names {
		if i >= shown {
			break
		}
		parts = append(parts, n)
	}
	list := strings.Join(parts, "、")
	if len(names) > shown {
		list += fmt.Sprintf(" 等 %d 个", len(names))
	}
	return fmt.Sprintf("[提示] 上传源中有 %d 个软链接/快捷方式被过滤（不上传）：%s", len(names), list)
}
