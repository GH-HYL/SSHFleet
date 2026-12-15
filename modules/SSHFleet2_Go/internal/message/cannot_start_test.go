package message

import (
	"go/ast"
	"go/parser"
	"go/token"
	"path/filepath"
	"strconv"
	"strings"
	"testing"

	"sshfleet2/internal/contract"
)

// 分类重名那两句（自定义区）：条目号从 1 起，句子只在这里成形。
//
// 两张表的句子只差前面那一截前缀——错误分类表是「错误分类关键词第 N 条…」，改密表是
// 「改密配置第 N 条 category…」；名字与两个条目号的位置一致，正是 dev 定的形状。
func TestCannotStartDuplicateCategoryText(t *testing.T) {
	cases := []struct {
		name string
		c    contract.CannotStart
		want string
	}{
		{
			name: "错误分类关键词同块重名",
			c: contract.CannotStart{Reason: contract.CannotStartReason{
				Kind:  contract.CannotStartKeywordCatDuplicate,
				Index: 1,
				Limit: 3,
				Value: "上传回滚未清干净",
			}},
			want: "错误分类关键词第 1 条与第 3 条重名：上传回滚未清干净",
		},
		{
			name: "改密配置 category 同块重名",
			c: contract.CannotStart{Reason: contract.CannotStartReason{
				Kind:  contract.CannotStartPasswdCatDuplicate,
				Place: "category",
				Index: 2,
				Limit: 4,
				Value: "改密成功",
			}},
			want: "改密配置第 2 条 category 与第 4 条重名：改密成功",
		},
	}
	for _, c := range cases {
		if got := CannotStartBody(c.c).Text(); got != c.want {
			t.Fatalf("%s：\n got  %q\n want %q", c.name, got, c.want)
		}
	}
}

// 每一个类别都得有自己的模板（自定义区）。
//
// 漏写的后果不成比例：那一屏正要打在报错路径上，兜底句一上去，使用者看到的就不是
// 「哪条配置怎么错了」，而是一句内部缺陷。所以这条测试盯的是「有没有落成兜底」，
// 而不是「会不会崩」——兜底之后已经不会崩了，盯崩等于什么都不盯。
//
// 两条路各走一遍：整屏的原因走 `reasonText`，逐行报告里的一条走 `rowItemText`。
// 同一个类别只要有一条路说得出话就算有模板，两条都落兜底才算漏写——这样不必在这里
// 写第二份「哪些类别属于逐行报告」的分类，那个分类换个名字就过期了。
//
// 类别清单从契约源码里读，不在这里手抄一份：手抄的名单自己也要人维护，等于把要防的事
// 挪了个地方。先例是 `exec_log_test.go` 用 `go/parser` 读塔尖源码的那一条。
func TestEveryCannotStartKindHasTemplate(t *testing.T) {
	kinds := cannotStartKinds(t)
	if len(kinds) < 2 {
		t.Fatalf("从契约源码里只读出 %d 个类别，判据本身失效了", len(kinds))
	}
	// 格子给满：有两类的模板就是那一句系统原话，留空会让它们看起来「没有话」。
	filled := contract.CannotStartReason{Place: "某一格", Value: "某个值", Origin: "系统原话"}
	for _, k := range kinds {
		whole := filled
		whole.Kind = k.kind

		item := filled
		item.Kind = k.kind
		inRows := contract.CannotStartReason{
			Kind: contract.CannotStartNodeRows,
			Rows: []contract.CannotStartRow{{Line: 1, IP: "10.0.0.1", Items: []contract.CannotStartReason{item}}},
		}

		direct := CannotStartBody(contract.CannotStart{Reason: whole}).Text()
		rowText := CannotStartBody(contract.CannotStart{Reason: inRows}).Text()
		if strings.Contains(direct, missingTemplatePrefix) && strings.Contains(rowText, missingTemplatePrefix) {
			t.Errorf("%s 两条路上都落成兜底句：%s", k.name, direct)
		}
	}
}

// cannotStartKind 是契约里一条类别常量：名字留着报错用，值拿去查询。
type cannotStartKind struct {
	name string
	kind contract.CannotStartKind
}

// cannotStartKinds 从 `../contract/cannot_start.go` 的常量声明里收全部类别。
//
// 只认「类型写着 CannotStartKind、值是字符串字面量」那一种写法——类别只有一个源头，
// 换了写法这条会读空，上面那条就会因为「一条都没读出来」直接红，不会静默放过。
func cannotStartKinds(t *testing.T) []cannotStartKind {
	t.Helper()
	path := filepath.Join("..", "contract", "cannot_start.go")
	file, err := parser.ParseFile(token.NewFileSet(), path, nil, 0)
	if err != nil {
		t.Fatalf("读不到契约源码 %s：%v", path, err)
	}

	var out []cannotStartKind
	for _, decl := range file.Decls {
		gen, ok := decl.(*ast.GenDecl)
		if !ok || gen.Tok != token.CONST {
			continue
		}
		for _, spec := range gen.Specs {
			value, ok := spec.(*ast.ValueSpec)
			if !ok || len(value.Values) == 0 || len(value.Names) == 0 {
				continue
			}
			typ, ok := value.Type.(*ast.Ident)
			if !ok || typ.Name != "CannotStartKind" {
				continue
			}
			lit, ok := value.Values[0].(*ast.BasicLit)
			if !ok || lit.Kind != token.STRING {
				continue
			}
			text, err := strconv.Unquote(lit.Value)
			if err != nil {
				t.Fatalf("%s 里那个类别取不出字符串值：%v", path, err)
			}
			out = append(out, cannotStartKind{name: value.Names[0].Name, kind: contract.CannotStartKind(text)})
		}
	}
	return out
}
