#!/usr/bin/env bash
# 安装更新脚本的场景测试：一条命令生成待测脚本，把全新安装、升级合并、判据文件、
# 文档、程序路径、补全、自检、回滚、各种拒绝各跑一遍。
#
# 跑法（与 tools/test.sh 一样会转进 WSL）：
#   bash tools/release/test_setup.sh

set -u

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../.." && pwd)"

case "$(uname -s)" in
MINGW* | MSYS* | CYGWIN*)
    export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
    exec wsl.exe -d "${SSHFLEET_WSL_DISTRO:-Ubuntu-26.04}" --cd "$(cygpath -w "$root")" -- bash tools/release/test_setup.sh "$@"
    ;;
esac

sandbox="$root/build/test-setup-tests-$(date +%Y%m%d)"
rm -rf "$sandbox"
mkdir -p "$sandbox/tmp" "$sandbox/scenes" "$sandbox/pathbin"
export TMPDIR="$sandbox/tmp" GOTMPDIR="$sandbox/tmp" TMP="$sandbox/tmp" TEMP="$sandbox/tmp"

NRBASE=""
cleanup() {
    if [ -n "$NRBASE" ] && [ -d "$NRBASE" ]; then
        rm -rf -- "$NRBASE"
    fi
}
trap cleanup EXIT

PASS=0
FAIL=0
SKIP=0
FAILED_NAMES=()
UNVERIFIED=()

pass() { PASS=$((PASS + 1)); printf '  [通过] %s\n' "$1"; }
fail() {
    FAIL=$((FAIL + 1))
    FAILED_NAMES+=("$1")
    printf '  [失败] %s%s\n' "$1" "${2:+ — $2}"
}
skip() { SKIP=$((SKIP + 1)); UNVERIFIED+=("$1"); printf '  [跳过] %s\n' "$1"; }

assert_eq() { # <名字> <期望> <实际>
    if [ "$2" = "$3" ]; then pass "$1"; else fail "$1" "期望 [$2] 实际 [$3]"; fi
}
assert_contains() { # <名字> <文本> <要找的>
    case "$2" in *"$3"*) pass "$1" ;; *) fail "$1" "输出里找不到「$3」" ;; esac
}
assert_not_contains() { # <名字> <文本> <不该有的>
    case "$2" in *"$3"*) fail "$1" "输出里不该出现「$3」" ;; *) pass "$1" ;; esac
}
assert_file() {
    if [ -f "$2" ]; then pass "$1"; else fail "$1" "缺少文件 $2"; fi
}
assert_no_file() {
    if [ -e "$2" ]; then fail "$1" "$2 不该存在"; else pass "$1"; fi
}
assert_same() { # <名字> <文件a> <文件b>
    if [ -f "$2" ] && [ -f "$3" ] && cmp -s -- "$2" "$3"; then pass "$1"; else fail "$1" "$2 与 $3 内容不同或缺失"; fi
}
assert_grep() { # <名字> <文件> <模式>
    if grep -qE -- "$3" "$2" 2>/dev/null; then pass "$1"; else fail "$1" "$2 里找不到 /$3/"; fi
}

# ── 公共素材：工具路径、待测脚本、程序、包 ─────────────────────

for c in bash sh awk sed grep cmp diff cp mv rm mkdir rmdir chmod chown dirname basename \
    readlink realpath wc tr date id mktemp cat touch env sort head; do
    p=$(command -v "$c" 2>/dev/null) || continue
    ln -sf "$p" "$sandbox/pathbin/$c"
done
PATHBIN="$sandbox/pathbin"

echo "== 生成链路 =="

mkdir -p "$sandbox/pkg"
python3 - "$root" "$sandbox/pkg" <<'PY' || exit 1
import sys, pathlib
root = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(root / "tools" / "release"))
import release
release.stage_linux_install(pathlib.Path(sys.argv[2]))
PY
GEN="$sandbox/pkg/setup-自动化安装脚本.sh"
assert_file "包里产出 setup-自动化安装脚本.sh" "$GEN"
if [ -f "$sandbox/pkg/install.sh" ]; then fail "包里不再有 install.sh" "仍有 install.sh"; else pass "包里不再有 install.sh"; fi
ph=""
for x in "@OPTIONS@" "@MODES@" "@BATCH@" "@KEYTOOLS@" "@ALIAS_MAP@"; do
    grep -qF -- "$x" "$GEN" && ph="$ph $x"
done
assert_eq "占位符都已替换" "" "$ph"

sh_out=""
sh_rc=0
sh_out=$(env PATH="$PATHBIN" /bin/sh "$GEN" 2>&1) || sh_rc=$?
assert_eq "sh 调用退出 1" "1" "$sh_rc"
assert_contains "sh 调用提示改用 bash" "$sh_out" "请用 bash 执行"

sed -n "/^    cat <<'SSHFLEET_COMPLETION_EOF'\$/,/^SSHFLEET_COMPLETION_EOF\$/p" "$GEN" | sed '1d;$d' > "$sandbox/completion.expected"
if [ -s "$sandbox/completion.expected" ]; then pass "从生成脚本里取到补全内容"; else fail "从生成脚本里取到补全内容" "空文件"; fi
comp_register=$(/bin/bash -c 'source "$1" && complete -p SSHFleet' _ "$sandbox/completion.expected" 2>&1)
assert_contains "补全已登记到 SSHFleet" "$comp_register" "complete -F _sshfleet SSHFleet"
comp_cand=$(/bin/bash -c 'source "$1"; COMP_WORDS=(SSHFleet -); COMP_CWORD=1; _sshfleet; printf "%s\n" "${COMPREPLY[@]}"' _ "$sandbox/completion.expected" 2>&1)
assert_contains "模拟 SSHFleet - 有选项候选" "$comp_cand" "--command"
assert_contains "模拟候选里含所有选项形态" "$comp_cand" "--change-password"
comp_clash=$(/bin/bash -c 'source "$1"; COMP_WORDS=(SSHFleet -c ls -); COMP_CWORD=3; _sshfleet; printf "%s\n" "${COMPREPLY[@]}"' _ "$sandbox/completion.expected" 2>&1)
assert_not_contains "互斥项被剔除（-c 之后不出现 --upload）" "$comp_clash" "--upload"

printf '== 编译 Linux 版程序 ==\n'
(cd "$root/modules/SSHFleet_Go" && GOOS=linux GOARCH=amd64 go build -o "$sandbox/SSHFleet" .) || { echo "编译失败，测试中止"; exit 1; }
cp "$sandbox/SSHFleet" "$sandbox/pkg/SSHFleet"
mkdir -p "$sandbox/pkg/config" "$sandbox/pkg/docs"
cp "$root/modules/SSHFleet_Go/config/SSHFleet-for-linux.conf" "$sandbox/pkg/config/SSHFleet.conf"
cp "$root/modules/SSHFleet_Go/config/"keywords_*.conf "$sandbox/pkg/config/"
cp "$root/docs/"[0-9]-*.md "$sandbox/pkg/docs/"
cp "$root/README.md" "$root/CHANGELOG.md" "$sandbox/pkg/"
PKG="$sandbox/pkg"
EXPECTED_COMP="$sandbox/completion.expected"

# ── 场景工具 ────────────────────────────────────────────────

new_scene() { # <名字>；场景根在 $SC，工作目录在 $SCWORK
    SC="$sandbox/scenes/$1"
    rm -rf "$SC"
    mkdir -p "$SC/home" "$SC/run" "$SC/root/bin" "$SC/root/usr/share/bash-completion"
    touch "$SC/root/usr/share/bash-completion/bash_completion"
    SCWORK="$SC/node"
}

RUN_RC=0
RUN_OUT=""
RUN_SEQ=0
run_setup() { # <场景目录> <stdin 内容> [参数...]
    local sc="$1" answers="$2"
    shift 2
    RUN_RC=0
    RUN_SEQ=$((RUN_SEQ + 1))
    (cd "$sc/run" && printf '%s' "$answers" | env TMPDIR="$sandbox/tmp" HOME="$sc/home" SHELL=/bin/bash \
        SSHFLEET_SETUP_SYSROOT="$sc/root" PATH="$PATHBIN" /bin/bash "$PKG/setup-自动化安装脚本.sh" "$@") > "$sc/out.$RUN_SEQ.txt" 2>&1 || RUN_RC=$?
    cp "$sc/out.$RUN_SEQ.txt" "$sc/out.txt"
    RUN_OUT=$(cat "$sc/out.txt")
}

run_setup_nr() { # 以非 root 跑：<场景目录> <stdin 内容> [参数...]
    local sc="$1" answers="$2"
    shift 2
    RUN_RC=0
    local -a prefix=()
    if [ "$(id -u)" -eq 0 ]; then
        prefix=(runuser -u sshfleet --)
    fi
    (cd "$sc/run" && printf '%s' "$answers" | "${prefix[@]}" env TMPDIR="$sandbox/tmp" HOME="$sc/home" SHELL=/bin/bash \
        SSHFLEET_SETUP_SYSROOT="$sc/root" PATH="$PATHBIN" /bin/bash "$PKG/setup-自动化安装脚本.sh" "$@") > "$sc/out.txt" 2>&1 || RUN_RC=$?
    RUN_OUT=$(cat "$sc/out.txt")
}

latest_record() {
    ls "$1/run"/SSHFleet-安装更新记录-*.txt 2>/dev/null | sort | tail -1
}

# 造一个带基线、个人值、旧键、自加行、删行、默认值变化的升级现场（与规格场景 2 对应）
build_upgrade_scene() { # <SC>
    local sc="$1" w="$1/node"
    mkdir -p "$w/config" "$w/docs" "$w/history"
    python3 - "$PKG/config/SSHFleet.conf" "$w/config/SSHFleet.conf" "$w/.sshfleet-baseline.conf" <<'PY'
import sys
tpl, oldp, basep = sys.argv[1:4]
n = open(tpl, encoding="utf-8").read()
b = n.replace("transfer_retry   = 1        # 每个文件失败后重传的次数；0 = 不重试（上传与下载共用）\n", "")
b = b.replace("timeout_transfer = 300", "timeout_transfer = 200")
b = b.replace("max_bytes = 10485760     # 脚本正文上限（字节），脚本文件大小的限制",
              "max_bytes = 10485760     # 脚本正文上限（字节），脚本文件大小的限制\nmax_mb    = 10           # 旧版才有的键")
o = b
o = o.replace("port       = 22", "port       = 2222")
o = o.replace('user       = "root"', 'user       = "admin"')
o = o.replace("timeout_transfer = 200", "timeout_transfer = 250")
o = o.replace('TERM   = "dumb"          # 统一成哑终端，抑制彩色与转义序列\n', "")
o = o.replace('PATH   = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"   # 补一组标准目录（非交互会话的 PATH 常只剩 /usr/bin:/bin）',
              'PATH   = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"   # 补一组标准目录（非交互会话的 PATH 常只剩 /usr/bin:/bin）\nMY_VAR = "x"')
o = o.replace('".py" = "python3"', '.py = "python3.12"')
open(basep, "w", encoding="utf-8").write(b)
open(oldp, "w", encoding="utf-8").write(o)
PY
    echo "old-doc" > "$w/docs/1-使用手册.md"
    echo "old-doc2" > "$w/docs/2-基础配置手册.md"
    echo "user note" > "$w/docs/我的笔记.md"
    echo "old-readme" > "$w/README.md"
    echo "old-changelog" > "$w/CHANGELOG.md"
    echo "old history line" > "$w/history/SSHFleetTools.log"
    echo "old latest" > "$w/latest_history"
    printf 'old program\n' > "$sc/root/bin/SSHFleet"
    chmod 755 "$sc/root/bin/SSHFleet"
    cp "$PKG/config/"keywords_*.conf "$w/config/"
    rm -f "$w/config/keywords_passwd.conf"          # 升级时缺一份判据 → 应提示「原本没有」
    echo "changed line" >> "$w/config/keywords_error.conf"
    mkdir -p "$sc/root/usr/share/bash-completion/completions"
    echo "old completion" > "$sc/root/usr/share/bash-completion/completions/SSHFleet"
}

# ── 场景 1：首次安装与回滚 ──────────────────────────────────

echo "== 场景 1：首次安装 =="

new_scene fresh-a
run_setup "$SC" $'n\n' "$SCWORK"
assert_eq "路径不存在答 n：退出非零" "1" "$RUN_RC"
assert_contains "路径不存在答 n：说明未新建" "$RUN_OUT" "未新建"
assert_no_file "路径不存在答 n：目录没被建" "$SCWORK"
assert_eq "路径不存在答 n：没有记录文件" "" "$(latest_record "$SC")"

new_scene fresh-b
run_setup "$SC" $'y\nn\n' "$SCWORK"
assert_eq "首次安装确认答 n：退出 0" "0" "$RUN_RC"
assert_contains "首次安装确认答 n：打印未做改动" "$RUN_OUT" "已取消，未做任何改动"
assert_no_file "首次安装确认答 n：目录也没建" "$SCWORK"
assert_eq "首次安装确认答 n：没有记录文件" "" "$(latest_record "$SC")"

new_scene fresh-c
run_setup "$SC" $'y\ny\n1\ny\ny\n1\n' "$SCWORK"
assert_eq "首次安装：退出 0" "0" "$RUN_RC"
assert_file "首次安装：工作目录已建" "$SCWORK/config/SSHFleet.conf"
assert_same "首次安装：配置是包里那份" "$SCWORK/config/SSHFleet.conf" "$PKG/config/SSHFleet.conf"
assert_file "首次安装：判据文件就位" "$SCWORK/config/keywords_error.conf"
assert_file "首次安装：手册就位" "$SCWORK/docs/1-使用手册.md"
assert_file "首次安装：README 与 CHANGELOG" "$SCWORK/CHANGELOG.md"
assert_file "首次安装：程序装到选定位置" "$SC/root/bin/SSHFleet"
if [ -x "$SC/root/bin/SSHFleet" ]; then pass "首次安装：程序可执行"; else fail "首次安装：程序可执行"; fi
assert_same "首次安装：程序是包里那份" "$SC/root/bin/SSHFleet" "$PKG/SSHFleet"
assert_same "首次安装：全局补全内容正确" "$SC/root/usr/share/bash-completion/completions/SSHFleet" "$EXPECTED_COMP"
assert_same "首次安装：基线写成包里的模板" "$SCWORK/.sshfleet-baseline.conf" "$PKG/config/SSHFleet.conf"
assert_no_file "首次安装：自检没在工作目录建 history" "$SCWORK/history"
assert_no_file "首次安装：干净目录不建备份目录" "$SCWORK/backup"
REC=$(latest_record "$SC")
assert_file "首次安装：写了记录文件" "$REC"
assert_grep "首次安装：记录动作是 install" "$REC" "^ACTION=install$"
assert_grep "首次安装：记录自检通过" "$REC" "^SELFCHECK=passed$"
assert_contains "首次安装：汇总有记录路径" "$RUN_OUT" "记录：$REC"
assert_contains "首次安装：汇总有可照敲的回滚命令" "$RUN_OUT" "要回滚本次改动，执行：$PKG/setup-自动化安装脚本.sh --rollback $REC"

run_setup "$SC" $'y\n' --rollback "$REC"
assert_eq "首次安装回滚：退出 0" "0" "$RUN_RC"
assert_contains "首次安装回滚：打印已回滚" "$RUN_OUT" "已回滚"
assert_no_file "首次安装回滚：工作目录被删掉" "$SCWORK"
assert_no_file "首次安装回滚：程序被删掉" "$SC/root/bin/SSHFleet"
assert_no_file "首次安装回滚：补全被删掉" "$SC/root/usr/share/bash-completion/completions/SSHFleet"
assert_grep "首次安装回滚：记录标了已回滚" "$REC" "^ROLLED_BACK=1$"

run_setup "$SC" $'y\n' --rollback "$REC"
assert_eq "重复回滚：退出 0" "0" "$RUN_RC"
assert_contains "重复回滚：提示已经回滚过" "$RUN_OUT" "已经回滚过"

# ── 场景 2：升级合并、判据、文档与回滚 ──────────────────────

echo "== 场景 2：升级合并 =="

new_scene up
SCWORK="$SC/node"
build_upgrade_scene "$SC"
cp "$SCWORK/config/SSHFleet.conf" "$SC/old-conf.snapshot"
cp "$SCWORK/config/keywords_error.conf" "$SC/old-kw.snapshot"
cp "$SCWORK/.sshfleet-baseline.conf" "$SC/old-baseline.snapshot"
cp "$SCWORK/docs/1-使用手册.md" "$SC/old-doc.snapshot"

run_setup "$SC" $'y\ny\ny\n' "$SCWORK"
assert_eq "升级：退出 0" "0" "$RUN_RC"
W="$SC/node"
assert_contains "合并：个人端口保留" "$RUN_OUT" "account.port = 2222"
assert_grep "合并：配置里端口是 2222" "$W/config/SSHFleet.conf" "^port + = 2222|^port += 2222"
assert_grep "合并：配置里用户名是 admin" "$W/config/SSHFleet.conf" 'user += "admin"'
assert_grep "合并：新必填键 transfer_retry 补上" "$W/config/SSHFleet.conf" "^transfer_retry += 1"
assert_contains "合并：新键进新增清单" "$RUN_OUT" "execution.transfer_retry = 1"
if grep -q "max_mb" "$W/config/SSHFleet.conf"; then fail "合并：旧键 max_mb 被剔除" "仍在"; else pass "合并：旧键 max_mb 被剔除"; fi
assert_contains "合并：旧键进删除清单" "$RUN_OUT" "script.max_mb = 10"
assert_grep "合并：自加行 MY_VAR 还在" "$W/config/SSHFleet.conf" '^MY_VAR = "x"'
assert_contains "合并：自加行进清单" "$RUN_OUT" "env.MY_VAR = \"x\""
if grep -qE '^TERM += ' "$W/config/SSHFleet.conf"; then fail "合并：删掉的出厂行 TERM 不补回" "又出现了"; else pass "合并：删掉的出厂行 TERM 不补回"; fi
assert_contains "合并：删过的键进「按你的删除保留」" "$RUN_OUT" "env.TERM"
assert_grep "合并：改过且默认也变的键保留旧值" "$W/config/SSHFleet.conf" "^timeout_transfer += 250"
assert_contains "合并：默认也变了的清单写出两个值" "$RUN_OUT" "execution.timeout_transfer：你的值 250，新默认 300"
assert_contains "合并：改过的键进「保留你的值」" "$RUN_OUT" "保留你的值"
assert_contains "合并：疑似改名小节出现" "$RUN_OUT" "疑似改名"
assert_contains "合并：疑似改名并排列出旧键与新键" "$RUN_OUT" "旧键 script.max_mb = 10"
assert_grep "合并：不带引号的 .py 匹配模板、输出用模板写法" "$W/config/SSHFleet.conf" '^"\.py" = "python3.12"'
assert_not_contains "合并：没动过的键不列进「保留你的值」" "$RUN_OUT" "credential.encrypt"
assert_not_contains "合并：疑似改名清单里没有别的键" "$RUN_OUT" "旧键 execution.timeout_transfer"

assert_contains "判据：有更新提示含增删行数与备份路径" "$RUN_OUT" "keywords_error.conf 有更新（新增 0 行 / 删除 1 行），旧文件已备份在 $W/backup/"
assert_contains "判据：缺失的旧判据提示原本没有" "$RUN_OUT" "keywords_passwd.conf 原本没有，已拷入新版"
assert_same "判据：keywords_error 已换新版" "$W/config/keywords_error.conf" "$PKG/config/keywords_error.conf"
assert_file "判据：keywords_passwd 已拷入" "$W/config/keywords_passwd.conf"
assert_not_contains "判据：没改的 keywords_dangerous 不提示" "$RUN_OUT" "keywords_dangerous.conf 有更新"

assert_contains "文档：已更新汇总" "$RUN_OUT" "文档：已更新"
assert_same "文档：手册换成新版" "$W/docs/1-使用手册.md" "$PKG/docs/1-使用手册.md"
assert_same "文档：README 换成新版" "$W/README.md" "$PKG/README.md"
assert_file "文档：包外用户文件原地不动" "$W/docs/我的笔记.md"
BK=$(ls -d "$W"/backup/*/ | head -1)
BK="${BK%/}"
assert_file "备份：旧程序在备份里" "$BK/bin/SSHFleet"
assert_same "备份：旧配置在备份里" "$BK/config/SSHFleet.conf" "$SC/old-conf.snapshot"
assert_same "备份：旧判据在备份里" "$BK/config/keywords_error.conf" "$SC/old-kw.snapshot"
assert_same "备份：旧文档在备份里" "$BK/docs/1-使用手册.md" "$SC/old-doc.snapshot"
assert_file "备份：旧补全在备份里" "$BK/completion/global-SSHFleet"
assert_same "备份：旧基线在备份里" "$BK/baseline-before.conf" "$SC/old-baseline.snapshot"
assert_file "备份：包里的新模板留底" "$BK/new-config/SSHFleet.conf"
assert_eq "history：旧工具日志原样" "old history line" "$(cat "$W/history/SSHFleetTools.log")"
assert_eq "history：latest_history 原样" "old latest" "$(cat "$W/latest_history")"
assert_eq "history：没有多出文件" "SSHFleetTools.log" "$(ls "$W/history")"
assert_eq "升级：自检通过写进记录" "passed" "$(grep '^SELFCHECK=' "$(latest_record "$SC")" | head -1 | cut -d= -f2)"
assert_same "升级：程序换成包里那份" "$SC/root/bin/SSHFleet" "$PKG/SSHFleet"
assert_same "升级：补全换成新版" "$SC/root/usr/share/bash-completion/completions/SSHFleet" "$EXPECTED_COMP"

REC=$(latest_record "$SC")
run_setup "$SC" $'y\n' --rollback "$REC"
assert_eq "升级回滚：退出 0" "0" "$RUN_RC"
assert_same "升级回滚：配置回到旧内容" "$W/config/SSHFleet.conf" "$SC/old-conf.snapshot"
assert_same "升级回滚：判据回到旧内容" "$W/config/keywords_error.conf" "$SC/old-kw.snapshot"
assert_no_file "升级回滚：新拷入的 keywords_passwd 被删" "$W/config/keywords_passwd.conf"
assert_eq "升级回滚：旧手册回来" "old-doc" "$(cat "$W/docs/1-使用手册.md")"
assert_eq "升级回滚：README 回来" "old-readme" "$(cat "$W/README.md")"
assert_file "升级回滚：用户自己的文件还在" "$W/docs/我的笔记.md"
assert_eq "升级回滚：旧程序回来" "old program" "$(head -1 "$SC/root/bin/SSHFleet")"
assert_eq "升级回滚：旧补全回来" "old completion" "$(cat "$SC/root/usr/share/bash-completion/completions/SSHFleet")"
assert_same "升级回滚：基线回到旧内容" "$W/.sshfleet-baseline.conf" "$SC/old-baseline.snapshot"
assert_eq "升级回滚：history 未被碰" "old history line" "$(cat "$W/history/SSHFleetTools.log")"
assert_eq "升级回滚：latest_history 未被碰" "old latest" "$(cat "$W/latest_history")"

# ── 场景 3：没有基线时两边合并 ─────────────────────────────

echo "== 场景 3：无基线合并 =="

new_scene nobase
mkdir -p "$SCWORK/config"
cp "$PKG/config/SSHFleet.conf" "$SCWORK/config/SSHFleet.conf"
sed -i 's/^port       = 22/port       = 2222/' "$SCWORK/config/SSHFleet.conf"
run_setup "$SC" $'1\nn\nn\n' "$SCWORK"
assert_eq "无基线：退出 0" "0" "$RUN_RC"
assert_grep "无基线：两边都有的键保留旧值" "$SCWORK/config/SSHFleet.conf" "^port += 2222"
assert_same "无基线：成功后仍写基线" "$SCWORK/.sshfleet-baseline.conf" "$PKG/config/SSHFleet.conf"

# ── 场景 4：文档答否一行不动 ────────────────────────────────

echo "== 场景 4：文档不更新 =="

new_scene docsno
mkdir -p "$SCWORK/config" "$SCWORK/docs" "$SC/root/usr/share/bash-completion/completions"
cp "$PKG/config/"*.conf "$SCWORK/config/"
cp "$PKG/config/SSHFleet.conf" "$SCWORK/.sshfleet-baseline.conf"
echo "old manual" > "$SCWORK/docs/1-使用手册.md"
echo "old readme" > "$SCWORK/README.md"
echo "old changelog" > "$SCWORK/CHANGELOG.md"
echo "mine" > "$SCWORK/docs/我的笔记.md"
cp "$EXPECTED_COMP" "$SC/root/usr/share/bash-completion/completions/SSHFleet"
run_setup "$SC" $'1\nn\n' "$SCWORK"
assert_eq "文档答否：退出 0" "0" "$RUN_RC"
assert_contains "补全已一致：不问" "$RUN_OUT" "命令补全已是最新，无需处理"
assert_eq "文档答否：手册没动" "old manual" "$(cat "$SCWORK/docs/1-使用手册.md")"
assert_eq "文档答否：README 没动" "old readme" "$(cat "$SCWORK/README.md")"
assert_eq "文档答否：CHANGELOG 没动" "old changelog" "$(cat "$SCWORK/CHANGELOG.md")"
assert_eq "文档答否：备份里没有旧文档" "0" "$(ls "$SCWORK"/backup/*/docs 2>/dev/null | wc -l | tr -d ' ')"
if ls "$SCWORK"/backup/*/README.md >/dev/null 2>&1; then fail "文档答否：备份里没有 README" "有"; else pass "文档答否：备份里没有 README"; fi

# ── 场景 5：只有一处旧补全时只更新那处 ─────────────────────

echo "== 场景 5：补全只更新已存在的那处 =="

new_scene comport
mkdir -p "$SCWORK/config" "$SCWORK/docs" "$SC/root/usr/share/bash-completion/completions"
cp "$PKG/config/"*.conf "$SCWORK/config/"
cp "$PKG/config/SSHFleet.conf" "$SCWORK/.sshfleet-baseline.conf"
echo "old completion" > "$SC/root/usr/share/bash-completion/completions/SSHFleet"
run_setup "$SC" $'1\nn\ny\n' "$SCWORK"
assert_eq "补全更新：退出 0" "0" "$RUN_RC"
assert_contains "补全更新：只列出旧版那处" "$RUN_OUT" "检测到旧版的命令补全"
assert_same "补全更新：全局那处换新版" "$SC/root/usr/share/bash-completion/completions/SSHFleet" "$EXPECTED_COMP"
assert_no_file "补全更新：没顺手装缺失的当前账号那处" "$SC/home/.local/share/bash-completion/completions/SSHFleet"

# ── 场景 6：程序装到当前账号目录、全局 profile、自填目录 ────

echo "== 场景 6：程序路径与 ~/.bashrc / profile.d =="

new_scene userpath
rm -f "$SC/root/usr/share/bash-completion/bash_completion"
run_setup "$SC" $'y\ny\n2\nn\ny\n2\n' "$SCWORK"
assert_eq "装到 ~/.local/bin：退出 0" "0" "$RUN_RC"
assert_file "装到 ~/.local/bin：程序就位" "$SC/home/.local/bin/SSHFleet"
assert_file "装到当前账号：补全就位" "$SC/home/.local/share/bash-completion/completions/SSHFleet"
RCREC=$(latest_record "$SC")
assert_grep "~/.bashrc 是本次新建" "$RCREC" "^RC_FILE_CREATED=yes$"
assert_contains "~/.bashrc 有 PATH 标记" "$(cat "$SC/home/.bashrc")" "# SSHFleet：把 ~/.local/bin 放进 PATH"
assert_contains "~/.bashrc 有补全加载标记" "$(cat "$SC/home/.bashrc")" "# SSHFleet：加载命令补全"
assert_contains "汇总提示怎么让 ~/.bashrc 生效" "$RUN_OUT" "source ~/.bashrc"
run_setup "$SC" $'y\n' --rollback "$RCREC"
assert_eq "回滚 ~/.bashrc 场景：退出 0" "0" "$RUN_RC"
assert_no_file "回滚：新建的 ~/.bashrc 删掉" "$SC/home/.bashrc"
assert_no_file "回滚：~/.local 下的程序删掉" "$SC/home/.local/bin/SSHFleet"
assert_no_file "回滚：工作目录删掉" "$SCWORK"

new_scene profile
rm -f "$SC/root/usr/share/bash-completion/bash_completion"
run_setup "$SC" $'y\ny\n1\nn\ny\n1\n' "$SCWORK"
assert_eq "装到 /bin 且无自动加载：退出 0" "0" "$RUN_RC"
assert_file "profile.d 加载文件已建" "$SC/root/etc/profile.d/sshfleet-completion.sh"
assert_eq "profile.d 内容正确" ". /usr/share/bash-completion/completions/SSHFleet" "$(cat "$SC/root/etc/profile.d/sshfleet-completion.sh")"
PREC=$(latest_record "$SC")
run_setup "$SC" $'y\n' --rollback "$PREC"
assert_eq "回滚 profile.d 场景：退出 0" "0" "$RUN_RC"
assert_no_file "回滚：本次新建的 profile.d 文件删掉" "$SC/root/etc/profile.d/sshfleet-completion.sh"

new_scene custom
mkdir -p "$SCWORK/config" "$SC/custom-bin"
cp "$PKG/config/"*.conf "$SCWORK/config/"
cp "$PKG/config/SSHFleet.conf" "$SCWORK/.sshfleet-baseline.conf"
printf 'custom old program\n' > "$SC/custom-bin/SSHFleet"
chmod 755 "$SC/custom-bin/SSHFleet"
ANS_CUSTOM=$'3\nrelative/dir\n'"$SC"$'/no-such-dir\n'"$SC"$'/custom-bin\nn\nn\n'
run_setup "$SC" "$ANS_CUSTOM" "$SCWORK"
assert_eq "自填目录：退出 0" "0" "$RUN_RC"
assert_contains "自填目录：相对路径被提示" "$RUN_OUT" "不是绝对路径"
assert_contains "自填目录：不存在目录被提示" "$RUN_OUT" "不存在或不是目录"
assert_contains "自填目录：提示旧程序已备份" "$RUN_OUT" "旧程序已备份到"
assert_same "自填目录：新程序就位" "$SC/custom-bin/SSHFleet" "$PKG/SSHFleet"
CREC=$(latest_record "$SC")
CBK=$(ls -d "$SCWORK"/backup/*/ | head -1)
assert_eq "自填目录：旧程序进备份" "custom old program" "$(head -1 "${CBK}bin/SSHFleet")"
run_setup "$SC" $'y\n' --rollback "$CREC"
assert_eq "回滚自填目录：退出 0" "0" "$RUN_RC"
assert_eq "回滚自填目录：旧程序内容回来" "custom old program" "$(head -1 "$SC/custom-bin/SSHFleet")"

# ── 场景 6b：多处旧程序与移走别处的旧程序 ──────────────────

echo "== 场景 6b：多处旧程序 =="

new_scene multiold
mkdir -p "$SCWORK/config" "$SC/home/.local/bin"
cp "$PKG/config/"*.conf "$SCWORK/config/"
cp "$PKG/config/SSHFleet.conf" "$SCWORK/.sshfleet-baseline.conf"
printf 'sys old\n' > "$SC/root/bin/SSHFleet"
chmod 755 "$SC/root/bin/SSHFleet"
printf 'user old\n' > "$SC/home/.local/bin/SSHFleet"
chmod 755 "$SC/home/.local/bin/SSHFleet"
run_setup "$SC" $'1\ny\nn\nn\n' "$SCWORK"
assert_eq "多处旧程序：退出 0" "0" "$RUN_RC"
assert_contains "多处旧程序：列成编号菜单" "$RUN_OUT" "都不沿用，另选位置"
assert_contains "多处旧程序：询问别处的要不要移进备份" "$RUN_OUT" "以下位置还有旧版程序"
assert_same "多处旧程序：选中的位置换新版" "$SC/root/bin/SSHFleet" "$PKG/SSHFleet"
assert_no_file "多处旧程序：别处的旧程序已移走" "$SC/home/.local/bin/SSHFleet"
MBK=$(ls -d "$SCWORK"/backup/*/ | head -1)
MBK="${MBK%/}"
assert_eq "多处旧程序：别处的旧程序在备份 bin/other 里" "user old" "$(head -1 "$MBK/bin/other/old-1-SSHFleet")"
MREC=$(latest_record "$SC")
run_setup "$SC" $'y\n' --rollback "$MREC"
assert_eq "多处旧程序回滚：退出 0" "0" "$RUN_RC"
assert_eq "多处旧程序回滚：选中的位置恢复旧程序" "sys old" "$(head -1 "$SC/root/bin/SSHFleet")"
assert_eq "多处旧程序回滚：别处的旧程序放回原位" "user old" "$(head -1 "$SC/home/.local/bin/SSHFleet")"

# ── 场景 7：配置解析失败不动任何文件 ───────────────────────

echo "== 场景 7：配置解析失败 =="

new_scene badtoml
mkdir -p "$SCWORK/config"
{ echo "这行既不是节也不是键值对"; cat "$PKG/config/SSHFleet.conf"; } > "$SCWORK/config/SSHFleet.conf"
cp "$SCWORK/config/SSHFleet.conf" "$SC/bad.snapshot"
run_setup "$SC" $'1\nn\nn\n' "$SCWORK"
assert_eq "解析失败：退出非零" "1" "$RUN_RC"
assert_contains "解析失败：说明配置解析失败" "$RUN_OUT" "配置解析失败"
assert_contains "解析失败：说明未做任何改动" "$RUN_OUT" "未做任何改动"
assert_same "解析失败：配置原样" "$SCWORK/config/SSHFleet.conf" "$SC/bad.snapshot"
assert_no_file "解析失败：程序没被动" "$SC/root/bin/SSHFleet"
assert_no_file "解析失败：没建备份目录" "$SCWORK/backup"
assert_eq "解析失败：没写记录文件" "" "$(latest_record "$SC")"

# ── 场景 8：自检失败自动回滚 ────────────────────────────────

echo "== 场景 8：自检失败自动回滚 =="

new_scene selfcheck
mkdir -p "$SCWORK/config"
cp "$PKG/config/"*.conf "$SCWORK/config/"
sed -i 's/^port       = 22/port       = 99999/' "$SCWORK/config/SSHFleet.conf"
cp "$PKG/config/SSHFleet.conf" "$SCWORK/.sshfleet-baseline.conf"
cp "$SCWORK/config/SSHFleet.conf" "$SC/badvalue.snapshot"
printf 'old program\n' > "$SC/root/bin/SSHFleet"
chmod 755 "$SC/root/bin/SSHFleet"
run_setup "$SC" $'y\nn\nn\n' "$SCWORK"
if [ "$RUN_RC" -ne 0 ]; then pass "自检失败：退出非零"; else fail "自检失败：退出非零" "rc=0"; fi
assert_contains "自检失败：打印新程序拒绝的输出" "$RUN_OUT" "自检没有通过"
assert_contains "自检失败：说明已自动回滚" "$RUN_OUT" "已自动回滚到本次操作之前"
assert_same "自检失败：配置回到旧内容" "$SCWORK/config/SSHFleet.conf" "$SC/badvalue.snapshot"
assert_eq "自检失败：旧程序回来" "old program" "$(head -1 "$SC/root/bin/SSHFleet")"
assert_same "自检失败：基线回到旧内容" "$SCWORK/.sshfleet-baseline.conf" "$PKG/config/SSHFleet.conf"
SREC=$(latest_record "$SC")
assert_grep "自检失败：记录标出自检失败" "$SREC" "^SELFCHECK=failed$"
assert_grep "自检失败：记录标出已回滚" "$SREC" "^ROLLED_BACK=1$"
assert_grep "自检失败：程序一步标 done" "$SREC" "^RB_BIN=done$"
assert_no_file "自检失败：工作目录里没留下自检产生的 history" "$SCWORK/history"

# ── 场景 9：回滚幂等（已完成的步骤跳过） ────────────────────

echo "== 场景 9：回滚幂等 =="

new_scene partial
build_upgrade_scene "$SC"
cp "$SCWORK/config/SSHFleet.conf" "$SC/old-conf.snapshot"
run_setup "$SC" $'y\nn\ny\n' "$SCWORK"
assert_eq "幂等准备：升级退出 0" "0" "$RUN_RC"
PREC=$(latest_record "$SC")
PBK=$(ls -d "$SCWORK"/backup/*/ | head -1)
PBK="${PBK%/}"
# 假装「程序一步上次已经做完」：手工把旧程序放回并把那一步标 done
cp "$PBK/bin/SSHFleet" "$SC/root/bin/SSHFleet"
sed -i 's/^RB_BIN=todo$/RB_BIN=done/' "$PREC"
run_setup "$SC" $'y\n' --rollback "$PREC"
assert_eq "幂等回滚：退出 0" "0" "$RUN_RC"
assert_eq "幂等回滚：已标 done 的程序没被重复动" "old program" "$(head -1 "$SC/root/bin/SSHFleet")"
assert_same "幂等回滚：其余项照常恢复" "$SCWORK/config/SSHFleet.conf" "$SC/old-conf.snapshot"
assert_grep "幂等回滚：记录仍写着程序一步 done" "$PREC" "^RB_BIN=done$"
assert_grep "幂等回滚：其余项也都 done" "$PREC" "^RB_CONFIG=done$"

# ── 场景 10：拒绝与重问 ─────────────────────────────────────

echo "== 场景 10：拒绝与重问 =="

new_scene refuse
run_setup "$SC" "" "$PKG"
if [ "$RUN_RC" -ne 0 ]; then pass "目标等于包目录：退出非零"; else fail "目标等于包目录：退出非零" "rc=0"; fi
assert_contains "目标等于包目录：说明原因" "$RUN_OUT" "目标目录是安装包解压出来的目录本身"
assert_eq "目标等于包目录：没写记录文件" "" "$(latest_record "$SC")"
assert_file "目标等于包目录：包里的脚本还在原处" "$PKG/setup-自动化安装脚本.sh"

new_scene refuse2
run_setup "$SC" "" "relative/dir"
if [ "$RUN_RC" -ne 0 ]; then pass "相对路径参数：退出非零"; else fail "相对路径参数：退出非零" "rc=0"; fi
assert_contains "相对路径参数：提示不是绝对路径" "$RUN_OUT" "不是绝对路径"

new_scene refuse3
echo "i am a file" > "$SC/afile"
run_setup "$SC" "" "$SC/afile"
if [ "$RUN_RC" -ne 0 ]; then pass "参数指向非目录：退出非零"; else fail "参数指向非目录：退出非零" "rc=0"; fi
assert_contains "参数指向非目录：提示不是目录" "$RUN_OUT" "不是目录"

new_scene reprompt
echo "i am a file" > "$SC/afile"
run_setup "$SC" $'relpath\n\n'"$SC"$'/afile\n'"$SC"$'/newdir\nn\n'"$SC"$'\nn\n'
assert_eq "交互重问：取消后退出 0" "0" "$RUN_RC"
assert_contains "交互重问：相对路径被拒" "$RUN_OUT" "不是绝对路径"
assert_contains "交互重问：空路径被拒" "$RUN_OUT" "路径不能为空"
assert_contains "交互重问：文件当目录被拒" "$RUN_OUT" "不是目录"
assert_contains "交互重问：不存在路径先问确认" "$RUN_OUT" "是要把它新建为 SSHFleet 的工作目录吗"
assert_contains "交互重问：取消后未做改动" "$RUN_OUT" "已取消，未做任何改动"
assert_no_file "交互重问：答 n 的路径没被建" "$SC/newdir"
assert_no_file "交互重问：现有目录里也没写东西" "$SC/config"
assert_eq "交互重问：没写记录文件" "" "$(latest_record "$SC")"

new_scene rbargs
run_setup "$SC" "" --rollback
if [ "$RUN_RC" -ne 0 ]; then pass "--rollback 缺参：退出非零"; else fail "--rollback 缺参：退出非零" "rc=0"; fi
assert_contains "--rollback 缺参：打用法" "$RUN_OUT" "用法："
run_setup "$SC" "" --rollback a b
if [ "$RUN_RC" -ne 0 ]; then pass "--rollback 多参：退出非零"; else fail "--rollback 多参：退出非零" "rc=0"; fi
run_setup "$SC" "" --rollback "$SC/no-such.txt"
if [ "$RUN_RC" -ne 0 ]; then pass "回滚记录不存在：退出非零"; else fail "回滚记录不存在：退出非零" "rc=0"; fi
assert_contains "回滚记录不存在：提示找不到" "$RUN_OUT" "找不到记录文件"
run_setup "$SC" "" --frobnicate
if [ "$RUN_RC" -ne 0 ]; then pass "未知参数：退出非零"; else fail "未知参数：退出非零" "rc=0"; fi
assert_contains "未知参数：打用法" "$RUN_OUT" "用法："

# ── 场景 11：不可写目录（非 root 才算验过） ─────────────────

echo "== 场景 11：不可写目录（非 root） =="

NR_RUNNER=""
if [ "$(id -u)" -eq 0 ]; then
    if id sshfleet >/dev/null 2>&1 && command -v runuser >/dev/null 2>&1; then
        NR_RUNNER="runuser"
    fi
else
    NR_RUNNER="self"
fi

if [ -z "$NR_RUNNER" ]; then
    skip "不可写目录（非 root）：未验证（root）——宿主没有可用的非 root 账号"
    skip "不可写程序目录（非 root）：未验证（root）——宿主没有可用的非 root 账号"
    skip "不可写补全落点（非 root）：未验证（root）——宿主没有可用的非 root 账号"
else
    # /mnt/c 上 chmod 不生效，权限夹具要放 ext4 的 /tmp（用完由 trap 清掉）
    OCT="$(date +%Y%m%d%H%M%S)"
    NRBASE=$(mktemp -d "/tmp/sshfleet-setup-nr$OCT.XXXXXX")
    chmod 755 "$NRBASE"

    nr_scene() { # <名字>
        SC="$NRBASE/$1"
        mkdir -p "$SC/home" "$SC/run" "$SC/root/bin"
        chmod 777 "$SC" "$SC/home" "$SC/run"
        SCWORK="$SC/node"
    }

    nr_scene a
    mkdir -p "$SCWORK"
    chmod 555 "$SCWORK"
    run_setup_nr "$SC" "" "$SCWORK"
    if [ "$RUN_RC" -ne 0 ]; then pass "工作目录不可写：退出非零"; else fail "工作目录不可写：退出非零" "rc=0"; fi
    assert_contains "工作目录不可写：提示没有写权限与 sudo" "$RUN_OUT" "没有写权限：请用 sudo 重跑本脚本"
    assert_eq "工作目录不可写：目录里没写任何东西" "" "$(ls -A "$SCWORK" 2>/dev/null || true)"

    nr_scene b
    mkdir -p "$SC/root/bin" "$SC/root/usr/share/bash-completion"
    touch "$SC/root/usr/share/bash-completion/bash_completion"
    chmod 555 "$SC/root/bin" "$SC/root"
    mkdir -p "$SC/home"
    chmod 777 "$SC/home" "$SC/run"
    run_setup_nr "$SC" $'y\ny\n1\nn\nn\n' "$SCWORK"
    if [ "$RUN_RC" -ne 0 ]; then pass "程序目录不可写：退出非零"; else fail "程序目录不可写：退出非零" "rc=0"; fi
    assert_contains "程序目录不可写：提示没有写权限" "$RUN_OUT" "没有写权限：请用 sudo 重跑本脚本"
    assert_no_file "程序目录不可写：工作目录没被建" "$SCWORK"

    nr_scene c
    mkdir -p "$SC/root/usr/share/bash-completion/completions" "$SC/root/bin" "$SC/root/etc"
    touch "$SC/root/usr/share/bash-completion/bash_completion"
    chmod 777 "$SC/root/bin" "$SC/run"
    chmod 555 "$SC/root/usr/share/bash-completion/completions"
    run_setup_nr "$SC" $'y\ny\n1\nn\ny\n1\n' "$SCWORK"
    if [ "$RUN_RC" -ne 0 ]; then pass "补全落点不可写：退出非零"; else fail "补全落点不可写：退出非零" "rc=0"; fi
    assert_contains "补全落点不可写：提示没有写权限" "$RUN_OUT" "没有写权限：请用 sudo 重跑本脚本"
    assert_no_file "补全落点不可写：工作目录没被建" "$SCWORK"
fi

# ── 收尾 ────────────────────────────────────────────────────

echo ""
echo "════════ 结果 ════════"
echo "通过 $PASS 条，失败 $FAIL 条，跳过 $SKIP 条"
if [ "$FAIL" -gt 0 ]; then
    echo "失败项："
    for n in "${FAILED_NAMES[@]}"; do echo "  - $n"; done
    exit 1
fi
if [ "$SKIP" -gt 0 ]; then
    echo "未验证项："
    for n in "${UNVERIFIED[@]}"; do echo "  - $n"; done
fi
exit 0