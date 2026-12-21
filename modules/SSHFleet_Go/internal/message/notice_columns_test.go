package message

import (
	"testing"

	"sshfleet/internal/contract"
)

// 本次用不到的列写了值：每列各一条；第 7 列没加 -k 沿用原句，新列写清列号、列名与原因。
func TestUnusedColumnNoticeWording(t *testing.T) {
	cases := []struct {
		name      string
		n         contract.Notice
		encrypted bool
		want      string
	}{
		{
			name: "第7列没加-k沿用原句",
			n: contract.Notice{
				Kind: contract.NoticeUnusedColumn, Column: 7,
				Role: contract.ColumnRoleKeyPassword, Cause: contract.UnusedNoKey, Rows: []int{1},
			},
			want: "[提示] 清单第 1 行配了私钥口令，本次没加 -k，这一台会用密码登录\n",
		},
		{
			name: "第5列没加--su多行",
			n: contract.Notice{
				Kind: contract.NoticeUnusedColumn, Column: 5,
				Role: contract.ColumnRoleSuUser, Cause: contract.UnusedNoSu, Rows: []int{1, 3},
			},
			want: "[提示] 清单第 1、3 行第 5 列写了 su账号，本次没加 --su，这几台用不到\n",
		},
		{
			name: "第6列这个模式用不到单行",
			n: contract.Notice{
				Kind: contract.NoticeUnusedColumn, Column: 6,
				Role: contract.ColumnRoleSuPassword, Cause: contract.UnusedByMode, Rows: []int{2},
			},
			want: "[提示] 清单第 2 行第 6 列写了 su口令，这个模式用不到，这一台忽略\n",
		},
		{
			name: "加密开列名带路径后缀",
			n: contract.Notice{
				Kind: contract.NoticeUnusedColumn, Column: 6,
				Role: contract.ColumnRoleSuPassword, Cause: contract.UnusedNoSu, Rows: []int{1},
			},
			encrypted: true,
			want:      "[提示] 清单第 1 行第 6 列写了 su口令路径，本次没加 --su，这一台用不到\n",
		},
		{
			name: "超过五行写共N行",
			n: contract.Notice{
				Kind: contract.NoticeUnusedColumn, Column: 6,
				Role: contract.ColumnRoleSuPassword, Cause: contract.UnusedByMode, Rows: []int{1, 2, 3, 4, 5, 6},
			},
			want: "[提示] 清单共 6 行第 6 列写了 su口令（如第 1、2、3、4、5 行），这个模式用不到，这几台忽略\n",
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			if got := NoticeLine(c.n, c.encrypted).Text(); got != c.want {
				t.Fatalf("提示句不对\n got=%q\nwant=%q", got, c.want)
			}
		})
	}
}
