package message

import (
	"strings"
	"testing"

	"sshfleet/internal/contract"
)

// 清单列义与填写状态两行：列名、五态、颜色、显示宽度对齐与显示范围。

func factsOf(cols ...contract.ManifestColumn) contract.ManifestFacts {
	return contract.ManifestFacts{Columns: cols, MaskColumns: []int{3, 5, 6}}
}

func columnPlan(mode contract.Mode, encrypted bool, facts contract.ManifestFacts) *contract.Plan {
	p := plainPlan(mode)
	switch mode {
	case contract.ModeCommand:
		p.Task.Command = &contract.CommandTask{Text: "uptime"}
	case contract.ModeScript:
		p.Task.Script = &contract.ScriptTask{Path: "deploy.sh"}
	case contract.ModeUpload:
		p.Task.Upload = &contract.UploadTask{Source: "./dist"}
		p.Task.Path = "/opt/app/"
	case contract.ModeDownload:
		p.Task.Download = &contract.DownloadTask{RemotePath: "/var/log/app"}
		p.Task.Path = "./logs"
	case contract.ModePasswd:
		p.Task.Passwd = &contract.PasswdTask{}
	}
	p.Run.Encrypted = encrypted
	p.Resources.ManifestFacts = facts
	return p
}

// lineValue 从确认屏里取某个标签那一行的值（已剥 ANSI）。找不到返回空与 false。
func lineValue(t *testing.T, screen, label string) (string, bool) {
	t.Helper()
	prefix := "▶ " + label
	for _, line := range strings.Split(stripANSI(screen), "\n") {
		if !strings.HasPrefix(line, prefix) {
			continue
		}
		i := strings.Index(line, "-→   ")
		if i < 0 {
			return "", false
		}
		return line[i+len("-→   "):], true
	}
	return "", false
}

// 五种模式的确认屏都在「节点清单」后出现两行，两个标签等宽、值起点相同。
func TestConfirmScreenColumnRows(t *testing.T) {
	modes := []contract.Mode{
		contract.ModeCommand, contract.ModeScript, contract.ModeUpload, contract.ModeDownload, contract.ModePasswd,
	}
	facts := factsOf(
		contract.ManifestColumn{Role: contract.ColumnRoleIP, Fill: contract.ColumnFillFull},
		contract.ManifestColumn{Role: contract.ColumnRolePort, Fill: contract.ColumnFillFull},
		contract.ManifestColumn{Role: contract.ColumnRoleUser, Fill: contract.ColumnFillFull},
		contract.ManifestColumn{Role: contract.ColumnRoleLoginPassword, Fill: contract.ColumnFillFull},
	)
	for _, mode := range modes {
		p := columnPlan(mode, false, facts)
		raw := ConfirmScreen(p, "ok.csv", false).Text()
		got := stripANSI(raw)
		manifestAt := strings.Index(got, "▶ 节点清单-→")
		legendAt := strings.Index(got, "▶ 清单列义-→")
		statusAt := strings.Index(got, "▶ 填写状态-→")
		if manifestAt < 0 || legendAt < 0 || statusAt < 0 || !(manifestAt < legendAt && legendAt < statusAt) {
			t.Fatalf("%s：两行没按「节点清单→清单列义→填写状态」出现：\n%s", mode, got)
		}
		legend, ok1 := lineValue(t, raw, "清单列义")
		status, ok2 := lineValue(t, raw, "填写状态")
		if !ok1 || !ok2 || legend == "" || status == "" {
			t.Fatalf("%s：两行的值为空：%q / %q", mode, legend, status)
		}
		// 两个标签都是四个汉字，字面前缀等长即显示宽度相同，不调被测的宽度函数。
		if len("▶ 清单列义-→   ") != len("▶ 填写状态-→   ") {
			t.Fatalf("%s：两个标签前缀长度不同", mode)
		}
		for _, line := range strings.Split(got, "\n") {
			if strings.HasPrefix(line, "▶ 清单列义") && !strings.HasPrefix(line, "▶ 清单列义-→   ") {
				t.Fatalf("%s：清单列义值起点不对：%q", mode, line)
			}
			if strings.HasPrefix(line, "▶ 填写状态") && !strings.HasPrefix(line, "▶ 填写状态-→   ") {
				t.Fatalf("%s：填写状态值起点不对：%q", mode, line)
			}
		}
	}
}

// 列名随 -k、--su、改密与加密开关变化；不用到的列写 —；不出现「密文」。
func TestConfirmScreenColumnRoleNames(t *testing.T) {
	cases := []struct {
		name     string
		mode     contract.Mode
		enc      bool
		cols     []contract.ManifestColumn
		want     []string
		notInStr string
	}{
		{
			name: "命令未加密",
			mode: contract.ModeCommand,
			cols: []contract.ManifestColumn{
				{Role: contract.ColumnRoleIP, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRolePort, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleUser, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleLoginPassword, Fill: contract.ColumnFillFull},
			},
			want: []string{"IP", "端口", "用户名", "登录密码"},
		},
		{
			name: "命令加密加 -k",
			mode: contract.ModeCommand,
			enc:  true,
			cols: []contract.ManifestColumn{
				{Role: contract.ColumnRoleIP, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRolePort, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleUser, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleKeyPath, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleNone, Fill: contract.ColumnFillEmpty},
				{Role: contract.ColumnRoleNone, Fill: contract.ColumnFillEmpty},
				{Role: contract.ColumnRoleKeyPassword, Fill: contract.ColumnFillFull},
			},
			want: []string{"IP", "端口", "用户名", "私钥路径", "—", "—", "私钥口令路径"},
		},
		{
			name: "命令 --su 加密",
			mode: contract.ModeCommand,
			enc:  true,
			cols: []contract.ManifestColumn{
				{Role: contract.ColumnRoleIP, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRolePort, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleUser, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleLoginPassword, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleSuUser, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleSuPassword, Fill: contract.ColumnFillFull},
			},
			want: []string{"IP", "端口", "用户名", "登录密码路径", "su账号", "su口令路径"},
		},
		{
			name: "改密未加密",
			mode: contract.ModePasswd,
			cols: []contract.ManifestColumn{
				{Role: contract.ColumnRoleIP, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRolePort, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleUser, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleLoginPassword, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleNewPassword, Fill: contract.ColumnFillFull},
			},
			want: []string{"IP", "端口", "用户名", "登录密码", "新密码"},
		},
		{
			name: "改密加密",
			mode: contract.ModePasswd,
			enc:  true,
			cols: []contract.ManifestColumn{
				{Role: contract.ColumnRoleIP, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRolePort, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleUser, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleLoginPassword, Fill: contract.ColumnFillFull},
				{Role: contract.ColumnRoleNewPassword, Fill: contract.ColumnFillFull},
			},
			want: []string{"IP", "端口", "用户名", "登录密码路径", "新密码路径"},
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			p := columnPlan(c.mode, c.enc, factsOf(c.cols...))
			raw := ConfirmScreen(p, "ok.csv", false).Text()
			legend, ok := lineValue(t, raw, "清单列义")
			if !ok {
				t.Fatalf("没有清单列义行：\n%s", stripANSI(raw))
			}
			got := strings.Fields(legend)
			if strings.Join(got, "|") != strings.Join(c.want, "|") {
				t.Fatalf("列名不对\n got=%q\nwant=%q", got, c.want)
			}
			if strings.Contains(legend, "密文") {
				t.Fatalf("列名里不该出现「密文」：%q", legend)
			}
		})
	}
}

// 五种填写状态与颜色：颜色只包状态文字，补位空格不染色，已填不用红加粗。
func TestConfirmScreenColumnFillStates(t *testing.T) {
	facts := factsOf(
		contract.ManifestColumn{Role: contract.ColumnRoleIP, Fill: contract.ColumnFillFull},
		contract.ManifestColumn{Role: contract.ColumnRolePort, Fill: contract.ColumnFillPartial},
		contract.ManifestColumn{Role: contract.ColumnRoleUser, Fill: contract.ColumnFillEmpty},
		contract.ManifestColumn{Role: contract.ColumnRoleNone, Fill: contract.ColumnFillEmpty},
		contract.ManifestColumn{Role: contract.ColumnRoleNone, Fill: contract.ColumnFillUnusedFilled},
	)
	raw := ConfirmScreen(columnPlan(contract.ModeCommand, false, facts), "ok.csv", false).Text()
	for _, want := range []string{
		"\x1b[32m已填写\x1b[0m",
		"\x1b[33m部分填写\x1b[0m",
		"\x1b[36m默认值\x1b[0m",
		"\x1b[90m未使用\x1b[0m",
		"\x1b[1m\x1b[31m已填不用\x1b[0m",
	} {
		if !strings.Contains(raw, want) {
			t.Fatalf("状态行缺了带色的 %q：\n%q", stripANSI(want), raw)
		}
	}
	// 补位空格不染色：状态文字自己后面紧接 reset，空格在 reset 之后；不许把空格包进颜色里。
	if strings.Contains(raw, "\x1b[33m部分填写 ") || strings.Contains(raw, "\x1b[90m未使用 ") {
		t.Fatalf("补位空格被染了色：\n%q", raw)
	}
}

// 两行共用列宽、按显示宽度对齐；只显示到最右一个有含义或有值的列；末列不补尾随空格。
func TestConfirmScreenColumnAlignment(t *testing.T) {
	// 列宽手算：第 1 列 max(IP=2,已填写=6)=6；第 2 列 max(端口=4,已填写=6)=6；
	// 第 3 列 max(用户名=6,部分填写=8)=8；第 4 列 max(登录密码=8,默认值=6)=8；
	// 第 5 列 max(新密码=6,已填写=6)=6（末列不补尾随空格）。
	facts := contract.ManifestFacts{
		Columns: []contract.ManifestColumn{
			{Role: contract.ColumnRoleIP, Fill: contract.ColumnFillFull},
			{Role: contract.ColumnRolePort, Fill: contract.ColumnFillFull},
			{Role: contract.ColumnRoleUser, Fill: contract.ColumnFillPartial},
			{Role: contract.ColumnRoleLoginPassword, Fill: contract.ColumnFillEmpty},
			{Role: contract.ColumnRoleNewPassword, Fill: contract.ColumnFillFull},
			{Role: contract.ColumnRoleNone, Fill: contract.ColumnFillEmpty},
			{Role: contract.ColumnRoleNone, Fill: contract.ColumnFillEmpty},
		},
		MaskColumns: []int{3, 4, 5, 6},
	}
	got := stripANSI(ConfirmScreen(columnPlan(contract.ModePasswd, false, facts), "ok.csv", false).Text())
	const wantLegend = "▶ 清单列义-→   IP     端口   用户名   登录密码 新密码\n"
	const wantStatus = "▶ 填写状态-→   已填写 已填写 部分填写 默认值   已填写\n"
	if !strings.Contains(got, wantLegend) {
		t.Fatalf("列义行对齐不对\n want=%q\n got=%q", wantLegend, got)
	}
	if !strings.Contains(got, wantStatus) {
		t.Fatalf("状态行对齐不对\n want=%q\n got=%q", wantStatus, got)
	}
}
