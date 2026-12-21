# 03: 手册、README 与词表同步

**要做的**：使用者翻得到的地方都写上 `history/SSHFleetScreen.log`：位置在 `history` 根目录、记什么（终端上除执行站输出外的全部内容）、不记什么及去哪看、时间行与说明行；`CHANGELOG.md` 未发布段记一条。

**Blocked by:** 01, 02

**Status:** done

- [x] `README.md` 的「结果与历史记录」目录树出现 `history/SSHFleetScreen.log`，并说明它不含执行站逐台输出、时间行只在开始、确认执行、汇总完成三处。对照：改前目录树只有 `SSHFleetTools.log`。
- [x] `docs/1-使用手册.md` 的「12 执行完，结果在哪」能查到该文件的位置、记录范围与执行站输出去哪看。对照：改前手册没有这个文件。
- [x] `docs/4-进阶知识手册.md` 说明记录只挂在唯一终端文字出口、执行站那条流不进记录、配置没读到不建 `history`。对照：改前没有这段。
- [x] `GLOSSARY.md` 新增「终端屏幕记录」词条，定义与 README、手册一致。对照：改前词表没有这个词。
- [x] `CHANGELOG.md` 未发布段有一条新增记录。对照：改前没有。
- [x] `bash tools/check.sh --docs` 通过。对照：不做文档路径与格式检查会漏掉失效引用。
