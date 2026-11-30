package execute

// 传输模式下只画一块面板：逐节点那块自己带总进度（总进度条、速率、字节数、完成台数），
// 再起一行总进度就是两块界面抢一条流——两块 `tea.Program` 各按自己的行数上移重画，
// 单行那条每帧会盖掉面板的末行。
//
// 面板上的「完成台数」由收口那一步回填（`closeNode` → 聚合器 → 传输面板的快照）。非终端下面板
// 压根不画，默认套件里把那一行调用删掉也不会红；所以这里递一个流进 `Run`（ADR-0061），
// 让面板真的画一遍，读它最后一帧。

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"sshfleet2/internal/contract"
	"sshfleet2/internal/message"
)

// uploadPanelStream 跑一次上传（一台、一个文件），把注入流收到的字节原样交回来。
func uploadPanelStream(t *testing.T) string {
	t.Helper()
	ft := startFakeTarget(t)
	node := fakeNode(t, ft)

	const body = "gamma\n"
	localDir := t.TempDir()
	localFile := filepath.Join(localDir, "a.txt")
	if err := os.WriteFile(localFile, []byte(body), 0o644); err != nil {
		t.Fatalf("写本地文件失败：%v", err)
	}
	remoteDir := ft.path("panel")
	if err := os.MkdirAll(ft.local(remoteDir), 0o755); err != nil {
		t.Fatalf("建目标机上的落点目录失败：%v", err)
	}

	p := &contract.Plan{
		Mode: contract.ModeUpload,
		Task: contract.Task{
			Path: remoteDir,
			Upload: &contract.UploadTask{
				Source: localDir,
				Files:  []contract.UploadFile{{Path: localFile, Rel: "a.txt", Size: int64(len(body))}},
			},
		},
		Nodes: []contract.Node{node},
		Run:   contract.RunParams{TimeoutExecute: 30},
	}

	var panel bytes.Buffer
	dir := t.TempDir()
	paper, fail := Run(context.Background(), p, contract.Landings{
		Terminal: filepath.Join(dir, "terminal-output.txt"),
		ExecLog:  filepath.Join(dir, "SSHFleetExec.log"),
	}, &panel)
	if fail != nil {
		t.Fatalf("不该起不来：%+v", fail)
	}
	if len(paper.Items) != 1 {
		t.Fatalf("该交回一台的事实，实际 %d 条", len(paper.Items))
	}
	return panel.String()
}

func TestRunTransferPanelCountsCompletedNodes(t *testing.T) {
	stream := uploadPanelStream(t)

	// 要的那个数只在传输面板上：它由聚合器回填；别的行上的台数是工人自己数的，
	// 收口那一行调用删掉它照样是 1。所以按标签挑行，不整段搜。
	label := message.NodeProgressLabel()
	var found bool
	for _, line := range strings.Split(stream, "\n") {
		if strings.Contains(line, label) && strings.Contains(line, "1/1") {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("传输面板最后一帧没写「1/1 台完成」——收口没把结果交给聚合器？\n%s", stream)
	}
}

// 传输模式只有逐节点那一块：总进度那一行的标题一个字都不该出现。
//
// 两行都在的时候，跑到一半单行那条每帧上移一行、正好落在面板的末行上；收场那一帧是谁最后
// 退出就留谁。只画一块，「留谁」就不成其为问题了。
func TestRunTransferPanelHasNoTotalLine(t *testing.T) {
	stream := uploadPanelStream(t)

	if strings.Contains(stream, message.TotalProgressLabel()) {
		t.Fatalf("传输模式不该另起总进度那一行（它与逐节点面板抢同一条流）：\n%s", stream)
	}
	if !strings.Contains(stream, message.NodeProgressLabel()) {
		t.Fatalf("逐节点面板应当在画：\n%s", stream)
	}
}
