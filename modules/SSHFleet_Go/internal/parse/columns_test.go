package parse

import (
	"slices"
	"testing"

	"sshfleet/internal/contract"
)

// 七列规则矩阵：五种模式与合法开关组合下，每格的角色、遮罩下标、用不到原因逐格钉死。
//
// 期望值按业务规则手写，不由被测表反推。
func TestColumnRulesMatrix(t *testing.T) {
	type c = contract.ColumnRole
	const (
		ip    = c(contract.ColumnRoleIP)
		port  = c(contract.ColumnRolePort)
		user  = c(contract.ColumnRoleUser)
		login = c(contract.ColumnRoleLoginPassword)
		key   = c(contract.ColumnRoleKeyPath)
		suu   = c(contract.ColumnRoleSuUser)
		sup   = c(contract.ColumnRoleSuPassword)
		newp  = c(contract.ColumnRoleNewPassword)
		keyp  = c(contract.ColumnRoleKeyPassword)
		none  = c(contract.ColumnRoleNone)
	)
	causeNoSu := contract.UnusedNoSu
	causeNoKey := contract.UnusedNoKey
	causeMode := contract.UnusedByMode

	cases := []struct {
		name   string
		mode   contract.Mode
		useKey bool
		su     bool
		roles  [nodeColumns]contract.ColumnRole
		mask   []int
		causes map[int]contract.UnusedCause
	}{
		{
			name: "命令·无-k·无--su", mode: contract.ModeCommand,
			roles:  [7]c{ip, port, user, login, none, none, none},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{4: causeNoSu, 5: causeNoSu, 6: causeNoKey},
		},
		{
			name: "命令·无-k·有--su", mode: contract.ModeCommand, su: true,
			roles:  [7]c{ip, port, user, login, suu, sup, none},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{6: causeNoKey},
		},
		{
			name: "命令·有-k·无--su", mode: contract.ModeCommand, useKey: true,
			roles:  [7]c{ip, port, user, key, none, none, keyp},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{4: causeNoSu, 5: causeNoSu},
		},
		{
			name: "命令·有-k·有--su", mode: contract.ModeCommand, useKey: true, su: true,
			roles: [7]c{ip, port, user, key, suu, sup, keyp},
			mask:  []int{3, 5, 6},
		},
		{
			name: "脚本·无-k·无--su", mode: contract.ModeScript,
			roles:  [7]c{ip, port, user, login, none, none, none},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{4: causeNoSu, 5: causeNoSu, 6: causeNoKey},
		},
		{
			name: "脚本·无-k·有--su", mode: contract.ModeScript, su: true,
			roles:  [7]c{ip, port, user, login, suu, sup, none},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{6: causeNoKey},
		},
		{
			name: "脚本·有-k·无--su", mode: contract.ModeScript, useKey: true,
			roles:  [7]c{ip, port, user, key, none, none, keyp},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{4: causeNoSu, 5: causeNoSu},
		},
		{
			name: "脚本·有-k·有--su", mode: contract.ModeScript, useKey: true, su: true,
			roles: [7]c{ip, port, user, key, suu, sup, keyp},
			mask:  []int{3, 5, 6},
		},
		{
			name: "上传·无-k", mode: contract.ModeUpload,
			roles:  [7]c{ip, port, user, login, none, none, none},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{4: causeMode, 5: causeMode, 6: causeNoKey},
		},
		{
			name: "上传·有-k", mode: contract.ModeUpload, useKey: true,
			roles:  [7]c{ip, port, user, key, none, none, keyp},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{4: causeMode, 5: causeMode},
		},
		{
			name: "上传·无-k·有--su（闸门会拒，表仍有定义）", mode: contract.ModeUpload, su: true,
			roles:  [7]c{ip, port, user, login, suu, sup, none},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{6: causeNoKey},
		},
		{
			name: "上传·有-k·有--su（闸门会拒，表仍有定义）", mode: contract.ModeUpload, useKey: true, su: true,
			roles: [7]c{ip, port, user, key, suu, sup, keyp},
			mask:  []int{3, 5, 6},
		},
		{
			name: "下载·无-k", mode: contract.ModeDownload,
			roles:  [7]c{ip, port, user, login, none, none, none},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{4: causeMode, 5: causeMode, 6: causeNoKey},
		},
		{
			name: "下载·有-k", mode: contract.ModeDownload, useKey: true,
			roles:  [7]c{ip, port, user, key, none, none, keyp},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{4: causeMode, 5: causeMode},
		},
		{
			name: "下载·无-k·有--su（闸门会拒，表仍有定义）", mode: contract.ModeDownload, su: true,
			roles:  [7]c{ip, port, user, login, suu, sup, none},
			mask:   []int{3, 5, 6},
			causes: map[int]contract.UnusedCause{6: causeNoKey},
		},
		{
			name: "下载·有-k·有--su（闸门会拒，表仍有定义）", mode: contract.ModeDownload, useKey: true, su: true,
			roles: [7]c{ip, port, user, key, suu, sup, keyp},
			mask:  []int{3, 5, 6},
		},
		{
			name: "改密·无-k", mode: contract.ModePasswd,
			roles:  [7]c{ip, port, user, login, newp, none, none},
			mask:   []int{3, 4, 5, 6},
			causes: map[int]contract.UnusedCause{5: causeMode, 6: causeNoKey},
		},
		{
			name: "改密·有-k", mode: contract.ModePasswd, useKey: true,
			roles:  [7]c{ip, port, user, key, newp, none, keyp},
			mask:   []int{3, 4, 5, 6},
			causes: map[int]contract.UnusedCause{5: causeMode},
		},
		{
			name: "改密·无-k·有--su（闸门会拒，表仍有定义）", mode: contract.ModePasswd, su: true,
			roles:  [7]c{ip, port, user, login, newp, sup, none},
			mask:   []int{3, 4, 5, 6},
			causes: map[int]contract.UnusedCause{6: causeNoKey},
		},
		{
			name: "改密·有-k·有--su（闸门会拒，表仍有定义）", mode: contract.ModePasswd, useKey: true, su: true,
			roles: [7]c{ip, port, user, key, newp, sup, keyp},
			mask:  []int{3, 4, 5, 6},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := columnRules(tc.mode, tc.useKey, tc.su)
			for i := 0; i < nodeColumns; i++ {
				if got[i].role != tc.roles[i] {
					t.Errorf("第 %d 列角色：got %q want %q", i+1, got[i].role, tc.roles[i])
				}
				wantSlot := tc.roles[i]
				if wantSlot == none {
					switch i {
					case 4:
						wantSlot = suu
					case 5:
						wantSlot = sup
					case 6:
						wantSlot = keyp
					}
				}
				if got[i].slotRole != wantSlot {
					t.Errorf("第 %d 列提示称呼：got %q want %q", i+1, got[i].slotRole, wantSlot)
				}
				wantMasked := slices.Contains(tc.mask, i)
				if got[i].masked != wantMasked {
					t.Errorf("第 %d 列遮罩：got %v want %v", i+1, got[i].masked, wantMasked)
				}
				if got[i].unusedCause != tc.causes[i] {
					t.Errorf("第 %d 列未用原因：got %q want %q", i+1, got[i].unusedCause, tc.causes[i])
				}
			}
			if gotMask := maskColumnsOf(got); !slices.Equal(gotMask, tc.mask) {
				t.Errorf("遮罩下标：got %v want %v", gotMask, tc.mask)
			}
		})
	}
}
