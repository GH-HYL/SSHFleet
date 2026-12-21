package parse

import (
	"os"
	"path/filepath"
	"slices"
	"testing"

	"sshfleet/internal/contract"
	"sshfleet/internal/message"
)

func runPlanFromManifest(t *testing.T, manifest string, args ...string) *contract.Plan {
	t.Helper()
	dir := writeTempConfig(t)
	writeFile(t, dir, "nodes.csv", manifest)
	argv := append([]string{"sshfleet", "-f", "nodes.csv"}, args...)
	_, plan, _, fail, later := Run(argv, "9.9.9")
	if fail != nil {
		t.Fatalf("不该起不来：%s", message.CannotStartBody(*fail).Text())
	}
	if later != nil {
		t.Fatalf("不该有延后项：%s", message.CannotStartBody(*later).Text())
	}
	if plan == nil {
		t.Fatal("没交回纸")
	}
	return plan
}

func noticeByColumn(notices []contract.Notice, col int) (contract.Notice, bool) {
	for _, n := range notices {
		if n.Kind == contract.NoticeUnusedColumn && n.Column == col {
			return n, true
		}
	}
	return contract.Notice{}, false
}

// 解析站读清单时一次汇总每列的角色、填写状态与本次要遮的列。
func TestManifestColumnFacts(t *testing.T) {
	// 命令模式：第 2、4 列部分填写；第 7 列写了值但用不到。
	p := runPlanFromManifest(t, "10.0.0.1,22,root,pw,,,\n10.0.0.2,,root,,,,kpass\n", "-c", "uptime")
	f := p.Resources.ManifestFacts
	if len(f.Columns) != 7 {
		t.Fatalf("列事实要补齐七列，实际 %d", len(f.Columns))
	}
	want := []contract.ManifestColumn{
		{Role: contract.ColumnRoleIP, Fill: contract.ColumnFillFull},
		{Role: contract.ColumnRolePort, Fill: contract.ColumnFillPartial},
		{Role: contract.ColumnRoleUser, Fill: contract.ColumnFillFull},
		{Role: contract.ColumnRoleLoginPassword, Fill: contract.ColumnFillPartial},
		{Role: contract.ColumnRoleNone, Fill: contract.ColumnFillEmpty},
		{Role: contract.ColumnRoleNone, Fill: contract.ColumnFillEmpty},
		{Role: contract.ColumnRoleNone, Fill: contract.ColumnFillUnusedFilled},
	}
	for i := range want {
		if f.Columns[i] != want[i] {
			t.Fatalf("第 %d 列事实不对：got %+v want %+v", i+1, f.Columns[i], want[i])
		}
	}
	if !slices.Equal(f.MaskColumns, []int{3, 5, 6}) {
		t.Fatalf("命令模式要遮的列不对：%v", f.MaskColumns)
	}

	// 改密模式：第 5 列是新密码（必填），遮罩列多一个第 5 列。
	p = runPlanFromManifest(t, "10.0.0.1,22,root,pw,NewPass#1\n10.0.0.2,22,root,pw,NewPass#2\n", "--change-password")
	f = p.Resources.ManifestFacts
	if f.Columns[4].Role != contract.ColumnRoleNewPassword || f.Columns[4].Fill != contract.ColumnFillFull {
		t.Fatalf("改密模式第 5 列角色/状态不对：%+v", f.Columns[4])
	}
	if !slices.Equal(f.MaskColumns, []int{3, 4, 5, 6}) {
		t.Fatalf("改密模式要遮的列不对：%v", f.MaskColumns)
	}

	// --su：第 5、6 列是 su账号/su口令。
	p = runPlanFromManifest(t, "10.0.0.1,22,root,pw,ops,oppw\n", "-c", "uptime", "--su")
	f = p.Resources.ManifestFacts
	if f.Columns[4].Role != contract.ColumnRoleSuUser || f.Columns[5].Role != contract.ColumnRoleSuPassword {
		t.Fatalf("--su 第 5、6 列角色不对：%+v %+v", f.Columns[4], f.Columns[5])
	}
	if f.MaskColumns[1] != 5 {
		t.Fatalf("--su 模式第 5 列是账号不该进遮罩列：%v", f.MaskColumns)
	}
}

// 各模式与开关组合下，用不到的列只要写了值就生成一条提示事实（带列号、角色、原因与行号）。
func TestUnusedColumnNotices(t *testing.T) {
	const row = "10.0.0.1,22,root,pw,ops,oppw,kpass\n"
	cases := []struct {
		name     string
		manifest string
		args     []string
		want     []struct {
			col   int
			role  contract.ColumnRole
			cause contract.UnusedCause
		}
	}{
		{
			name:     "命令没带--su且没加-k",
			manifest: row,
			args:     []string{"-c", "uptime"},
			want: []struct {
				col   int
				role  contract.ColumnRole
				cause contract.UnusedCause
			}{
				{5, contract.ColumnRoleSuUser, contract.UnusedNoSu},
				{6, contract.ColumnRoleSuPassword, contract.UnusedNoSu},
				{7, contract.ColumnRoleKeyPassword, contract.UnusedNoKey},
			},
		},
		{
			name:     "脚本没带--su且没加-k",
			manifest: row,
			args:     []string{"-s", "run.sh"},
			want: []struct {
				col   int
				role  contract.ColumnRole
				cause contract.UnusedCause
			}{
				{5, contract.ColumnRoleSuUser, contract.UnusedNoSu},
				{6, contract.ColumnRoleSuPassword, contract.UnusedNoSu},
				{7, contract.ColumnRoleKeyPassword, contract.UnusedNoKey},
			},
		},
		{
			name:     "上传第5、6列与第7列",
			manifest: row,
			args:     []string{"-u", "up.txt", "-p", "/tmp/"},
			want: []struct {
				col   int
				role  contract.ColumnRole
				cause contract.UnusedCause
			}{
				{5, contract.ColumnRoleSuUser, contract.UnusedByMode},
				{6, contract.ColumnRoleSuPassword, contract.UnusedByMode},
				{7, contract.ColumnRoleKeyPassword, contract.UnusedNoKey},
			},
		},
		{
			name:     "下载第5、6列与第7列",
			manifest: row,
			args:     []string{"-d", "/tmp/x", "-p", "dl"},
			want: []struct {
				col   int
				role  contract.ColumnRole
				cause contract.UnusedCause
			}{
				{5, contract.ColumnRoleSuUser, contract.UnusedByMode},
				{6, contract.ColumnRoleSuPassword, contract.UnusedByMode},
				{7, contract.ColumnRoleKeyPassword, contract.UnusedNoKey},
			},
		},
		{
			name:     "改密第6、7列",
			manifest: "10.0.0.1,22,root,pw,NewPass#1,oppw,kpass\n",
			args:     []string{"--change-password"},
			want: []struct {
				col   int
				role  contract.ColumnRole
				cause contract.UnusedCause
			}{
				{6, contract.ColumnRoleSuPassword, contract.UnusedByMode},
				{7, contract.ColumnRoleKeyPassword, contract.UnusedNoKey},
			},
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			dir := writeTempConfig(t)
			if err := os.WriteFile(filepath.Join(dir, "run.sh"), []byte("echo hi\n"), 0o644); err != nil {
				t.Fatalf("造脚本失败：%v", err)
			}
			if err := os.WriteFile(filepath.Join(dir, "up.txt"), []byte("x"), 0o644); err != nil {
				t.Fatalf("造上传源失败：%v", err)
			}
			if err := os.MkdirAll(filepath.Join(dir, "dl"), 0o755); err != nil {
				t.Fatalf("造下载目录失败：%v", err)
			}
			writeFile(t, dir, "nodes.csv", c.manifest)
			argv := append([]string{"sshfleet", "-f", "nodes.csv"}, c.args...)
			_, plan, _, fail, later := Run(argv, "9.9.9")
			if fail != nil {
				t.Fatalf("不该起不来：%s", message.CannotStartBody(*fail).Text())
			}
			if later != nil {
				t.Fatalf("不该有延后项：%s", message.CannotStartBody(*later).Text())
			}
			for _, w := range c.want {
				n, ok := noticeByColumn(plan.Notices, w.col)
				if !ok {
					t.Fatalf("第 %d 列没生成提示：%+v", w.col, plan.Notices)
				}
				if n.Role != w.role || n.Cause != w.cause || !slices.Equal(n.Rows, []int{1}) {
					t.Fatalf("第 %d 列提示事实不对：%+v", w.col, n)
				}
			}
			var gotCols []int
			for _, n := range plan.Notices {
				if n.Kind == contract.NoticeUnusedColumn {
					gotCols = append(gotCols, n.Column)
				}
			}
			wantCols := make([]int, len(c.want))
			for i, w := range c.want {
				wantCols[i] = w.col
			}
			if !slices.Equal(gotCols, wantCols) {
				t.Fatalf("未用列提示的集合或条数不对：got %v，want %v", gotCols, wantCols)
			}
		})
	}

	// 没写值的用不到列不出提示。
	p := runPlanFromManifest(t, "10.0.0.1,22,root,pw,,,\n", "-c", "uptime")
	if len(p.Notices) != 0 {
		t.Fatalf("没写值不该提示：%+v", p.Notices)
	}
}
