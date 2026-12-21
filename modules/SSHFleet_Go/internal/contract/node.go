package contract

// Node 是「对谁做」那一格里的一台机器：连接要素五样，外加凭据三样。
//
// 字段到这里时已经按「清单优先、配置兜底」补全过（词表「字段补全」），下游不再回头
// 看清单或配置——那是解析站的活。加密开着时 Password、KeyPassword 与 SuPassword 是
// **密文文件的相对名**，由凭据包解出明文后换掉；别处不该假设它已经是密码。
type Node struct {
	IP   string
	Port string
	User string

	// Password 是这一台的登录密码；加密开着时它是密文文件相对名的原值。
	Password string

	// NewPassword 是改密模式下这一台的新密码明文（来自清单第 5 列；加密开着时由解析站
	// 解出来）。只在改密模式有值，别的模式为空。
	NewPassword string

	// Key 是私钥文件路径；KeyPassword 是它的口令。
	// 两者**同源**取用：清单第 4 列配的私钥配第 7 列的口令，配置里的私钥配配置里的口令。
	Key         string
	KeyPassword string

	// SuUser 是 su 要切过去的那个账号，SuPassword 是它的口令（加密开着时是密文文件相对名）。
	//
	// 与登录账号分开两格：`--su` 时登录用 User／Password（或 Key），切换用这两个。清单
	// 第 5、6 列对应它们；没加 `--su` 的那一次它们不参与执行。
	SuUser     string
	SuPassword string

	// Downlink 是这一台在 su 分支下的成品下发串：账号逐台不同，所以串也只能逐台一条。
	//
	// 拼装仍在解析站（ADR-0010 的补充：执行站只发不拼），这里只是把成品的落点从「一次一条」
	// 改成「一台一条」。不加 `--su` 的那一趟这一格是空的，执行站读 `RunParams.Downlink`。
	Downlink string
}
