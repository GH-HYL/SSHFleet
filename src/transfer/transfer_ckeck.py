import os
import subprocess
from fabric import Connection
from typing import Dict, Any
from posixpath import join as posix_join
from invoke.exceptions import UnexpectedExit


def check_path_exists(conn: Connection, path: str, use_sudo: bool) -> bool:
    """检查路径是否存在"""
    command_check_exists = f"test -e {path}"
    try:
        conn.sudo(command_check_exists, hide=True) if use_sudo else conn.run(command_check_exists, hide=True)
        return True
    except UnexpectedExit:
        return False


def check_path_free_and_writable_recursive(conn: Connection, remote_path: str, use_sudo: bool, total_size: int, result: Dict[str, Any]) -> None:
    """
    递归检查路径的可写性，直到找到存在的父目录
    
    从目标路径开始，逐级向上查找存在的父目录，检查其可写性和磁盘空间
    """
    
    current_path = remote_path.rstrip('/')
    
    while current_path:
        # 检查当前路径是否存在
        if check_path_exists(conn, current_path, use_sudo):
            # 路径存在，检查磁盘空间
            check_disk_space(conn, current_path, total_size, use_sudo, result)
            # 路径存在，检查可写性
            result["disk_free1"] = check_single_path_writable(conn, current_path, use_sudo, result)
            return
        current_path = os.path.dirname(current_path)

def check_disk_space(conn: Connection, current_path: str, total_size: int, use_sudo: bool, result: Dict[str, Any]) -> int:
    """
    检查远程路径所在磁盘的剩余空间(KB)
    """

    cmd = f"df -k --output=avail {current_path} | tail -n 1"
    try:
        disk_free = conn.sudo(cmd, hide=True) if use_sudo else conn.run(cmd, hide=True)
    except UnexpectedExit:
        raise Exception(f"无法获取路径 {current_path} 的磁盘空间信息")
    try:
        disk_free = int(disk_free.stdout.strip())
    except ValueError:
        raise Exception(f"无法解析路径 {current_path} 的磁盘空间信息")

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
            conn.sudo(f"touch {test_file}", hide=True, warn=True)
        else:
            conn.run(f"touch {test_file}", hide=True, warn=True)
        result["check_str"].append(f"路径可写，当前路径: {current_path}")
    except Exception as e:
        raise Exception(f"创建测试文件 {test_file} 失败: {str(e)}")

    # 清理测试文件
    try:
        if use_sudo:
            conn.sudo(f"rm -f {test_file}", hide=True, warn=True)
        else:
            conn.run(f"rm -f {test_file}", hide=True, warn=True)
        result["check_str"].append(f"测试文件 {test_file} 已成功删除")
    except Exception as e:
        raise Exception(f"清理测试文件 {test_file} 失败: {str(e)}")
        
    return

def check_remote_conflicts(conn: Connection, remote_path: str, local_path: str, use_sudo: bool, result: Dict[str, Any]) -> None:
    """检查远程路径是否存在冲突"""
    # 检查远程路径是否存在
    if check_path_exists(conn, remote_path, use_sudo):
        # 路径存在，检查是否为文件
        if os.path.isfile(local_path):
            # 本地为文件，检查远程是否也为文件
            if check_path_exists(conn, remote_path, use_sudo):
                raise Exception(f"远程路径 {remote_path} 已存在文件，上传将覆盖现有文件")
        else:
            # 本地为文件夹，检查远程是否也为文件夹
            if not check_path_exists(conn, remote_path, use_sudo):
                raise Exception(f"远程路径 {remote_path} 不存在，上传将创建新文件夹")

def perform_pre_checks(conn: Connection, remote_path: str, local_path: str, total_size: int, use_sudo: bool, result: Dict[str, Any]) -> None:
    """执行所有预检查"""

    # 初始化check_stdout
    result["check_str"] = []
    
    # 检查远程路径磁盘空间和可写性
    check_path_free_and_writable_recursive(conn, remote_path, use_sudo, total_size, result)

    # 检查远程路径是否存在
    if check_path_exists(conn, remote_path, use_sudo):
        result["check_str"].append('远程路径存在，可以上传')
    else:
        try:
            conn.sudo(f"mkdir -p {remote_path}", hide=True) if use_sudo else conn.run(f"mkdir -p {remote_path}", hide=True)
            result["check_str"].append('远程路径不存在，已自动创建')
        except Exception as e:
            raise Exception(f'创建远程路径{remote_path}失败: {str(e)}')
    
    # 检查路径（含文件或文件夹名）是否存在,如果是文件夹,则检查文件夹是否存在,如果是文件,则检查文件是否存在
    check_remote_path = posix_join(remote_path.rstrip('/'), os.path.basename(local_path))
    # 检查上传文件（夹）是否重名
    if check_path_exists(conn,check_remote_path,use_sudo):
        raise Exception("上传文件（夹）重名")
    else:
        result["check_str"].append('上传文件（夹）不重名，可以直接上传')
        
    result["check_bool"] = True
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

def check_unix_os(conn: Connection) -> bool:
    """
    检查远程操作系统是否为Unix-like
    Args:
        conn: 已建立的连接
    Returns:
        bool: 是否为Unix-like操作系统
    """
    try:
        conn.run("uname -s", hide=True)
        return True
    except UnexpectedExit as e:
        raise Exception("无法确定远程操作系统类型: " + str(e))

def check_rsync_available() -> bool:
    """检查本地系统是否有rsync工具"""
    try:
        subprocess.run(["rsync", "--version"], capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False