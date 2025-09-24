# -*- coding: utf-8 -*-
# SSHexec 检查文件

# 系统或第三方模块
import os
from loguru import logger
from fabric import Connection
from typing import Dict, Any
from posixpath import join as posix_join
from invoke.exceptions import UnexpectedExit

# 自定义模块
import src.transfer.transfer_utils as transfer_utils

def check_path_exists(conn: Connection, path: str, use_sudo: bool) -> bool:
    """检查路径是否存在"""
    command_check_exists = f"test -e {path}"
    try:
        conn.sudo(command_check_exists, hide=True) if use_sudo else conn.run(command_check_exists, hide=True)
        logger.info(f"路径存在，当前路径: {path}")
        return True
    except UnexpectedExit:
        logger.warning(f"路径不存在，当前路径: {path}")
        return False


def check_disk_space(conn: Connection, current_path: str, original_size: int, use_sudo: bool) -> int:
    """
    检查远程路径所在磁盘的剩余空间(KB)
    """

    df_command = f"df -k --output=avail {current_path} | tail -n 1"
    try:
        disk_free = conn.sudo(df_command, hide=True) if use_sudo else conn.run(df_command, hide=True)
        logger.info(f"路径 {current_path} 磁盘空间充足")
    except UnexpectedExit:
        logger.error(f"无法获取路径 {current_path} 的磁盘空间信息")
        raise Exception(f"无法获取磁盘空间信息")
    
    disk_free = int(disk_free.stdout.strip())

    if disk_free < original_size / 1024:  # 转换为KB比较
        logger.error(f"远程路径磁盘空间不足,当前路径: {current_path}")
        raise Exception("远程路径磁盘空间不足")

    return disk_free


def check_single_path_writable(conn: Connection, current_path: str, use_sudo: bool) -> None:
    """
    检查单个路径的可写性
    """
    
    # 检查可写性（创建测试文件）
    import random
    import string
    random_str = ''.join(random.choices(string.ascii_lowercase + string.digits, k=12))
    test_file = posix_join(current_path, f".write_test_{random_str}")
    
    # 检查路径是否可写
    try:
        if use_sudo:
            conn.sudo(f"touch {test_file}", hide=True, warn=True)
        else:
            conn.run(f"touch {test_file}", hide=True, warn=True)
        logger.info(f"路径可写，当前路径: {current_path}")
    except UnexpectedExit as e:
        logger.error(f"创建测试文件失败 {test_file} : {e}")
        raise Exception(f"创建测试文件失败")

    finally:
    # 清理测试文件
        try:
            if use_sudo:
                conn.sudo(f"rm -f {test_file}", hide=True, warn=True)
            else:
                conn.run(f"rm -f {test_file}", hide=True, warn=True)
            logger.info(f"测试文件已成功删除 {test_file}")
        except UnexpectedExit as e:
            logger.error(f"清理测试文件失败 {test_file}: {e}")
            raise Exception(f"清理测试文件失败")


def perform_pre_checks(conn: Connection, remote_path: str, original_size: int, use_sudo: bool, result: Dict[str, Any]) -> None:
    """执行所有预检查"""

    current_path = remote_path.rstrip('/')
    
    while current_path:
        logger.debug(f"当前路径: {current_path}")
        # 检查当前路径是否存在
        if check_path_exists(conn, current_path, use_sudo):
            logger.debug(f"当前路径存在")
            # 检查远程路径磁盘空间
            result["disk_free"] = check_disk_space(conn, current_path, original_size, use_sudo)
            logger.info(f"可用磁盘空间: {result['disk_free']} KB")
            # 检查远程路径磁盘可写性
            check_single_path_writable(conn, current_path, use_sudo)
            logger.info(f"当前路径磁盘可写")
            return 
        current_path = os.path.dirname(current_path)
        logger.debug(f"返回上一级路径")
    logger.error(f"无法找到可写路径")
    raise Exception("无法找到可写路径")


def check_unix_os(conn: Connection) -> bool:
    """
    检查远程操作系统是否为Unix-like
    Args:
        conn: 已建立的连接
    Returns:
        bool: 是否为Unix-like操作系统
    """
    # 首选检查 uname
    try:
        os_result = conn.run("uname -s", hide=True)
        os_result_str = os_result.stdout.strip().lower() if os_result.stdout else ""
        logger.info(f"uname -s 返回信息：{os_result_str}")
        if 'linux' in os_result_str or 'bsd' in os_result_str:
            logger.info("Unix操作系统检查通过")
            return True
        else:
            logger.warning("Unix操作系统检查未通过，停止本次传输任务")
            raise Exception("非Unix系统")
    except UnexpectedExit as e:
        logger.info(f"uname -s 返回信息：{e}")
        logger.error("uname -s 命令执行异常")
        raise Exception(str(e))
