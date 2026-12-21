package report

// 报告站：跑完之后出两样——屏幕上那段统计块，与本次归档目录里的 `report.txt`。
//
// 它只做四件事：解开运行上下文、把该遮的遮掉、向 `message` 要那两段字、一处上屏一处落盘。
// 一个字的版面都不自己排（版面全在 `message`），一条路径都不自己拼（`report.txt` 的落点
// 由归档包发、塔尖转手）。
//
// 为什么它是唯一解得开运行上下文的地方：见 contract/runmeta.go 与 ADR-0035 决定九。

import (
	"os"

	"sshfleet/internal/archive"
	"sshfleet/internal/console"
	"sshfleet/internal/contract"
	"sshfleet/internal/mask"
	"sshfleet/internal/message"
)

// Run 递第三张纸与本次的落点，出屏幕统计块、写 `report.txt`，收尾补上「最新一次」链接。
//
// 次序照老版：先打统计块，再写文件。反过来的话，写文件失败时屏幕上什么都没有，
// 使用者只能看到一句报错、看不到这次跑成什么样。
//
// 交回的 warnings 是「打过了、还要记进工具日志」的那几句（今天只有链接那两句）：报告站自己
// 上屏（ADR-0032 决定四把「报告站上屏」列为四处之一），留痕交塔尖——它不持日志句柄。
//
// 失败交「起不来」的纸、不交 `error`：句子只由 `message` 按类别成形，站里拼的半句中文
// 贴不进那一屏（ADR-0047、ADR-0057）。与执行站同形，塔尖那两处接法因此也只剩一种。
func Run(l contract.Ledger, paths archive.Paths) (warnings []message.Line, cannot *contract.CannotStart) {
	// 解不开就是封与解两处漂了：直接报，不猜、不拿别处的值顶（15 号单「运行上下文的用法」）。
	body, reason, bad := openRunMeta(l.RunMeta)
	if bad {
		return nil, &contract.CannotStart{Where: contract.WhereOutput, Reason: reason}
	}

	// 遮在报告站这一侧做，两处产出共用同一份已遮的值：贴出去的命令行与清单只有一个版。
	// 本次要遮哪些列由解析站汇总在资源里（改密模式含第 5 列新密码）。
	maskColumns := l.Resources.ManifestFacts.MaskColumns
	maskedArgv := mask.CommandLine(body.Argv, maskColumns, body.Encrypted)
	maskedManifest := mask.InlineRecordIf(l.Resources.Manifest, maskColumns, body.Encrypted)

	console.Print(message.StatisticsLine(l, body.ShowCategoryTips, body.ErrorKeywordsPath))

	if err := os.WriteFile(paths.Report, []byte(message.ReportText(l, body, maskedArgv, maskedManifest)), 0o644); err != nil {
		return nil, &contract.CannotStart{Where: contract.WhereOutput, Reason: contract.CannotStartReason{
			Kind:   contract.CannotStartReportWrite,
			Place:  paths.Report,
			Origin: err.Error(),
		}}
	}

	// 备份原料：脚本与代填原样复制（归档包的事），清单存脱敏副本（mask 的事）。
	// 这一步失败算「起不来」——老版就是把它当失败收场的：归档里缺原料，事后没人说得清
	// 那次到底用了什么。
	if err := archive.Backup(paths.Assets, body.ScriptPath, body.AnswerRaw); err != nil {
		return warnings, &contract.CannotStart{Where: contract.WhereOutput, Reason: contract.CannotStartReason{
			Kind:   contract.CannotStartReportResource,
			Origin: err.Error(),
		}}
	}
	if err := mask.WriteManifestCopy(l.Resources.Manifest, paths.Assets, maskColumns, body.Encrypted); err != nil {
		return warnings, &contract.CannotStart{Where: contract.WhereOutput, Reason: contract.CannotStartReason{
			Kind:   contract.CannotStartReportManifest,
			Origin: err.Error(),
		}}
	}

	// 两张表格：开关在密文里（报告站读不到配置），关掉就不生成。失败只留痕、不中断——
	// 老版注释写得很清楚：终端一关，只有工具日志能说明这次的表格为什么没生成。
	for _, one := range []struct {
		on    bool
		path  string
		name  string
		write func() error
	}{
		{body.OutputToXlsx, paths.OutputXlsx, archive.NameOutputXlsx,
			func() error { return writeTerminalXlsx(paths.OutputXlsx, l, body.Mode) }},
		{body.ResultsToXlsx, paths.ResultsXlsx, archive.NameResultsXlsx,
			func() error { return writeResultsXlsx(paths.ResultsXlsx, l, body.Mode) }},
	} {
		if !one.on {
			continue
		}
		if werr := one.write(); werr != nil {
			w := message.XlsxFailed(one.name, werr)
			console.Print(w)
			warnings = append(warnings, w)
		}
	}

	// 收尾：当前目录下那条入口指到这一次。建不起来与「撞上同名文件」都不算失败。
	if skipped, lerr := archive.CreateLatestLink(paths.Root); lerr != nil {
		w := message.LatestLinkFailed(archive.LatestName, lerr)
		console.Print(w)
		warnings = append(warnings, w)
	} else if skipped {
		w := message.LatestLinkSkipped(archive.LatestName)
		console.Print(w)
		warnings = append(warnings, w)
	}
	return warnings, nil
}
