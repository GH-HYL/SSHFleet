package contract

// RunFacts 是这次执行的形状事实，执行站开一次会话只读它（ADR-0082 决定 4）。
//
// 它由解析站的合成器与下发行、stdin 正文同一次产出：纸上说怎么跑，下发行就长什么样，两者
// 不会漂移。执行站不再按 Run.Sudo／Su／NoShell／Answer 这些展示用开关重判组合。
type RunFacts struct {
	// Downlink 与 Stdin 是这次下发的两格成品，与 RunParams 上那两格同值。
	Downlink string
	Stdin    string

	// NeedsPTY 这次会话要不要分配终端；DrivesAnswers 这次要不要由代填驱动应答。
	NeedsPTY      bool
	DrivesAnswers bool

	// SuPassword 是 su 口令的送法：不送／开跑前先写／见首个输出字节再写。
	SuPassword SuPasswordMode

	// WaitIdentityMarker 收工前要等身份起跑标记（起跑标记出现之前不算命令开跑）。
	WaitIdentityMarker bool

	// WaitPayloadMarker 收工时要等载荷标记：落文件的路径等它确认文件已写好；su 无文件支
	// 沿用同一枚标记兼作「已开跑」（ADR-0075 决定 2 的复用，本轮原样保留）。
	WaitPayloadMarker bool
}

// SuPasswordMode 是 su 口令送进会话 stdin 的时机。
type SuPasswordMode string

const (
	// SuPasswordNotSent 这次不是 su，不送口令。
	SuPasswordNotSent SuPasswordMode = "not_sent"
	// SuPasswordBeforeStart 管道路：会话 Start 之后、正文之前先写一次。
	SuPasswordBeforeStart SuPasswordMode = "before_start"
	// SuPasswordOnFirstOutput 终端路：见输出首个字节再写，3 秒无输出盲写兜底，只发一次。
	SuPasswordOnFirstOutput SuPasswordMode = "on_first_output"
)
