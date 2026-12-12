package parse

// 随包判据表里 su 那一组的三件事：它自成一组、通用组里不许混进去、组内兜底排最后。
//
// 为什么要分组：「su 认证失败」的 incorrect password、「su 目标账号不允许登录」的
// This account is currently not available 都不带 su: 前缀，别处的原话也长这样。它们留在
// 通用组里，一条普通命令的输出就能报出一个使用者没启用过的功能名。

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"sshfleet2/internal/contract"
)

const passwordExpiredCategory = "密码过期"

func TestSuCategoriesLiveInTheirOwnGroup(t *testing.T) {
	writeTempConfig(t)
	tables, fail := loadTables(contract.ModeCommand)
	if fail != nil {
		t.Fatalf("随包判据表读不通：%v", fail)
	}

	su := make(map[string]bool, len(tables.SuCategories))
	for _, c := range tables.SuCategories {
		su[c.Name] = true
	}
	for _, name := range []string{
		"su 目标账号口令已过期",
		"su 目标账号已过期",
		"su 目标账号不存在",
		"su 目标账号不允许登录",
		"su 认证阶段超时",
		"su 认证失败",
		"su 身份切换异常",
	} {
		if !su[name] {
			t.Fatalf("su 专用组里没有 %q", name)
		}
	}

	for _, c := range tables.Categories {
		if su[c.Name] || strings.HasPrefix(c.Name, "su") {
			t.Fatalf("通用组里混进了 su 的类：%q——跑普通命令时会误报", c.Name)
		}
	}
}

// 「su 身份切换异常」是兜底：它必须排在组内其余类之后，否则一句普通话的口令错会被它抢走。
func TestSuFallbackCategoryIsLast(t *testing.T) {
	writeTempConfig(t)
	tables, fail := loadTables(contract.ModeCommand)
	if fail != nil {
		t.Fatalf("随包判据表读不通：%v", fail)
	}

	index := map[string]int{}
	for i, c := range tables.SuCategories {
		index[c.Name] = i
	}
	fallback, ok := index["su 身份切换异常"]
	if !ok {
		t.Fatal("su 专用组里没有兜底那一类")
	}
	for _, name := range []string{
		"su 目标账号口令已过期",
		"su 目标账号不存在",
		"su 目标账号不允许登录",
		"su 认证阶段超时",
		"su 认证失败",
	} {
		if index[name] > fallback {
			t.Fatalf("%q 排在兜底那一类之后：兜底要先让具体的类命中", name)
		}
	}
}

// TestSuCategoriesGroupRequired 整节 `[[category_su]]` 缺了就是配置错误：su 失败那一台
// 会落回原文兜底，而它的原文往往只有一句 PAM 提示，报告就说不清断在哪一步。
func TestSuCategoriesGroupRequired(t *testing.T) {
	dir := writeTempConfig(t)
	path := filepath.Join(dir, "config", "keywords_error.conf")
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("读不到临时判据表：%v", err)
	}
	if err := os.WriteFile(path, []byte(dropSection(string(data), "category_su")), 0o644); err != nil {
		t.Fatalf("写回临时判据表失败：%v", err)
	}

	_, fail := loadTables(contract.ModeCommand)
	if fail == nil {
		t.Fatal("su 专用组整节没了也照跑——这条必填没生效")
	}
	if fail.Reason.Kind != contract.CannotStartTableEmpty {
		t.Fatalf("该归「那一组一条都没有」：%q", fail.Reason.Kind)
	}
	if !strings.Contains(fail.Reason.Value, "category_su") {
		t.Fatalf("报错里没点明缺的是哪一段：%q", fail.Reason.Value)
	}
}

// dropSection 把某个数组标题下的所有组整段去掉，其余原样。
func dropSection(body, section string) string {
	lines := strings.Split(body, "\n")
	var out []string
	skipping := false
	header := "[[" + section + "]]"
	for _, line := range lines {
		trimmed := strings.TrimSpace(line)
		if strings.HasPrefix(trimmed, "[[") {
			skipping = trimmed == header
		}
		if !skipping {
			out = append(out, line)
		}
	}
	return strings.Join(out, "\n")
}

// TestSuAccountExpiredBeforeMissing 账号过期必须排在「不存在」与「认证失败」之前：
// 账号到期那一路的原文里同时有 `su: Authentication failure`，排后面就永远抢不到。
func TestSuAccountExpiredBeforeMissing(t *testing.T) {
	writeTempConfig(t)
	tables, fail := loadTables(contract.ModeCommand)
	if fail != nil {
		t.Fatalf("随包判据表读不通：%v", fail)
	}

	index := map[string]int{}
	for i, c := range tables.SuCategories {
		index[c.Name] = i
	}
	expired, okExpired := index["su 目标账号已过期"]
	if !okExpired {
		t.Fatal("su 专用组里没有「su 目标账号已过期」")
	}
	for _, later := range []string{"su 目标账号不存在", "su 认证失败", "su 身份切换异常"} {
		if i, ok := index[later]; ok && expired > i {
			t.Fatalf("「su 目标账号已过期」排在 %q 之后，会被抢走", later)
		}
	}
}
