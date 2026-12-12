# 19: `--no-shell` 配 `--su` 时剥掉工具那层壳

**要做的**：`--no-shell --su -c 'id'` 的下发串是 `su - -s /bin/sh '账号' -c '…'`，不以 `sh -c` 开头；不带 `--su` 的 `--no-shell` 行为不变。

**Blocked by:** 无，可立即开工

**Status:** done

- [ ] 单测断言 `--no-shell --su` 的成品串不以 `sh -c ` 开头、且内层仍是两枚标记加命令原文。
- [ ] 单测断言非 su 的 `--no-shell` 仍是命令原文逐字。
- [ ] 真机复跑一次 `--su --no-shell -c 'id'`：输出是目标账号、退出码 0、下发串只少外面那层壳（对照改前的原文）。
- [ ] `bash tools/test.sh ./internal/parse/` 全绿。

## Comments

- 2026-12-12：验收：`TestSuDownlinkNoShell` 钉住成品串不以 `sh -c ` 开头、串首是 `su - -s /bin/sh `。真机复跑 `--su --no-shell -c "id -un"`：输出 `saok`、退出码 0，日志里的命令行是 `su - -s /bin/sh 'saok' -c '…'`（改前是同一条前面还套着 `sh -c '…'`）。
