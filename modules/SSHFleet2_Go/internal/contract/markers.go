package contract

// 远端往合并流里打的那几枚标记，名字只写在这里。
//
// 两端各拼自己的形态：解析站那半写成 `printf "\036名字\036\n"`——用八进制转义，
// 下发行里因此只有可见字符，日志与报告里的「命令行」那一行还读得懂；执行站那半用
// `\x1e名字\x1e` 直接比。形态不同、名字同源，改一个字只改这里（ADR-0075 决定 2、5）。
const (
	// MarkerSuStart 起跑标记：身份切过去了，正文可以送。
	MarkerSuStart = "SSHFLEET.SU.OK"

	// MarkerPayload 载荷标记：文件已经写好，解释器就要启动。
	MarkerPayload = "SSHFLEET.SU.GO"

	// MarkerDirTmp 落点兜底：内存盘不可写，这一台的脚本落在 `/tmp`。
	MarkerDirTmp = "SSHFLEET.DIR.TMP"

	// MarkerDirNone 落点全无：`/dev/shm` 与 `/tmp` 都不可写，脚本根本没落地。
	MarkerDirNone = "SSHFLEET.DIR.NONE"
)
