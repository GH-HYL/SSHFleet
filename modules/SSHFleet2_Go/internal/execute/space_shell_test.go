package execute

// 命令通道空间取数的解析：stat -f 四列、df 折行与空格挂载点、坏输出降级。

import (
	"testing"
)

func TestParseStatFSSpace(t *testing.T) {
	info, ok := parseStatFS("13140 4096 16384 16371\n")
	if !ok {
		t.Fatal("正常的 stat -f 输出应能解析")
	}
	if info.availBytes != 13140*4096 || info.freeInodes != 16371 || !info.inodesKnown {
		t.Fatalf("解析结果不对：%+v", info)
	}
}

func TestParseStatFSInodeUnknown(t *testing.T) {
	info, ok := parseStatFS("100 4096 0 0\n")
	if !ok || info.inodesKnown {
		t.Fatalf("总 inode 为 0 应标成不报 inode：%+v ok=%v", info, ok)
	}
	if info.availBytes != 100*4096 {
		t.Fatalf("字节数不对：%+v", info)
	}
}

func TestParseStatFSRejectsBadOutput(t *testing.T) {
	for _, out := range []string{"", "not numbers", "100 0 10 5", "100 4096", "-1 4096 10 5"} {
		if _, ok := parseStatFS(out); ok {
			t.Fatalf("坏输出应判失败：%q", out)
		}
	}
}

func TestParseDFBlocksHandlesWrappedDeviceName(t *testing.T) {
	cases := []string{
		"Filesystem     1024-blocks   Used  Available Capacity Mounted on\n/dev/sde        1055762868 481924 1001577464       1% /\n",
		// RHEL6 默认 df 设备名超 20 字符会折成两行，数值行仍只有纯数字。
		"Filesystem           1K-blocks    Used Available Use% Mounted on\n/dev/mapper/this_is_a_very_long_root_lv\n                     1055762868 481924 1001577464   1% /\n",
		// 挂载点带空格。
		"Filesystem 1024-blocks Used Available Capacity Mounted on\n/dev/sde 1055762868 481924 1001577464 1% /mnt/my data\n",
	}
	for _, out := range cases {
		got, ok := parseDFBlocks(out)
		if !ok || got != 1001577464*1024 {
			t.Fatalf("df 块数解析不对：got=%d ok=%v", got, ok)
		}
	}
}

func TestParseDFInodesHandlesWrappedDeviceName(t *testing.T) {
	out := "Filesystem Inodes IUsed IFree IUse% Mounted on\n/dev/mapper/this_is_a_very_long_root_lv\n 67108864 8663 67100201 1% /\n"
	free, known, ok := parseDFInodes(out)
	if !ok || !known || free != 67100201 {
		t.Fatalf("df inode 解析不对：free=%d known=%v ok=%v", free, known, ok)
	}
}

func TestParseDFInodesUnknownTotal(t *testing.T) {
	out := "Filesystem Inodes IUsed IFree IUse% Mounted on\n/dev/sde 0 0 0 0% /\n"
	if _, known, ok := parseDFInodes(out); !ok || known {
		t.Fatalf("总 inode 为 0 应标成不报 inode：known=%v ok=%v", known, ok)
	}
}

func TestParseDFRejectsBadOutput(t *testing.T) {
	for _, out := range []string{"", "Filesystem 1024-blocks Used Available Use% Mounted on\n", "Filesystem\ngarbage words here\n"} {
		if _, ok := parseDFBlocks(out); ok {
			t.Fatalf("坏输出应判失败：%q", out)
		}
	}
}
