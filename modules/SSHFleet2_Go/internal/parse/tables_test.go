package parse

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/message"
)

// 判据表的编译口径（自定义区）：老版编译危险规则时统一加 `(?i)`（对位旧实现的
// re.IGNORECASE）。不照搬就会漏掉 `RM -RF /etc` 这一类大写写法——那是同一个命令。
func TestBuildRuleCompilesCaseInsensitive(t *testing.T) {
	rule, bad := buildRule(map[string]string{
		"name":       "递归删除系统目录",
		"regex":      `\brm\s+-rf\s+/etc(?:/\*)?(?:[\s;&|)]|$)`,
		"risk_level": "high",
	}, 1)
	if bad != nil {
		t.Fatalf("这条规则本身是合法的，不该报错：%+v", bad)
	}
	if len(rule.Patterns) != 1 {
		t.Fatalf("应当编译出一条正则，实际 %d 条", len(rule.Patterns))
	}
	for _, s := range []string{"rm -rf /etc", "RM -RF /ETC", "Rm -Rf /Etc "} {
		if !rule.Patterns[0].MatchString(s) {
			t.Fatalf("%q 应当命中", s)
		}
	}
}

// 「出处」那句点名的六个键就是本包认的六个（自定义区）：那句字住 message，认哪些键的判据
// 住本包，两处各有一份。这条把两份钉在一起——加第七项时这里先红，屏上就不会继续说「六项」。
func TestDangerRuleKnownFieldsCoverEveryKey(t *testing.T) {
	sentence := message.DangerRuleKnownFields()
	for key := range dangerRuleKeys {
		if !strings.Contains(sentence, key) {
			t.Fatalf("「出处」那句里没有 %q：\n%s", key, sentence)
		}
	}
	if len(dangerRuleKeys) != 6 {
		t.Fatalf("认的键有 %d 个，那句还说着六项——加一项要连那句字一起改：\n%s", len(dangerRuleKeys), sentence)
	}
}

// 分类名重名只查同一块内（自定义区）：`category` 与 `exit_code_category` 是两份互不相干的
// 表，跨块同名合法；同一块里两条同名才报，报的是第几条与第几条重名、那个名字是什么。
func TestBuildCategoriesDuplicateOnlyWithinBlock(t *testing.T) {
	const doc = `
[[category]]
name = '上传失败'
keywords = ["上传失败"]

[[category]]
name = '上传失败'
keywords = ["又一条"]

[[exit_code_category]]
name = '上传失败'
keywords = ["上传失败"]
`
	lines, err := tokenize([]byte(doc))
	if err != nil {
		t.Fatalf("这份文件是合法的 TOML 子集，不该切不动：%v", err)
	}
	// 两块各查一次：exit_code_category 只有一条，与 category 块同名不算错。
	if _, bad := buildCategories(lines, exitCategoriesKey, keywordCategoryRules); bad != nil {
		t.Fatalf("跨块同名是合法的，不该报：%+v", *bad)
	}
	_, bad := buildCategories(lines, errorCategoriesKey, keywordCategoryRules)
	if bad == nil {
		t.Fatalf("同一块里第 1 条与第 2 条重名，应当报")
	}
	if bad.Kind != contract.CannotStartKeywordCatDuplicate || bad.Index != 1 || bad.Limit != 2 || bad.Value != "上传失败" {
		t.Fatalf("重名那一格装错了：%+v", *bad)
	}
}

// 改密提示词表的 category 块同样只查块内重名（自定义区）：step 块没有 name 这一格，不参与。
//
// 判据表路径是随包写死的相对路径、没有注入点，所以这里用临时目录造一份现场再切过去
// （`t.Chdir` 会在用例结束时切回）。
func TestLoadPasswdKeywordsRejectsDuplicateCategory(t *testing.T) {
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, "config"), 0o755); err != nil {
		t.Fatalf("建临时配置目录失败：%v", err)
	}
	conf := filepath.Join(dir, "config", "keywords_passwd.conf")
	step := "[[step]]\n" +
		"keywords = [\"当前密码\"]\n" +
		"value = \"" + contract.PasswdValueCurrent + "\"\n" +
		"max = 1\n" +
		"\n"
	dup := step +
		"[[category]]\n" +
		"name = '改密成功'\n" +
		"keywords = [\"密码更新成功\"]\n" +
		"\n[[category]]\n" +
		"name = '改密成功'\n" +
		"keywords = [\"又一条\"]\n"
	if err := os.WriteFile(conf, []byte(dup), 0o644); err != nil {
		t.Fatalf("写临时判据表失败：%v", err)
	}
	t.Chdir(dir)

	_, _, bad := loadPasswdKeywords()
	if bad == nil {
		t.Fatalf("category 第 1 条与第 2 条重名，应当报")
	}
	if r := bad.Reason; r.Kind != contract.CannotStartPasswdCatDuplicate || r.Index != 1 || r.Limit != 2 || r.Place != "category" || r.Value != "改密成功" {
		t.Fatalf("改密重名那一格装错了：%+v", r)
	}

	// 换成两个不同名字，不该再报——防把「见到 category 就报」写成过度检查。
	clean := step +
		"[[category]]\n" +
		"name = '改密成功'\n" +
		"keywords = [\"密码更新成功\"]\n" +
		"\n[[category]]\n" +
		"name = '改密失败'\n" +
		"keywords = [\"密码未更改\"]\n"
	if err := os.WriteFile(conf, []byte(clean), 0o644); err != nil {
		t.Fatalf("改写临时判据表失败：%v", err)
	}
	if _, _, bad := loadPasswdKeywords(); bad != nil {
		t.Fatalf("两条名字不同，不该报重名：%+v", *bad)
	}
}

// 改密表的分类校验与错误分类表共用一段循环，错名却各是各的（自定义区）：合并之后，
// 改密这边报的必须仍是 `PasswdCatNoName`，不许串成错误分类表那一套。
//
// 「关键词空项」那一条不在这里试：`splitArray` 先把空项丢掉了，经判据表文本走不到那一支
// （错误分类表那一侧同理）。那一支现在是防御性的，留着的理由是不让「关键词里有个空项」
// 变成静默通过——真要验它，得直接喂一个带空串的 `Category`，而那已经绕开了这张表。
func TestLoadPasswdCategoryNameRequired(t *testing.T) {
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, "config"), 0o755); err != nil {
		t.Fatalf("建临时配置目录失败：%v", err)
	}
	conf := filepath.Join(dir, "config", "keywords_passwd.conf")
	doc := "[[step]]\n" +
		"keywords = [\"当前密码\"]\n" +
		"value = \"" + contract.PasswdValueCurrent + "\"\n" +
		"max = 1\n\n" +
		"[[category]]\n" +
		"keywords = [\"密码更新成功\"]\n"
	if err := os.WriteFile(conf, []byte(doc), 0o644); err != nil {
		t.Fatalf("写临时判据表失败：%v", err)
	}
	t.Chdir(dir)

	_, _, bad := loadPasswdKeywords()
	if bad == nil {
		t.Fatalf("category 第 1 条没有 name，应当报")
	}
	r := bad.Reason
	if r.Kind != contract.CannotStartPasswdCatNoName || r.Index != 1 || r.Place != "category" {
		t.Fatalf("错的那一格装错了：%+v", r)
	}
}

// su 提示语候选表：整节必填，条目只有一个键 prompt（ADR-0076 决定 4）。
//
// 这里直接喂 tokenize 的产物，不落盘：判的是「这一段的形状」，与文件在哪无关。
func TestLoadSuPrompts(t *testing.T) {
	tokenizeOrFail := func(t *testing.T, text string) []tomlLine {
		t.Helper()
		lines, err := tokenize([]byte(text))
		if err != nil {
			t.Fatalf("样本本身不是合法的判据文件：%v", err)
		}
		return lines
	}

	t.Run("两条都给就两条都在", func(t *testing.T) {
		got, bad := loadSuPrompts(tokenizeOrFail(t,
			"[[su_prompt]]\nprompt = 'Password: '\n\n[[su_prompt]]\nprompt = '密码：'\n"))
		if bad != nil {
			t.Fatalf("这一份是合法的，不该报：%+v", *bad)
		}
		want := []string{"Password: ", "密码："}
		if len(got) != len(want) {
			t.Fatalf("应当读到 %d 条，实际 %d 条：%q", len(want), len(got), got)
		}
		for i := range want {
			if got[i] != want[i] {
				t.Fatalf("第 %d 条不对：得到 %q，想要 %q", i+1, got[i], want[i])
			}
		}
	})

	t.Run("整节缺了就起不来", func(t *testing.T) {
		_, bad := loadSuPrompts(tokenizeOrFail(t, "[[category]]\nname = '执行超时'\n"))
		if bad == nil {
			t.Fatal("缺 [[su_prompt]] 应当报，不能静默放过")
		}
		if bad.Kind != contract.CannotStartTableEmpty || bad.Place != "su 提示语候选表" ||
			bad.Value != "[[su_prompt]]" || bad.Origin != errorKeywordsPath {
			t.Fatalf("这一格装错了：%+v", *bad)
		}
	})

	t.Run("不认识的键", func(t *testing.T) {
		_, bad := loadSuPrompts(tokenizeOrFail(t, "[[su_prompt]]\nprompt = 'Password: '\nnote = 'x'\n"))
		if bad == nil {
			t.Fatal("多出来的键应当报，不能静默忽略")
		}
		if bad.Kind != contract.CannotStartTableUnknownField || bad.Value != "note" {
			t.Fatalf("这一格装错了：%+v", *bad)
		}
	})

	t.Run("prompt 空着", func(t *testing.T) {
		_, bad := loadSuPrompts(tokenizeOrFail(t,
			"[[su_prompt]]\nprompt = 'Password: '\n\n[[su_prompt]]\nprompt = ''\n"))
		if bad == nil {
			t.Fatal("空的 prompt 应当报")
		}
		if bad.Kind != contract.CannotStartSuPromptEmpty || bad.Index != 2 {
			t.Fatalf("这一格装错了：%+v", *bad)
		}
	})
}
