# 03: 配置的 `execution.sudo = true` 撞 `--su` 时先提示再继续

**要做的**：配置里 `sudo = true`（出厂默认）而命令行只给了 `--su` 时，确认段先提示「su 会让 sudo 失效」再问一句：y/n，默认 y 继续、n 退出；继续后本次按 `su` 生效、sudo 失效。配置 `sudo = false` 时给 `--su` 不弹提示；命令行同给 `--sudo` 与 `--su` 仍互斥硬拒，不靠提示放行。

- 触发条件：纸上 `Run.Su` 与 `Run.Sudo` 同真（只可能是配置的 `sudo = true` 加命令行 `--su` 造成；`--sudo` 与 `--su` 同给已在闸门参数搭配那层拒掉，`--no-sudo` 与 `--su` 同给是另一对互斥）。提示放在确认段，位置在脚本后缀回退的收尾之后、english 撞中文代填的门之前。
- 非交互 `--yes` 下自动按默认 y 继续并留痕；留痕措辞不得写「登录用户」「不含 sudo」这类与 `su` 不符的话。交互答 n 走既有取消留痕。
- 提示、问句、留痕由 `internal/message` 造，闸门 `internal/gate/confirm.go` 只决定放行或取消。
- `internal/parse/argv.go` 与 `internal/contract/plan.go` 里「`su` 为真时 `Sudo` 一定是假」「不设两者都真的形态」的注释改成真实形态：配置 `sudo = true` 时两者可同真，由确认段提示；命令行同给两开关记成冲突。

**Blocked by:** 02（`noShellSudoGate` 删除后的确认段顺序与身份显示）

**Status:** done

- [x] `bash tools/test.sh ./internal/gate/ ./internal/message/` 全绿。闸门新增用例：`Run.Sudo = true, Run.Su = true`（`--yes` 与非 `--yes`）出提示；`Run.Sudo = false, Run.Su = true` 不出提示；命令行 `--sudo --su` 仍被参数搭配那层拒。
- [x] `--yes` 下触发该提示时屏上照旧出「跳过确认」一行，返回的留痕文本含「su 失效」类事实且不含「登录用户」「不含 sudo」；确认段的单元测试断言该留痕行。
- [x] 交互答 n 退出且留取消痕；答 y（或直接回车）继续，`Run.Sudo` 仍为真但拼装按 `su` 走、下发行与不带配置 sudo 时同一条。
- [x] `bash tools/check.sh --docs` 通过。

## Comments

- 2026-12-15：工单落地；闸门与消息单测覆盖触发/不触发/`--yes` 留痕/措辞；真机验过 `--yes` 出提示并留痕、交互答 `n` 取消、答 `y` 继续到确认屏。
