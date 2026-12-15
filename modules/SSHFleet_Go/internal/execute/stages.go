package execute

// 各摊的环节名。判定层与配置只认这几个字符串——改名等于让那一类失败落到「未归类」，
// 所以集中在这里、带注释，不散在调用点手打。
//
// 命名纪律（ADR-0021 决定第 8 条第 2 款）：环节名只陈述「哪一步、什么现象」，
// 不用 partial／failed 这类替使用者下结论的词。
//
// 本单只搬命令模式用得到的这几条；传输、代填、改密的环节名随各自那一单搬。

const (
	// session 会话与终端
	sessionCreateFailed  = "create_failed"  // 目标机不给开会话
	sessionPtyFailed     = "pty_failed"     // 目标机拒绝分配终端
	sessionChannelFailed = "channel_failed" // 拿不到输入通道
	sessionExitMissing   = "exit_missing"   // 会话结束了、没收到退出状态（库已分类）

	// run 命令执行
	runTimeout  = "timeout"  // 命令跑太久，到点收场
	runRejected = "rejected" // 目标机接受了连接，但拒绝执行这条命令（没跑起来，没有退出码）

	// run 里 su 那一支的三条现象：口令过期转成改密问答、到点还没切过去、压根没见到起跑标记。
	// 三条都是现象，不是结论——归哪一类由判据表说。
	runSuPasswordExpired = "su_password_expired"
	runSuTimeout         = "su_timeout"
	runSuNotStarted      = "su_not_started"

	// runPayloadNotDelivered 是「正文没落盘」：正文该落成文件，但载荷标记没出现。
	// 写文件那条命令的退出码不算本次任务的码，所以这一格配的是无码组（ADR-0075 决定 3）。
	runPayloadNotDelivered = "payload_not_delivered"

	// runPayloadTimeout 是「正文送到一半到点了」：落文件那一段没走完，载荷标记没出现。
	// 与上一条分开——写不进去查盘与权限，到点查网络与超时配置，两处要查的东西不同。
	runPayloadTimeout = "payload_timeout"
)
