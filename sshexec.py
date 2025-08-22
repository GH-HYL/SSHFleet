# -*- coding: utf-8 -*-
# SSHexec 主程序

# 项目目录/
# ├── sshexec.py                # 主程序
# └── src/                      # 源代码文件夹
#     ├── core/                 # 核心代码文件夹
#     │   ├── procedural.py     # 面向过程核心文件
#     │   └── object.py         # 面向对象核心文件
#     ├── utils.py              # 通用文件  
#     ├── check.py              # 检查文件
#     ├── class.py              # 类文件
#     ├── config.py             # 配置文件
#     ├── download.py           # 下载文件
#     ├── tools.py              # 工具文件
#     ├── upload.py             # 裂变上传文件  
#     └── rules.py              # 警告规则文件

from asyncio import runners
import paramiko
import os
import shutil
import sys
import io
import platform
import posixpath
import re
import tarfile
import shlex
import socket
import time
import traceback
import getpass
import signal
import threading
from typing import Optional
from datetime import datetime
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

# 源代码模块导入
from src.core import parse_args, core_read_nodeinfos, core_create_ssh_execution_attribute

from src.utils import utils_zip_latest_history, utils_arguments_confirm, utils_create_latest_log_symlink

from src.check import check_all

from src.config import TOOL_NAME, DEFAULT_SUDO_MODE, DEFAULT_TIMEOUT_CONNECT, DEFAULT_TIMEOUT_CMD
from src.config import COLOR_GREEN, COLOR_RED, COLOR_CYAN, COLOR_YELLOW, COLOR_RESET



# aaaaa 定位注释，无视即可
def main():
    '''主程序入口'''


    # 执行解析命令行参数
    try:
        args = parse_args()
        
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:main]{COLOR_RESET} 解析命令行参数失败: {str(e)}", file=sys.stderr) 
        sys.exit(1)

    # 执行打包历史记录
    if args.z:
        try:
            utils_zip_latest_history(args)
        except Exception as e:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:main]{COLOR_RESET} 打包历史记录失败: {str(e)}", file=sys.stderr)
            sys.exit(1)
            
    # 执行全量检查函数（n个）
    try:
        check_all(args)
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:main]{COLOR_RESET} 检查函数执行失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 读取节点信息
    try:
        nodesinfos = core_read_nodeinfos(args.f)
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:main]{COLOR_RESET} 读取节点信息失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 参数信息确认
    try:
        utils_arguments_confirm(args,nodesinfos)
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:main]{COLOR_RESET} 参数信息确认失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 实例化对象
    try:
        runners=core_create_ssh_execution_attribute(args,nodesinfos)
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:main]{COLOR_RESET} 实例化对象失败: {str(e)}", file=sys.stderr)
        sys.exit(1)



if __name__ == "__main__":
    main()


