#!/usr/bin/env bash
# 装 SSHFleet：全新安装与节点升级共用这一个脚本。
# 解压后：./setup-自动化安装脚本.sh [工作目录]      不给工作目录就停下来问
# 回滚：  ./setup-自动化安装脚本.sh --rollback <记录文件>
#
# 发布包里这份脚本由 tools/release/release.py 按选项表填好占位符再放进包。

if [ -z "${BASH_VERSION:-}" ]; then
    printf '%s\n' "请用 bash 执行：bash setup-自动化安装脚本.sh" >&2
    exit 1
fi

set -u

APP="SSHFleet"
PKG_DIR=$(cd -- "$(dirname -- "$0")" && pwd -P)
SCRIPT_PATH="$PKG_DIR/$(basename -- "$0")"
HOME_DIR="${HOME:?HOME 没有设置}"

# 系统落点；测试时用 SSHFLEET_SETUP_SYSROOT 整体挪进临时根
SYSROOT="${SSHFLEET_SETUP_SYSROOT:-}"
SYS_BIN="$SYSROOT/bin"
SYS_COMPLETIONS="$SYSROOT/usr/share/bash-completion/completions"
SYS_BASH_COMPLETION="$SYSROOT/usr/share/bash-completion/bash_completion"
SYS_PROFILE_D="$SYSROOT/etc/profile.d"
PROFILE_FILE="$SYS_PROFILE_D/sshfleet-completion.sh"

PATH_MARKER='# SSHFleet：把 ~/.local/bin 放进 PATH'
PATH_LINE='export PATH="$HOME/.local/bin:$PATH"'
COMP_MARKER='# SSHFleet：加载命令补全'
COMP_LINE='. "$HOME/.local/share/bash-completion/completions/SSHFleet"'

KEYWORDS="keywords_dangerous.conf keywords_error.conf keywords_passwd.conf"
CONFIG_FILES="SSHFleet.conf keywords_dangerous.conf keywords_error.conf keywords_passwd.conf"

WORK_TMP=""
cleanup() {
    if [ -n "$WORK_TMP" ] && [ -d "$WORK_TMP" ]; then
        rm -rf -- "$WORK_TMP"
    fi
}
trap cleanup EXIT

IN_ROLLBACK=0
RECORD_FILE=""
CREATED_DIRS=()

say() { printf '%s\n' "$*"; }
die() { printf '%s\n' "$*" >&2; exit 1; }

usage() {
    say "用法："
    say "  ./setup-自动化安装脚本.sh [工作目录]               全新安装或升级；不给工作目录时会提问"
    say "  ./setup-自动化安装脚本.sh --rollback <记录文件>    按记录回滚一次安装或更新"
}

trim() {
    local s="$1"
    s="${s#"${s%%[![:space:]]*}"}"
    s="${s%"${s##*[![:space:]]}"}"
    printf '%s' "$s"
}

cancel_exit() {
    if [ "$IN_ROLLBACK" = "1" ]; then
        say "已取消回滚，未做任何改动。"
    else
        say "已取消，未做任何改动。"
    fi
    exit 0
}

ask_yn() {
    local prompt="$1" def="$2" ans
    while :; do
        printf '%s ' "$prompt"
        if ! IFS= read -r ans; then
            printf '\n'
            cancel_exit
        fi
        ans=$(trim "$ans")
        case "${ans,,}" in
            "") if [ "$def" = "y" ]; then return 0; else return 1; fi ;;
            y | yes | 是) return 0 ;;
            n | no | 否) return 1 ;;
            *) printf '请输入 y 或 n。\n' ;;
        esac
    done
}

ASK_ANSWER=""
ask_line() {
    local ans
    printf '%s' "$1"
    if ! IFS= read -r ans; then
        printf '\n'
        cancel_exit
    fi
    ASK_ANSWER=$(trim "$ans")
}

nearest_existing_dir() {
    local p="$1"
    while [ "$p" != "/" ] && [ ! -d "$p" ]; do
        p=$(dirname -- "$p")
    done
    printf '%s' "$p"
}

dir_writable_or_ancestor() {
    local d="$1"
    if [ -d "$d" ]; then
        [ -w "$d" ]
        return
    fi
    local a
    a=$(nearest_existing_dir "$d")
    [ -n "$a" ] && [ -w "$a" ]
}

perm_die() {
    die "当前账号（$(id -un)）对 $1 没有写权限：请用 sudo 重跑本脚本，或改选有权限的目录。"
}

# put_file <src> <dst> [mode]：同目录临时文件 + mv，避免覆盖只读旧文件或写一半
put_file() {
    local src="$1" dst="$2" mode="${3:-}" tmp
    tmp="$(dirname -- "$dst")/.$(basename -- "$dst").sshfleet-tmp.$$"
    if [ -n "$mode" ]; then
        if cp -- "$src" "$tmp" && chmod "$mode" -- "$tmp"; then
            :
        else
            rm -f -- "$tmp"
            return 1
        fi
    else
        if ! cp -- "$src" "$tmp"; then
            rm -f -- "$tmp"
            return 1
        fi
    fi
    if ! mv -f -- "$tmp" "$dst"; then
        # 有些挂载盘（如 WSL 的 /mnt/c）偶发不让覆盖式改名，退回原地覆写
        if cp -- "$tmp" "$dst" && { [ -z "$mode" ] || chmod "$mode" -- "$dst"; }; then
            rm -f -- "$tmp"
            return 0
        fi
        rm -f -- "$tmp"
        return 1
    fi
    return 0
}

# 建目录并记下哪些层是本次新建的（回滚时删空的）
ensure_dir() {
    local d="$1" p="$1" missing=() i
    while [ ! -d "$p" ]; do
        missing+=("$p")
        if [ "$p" = "/" ]; then break; fi
        p=$(dirname -- "$p")
    done
    if [ "${#missing[@]}" -eq 0 ]; then return 0; fi
    mkdir -p -- "$d" || return 1
    for ((i = ${#missing[@]} - 1; i >= 0; i--)); do
        CREATED_DIRS+=("${missing[$i]}")
    done
    return 0
}

flush_created_dirs() {
    record_set "CREATED_DIRS_COUNT" "${#CREATED_DIRS[@]}" || return 1
    local i
    for ((i = 0; i < ${#CREATED_DIRS[@]}; i++)); do
        record_set "CREATED_DIR_$((i + 1))" "${CREATED_DIRS[$i]}" || return 1
    done
    return 0
}

record_set() {
    local k="$1" v="$2" tmp="$WORK_TMP/record.tmp"
    [ -d "$WORK_TMP" ] || return 1
    [ -f "$RECORD_FILE" ] || : >> "$RECORD_FILE" 2>/dev/null || return 1
    if ! K="$k" V="$v" awk '
        BEGIN { k = ENVIRON["K"]; v = ENVIRON["V"]; hit = 0 }
        index($0, k "=") == 1 { print k "=" v; hit = 1; next }
        { print }
        END { if (!hit) print k "=" v }
    ' "$RECORD_FILE" > "$tmp"; then
        rm -f -- "$tmp"
        return 1
    fi
    # 原地覆写而不改名：文件很小，且有些挂载盘（如 WSL 的 /mnt/c）偶发不让覆盖式改名
    if ! cat -- "$tmp" > "$RECORD_FILE" 2>/dev/null; then
        rm -f -- "$tmp"
        return 1
    fi
    rm -f -- "$tmp"
    return 0
}

# 新版的命令补全，由 release.py 按选项表填占位符；安装时原样写到补全文件
emit_completion() {
    cat <<'SSHFLEET_COMPLETION_EOF'
# SSHFleet 的命令补全，由安装脚本生成。
# 互斥关系与 internal/gate/run.go 的 argumentRefusal 对应：那边改了，这里一起改。

declare -A _sshfleet_long=(@ALIAS_MAP@)

# 已给的一项与候选是否互斥；同一个选项的两种写法算重复，也返回真
_sshfleet_clash() {
    local g=${_sshfleet_long[$1]:-$1} c=${_sshfleet_long[$2]:-$2}
    [ "$g" = "$c" ] && return 0

    # 五种执行模式互斥
    case " @MODES@ " in
        *" $g "*)
            case " @MODES@ " in *" $c "*) return 0 ;; esac ;;
    esac

    # 三条密钥命令之间互斥，且与批量执行参数互斥
    case " @KEYTOOLS@ " in
        *" $g "*)
            case " @KEYTOOLS@ @BATCH@ " in *" $c "*) return 0 ;; esac ;;
    esac
    case " @KEYTOOLS@ " in
        *" $c "*)
            case " @BATCH@ " in *" $g "*) return 0 ;; esac ;;
    esac

    case "$g" in
        --change-password)
            case "$c" in --answer|--path|--key|--no-shell|--sudo|--no-sudo|--su) return 0 ;; esac ;;
        --no-shell)
            case "$c" in --script|--upload|--download|--change-password) return 0 ;; esac ;;
        --script)
            case "$c" in --path|--no-shell|--answer) return 0 ;; esac ;;
        --upload|--download)
            case "$c" in --no-shell|--answer) return 0 ;; esac ;;
        --answer)
            case "$c" in --upload|--download|--no-shell|--change-password) return 0 ;; esac ;;
        --command)
            case "$c" in --path) return 0 ;; esac ;;
        --path)
            case "$c" in --command|--script|--change-password) return 0 ;; esac ;;
        --key)
            [ "$c" = --change-password ] && return 0 ;;
        --sudo)
            case "$c" in --no-sudo|--change-password) return 0 ;; esac ;;
        --no-sudo)
            case "$c" in --sudo|--change-password) return 0 ;; esac ;;
        --su)
            [ "$c" = --change-password ] && return 0 ;;
    esac
    return 1
}

_sshfleet() {
    local prev=${COMP_WORDS[COMP_CWORD-1]}
    local cur=${COMP_WORDS[COMP_CWORD]}

    # 第一个参数位置还什么都没敲：不出候选
    if [ "$COMP_CWORD" -eq 1 ] && [ -z "$cur" ]; then
        COMPREPLY=()
        return 0
    fi

    case "$prev" in
        # 要本机文件的位置：自己列文件，不靠回落。
        # -a 两种写法都收：一条写「内容,触发词,触发词」，多条写进 CSV 再指向它。
        -s|--script|-u|--upload|-f|--csv-file|--convert-secret|-a|--answer)
            compopt -o filenames
            mapfile -t COMPREPLY < <(compgen -f -- "$cur")
            return 0 ;;
        # 自由填写的位置（命令、远端路径、秒数、节点号、备注）：一条都不出
        -c|--command|-d|--download|-p|--path|-r|--remark|-t|--timeout|-T|--connect-timeout|-n|--number)
            COMPREPLY=()
            return 0 ;;
    esac

    # 选项位：剔掉已给过的和跟它互斥的
    local given="" o w out="" bad
    for w in "${COMP_WORDS[@]:1:COMP_CWORD-1}"; do
        case "$w" in -*) given="$given $w" ;; esac
    done
    for o in @OPTIONS@; do
        bad=0
        for w in $given; do
            _sshfleet_clash "$w" "$o" && { bad=1; break; }
        done
        [ "$bad" -eq 0 ] && out="$out $o"
    done
    COMPREPLY=($(compgen -W "$out" -- "$cur"))
}
complete -F _sshfleet SSHFleet
SSHFLEET_COMPLETION_EOF
}

check_materials() {
    local m missing=()
    for m in "$APP" "config/SSHFleet.conf" "config/keywords_dangerous.conf" \
        "config/keywords_error.conf" "config/keywords_passwd.conf" "README.md" "CHANGELOG.md"; do
        [ -f "$PKG_DIR/$m" ] || missing+=("$m")
    done
    [ -d "$PKG_DIR/docs" ] || missing+=("docs/")
    if [ "${#missing[@]}" -gt 0 ]; then
        printf '安装包不完整，缺少：\n' >&2
        for m in "${missing[@]}"; do printf '  - %s\n' "$m" >&2; done
        exit 1
    fi
}

# ── 记录文件 ────────────────────────────────────────────────

declare -A R=()
load_record() {
    local file="$1" line k v
    R=()
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in '' | '#'*) continue ;; esac
        case "$line" in *=*) ;; *) continue ;; esac
        k=${line%%=*}
        v=${line#*=}
        R["$k"]="$v"
    done < "$file"
}

# ── 回滚动作 ────────────────────────────────────────────────

rb_one_restore() { # <目标绝对路径> <备份绝对路径或空>
    local tgt="$1" bak="$2"
    if [ -n "$bak" ]; then
        if [ ! -f "$bak" ]; then
            say "回滚失败：找不到备份文件 $bak"
            return 1
        fi
        mkdir -p -- "$(dirname -- "$tgt")" || return 1
        put_file "$bak" "$tgt" || return 1
        return 0
    fi
    rm -f -- "$tgt" || return 1
    return 0
}

rb_bin() {
    local dest="${R[BIN_DEST]:-}" backup="${R[BIN_BACKUP]:-}" existed="${R[BIN_EXISTED]:-no}"
    [ -n "$dest" ] || return 0
    if [ -n "$backup" ]; then
        rb_one_restore "$dest" "$backup" || return 1
        chmod 755 -- "$dest" 2>/dev/null || true
        if [ "$(id -u)" -eq 0 ]; then chown root:root -- "$dest" 2>/dev/null || true; fi
        return 0
    fi
    if [ "$existed" = "no" ]; then
        rm -f -- "$dest" || return 1
    fi
    return 0
}

rb_other_old() {
    local count="${R[OTHER_OLD_COUNT]:-0}" i orig bak
    for ((i = 1; i <= count; i++)); do
        orig="${R[OTHER_OLD_${i}_ORIG]:-}"
        bak="${R[OTHER_OLD_${i}_BACKUP]:-}"
        [ -n "$orig" ] || continue
        if [ -f "$bak" ]; then
            mkdir -p -- "$(dirname -- "$orig")" && mv -f -- "$bak" "$orig" || return 1
        elif [ -e "$orig" ]; then
            :
        else
            say "回滚失败：找不到被移走的旧程序备份 $bak"
            return 1
        fi
    done
    return 0
}

rb_list_step() { # <前缀> <字段前缀，如 CFG>
    local prefix="$1" count i name bak
    count="${R[${prefix}_COUNT]:-0}"
    for ((i = 1; i <= count; i++)); do
        name="${R[${prefix}_${i}_NAME]:-}"
        bak="${R[${prefix}_${i}_BACKUP]:-}"
        [ -n "$name" ] || continue
        rb_one_restore "${R[WORKDIR]}/$name" "$bak" || return 1
    done
    return 0
}

rb_docs() { rb_list_step DOC; }

rb_config() { rb_list_step CFG; }

rb_one_completion() { # <global|user>
    local key="${1^^}" state path bak
    state="${R[COMP_${key}_STATE]:-none}"
    path="${R[COMP_${key}_PATH]:-}"
    bak="${R[COMP_${key}_BACKUP]:-}"
    [ -n "$path" ] || return 0
    case "$state" in
        installed)
            rm -f -- "$path" || return 1 ;;
        updated)
            if [ ! -f "$bak" ]; then
                say "回滚失败：找不到旧补全的备份 $bak"
                return 1
            fi
            mkdir -p -- "$(dirname -- "$path")" || return 1
            put_file "$bak" "$path" 644 || return 1 ;;
        *)
            : ;;
    esac
    return 0
}

rb_comp_global() { rb_one_completion global; }
rb_comp_user() { rb_one_completion user; }

rb_profile() {
    local created="${R[PROFILE_CREATED]:-no}" path="${R[PROFILE_PATH]:-}"
    if [ "$created" = "yes" ] && [ -n "$path" ]; then
        rm -f -- "$path" || return 1
    fi
    return 0
}

rb_bashrc() {
    local rc="${R[RC_FILE]:-}" created="${R[RC_FILE_CREATED]:-no}" bak="${R[RC_BACKUP]:-}"
    [ -n "$rc" ] || return 0
    if [ "$created" = "yes" ]; then
        rm -f -- "$rc" || return 1
        return 0
    fi
    if [ -n "$bak" ]; then
        if [ ! -f "$bak" ]; then
            say "回滚失败：找不到 ~/.bashrc 的备份 $bak"
            return 1
        fi
        put_file "$bak" "$rc" || return 1
    fi
    return 0
}

rb_baseline() {
    local written="${R[BASELINE_WRITTEN]:-no}" path="${R[BASELINE_PATH]:-}" before="${R[BASELINE_BEFORE]:-}"
    [ -n "$path" ] || return 0
    [ "$written" = "yes" ] || return 0
    if [ -n "$before" ]; then
        rb_one_restore "$path" "$before" || return 1
    else
        rm -f -- "$path" || return 1
    fi
    return 0
}

rb_created_dirs() {
    local count="${R[CREATED_DIRS_COUNT]:-0}" i d
    for ((i = count; i >= 1; i--)); do
        d="${R[CREATED_DIR_${i}]:-}"
        [ -n "$d" ] || continue
        [ -d "$d" ] && rmdir -- "$d" 2>/dev/null
    done
    return 0
}

RB_STEPS="BIN OTHER_OLD DOCS COMP_GLOBAL COMP_USER PROFILE BASHRC CONFIG BASELINE CREATED_DIRS"

rb_dispatch() {
    case "$1" in
        BIN) rb_bin ;;
        OTHER_OLD) rb_other_old ;;
        DOCS) rb_docs ;;
        COMP_GLOBAL) rb_comp_global ;;
        COMP_USER) rb_comp_user ;;
        PROFILE) rb_profile ;;
        BASHRC) rb_bashrc ;;
        CONFIG) rb_config ;;
        BASELINE) rb_baseline ;;
        CREATED_DIRS) rb_created_dirs ;;
    esac
}

apply_rollback() {
    local step st
    for step in $RB_STEPS; do
        st="${R[RB_${step}]:-todo}"
        if [ "$st" = "done" ]; then continue; fi
        if rb_dispatch "$step"; then
            record_set "RB_${step}" "done" || true
            R["RB_${step}"]="done"
        else
            record_set "ROLLBACK_FAILED" "$step" || true
            say "回滚在「$step」这一步没做成，其余项没有继续。修好权限后可以再执行同一回滚命令，已完成的项会跳过。"
            return 1
        fi
    done
    return 0
}

cmd_rollback() {
    IN_ROLLBACK=1
    RECORD_FILE="$1"
    if [ ! -f "$RECORD_FILE" ]; then
        die "找不到记录文件：$RECORD_FILE"
    fi
    if [ ! -r "$RECORD_FILE" ]; then
        die "读不了记录文件：$RECORD_FILE"
    fi
    load_record "$RECORD_FILE"

    local key missing=""
    for key in ACTION WORKDIR BIN_DEST; do
        if [ -z "${R[$key]:-}" ]; then missing="$missing $key"; fi
    done
    if [ -n "$missing" ]; then
        die "记录文件不完整（$RECORD_FILE）：缺少$missing"
    fi
    case "${R[ACTION]}" in
        install | update) ;;
        *) die "记录文件里的动作认不出：${R[ACTION]}" ;;
    esac
    case "${R[WORKDIR]}" in /*) ;; *) die "记录文件里的工作目录不是绝对路径：${R[WORKDIR]}" ;; esac
    case "${R[BIN_DEST]}" in /*) ;; *) die "记录文件里的程序路径不是绝对路径：${R[BIN_DEST]}" ;; esac
    if [ -n "${R[BACKUP_DIR]:-}" ]; then
        case "${R[BACKUP_DIR]}" in /*) ;; *) die "记录文件里的备份目录不是绝对路径：${R[BACKUP_DIR]}" ;; esac
        if [ ! -d "${R[BACKUP_DIR]}" ]; then
            die "记录文件里的备份目录已经不在了：${R[BACKUP_DIR]}"
        fi
    fi
    if [ "${R[ROLLED_BACK]:-0}" = "1" ]; then
        say "这份记录对应的改动已经回滚过了（$RECORD_FILE），无需重复。"
        exit 0
    fi

    local what="首次安装"
    [ "${R[ACTION]}" = "update" ] && what="更新"
    say "记录文件：$RECORD_FILE"
    say "对应那次${what}（时间 ${R[TIME]:-未知}）：包目录 ${R[PKG_DIR]:-未知}，工作目录 ${R[WORKDIR]}"
    if [ -n "${R[BACKUP_DIR]:-}" ]; then
        say "备份目录：${R[BACKUP_DIR]}"
    else
        say "备份目录：无（那次没有旧文件被改动）"
    fi
    say "回滚会把程序、配置、文档、补全、~/.bashrc 与合并基线恢复到那次操作之前；那次新装的会删掉。"
    if ! ask_yn "确认回滚？[y/N]" n; then
        cancel_exit
    fi

    # 恢复目标的可写检查：不够就不动手
    local d
    for d in "$(dirname -- "${R[BIN_DEST]}")"; do
        if [ -d "$d" ] && [ ! -w "$d" ]; then
            die "当前账号（$(id -un)）对 $d 没有写权限：请用 sudo 重跑本脚本。"
        fi
        if [ ! -d "$d" ] && ! dir_writable_or_ancestor "$d"; then
            die "当前账号（$(id -un)）对 $(nearest_existing_dir "$d") 没有写权限：请用 sudo 重跑本脚本。"
        fi
    done
    if [ -d "${R[WORKDIR]}" ]; then
        if [ ! -w "${R[WORKDIR]}" ]; then
            die "当前账号（$(id -un)）对 ${R[WORKDIR]} 没有写权限：请用 sudo 重跑本脚本。"
        fi
    elif ! dir_writable_or_ancestor "${R[WORKDIR]}"; then
        die "当前账号（$(id -un)）对 $(nearest_existing_dir "${R[WORKDIR]}") 没有写权限：请用 sudo 重跑本脚本。"
    fi
    for key in COMP_GLOBAL_PATH COMP_USER_PATH PROFILE_PATH; do
        d=$(dirname -- "${R[$key]:-/}")
        [ "${R[$key]:-}" = "" ] && continue
        if ! dir_writable_or_ancestor "$d"; then
            die "当前账号（$(id -un)）对 $(nearest_existing_dir "$d") 没有写权限：请用 sudo 重跑本脚本。"
        fi
    done
    if [ -n "${R[RC_FILE]:-}" ] && { [ "${R[RC_FILE_CREATED]:-no}" = "yes" ] || [ -n "${R[RC_BACKUP]:-}" ]; }; then
        if ! dir_writable_or_ancestor "$(dirname -- "${R[RC_FILE]}")"; then
            die "当前账号（$(id -un)）对 $(dirname -- "${R[RC_FILE]}") 没有写权限：请用 sudo 重跑本脚本。"
        fi
    fi

    if ! apply_rollback; then
        exit 1
    fi
    if ! record_set "ROLLED_BACK" "1"; then
        die "已恢复文件，但没写进记录文件（$RECORD_FILE），请手工记一下。"
    fi
    say "已回滚。"
    exit 0
}

# ── 配置合并 ────────────────────────────────────────────────

# 读三份文件（旧配置、基线、新版模板），写合并结果与分类报告
merge_config() { # <old> <base-or-empty> <new> <out> <report>
    local old="$1" base="$2" new="$3" out="$4" report="$5"
    if [ -z "$base" ] || [ ! -f "$base" ]; then base=/dev/null; fi
    if ! OLD_PATH="$old" BASE_PATH="$base" NEW_PATH="$new" REPORT_PATH="$report" awk '
        function trim(s) {
            sub(/^[ \t\r]+/, "", s)
            sub(/[ \t\r]+$/, "", s)
            return s
        }
        function strip_comment(line,    i, c, q, n) {
            q = ""
            n = length(line)
            for (i = 1; i <= n; i++) {
                c = substr(line, i, 1)
                if (q != "") { if (c == q) q = ""; continue }
                if (c == "\"" || c == "\047") { q = c; continue }
                if (c == "#") return substr(line, 1, i - 1)
            }
            return line
        }
        function unquote(v) {
            if (length(v) >= 2) {
                c = substr(v, 1, 1)
                if ((c == "\"" || c == "\047") && substr(v, length(v), 1) == c)
                    return substr(v, 2, length(v) - 2)
            }
            return v
        }
        function parse_section(t,    n) {
            n = length(t)
            if (substr(t, 1, 2) == "[[" && substr(t, n - 1, 2) == "]]") {
                SEC_ARRAY = 1
                return trim(substr(t, 3, n - 4))
            }
            if (substr(t, 1, 1) == "[" && substr(t, n, 1) == "]") {
                SEC_ARRAY = 0
                return trim(substr(t, 2, n - 2))
            }
            return "\001"
        }
        function is_open(sec) { return sec == "env" || sec == "interpreter.script" }
        function klabel(sec, key) {
            if (substr(key, 1, 1) == ".") return sec key
            return sec "." key
        }
        function perr(label, lineno, msg) {
            printf "配置解析失败：%s 第 %d 行：%s\n", label, lineno, msg > "/dev/stderr"
            exit 3
        }
        function replace_value(raw, newval,    stripped, eq, after, lead, rest, trail, comment) {
            stripped = strip_comment(raw)
            eq = index(stripped, "=")
            after = substr(stripped, eq + 1)
            match(after, /^[ \t]*/)
            lead = substr(after, 1, RLENGTH)
            rest = substr(after, RLENGTH + 1)
            match(rest, /[ \t]*$/)
            trail = substr(rest, RSTART)
            comment = substr(raw, length(stripped) + 1)
            return substr(raw, 1, eq) lead newval trail comment
        }
        function report(cat, text) {
            print cat "\t" text > repf
        }
        BEGIN {
            FS = "\n"
            oldf = ENVIRON["OLD_PATH"]
            basef = ENVIRON["BASE_PATH"]
            newf = ENVIRON["NEW_PATH"]
            repf = ENVIRON["REPORT_PATH"]
            ncount = 0
            no_sec_order = 0
            o_sec_order_n = 0
            printf "" > repf
        }
        {
            line = $0
            sub(/\r$/, "", line)
            which = ""
            if (FILENAME == oldf) which = "O"
            else if (FILENAME == basef) which = "B"
            else if (FILENAME == newf) which = "N"
            if (which == "") next

            stripped = strip_comment(line)
            t = trim(stripped)
            if (t == "") {
                if (which == "N") { ncount++; nline[ncount] = line; ntype[ncount] = "other" }
                next
            }
            sname = parse_section(t)
            if (sname != "\001") {
                if (sname == "") {
                    if (which == "N") perr("新版配置模板", FNR, "节名为空")
                    else if (which == "O") perr("旧配置", FNR, "节名为空")
                    else perr("基线", FNR, "节名为空")
                }
                csec = sname
                if (which == "N") {
                    ncount++
                    nline[ncount] = line
                    ntype[ncount] = "section"
                    nsec[ncount] = sname
                    n_hdr[sname] = ncount
                    if (!(sname in n_seen)) { n_seen[sname] = 1 }
                }
                if (which == "O") {
                    if (!(sname in o_sec_seen)) {
                        o_sec_seen[sname] = 1
                        o_sec_order[++o_sec_order_n] = sname
                    }
                }
                next
            }

            eq = index(t, "=")
            if (eq < 2) {
                if (eq == 1) {
                    if (which == "N") perr("新版配置模板", FNR, "键名为空")
                    else if (which == "O") perr("旧配置", FNR, "键名为空")
                    else perr("基线", FNR, "键名为空")
                }
                if (which == "N") perr("新版配置模板", FNR, "既不是节也不是键值对：" t)
                else if (which == "O") perr("旧配置", FNR, "既不是节也不是键值对：" t)
                else perr("基线", FNR, "既不是节也不是键值对：" t)
            }
            if (csec == "") {
                if (which == "N") perr("新版配置模板", FNR, "键写在节之前：" t)
                else if (which == "O") perr("旧配置", FNR, "键写在节之前：" t)
                else perr("基线", FNR, "键写在节之前：" t)
            }
            kraw = trim(substr(t, 1, eq - 1))
            if (kraw == "") {
                if (which == "N") perr("新版配置模板", FNR, "键名为空")
                else if (which == "O") perr("旧配置", FNR, "键名为空")
                else perr("基线", FNR, "键名为空")
            }
            key = unquote(kraw)
            val = trim(substr(t, eq + 1))

            if (which == "O") {
                if ((csec, key) in o_val) perr("旧配置", FNR, "重复键 " key "（[" csec "]）")
                o_val[csec, key] = val
                o_raw[csec, key] = line
                if (!((csec) in o_cnt)) o_cnt[csec] = 0
                o_cnt[csec]++
                o_order[csec, o_cnt[csec]] = key
            } else if (which == "B") {
                if ((csec, key) in b_val) perr("基线", FNR, "重复键 " key "（[" csec "]）")
                b_val[csec, key] = val
            } else if (which == "N") {
                if ((csec, key) in n_has) perr("新版配置模板", FNR, "重复键 " key "（[" csec "]）")
                n_has[csec, key] = 1
                ncount++
                nline[ncount] = line
                ntype[ncount] = "kv"
                nsec[ncount] = csec
                nkey[ncount] = key
                nval[ncount] = val
                n_lastkv[csec] = ncount
            }
        }
        END {
            # 第一遍：新版模板的每个键，定用新版值还是旧值，以及是否整行去掉
            for (i = 1; i <= ncount; i++) {
                if (ntype[i] != "kv") continue
                sec = nsec[i]
                key = nkey[i]
                if ((sec, key) in o_val) {
                    o = o_val[sec, key]
                    nv = nval[i]
                    if (o == nv) {
                        nfinal[i] = nline[i]
                    } else if (((sec, key) in b_val) && o == b_val[sec, key]) {
                        nfinal[i] = nline[i]
                    } else {
                        nfinal[i] = replace_value(nline[i], o)
                        report("KEEP", klabel(sec, key) " = " o)
                        if (((sec, key) in b_val) && nv != b_val[sec, key]) {
                            report("DEF", klabel(sec, key) "：你的值 " o "，新默认 " nv)
                        }
                    }
                } else {
                    if (is_open(sec) && ((sec, key) in b_val)) {
                        nskip[i] = 1
                        report("DELBY", klabel(sec, key))
                    } else {
                        nfinal[i] = nline[i]
                        report("ADD", klabel(sec, key) " = " nval[i])
                    }
                }
            }
            # 每个段里最后一个留下的键行（自加行进位用）
            for (i = 1; i <= ncount; i++) {
                if (ntype[i] == "kv" && !nskip[i]) last_kept[nsec[i]] = i
                if (ntype[i] != "kv") nfinal[i] = nline[i]
            }
            # 第二遍：旧配置有、新版模板没有的键
            for (s = 1; s <= o_sec_order_n; s++) {
                sec = o_sec_order[s]
                cnt = o_cnt[sec] + 0
                for (j = 1; j <= cnt; j++) {
                    key = o_order[sec, j]
                    if ((sec, key) in n_has) continue
                    o = o_val[sec, key]
                    if (is_open(sec) && (sec in n_seen)) {
                        if (((sec, key) in b_val) && o == b_val[sec, key]) {
                            report("DEL", klabel(sec, key) " = " o)
                        } else {
                            idx = (sec in last_kept) ? last_kept[sec] : n_hdr[sec]
                            if (idx in after_lines)
                                after_lines[idx] = after_lines[idx] "\n" o_raw[sec, key]
                            else
                                after_lines[idx] = o_raw[sec, key]
                            report("SELF", klabel(sec, key) " = " o)
                        }
                    } else {
                        report("DEL", klabel(sec, key) " = " o)
                    }
                }
            }
            # 输出合并结果
            for (i = 1; i <= ncount; i++) {
                if (!nskip[i]) print nfinal[i]
                if (i in after_lines) print after_lines[i]
            }
        }
    ' "$old" "$base" "$new" > "$out"; then
        return 1
    fi
    return 0
}

print_merge_report() { # <report file>
    local file="$1" cat text
    local -a adds dels keeps defs delbys selfs
    adds=(); dels=(); keeps=(); defs=(); delbys=(); selfs=()
    while IFS=$'\t' read -r cat text || [ -n "${cat:-}" ]; do
        [ -n "${cat:-}" ] || continue
        case "$cat" in
            ADD) adds+=("$text") ;;
            DEL) dels+=("$text") ;;
            KEEP) keeps+=("$text") ;;
            DEF) defs+=("$text") ;;
            DELBY) delbys+=("$text") ;;
            SELF) selfs+=("$text") ;;
        esac
    done < "$file"

    if [ "${#adds[@]}" -eq 0 ] && [ "${#dels[@]}" -eq 0 ] && [ "${#keeps[@]}" -eq 0 ] &&
        [ "${#defs[@]}" -eq 0 ] && [ "${#delbys[@]}" -eq 0 ] && [ "${#selfs[@]}" -eq 0 ]; then
        say "  配置与新版模板一致，没有要列的变化。"
        return 0
    fi
    local x
    if [ "${#adds[@]}" -gt 0 ]; then
        say "  新增（新版模板里的新键，已补默认值）："
        for x in "${adds[@]}"; do say "    - $x"; done
    fi
    if [ "${#dels[@]}" -gt 0 ]; then
        say "  删除（新版模板里没有的旧键，已从配置剔除）："
        for x in "${dels[@]}"; do say "    - $x（旧值）"; done
    fi
    if [ "${#keeps[@]}" -gt 0 ]; then
        say "  保留你的值（你改过，新版默认没变）："
        for x in "${keeps[@]}"; do say "    - $x"; done
    fi
    if [ "${#defs[@]}" -gt 0 ]; then
        say "  新版默认也变了（保留你的值，同时列出新默认）："
        for x in "${defs[@]}"; do say "    - $x"; done
    fi
    if [ "${#delbys[@]}" -gt 0 ]; then
        say "  按你的删除保留（新版模板里有，你删过，没有补回）："
        for x in "${delbys[@]}"; do say "    - $x"; done
    fi
    if [ "${#selfs[@]}" -gt 0 ]; then
        say "  保留你自加的行（已追加到对应段末尾）："
        for x in "${selfs[@]}"; do say "    - $x"; done
    fi
    if [ "${#dels[@]}" -gt 0 ] && [ "${#adds[@]}" -gt 0 ]; then
        say "  疑似改名（新版删了一些键、又加了一些键；如果只是改了名，把旧值搬到新键上即可）："
        for x in "${dels[@]}"; do say "    - 旧键 $x"; done
        for x in "${adds[@]}"; do say "    - 新键 $x"; done
    fi
}

# ── 安装 / 更新 ─────────────────────────────────────────────

main() {
    WORK_TMP=$(mktemp -d "${TMPDIR:-/tmp}/sshfleet-setup.XXXXXX") || die "建不了临时目录。"

    local arg_path=""
    if [ "$#" -ge 1 ] && [ "$1" = "--rollback" ]; then
        if [ "$#" -ne 2 ]; then
            usage >&2
            exit 2
        fi
        cmd_rollback "$2"
    fi
    if [ "$#" -gt 1 ]; then
        usage >&2
        exit 2
    fi
    if [ "$#" -eq 1 ]; then
        case "$1" in
            -*) usage >&2; exit 2 ;;
        esac
        arg_path="$1"
    fi

    check_materials
    emit_completion > "$WORK_TMP/completion.expected" || die "生成补全内容失败。"

    # ── 工作目录 ──
    local p rp ans from_arg=0
    [ -n "$arg_path" ] && from_arg=1
    local WORKDIR="" WORKDIR_CREATED="no"
    while :; do
        if [ "$from_arg" = "1" ]; then
            p="$arg_path"
        else
            ask_line "请输入 SSHFleet 工作目录的绝对路径："
            p="$ASK_ANSWER"
            if [ -z "$p" ]; then
                say "路径不能为空，请重新输入。"
                continue
            fi
        fi
        case "$p" in
            /*) ;;
            *)
                if [ "$from_arg" = "1" ]; then
                    die "「$p」不是绝对路径，请写以 / 开头的完整路径。"
                else
                    say "「$p」不是绝对路径，请写以 / 开头的完整路径。"
                    continue
                fi
                ;;
        esac
        if [ -e "$p" ] || [ -L "$p" ]; then
            if [ ! -d "$p" ]; then
                if [ "$from_arg" = "1" ]; then
                    die "「$p」不是目录。"
                else
                    say "「$p」不是目录。"
                    continue
                fi
            fi
            rp=$(realpath -m -- "$p" 2>/dev/null) || rp="$p"
            if [ "$rp" = "$PKG_DIR" ]; then
                die "目标目录是安装包解压出来的目录本身。把工作区放在包里，下一次解压或升级会覆盖你的配置。请先把包解压到别处，再把脚本指到真正的工作目录。"
            fi
            WORKDIR="$rp"
            WORKDIR_CREATED="no"
            if [ ! -w "$WORKDIR" ]; then
                die "当前账号（$(id -un)）对 $WORKDIR 没有写权限：请用 sudo 重跑本脚本，或换一个有权限的目录。"
            fi
            break
        else
            rp=$(realpath -m -- "$p" 2>/dev/null) || rp="$p"
            if [ "$rp" = "$PKG_DIR" ]; then
                die "目标目录是安装包解压出来的目录本身。把工作区放在包里，下一次解压或升级会覆盖你的配置。请先把包解压到别处，再把脚本指到真正的工作目录。"
            fi
            if ! ask_yn "路径 $rp 不存在。是要把它新建为 SSHFleet 的工作目录吗？只会建这一个目录。[y/N]" n; then
                if [ "$from_arg" = "1" ]; then
                    say "未新建 $rp，已退出。"
                    exit 1
                else
                    say "请重新输入工作目录的绝对路径。"
                    continue
                fi
            fi
            local anc
            anc=$(nearest_existing_dir "$rp")
            if [ -z "$anc" ] || [ ! -w "$anc" ]; then
                die "当前账号（$(id -un)）对 $anc 没有写权限：请用 sudo 重跑本脚本，或换一个有权限的目录。"
            fi
            WORKDIR="$rp"
            WORKDIR_CREATED="yes"
            break
        fi
    done

    # ── 首次安装还是升级 ──
    local MODE
    if [ -f "$WORKDIR/config/SSHFleet.conf" ]; then
        MODE="update"
    else
        MODE="install"
        if ! ask_yn "$WORKDIR 里没有发现已有配置（config/SSHFleet.conf），将按首次安装处理：拷入新版配置、安装程序、配置命令补全。继续？[y/N]" n; then
            cancel_exit
        fi
    fi

    # ── 程序装到哪里 ──
    detect_old_programs

    local BIN_DEST="" BIN_DIR=""
    local old_count=${#OLD_PATHS[@]}
    if [ "$old_count" -eq 1 ]; then
        if ask_yn "检测到旧版程序在 ${OLD_PATHS[0]}，本次继续装到这个位置吗？[Y/n]" y; then
            BIN_DEST="${OLD_PATHS[0]}"
        fi
    fi
    if [ -z "$BIN_DEST" ] && [ "$old_count" -gt 1 ]; then
        say "检测到多处旧版程序："
        local i=1 op
        for op in "${OLD_PATHS[@]}"; do
            say "  $i) $op"
            i=$((i + 1))
        done
        local other_choice=$i
        say "  $i) 都不沿用，另选位置"
        while :; do
            ask_line "请输入编号（1-$other_choice）："
            ans="$ASK_ANSWER"
            if [[ "$ans" =~ ^[0-9]+$ ]] && [ "$ans" -ge 1 ] && [ "$ans" -le "$other_choice" ]; then
                if [ "$ans" -eq "$other_choice" ]; then
                    break
                fi
                BIN_DEST="${OLD_PATHS[$((ans - 1))]}"
                break
            fi
            say "请输入 1 到 $other_choice 之间的编号。"
        done
    fi
    if [ -z "$BIN_DEST" ]; then
        say "程序装到哪里？"
        say "  1) /bin            系统目录，所有账号可用"
        say "  2) ~/.local/bin    仅当前账号可用（不在 PATH 时自动加进 ~/.bashrc）"
        say "  3) 自己指定目录"
        while :; do
            ask_line "请输入 1、2 或 3："
            case "$ASK_ANSWER" in
                1) BIN_DIR="$SYS_BIN"; break ;;
                2) BIN_DIR="$HOME_DIR/.local/bin"; break ;;
                3)
                    while :; do
                        ask_line "请输入程序所在目录的绝对路径（须已存在）："
                        local d="$ASK_ANSWER"
                        case "$d" in
                            /*) ;;
                            *)
                                say "「$d」不是绝对路径，请重新输入："
                                continue
                                ;;
                        esac
                        if [ ! -d "$d" ]; then
                            say "「$d」不存在或不是目录，请重新输入："
                            continue
                        fi
                        BIN_DIR=$(realpath -m -- "$d")
                        break
                    done
                    break
                    ;;
                *) say "请输入 1、2 或 3。" ;;
            esac
        done
        BIN_DEST="$BIN_DIR/$APP"
    fi
    BIN_DIR=$(dirname -- "$BIN_DEST")

    # 权限：目标目录可写（不存在则看最近上级），要覆盖的旧程序文件也要可写
    if [ -d "$BIN_DIR" ]; then
        if [ ! -w "$BIN_DIR" ]; then
            perm_die "$BIN_DIR"
        fi
        if [ -f "$BIN_DEST" ] && [ ! -w "$BIN_DEST" ]; then
            perm_die "$BIN_DEST"
        fi
    else
        if ! dir_writable_or_ancestor "$BIN_DIR"; then
            perm_die "$(nearest_existing_dir "$BIN_DIR")"
        fi
    fi
    local BIN_EXISTED="no"
    [ -f "$BIN_DEST" ] && BIN_EXISTED="yes"

    # 别处还有旧程序：问一句要不要挪走
    local -a MOVE_OLD_ORIG=()
    local MOVE_OLD="no"
    local dest_real
    dest_real=$(realpath -m -- "$BIN_DEST")
    for i in "${!OLD_PATHS[@]}"; do
        if [ "${OLD_REALS[$i]}" != "$dest_real" ]; then
            MOVE_OLD_ORIG+=("${OLD_PATHS[$i]}")
        fi
    done
    if [ "${#MOVE_OLD_ORIG[@]}" -gt 0 ]; then
        say "以下位置还有旧版程序："
        for op in "${MOVE_OLD_ORIG[@]}"; do say "  $op"; done
        if ask_yn "要不要移进本次备份（免得 PATH 里新旧并存）？[y/N]" n; then
            MOVE_OLD="yes"
        fi
    fi

    # ── 文档 ──
    local DOCS_UPDATE="no"
    if ask_yn "是否更新文档与手册（docs/、README.md、CHANGELOG.md）？[y/N]" n; then
        DOCS_UPDATE="yes"
    fi

    # 包里带了哪些文档文件（相对工作目录）
    local -a DOC_FILES=()
    local f
    for f in "$PKG_DIR"/docs/[0-9]-*.md; do
        [ -f "$f" ] && DOC_FILES+=("docs/$(basename -- "$f")")
    done
    DOC_FILES+=("README.md" "CHANGELOG.md")

    # ── Tab 补全 ──
    local COMP_GLOBAL_PATH="$SYS_COMPLETIONS/$APP"
    local COMP_USER_PATH="$HOME_DIR/.local/share/bash-completion/completions/$APP"
    local G_STATE="absent" U_STATE="absent"
    if [ -f "$COMP_GLOBAL_PATH" ]; then
        if cmp -s -- "$WORK_TMP/completion.expected" "$COMP_GLOBAL_PATH"; then G_STATE="same"; else G_STATE="old"; fi
    fi
    if [ -f "$COMP_USER_PATH" ]; then
        if cmp -s -- "$WORK_TMP/completion.expected" "$COMP_USER_PATH"; then U_STATE="same"; else U_STATE="old"; fi
    fi
    local COMP_GLOBAL_ACTION="none" COMP_USER_ACTION="none"
    if [ "$G_STATE" = "old" ] || [ "$U_STATE" = "old" ]; then
        say "检测到旧版的命令补全："
        [ "$G_STATE" = "old" ] && say "  $COMP_GLOBAL_PATH"
        [ "$U_STATE" = "old" ] && say "  $COMP_USER_PATH"
        if ask_yn "是否更新？[y/N]" n; then
            if [ "$G_STATE" = "old" ]; then COMP_GLOBAL_ACTION="updated"; fi
            if [ "$U_STATE" = "old" ]; then COMP_USER_ACTION="updated"; fi
        fi
    elif [ "$G_STATE" = "same" ] || [ "$U_STATE" = "same" ]; then
        say "命令补全已是最新，无需处理。"
    else
        if ask_yn "未检测到 SSHFleet 的命令补全（bash），是否安装？[y/N]" n; then
            say "命令补全装到哪里？"
            say "  1) 全局      /usr/share/bash-completion/completions，所有账号可用"
            say "  2) 当前账号  $HOME_DIR/.local/share/bash-completion/completions，仅当前账号可用"
            while :; do
                ask_line "请输入 1 或 2："
                case "$ASK_ANSWER" in
                    1) COMP_GLOBAL_ACTION="installed"; break ;;
                    2) COMP_USER_ACTION="installed"; break ;;
                    *) say "请输入 1 或 2。" ;;
                esac
            done
        fi
    fi

    # 补全落点权限
    if [ "$COMP_GLOBAL_ACTION" != "none" ]; then
        if ! dir_writable_or_ancestor "$SYS_COMPLETIONS"; then
            perm_die "$(nearest_existing_dir "$SYS_COMPLETIONS")"
        fi
    fi
    if [ "$COMP_USER_ACTION" != "none" ]; then
        if ! dir_writable_or_ancestor "$(dirname -- "$COMP_USER_PATH")"; then
            perm_die "$(nearest_existing_dir "$(dirname -- "$COMP_USER_PATH")")"
        fi
    fi

    # 系统没有 bash-completion 的自动加载时：补 profile.d 或 ~/.bashrc
    local BASH_COMP_PRESENT="no"
    [ -f "$SYS_BASH_COMPLETION" ] && BASH_COMP_PRESENT="yes"
    local PROFILE_CREATE="no"
    if [ "$BASH_COMP_PRESENT" = "no" ] && [ "$COMP_GLOBAL_ACTION" != "none" ]; then
        if [ ! -e "$PROFILE_FILE" ]; then
            PROFILE_CREATE="yes"
            if ! dir_writable_or_ancestor "$SYS_PROFILE_D"; then
                perm_die "$(nearest_existing_dir "$SYS_PROFILE_D")"
            fi
        fi
    fi

    # ~/.bashrc 要动的地方：PATH、补全加载行
    local RC_FILE="$HOME_DIR/.bashrc"
    local RC_PATH_PLAN="no" RC_COMP_PLAN="no"
    local need_local_bin_path="no"
    if [ "$BIN_DIR" = "$HOME_DIR/.local/bin" ]; then
        case ":$PATH:" in
            *":$BIN_DIR:"*) ;;
            *) need_local_bin_path="yes" ;;
        esac
    fi
    if [ "$need_local_bin_path" = "yes" ] && ! grep -qxF -- "$PATH_MARKER" "$RC_FILE" 2>/dev/null; then
        RC_PATH_PLAN="yes"
    fi
    if [ "$BASH_COMP_PRESENT" = "no" ] && [ "$COMP_USER_ACTION" != "none" ] &&
        ! grep -qxF -- "$COMP_MARKER" "$RC_FILE" 2>/dev/null; then
        RC_COMP_PLAN="yes"
    fi
    if [ "$RC_PATH_PLAN" = "yes" ] || [ "$RC_COMP_PLAN" = "yes" ]; then
        if [ -f "$RC_FILE" ]; then
            [ -w "$RC_FILE" ] || perm_die "$RC_FILE"
        else
            [ -w "$HOME_DIR" ] || perm_die "$HOME_DIR"
        fi
    fi
    local PATH_REMIND="no"
    if [ "$BIN_DIR" != "$HOME_DIR/.local/bin" ]; then
        case ":$PATH:" in
            *":$BIN_DIR:"*) ;;
            *) PATH_REMIND="yes" ;;
        esac
    fi

    # ── 要改的目标都先验可写 ──
    if [ "$WORKDIR_CREATED" = "no" ]; then
        local cfg_dir="$WORKDIR/config"
        if [ -d "$cfg_dir" ]; then
            [ -w "$cfg_dir" ] || perm_die "$cfg_dir"
        else
            [ -w "$WORKDIR" ] || perm_die "$WORKDIR"
        fi
        if [ "$DOCS_UPDATE" = "yes" ]; then
            if [ -d "$WORKDIR/docs" ]; then
                [ -w "$WORKDIR/docs" ] || perm_die "$WORKDIR/docs"
            else
                [ -w "$WORKDIR" ] || perm_die "$WORKDIR"
            fi
            [ -w "$WORKDIR" ] || perm_die "$WORKDIR"
        fi
        if [ -f "$WORKDIR/.sshfleet-baseline.conf" ] && [ ! -w "$WORKDIR" ]; then
            perm_die "$WORKDIR"
        fi
    fi

    # ── 合并配置（升级时先在临时目录算出结果，解析失败趁早退出） ──
    local MERGED="$WORK_TMP/merged.conf" MERGE_REPORT="$WORK_TMP/merge-report.txt"
    if [ "$MODE" = "update" ]; then
        local base_file=""
        if [ -f "$WORKDIR/.sshfleet-baseline.conf" ]; then
            base_file="$WORKDIR/.sshfleet-baseline.conf"
        fi
        if ! merge_config "$WORKDIR/config/SSHFleet.conf" "$base_file" "$PKG_DIR/config/SSHFleet.conf" "$MERGED" "$MERGE_REPORT"; then
            say "配置合并失败，未做任何改动。"
            exit 1
        fi
    fi

    # ── 要不要建备份目录 ──
    local NOW TS NEED_BACKUP="no"
    NOW=$(date +%Y-%m-%d_%H%M%S)
    TS="$NOW"
    [ "$BIN_EXISTED" = "yes" ] && NEED_BACKUP="yes"
    [ "$MOVE_OLD" = "yes" ] && [ "${#MOVE_OLD_ORIG[@]}" -gt 0 ] && NEED_BACKUP="yes"
    [ "$MODE" = "update" ] && NEED_BACKUP="yes"
    if [ "$MODE" = "install" ]; then
        for f in $CONFIG_FILES; do
            [ -f "$WORKDIR/config/$f" ] && NEED_BACKUP="yes"
        done
    fi
    if [ "$DOCS_UPDATE" = "yes" ]; then
        for f in "${DOC_FILES[@]}"; do
            [ -f "$WORKDIR/$f" ] && NEED_BACKUP="yes"
        done
    fi
    [ "$COMP_GLOBAL_ACTION" = "updated" ] && NEED_BACKUP="yes"
    [ "$COMP_USER_ACTION" = "updated" ] && NEED_BACKUP="yes"
    if [ -f "$RC_FILE" ] && { [ "$RC_PATH_PLAN" = "yes" ] || [ "$RC_COMP_PLAN" = "yes" ]; }; then
        NEED_BACKUP="yes"
    fi
    [ -f "$WORKDIR/.sshfleet-baseline.conf" ] && NEED_BACKUP="yes"

    local BACKUP_DIR=""
    if [ "$NEED_BACKUP" = "yes" ]; then
        local candidate="$WORKDIR/backup/$TS" n=2
        while [ -e "$candidate" ]; do
            candidate="$WORKDIR/backup/$TS-$n"
            n=$((n + 1))
        done
        BACKUP_DIR="$candidate"
    fi

    # ── 写记录文件（动手前） ──
    local cwd_abs
    cwd_abs=$(pwd -P)
    local rec_name="SSHFleet-安装更新记录-$TS.txt" rec_try=2
    RECORD_FILE="$cwd_abs/$rec_name"
    while [ -e "$RECORD_FILE" ]; do
        RECORD_FILE="$cwd_abs/${rec_name%.txt}-$rec_try.txt"
        rec_try=$((rec_try + 1))
    done
    if ! (: >> "$RECORD_FILE") 2>/dev/null; then
        RECORD_FILE=""
        die "当前目录 $cwd_abs 写不了记录文件：换一个有写权限的目录再运行本脚本（先 cd 过去），本次未做任何改动。"
    fi
    {
        printf '# SSHFleet 安装更新记录；--rollback 按它以第一个等号分 KEY=VALUE 读取\n'
        printf 'ACTION=%s\n' "$MODE"
        printf 'TIME=%s\n' "$NOW"
        printf 'PKG_DIR=%s\n' "$PKG_DIR"
        printf 'WORKDIR=%s\n' "$WORKDIR"
        printf 'WORKDIR_CREATED=%s\n' "$WORKDIR_CREATED"
        printf 'BACKUP_DIR=%s\n' "$BACKUP_DIR"
        printf 'BIN_DEST=%s\n' "$BIN_DEST"
        printf 'BIN_EXISTED=%s\n' "$BIN_EXISTED"
        printf 'BIN_BACKUP=\n'
        printf 'MOVE_OLD=%s\n' "$MOVE_OLD"
        printf 'OTHER_OLD_COUNT=0\n'
        printf 'DOCS_UPDATE=%s\n' "$DOCS_UPDATE"
        printf 'DOC_COUNT=0\n'
        printf 'CFG_COUNT=0\n'
        printf 'COMP_GLOBAL_PATH=%s\n' "$COMP_GLOBAL_PATH"
        printf 'COMP_GLOBAL_STATE=none\n'
        printf 'COMP_GLOBAL_BACKUP=\n'
        printf 'COMP_USER_PATH=%s\n' "$COMP_USER_PATH"
        printf 'COMP_USER_STATE=none\n'
        printf 'COMP_USER_BACKUP=\n'
        printf 'PROFILE_PATH=%s\n' "$PROFILE_FILE"
        printf 'PROFILE_CREATED=no\n'
        printf 'RC_FILE=%s\n' "$RC_FILE"
        printf 'RC_FILE_CREATED=no\n'
        printf 'RC_BACKUP=\n'
        printf 'RC_PATH_ADDED=no\n'
        printf 'RC_COMP_ADDED=no\n'
        printf 'BASELINE_PATH=%s\n' "$WORKDIR/.sshfleet-baseline.conf"
        printf 'BASELINE_BEFORE=\n'
        printf 'BASELINE_WRITTEN=no\n'
        printf 'SELFCHECK=skipped\n'
        printf 'ROLLED_BACK=0\n'
        printf 'CREATED_DIRS_COUNT=0\n'
        local st
        for st in $RB_STEPS; do printf 'RB_%s=todo\n' "$st"; done
    } >> "$RECORD_FILE" 2>/dev/null || die "写不了记录文件 $RECORD_FILE，本次未做任何改动。"

    # ── 以下开始动文件 ──
    apply_all "$WORKDIR" "$WORKDIR_CREATED" "$MODE" "$BIN_DIR" "$BIN_DEST" "$BIN_EXISTED" \
        "$BACKUP_DIR" "$DOCS_UPDATE" "$RC_FILE" "$RC_PATH_PLAN" "$RC_COMP_PLAN" \
        "$COMP_GLOBAL_ACTION" "$COMP_USER_ACTION" "$PROFILE_CREATE" "$PATH_REMIND" \
        "$need_local_bin_path" "$MERGED" "$MERGE_REPORT"
}

OLD_PATHS=()
OLD_REALS=()
_add_old() {
    local p="$1" rp="$2" i
    for i in "${!OLD_REALS[@]}"; do
        [ "${OLD_REALS[$i]}" = "$rp" ] && return 0
    done
    OLD_PATHS+=("$p")
    OLD_REALS+=("$rp")
}

detect_old_programs() {
    OLD_PATHS=()
    OLD_REALS=()
    local cand rp
    for cand in "$SYS_BIN/$APP" "$HOME_DIR/.local/bin/$APP"; do
        [ -f "$cand" ] || continue
        rp=$(readlink -f -- "$cand" 2>/dev/null) || rp="$cand"
        _add_old "$cand" "$rp"
    done
    local tp=""
    tp=$(type -P "$APP" 2>/dev/null) || tp=""
    if [ -n "$tp" ] && [ -f "$tp" ]; then
        rp=$(readlink -f -- "$tp" 2>/dev/null) || rp="$tp"
        _add_old "$tp" "$rp"
    fi
}

fail_apply() {
    say "$1"
    say "将按记录文件自动回滚到本次操作之前……"
    load_record "$RECORD_FILE"
    if apply_rollback; then
        record_set "ROLLED_BACK" "1" || true
        say "已自动回滚到本次操作之前。"
        if [ -n "${R[BACKUP_DIR]:-}" ]; then say "备份目录留在：${R[BACKUP_DIR]}"; fi
        say "记录文件：$RECORD_FILE"
    else
        say "自动回滚没有全部完成，请按记录文件手工处理：$RECORD_FILE"
        if [ -n "${R[BACKUP_DIR]:-}" ]; then say "备份目录：${R[BACKUP_DIR]}"; fi
    fi
    exit 1
}

apply_all() {
    local WORKDIR="$1" WORKDIR_CREATED="$2" MODE="$3" BIN_DIR="$4" BIN_DEST="$5" BIN_EXISTED="$6"
    local BACKUP_DIR="$7" DOCS_UPDATE="$8" RC_FILE="$9" RC_PATH_PLAN="${10}" RC_COMP_PLAN="${11}"
    local COMP_GLOBAL_ACTION="${12}" COMP_USER_ACTION="${13}" PROFILE_CREATE="${14}" PATH_REMIND="${15}"
    local need_local_bin_path="${16}" MERGED="${17}" MERGE_REPORT="${18}"

    local f d i idx bak dst src
    local rc_path_added="no" rc_comp_added="no" doc_backed="no"

    # 1) 新建工作目录
    if [ "$WORKDIR_CREATED" = "yes" ]; then
        if ! ensure_dir "$WORKDIR"; then fail_apply "没能新建工作目录 $WORKDIR。"; fi
        flush_created_dirs || fail_apply "写不了记录文件 $RECORD_FILE。"
    fi

    # 2) 备份目录（顺手把包里配置模板留一份，供回看与手工比对）
    if [ -n "$BACKUP_DIR" ]; then
        if ! mkdir -p -- "$BACKUP_DIR/new-config"; then fail_apply "没能建备份目录 $BACKUP_DIR。"; fi
        for f in $CONFIG_FILES; do
            cp -p -- "$PKG_DIR/config/$f" "$BACKUP_DIR/new-config/$f" || fail_apply "没能把包里的配置模板备份到 $BACKUP_DIR/new-config/。"
        done
    fi

    # 3) 程序
    if [ ! -d "$BIN_DIR" ]; then
        if ! ensure_dir "$BIN_DIR"; then fail_apply "没能建目录 $BIN_DIR。"; fi
        flush_created_dirs || fail_apply "写不了记录文件 $RECORD_FILE。"
    fi
    if [ "$BIN_EXISTED" = "yes" ]; then
        mkdir -p -- "$BACKUP_DIR/bin" || fail_apply "没能建 $BACKUP_DIR/bin。"
        cp -p -- "$BIN_DEST" "$BACKUP_DIR/bin/$APP" || fail_apply "没能备份旧程序 $BIN_DEST。"
        record_set "BIN_BACKUP" "$BACKUP_DIR/bin/$APP" || fail_apply "写不了记录文件 $RECORD_FILE。"
    fi
    if ! put_file "$PKG_DIR/$APP" "$BIN_DEST" 755; then
        fail_apply "没能写入 $BIN_DEST。确认磁盘空间和权限后重试。"
    fi
    if [ "$(id -u)" -eq 0 ]; then chown root:root -- "$BIN_DEST" 2>/dev/null || true; fi

    # 4) 别处的旧程序
    if [ "$MOVE_OLD" = "yes" ] && [ "${#MOVE_OLD_ORIG[@]}" -gt 0 ]; then
        mkdir -p -- "$BACKUP_DIR/bin/other" || fail_apply "没能建 $BACKUP_DIR/bin/other。"
        idx=0
        for f in "${MOVE_OLD_ORIG[@]}"; do
            idx=$((idx + 1))
            dst="$BACKUP_DIR/bin/other/old-$idx-$(basename -- "$f")"
            cp -p -- "$f" "$dst" || fail_apply "没能把 $f 移进备份。"
            record_set "OTHER_OLD_COUNT" "$idx" || fail_apply "写不了记录文件 $RECORD_FILE。"
            record_set "OTHER_OLD_${idx}_ORIG" "$f" || fail_apply "写不了记录文件 $RECORD_FILE。"
            record_set "OTHER_OLD_${idx}_BACKUP" "$dst" || fail_apply "写不了记录文件 $RECORD_FILE。"
            rm -f -- "$f" || fail_apply "没能移除旧位置的程序 $f。"
        done
    fi

    # 5) 文档
    if [ "$DOCS_UPDATE" = "yes" ]; then
        idx=0
        for f in "${DOC_FILES[@]}"; do
            idx=$((idx + 1))
            src="$PKG_DIR/$f"
            dst="$WORKDIR/$f"
            bak=""
            if [ -f "$dst" ]; then
                mkdir -p -- "$BACKUP_DIR/$(dirname -- "$f")" || fail_apply "没能建备份子目录。"
                bak="$BACKUP_DIR/$f"
                cp -p -- "$dst" "$bak" || fail_apply "没能备份旧文档 $dst。"
                doc_backed="yes"
            fi
            record_set "DOC_COUNT" "$idx" || fail_apply "写不了记录文件 $RECORD_FILE。"
            record_set "DOC_${idx}_NAME" "$f" || fail_apply "写不了记录文件 $RECORD_FILE。"
            record_set "DOC_${idx}_BACKUP" "$bak" || fail_apply "写不了记录文件 $RECORD_FILE。"
            if ! ensure_dir "$(dirname -- "$dst")"; then fail_apply "没能建目录 $(dirname -- "$dst")。"; fi
            flush_created_dirs || fail_apply "写不了记录文件 $RECORD_FILE。"
            put_file "$src" "$dst" || fail_apply "没能写入 $dst。"
        done
    fi

    # 6) 补全
    if [ "$COMP_GLOBAL_ACTION" = "updated" ]; then
        mkdir -p -- "$BACKUP_DIR/completion" || fail_apply "没能建 $BACKUP_DIR/completion。"
        cp -p -- "$COMP_GLOBAL_PATH" "$BACKUP_DIR/completion/global-$APP" || fail_apply "没能备份旧补全 $COMP_GLOBAL_PATH。"
        record_set "COMP_GLOBAL_BACKUP" "$BACKUP_DIR/completion/global-$APP" || fail_apply "写不了记录文件 $RECORD_FILE。"
    fi
    if [ "$COMP_GLOBAL_ACTION" != "none" ]; then
        record_set "COMP_GLOBAL_STATE" "$COMP_GLOBAL_ACTION" || fail_apply "写不了记录文件 $RECORD_FILE。"
        if ! ensure_dir "$SYS_COMPLETIONS"; then fail_apply "没能建目录 $SYS_COMPLETIONS。"; fi
        flush_created_dirs || fail_apply "写不了记录文件 $RECORD_FILE。"
        put_file "$WORK_TMP/completion.expected" "$COMP_GLOBAL_PATH" 644 || fail_apply "没能写入 $COMP_GLOBAL_PATH。"
    fi
    if [ "$COMP_USER_ACTION" = "updated" ]; then
        mkdir -p -- "$BACKUP_DIR/completion" || fail_apply "没能建 $BACKUP_DIR/completion。"
        cp -p -- "$COMP_USER_PATH" "$BACKUP_DIR/completion/user-$APP" || fail_apply "没能备份旧补全 $COMP_USER_PATH。"
        record_set "COMP_USER_BACKUP" "$BACKUP_DIR/completion/user-$APP" || fail_apply "写不了记录文件 $RECORD_FILE。"
    fi
    if [ "$COMP_USER_ACTION" != "none" ]; then
        record_set "COMP_USER_STATE" "$COMP_USER_ACTION" || fail_apply "写不了记录文件 $RECORD_FILE。"
        if ! ensure_dir "$(dirname -- "$COMP_USER_PATH")"; then fail_apply "没能建目录 $(dirname -- "$COMP_USER_PATH")。"; fi
        flush_created_dirs || fail_apply "写不了记录文件 $RECORD_FILE。"
        put_file "$WORK_TMP/completion.expected" "$COMP_USER_PATH" 644 || fail_apply "没能写入 $COMP_USER_PATH。"
    fi
    if [ "$PROFILE_CREATE" = "yes" ]; then
        record_set "PROFILE_CREATED" "yes" || fail_apply "写不了记录文件 $RECORD_FILE。"
        if ! ensure_dir "$SYS_PROFILE_D"; then fail_apply "没能建目录 $SYS_PROFILE_D。"; fi
        flush_created_dirs || fail_apply "写不了记录文件 $RECORD_FILE。"
        printf '. /usr/share/bash-completion/completions/%s\n' "$APP" > "$WORK_TMP/profile.line"
        put_file "$WORK_TMP/profile.line" "$PROFILE_FILE" 644 || fail_apply "没能写入 $PROFILE_FILE。"
    fi

    # ~/.bashrc
    local rc_backed_up="no"
    rc_prepare_backup() {
        if [ "$rc_backed_up" = "yes" ]; then return 0; fi
        if [ -f "$RC_FILE" ]; then
            mkdir -p -- "$BACKUP_DIR/rc" || return 1
            cp -p -- "$RC_FILE" "$BACKUP_DIR/rc/bashrc" || return 1
            record_set "RC_BACKUP" "$BACKUP_DIR/rc/bashrc" || return 1
            rc_backed_up="yes"
        fi
        return 0
    }
    if [ "$RC_PATH_PLAN" = "yes" ] && ! grep -qxF -- "$PATH_MARKER" "$RC_FILE" 2>/dev/null; then
        if ! rc_prepare_backup; then fail_apply "没能备份 $RC_FILE。"; fi
        if [ ! -f "$RC_FILE" ]; then
            record_set "RC_FILE_CREATED" "yes" || fail_apply "写不了记录文件 $RECORD_FILE。"
        fi
        printf '\n%s\n%s\n' "$PATH_MARKER" "$PATH_LINE" >> "$RC_FILE" || fail_apply "没能写入 $RC_FILE。"
        record_set "RC_PATH_ADDED" "yes" || fail_apply "写不了记录文件 $RECORD_FILE。"
        rc_path_added="yes"
    fi
    if [ "$RC_COMP_PLAN" = "yes" ] && ! grep -qxF -- "$COMP_MARKER" "$RC_FILE" 2>/dev/null; then
        if ! rc_prepare_backup; then fail_apply "没能备份 $RC_FILE。"; fi
        if [ ! -f "$RC_FILE" ]; then
            record_set "RC_FILE_CREATED" "yes" || fail_apply "写不了记录文件 $RECORD_FILE。"
        fi
        printf '\n%s\n%s\n' "$COMP_MARKER" "$COMP_LINE" >> "$RC_FILE" || fail_apply "没能写入 $RC_FILE。"
        record_set "RC_COMP_ADDED" "yes" || fail_apply "写不了记录文件 $RECORD_FILE。"
        rc_comp_added="yes"
    fi

    # 7) 配置
    local -a KW_MSGS=()
    if [ "$MODE" = "install" ]; then
        if ! ensure_dir "$WORKDIR/config"; then fail_apply "没能建目录 $WORKDIR/config。"; fi
        flush_created_dirs || fail_apply "写不了记录文件 $RECORD_FILE。"
        idx=0
        for f in $CONFIG_FILES; do
            idx=$((idx + 1))
            src="$PKG_DIR/config/$f"
            dst="$WORKDIR/config/$f"
            bak=""
            if [ -f "$dst" ]; then
                mkdir -p -- "$BACKUP_DIR/config" || fail_apply "没能建 $BACKUP_DIR/config。"
                bak="$BACKUP_DIR/config/$f"
                cp -p -- "$dst" "$bak" || fail_apply "没能备份旧配置 $dst。"
                if ! cmp -s -- "$src" "$dst"; then
                    local a b
                    a=$(diff -- "$dst" "$src" | grep -c '^>' || true)
                    b=$(diff -- "$dst" "$src" | grep -c '^<' || true)
                    KW_MSGS+=("$f 有更新（新增 $a 行 / 删除 $b 行），旧文件已备份在 $BACKUP_DIR/config/，已直接换用新版")
                fi
            fi
            record_set "CFG_COUNT" "$idx" || fail_apply "写不了记录文件 $RECORD_FILE。"
            record_set "CFG_${idx}_NAME" "config/$f" || fail_apply "写不了记录文件 $RECORD_FILE。"
            record_set "CFG_${idx}_BACKUP" "$bak" || fail_apply "写不了记录文件 $RECORD_FILE。"
            put_file "$src" "$dst" || fail_apply "没能写入 $dst。"
        done
    else
        idx=0
        # SSHFleet.conf：合并结果
        idx=$((idx + 1))
        dst="$WORKDIR/config/SSHFleet.conf"
        mkdir -p -- "$BACKUP_DIR/config" || fail_apply "没能建 $BACKUP_DIR/config。"
        bak="$BACKUP_DIR/config/SSHFleet.conf"
        cp -p -- "$dst" "$bak" || fail_apply "没能备份旧配置 $dst。"
        record_set "CFG_COUNT" "$idx" || fail_apply "写不了记录文件 $RECORD_FILE。"
        record_set "CFG_${idx}_NAME" "config/SSHFleet.conf" || fail_apply "写不了记录文件 $RECORD_FILE。"
        record_set "CFG_${idx}_BACKUP" "$bak" || fail_apply "写不了记录文件 $RECORD_FILE。"
        put_file "$MERGED" "$dst" || fail_apply "没能写入 $dst。"
        # 判据文件
        for f in $KEYWORDS; do
            src="$PKG_DIR/config/$f"
            dst="$WORKDIR/config/$f"
            bak=""
            if [ -f "$dst" ] && cmp -s -- "$src" "$dst"; then
                continue
            fi
            idx=$((idx + 1))
            if [ -f "$dst" ]; then
                mkdir -p -- "$BACKUP_DIR/config" || fail_apply "没能建 $BACKUP_DIR/config。"
                bak="$BACKUP_DIR/config/$f"
                cp -p -- "$dst" "$bak" || fail_apply "没能备份旧判据文件 $dst。"
                local a b
                a=$(diff -- "$dst" "$src" | grep -c '^>' || true)
                b=$(diff -- "$dst" "$src" | grep -c '^<' || true)
                KW_MSGS+=("$f 有更新（新增 $a 行 / 删除 $b 行），旧文件已备份在 $BACKUP_DIR/config/，已直接换用新版")
            else
                local a
                a=$(wc -l < "$src" | tr -d ' ')
                KW_MSGS+=("$f 原本没有，已拷入新版（新增 $a 行）")
            fi
            record_set "CFG_COUNT" "$idx" || fail_apply "写不了记录文件 $RECORD_FILE。"
            record_set "CFG_${idx}_NAME" "config/$f" || fail_apply "写不了记录文件 $RECORD_FILE。"
            record_set "CFG_${idx}_BACKUP" "$bak" || fail_apply "写不了记录文件 $RECORD_FILE。"
            put_file "$src" "$dst" || fail_apply "没能写入 $dst。"
        done
    fi

    # 8) 基线备份 + 自检
    if [ -f "$WORKDIR/.sshfleet-baseline.conf" ]; then
        mkdir -p -- "$BACKUP_DIR" || fail_apply "没能建 $BACKUP_DIR。"
        cp -p -- "$WORKDIR/.sshfleet-baseline.conf" "$BACKUP_DIR/baseline-before.conf" || fail_apply "没能备份旧基线。"
        record_set "BASELINE_BEFORE" "$BACKUP_DIR/baseline-before.conf" || fail_apply "写不了记录文件 $RECORD_FILE。"
    fi
    local scdir="$WORK_TMP/selfcheck" sc_out sc_rc
    mkdir -p -- "$scdir/config" || fail_apply "没能建自检临时目录。"
    cp -- "$WORKDIR/config/SSHFleet.conf" "$scdir/config/SSHFleet.conf" || fail_apply "没能准备自检配置。"
    sc_out=$(cd -- "$scdir" && "$BIN_DEST" -h 2>&1)
    sc_rc=$?
    if [ "$sc_rc" -ne 0 ]; then
        record_set "SELFCHECK" "failed" || true
        say "自检没有通过：新程序读到合并后的配置后拒绝启动（退出码 $sc_rc）。输出如下："
        printf '%s\n' "$sc_out"
        fail_apply "自检失败，开始自动回滚。"
    fi
    record_set "SELFCHECK" "passed" || fail_apply "写不了记录文件 $RECORD_FILE。"
    record_set "BASELINE_WRITTEN" "yes" || fail_apply "写不了记录文件 $RECORD_FILE。"
    put_file "$PKG_DIR/config/SSHFleet.conf" "$WORKDIR/.sshfleet-baseline.conf" || fail_apply "没能写入基线文件 $WORKDIR/.sshfleet-baseline.conf。"

    # 9) 汇总
    show_summary "$MODE" "$WORKDIR" "$WORKDIR_CREATED" "$BIN_DEST" "$BIN_EXISTED" "$BACKUP_DIR" \
        "$DOCS_UPDATE" "$RC_FILE" "$RC_PATH_PLAN" "$COMP_GLOBAL_ACTION" "$COMP_USER_ACTION" \
        "$PROFILE_CREATE" "$PATH_REMIND" "$need_local_bin_path" "$MERGE_REPORT" \
        "$doc_backed" "$rc_path_added" "$rc_comp_added" "${KW_MSGS[@]}"
}

show_summary() {
    local MODE="$1" WORKDIR="$2" WORKDIR_CREATED="$3" BIN_DEST="$4" BIN_EXISTED="$5" BACKUP_DIR="$6"
    local DOCS_UPDATE="$7" RC_FILE="$8" RC_PATH_PLAN="$9"
    local COMP_GLOBAL_ACTION="${10}" COMP_USER_ACTION="${11}" PROFILE_CREATE="${12}" PATH_REMIND="${13}"
    local need_local_bin_path="${14}" MERGE_REPORT="${15}"
    local doc_backed="${16}" rc_path_added="${17}" rc_comp_added="${18}"
    shift 18
    local -a KW_MSGS=("$@")

    if [ "$MODE" = "update" ]; then
        say ""
        say "════════ SSHFleet 更新完成 ════════"
    else
        say ""
        say "════════ SSHFleet 安装完成 ════════"
    fi
    say "程序：$BIN_DEST"
    if [ "$BIN_EXISTED" = "yes" ]; then
        say "  （旧程序已备份到 $BACKUP_DIR/bin/$APP）"
    fi
    if [ -n "$BACKUP_DIR" ]; then
        say "备份：$BACKUP_DIR"
    else
        say "备份：本次没有旧文件被改动，未建备份目录"
    fi

    if [ "$MODE" = "install" ]; then
        say "配置：已按首次安装拷入新版（config/SSHFleet.conf 与 keywords_*.conf）"
    else
        say "配置：config/SSHFleet.conf 已按三方合并写回："
        print_merge_report "$MERGE_REPORT"
    fi
    local m
    for m in "${KW_MSGS[@]}"; do
        say "  $m"
    done

    if [ "$DOCS_UPDATE" = "yes" ]; then
        if [ "$doc_backed" = "yes" ]; then
            say "文档：已更新 docs/、README.md、CHANGELOG.md（被覆盖的旧文件在备份里，docs/ 里的其他文件没动）"
        else
            say "文档：已更新 docs/、README.md、CHANGELOG.md（原来没有旧文档要备份，docs/ 里的其他文件没动）"
        fi
    else
        say "文档：未更新"
    fi

    local comp_line=""
    if [ "$COMP_GLOBAL_ACTION" = "installed" ]; then
        comp_line="${comp_line}已安装到全局 $COMP_GLOBAL_PATH；"
    elif [ "$COMP_GLOBAL_ACTION" = "updated" ]; then
        comp_line="${comp_line}已更新全局 $COMP_GLOBAL_PATH；"
    fi
    if [ "$COMP_USER_ACTION" = "installed" ]; then
        comp_line="${comp_line}已安装到当前账号 $COMP_USER_PATH；"
    elif [ "$COMP_USER_ACTION" = "updated" ]; then
        comp_line="${comp_line}已更新当前账号 $COMP_USER_PATH；"
    fi
    if [ -n "$comp_line" ]; then
        say "命令补全：$comp_line"
    else
        say "命令补全：未改动"
    fi
    if [ "$PROFILE_CREATE" = "yes" ]; then
        say "  已新建 $PROFILE_FILE（系统没有 bash-completion 自动加载时用它加载补全）"
    fi
    if [ "$PATH_REMIND" = "yes" ]; then
        say "提示：$(dirname -- "$BIN_DEST") 不在当前 PATH 里，用 SSHFleet 前请先在 PATH 里加上它。"
    fi
    if [ "$need_local_bin_path" = "yes" ] && [ "$RC_PATH_PLAN" = "yes" ]; then
        say "提示：~/.local/bin 不在 PATH 里，已加进 ~/.bashrc，重新登录后生效。"
        say '本次就想用，执行：export PATH="$HOME/.local/bin:$PATH"'
    fi
    if [ "$rc_path_added" = "yes" ] || [ "$rc_comp_added" = "yes" ]; then
        say "提示：~/.bashrc 有改动，重新打开终端或执行 source ~/.bashrc 后生效。"
    fi
    case "${SHELL:-}" in
        */bash) ;;
        *)
            local shell_name="${SHELL##*/}"
            say "提示：命令补全只对 bash 有效，你现在用的是 ${shell_name:-未知 shell}。"
            ;;
    esac
    say "记录：$RECORD_FILE"
    say "要回滚本次改动，执行：$SCRIPT_PATH --rollback $RECORD_FILE"
}

main "$@"