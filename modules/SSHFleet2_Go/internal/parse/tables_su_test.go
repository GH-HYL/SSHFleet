package parse

// 随包判据表里 su 那五组的位置：它们必须排在「密码过期」之前。
//
// 理由是硬的：su 目标账号口令过期时，su 打出来的改密向导与「密码过期」那组同形，判据表
// 自上而下、先命中者胜——谁在前谁赢。su 的具体类在前，「密码过期」留在后面兜非 su 的场景。

import (
	"testing"

	"sshfleet2/internal/contract"
)

func TestSuCategoriesComeBeforePasswordExpired(t *testing.T) {
	writeTempConfig(t)
	tables, fail := loadTables(contract.ModeCommand)
	if fail != nil {
		t.Fatalf("随包判据表读不通：%v", fail)
	}

	index := map[string]int{}
	for i, c := range tables.Categories {
		index[c.Name] = i
	}
	expired, ok := index["密码过期"]
	if !ok {
		t.Fatal("第一组里没有「密码过期」——这条判据要拿它当界碑")
	}

	for _, name := range []string{
		"su 目标账号口令已过期",
		"su 目标账号不存在",
		"su 目标账号不允许登录",
		"su 认证失败",
		"su 身份切换异常",
	} {
		i, ok := index[name]
		if !ok {
			t.Fatalf("第一组里没有 %q", name)
		}
		if i > expired {
			t.Fatalf("%q 排在第 %d 条，「密码过期」在第 %d 条——su 的类必须在前", name, i, expired)
		}
	}
}

// 「su 身份切换异常」是兜底：它必须排在其余四类之后，否则一句普通话的口令错会被它抢走。
func TestSuFallbackCategoryIsLast(t *testing.T) {
	writeTempConfig(t)
	tables, fail := loadTables(contract.ModeCommand)
	if fail != nil {
		t.Fatalf("随包判据表读不通：%v", fail)
	}

	index := map[string]int{}
	for i, c := range tables.Categories {
		index[c.Name] = i
	}
	fallback := index["su 身份切换异常"]
	for _, name := range []string{
		"su 目标账号口令已过期",
		"su 目标账号不存在",
		"su 目标账号不允许登录",
		"su 认证失败",
	} {
		if index[name] > fallback {
			t.Fatalf("%q 排在兜底那一类之后：兜底要先让具体的类命中", name)
		}
	}
}
