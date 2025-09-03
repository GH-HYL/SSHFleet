
# -*- coding: utf-8 -*-
# SSHexec 传输工具文件

# 系统或第三方模块
import os
import signal
from venv import logger

def handle_interrupt(signum, frame):
    """全局中断信号处理器"""
    global interrupted
    interrupted = True
    logger.info("检测到Ctrl+C中断信号，正在处理后续资源回收")
    print("\033[91m检测到Ctrl+C中断信号，正在处理后续资源回收\033[0m")

def register_interrupt_handler():
    """注册中断信号处理器"""
    signal.signal(signal.SIGINT, handle_interrupt)

def calculate_local_size(path: str) -> int:
    """
    计算本地文件/目录的总大小(字节)，跳过符号链接和无权限文件。
    注意：不处理快捷方式（.lnk）和硬链接去重。
    """
    try:
        path = os.path.abspath(os.path.normpath(path))  # 标准化路径
        if os.path.isfile(path):
            return os.path.getsize(path)
        elif os.path.isdir(path):
            total = 0
            with os.scandir(path) as entries:
                for entry in entries:
                    try:
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat().st_size
                        elif entry.is_dir(follow_symlinks=False):
                            total += calculate_local_size(entry.path)  # 递归处理子目录
                    except (PermissionError, OSError):
                        continue
            return total
    except (PermissionError, OSError):
        pass
    return 0

def chmod_chown_remote_files(conn, dir, user):
    """
    统一修改权限和所有者
    """

    chmod_command = f'chmod -R 755 {dir}'
    if conn.run(chmod_command, hide=True).ok:
        logger.info(f'修改权限成功 {dir}')
    else:
        logger.error(f'修改权限失败 {dir}')

    chown_command = f'chown -R {user} {dir}'
    if conn.run(chown_command, hide=True).ok:
        logger.info(f'修改所有者成功 {dir}')
    else:
        logger.error(f'修改所有者失败 {dir}')

    return

def create_dir(conn, dir, use_sudo):
    """
    创建目录
    """

    mkdir_command = f"mkdir -p {dir}"
    try:
        if use_sudo:
            conn.sudo(mkdir_command, hide=True)
        else:
            conn.run(mkdir_command, hide=True)
        logger.info(f'创建目录成功 {dir}')
    except Exception as e:
        logger.error(f'创建目录失败 {dir}：{str(e)}')
        raise Exception(f"创建目录失败")










