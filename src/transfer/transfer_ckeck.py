import os
import subprocess
from unittest import result
from fabric import Connection
from typing import Dict, Any
from posixpath import join as posix_join
from invoke.exceptions import UnexpectedExit


def check_path_exists(conn: Connection, path: str, use_sudo: bool, result: Dict[str, Any]) -> bool:
    """检查路径是否存在"""
    command_check_exists = f"test -e {path}"
    try:
        conn.sudo(command_check_exists, hide=True) if use_sudo else conn.run(command_check_exists, hide=True)
        result["check_str"].append(f"路径存在，当前路径: {path}")
        return True
    except UnexpectedExit:
        result["check_str"].append(f"路径不存在，当前路径: {path}")
        return False


def check_disk_space(conn: Connection, current_path: str, total_size: int, use_sudo: bool, result: Dict[str, Any]) -> int:
    """
    检查远程路径所在磁盘的剩余空间(KB)
    """

    df_command = f"df -k --output=avail {current_path} | tail -n 1"
    try:
        disk_free = conn.sudo(df_command, hide=True) if use_sudo else conn.run(df_command, hide=True)
        result["check_str"].append(f"路径 {current_path} 的磁盘空间信息: {disk_free.stdout.strip()}")
    except UnexpectedExit:
        raise Exception(f"无法获取路径 {current_path} 的磁盘空间信息")
    
    disk_free = int(disk_free.stdout.strip())

    if disk_free < total_size / 1024:  # 转换为KB比较
        raise Exception("远程路径磁盘空间不足")
    else:
        result["check_str"].append(f'远程路径磁盘空间充足,当前路径: {current_path}')

    return disk_free

def check_single_path_writable(conn: Connection, current_path: str, use_sudo: bool, result: Dict[str, Any]) -> None:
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
            check_write = conn.sudo(f"touch {test_file}", hide=True, warn=True)
        else:
            check_write = conn.run(f"touch {test_file}", hide=True, warn=True)
        result["check_str"].append(f"路径可写，当前路径: {current_path}")
    except UnexpectedExit:
        raise Exception(f"创建测试文件 {test_file} 失败: {check_write.stderr}")

    # 清理测试文件
    try:
        if use_sudo:
            clear_test = conn.sudo(f"rm -f {test_file}", hide=True, warn=True)
        else:
            clear_test = conn.run(f"rm -f {test_file}", hide=True, warn=True)
        result["check_str"].append(f"测试文件 {test_file} 已成功删除")
    except UnexpectedExit:
        raise Exception(f"清理测试文件 {test_file} 失败: {clear_test.stderr}")
        
    return


def perform_pre_checks(conn: Connection, remote_path: str, local_path: str, total_size: int, use_sudo: bool, result: Dict[str, Any]) -> None:
    """执行所有预检查"""

    
    # 检查远程路径磁盘空间和可写性
    current_path = remote_path.rstrip('/')
    
    while current_path:
        # 检查当前路径是否存在
        if check_path_exists(conn, current_path, use_sudo, result):
            # 检查远程路径磁盘空间
            result["disk_free1"] = check_disk_space(conn, current_path, total_size, use_sudo, result)
            # 检查远程路径磁盘可写性
            check_single_path_writable(conn, current_path, use_sudo, result)
            return
        current_path = os.path.dirname(current_path)

    result["check_str"].append('预检查全部通过')


def check_remote_command(conn: Connection, use_sudo: bool = False) -> bool:
    """
    检查远程命令是否可用
    Args:
        conn: 已建立的连接
        use_sudo: 是否使用sudo
    Returns:
        bool: 命令是否可用
    """
    try:
        if use_sudo:
            conn.sudo(f"rsync --version", hide=True)
        else:
            conn.run(f"rsync --version", hide=True)
        return True
    except UnexpectedExit:
        return False

def check_unix_os(conn: Connection, result: Dict[str, Any]) -> bool:
    """
    检查远程操作系统是否为Unix-like
    Args:
        conn: 已建立的连接
    Returns:
        bool: 是否为Unix-like操作系统
    """
    try:
        # 首选检查 uname
        conn.run("uname -s", hide=True)
        result["check_str"].append("操作系统为Unix系统")
        return True
    except UnexpectedExit:
        result["check_str"].append("uname -s 识别系统失败")
        try:
            # 备用检查根目录结构
            conn.run("test -d /bin && test -d /usr", hide=True)
            result["check_str"].append("操作系统为Unix系统")
            return True
        except UnexpectedExit:
            return False

def check_rsync_available() -> bool:
    """检查本地系统是否有rsync工具"""
    try:
        subprocess.run(["rsync", "--version"], capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False