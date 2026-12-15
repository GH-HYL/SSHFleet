package parse

import (
	"fmt"
	"os"
	"regexp"
	"strconv"
	"strings"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/message"
)

// 三份判据表的读取与校验：危险规则、错误分类、改密提示词。
//
// 读表归解析（「谁最懂那份材料谁来验」），闸门只拿编译好的判据去匹配——同一份事实不出现
// 在两个站里。判据表随第一张纸往下走（ADR-0035 决定五）。

const (
	dangerRulesPath    = "./config/keywords_dangerous.conf"
	errorKeywordsPath  = "./config/keywords_error.conf"
	passwdKeywordsPath = "./config/keywords_passwd.conf"
)

// ruleTextLimit 是规则里 example／reason 的显示宽度上限（一个汉字算两列）。
const ruleTextLimit = 30

// loadTables 读三份表。任何一份不成器都是「起不来」。
func loadTables(mode contract.Mode) (contract.Tables, *contract.CannotStart) {
	danger, fail := loadDangerRules()
	if fail != nil {
		return contract.Tables{}, fail
	}
	cats, exitCats, suCats, prompts, fail := loadErrorKeywords()
	if fail != nil {
		return contract.Tables{}, fail
	}
	steps, passwdCats, fail := loadPasswdKeywords()
	if fail != nil {
		return contract.Tables{}, fail
	}

	// 那条唯一的行为例外：改密模式下，「密码过期」这一分类没有关键词就是起不来，启动即报。
	// 老版跑到改密那一步才说；这一处是定过的行为变化（ADR-0034 决定七）。
	// 分类名取自 `message` 的常量，不写第二份字面量——改名前后的两处要一起动（审计 04-H1）。
	if mode == contract.ModePasswd && len(keywordsOf(cats, message.CategoryPasswdExpired)) == 0 && len(keywordsOf(exitCats, message.CategoryPasswdExpired)) == 0 {
		return contract.Tables{}, cannotStartReason("ssh",
			contract.CannotStartReason{Kind: contract.CannotStartPasswdNoSignal})
	}

	return contract.Tables{
		Danger:           danger,
		Categories:       cats,
		ExitCategories:   exitCats,
		SuCategories:     suCats,
		PasswdSteps:      steps,
		PasswdCategories: passwdCats,
		SuPrompts:        prompts,
	}, nil
}

// keywordsOf 找一个分类的关键词。
func keywordsOf(cats []contract.Category, name string) []string {
	for _, c := range cats {
		if c.Name == name {
			return c.Keywords
		}
	}
	return nil
}

// dangerFail 排一屏「危险规则表不成器」：环节与外壳句照老版那一处，六条失败共用一个入口。
func dangerFail(reason contract.CannotStartReason) *contract.CannotStart {
	reason.Head = message.HeadDangerRules
	return cannotStartReason("dangercheck", reason)
}

// loadDangerRules 读危险规则表：六项字段、四档等级、正则编译、示例与说明的宽度。
func loadDangerRules() ([]contract.DangerRule, *contract.CannotStart) {
	data, err := os.ReadFile(dangerRulesPath)
	if err != nil {
		return nil, dangerFail(contract.CannotStartReason{
			Kind:   contract.CannotStartTableRead,
			Place:  "读取危险命令检测规则",
			Value:  dangerRulesPath,
			Origin: err.Error(),
		})
	}
	lines, err := tokenize(data)
	if err != nil {
		return nil, dangerFail(contract.CannotStartReason{
			Kind:   contract.CannotStartTableParse,
			Place:  "危险命令检测规则",
			Value:  dangerRulesPath,
			Origin: err.Error(),
		})
	}
	if !hasArrayTable(lines, "rules") {
		return nil, dangerFail(contract.CannotStartReason{
			Kind:   contract.CannotStartTableEmpty,
			Place:  "危险命令检测规则",
			Value:  "rules",
			Origin: dangerRulesPath,
		})
	}

	items := arrayItems(lines, "rules")
	out := make([]contract.DangerRule, 0, len(items))
	for i, item := range items {
		if unknown := unknownRuleKeys(item); len(unknown) > 0 {
			return nil, dangerFail(contract.CannotStartReason{
				Kind:   contract.CannotStartTableUnknownField,
				Place:  "危险命令检测规则",
				Value:  strings.Join(unknown, ", "),
				Origin: message.DangerRuleKnownFields(),
			})
		}
		rule, bad := buildRule(item, i+1)
		if bad != nil {
			return nil, dangerFail(*bad)
		}
		out = append(out, rule)
	}
	return out, nil
}

// dangerRuleKeys 是危险规则条目认的六个键。
//
// 这就是「认哪些键」那条判据的唯一一份；`message.DangerRuleKnownFields` 里那句「出处」说的是
// 同一件事，`tables_test.go` 有一条把它钉在一起——加一项要两处一起改。
var dangerRuleKeys = map[string]bool{
	"name": true, "example": true, "reason": true,
	"regex": true, "risk_level": true, "enabled": true,
}

// unknownRuleKeys 规则条目里不认识的键。
func unknownRuleKeys(item map[string]string) []string {
	var out []string
	for k := range item {
		if !dangerRuleKeys[k] {
			out = append(out, k)
		}
	}
	sortStrings(out)
	return out
}

// buildRule 校验并编译一条规则：哪一格对不上就交回「哪一类 ＋ 几个参数」，句子由 message 拼。
func buildRule(item map[string]string, index int) (contract.DangerRule, *contract.CannotStartReason) {
	rule := contract.DangerRule{
		Name:    unquote(item["name"]),
		Example: unquote(item["example"]),
		Reason:  unquote(item["reason"]),
		Level:   unquote(item["risk_level"]),
		Enabled: true,
	}
	if strings.TrimSpace(rule.Name) == "" {
		return rule, &contract.CannotStartReason{Kind: contract.CannotStartDangerNoName, Index: index}
	}
	if !validRiskLevel(rule.Level) {
		return rule, &contract.CannotStartReason{
			Kind:  contract.CannotStartDangerBadLevel,
			Index: index,
			Value: rule.Level,
		}
	}
	if w := message.DisplayWidth(rule.Example); w > ruleTextLimit {
		return rule, &contract.CannotStartReason{
			Kind:   contract.CannotStartDangerExampleTooWide,
			Index:  index,
			Value:  rule.Name,
			Limit:  ruleTextLimit,
			Origin: strconv.Itoa(w),
		}
	}
	if w := message.DisplayWidth(rule.Reason); w > ruleTextLimit {
		return rule, &contract.CannotStartReason{
			Kind:   contract.CannotStartDangerReasonTooWide,
			Index:  index,
			Value:  rule.Name,
			Limit:  ruleTextLimit,
			Origin: strconv.Itoa(w),
		}
	}
	if v, ok := item["enabled"]; ok {
		switch strings.TrimSpace(unquote(v)) {
		case "false":
			rule.Enabled = false
		case "true":
			rule.Enabled = true
		default:
			return rule, &contract.CannotStartReason{
				Kind:  contract.CannotStartDangerBadEnabled,
				Index: index,
				Value: rule.Name,
			}
		}
	}
	raw := unquote(item["regex"])
	if strings.TrimSpace(raw) == "" {
		return rule, &contract.CannotStartReason{
			Kind:  contract.CannotStartDangerNoRegex,
			Index: index,
			Value: rule.Name,
		}
	}
	patterns := splitArray(raw)
	if len(patterns) == 0 {
		return rule, &contract.CannotStartReason{
			Kind:  contract.CannotStartDangerEmptyRegex,
			Index: index,
			Value: rule.Name,
		}
	}
	for _, p := range patterns {
		// 大小写不敏感：老版编译时统一加 `(?i)`（对位旧实现的 re.IGNORECASE），
		// 不照搬就会漏掉 `RM -RF /etc` 这一类写法。
		re, err := regexp.Compile("(?i)" + p)
		if err != nil {
			return rule, &contract.CannotStartReason{
				Kind:   contract.CannotStartDangerBadRegex,
				Index:  index,
				Value:  rule.Name,
				Origin: err.Error(),
			}
		}
		rule.Patterns = append(rule.Patterns, re)
	}
	return rule, nil
}

// validRiskLevel 判等级在不在四档里——取值来自契约常量，别处不再写第二份。
func validRiskLevel(level string) bool {
	switch level {
	case contract.RiskForbidden, contract.RiskHigh, contract.RiskMedium, contract.RiskLow:
		return true
	}
	return false
}

// 判据文件里两个数组标题的键名。单数，与 `keywords_passwd.conf` 的 `[[category]]` 同一套
// 写法：一份表一个标题，名字对得上眼就少一次「这个 s 是哪个」的迟疑。
const (
	errorCategoriesKey = "category"
	exitCategoriesKey  = "exit_code_category"
	suCategoriesKey    = "category_su"
	suPromptsKey       = "su_prompt"
)

// loadErrorKeywords 读错误分类表与 su 的两张表（同一份文件）：通用两组第一组不可为空，
// su 分类组与 su 提示语候选表整节必填。
func loadErrorKeywords() ([]contract.Category, []contract.Category, []contract.Category, []string, *contract.CannotStart) {
	data, err := os.ReadFile(errorKeywordsPath)
	if err != nil {
		return nil, nil, nil, nil, cannotStartReason("verdict", contract.CannotStartReason{
			Kind:   contract.CannotStartTableRead,
			Place:  "读取错误分类关键词",
			Value:  errorKeywordsPath,
			Origin: err.Error(),
		})
	}
	lines, err := tokenize(data)
	if err != nil {
		return nil, nil, nil, nil, cannotStartReason("verdict", contract.CannotStartReason{
			Kind:   contract.CannotStartTableParse,
			Place:  "错误分类关键词",
			Value:  errorKeywordsPath,
			Origin: err.Error(),
		})
	}
	for _, section := range []string{errorCategoriesKey, exitCategoriesKey, suCategoriesKey} {
		if unknown := unknownCategoryKeys(lines, section); len(unknown) > 0 {
			return nil, nil, nil, nil, cannotStartReason("verdict", contract.CannotStartReason{
				Kind:  contract.CannotStartTableUnknownField,
				Place: "错误分类关键词",
				Value: strings.Join(unknown, ", "),
			})
		}
	}

	cats, bad := buildCategories(lines, errorCategoriesKey, keywordCategoryRules)
	if bad != nil {
		return nil, nil, nil, nil, cannotStartReason("verdict", *bad)
	}
	if len(cats) == 0 {
		return nil, nil, nil, nil, cannotStartReason("verdict", contract.CannotStartReason{
			Kind:  contract.CannotStartCategoriesEmpty,
			Place: errorKeywordsPath,
		})
	}
	exitCats, bad := buildCategories(lines, exitCategoriesKey, keywordCategoryRules)
	if bad != nil {
		return nil, nil, nil, nil, cannotStartReason("verdict", *bad)
	}
	suCats, bad := loadSuCategories(lines)
	if bad != nil {
		return nil, nil, nil, nil, cannotStartReason("verdict", *bad)
	}
	prompts, bad := loadSuPrompts(lines)
	if bad != nil {
		return nil, nil, nil, nil, cannotStartReason("verdict", *bad)
	}
	return cats, exitCats, suCats, prompts, nil
}

// loadSuCategories 读 su 专用的分类组。
//
// 必填，缺了起不来：这一组整节消失，su 的六类就没有名字可用，一台 su 失败会落回原文兜底，
// 而它的原文里往往只有一句 PAM 提示——报告就再也说不清是哪一步断的。与同文件的
// `[[su_prompt]]` 同口径。
func loadSuCategories(lines []tomlLine) ([]contract.Category, *contract.CannotStartReason) {
	cats, bad := buildCategories(lines, suCategoriesKey, keywordCategoryRules)
	if bad != nil {
		return nil, bad
	}
	if len(cats) == 0 {
		return nil, &contract.CannotStartReason{
			Kind:   contract.CannotStartTableEmpty,
			Place:  "su 专用分类组",
			Value:  "[[" + suCategoriesKey + "]]",
			Origin: errorKeywordsPath,
		}
	}
	return cats, nil
}

// loadSuPrompts 读 su 的口令提示语候选表：一条一个 `[[su_prompt]]`，只有一个键 `prompt`。
//
// 必填（ADR-0076 决定 4）：整节缺了或一条都没有，闸门那条「触发词不许命中 su 提示语」就
// 无从下手，撞一格的代价是把口令写进不相干的提示——所以按配置错误报，与其余必填项同形。
func loadSuPrompts(lines []tomlLine) ([]string, *contract.CannotStartReason) {
	items := arrayItems(lines, suPromptsKey)
	out := make([]string, 0, len(items))
	for i, item := range items {
		for k := range item {
			if k != "prompt" {
				return nil, &contract.CannotStartReason{
					Kind:  contract.CannotStartTableUnknownField,
					Place: "su 提示语候选表",
					Value: k,
				}
			}
		}
		text := unquote(item["prompt"])
		if strings.TrimSpace(text) == "" {
			return nil, &contract.CannotStartReason{
				Kind:  contract.CannotStartSuPromptEmpty,
				Place: "su 提示语候选表",
				Index: i + 1,
			}
		}
		out = append(out, text)
	}
	if len(out) == 0 {
		return nil, &contract.CannotStartReason{
			Kind:   contract.CannotStartTableEmpty,
			Place:  "su 提示语候选表",
			Value:  "[[" + suPromptsKey + "]]",
			Origin: errorKeywordsPath,
		}
	}
	return out, nil
}

// unknownCategoryKeys 分类条目里不认识的键。
func unknownCategoryKeys(lines []tomlLine, section string) []string {
	var out []string
	for _, item := range arrayItems(lines, section) {
		for k := range item {
			if k != "name" && k != "keywords" && k != "tip" {
				out = append(out, k)
			}
		}
	}
	sortStrings(out)
	return out
}

// categoryRules 是分类校验里随表不同的那几处：三条错名、放在哪个块（`Place`）、
// 关键词空项那一句要不要点出第几条。
//
// 两张表（错误分类关键词、改密提示词）的这三条检查一模一样，只有名字与措辞不同——
// 所以差别收在这一格里，循环只留一份。
type categoryRules struct {
	NoName           contract.CannotStartKind
	Duplicate        contract.CannotStartKind
	EmptyItem        contract.CannotStartKind
	Place            string
	IndexOnEmptyItem bool
}

// 错误分类表那三块（`category`／`exit_code_category`／`su_category`）共用一套错名：
// 三块是同一种表，只是各说各的分类组；空项那一句不带条目号。
var keywordCategoryRules = categoryRules{
	NoName:    contract.CannotStartKeywordCatNoName,
	Duplicate: contract.CannotStartKeywordCatDuplicate,
	EmptyItem: contract.CannotStartKeywordCatEmptyItem,
}

// 改密提示词表的 `category` 块：措辞里带「第 N 条 category」，空项也要点出第几条。
var passwdCategoryRules = categoryRules{
	NoName:           contract.CannotStartPasswdCatNoName,
	Duplicate:        contract.CannotStartPasswdCatDuplicate,
	EmptyItem:        contract.CannotStartPasswdCatEmptyItem,
	Place:            "category",
	IndexOnEmptyItem: true,
}

// buildCategories 把某个数组表建成分类清单：名字非空、同块内不许重名、关键词里不许有空项。
//
// 重名只查**这一次调用**里的那一块：`category` 与 `exit_code_category` 各是一次调用，两块的
// 分类名撞上不算错——它们是两张互不相干的表。
//
// 第三件（关键词空项）今天走不到：`splitArray` 已经把空项丢掉了。留着它是防御——删掉之后，
// 哪天 `splitArray` 改了丢弃策略，「关键词里有个空项」就会静默通过，而它是配置写坏了。
func buildCategories(lines []tomlLine, section string, rules categoryRules) ([]contract.Category, *contract.CannotStartReason) {
	reason := func(kind contract.CannotStartKind) *contract.CannotStartReason {
		return &contract.CannotStartReason{Kind: kind, Place: rules.Place}
	}

	var out []contract.Category
	seen := make(map[string]int, len(arrayItems(lines, section)))
	for i, item := range arrayItems(lines, section) {
		c := contract.Category{
			Name:     unquote(item["name"]),
			Keywords: splitArray(item["keywords"]),
			Tip:      unquote(item["tip"]),
		}
		if strings.TrimSpace(c.Name) == "" {
			bad := reason(rules.NoName)
			bad.Index = i + 1
			return nil, bad
		}
		if first, ok := seen[c.Name]; ok {
			bad := reason(rules.Duplicate)
			bad.Index, bad.Limit, bad.Value = first, i+1, c.Name
			return nil, bad
		}
		seen[c.Name] = i + 1
		for _, kw := range c.Keywords {
			if strings.TrimSpace(kw) == "" {
				bad := reason(rules.EmptyItem)
				bad.Value = c.Name
				if rules.IndexOnEmptyItem {
					bad.Index = i + 1
				}
				return nil, bad
			}
		}
		out = append(out, c)
	}
	return out, nil
}

// loadPasswdKeywords 读改密提示词表：step 与 category 两块。
func loadPasswdKeywords() ([]contract.PasswdStep, []contract.Category, *contract.CannotStart) {
	data, err := os.ReadFile(passwdKeywordsPath)
	if err != nil {
		return nil, nil, cannotStartReason("config", contract.CannotStartReason{
			Kind:   contract.CannotStartTableRead,
			Place:  "读取改密配置",
			Value:  passwdKeywordsPath,
			Origin: err.Error(),
		})
	}
	lines, err := tokenize(data)
	if err != nil {
		return nil, nil, cannotStartReason("config", contract.CannotStartReason{
			Kind:   contract.CannotStartTableParse,
			Place:  "改密配置",
			Value:  passwdKeywordsPath,
			Origin: err.Error(),
		})
	}
	for _, section := range []string{"step", "category"} {
		for _, item := range arrayItems(lines, section) {
			for k := range item {
				if section == "step" && (k == "keywords" || k == "value" || k == "max") {
					continue
				}
				if section == "category" && (k == "name" || k == "keywords" || k == "tip") {
					continue
				}
				return nil, nil, cannotStartReason("config", contract.CannotStartReason{
					Kind:  contract.CannotStartTableUnknownField,
					Place: "改密配置",
					Value: k,
				})
			}
		}
	}

	stepItems := arrayItems(lines, "step")
	if len(stepItems) == 0 {
		return nil, nil, cannotStartReason("config", contract.CannotStartReason{
			Kind:   contract.CannotStartPasswdEmptyStep,
			Origin: passwdKeywordsPath,
		})
	}
	var steps []contract.PasswdStep
	for i, item := range stepItems {
		step := contract.PasswdStep{
			Keywords: splitArray(item["keywords"]),
			Value:    unquote(item["value"]),
		}
		if len(step.Keywords) == 0 {
			return nil, nil, cannotStartReason("config", contract.CannotStartReason{
				Kind:  contract.CannotStartPasswdStepNoKeywords,
				Place: "step",
				Index: i + 1,
			})
		}
		for _, kw := range step.Keywords {
			if strings.TrimSpace(kw) == "" {
				return nil, nil, cannotStartReason("config", contract.CannotStartReason{
					Kind:  contract.CannotStartPasswdStepEmptyItem,
					Place: "step",
					Index: i + 1,
				})
			}
		}
		switch step.Value {
		case contract.PasswdValueCurrent, contract.PasswdValueNew:
		default:
			return nil, nil, cannotStartReason("config", contract.CannotStartReason{
				Kind:  contract.CannotStartPasswdStepBadValue,
				Place: "step",
				Index: i + 1,
				Value: step.Value,
			})
		}
		if maxRaw := strings.TrimSpace(unquote(item["max"])); maxRaw != "" {
			n, err := atoi(maxRaw)
			if err != nil || n < 1 {
				return nil, nil, cannotStartReason("config", contract.CannotStartReason{
					Kind:  contract.CannotStartPasswdStepBadMax,
					Place: "step",
					Index: i + 1,
					Value: maxRaw,
				})
			}
			step.Max = n
		}
		if step.Max < 1 {
			return nil, nil, cannotStartReason("config", contract.CannotStartReason{
				Kind:  contract.CannotStartPasswdStepBadMax,
				Place: "step",
				Index: i + 1,
				Value: "0",
			})
		}
		steps = append(steps, step)
	}

	cats, bad := buildCategories(lines, "category", passwdCategoryRules)
	if bad != nil {
		return nil, nil, cannotStartReason("config", *bad)
	}
	return steps, cats, nil
}

// atoi 把一段数字文本转成整数。
func atoi(s string) (int, error) {
	n := 0
	if s == "" {
		return 0, fmt.Errorf("空值")
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			return 0, fmt.Errorf("不是整数")
		}
		n = n*10 + int(r-'0')
	}
	return n, nil
}
