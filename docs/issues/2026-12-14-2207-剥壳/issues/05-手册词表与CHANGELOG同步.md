# 05: 手册、词表与 CHANGELOG 同步

**要做的**：把使用者能看到的手册、README 与词表里与现行规则矛盾的旧说法改掉，并在 CHANGELOG 记下这一轮的可见变化。

- `docs/1-使用手册.md` 讲 `--no-shell` 的段落：`--no-shell` 不再只和 `-c` 一起用，`-s` 也能带；`--no-shell` 下 `--sudo` 照样生效，脚本落盘后按路径直执（`$0` 是全路径、解释器交给 shebang），命令支固定 `sudo /bin/sh -c '<原文>'`；出厂 `execution.sudo = true` 时裸 `--no-shell` 也以 root 跑，不想提权用 `--no-sudo` 或把配置 `execution.sudo` 置 `false`；`-a`、上传、下载、批量改密仍不能带 `--no-shell`。原先「`--no-shell` 遇 `sudo` 先问是否丢弃 sudo」「`--no-shell` 剥掉环境、locale 与 sudo」的说法按现行规则改写。
- `docs/3-进阶配置手册.md` 的 `execution.sudo` 条目：写清与命令行 `--su` 相撞时确认段提示「su 会让 sudo 失效」、默认 y 继续按 `su` 生效、`--yes` 自动继续并留痕；命令行同给 `--sudo` 与 `--su` 仍互斥。
- `docs/4-进阶知识手册.md` 讲外壳层数与 `--no-shell` 的段落：`--no-shell` 剥的只有环境段、locale 段与配置解释器；`-s --no-shell` 因落文件段与收尾段保留外层 `sh -c`，命令支 `-c --no-shell` 直接下发原文；sudo 是身份入口，不属于外壳策略。
- `README.md` 与 `GLOSSARY.md`（「外壳」「执行身份」词条）同步：`--no-shell` 能配 `-c` 与 `-s`，不剥 `sudo`，出厂配置下 `--no-shell` 的身份是 root。
- `CHANGELOG.md` 在 `## 未发布` 下按既有格式记一条本轮的可见变化：`-s --no-shell` 放开、`--no-shell` 下 `--sudo` 生效、不再弹「sudo 不生效」确认门、配置 `sudo = true` 撞 `--su` 的提示。
- 本次不写进手册的两处：外层 `sh -c` 留着的理由要不要进手册、目标机 `sh` 可获得性要不要进手册，留待统一写手册时再定。

**Blocked by:** 02（新行为已落地）、03（提示口径已定）

**Status:** done

- [x] `bash tools/check.sh --docs` 通过。
- [x] 在 `docs/`、`README.md`、`GLOSSARY.md` 里 grep「--no-shell 只能和 -c」「只能和 `-c` 一起使用」「脚本不能带 --no-shell」「--no-shell 下 sudo 不生效」「--no-shell 剥 sudo」，不再有旧说法。
- [x] `docs/1-使用手册.md` 的 `--no-shell` 段落覆盖 `-c` 与 `-s` 两种用法、`--no-shell --sudo` 效果、出厂配置下裸 `--no-shell` 是 root 与 `--no-sudo` 写法；`docs/3-进阶配置手册.md` 的 `execution.sudo` 条目覆盖与 `--su` 相撞的提示与 `--yes` 行为。
- [x] `CHANGELOG.md` 的 `## 未发布` 下有本轮记录，措辞不出现「登录用户」「不含 sudo」这类与 `su` 不符的话。

## Comments

- 2026-12-15：手册（1、2、3、4）、README、GLOSSARY 与 CHANGELOG 已同步；`bash tools/check.sh --docs` 通过。配置字段 `execution.sudo` 的说明住在 `docs/2-基础配置手册.md`，该处一并改写。
