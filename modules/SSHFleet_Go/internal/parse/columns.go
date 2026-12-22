package parse

import (
	"strings"

	"sshfleet/internal/contract"
)

// 清单七列的规则：只吃模式、`-k` 与 `--su`，一处给出每格的角色、要不要遮与用不到的原因。
//
// 列义与填写状态、遮罩下标、未用提示、凭据预检、配置兜底与节点补全都从这里取；改一列的含义
// 或加一种模式，只动本文件的规则表与它旁边那条兜底原因。

// columnRule 是一列本次的规则。
type columnRule struct {
	// slotRole 是这一位置在本次模式下称呼那一列的名字，供「本次用不到」的提示用
	// （第 5 列改密时是新密码，其余位置固定为 su 账号；若本列有用，它通常与 role 同名）。
	slotRole contract.ColumnRole
	// role 是本次这一列的角色；本次用不到时为 ColumnRoleNone。
	role contract.ColumnRole
	// masked 表示这一列本次进不进按凭据遮罩的下标集。
	masked bool
	// unusedCause 是 role 为 ColumnRoleNone 时的原因。
	unusedCause contract.UnusedCause
}

// columnRules 按模式与开关给出清单七列的规则。
func columnRules(mode contract.Mode, useKey, su bool) [nodeColumns]columnRule {
	var rules [nodeColumns]columnRule
	rules[0] = columnRule{slotRole: contract.ColumnRoleIP, role: contract.ColumnRoleIP}
	rules[1] = columnRule{slotRole: contract.ColumnRolePort, role: contract.ColumnRolePort}
	rules[2] = columnRule{slotRole: contract.ColumnRoleUser, role: contract.ColumnRoleUser}

	if useKey {
		rules[3] = columnRule{slotRole: contract.ColumnRoleKeyPath, role: contract.ColumnRoleKeyPath, masked: true}
	} else {
		rules[3] = columnRule{slotRole: contract.ColumnRoleLoginPassword, role: contract.ColumnRoleLoginPassword, masked: true}
	}

	switch {
	case mode == contract.ModePasswd:
		rules[4] = columnRule{slotRole: contract.ColumnRoleNewPassword, role: contract.ColumnRoleNewPassword, masked: true}
	case su:
		rules[4] = columnRule{slotRole: contract.ColumnRoleSuUser, role: contract.ColumnRoleSuUser}
	default:
		rules[4] = columnRule{slotRole: contract.ColumnRoleSuUser, unusedCause: unusedSuCause(mode)}
	}

	if su {
		rules[5] = columnRule{slotRole: contract.ColumnRoleSuPassword, role: contract.ColumnRoleSuPassword, masked: true}
	} else {
		rules[5] = columnRule{slotRole: contract.ColumnRoleSuPassword, masked: true, unusedCause: unusedSuCause(mode)}
	}

	if useKey {
		rules[6] = columnRule{slotRole: contract.ColumnRoleKeyPassword, role: contract.ColumnRoleKeyPassword, masked: true}
	} else {
		rules[6] = columnRule{slotRole: contract.ColumnRoleKeyPassword, masked: true, unusedCause: contract.UnusedNoKey}
	}
	return rules
}

// unusedSuCause 是第 5、6 列本次用不到时说什么：命令与脚本模式是没带 `--su`，
// 上传、下载、改密是模式本身用不到。
func unusedSuCause(mode contract.Mode) contract.UnusedCause {
	if mode == contract.ModeCommand || mode == contract.ModeScript {
		return contract.UnusedNoSu
	}
	return contract.UnusedByMode
}

// columnOfRole 找本次扮演 role 的那一列下标；没有就返回 -1。
func columnOfRole(rules [nodeColumns]columnRule, role contract.ColumnRole) int {
	for i, r := range rules {
		if r.role == role {
			return i
		}
	}
	return -1
}

// maskColumnsOf 从规则表收出本次要遮的列下标（升序）。
func maskColumnsOf(rules [nodeColumns]columnRule) []int {
	out := make([]int, 0, nodeColumns)
	for i, r := range rules {
		if r.masked {
			out = append(out, i)
		}
	}
	return out
}

// manifestFactsWithRules 读清单时按同一张规则表汇总每列的角色、填写状态与本次要遮的列。
//
// 只装汇总事实：每格去掉空白后非空算有值；用不到的列若任一行有值记作「用不到却有值」。
func manifestFactsWithRules(rows [][]string, rules [nodeColumns]columnRule) contract.ManifestFacts {
	var filled [nodeColumns]int
	for _, raw := range rows {
		row := padRow(raw)
		for i := 0; i < nodeColumns; i++ {
			if strings.TrimSpace(row[i]) != "" {
				filled[i]++
			}
		}
	}

	facts := contract.ManifestFacts{Columns: make([]contract.ManifestColumn, nodeColumns)}
	for i := 0; i < nodeColumns; i++ {
		fill := contract.ColumnFillEmpty
		if filled[i] > 0 {
			switch {
			case rules[i].role == contract.ColumnRoleNone:
				fill = contract.ColumnFillUnusedFilled
			case filled[i] == len(rows):
				fill = contract.ColumnFillFull
			default:
				fill = contract.ColumnFillPartial
			}
		}
		facts.Columns[i] = contract.ManifestColumn{Role: rules[i].role, Fill: fill}
	}
	facts.MaskColumns = maskColumnsOf(rules)
	return facts
}

// unusedColumnNoticesAt 把本次用不到却写了值的列转成提示事实；lines 是每条数据行的物理行号。
//
// 按列各生成一条，带行号；列名与原因取同一张规则表。
func unusedColumnNoticesAt(rows [][]string, lines []int, facts contract.ManifestFacts, rules [nodeColumns]columnRule) []contract.Notice {
	var out []contract.Notice
	for i, col := range facts.Columns {
		if col.Role != contract.ColumnRoleNone || col.Fill != contract.ColumnFillUnusedFilled {
			continue
		}
		var rowNos []int
		for idx, raw := range rows {
			if strings.TrimSpace(padRow(raw)[i]) != "" {
				rowNos = append(rowNos, rowLine(lines, idx))
			}
		}
		out = append(out, contract.Notice{
			Kind:   contract.NoticeUnusedColumn,
			Column: i + 1,
			Role:   rules[i].slotRole,
			Cause:  rules[i].unusedCause,
			Rows:   rowNos,
		})
	}
	return out
}
