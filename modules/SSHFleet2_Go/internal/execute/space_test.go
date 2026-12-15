package execute

// 空间测量：目标分区这一侧（字节 + inode）、根分区报文前缀，加上两种降级。
//
// 真机那条（小卷装不下、inode 耗尽）在集成用例与手工复现里；这里用假探测把组合钉住。

import (
	"strings"
	"testing"
)

// probeOf 造一个只回字节的探测器：路径在 map 里就当探得到（inode 视为服务端不报），
// 不在就探不到；第二个参数是「按 root 视角问」，这里不影响回答。
func probeOf(avail map[string]int64) func(string, bool) (spaceInfo, bool) {
	return func(p string, _ bool) (spaceInfo, bool) {
		v, ok := avail[p]
		if !ok {
			return spaceInfo{}, false
		}
		return spaceInfo{availBytes: v}, true
	}
}

// spaceProbeOf 造一个能带 inode 的探测器。
func spaceProbeOf(infos map[string]spaceInfo) func(string, bool) (spaceInfo, bool) {
	return func(p string, _ bool) (spaceInfo, bool) {
		info, ok := infos[p]
		return info, ok
	}
}

// 够就一个字都不说。
func TestSpaceShortSilentWhenEnough(t *testing.T) {
	probe := probeOf(map[string]int64{"/target": 1000})
	if m := spaceShort(probe, transferTargetSpaceShort, "/target", false, spaceNeed{bytes: 500, inodes: 1}, true); m != "" {
		t.Fatalf("装得下却说话了：%q", m)
	}
}

// 不够就报目标分区，报文里带「没写文件」那句话；提权与非提权同一句话。
func TestSpaceShortTargetShort(t *testing.T) {
	for _, asRoot := range []bool{false, true} {
		probe := probeOf(map[string]int64{"/target": 100})
		m := spaceShort(probe, transferTargetSpaceShort, "/target", asRoot, spaceNeed{bytes: 500, inodes: 1}, true)
		if !strings.HasPrefix(m, "sshfleet.transfer.target_space_short: ") {
			t.Fatalf("该报目标分区装不下（asRoot=%v），实际 %q", asRoot, m)
		}
		if !strings.Contains(m, "no file written") {
			t.Fatalf("预检那一刻还没写文件，报文里要说清，实际 %q", m)
		}
		if strings.Contains(m, "left to send") {
			t.Fatalf("预检不该用「还差多少」那种说法：%q", m)
		}
	}
}

// 字节够但 inode 不够：同样归到空间不足这一类，报文写 inode 两个数。
func TestSpaceShortInodeShort(t *testing.T) {
	probe := spaceProbeOf(map[string]spaceInfo{
		"/target": {availBytes: 1000, freeInodes: 0, inodesKnown: true},
	})
	m := spaceShort(probe, transferTargetSpaceShort, "/target", false, spaceNeed{bytes: 500, inodes: 1}, true)
	if !strings.HasPrefix(m, "sshfleet.transfer.target_space_short: ") {
		t.Fatalf("inode 不够该报目标分区装不下，实际 %q", m)
	}
	if !strings.Contains(m, "0 inodes available, 1 needed") || !strings.Contains(m, "no file written") {
		t.Fatalf("inode 报文不对：%q", m)
	}
	m = spaceShort(probe, transferTargetSpaceShort, "/target", false, spaceNeed{bytes: 500, inodes: 1}, false)
	if !strings.Contains(m, "left to create") {
		t.Fatalf("失败后复测该说还差多少 inode，实际 %q", m)
	}
}

// 服务端不报 inode 数（Files=0）：不能把空闲 inode 的 0 当成耗尽，只判字节。
func TestSpaceShortInodeUnknownSkipped(t *testing.T) {
	probe := spaceProbeOf(map[string]spaceInfo{
		"/target": {availBytes: 1000, freeInodes: 0, inodesKnown: false},
	})
	if m := spaceShort(probe, transferTargetSpaceShort, "/target", false, spaceNeed{bytes: 500, inodes: 1}, true); m != "" {
		t.Fatalf("inode 未知时不该报空间不足：%q", m)
	}
}

// 根分区不够单独一条报文前缀，路径写 /。
func TestSpaceShortRootStage(t *testing.T) {
	probe := probeOf(map[string]int64{"/": 100})
	m := spaceShort(probe, transferRootSpaceShort, "/", false, spaceNeed{bytes: 500, inodes: 0}, true)
	if !strings.HasPrefix(m, "sshfleet.transfer.root_space_short: /: ") {
		t.Fatalf("根分区不够应报 root_space_short，实际 %q", m)
	}
}

// 探不到数：等于没有预检，绝不因此挡住上传。
func TestSpaceShortDegradesWhenProbeFails(t *testing.T) {
	probe := probeOf(map[string]int64{})
	if m := spaceShort(probe, transferTargetSpaceShort, "/target", true, spaceNeed{bytes: 1 << 40, inodes: 1}, true); m != "" {
		t.Fatalf("探不到时该当作不判，却报了 %q", m)
	}
}

// 失败之后那一问：同一处不够，措辞换成「还差多少」，不说「没写文件」。
func TestSpaceShortAfterFailureWording(t *testing.T) {
	probe := probeOf(map[string]int64{"/target": 100})
	m := spaceShort(probe, transferTargetSpaceShort, "/target", false, spaceNeed{bytes: 500, inodes: 0}, false)
	if strings.Contains(m, "no file written") {
		t.Fatalf("已经写过了，不该再说「没写文件」：%q", m)
	}
	if !strings.Contains(m, "left to send") {
		t.Fatalf("该说还差多少，实际 %q", m)
	}
}

// 目标路径带尾斜杠时，报文里不出现「/target/:」这种写法。
func TestSpaceShortDetailTrimsTrailingSlash(t *testing.T) {
	probe := probeOf(map[string]int64{"/target/": 100})
	m := spaceShort(probe, transferTargetSpaceShort, "/target/", false, spaceNeed{bytes: 500, inodes: 0}, true)
	if !strings.Contains(m, "/target: ") {
		t.Fatalf("尾斜杠没去掉，实际 %q", m)
	}
}
