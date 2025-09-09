
# -*- coding: utf-8 -*-
# SSHexec 传输工具文件

# 系统或第三方模块
import os
import signal
from venv import logger
from typing import Dict, Any

# 自定义模块
from src import config
import src.utils as utils

# 全局中断标志
transfer_interrupted = False 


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
    功能：
        创建目录
    
    参数：
        conn: asyncssh连接对象
        dir: 目录路径
        use_sudo: 是否使用sudo权限
    
    返回：
        bool: 创建目录是否成功
    """

    mkdir_command = f"mkdir -p {dir}"
    try:
        if use_sudo:
            mkdir_result = conn.sudo(mkdir_command, hide=True)
        else:
            mkdir_result = conn.run(mkdir_command, hide=True)
        if mkdir_result.ok:
            logger.info(f'创建目录成功 {dir}')
            return True
    except Exception as e:
        logger.error(f'创建目录失败 {dir}：{str(e)}')
        raise Exception(f"创建目录失败")
        


def initialize_result_dict(node_info: Dict[str, Any], args: Any, upload: bool = False, download: bool = False) -> Dict[str, Any]:
    """初始化结果字典"""
    result = {
        "ip": node_info.get("ip"),
        "connect_bool": None,
        "exit_bool": None,
        "result_category": None,
        "thread_cost_time": 0.000,
        "disk_free1": None,
        "disk_free2": None,
        "upload_local": args.u if upload else None,
        "upload_remote": args.p if upload else None,
        "download_loacl": args.p if download else None,
        "download_remote": args.d if download else None,
        "thread_start_time": None,
        "thread_end_time": None,
        "port": node_info.get("port"),
        "user": node_info.get("user"),
        "password": node_info.get("password"),
        "connect_timeout": args.conntime,
        "transfer_timeout": args.t,
    }
    if upload:
        del result["download_loacl"]
        del result["download_remote"]
    elif download:
        del result["disk_free1"]
        del result["disk_free2"]
        del result["upload_local"]
        del result["upload_remote"]
    else:
        utils.print_error_informantion_and_exit("initialize_result_dict", f"参数错误,请联系开发者检查args.u（upload）和.args.d（download）值的有效性，当前值：{args.u}{upload},{args.d}{download}")

    return result


def handle_interrupt(signum, frame):
    """全局中断信号处理器"""
    global transfer_interrupted
    if not transfer_interrupted:
        transfer_interrupted = True
        # 关键一步：立即屏蔽后续所有Ctrl+C
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        logger.warning("收到中断信号，正在停止任务...")
        print(f"{config.COLOR_RED}收到中断信号，正在停止任务...{config.COLOR_RESET}")





