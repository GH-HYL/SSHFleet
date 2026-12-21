package mask

import (
	"strings"
	"testing"
)

// 默认的凭据列：第 4 列密码或私钥路径、第 6 列 su 口令、第 7 列私钥口令。
var testColumns = []int{3, 5, 6}

// 遮秘密那一件事：遮过之后找不到原值，没遮的部分一字不变。
func TestSecretKeepsShapeNotContent(t *testing.T) {
	cases := []struct{ in, want string }{
		{"pw", "****"},                // 四个字符以内整个遮掉
		{"1234", "****"},              //
		{"Sshfleet#2026", "Ss****26"}, // 再长的留前二后二，够对上号、不足以还原
	}
	for _, c := range cases {
		if got := Secret(c.in); got != c.want {
			t.Fatalf("Secret(%q) = %q，want %q", c.in, got, c.want)
		}
		if strings.Contains(Secret(c.in), "") && len([]rune(c.in)) > 4 {
			if strings.HasSuffix(c.want, c.in) {
				t.Fatalf("原值整段留在里面了：%q", Secret(c.in))
			}
		}
	}
}

// 内联清单：只遮给定的凭据列，其余原样；读不成一条记录的不动。
func TestInlineRecordMasksCredentialColumns(t *testing.T) {
	cases := []struct{ in, want string }{
		{"10.0.0.1,22,root,pw", "10.0.0.1,22,root,****"},
		{"10.0.0.1,22,root,pw,/k/id_rsa,pass", "10.0.0.1,22,root,****,/k/id_rsa,****"},
		{"10.0.0.1,22,root,hunter2", "10.0.0.1,22,root,hu****r2"},
		{"10.0.0.1", "10.0.0.1"},                                            // 没有凭据段，不遮
		{"这不是一条记录", "这不是一条记录"},                                              // 读不成，原样
		{"10.0.0.1,22,root,\"p,w\",/k,kp", "10.0.0.1,22,root,****,/k,****"}, // 引号里的逗号不算分列
	}
	for _, c := range cases {
		if got := InlineRecordIf(c.in, testColumns, false); got != c.want {
			t.Fatalf("InlineRecordIf(%q)\n got=%q\nwant=%q", c.in, got, c.want)
		}
	}
}

// 改密模式在第 5 列写新密码：列集合含下标 4 时第 5 列也得遮；不含时它是 su账号，原样留着。
func TestManifestMaskColumns(t *testing.T) {
	const inline = "10.0.0.1,22,root,rootpw,newpass,supw,keypw"
	passwdCols := []int{3, 4, 5, 6}
	if got := InlineRecordIf(inline, passwdCols, false); got != "10.0.0.1,22,root,ro****pw,ne****ss,****,ke****pw" {
		t.Fatalf("改密模式第 5 列没遮：%q", got)
	}
	if got := InlineRecordIf(inline, testColumns, false); got != "10.0.0.1,22,root,ro****pw,newpass,****,ke****pw" {
		t.Fatalf("非改密模式第 5 列不该遮：%q", got)
	}
}

// 遮过之后原文不许出现在结果里——这条是这一整件事的目的。
func TestInlineRecordHidesPassword(t *testing.T) {
	const in = "10.0.0.1,22,root,hunter2,/k/id_rsa,secretpass"
	got := InlineRecord(in, testColumns, false)
	for _, secret := range []string{"hunter2", "secretpass"} {
		if strings.Contains(got, secret) {
			t.Fatalf("%q 还在结果里：%s", secret, got)
		}
	}
	if !strings.Contains(got, "10.0.0.1") || !strings.Contains(got, "root") {
		t.Fatalf("认机器的几段被抹掉了：%s", got)
	}
}

// 命令行脱敏：内联清单那几段按给定列遮，其余段一个字都不许动。
//
// 期望值写成字面量：遮只有一种形态（前二后二），内联记录那几段也一样（建站 07 第六节）。
func TestCommandLineMasksCredentialPositions(t *testing.T) {
	cases := []struct {
		name string
		argv []string
		want []string
	}{
		{
			name: "内联清单",
			argv: []string{"sshfleet", "-f", "10.0.0.1,22,root,hunter2", "-c", "uptime"},
			want: []string{"sshfleet", "-f", "10.0.0.1,22,root,hu****r2", "-c", "uptime"},
		},
		{
			name: "等号写法的内联清单",
			argv: []string{"sshfleet", "-f=10.0.0.1,22,root,hunter2", "-c", "uptime"},
			want: []string{"sshfleet", "-f=10.0.0.1,22,root,hu****r2", "-c", "uptime"},
		},
		{
			name: "改密裸开关后面跟的是 -f 不是密码",
			argv: []string{"sshfleet", "--change-password", "-f", "u1.csv"},
			want: []string{"sshfleet", "--change-password", "-f", "u1.csv"},
		},
		{
			name: "命令正文里长得像内联清单的那一段不动",
			argv: []string{"sshfleet", "-c", "echo 10.0.0.1,22,root,hunter2"},
			want: []string{"sshfleet", "-c", "echo 10.0.0.1,22,root,hunter2"},
		},
	}
	for _, c := range cases {
		got := CommandLine(c.argv, testColumns, false)
		if len(got) != len(c.want) {
			t.Fatalf("%s：段数不对：%v", c.name, got)
		}
		for i := range got {
			if got[i] != c.want[i] {
				t.Fatalf("%s：第 %d 段\n got=%q\nwant=%q", c.name, i, got[i], c.want[i])
			}
		}
	}
}

// 遮完不该动调用方的切片：报告与日志各拿一份，谁改都不该影响对方。
func TestCommandLineDoesNotTouchCallerSlice(t *testing.T) {
	argv := []string{"sshfleet", "-f", "10.0.0.1,22,root,hunter2"}
	_ = CommandLine(argv, testColumns, false)
	if argv[2] != "10.0.0.1,22,root,hunter2" {
		t.Fatalf("原切片被改了：%v", argv)
	}
}

// 从采集文本里擦掉明文，擦出来与遮一个值同一个形态——整个工程只有一种遮法。
func TestScrubUsesSameForm(t *testing.T) {
	cases := []struct{ name, in, want string }{
		{"长密码留前二后二", "远端回显：pw=hunter2 完", "远端回显：pw=hu****r2 完"},
		{"短密码整段抹", "pw: abc", "pw: ****"},
		{"多处出现都擦掉", "hunter2 与 hunter2", "hu****r2 与 hu****r2"},
		{"空秘密不参与", "原样", "原样"},
	}
	for _, c := range cases {
		secrets := []string{"hunter2", ""}
		if c.name == "短密码整段抹" {
			secrets = []string{"abc"}
		}
		if got := Scrub(c.in, secrets...); got != c.want {
			t.Fatalf("%s：got=%q want=%q", c.name, got, c.want)
		}
	}
}

// 加密开着时那几格是密文文件的路径：原样留着，一个字符都不遮（ADR-0009 更新记录）。
//
// 期望值是字面量：同一组输入在加密关着时必须遮，开着时不许动——两档并排放在一起，
// 谁把开关接反了立刻红。
func TestEncryptedKeepsPathsAndStillMasksPlaintext(t *testing.T) {
	const inline = "10.0.0.1,22,root,/mnt/c/keys/pw.txt,newpass,/k/id_rsa,pass.txt"
	if got := InlineRecordIf(inline, testColumns, true); got != inline {
		t.Fatalf("加密开着不该遮路径：\n got=%q\nwant=%q", got, inline)
	}
	// 关着时同一条记录就是明文，照遮（前二后二）。
	if got := InlineRecordIf(inline, testColumns, false); !strings.Contains(got, "/m****xt") {
		t.Fatalf("加密关着该照遮：%q", got)
	}

	argv := []string{"sshfleet", "--change-password", "-f", "10.0.0.1,22,root,/mnt/c/keys/pw.txt,newpass"}
	if got := CommandLine(argv, testColumns, true); strings.Join(got, "\n") != strings.Join(argv, "\n") {
		t.Fatalf("加密开着不该遮路径：%v", got)
	}
	if got := CommandLine(argv, testColumns, false); strings.Join(got, "\n") == strings.Join(argv, "\n") {
		t.Fatalf("加密关着必须遮，实际原样：%v", got)
	}
}

// 空格保持空：加密开着时没写的那格不该凭空多出四个星号（两种开关都一样）。
func TestEmptyCredentialCellStaysEmpty(t *testing.T) {
	for _, encrypted := range []bool{false, true} {
		const in = "10.0.0.1,22,root,,/k/id_rsa,"
		if got := InlineRecordIf(in, testColumns, encrypted); got != in {
			t.Fatalf("encrypted=%v：空段被动过了 %q", encrypted, got)
		}
	}
}

// 引号不成对的值不遮、原样返回：读不出就不是内联清单。
func TestInlineRecordIfLeavesMalformedAlone(t *testing.T) {
	for _, raw := range []string{
		`10.0.0.1,22,root,p"w`,
		`10.0.0.1,22,root,"p"w`,
		`10.0.0.1,22,root,pw"`,
		`10.0.0.1,22,ro"ot,pw`,
	} {
		if got := InlineRecordIf(raw, testColumns, false); got != raw {
			t.Errorf("畸形值不该被遮：%q → %q", raw, got)
		}
	}
}

// 七列的行：第 4 列（登录材料）、第 6 列（su 口令）、第 7 列（私钥口令）三段凭据都遮。
func TestInlineRecordMasksSeventhColumn(t *testing.T) {
	in := "10.0.0.1,22,root,rootpass,/k/id_rsa,supass,keypass"
	want := "10.0.0.1,22,root,ro****ss,/k/id_rsa,su****ss,ke****ss"
	if got := InlineRecordIf(in, testColumns, false); got != want {
		t.Fatalf("七列的内联记录没遮全\n got=%q\nwant=%q", got, want)
	}
}
