package contract

// 清单的列事实：解析站读清单时一次汇总，确认屏两行与遮罩都只按这份事实成形。
//
// 只装汇总事实，不装任何格子原值：列角色、填写状态、本次要遮哪些列。
// message 按角色与加密开关查词表成形中文列名，按状态查状态词与颜色，不回头读 CSV、
// 不按模式与开关自己推哪一列有含义；遮罩包只按 MaskColumns 遮，不认识执行模式。

// ColumnRole 是一列本次的角色。
type ColumnRole string

const (
	ColumnRoleNone          ColumnRole = ""
	ColumnRoleIP            ColumnRole = "ip"
	ColumnRolePort          ColumnRole = "port"
	ColumnRoleUser          ColumnRole = "user"
	ColumnRoleLoginPassword ColumnRole = "login_password"
	ColumnRoleKeyPath       ColumnRole = "key_path"
	ColumnRoleSuUser        ColumnRole = "su_user"
	ColumnRoleSuPassword    ColumnRole = "su_password"
	ColumnRoleNewPassword   ColumnRole = "new_password"
	ColumnRoleKeyPassword   ColumnRole = "key_password"
)

// ColumnFill 是一列整份清单数据行汇总出来的填写状态。
type ColumnFill string

const (
	ColumnFillEmpty        ColumnFill = "empty"         // 整列空
	ColumnFillPartial      ColumnFill = "partial"       // 部分行有值
	ColumnFillFull         ColumnFill = "full"          // 每行都有值
	ColumnFillUnusedFilled ColumnFill = "unused_filled" // 本次用不到，但任一行有值
)

// ManifestColumn 是一个位置列本次的角色与填写状态。
type ManifestColumn struct {
	Role ColumnRole
	Fill ColumnFill
}

// ManifestFacts 是整份清单的列事实。
type ManifestFacts struct {
	// Columns 按清单位置（第 1 列起）排列；短清单也按七列补齐。
	Columns []ManifestColumn

	// MaskColumns 是本次要按凭据遮的列下标（0 起）：改密模式含第 5 列，其余模式不含。
	// 闸门与报告站取同一份，遮罩包只按它遮。
	MaskColumns []int
}
