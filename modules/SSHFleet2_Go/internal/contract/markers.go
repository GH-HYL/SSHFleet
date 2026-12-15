package contract

// 远端往合并流里打的那几枚标记，名字只写在这里。
//
// 名字单点在 `contract.Marker*`；字节形态由名字派生，也只在这里成形：解析站拼进下发行的是
// 可见的 `printf "\036名字\036\n"` 片段（八进制转义，日志与报告里的「命令行」那一行还读得懂），
// 执行站在合并输出里比对的是原始字节 `RS 名字 RS`。两端都引用这里的常量，不再各拼一份
// （ADR-0075 决定 2、5，ADR-0082 决定 4）。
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

// markerRS 是标记两侧包着的那个 RS 字节（0x1e）。
const markerRS = "\x1e"

// Marker*Visible 是执行站在合并输出里比对的那一枚标记：RS + 名字 + RS。
const (
	MarkerSuStartVisible = markerRS + MarkerSuStart + markerRS
	MarkerPayloadVisible = markerRS + MarkerPayload + markerRS
	MarkerDirTmpVisible  = markerRS + MarkerDirTmp + markerRS
	MarkerDirNoneVisible = markerRS + MarkerDirNone + markerRS
)

// Marker*Printf 是解析站拼进下发行的 `printf` 片段：`printf "\036名字\036\n"; `。
//
// 用八进制转义写 RS，下发行里因此只有可见字符。
const (
	MarkerSuStartPrintf = `printf "\036` + MarkerSuStart + `\036\n"; `
	MarkerPayloadPrintf = `printf "\036` + MarkerPayload + `\036\n"; `
	MarkerDirTmpPrintf  = `printf "\036` + MarkerDirTmp + `\036\n"; `
	MarkerDirNonePrintf = `printf "\036` + MarkerDirNone + `\036\n"; `
)
