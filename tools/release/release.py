#!/usr/bin/env python3
"""SSHFleet 打包发布脚本。

⚠️ 本脚本连同 release/ 目录都是**开发者本人手动使用**的，与 AI coding、测试无关：
   改代码、跑测试、验证功能**都不涉及**这里。除非开发者在本轮明确要求发布，
   否则不要跑本脚本、不要动 release/、也不要因为「产物没更新」而去重跑它。

用法：
    python tools/release/release.py     # 不带参数，跑起来按屏幕上的 1/2/3 选

第一问是「这一轮做到哪一步」：

1) 定版并发布：校验 → 定号 → 封段 → 插新未发布区 → 改入口版本常量
   → 提交 → 打 tag → 两个平台编译打包 → 校验产物非空 → 推 tag 到两个远端
   → GitHub 建 Release 传附件 → Gitee 建 Release 传附件。选完这一项才问档位，
   再问先演一遍还是真做。
2) 只打包：编译 + 在 release/ 出两只快照包，全程不碰仓库——不提交、不打 tag、
   不推、不建 Release。号取 CHANGELOG 顶部最近一个已发布段，包名在这个号后面
   紧跟 `-dev`：SSHFleet_1.0.1-dev_<时间戳>_windows.zip，与正式包
   SSHFleet_1.0.1_<时间戳>_windows.zip 分得开。
3) 只发布：老线收尾用。封版与打 tag 在 tag 那棵树上做，包也在那棵树上编，而主线
   上的 CHANGELOG 已是封好段的样子；这一项取顶部号与 release/ 里已有的正式包，
   只推 tag、建两个 Release。
0) 看完整说明。

令牌两处都认，优先级：环境变量 GITHUB_TOKEN / GITEE_TOKEN，
其次 ~/.git-credentials 里 https://<user>:<token>@<host> 那行的密码位。
GitHub 要「Contents: Read and write」，Gitee 要 projects 权限。
远端按 URL 认（github.com / gitee.com），不按名字认。

一次出齐两个平台的包：release/SSHFleet_<号>_<时间戳>_windows.zip
与 release/SSHFleet_<号>_<时间戳>_linux.tar.gz。打包前清空整个 release/，
目录里永远只有最新一次的产物。

版本号由脚本从 CHANGELOG 顶部最近一个已发布段读出，再按所选档位加一；
人手不敲号，只选档位。tag 必须打在打包之前，否则包里的构建标识指向的
提交不是 tag 那个，事后对不上。

下面这些坑都是两个旧脚本（build-windows.bat / build-linux.sh）踩出来的，
重写时逐条搬了过来，别删：
  - 编译临时目录必须落在工作区 build/tmp：落 %TEMP% 会被 360 当木马静默删，
    现象是构建莫名失败且不报原因（GOTMPDIR / TMPDIR / TMP / TEMP 四个都指）。
  - zip 必须先写目录项再写文件，且文件名按 UTF-8 置位：zipfile 用 str 路径
    写入时会置 general purpose bit 11（实测读到 0x0800），Windows 解压不会乱码；
    Info-ZIP 的 zip -UN=UTF8 反而只读到 0x0000。
  - tar.gz 里的文件权限固定 755，不依赖源文件当前权限；文本文件跟着 755 无害，
    与旧 bat 侧口径一致。
  - release/ 清空前必须确认它在工作区内，rm -rf 打到工作区外不可逆。
  - 包名时间戳不能用 %DATE% 那类本地化格式：中文 Windows 下形如「2026/10/16 周五」，
    带斜杠会建出多层目录。这里用 datetime 自己格式化。
  - 打包中途失败会留下 0 字节文件，所以打完按大小再校验一遍（>1000 字节）。
  - 找 go 不能只看 PATH：Linux 上还可能在 /snap、/usr/local、/usr/lib。
  - 两个平台的包共用同一个时间戳，取一次就好。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlencode

ROOT = Path(__file__).resolve().parents[2]
MOD = ROOT / "modules" / "SSHFleet_Go"
CFG = MOD / "config"
DOCS_SRC = ROOT / "docs"
OUT = ROOT / "build"
REL = ROOT / "release"
CHANGELOG = ROOT / "CHANGELOG.md"
MAIN_GO = MOD / "main.go"
SETUP_SH = ROOT / "tools" / "release" / "setup-自动化安装脚本.sh"
SETUP_PKG_NAME = "setup-自动化安装脚本.sh"
SETUP_PS = ROOT / "tools" / "release" / "setup-自动化安装脚本.ps1"
SETUP_PS_PKG_NAME = "setup-自动化安装脚本.ps1"
OPTIONS_GO = MOD / "internal" / "parse" / "options.go"

APP_NAME = "SSHFleet"
PLATFORMS = ("windows", "linux")
DEFAULT_VER = "1.0.0"
# 快照包与正式包靠这一段分开：正式包名是 SSHFleet_<号>_<时间戳>_<平台>，
# 快照包是 SSHFleet_<号>-dev_<时间戳>_<平台>。号后面的位置一改，
# collect_assets 按 `<号>_*` 就挑不到快照包，不会误当正式附件发出去。
DEV_SUFFIX = "-dev"
TS_FMT = "%Y-%m-%d_%H-%M-%S"

# 包里要放哪几份配置：**一处定**，前置检查与打包都读它。
# 漏一份的下场不一样：前置检查没查到的，打包时 shutil.copy2 抛 traceback，
# 屏上不是 [失败] 那一条，作者得自己猜是哪个文件（12-J2）。
PKG_KEYWORDS = ("keywords_dangerous.conf", "keywords_error.conf", "keywords_passwd.conf")
PKG_PROFILE = "SSHFleet-for-{platform}.conf"

RE_HEAD = re.compile(r"^## \[(\d+)\.(\d+)\.(\d+)\]", re.M)
RE_UNDONE = re.compile(r"^## 未发布\s*$", re.M)
RE_NEXT_H2 = re.compile(r"^## ", re.M)
RE_DAY = re.compile(r"^### (\d{4}-\d{2}-\d{2})\s*$", re.M)
RE_ITEM = re.compile(r"^- ", re.M)
RE_APPVER = re.compile(r'^const appVersion = "([^"]*)"', re.M)
# 选项表：块里的每一行都是 `{"-c", "--command", true, 1},`，短名可能为空。
# 补全脚本里的候选从这张表现取，不再另抄一份选项名。
RE_OPTIONS_BLOCK = re.compile(r"var options = \[\]option\{\n(.*?)\n\}", re.S)
RE_OPTION_ROW = re.compile(
    r'^\s*\{\s*"([^"]*)"\s*,\s*"(--[^"]+)"\s*,\s*(?:true|false)\s*,\s*(\d+)\s*\},?\s*$'
)


def die(msg: str) -> "NoReturn":  # noqa: F821
    print(f"[失败] {msg}", file=sys.stderr)
    sys.exit(1)


def step(msg: str) -> None:
    print(msg)


# 读写一律走这两支，保留文件原有行尾。Path.read_text / write_text 会做通用换行转换：
# 在 Linux 上跑一次就把 CHANGELOG 的 CRLF 整份改成 LF，下次在 Windows 上提交时
# 整个文件都是改动。
def read_text(p: Path) -> str:
    with open(p, encoding="utf-8", newline="") as f:
        return f.read()


def write_text(p: Path, s: str) -> None:
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def eol_of(s: str) -> str:
    return "\r\n" if "\r\n" in s else "\n"


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> str:
    r = subprocess.run(
        cmd, cwd=str(cwd or ROOT), env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        die(f"命令失败：{' '.join(cmd)}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


# ---- 读 CHANGELOG ----------------------------------------------------------


def read_state() -> tuple[tuple[int, int, int], str, list[str]]:
    """返回 (最近发布号, 未发布区正文, 未发布区里的日期小节列表)"""
    text = read_text(CHANGELOG).replace("\r\n", "\n")

    m = RE_HEAD.search(text)
    base = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (
        tuple(int(x) for x in DEFAULT_VER.split("."))  # type: ignore[assignment]
    )

    u = RE_UNDONE.search(text)
    if not u:
        die("CHANGELOG 顶部没有 `## 未发布` 区")
    rest = text[u.end():]
    nxt = RE_NEXT_H2.search(rest)
    undone = rest[: nxt.start()] if nxt else rest

    return base, undone, RE_DAY.findall(undone)


def bump(base: tuple[int, int, int], tier: int) -> tuple[int, int, int]:
    a, b, c = base
    if tier == 1:
        return (a, b, c + 1)
    if tier == 2:
        return (a, b + 1, 0)
    return (a + 1, 0, 0)


# ---- 前置检查 --------------------------------------------------------------


def pick_go() -> str:
    # 最后那个是本机实测的落点：装在 ~/.local/opt 下的 go 不进 PATH，
    # 只按 which 找会在发布那一步才报「未找到 go」（审计 12-J3）。
    cands = [shutil.which("go"), "/snap/go/current/bin/go",
             "/usr/local/go/bin/go", "/usr/lib/go/bin/go",
             os.path.expanduser("~/.local/opt/go/bin/go")]
    for c in cands:
        if not c:
            continue
        try:
            subprocess.run([c, "version"], capture_output=True, check=True)
            return c
        except (OSError, subprocess.CalledProcessError):
            continue
    die("未找到可用的 go，请先安装 Go 并加入 PATH")


def precheck() -> None:
    if run(["git", "status", "--porcelain"]):
        die("工作区有未提交的改动，先提交或还原再发布")
    for p in (MOD, DOCS_SRC):
        if not p.exists():
            die(f"找不到：{p}")
    for f in PKG_KEYWORDS + tuple(PKG_PROFILE.format(platform=x) for x in PLATFORMS):
        if not (CFG / f).exists():
            die(f"找不到：{CFG / f}")
    if not list(DOCS_SRC.glob("[0-9]-*.md")):
        die(f"手册目录里没有「数字-名称.md」形态的文件：{DOCS_SRC}")
    if not MAIN_GO.exists():
        die(f"找不到入口文件：{MAIN_GO}")


# ---- 落地：改文件、提交、打 tag --------------------------------------------


def seal_changelog(version: str, today: str) -> None:
    """## 未发布 → ## [x.y.z] - 日期，并在其上插入新的 ## 未发布"""
    raw = read_text(CHANGELOG)
    eol = eol_of(raw)
    text = raw.replace("\r\n", "\n")
    u = RE_UNDONE.search(text)
    if not u:
        die("CHANGELOG 顶部没有 `## 未发布` 区")
    head = text[: u.start()]
    tail = text[u.end():]
    new = f"## [{version}] - {today}\n"
    write_text(CHANGELOG, (head + "## 未发布\n\n" + new + tail).replace("\n", eol))


def set_app_version(version: str) -> None:
    src = read_text(MAIN_GO)
    if not RE_APPVER.search(src):
        die("main.go 里找不到 appVersion 常量")
    write_text(MAIN_GO, RE_APPVER.sub(f'const appVersion = "{version}"', src, count=1))


def commit_and_tag(version: str) -> None:
    run(["git", "add", str(CHANGELOG.relative_to(ROOT)), str(MAIN_GO.relative_to(ROOT))])
    run(["git", "commit", "-m", f"chore(发布): 定版 {version}"])
    run(["git", "tag", f"v{version}"])


# ---- 编译与打包 ------------------------------------------------------------


def build_bins(go: str) -> None:
    (OUT / "tmp").mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for k in ("GOTMPDIR", "TMPDIR", "TMP", "TEMP"):
        env[k] = str(OUT / "tmp")

    step("[1/2] 编译 windows/amd64 ...")
    e = dict(env, GOOS="windows", GOARCH="amd64")
    run([go, "build", "-o", str(OUT / "SSHFleet.exe"), "."], cwd=MOD, env=e)
    step(f"[完成] {OUT / 'SSHFleet.exe'}")

    step("[2/2] 交叉编译 linux/amd64 ...")
    e = dict(env, GOOS="linux", GOARCH="amd64")
    run([go, "build", "-o", str(OUT / "SSHFleet"), "."], cwd=MOD, env=e)
    step(f"[完成] {OUT / 'SSHFleet'}")


def copy_or_die(src: Path, dst: Path) -> None:
    """拷一份；缺了就说 [失败] 说清是哪个文件，不让 traceback 顶上来。"""
    if not src.exists():
        die(f"找不到：{src}")
    shutil.copy2(src, dst)


def read_options() -> list[dict]:
    """读选项表：短名、长名、批量次序（0 表示不算批量参数）。"""
    text = read_text(OPTIONS_GO).replace("\r\n", "\n")
    m = RE_OPTIONS_BLOCK.search(text)
    if not m:
        die(f"读不出选项表：{OPTIONS_GO}")

    rows: list[dict] = []
    for line in m.group(1).split("\n"):
        s = line.strip()
        if not s or s.startswith("//"):
            continue
        r = RE_OPTION_ROW.match(line)
        if not r:
            die(f"选项表这一行认不出，补全没法生成：{s}")
        rows.append({"short": r.group(1), "long": r.group(2), "batch": int(r.group(3))})

    if not rows:
        die(f"选项表是空的：{OPTIONS_GO}")
    return rows


def _names(rows: list[dict]) -> list[str]:
    out: list[str] = []
    for r in rows:
        if r["short"]:
            out.append(r["short"])
        out.append(r["long"])
    return out


def option_words(rows: list[dict]) -> str:
    """命令行上能敲的全部名字，按表的顺序。"""
    return " ".join(_names(rows))


def option_modes(rows: list[dict]) -> str:
    """五种执行模式：选项表里 batch 次序 1-5 的那几条。"""
    modes = sorted((r for r in rows if 1 <= r["batch"] <= 5), key=lambda r: r["batch"])
    if len(modes) != 5:
        die(f"选项表里次序 1-5 的应是五种模式，实际 {len(modes)} 条：{OPTIONS_GO}")
    return " ".join(_names(modes))


def option_batch(rows: list[dict]) -> str:
    """批量执行参数：batch 次序非零的那些，按次序排。"""
    batch = sorted((r for r in rows if r["batch"] > 0), key=lambda r: r["batch"])
    if not batch:
        die(f"选项表里没有标批量次序的选项：{OPTIONS_GO}")
    return " ".join(_names(batch))


def option_keytools(rows: list[dict]) -> str:
    """三条单独使用的密钥命令，名字改了要在这里跟上。"""
    want = ("--gen-key", "--key-status", "--convert-secret")
    have = {r["long"] for r in rows}
    missing = [w for w in want if w not in have]
    if missing:
        die(f"选项表里找不到密钥命令 {', '.join(missing)}：{OPTIONS_GO}")
    return " ".join(want)


def option_alias_map(rows: list[dict]) -> str:
    """短名到长名的映射，写进 bash 关联数组的赋值片段。"""
    parts = [f'["{r["short"]}"]={r["long"]}' for r in rows if r["short"]]
    if not parts:
        die(f"选项表里没有短名：{OPTIONS_GO}")
    return " ".join(parts)


def option_ps_alias_map(rows: list[dict]) -> str:
    """短名到长名的映射，写成 PowerShell 的扁平字符串数组（-t 与 -T 大小写不同，不能用哈希字面量）。"""
    parts: list[str] = []
    for r in rows:
        if r["short"]:
            parts.append(f"'{r['short']}'")
            parts.append(f"'{r['long']}'")
    if not parts:
        die(f"选项表里没有短名：{OPTIONS_GO}")
    return ", ".join(parts)


def stage_windows_install(pkg: Path) -> None:
    """按 options.go 生成 Windows 用的安装脚本，放进 Windows 包。"""
    tpl = read_text(SETUP_PS).replace("\r\n", "\n")
    if tpl.startswith("\ufeff"):
        tpl = tpl[1:]
    rows = read_options()
    fills = {
        "@OPTIONS@": option_words(rows),
        "@MODES@": option_modes(rows),
        "@BATCH@": option_batch(rows),
        "@KEYTOOLS@": option_keytools(rows),
        "@ALIAS_MAP@": option_ps_alias_map(rows),
    }
    for key in fills:
        if key not in tpl:
            die(f"安装脚本里没有 {key} 占位：{SETUP_PS}")
    body = tpl
    for key, val in fills.items():
        body = body.replace(key, val)
    for key in fills:
        if key in body:
            die(f"安装脚本里还有没替换的 {key}：{SETUP_PS}")
    with open(pkg / SETUP_PS_PKG_NAME, "w", encoding="utf-8-sig", newline="\n") as f:
        f.write(body)


def stage_linux_install(pkg: Path) -> None:
    """按 options.go 生成这一份安装脚本，放进 Linux 包。"""
    tpl = read_text(SETUP_SH).replace("\r\n", "\n")
    rows = read_options()
    fills = {
        "@OPTIONS@": option_words(rows),
        "@MODES@": option_modes(rows),
        "@BATCH@": option_batch(rows),
        "@KEYTOOLS@": option_keytools(rows),
        "@ALIAS_MAP@": option_alias_map(rows),
    }
    for key in fills:
        if key not in tpl:
            die(f"安装脚本里没有 {key} 占位：{SETUP_SH}")
    body = tpl
    for key, val in fills.items():
        body = body.replace(key, val)
    with open(pkg / SETUP_PKG_NAME, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)


def stage_pkg(pkg: Path, platform: str) -> None:
    (pkg / "config").mkdir(parents=True, exist_ok=True)
    (pkg / "docs").mkdir(parents=True, exist_ok=True)

    for f in ("README.md", "CHANGELOG.md"):
        copy_or_die(ROOT / f, pkg / f)
    for f in PKG_KEYWORDS:
        copy_or_die(CFG / f, pkg / "config" / f)
    for f in DOCS_SRC.glob("[0-9]-*.md"):
        shutil.copy2(f, pkg / "docs" / f.name)

    binname = "SSHFleet.exe" if platform == "windows" else "SSHFleet"
    shutil.copy2(OUT / binname, pkg / binname)
    # 出厂配置按平台取模板；工作区里那份 config/SSHFleet.conf 是作者本机在用的，不随包发布
    copy_or_die(CFG / PKG_PROFILE.format(platform=platform), pkg / "config" / "SSHFleet.conf")

    # Linux 包带 sh 安装脚本；Windows 包带 PowerShell 安装脚本
    if platform == "linux":
        stage_linux_install(pkg)
    elif platform == "windows":
        stage_windows_install(pkg)


def make_zip(src: Path, dst: Path) -> None:
    root = src.parent
    count = 0
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for dirpath, dirnames, filenames in os.walk(src):
            dirnames.sort()
            filenames.sort()
            arc = os.path.relpath(dirpath, root).replace(os.sep, "/")
            z.write(dirpath, arc + "/")  # 目录项先写，否则部分解压工具建不出空目录
            for fn in filenames:
                z.write(os.path.join(dirpath, fn), arc + "/" + fn)
                count += 1
    step(f"  归档 {count} 个文件（顶层目录 {src.name}/）")


def _add_tree(tar: tarfile.TarFile, path: Path, arcname: str) -> None:
    ti = tar.gettarinfo(str(path), arcname)
    ti.mode = 0o755  # 固定权限，不依赖源文件当前状态；文本文件跟着 755 无害
    if ti.isdir():
        tar.addfile(ti)
        for p in sorted(path.iterdir()):
            _add_tree(tar, p, arcname + "/" + p.name)
    else:
        with open(path, "rb") as f:
            tar.addfile(ti, f)


def make_targz(src: Path, dst: Path) -> None:
    with tarfile.open(dst, "w:gz") as tar:
        _add_tree(tar, src, src.name)


def check_size(*paths: Path) -> None:
    for p in paths:
        if not p.exists() or p.stat().st_size <= 1000:
            die(f"产物异常（不存在或过小）：{p}")


def package(go: str, version: str, ts: str) -> list[Path]:
    # 先编译再清 release：编译失败时上一次的产物还在，不必从零重来
    build_bins(go)

    if REL.exists():
        # 清空前确认 release 在工作区内：rm 一旦作用到工作区外就是不可逆的
        try:
            REL.resolve().relative_to(ROOT.resolve())
        except ValueError:
            die(f"release 目录不在工作区内，拒绝清空：{REL}")
        shutil.rmtree(REL)
    REL.mkdir(parents=True)

    made: list[Path] = []
    for plat in PLATFORMS:
        name = f"{APP_NAME}_{version}_{ts}_{plat}"
        pkg = REL / name
        step(f"[打包] 组装 release/{name} ...")
        stage_pkg(pkg, plat)
        if plat == "windows":
            dst = REL / f"{name}.zip"
            step(f"[打包] 打包 {dst.name} ...")
            make_zip(pkg, dst)
        else:
            dst = REL / f"{name}.tar.gz"
            step(f"[打包] 打包 {dst.name} ...")
            make_targz(pkg, dst)
        check_size(dst)
        made.append(dst)
    return made


# ---- 发布到远端：推 tag、建 Release、传附件 ---------------------------------
# 远端按 URL 认，不按名字认：不同机器上起过 GitHub/Gitee，也起过 github/origin。

GH_OWNER, GH_NAME = "GH-HYL", "SSHFleet"
GITEE_OWNER, GITEE_NAME = "huang-fugui-123", "sshfleet"
GH_API = f"https://api.github.com/repos/{GH_OWNER}/{GH_NAME}"
GITEE_API = f"https://gitee.com/api/v5/repos/{GITEE_OWNER}/{GITEE_NAME}"


def remote_for_host(host: str) -> str:
    for line in run(["git", "remote", "-v"]).splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[2] == "(push)" and host in parts[1]:
            return parts[0]
    return ""


def resolve_token(var: str, host: str) -> str:
    """环境变量优先，其次 ~/.git-credentials 里 https://<user>:<token>@<host> 那行的密码位。"""
    val = os.environ.get(var, "").strip()
    if val:
        return val
    f = Path.home() / ".git-credentials"
    if not f.exists():
        return ""
    for line in read_text(f).splitlines():
        line = line.strip()
        if "://" not in line or "@" not in line:
            continue
        userinfo, rest = line.split("://", 1)[1].rsplit("@", 1)
        if ":" in userinfo and rest.split("/")[0].endswith(host):
            return userinfo.split(":", 1)[1]
    return ""


def http(method: str, url: str, *, token: str = "", body: bytes | None = None,
         ctype: str = "", accept: str = "") -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("User-Agent", "SSHFleet-release")
    if accept:
        req.add_header("Accept", accept)
    if token:
        req.add_header("Authorization", f"token {token}")
    if ctype:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def as_json(raw: bytes) -> dict | list:
    try:
        return json.loads(raw.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError:
        return {}


def brief(raw: bytes) -> str:
    return raw.decode("utf-8", "replace")[:400]


def release_notes(version: str) -> str:
    """封段之后取「本次版本那一段」当 Release 正文。"""
    text = read_text(CHANGELOG).replace("\r\n", "\n")
    at = text.find(f"## [{version}]")
    if at < 0:
        die(f"CHANGELOG 里找不到 `## [{version}]` 段")
    rest = text[at:]
    m = RE_NEXT_H2.search(rest[len(f"## [{version}]"):])
    return (rest if not m else rest[: len(f"## [{version}]") + m.start()]).strip() + "\n"


def precheck_publish() -> tuple[str, str]:
    """推之前把两处都核一遍：缺远端、缺令牌都要在封段之前死。"""
    gh_remote = remote_for_host("github.com")
    ge_remote = remote_for_host("gitee.com")
    if not gh_remote:
        die("没有指向 github.com 的远端，先 git remote add")
    if not ge_remote:
        die("没有指向 gitee.com 的远端，先 git remote add")
    if not resolve_token("GITHUB_TOKEN", "github.com"):
        die("未找到 GitHub 令牌：设 GITHUB_TOKEN，或写进 ~/.git-credentials")
    if not resolve_token("GITEE_TOKEN", "gitee.com"):
        die("未找到 Gitee 令牌：设 GITEE_TOKEN，或写进 ~/.git-credentials")
    return gh_remote, ge_remote


def push_tag(version: str, gh_remote: str, ge_remote: str) -> None:
    tag = f"v{version}"
    for name in (gh_remote, ge_remote):
        step(f"[推送] git push {name} {tag} ...")
        run(["git", "push", name, tag])


def multipart(fields: dict[str, str], field: str, filename: str, data: bytes) -> tuple[bytes, str]:
    b = "SSHFleetBoundary" + uuid.uuid4().hex
    out = bytearray()
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    out += (f'--{b}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n").encode()
    out += data + f"\r\n--{b}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={b}"


def publish_github(version: str, assets: list[Path]) -> None:
    tag = f"v{version}"
    token = resolve_token("GITHUB_TOKEN", "github.com")
    accept = "application/vnd.github+json"

    step(f"[GitHub] 建 {tag} 的 Release ...")
    payload = json.dumps({"tag_name": tag, "name": tag,
                          "body": release_notes(version)}).encode()
    code, raw = http("POST", f"{GH_API}/releases", token=token, body=payload,
                     ctype="application/json", accept=accept)
    data = as_json(raw)
    rid = data.get("id") if isinstance(data, dict) else None
    if code not in (200, 201) or not rid:
        die(f"GitHub 建 Release 失败，HTTP {code}：{brief(raw)}\n"
            "      已经发过同一个 tag 的话，先在网页删掉那个 Release 再重跑。")
    step(f"[GitHub] 已建，id={rid} {data.get('html_url', '')}")

    for f in assets:
        code, raw = http("GET", f"{GH_API}/releases/{rid}/assets", token=token, accept=accept)
        names = [a.get("name") for a in as_json(raw) if isinstance(a, dict)]
        if f.name in names:
            die(f"GitHub 上已存在附件 {f.name}，本次发布终止（要替换请先在网页删掉它）")
        step(f"[GitHub] 上传 {f.name}（{f.stat().st_size / 1024 / 1024:.1f} MB）...")
        code, raw = http("POST",
                         "https://uploads.github.com/repos/"
                         f"{GH_OWNER}/{GH_NAME}/releases/{rid}/assets?name={quote(f.name)}",
                         token=token, body=f.read_bytes(),
                         ctype="application/octet-stream", accept=accept)
        if code not in (200, 201):
            die(f"上传 {f.name} 到 GitHub 失败，HTTP {code}：{brief(raw)}")
        step(f"[GitHub] 已上传 {f.name}")


def publish_gitee(version: str, assets: list[Path]) -> None:
    tag = f"v{version}"
    token = resolve_token("GITEE_TOKEN", "gitee.com")
    query = urlencode({"access_token": token})

    step(f"[Gitee] 建 {tag} 的 Release ...")
    form = urlencode({"tag_name": tag, "target_commitish": "master", "name": tag,
                      "body": release_notes(version)}).encode()
    code, raw = http("POST", f"{GITEE_API}/releases?{query}", body=form,
                     ctype="application/x-www-form-urlencoded")
    data = as_json(raw)
    rid = data.get("id") if isinstance(data, dict) else None
    if code not in (200, 201) or not rid:
        code2, raw2 = http("GET", f"{GITEE_API}/releases/tags/{tag}?{query}")
        exist = as_json(raw2)
        if isinstance(exist, dict) and exist.get("id"):
            die(f"Gitee 上已存在 {tag} 的 Release（id={exist['id']}），本次发布终止"
                "（要重发请先在网页删掉那个 Release）")
        die(f"Gitee 建 Release 失败，HTTP {code}：{brief(raw)}")
    step(f"[Gitee] 已建，id={rid}")

    for f in assets:
        code, raw = http("GET", f"{GITEE_API}/releases/{rid}?{query}")
        data = as_json(raw)
        names = [a.get("name") for a in (data.get("assets") or [])
                 if isinstance(data, dict) and isinstance(a, dict)]
        if f.name in names:
            die(f"Gitee 上已存在附件 {f.name}，本次发布终止（要替换请先在网页删掉它）")
        step(f"[Gitee] 上传 {f.name}（{f.stat().st_size / 1024 / 1024:.1f} MB）...")
        body, ctype = multipart({"access_token": token}, "file", f.name, f.read_bytes())
        code, raw = http("POST", f"{GITEE_API}/releases/{rid}/attach_files",
                         body=body, ctype=ctype)
        if code not in (200, 201):
            die(f"上传 {f.name} 到 Gitee 失败，HTTP {code}：{brief(raw)}")
        step(f"[Gitee] 已上传 {f.name}")


def publish(version: str, assets: list[Path]) -> None:
    gh_remote, ge_remote = precheck_publish()
    push_tag(version, gh_remote, ge_remote)
    publish_github(version, assets)
    publish_gitee(version, assets)


# ---- 单独跑其中一段 --------------------------------------------------------
# 菜单里的第 2、3 项走这里。老线收尾时用：封版与打 tag 在 tag 那棵树上做，
# 包也得在那棵树上编，而主线上的 CHANGELOG 已经是封好段的样子。


def top_version() -> str:
    m = RE_HEAD.search(read_text(CHANGELOG).replace("\r\n", "\n"))
    if not m:
        die("CHANGELOG 顶部没有 `## [x.y.z]` 段，先封版")
    return ".".join(m.groups())


def check_app_version(version: str) -> None:
    m = RE_APPVER.search(read_text(MAIN_GO))
    if not m:
        die("main.go 里找不到 appVersion 常量")
    if m.group(1) != version:
        die(f"版本号不一致：CHANGELOG 是 {version}，main.go 是 {m.group(1)}（规范要求两处同步）")


def collect_assets(version: str) -> list[Path]:
    made: list[Path] = []
    for pat in (f"{APP_NAME}_{version}_*_windows.zip",
                f"{APP_NAME}_{version}_*_linux.tar.gz"):
        hits = sorted(REL.glob(pat))
        if not hits:
            die(f"release/ 下没有 {pat}，先打包")
        made.append(hits[-1])
    return made


# ---- 交互 ------------------------------------------------------------------


# 档位怎么选（原先写在规范「四·2」里，随版本号规则一起搬到这里，规范里不再重复）：
#   只问一句——升级之后，使用者拿着他原来的配置、原来的命令，还能不能照旧跑起来？
#   判的是使用者的东西（配置文件、命令行参数、脚本／清单），改代码内部结构不算。
#   算：删掉或改名一个选项／配置字段；配置里新增必填字段；某字段取值语义变了；
#       默认行为变了、旧命令跑出不同结果；规则文件改名或换了查找位置；
#       输出结构变了而使用者的脚本要解析它；目录／文件名改了而他写进了自己的脚本。
#   不算：内部重构、包结构调整、函数改名；新增选项或新增可选配置字段；
#       只改报错文案、日志措辞、界面排版；修 bug 而修的是错的行为；补文档。
#   拿不准按不兼容算——多抬一次主版本只是号大一点，漏抬一次则使用者的东西坏了没提示。
def choose_tier(base: tuple[int, int, int]) -> int:
    b = ".".join(map(str, base))
    print(f"\n最近发布：v{b}")
    print("这次是什么档位？")
    for i, (label, desc) in enumerate([
        ("修订  ", "只有修正"),
        ("次版本", "有新增"),
        ("主版本", "不兼容：老的配置或命令跑不起来了"),
    ], start=1):
        n = ".".join(map(str, bump(base, i)))
        print(f"  {i}) {label} → {n}   {desc}")
    s = input("> ").strip()
    if s not in ("1", "2", "3"):
        die(f"没看懂这个档位：{s}")
    return int(s)


def ask_mode() -> str:
    """第一问：这一轮做到哪一步。返回 1/2/3。"""
    while True:
        print("\n这一轮做到哪一步？")
        print("  1) 定版并发布   封段、改号、提交、打 tag、打包，推两个远端并建 Release")
        print(f"  2) 只打包       编译 + 在 release/ 出两只 {DEV_SUFFIX} 快照包，不碰仓库")
        print("  3) 只发布       用 release/ 里已有的正式包，推 tag、建两个 Release")
        print("  0) 看完整说明")
        s = input("> ").strip()
        if s == "0":
            print("\n" + (__doc__ or ""))
            continue
        if s in ("1", "2", "3"):
            return s
        die(f"没看懂这个选项：{s}")


def ask_simulate() -> bool:
    """定版并发布之前：先演一遍，还是真做。"""
    print("\n1) 先演一遍（只打印将要做什么，不改文件、不碰仓库）")
    print("2) 真做")
    s = input("> ").strip()
    if s not in ("1", "2"):
        die(f"没看懂这个选项：{s}")
    return s == "1"


def run_pack_only() -> None:
    """只打包：编译 + 出两只快照包，不带任何仓库动作。"""
    ver = top_version()
    check_app_version(ver)
    go = pick_go()
    made = package(go, f"{ver}{DEV_SUFFIX}", datetime.now().strftime(TS_FMT))
    print(f"\n打包完成（{REL}）：")
    for p in made:
        print(f"  {p.name}  {p.stat().st_size / 1024 / 1024:.1f} MB")
    print(f"[完成] 快照包 v{ver}{DEV_SUFFIX}：没提交、没打 tag、没推")


def run_publish_only() -> None:
    """只发布：取顶部号与 release/ 里已有的正式包，推 tag、建两个 Release。"""
    ver = top_version()
    assets = collect_assets(ver)
    step(f"发布 v{ver}，附件：{', '.join(a.name for a in assets)}")
    publish(ver, assets)


def run_release(dry: bool) -> None:
    """定版并发布：封段 → 改号 → 提交打 tag → 打包 → 推 tag → 建两个 Release。"""
    base, undone, days = read_state()
    items = len(RE_ITEM.findall(undone))
    if items == 0 and not dry:
        if undone.strip():
            die("`## 未发布` 区里有内容，但没有一条以 `- ` 开头的条目。\n"
                "      写法：`### yyyy-MM-dd` 单独一行写日期，条目一律以 `- ` 开头。")
        die("`## 未发布` 区里没有条目，没东西可发")

    precheck()
    go = pick_go() if not dry else "go"

    span = f"，覆盖 {len(days)} 天" if days else ""
    print(f"\n未发布区：{items} 条{span}")
    if not dry:
        precheck_publish()  # 缺远端、缺令牌要在封段之前死，别发出半个版
    tier = choose_tier(base)

    a, b, c = bump(base, tier)
    version = f"{a}.{b}.{c}"
    today = datetime.now().strftime("%Y-%m-%d")

    print(f"\n将发布 v{version} —— 回车执行，其他任意键取消")
    if input("> ").strip() != "":
        print("已取消，什么都没改。")
        return

    if dry:
        gh_remote = remote_for_host("github.com") or "<未配>"
        ge_remote = remote_for_host("gitee.com") or "<未配>"
        gh_token = "已获取" if resolve_token("GITHUB_TOKEN", "github.com") else "未找到"
        ge_token = "已获取" if resolve_token("GITEE_TOKEN", "gitee.com") else "未找到"
        print("\n[演一遍] 只演不练，以下动作未执行：")
        print(f"  封段：## 未发布 → ## [{version}] - {today}，并在其上插入新的 ## 未发布")
        print(f"  改号：main.go 的 appVersion → {version}")
        print(f"  提交：chore(发布): 定版 {version}")
        print(f"  打 tag：v{version}")
        print(f"  打包：release/{APP_NAME}_{version}_<时间戳>_windows.zip / _linux.tar.gz")
        print(f"  推 tag：git push {gh_remote} v{version}；git push {ge_remote} v{version}")
        print(f"  建 Release：GitHub（令牌{gh_token}）与 Gitee（令牌{ge_token}），正文取 CHANGELOG 本版那段")
        print("  传附件：上面打出来的两只包")
        return

    ts = datetime.now().strftime(TS_FMT)

    seal_changelog(version, today)
    set_app_version(version)
    commit_and_tag(version)
    step(f"\n[完成] 已提交并打 tag v{version}")

    made = package(go, version, ts)

    step("")
    publish(version, made)

    print(f"\n全部完成，发布产物（{REL}）：")
    for p in made:
        print(f"  {p.name}  {p.stat().st_size / 1024 / 1024:.1f} MB")
    print(f"[完成] {version} 已推 tag、两个远端都已建 Release 并传附件")


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

    # 不收参数：老习惯敲 --pack-only / --dry-run 的，这句直接指回菜单，免得它干等输入。
    if len(sys.argv) > 1:
        die("这个脚本不收参数：直接跑起来，按屏幕上的 1/2/3 选。")

    mode = ask_mode()
    if mode == "2":
        run_pack_only()
    elif mode == "3":
        run_publish_only()
    else:
        run_release(ask_simulate())


if __name__ == "__main__":
    main()
