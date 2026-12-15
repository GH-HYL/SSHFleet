package execute

import (
	"errors"
	"strings"
	"testing"

	"sshfleet2/internal/contract"
)

// TestSettleSessionPayloadLanded 读事实说「等载荷标记」：见到标记算落盘，标记从输出里剥掉。
func TestSettleSessionPayloadLanded(t *testing.T) {
	c := &client{}
	p := &contract.Plan{}
	facts := contract.RunFacts{WaitPayloadMarker: true}
	res := &contract.NodeResult{}
	c.settleSession(p, facts, res, sessionRun{
		raw: contract.MarkerPayloadVisible + "\nhi\n",
		f:   endFactsOf(nil, false, false),
	})
	if res.Output != "hi" {
		t.Fatalf("输出该只剩 hi：%q", res.Output)
	}
	if res.ExitCode == nil || *res.ExitCode != 0 {
		t.Fatalf("载荷标记到了，退出码该是 0：%v", res.ExitCode)
	}
}

// TestSettleSessionPayloadMissing 没见到载荷标记：退出码置空，报「未落盘」，不冒充命令失败。
func TestSettleSessionPayloadMissing(t *testing.T) {
	c := &client{}
	p := &contract.Plan{}
	facts := contract.RunFacts{WaitPayloadMarker: true}
	res := &contract.NodeResult{}
	c.settleSession(p, facts, res, sessionRun{
		raw: "write failed\n",
		f:   endFactsOf(errors.New("Process exited with status 1"), false, false),
	})
	if res.ExitCode != nil {
		t.Fatalf("未落盘时退出码该置空：%v", *res.ExitCode)
	}
	if !strings.Contains(res.ErrorText, "sshfleet.run.payload_not_delivered") {
		t.Fatalf("该报未落盘报文：%q", res.ErrorText)
	}
}
