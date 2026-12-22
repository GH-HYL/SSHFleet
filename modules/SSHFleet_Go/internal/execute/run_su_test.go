package execute

// su 那一支的两件事：输出怎么剥、没切过去怎么归类。
//
// 期望值写死字面量：剥法由 ADR-0073 决定 6 钉住（先剥标记、再剥第 0 字节的前缀），
// 分类名是随包 `config/keywords_error.conf` 第一组里那五条。

import (
	"strings"
	"testing"

	"sshfleet/internal/contract"
)

// TestStripPayloadMarkers 剥两枚标记：位置不限，标记自己那个换行一并去掉。
func TestStripPayloadMarkers(t *testing.T) {
	cases := []struct {
		name string
		in   string
		want string
	}{
		{"紧跟在提示语后面", "Password: \x1eSSHFLEET.SU.OK\x1e\nuid=0(root)", "Password: uid=0(root)"},
		{"前面没有提示语", "\x1eSSHFLEET.SU.OK\x1e\nhello", "hello"},
		{"两枚都在", "\x1eSSHFLEET.SU.OK\x1e\n\x1eSSHFLEET.SU.GO\x1e\n42", "42"},
		{"没有标记就原样交回", "Password: su: Authentication failure", "Password: su: Authentication failure"},
	}
	for _, c := range cases {
		if got := stripPayloadMarkers(c.in); got != c.want {
			t.Errorf("%s：得到 %q，想要 %q", c.name, got, c.want)
		}
	}
}

// TestStripOrder 次序不能反：标记先到时前缀不在第 0 字节，先剥前缀就漏掉它。
func TestStripOrder(t *testing.T) {
	// 合并流里标记先到、提示语后到的那一档。
	raw := "\x1eSSHFLEET.SU.OK\x1e\nPassword: id 输出"
	if got := stripPasswordPrompt(stripPayloadMarkers(raw)); got != "id 输出" {
		t.Fatalf("按正确次序剥完应是命令输出：%q", got)
	}

	// 反过来的次序（先剥前缀、后剥标记）会把 `Password: ` 留下：这条用例钉的是「不能反」。
	reversed := stripPayloadMarkers(stripPasswordPrompt(raw))
	if !strings.HasPrefix(reversed, "Password: ") {
		t.Fatalf("反着剥会留下前缀——正说明次序要紧：%q", reversed)
	}
}

// TestStripPasswordPromptOnlyAtHead 只剥第 0 字节处那一次，行中间的 `Password: ` 不动。
func TestStripPasswordPromptOnlyAtHead(t *testing.T) {
	if got := stripPasswordPrompt("ok\nPassword: 在中间"); got != "ok\nPassword: 在中间" {
		t.Fatalf("行中间那一段不该动：%q", got)
	}
}

// suCategories 手搓一份判据表，形状照随包 `keywords_error.conf`：su 的六类自成一组，
// 通用组里只剩跨模式的类。次序在 su 那一趟由 `withSuCategories` 并出来。
func suCategories() contract.Tables {
	return contract.Tables{
		SuCategories: []contract.Category{
			{Name: "su 目标账号口令已过期", Keywords: []string{"sshfleet.run.su_password_expired", "Changing password for", "Current password:", "(current) UNIX password:"}},
			{Name: "su 目标账号已过期", Keywords: []string{"Your account has expired", "User account has expired"}},
			{Name: "su 目标账号不存在", Keywords: []string{"does not exist or the user entry does not contain all the required fields", "user * does not exist"}},
			{Name: "su 目标账号不允许登录", Keywords: []string{"su: using restricted shell", "This account is currently not available"}},
			{Name: "su 认证阶段超时", Keywords: []string{"sshfleet.run.su_timeout"}},
			{Name: "su 认证失败", Keywords: []string{"su: Authentication failure", "su: Permission denied", "incorrect password"}},
			{Name: "su 身份切换异常", Keywords: []string{"sshfleet.run.su_not_started"}},
		},
		Categories: []contract.Category{
			{Name: "写脚本超时", Keywords: []string{"sshfleet.run.payload_timeout"}},
			{Name: "密码过期", Keywords: []string{"You are required to change your password immediately"}},
		},
	}
}

// TestSuVerdict 没有退出码的那几种原文各落进自己那一类；兜底那一类抢不走具体类。
func TestSuVerdict(t *testing.T) {
	tables := suCategories()

	notStarted := "sshfleet.run.su_not_started: no startup marker seen, identity not switched"
	cases := []struct {
		name string
		text string
		want string
	}{
		{"口令错", notStarted + "\nsu: Authentication failure", "su 认证失败"},
		{"策略拒或 faillock", notStarted + "\nsu: Permission denied", "su 认证失败"},
		{"账号不存在", notStarted + "\nuser ops does not exist", "su 目标账号不存在"},
		{"受限 shell", notStarted + "\nsu: using restricted shell /usr/sbin/nologin", "su 目标账号不允许登录"},
		{"口令过期", notStarted + "\nChanging password for ops", "su 目标账号口令已过期"},
		{"账号过期（Ubuntu）", notStarted + "\nYour account has expired; please contact your system administrator.", "su 目标账号已过期"},
		{"账号过期（CentOS）", notStarted + "\nYour account has expired; please contact your system administrator\nsu: User account has expired", "su 目标账号已过期"},
		{"认不出", notStarted + "\nsu: Error in service module", "su 身份切换异常"},
		{"认证阶段就超时", "sshfleet.run.su_timeout: timeout before startup marker, su did not finish", "su 认证阶段超时"},
		{"写脚本超时", "sshfleet.run.payload_timeout: payload write cut off by timeout, script never landed", "写脚本超时"},
	}
	for _, c := range cases {
		res := contract.NodeResult{ErrorText: c.text}
		if got := categoryOf(contract.ModeCommand, withSuCategories(tables), &res, "", false); got != c.want {
			t.Errorf("%s：得到 %q，想要 %q", c.name, got, c.want)
		}
	}
}

// TestSuVerdictWithoutExitCodeStaysOutOfCommandFailure 退出码为空时不会掉进「执行失败」那一档。
func TestSuVerdictWithoutExitCodeStaysOutOfCommandFailure(t *testing.T) {
	tables := suCategories()
	res := contract.NodeResult{
		ErrorText: "sshfleet.run.su_not_started: no startup marker seen, identity not switched\nsu: Authentication failure",
	}
	got := categoryOf(contract.ModeCommand, withSuCategories(tables), &res, "", false)
	if strings.HasPrefix(got, "执行失败") {
		t.Fatalf("没有退出码不该报执行失败：%q", got)
	}
	if got != "su 认证失败" {
		t.Fatalf("分类不对：%q", got)
	}
}

// TestSuPasswordExpiredBeatsPasswordExpired su 的过期类必须赢过通用的「密码过期」。
func TestSuPasswordExpiredBeatsPasswordExpired(t *testing.T) {
	tables := suCategories()
	res := contract.NodeResult{
		ErrorText: "sshfleet.run.su_password_expired: change-password conversation detected, session closed\nChanging password for ops\nYou are required to change your password immediately",
	}
	if got := categoryOf(contract.ModeCommand, withSuCategories(tables), &res, "", false); got != "su 目标账号口令已过期" {
		t.Fatalf("su 的过期类该排在「密码过期」之前：%q", got)
	}
}

// TestVerdictNotesSplitTimeout 到点收场与写不进去各说各的：两条报文不许合成一条。
//
// 合起来的代价不是丑：运维看到「没落盘」会去查盘与权限，而超时的现场是「送到一半到点了」，
// 该查网络与超时配置。两个环节的判据不同，报出来的话就不能是同一句。
func TestVerdictNotesSplitTimeout(t *testing.T) {
	if got, want := payloadNotDeliveredNote(true), "sshfleet.run.payload_timeout: payload write cut off by timeout, script never landed"; got != want {
		t.Fatalf("超时的「正文没落盘」报文不对：\n got  %q\n want %q", got, want)
	}
	if got, want := payloadNotDeliveredNote(false), "sshfleet.run.payload_not_delivered: no payload marker seen, script never landed"; got != want {
		t.Fatalf("没超时的「正文没落盘」报文不对：\n got  %q\n want %q", got, want)
	}
	if got, want := suNotStartedNote(true), "sshfleet.run.su_timeout: timeout before startup marker, su did not finish"; got != want {
		t.Fatalf("超时的「身份没切」报文不对：\n got  %q\n want %q", got, want)
	}
	if got, want := suNotStartedNote(false), "sshfleet.run.su_not_started: no startup marker seen, identity not switched"; got != want {
		t.Fatalf("没超时的「身份没切」报文不对：\n got  %q\n want %q", got, want)
	}
}

// TestSuCategoriesOnlyUnderSu 同一句原话出现在普通命令里，不落 su 的名字。
//
// incorrect password 不带 su: 前缀：远端程序自己吐这句、或者命令里碰到的程序回了这句，
// 都会原样进待匹配文本。这一条钉住「分类名跟着工具做过的事走」。
func TestSuCategoriesOnlyUnderSu(t *testing.T) {
	tables := suCategories()
	res := contract.NodeResult{ErrorText: "incorrect password"}

	if got := categoryOf(contract.ModeCommand, tables, &res, "", false); got != "incorrect password" {
		t.Fatalf("普通命令不该报 su 的类：%q", got)
	}
	if got := categoryOf(contract.ModeCommand, withSuCategories(tables), &res, "", false); got != "su 认证失败" {
		t.Fatalf("su 那一趟该落「su 认证失败」：%q", got)
	}
}

// TestSuVerdictReadsBothMarkers 判定三行：两枚到齐按命令收场；只有起跑标记按「正文没落盘」；
// 两枚都没到按「身份没切」。三种的退出码归属是这张表的全部内容，判错就是把工具的准备动作
// 当成命令的失败。
func TestSuVerdictReadsBothMarkers(t *testing.T) {
	code := 3
	f := endFacts{exitCode: &code}

	both := newSuWatch(nil)
	both.observe([]byte(suStartMarker))
	both.observe([]byte(suPayloadMarker))

	startedOnly := newSuWatch(nil)
	startedOnly.observe([]byte(suStartMarker))

	none := newSuWatch(nil)

	if v := suVerdictOf(true, both, f, "out"); v.code == nil || *v.code != 3 || v.output != "out" {
		t.Fatalf("两枚到齐该取命令自己的码：%+v", v)
	}
	if v := suVerdictOf(false, startedOnly, f, "out"); v.code != nil || !strings.Contains(v.msg, "payload_not_delivered") {
		t.Fatalf("只有起跑标记时该报「正文没落盘」且退出码为空：%+v", v)
	}
	if v := suVerdictOf(false, none, f, "su: Authentication failure"); v.code != nil || !strings.Contains(v.msg, "su_not_started") {
		t.Fatalf("两枚都没到该报「身份没切」且退出码为空：%+v", v)
	}
}

// TestSuVerdictCancelKeepsAbortSeal 被按停那台：报错里带中止封皮，与命令路、代填路同口径。
func TestSuVerdictCancelKeepsAbortSeal(t *testing.T) {
	text := "context canceled"
	f := endFacts{errText: &text, cancelled: true}
	v := suVerdictOf(false, newSuWatch(nil), f, "Password: \n")
	if !strings.Contains(v.note, "sshfleet.abort.canceled:") {
		t.Fatalf("取消没带中止封皮：%q", v.note)
	}
}

// TestSuWatchRecognizesRHELExpiry 红帽系 6/7 的改密问答：先一句 PAM 强制，再问
// `(current) UNIX password:`——`Changing password for` 要等当前口令输进去才出现，
// 只认那两句就会一直等到执行超时（2026-12-12 真机：CentOS 7.9 等满 60 秒）。
func TestSuWatchRecognizesRHELExpiry(t *testing.T) {
	w := newSuWatch(nil)
	w.observe([]byte("Password: "))
	if w.hasExpired() {
		t.Fatal("只有提示语，不该认成改密问答")
	}
	w.observe([]byte("You are required to change your password immediately (root enforced)\n"))
	if !w.hasExpired() {
		t.Fatal("PAM 那句「必须立刻改密」没认出来")
	}
}

// TestSuWatchRecognizesCurrentUnixPassword 红帽系的当前口令提示单独出现也要认。
func TestSuWatchRecognizesCurrentUnixPassword(t *testing.T) {
	w := newSuWatch(nil)
	w.observe([]byte("(current) UNIX password: "))
	if !w.hasExpired() {
		t.Fatal("`(current) UNIX password:` 没认出来")
	}
}

// TestSuWatchExpiryMarksAfterStartIgnored 起跑标记之后那句话是命令自己的，不算改密问答。
func TestSuWatchExpiryMarksAfterStartIgnored(t *testing.T) {
	w := newSuWatch(nil)
	w.observe([]byte(suStartMarker))
	w.observe([]byte("\n(current) UNIX password: "))
	if w.hasExpired() {
		t.Fatal("标记之后不该再认改密问答")
	}
}

// TestCloseNodeClassifiesBeforeScrubbing 口令与关键词撞字时，分类看原文、交出去的两格已经擦过。
//
// 1 位口令 `x` 会把 `exist` 遮成 `e****ist`；先遮再分类的话，关键词就匹配不上了
// （2026-12-12 实测：分类从「su 目标账号不存在」掉成「su 身份切换异常」）。
func TestCloseNodeClassifiesBeforeScrubbing(t *testing.T) {
	p := &contract.Plan{
		Mode:   contract.ModeCommand,
		Run:    contract.RunParams{Su: true},
		Tables: suCategories(),
		Nodes:  []contract.Node{{IP: "10.0.0.1", SuUser: "ghost", SuPassword: "x"}},
	}
	res := &contract.NodeResult{
		IP:        "10.0.0.1",
		ErrorText: "sshfleet.run.su_not_started: no startup marker seen, identity not switched\nsu: user ghost does not exist",
		Output:    "exist",
	}
	closeNode(p, 0, res, nil, "", false)

	if res.Category != "su 目标账号不存在" {
		t.Fatalf("分类该按未遮原文算：%q", res.Category)
	}
	if !strings.Contains(res.ErrorText, "e****ist") || strings.Contains(res.ErrorText, "does not exist") {
		t.Fatalf("交出去的原文没擦口令：%q", res.ErrorText)
	}
	if res.Output != "e****ist" {
		t.Fatalf("输出没擦口令：%q", res.Output)
	}
}

// TestCloseNodeScrubsFallbackCategory 认不出时分类名就是原文截出来的，那一格也要擦。
func TestCloseNodeScrubsFallbackCategory(t *testing.T) {
	p := &contract.Plan{
		Mode:   contract.ModeCommand,
		Run:    contract.RunParams{Su: true},
		Tables: suCategories(),
		Nodes:  []contract.Node{{IP: "10.0.0.1", SuPassword: "x"}},
	}
	res := &contract.NodeResult{IP: "10.0.0.1", ErrorText: "boom x"}
	closeNode(p, 0, res, nil, "", false)

	if strings.Contains(res.Category, "x") {
		t.Fatalf("兜底分类名里还留着口令：%q", res.Category)
	}
}
