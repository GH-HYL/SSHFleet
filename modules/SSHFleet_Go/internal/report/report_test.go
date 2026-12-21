package report

// 报告站那一个入口：写出来的是什么、解不开时怎么收场。
//
// 逐字版式在 `message` 的 stats_test.go 里判（那边的期望值是从老版真跑产物录的）；
// 这里判的是本站自己的事——落盘、遮秘密、拿不到运行上下文时不顶包。

import (
	"encoding/base64"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"sshfleet/internal/archive"
	"sshfleet/internal/contract"
)

// runPaths 造一份落点并把当前目录挪到临时目录：收尾那条 `latest_history` 建在当前目录，
// 挪过去才不会往仓库里落链接。历史根建一个空的，链接那一步就什么都不做。
func runPaths(t *testing.T) archive.Paths {
	t.Helper()
	dir := t.TempDir()
	t.Chdir(dir)
	if err := os.MkdirAll(contract.HistoryDir, 0o755); err != nil {
		t.Fatalf("建历史根失败：%v", err)
	}
	assets := filepath.Join(dir, "assets")
	if err := os.MkdirAll(assets, 0o755); err != nil {
		t.Fatalf("建归档原料目录失败：%v", err)
	}
	return archive.Paths{
		Root:   contract.HistoryDir,
		Assets: assets,
		Report: filepath.Join(dir, "report.txt"),
	}
}

// ledgerForRun 造一张与 runMetaVector 那段密文配套的第三张纸：那份密文里装的是
// `sshfleet -f nodes.csv -c uptime`，一次成功、1 台。
func ledgerForRun(t *testing.T) contract.Ledger {
	t.Helper()
	sealed, err := base64.StdEncoding.DecodeString(runMetaVector)
	if err != nil {
		t.Fatalf("样本本身解不开：%v", err)
	}
	return contract.Ledger{
		Total: 1, Done: 1, Verify: "通过",
		SuccessCounts: 1, SuccessCategory: "执行成功",
		CategoryIPs: []contract.CategoryIPs{{Category: "执行成功", IPs: []string{"10.0.0.1"}}},
		Resources: contract.Resources{
			Manifest:      "10.0.0.1,22,root,pw",
			ManifestFacts: contract.ManifestFacts{MaskColumns: []int{3, 5, 6}},
		},
		RunMeta: contract.RunMeta(sealed),
	}
}

// TestRunWritesReport 报告落在给的那条路径上，第一段吃的是解出来的原值，
// 节点清单那一行是遮过的内联记录。
func TestRunWritesReport(t *testing.T) {
	paths := runPaths(t)
	if _, err := Run(ledgerForRun(t), paths); err != nil {
		t.Fatalf("写报告失败：%v", err)
	}

	data, err := os.ReadFile(paths.Report)
	if err != nil {
		t.Fatalf("报告没落下：%v", err)
	}
	text := string(data)

	for _, want := range []string{
		"【执行命令】 \n  sshfleet -f nodes.csv -c uptime\n",
		"  执行模式： 命令模式\n",
		"  执行命令： uptime\n",
		"  节点清单： 10.0.0.1,22,root,****\n",
		"  节点数量： 1\n",
		"执行成功（1）：\n10.0.0.1\n",
	} {
		if !strings.Contains(text, want) {
			t.Fatalf("报告里缺了一句 %q\n全文：%s", want, text)
		}
	}
	if strings.Contains(text, "root,pw") {
		t.Fatalf("清单里的密码没遮就落盘了：%s", text)
	}
}

// runMetaPasswdVector 由 internal/parse 封出来的一段改密运行上下文：命令行是裸开关，
// 新密码不进运行上下文（逐台在清单第 5 列）。
const runMetaPasswdVector = "Adul550sKE//8tYFkC7mFVV8qNjjawElNlQMIzgL0J4Rvqq4aSQ4rpspSzExn75nKGOYl32MEZs+NNTMmnepAeMJzE/qDNp7AlY7oLAi49mdrToMJkxXoltHLbdDZjF/eescT6onN6mHObgMluFVLuj9pSV5eauWQk0/r8UCoaU521mvn2C9tmjaebdUmOvRbePpGluKhQ=="

// TestReportPasswdManifestMasked 改密模式（内联清单）：报告的新密码行只写固定来源说明；
// 内联清单第 5 列按凭据遮。归档副本的遮罩另由 TestReportPasswdArchiveCopyMasked 判。
func TestReportPasswdManifestMasked(t *testing.T) {
	sealed, err := base64.StdEncoding.DecodeString(runMetaPasswdVector)
	if err != nil {
		t.Fatalf("样本本身解不开：%v", err)
	}
	l := contract.Ledger{
		Total: 1, Done: 1, Verify: "通过",
		SuccessCounts: 1, SuccessCategory: "改密成功",
		CategoryIPs: []contract.CategoryIPs{{Category: "改密成功", IPs: []string{"127.0.0.1"}}},
		Resources: contract.Resources{
			Manifest: "10.0.0.1,22,root,rootpw,newpass,supw,keypw",
			ManifestFacts: contract.ManifestFacts{
				MaskColumns: []int{3, 4, 5, 6},
			},
		},
		RunMeta: contract.RunMeta(sealed),
	}

	paths := runPaths(t)
	if _, cannot := Run(l, paths); cannot != nil {
		t.Fatalf("写报告失败：%v", cannot)
	}
	data, err := os.ReadFile(paths.Report)
	if err != nil {
		t.Fatalf("报告没落下：%v", err)
	}
	text := string(data)

	if !strings.Contains(text, "  新密码： 清单第 5 列（每台各自）\n") {
		t.Fatalf("新密码行不是固定来源说明：%s", text)
	}
	if strings.Contains(text, "newpass") || strings.Contains(text, "new****ss") {
		t.Fatalf("报告里印出了具体新密码：%s", text)
	}
	if !strings.Contains(text, "  节点清单： 10.0.0.1,22,root,ro****pw,ne****ss,****,ke****pw\n") {
		t.Fatalf("改密模式第 5 列没按凭据遮：%s", text)
	}
}

// TestReportPasswdArchiveCopyMasked 改密模式（清单文件）：归档的清单副本里第 5 列新密码
// 同样按凭据遮，不留明文。
func TestReportPasswdArchiveCopyMasked(t *testing.T) {
	sealed, err := base64.StdEncoding.DecodeString(runMetaPasswdVector)
	if err != nil {
		t.Fatalf("样本本身解不开：%v", err)
	}
	paths := runPaths(t)
	src := filepath.Join(filepath.Dir(paths.Report), "nodes.csv")
	if err := os.WriteFile(src, []byte("10.0.0.1,22,root,rootpw,newpass,supw,keypw\n"), 0o600); err != nil {
		t.Fatalf("写清单失败：%v", err)
	}
	l := contract.Ledger{
		Total: 1, Done: 1, Verify: "通过",
		SuccessCounts: 1, SuccessCategory: "改密成功",
		CategoryIPs: []contract.CategoryIPs{{Category: "改密成功", IPs: []string{"10.0.0.1"}}},
		Resources: contract.Resources{
			Manifest: src,
			ManifestFacts: contract.ManifestFacts{
				MaskColumns: []int{3, 4, 5, 6},
			},
		},
		RunMeta: contract.RunMeta(sealed),
	}
	if _, cannot := Run(l, paths); cannot != nil {
		t.Fatalf("写报告失败：%v", cannot)
	}
	copyData, err := os.ReadFile(filepath.Join(paths.Assets, filepath.Base(src)))
	if err != nil {
		t.Fatalf("归档副本没落下：%v", err)
	}
	want := "10.0.0.1,22,root,ro****pw,ne****ss,****,ke****pw\n\n"
	if string(copyData) != want {
		t.Fatalf("归档副本第 5 列没遮对\n got=%q\nwant=%q", copyData, want)
	}
	if strings.Contains(string(copyData), "newpass") || strings.Contains(string(copyData), "rootpw") {
		t.Fatalf("归档副本里留了明文凭据：%q", copyData)
	}
}

// TestReportManifestColumn5NotMaskedInCommand 命令模式的第 5 列是 su账号，不该遮。
func TestReportManifestColumn5NotMaskedInCommand(t *testing.T) {
	l := ledgerForRun(t)
	l.Resources.Manifest = "10.0.0.1,22,root,pw,ops,supw,keypw"
	paths := runPaths(t)
	if _, cannot := Run(l, paths); cannot != nil {
		t.Fatalf("写报告失败：%v", cannot)
	}
	data, err := os.ReadFile(paths.Report)
	if err != nil {
		t.Fatalf("报告没落下：%v", err)
	}
	if !strings.Contains(string(data), "  节点清单： 10.0.0.1,22,root,****,ops,****,ke****pw\n") {
		t.Fatalf("命令模式第 5 列不该遮：%s", data)
	}
}

// TestRunRejectsBrokenRunMeta 运行上下文解不开就报出来：不猜、不拿别处的值顶，
// 也不留一份「看着对」的报告（15 号单「运行上下文的用法」）。
//
// 报的是「哪一类坏」而不是一句话：长度不够走 `runmeta_length`，句子归 message（ADR-0057）。
func TestRunRejectsBrokenRunMeta(t *testing.T) {
	l := ledgerForRun(t)
	l.RunMeta = contract.RunMeta{1, 2, 3}

	paths := runPaths(t)
	_, cannot := Run(l, paths)
	if cannot == nil {
		t.Fatal("解不开的运行上下文应当报错")
	}
	if cannot.Reason.Kind != contract.CannotStartRunMetaLength {
		t.Fatalf("长度不够该走 runmeta_length，实际是 %s", cannot.Reason.Kind)
	}
	if cannot.Where != contract.WhereOutput {
		t.Fatalf("这一屏的环节该是 output，实际是 %s", cannot.Where)
	}
	if _, err := os.Stat(paths.Report); err == nil {
		t.Fatal("解不开时不该落下一份报告：那是「拿别处的值顶」的另一种写法")
	}
}

// TestRunFailsWhenPathIsNotWritable 落点写不进去时把那条路径交回去——报告站不自己找地方重写。
func TestRunFailsWhenPathIsNotWritable(t *testing.T) {
	paths := runPaths(t)
	paths.Report = filepath.Join(t.TempDir(), "no-such-dir", "report.txt")
	_, cannot := Run(ledgerForRun(t), paths)
	if cannot == nil {
		t.Fatal("父目录不存在时应当报错")
	}
	if cannot.Reason.Kind != contract.CannotStartReportWrite {
		t.Fatalf("写报告失败该走 report_write，实际是 %s", cannot.Reason.Kind)
	}
	if cannot.Reason.Place != paths.Report {
		t.Fatalf("报错里没带上落点：%+v", cannot.Reason)
	}
}

// 确认屏两行（清单列义 / 填写状态）不进 report.txt。
func TestColumnRowsNotInReport(t *testing.T) {
	paths := runPaths(t)
	if _, cannot := Run(ledgerForRun(t), paths); cannot != nil {
		t.Fatalf("写报告失败：%v", cannot)
	}
	data, err := os.ReadFile(paths.Report)
	if err != nil {
		t.Fatalf("报告没落下：%v", err)
	}
	for _, label := range []string{"清单列义", "填写状态"} {
		if strings.Contains(string(data), label) {
			t.Fatalf("report.txt 不该出现 %q：%s", label, data)
		}
	}
}
