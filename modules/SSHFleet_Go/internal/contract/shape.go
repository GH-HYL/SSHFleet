package contract

// Shape 一次执行的五维形状（ADR-0082 决定 1）：载荷、交互、身份、外壳策略、执行核心。
//
// 形状由解析站从纸面参数算出，随纸交给闸门，也是合成器与各段落唯一看得全的东西：
// 闸门读同一份声明判搭配冲突（决定 4），合成器按它摆固定槽位、定段落形态（决定 3）。
// 零值是「没有下发行」：上传、下载、批量改密不在形状的射程内，Payload 留 PayloadNone。
type Shape struct {
	Payload  PayloadShape
	Interact InteractionShape
	Identity IdentityShape
	Shell    ShellShape
	Core     CoreShape

	// SizeLimited 这一次的整条下发行受 98304 字节额度限制：由合成器汇总段落契约里
	// 「受 98304 额度限制」那一格得出（正文编进命令行时成立，即 PayloadArgvFile）。
	// 闸门量长度读这一格，不再另看 Run 上的开关。
	SizeLimited bool
}

// PayloadShape 是载荷这一维：正文从哪条通道走、落到哪里。
type PayloadShape int

const (
	// PayloadNone 这次没有下发行：上传、下载、批量改密。
	PayloadNone PayloadShape = iota
	// PayloadStdinDirect -c：正文走 stdin 交给解释器。
	PayloadStdinDirect
	// PayloadStdinFile -s：正文走 stdin 落远端文件。
	PayloadStdinFile
	// PayloadArgvFile -a：正文 base64 进命令行、落远端文件。
	PayloadArgvFile
	// PayloadRawInline --no-shell 的命令原文直接进命令行。
	PayloadRawInline
)

// InteractionShape 是交互这一维：要不要终端代填。
type InteractionShape int

const (
	InteractionNone InteractionShape = iota
	InteractionAnswers
)

// IdentityShape 是身份这一维：以谁跑、要不要切账号。
type IdentityShape int

const (
	IdentityLogin IdentityShape = iota
	IdentitySudo
	IdentitySu
)

// ShellShape 是外壳策略这一维：工具那层 sh -c 与环境段要不要。
type ShellShape int

const (
	ShellPosixHost ShellShape = iota
	ShellRaw
)

// CoreShape 是执行核心这一维：一条程序调用，还是命令原文。
type CoreShape int

const (
	// CoreInvoke 一条程序调用，如 `bash "$f"`、`"$f"`。
	CoreInvoke CoreShape = iota
	// CoreRawText 命令原文。
	CoreRawText
)
