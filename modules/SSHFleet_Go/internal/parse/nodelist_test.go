package parse

import (
	"sshfleet/internal/contract"
	"sshfleet/internal/message"

	"strings"
	"testing"
)

// 读清单那一段：文件与内联两种形态同一条口径（BOM、`#` 注释、空行、变长列、双引号）。

func TestReadManifestFromFile(t *testing.T) {
	dir := t.TempDir()
	path := writeFile(t, dir, "nodes.csv", "\ufeff# 注释行\n\n10.0.0.1,22,root,pw\n10.0.0.2\n")

	m, fail := readManifest(path)
	if fail != nil {
		t.Fatalf("读不成器：%s", message.CannotStartBody(*fail).Text())
	}
	if len(m.rows) != 2 {
		t.Fatalf("应当读到两行，拿到 %d 行：%v", len(m.rows), m.rows)
	}
	if strings.TrimSpace(m.rows[0][0]) != "10.0.0.1" {
		t.Fatalf("BOM 或注释行没处理干净：%q", m.rows[0][0])
	}
	if m.inline {
		t.Fatal("给的是文件，不该判成内联")
	}
}

func TestReadManifestFromInlineRecord(t *testing.T) {
	m, fail := readManifest("10.0.0.9,22,root,pw")
	if fail != nil {
		t.Fatalf("读不成器：%s", message.CannotStartBody(*fail).Text())
	}
	if !m.inline {
		t.Fatal("内联记录应当判成 inline")
	}
	if len(m.rows) != 1 || m.rows[0][0] != "10.0.0.9" {
		t.Fatalf("内联记录读出来的行不对：%v", m.rows)
	}
}

// 首行首列不是 IP 且这一行有逗号：当表头移除，并留一句提示（老版会打出来）。
func TestReadManifestDropsHeader(t *testing.T) {
	dir := t.TempDir()
	path := writeFile(t, dir, "nodes.csv", "ip,port,user,password\n10.0.0.1,22,root,pw\n")

	m, fail := readManifest(path)
	if fail != nil {
		t.Fatalf("读不成器：%s", message.CannotStartBody(*fail).Text())
	}
	if len(m.rows) != 1 {
		t.Fatalf("表头没被移除：%v", m.rows)
	}
	if !m.headerDropped {
		t.Fatal("移除表头要留一句提示，否则使用者不知道少的那台去哪了")
	}
}

func TestReadManifestRejectsEmptyFile(t *testing.T) {
	dir := t.TempDir()
	path := writeFile(t, dir, "empty.csv", "")

	_, fail := readManifest(path)
	if fail == nil {
		t.Fatal("空文件应当起不来")
	}
	if say := message.CannotStartBody(*fail).Text(); !strings.Contains(say, "CSV 文件为空") {
		t.Fatalf("话不对：%s", say)
	}
}

// 既不是文件、也不像一条记录：报「文件读不到」，并给一条去路。
func TestReadManifestRejectsNeitherFileNorRecord(t *testing.T) {
	_, fail := readManifest("这不是文件也不是记录")
	if fail == nil {
		t.Fatal("应当起不来")
	}
	say := message.CannotStartBody(*fail).Text()
	if !strings.Contains(say, "-f 参数指定的文件读不到：这不是文件也不是记录") {
		t.Fatalf("话不对：%s", say)
	}
	if !strings.Contains(say, "提示：") {
		t.Fatalf("没给去路：%s", say)
	}
}

func TestReadManifestRejectsNewlineInInline(t *testing.T) {
	_, fail := readManifest("10.0.0.1,22,root,pw\n10.0.0.2")
	if fail == nil {
		t.Fatal("内联值里有换行应当起不来")
	}
	if say := message.CannotStartBody(*fail).Text(); !strings.Contains(say, "内联值里不能有换行") {
		t.Fatalf("话不对：%s", say)
	}
}

// 双引号不配对：说清第几行、引号要成对。
func TestReadManifestReportsSyntaxError(t *testing.T) {
	dir := t.TempDir()
	path := writeFile(t, dir, "bad.csv", "10.0.0.1,\"22,root\n")

	_, fail := readManifest(path)
	if fail == nil {
		t.Fatal("引号不配对应当起不来")
	}
	if say := message.CannotStartBody(*fail).Text(); !strings.Contains(say, "CSV 的双引号要成对出现") {
		t.Fatalf("话不对：%s", say)
	}
}

// 七列：短行补齐、第 8 列起忽略且不报错（多余的列不该让这一行起不来）。
func TestNodeColumns(t *testing.T) {
	if nodeColumns != 7 {
		t.Fatalf("清单是七列，got %d", nodeColumns)
	}
	short := padRow([]string{"10.0.0.1"})
	if len(short) != 7 {
		t.Fatalf("短行要补齐到七格：%v", short)
	}
	if short[6] != "" {
		t.Fatalf("补出来的是空格子：%q", short[6])
	}

	cfg := &settings{account: account{Port: 22, User: "root", Password: "pw"}}
	nodes, fail := buildNodes([][]string{{"10.0.0.1", "22", "root", "pw", "", "", "", "多余"}}, cfg, contract.ModeCommand, false, false)
	if fail != nil {
		t.Fatalf("第 8 列不该让这一行起不来：%s", message.CannotStartBody(*fail).Text())
	}
	if len(nodes) != 1 || nodes[0].Password != "pw" {
		t.Fatalf("多出来的列该被丢掉，其余照旧：%+v", nodes)
	}
}

// —— 逐台补全 ——

func TestBuildNodesFallsBackToConfig(t *testing.T) {
	cfg := &settings{account: account{Port: 10022, User: "jx", Password: "cfg-pw"}}

	nodes, fail := buildNodes([][]string{{"10.0.0.1"}}, cfg, contract.ModeCommand, false, false)
	if fail != nil {
		t.Fatalf("不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	if len(nodes) != 1 {
		t.Fatalf("应当补出一台：%v", nodes)
	}
	got := nodes[0]
	if got.Port != "10022" || got.User != "jx" || got.Password != "cfg-pw" {
		t.Fatalf("没按配置兜底：%+v", got)
	}
}

func TestBuildNodesPrefersListColumns(t *testing.T) {
	cfg := &settings{account: account{Port: 22, User: "cfg", Password: "cfg-pw"}}

	nodes, fail := buildNodes([][]string{{"10.0.0.2", "2222", "root", "list-pw"}}, cfg, contract.ModeCommand, false, false)
	if fail != nil {
		t.Fatalf("不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	got := nodes[0]
	if got.Port != "2222" || got.User != "root" || got.Password != "list-pw" {
		t.Fatalf("清单列没优先：%+v", got)
	}
}

// 所有行的毛病一次收齐，不让人改一行跑一次。
func TestBuildNodesCollectsAllErrors(t *testing.T) {
	cfg := &settings{account: account{Port: 22, User: "root", Password: "pw"}}

	_, fail := buildNodes([][]string{
		{"10.0.0.1", "0", "root", "pw"},
		{"10.0.0.300", "22", "root", "pw"},
		{"", "22", "root", "pw"},
	}, cfg, contract.ModeCommand, false, false)
	if fail == nil {
		t.Fatal("三行都坏，应当起不来")
	}
	say := message.CannotStartBody(*fail).Text()
	for _, want := range []string{
		"发现以下错误:",
		"行 1 (IP: 10.0.0.1): - 端口必须是1-65535之间的整数",
		"行 2 (IP: 10.0.0.300): - IP格式不正确",
		"行 3 (IP: 空值): - IP 没写",
	} {
		if !strings.Contains(say, want) {
			t.Fatalf("少了这一段：%q\n实际：%s", want, say)
		}
	}
}

// 用了 -k 却没有私钥：按行报出来，并给出两条去路。
func TestBuildNodesNeedsKeyWhenKeyMode(t *testing.T) {
	cfg := &settings{account: account{Port: 22, User: "root", Password: "pw"}}

	_, fail := buildNodes([][]string{{"10.0.0.1", "22", "root"}}, cfg, contract.ModeCommand, true, false)
	if fail == nil {
		t.Fatal("用了 -k 没私钥应当起不来")
	}
	if say := message.CannotStartBody(*fail).Text(); !strings.Contains(say, "用了 -k，但没有找到可用的私钥") {
		t.Fatalf("话不对：%s", say)
	}
}

// 清单第 7 列写了私钥口令却没加 -k：节点照常补出，列事实记「用不到却有值」并出一句提示。
func TestBuildNodesWarnsUnusedKey(t *testing.T) {
	cfg := &settings{account: account{Port: 22, User: "root", Password: "pw"}}
	rows := [][]string{{"10.0.0.1", "22", "root", "pw", "", "", "kpass"}}

	_, fail := buildNodes(rows, cfg, contract.ModeCommand, false, false)
	if fail != nil {
		t.Fatalf("没加 -k 之外不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	rules := columnRules(contract.ModeCommand, false, false)
	facts := manifestFactsWithRules(rows, rules)
	if facts.Columns[6].Fill != contract.ColumnFillUnusedFilled {
		t.Fatalf("第 7 列该记「用不到却有值」：%+v", facts.Columns[6])
	}
	notices := unusedColumnNoticesAt(rows, nil, facts, rules)
	if len(notices) != 1 || notices[0].Kind != contract.NoticeUnusedColumn ||
		notices[0].Column != 7 || notices[0].Role != contract.ColumnRoleKeyPassword {
		t.Fatalf("没提醒「配了私钥口令没用上」：%v", notices)
	}
	if len(notices[0].Rows) != 1 || notices[0].Rows[0] != 1 {
		t.Fatalf("行号要给对：%v", notices[0].Rows)
	}
}

// -k 时第 4 列装的是私钥路径，第 7 列是它的口令：两格同源取用。
func TestBuildNodesKeyColumns(t *testing.T) {
	cfg := &settings{account: account{Port: 22, User: "root"}}

	nodes, fail := buildNodes([][]string{{"10.0.0.1", "22", "root", "/k/id_rsa", "", "", "kpass"}}, cfg, contract.ModeCommand, true, false)
	if fail != nil {
		t.Fatalf("不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	if nodes[0].Key != "/k/id_rsa" || nodes[0].KeyPassword != "kpass" {
		t.Fatalf("私钥与口令没取对：%+v", nodes[0])
	}
	if nodes[0].Password != "" {
		t.Fatalf("-k 时第 4 列是私钥路径，不该再有一个密码：%q", nodes[0].Password)
	}
}

// su 的两列：账号只认第 5 列（配置里没有这一项），口令第 6 列留空时按配置兜底。
func TestBuildNodesSuColumns(t *testing.T) {
	cfg := &settings{account: account{Port: 22, User: "root", Password: "pw"}, credentialCfg: credentialCfg{SuPassword: "cfg-su-pw"}}

	nodes, fail := buildNodes([][]string{
		{"10.0.0.1", "22", "root", "pw", "ops", "ops-pw"},
		{"10.0.0.2", "22", "root", "pw", "dba", ""},
	}, cfg, contract.ModeCommand, false, true)
	if fail != nil {
		t.Fatalf("不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	if nodes[0].SuUser != "ops" || nodes[0].SuPassword != "ops-pw" {
		t.Fatalf("第 5、6 列没取对：%+v", nodes[0])
	}
	if nodes[1].SuUser != "dba" || nodes[1].SuPassword != "cfg-su-pw" {
		t.Fatalf("口令没按配置兜底：%+v", nodes[1])
	}
}

// --su 下缺账号、缺口令、口令带换行、账号写法不对：各报一条，行号是清单里的行号。
func TestBuildNodesSuCannotStart(t *testing.T) {
	cfg := &settings{account: account{Port: 22, User: "root", Password: "pw"}}

	cases := []struct {
		name string
		row  []string
		want string
	}{
		{"缺账号", []string{"10.0.0.1", "22", "root", "pw", "", "ops-pw"}, "su 目标账号为空"},
		{"缺口令", []string{"10.0.0.1", "22", "root", "pw", "ops", ""}, "su 目标口令为空"},
		{"口令含换行", []string{"10.0.0.1", "22", "root", "pw", "ops", "a\nb"}, "su 目标口令里有换行"},
		{"账号以短横开头", []string{"10.0.0.1", "22", "root", "pw", "-ops", "ops-pw"}, "su 目标账号的写法不对"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			_, fail := buildNodes([][]string{c.row}, cfg, contract.ModeCommand, false, true)
			if fail == nil {
				t.Fatal("应当起不来")
			}
			say := message.CannotStartBody(*fail).Text()
			if !strings.Contains(say, c.want) {
				t.Fatalf("话不对：%s", say)
			}
			if !strings.Contains(say, "行 1") {
				t.Fatalf("要带行号：%s", say)
			}
		})
	}
}

// 整条解析路径：读配置、读判据表、读清单，最后纸上「对谁做」那一格有值、
// 提示挂在纸上（由塔尖打）、运行上下文封好了。01 号单留下的那条路径级断点在这里合上。
func TestRunFillsNodesAndNotices(t *testing.T) {
	dir := writeTempConfig(t)
	writeFile(t, dir, "nodes.csv", "ip,port,user,password\n10.0.0.1,22,root,pw\n")

	_, plan, _, fail, _ := Run([]string{"sshfleet", "-f", "nodes.csv", "-c", "uptime"}, "9.9.9")
	if fail != nil {
		t.Fatalf("不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	if plan == nil {
		t.Fatal("没交回纸")
	}
	if len(plan.Nodes) != 1 || plan.Nodes[0].IP != "10.0.0.1" {
		t.Fatalf("「对谁做」那一格不对：%+v", plan.Nodes)
	}
	if len(plan.Notices) != 1 {
		t.Fatalf("表头提示没挂到纸上：%+v", plan.Notices)
	}
	if len(plan.RunMeta) == 0 {
		t.Fatal("运行上下文没封")
	}
	if plan.Resources.Manifest != "nodes.csv" {
		t.Fatalf("「执行资源」那一格不对：%q", plan.Resources.Manifest)
	}
}

// 清单报错与未用列提示的行号是文件里的物理行号：跳过注释、空行与表头后仍与打开文件看到的一致。
func TestManifestLineNumbersUseFileLines(t *testing.T) {
	dir := writeTempConfig(t)
	writeFile(t, dir, "nodes.csv", "# 节点表\nip,port,user,password\n10.0.0.1,0,root,pw\n\n10.0.0.2,22,root,pw,,,kpass\n")
	cfg, err := load()
	if err != nil {
		t.Fatalf("临时配置读不通：%v", err)
	}
	s := scan([]string{"sshfleet", "-f", "nodes.csv", "-c", "uptime"})
	_, _, fail := buildPlan(cfg, s)
	if fail == nil {
		t.Fatal("第二行端口 0 应当起不来")
	}
	if say := message.CannotStartBody(*fail).Text(); !strings.Contains(say, "行 3 (IP: 10.0.0.1)") {
		t.Fatalf("报错行号该是文件第 3 行：%s", say)
	}

	writeFile(t, dir, "nodes.csv", "# 节点表\nip,port,user,password\n10.0.0.1,22,root,pw\n\n10.0.0.2,22,root,pw,,,kpass\n")
	p, _, fail := buildPlan(cfg, s)
	if fail != nil {
		t.Fatalf("不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	notice, ok := noticeByColumn(p.Notices, 7)
	if !ok {
		t.Fatalf("没生成第 7 列未用提示：%+v", p.Notices)
	}
	if len(notice.Rows) != 1 || notice.Rows[0] != 5 {
		t.Fatalf("提示行号该是文件第 5 行：%v", notice.Rows)
	}
}

// —— 前导零（2026-11-10，审计 06-H1）——

// 带前导零的那串不能被当内联记录收下：收下就送进凭据预检、拿去连机器了。
// 起不来即可——报的是「文件读不到」还是「IP 不对」不影响这条判据，
// 要紧的是它没走进内联那条路。
func TestReadManifestRejectsLeadingZeroInline(t *testing.T) {
	m, fail := readManifest("010.0.0.1,22,root,pw")
	if fail == nil {
		t.Fatalf("前导零的记录不该被收下：inline=%v rows=%v", m.inline, m.rows)
	}
	if m.inline {
		t.Fatal("更不该判成内联记录——那正是 06-H1 的那条退步")
	}
}

// 引号不成对的内联值不成器：与遮罩侧同结论（那边原样返回、这边拒绝）。
//
// 拒的理由是「找不到这个文件、也不像一条内联记录」——取值判定在前，语法错在后（ADR-0052）。
func TestReadManifestRejectsMalformedInline(t *testing.T) {
	for _, raw := range []string{
		`10.0.0.1,22,root,p"w`,
		`10.0.0.1,22,ro"ot,pw`,
	} {
		if _, fail := readManifest(raw); fail == nil {
			t.Errorf("%q 该被拒", raw)
		}
	}
}

// TestManifestKeepsPasswordWhitespace 口令首尾的空格是口令的一部分：判缺看去空白后的值，
// 送出去的是原值。之前拿 TrimSpace 的结果当口令，`" lead and trail "` 必失败。
func TestManifestKeepsPasswordWhitespace(t *testing.T) {
	dir := writeTempConfig(t)
	manifest := writeFile(t, dir, "space.csv", "10.0.0.1,22,root, pw ,ops, op pass \n")

	cfg, err := load()
	if err != nil {
		t.Fatalf("临时配置读不通：%v", err)
	}
	s := scan([]string{"sshfleet", "-f", manifest, "-c", "id", "--su"})
	p, _, fail := buildPlan(cfg, s)
	if fail != nil {
		t.Fatalf("不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	if len(p.Nodes) != 1 {
		t.Fatalf("应当读到一台，实际 %d", len(p.Nodes))
	}
	if got := p.Nodes[0].Password; got != " pw " {
		t.Fatalf("登录口令的首尾空格被削了：%q", got)
	}
	if got := p.Nodes[0].SuPassword; got != " op pass " {
		t.Fatalf("su 口令的首尾空格被削了：%q", got)
	}
}
