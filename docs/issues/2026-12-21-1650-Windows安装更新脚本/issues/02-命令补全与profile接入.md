# 02: PowerShell 命令补全生成与 profile 接入

**要做的**：`release.py` 从 `options.go` 的选项表生成 PowerShell 版补全 `SSHFleet.completion.ps1`（占位符与 bash 同源，互斥规则与 bash 版一致）；安装脚本把补全文件写进程序目录，并在探测到的当前用户 PowerShell profile（5.1 与 pwsh 7）末尾按标记追加 dot-source 行；升级时旧补全或旧 profile 有差异先问再更新并备份；回滚恢复补全文件与 profile；汇总给出补全文件与 profile 路径；记录文件含补全与 profile 字段。

**Blocked by:** 01 Windows 安装更新脚本主体与打包接入

**Status:** done

- [x] Windows 包生成出的 `setup-自动化安装脚本.ps1` 与补全内容里占位符全替换；`SSHFleet.completion.ps1` 用 `pwsh` 与 `powershell.exe` 分别 dot-source 后，`TabExpansion2 'SSHFleet -' 1` 的候选含 `--command`、`--change-password` 等选项；输入 `SSHFleet -c ls -` 时候选不含 `--upload`、`--script`、`--path` 等互斥项；`SSHFleet -f ` 位置给文件候选。
- [x] 沙盒里首次安装选装补全：补全文件出现在程序目录（UTF-8 BOM），探测到的两个 profile 各自末尾出现标记注释与 dot-source 行（原本不存在时文件被新建并在记录里标出），已有内容不被改；不装补全时一行不动、不建文件。
- [x] 升级时把沙盒里的旧补全文件改成「旧内容」：屏幕列出旧版落点并问是否更新；答是后旧补全与旧 profile 备份到 `backup\<日期_时间>\completion\`，补全文件换成新版，profile 不多出重复标记；答否一行不动。
- [x] 补全文件与新版一致且 profile 都有标记时：打印「命令补全已是最新，无需处理。」且不问。
- [x] 回滚后：本次新建的补全文件与本次新建的 profile 删掉，原有的 profile 恢复原内容，原有补全恢复旧内容；`ROLLED_BACK=1` 后重复回滚不再改动。