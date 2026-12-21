package message

import (
	"strings"

	"sshfleet/internal/contract"
)

// 清单列义与填写状态两行的成形：只读解析站随纸交下的列事实与加密开关，不回头读 CSV、
// 不按模式与开关自己推哪一列有含义。

// columnRoleLabel 是一列在屏上的名字。加密开着时凭据列加 `路径` 后缀；私钥路径永远是路径、
// su 账号不是凭据，两者不随加密变；用不到的列显示 `—`。
func columnRoleLabel(role contract.ColumnRole, encrypted bool) string {
	suffix := ""
	if encrypted {
		suffix = "路径"
	}
	switch role {
	case contract.ColumnRoleIP:
		return "IP"
	case contract.ColumnRolePort:
		return "端口"
	case contract.ColumnRoleUser:
		return "用户名"
	case contract.ColumnRoleLoginPassword:
		return "登录密码" + suffix
	case contract.ColumnRoleKeyPath:
		return "私钥路径"
	case contract.ColumnRoleSuUser:
		return "su账号"
	case contract.ColumnRoleSuPassword:
		return "su口令" + suffix
	case contract.ColumnRoleNewPassword:
		return "新密码" + suffix
	case contract.ColumnRoleKeyPassword:
		return "私钥口令" + suffix
	}
	return "—"
}

// columnStatus 是一列的填写状态词与颜色。颜色只用于状态文字本身，补位空格不染色。
func columnStatus(role contract.ColumnRole, fill contract.ColumnFill) (string, string) {
	if role == contract.ColumnRoleNone {
		if fill == contract.ColumnFillUnusedFilled {
			return "已填不用", ansiBold + ansiRed
		}
		return "未使用", ansiDim
	}
	switch fill {
	case contract.ColumnFillFull:
		return "已填写", ansiGreen
	case contract.ColumnFillPartial:
		return "部分填写", ansiYellow
	default:
		return "默认值", ansiCyan
	}
}

// manifestColumnRows 拼出 `清单列义` 与 `填写状态` 两行的值。
//
// 只显示到最右一个本次有含义或有值的列；两行共用每个位置的列宽（取列名与状态里较宽者，
// 按显示宽度算），末列不补尾随空格。状态行的颜色只包状态文字。
func manifestColumnRows(p *contract.Plan) (legend, status string) {
	facts := p.Resources.ManifestFacts
	last := -1
	for i, col := range facts.Columns {
		if col.Role != contract.ColumnRoleNone || col.Fill == contract.ColumnFillUnusedFilled {
			last = i
		}
	}
	if last < 0 {
		return "", ""
	}

	names := make([]string, last+1)
	texts := make([]string, last+1)
	colors := make([]string, last+1)
	widths := make([]int, last+1)
	for i := 0; i <= last; i++ {
		col := facts.Columns[i]
		names[i] = columnRoleLabel(col.Role, p.Run.Encrypted)
		texts[i], colors[i] = columnStatus(col.Role, col.Fill)
		widths[i] = max(DisplayWidth(names[i]), DisplayWidth(texts[i]))
	}

	var bName, bStatus strings.Builder
	for i := 0; i <= last; i++ {
		if i > 0 {
			bName.WriteString(" ")
			bStatus.WriteString(" ")
		}
		bName.WriteString(names[i])
		bStatus.WriteString(colors[i] + texts[i] + ansiReset)
		if i == last {
			continue
		}
		if pad := widths[i] - DisplayWidth(names[i]); pad > 0 {
			bName.WriteString(strings.Repeat(" ", pad))
		}
		if pad := widths[i] - DisplayWidth(texts[i]); pad > 0 {
			bStatus.WriteString(strings.Repeat(" ", pad))
		}
	}
	return bName.String(), bStatus.String()
}
