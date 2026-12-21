package parse

import (
	"strings"

	"sshfleet/internal/contract"
)

// 改密新密码的形态检查（ADR-0027）：不改值，只拦两种送不到远端或设上去自己也敲不出来的形态。
//
// 逐行走；报错由调用方按行号、IP 与第 5 列成形。
func passwdShapeProblem(plain string) contract.CannotStartKind {
	if strings.ContainsAny(plain, "\r\n") {
		return contract.CannotStartRowNewPasswordNewline
	}
	if strings.TrimSpace(plain) != plain {
		return contract.CannotStartRowNewPasswordOuterSpace
	}
	return ""
}
