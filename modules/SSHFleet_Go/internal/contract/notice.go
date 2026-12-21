package contract

// 解析站路上要说给使用者听、但**不必中断**的那几句。
//
// 纸上装的是「哪一类提示 + 那类提示要填的事实」，不装成品的话——话只能由 message 造
// （`message.Line`），契约里连字都装不了（ADR-0032 第四条）。塔尖拿到纸之后照 Kind 向
// message 要那一句，再交给 console。
//
// 加一类提示要动两处：这里加一个常量与它需要的事实格、message 里加一条分派。
type NoticeKind string

const (
	// NoticeManifestHeader 「第一行不是 IP，已当表头移除」——不带参数。
	NoticeManifestHeader NoticeKind = "manifest_header"

	// NoticeUnusedColumn 「本次用不到的列写了值」——带列号、列角色、原因与行号。
	NoticeUnusedColumn NoticeKind = "unused_column"
)

// UnusedCause 是本次用不到那一列的原因：没带某个开关，还是这个模式本来就用不到。
type UnusedCause string

const (
	UnusedNoSu   UnusedCause = "no_su"
	UnusedNoKey  UnusedCause = "no_key"
	UnusedByMode UnusedCause = "by_mode"
)

// Notice 一条提示。哪个 Kind 要用哪几格，写在 Kind 的注释里；用不上的格留零值。
type Notice struct {
	Kind NoticeKind

	// Column 是清单位置（从 1 数）。NoticeUnusedColumn 用它。
	Column int

	// Role 是这一列用来称呼的角色。NoticeUnusedColumn 用它。
	Role ColumnRole

	// Cause 是本次用不到的原因。NoticeUnusedColumn 用它。
	Cause UnusedCause

	// Rows 是清单里的行号（从 1 数，与使用者打开文件看到的行号一致）。
	// NoticeUnusedColumn 用它。
	Rows []int
}
