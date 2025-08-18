# -*- coding: utf-8 -*-
# SSHexec 检查文件

# 系统模块导入
import os
import sys
import paramiko


from importlib.metadata import version

# 自定义模块导入
from core.sshexec_config import (
    DEFAULT_SUDO_MODE,
    DEFAULT_TIMEOUT_CONNECT,
    DEFAULT_TIMEOUT_CMD,
    DEFAULT_TIMEOUT_UPLOAD,
    DEFAULT_TIMEOUT_CLEANUP,
    DEFAULT_TIMEOUT_DOWNLOAD,
    DEFAULT_DOWNLOAD_NUMBERS,
    DEFAULT_PORT,
    DEFAULT_USER,
    DEFAULT_PASSWORD
)

# 颜色
COLOR_GREEN = "\033[32m"                # 绿色
COLOR_RED = "\033[31m"                  # 红色
COLOR_CYAN = "\033[36m"                 # 青色
COLOR_YELLOW = "\033[33m"               # 黄色
COLOR_RESET = "\033[0m"                 # 重置颜色


def check_configs():
    """检查配置文件的有效性"""

    if DEFAULT_SUDO_MODE not in ['direct', 'sudo']:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_SUDO_MODE'执行权限默认值必须是'direct'或'sudo'，当前值：'{DEFAULT_SUDO_MODE}'", file=sys.stderr)
        sys.exit(1)

    timeout_values = [
        DEFAULT_TIMEOUT_CONNECT,
        DEFAULT_TIMEOUT_CMD,
        DEFAULT_TIMEOUT_UPLOAD,
        DEFAULT_TIMEOUT_CLEANUP,
        DEFAULT_TIMEOUT_DOWNLOAD,
    ]
    for timeout_values in [DEFAULT_TIMEOUT_CONNECT, DEFAULT_TIMEOUT_CMD, DEFAULT_TIMEOUT_UPLOAD, DEFAULT_TIMEOUT_CLEANUP, DEFAULT_TIMEOUT_DOWNLOAD]:
        if not isinstance(timeout_values, int) or timeout_values <= 0:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 等待超时默认值必须是正整数（单位：秒），存在错误配置数值：'{timeout_values}'", file=sys.stderr)
            sys.exit(1)

    if not isinstance(DEFAULT_DOWNLOAD_NUMBERS, int) or DEFAULT_DOWNLOAD_NUMBERS <= 0:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_DOWNLOAD_NUMBERS'下载并发线程默认值必须是正整数，当前值：'{DEFAULT_DOWNLOAD_NUMBERS}'", file=sys.stderr)
        sys.exit(1)

    if not isinstance(DEFAULT_PORT, int) or not (1 <= DEFAULT_PORT <= 65535):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_PORT'CSV文件默认端口必须是正整数，且范围在1-65535之间，当前值：'{DEFAULT_PORT}'", file=sys.stderr)
        sys.exit(1)

    if not isinstance(DEFAULT_USER, str) or not DEFAULT_USER:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_USER'CSV文件默认用户名必须是非空字符串，当前值：'{DEFAULT_USER}'", file=sys.stderr)
        sys.exit(1)

    if not isinstance(DEFAULT_PASSWORD, str):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_PASSWORD'CSV文件默认密码必须是字符串格式（base64编码后的字符串），当前值类型：'{type(DEFAULT_PASSWORD).__name__}'", file=sys.stderr)
        sys.exit(1)


def check_dependencies():
    """检查系统环境依赖"""

    if not hasattr(paramiko, "SSHClient"):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_dependencies]{COLOR_RESET} 未检测到 Paramiko 库，请安装后重试", file=sys.stderr)
        sys.exit(1)

    min_version = (3, 8)  
    if sys.version_info < min_version:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_dependencies]{COLOR_RESET} Python 版本过低 (需要 >= {'.'.join(map(str, min_version))})，当前版本: {'.'.join(map(str, sys.version_info[:3]))}", file=sys.stderr)
        sys.exit(1)

    required_versions = {'paramiko': '2.7.1'}
    for package, min_version in required_versions.items():
        installed_version = version(package)
        if tuple(map(int, installed_version.split('.'))) < tuple(map(int, min_version.split('.'))):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_dependencies]{COLOR_RESET} {package} 版本过低 (需要 >= {min_version})，当前版本: {installed_version}", file=sys.stderr)
            sys.exit(1)

def check_arguments(args):
    '''检查命令行参数的有效性'''

    # windows路径兼容处理
    if args.s:
        args.s = args.s.replace("\\", "/")
    if args.f:
        args.f = args.f.replace("\\", "/")

    # -z 参数需要单独使用，与所有其他参数互斥
    if args.z:
        if len(sys.argv) > 2:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -z 模式不能与其他参数一起使用", file=sys.stderr)
            sys.exit(1)

    # 检查互斥参数
    lock_args = [args.c, args.s, args.d, args.z]
    if sum(1 for arg in lock_args if arg) != 1:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} 必须指定且只能指定一个执行模式参数：-c、-s、-d 或 -z", file=sys.stderr)
        sys.exit(1)

    # -m 参数检查
    if args.m:
        if args.m not in ['direct', 'sudo']:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -m 参数必须是 'direct' 或 'sudo'，当前值：{args.m}", file=sys.stderr)

    # -c 参数检查
    if args.c:
        if not args.c.strip():
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -c 参数不能为空，请提供要执行的命令", file=sys.stderr)
            sys.exit(1)

    # -s 参数检查
    if args.s:
        if not os.path.isfile(args.s):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -s 参数指定的脚本文件不存在或不是文件：{args.s}", file=sys.stderr)
            sys.exit(1)

    # -f 参数检查
    if args.f:
        if not os.path.isfile(args.f) :
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -f 参数指定的 CSV 文件不存在或不是文件：{args.f}", file=sys.stderr)
            sys.exit(1)


    # -p 参数检查
    if args.p:
        if not os.path.exists(args.p):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -p 参数指定的上传文件或目录不存在：{args.p}", file=sys.stderr)
            sys.exit(1)


    # -d 参数检查
    if args.d:
        if not args.d.startswith('/'):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -d 参数必须是远程绝对路径，当前值：{args.d}", file=sys.stderr)
            sys.exit(1)

    # -t 参数检查
    if args.t:
        try:
            connect_timeout, cmd_timeout, upload_timeout = map(int, args.t.split('-'))
            if connect_timeout <= 0 or cmd_timeout <= 0 or upload_timeout <= 0:
                raise ValueError("超时时间必须是正整数")
        except ValueError as e:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -t 参数格式错误，必须是 '连接超时-命令执行超时-上传超时' 格式的正整数，当前值：{args.t}", file=sys.stderr)
            sys.exit(1)

    # -n 参数检查
    if args.n is not None:
        if args.n < 0:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -n 参数必须是非负整数，当前值：{args.n}", file=sys.stderr)
            sys.exit(1)

    # --disinteractive 参数检查
    if args.disinteractive:
        if args.z:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} --disinteractive 参数不能与 -z 一起使用", file=sys.stderr)
            sys.exit(1)
