package execute

import (
	"testing"

	"sshfleet/internal/contract"
	"sshfleet/internal/message"
)

func passwdTestPlan() *contract.Plan {
	return &contract.Plan{
		Mode: contract.ModePasswd,
		Task: contract.Task{Passwd: &contract.PasswdTask{}},
		Tables: contract.Tables{
			Categories: []contract.Category{{
				Name:     message.CategoryPasswdExpired,
				Keywords: []string{"password expired"},
			}},
			PasswdSteps: []contract.PasswdStep{
				{Keywords: []string{"Current password:"}, Value: contract.PasswdValueCurrent, Max: 1},
				{Keywords: []string{"New password:"}, Value: contract.PasswdValueNew, Max: 1},
			},
		},
	}
}

func hookValuesFor(t *testing.T, node contract.Node) []string {
	t.Helper()
	out := &lockedBuffer{}
	hook := newPasswdHook(out, passwdTestPlan(), node.Password, node.NewPassword)
	hook.Write([]byte("password expired\nCurrent password: "))
	hook.Flush()
	v1 := (<-hook.Events()).text
	hook.Write([]byte("New password: "))
	hook.Flush()
	v2 := (<-hook.Events()).text
	return []string{v1, v2}
}

// 每台的新密码取本台节点上的字段；两台账号密码不同时互不串用，采集脱敏同时擦登录密码与新密码。
func TestPasswdUsesEachNodesNewPassword(t *testing.T) {
	nodeA := contract.Node{Password: "oldA#1", NewPassword: "newA#1"}
	nodeB := contract.Node{Password: "oldB#2", NewPassword: "newB#2"}

	vA := hookValuesFor(t, nodeA)
	vB := hookValuesFor(t, nodeB)
	if vA[0] != "oldA#1" || vA[1] != "newA#1" {
		t.Fatalf("A 台喂入值不对：%v", vA)
	}
	if vB[0] != "oldB#2" || vB[1] != "newB#2" {
		t.Fatalf("B 台喂入值不对：%v", vB)
	}
	if vA[1] == vB[1] {
		t.Fatalf("两台串用了同一个新密码：%q", vA[1])
	}

	cA := &client{node: nodeA}
	cB := &client{node: nodeB}
	secretsA := cA.secrets()
	secretsB := cB.secrets()
	if len(secretsA) != 2 || secretsA[0] != "oldA#1" || secretsA[1] != "newA#1" {
		t.Fatalf("A 台脱敏清单不对：%v", secretsA)
	}
	if len(secretsB) != 2 || secretsB[0] != "oldB#2" || secretsB[1] != "newB#2" {
		t.Fatalf("B 台脱敏清单不对：%v", secretsB)
	}
}
