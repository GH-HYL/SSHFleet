
# -*- coding: utf-8 -*-
# SSHexec 传输工具文件

# 系统或第三方模块
import os
import signal
import tempfile
import tarfile
from typing import Tuple, Optional
from loguru import logger
from typing import Dict, Any
from fabric import Connection, Config

# 自定义模块
from src import config
import src.utils as utils

# 全局中断标志
transfer_interrupted = False 


def create_ssh_connection(node_info: Dict[str, Any], args: Any) -> Connection:
    """
    功能：
        创建SSH连接对象 - 适配Fabric 3.x版本

    参数：
        node_info: 节点信息字典，包含ip/port/user/password等
        args: 命令行参数对象
    
    返回：
        fabric.Connection对象
    """

    # 准备连接参数 - 只保留必要的参数
    connect_kwargs = {
        "timeout": getattr(args, 'conntime', 5),  # TCP连接超时
        "auth_timeout": 5,  # SSH认证超时
        "banner_timeout": 5,  # SSH banner接收超时
    }

    # 添加认证信息
    if args.k:
        # 密钥认证
        connect_kwargs.update({
            "key_filename": args.k,
            "look_for_keys": True,
            "allow_agent": True,
        })
    else:
        # 密码认证
        connect_kwargs.update({
            "password": node_info["password"],
            "look_for_keys": False,
            "allow_agent": False,
        })

    # 创建连接对象
    try:
        conn = Connection(
            host=node_info["ip"],
            port=node_info["port"],
            user=node_info["user"],
            connect_kwargs=connect_kwargs,
        )

        logger.info(f"创建SSH连接成功: {node_info['ip']}:{node_info['port']} 账号：{node_info['user']}")
        return conn
    except Exception as e:
        logger.error(f"创建SSH连接失败 {node_info['ip']}:{node_info['port']} 账号：{node_info['user']} 异常信息：\n异常类型: {type(e)} \n异常参数: {e.args} \n异常信息: {e}")
        raise

def format_size(size_bytes: int) -> str:
    """
    功能：
        自适应文件大小单位（B/KB/MB/GB/TB/PB），保留2位小数

    参数：
        size_bytes: 文件大小（单位：字节）

    返回：
        格式化后的文件大小字符串
    """
    units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
    size = float(abs(size_bytes))
    
    for i, unit in enumerate(units):
        # 如果是最后一个单位，或者当前单位足够表示
        if i == len(units)-1 or size < 1024:
            return f"{size:.2f} {unit}"
        size /= 1024
        
    return f"{size:.2f} {unit}"

def calculate_tar_files(path: str) -> Tuple[int, int, Optional[str]]:
    """
    功能：
        计算文件或目录的原始大小和压缩后大小

    参数：
        path: 文件或目录路径

    返回：
        一个元组，包含原始大小（单位：字节）、压缩后大小（单位：字节）、临时压缩包路径（如果有）
    """
    try:
        path = os.path.abspath(os.path.normpath(path))
        if os.path.isfile(path):
            original_size = os.path.getsize(path)
            logger.info(f"返回文件计算大小数值: {path} 原始大小: {original_size}，单个文件未压缩")
            return (original_size, original_size, None)
        elif os.path.isdir(path):
            # 计算原始大小
            original_total = 0
            for root, _, files in os.walk(path):
                for file in files:
                    file_path = os.path.join(root, file)
                    try:
                        if not os.path.islink(file_path):  # 跳过符号链接
                            original_total += os.path.getsize(file_path)
                    except OSError:
                        logger.warning(f'计算文件大小时，跳过无权限文件: {file_path}')
                        continue
            
            # 创建临时压缩文件估算压缩后大小
            temp_tar_path = None
            compressed_size = original_total  # 默认使用原始大小
            
            try:
                temp_tar_path = os.path.join(tempfile.gettempdir(), f"size_estimate_{os.urandom(4).hex()}.tar.gz")
                with tarfile.open(temp_tar_path, "w:gz") as tar:
                    # 修改：保留完整的目录结构，包括顶层目录
                    tar.add(path, arcname=os.path.basename(path), filter=lambda info: None if os.path.islink(info.name) else info)
                compressed_size = os.path.getsize(temp_tar_path)
                # 计算压缩率
                compression_ratio = compressed_size / original_total if original_total > 0 else 0
                logger.info(f'压缩成功，压缩前大小: {format_size(original_total)}，压缩后大小：{format_size(compressed_size)}，压缩率：{compression_ratio:.2%}')

            except Exception as e:
                logger.warning(f'压缩失败，异常信息：\n异常类型: {type(e)} \n异常参数: {e.args} \n异常信息: {e}')
                raise Exception(f"压缩失败")

            logger.info(f'返回文件计算大小数值，原始：{original_total}, 压缩：{compressed_size}, 临时压缩路径：{temp_tar_path}')
            return (original_total, compressed_size, temp_tar_path)
    except Exception as e:
        logger.error(f'计算大小失败返回全0和None, 异常信息：\n异常类型: {type(e)} \n异常参数: {e.args} \n异常信息: {e}')
        return (0, 0, None)
    
    logger.error(f'计算大小执行未正常结束，返回全0和None')
    return (0, 0, None)
    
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
        logger.error(f'创建目录失败 {dir}，异常信息：：\n异常类型: {type(e)} \n异常参数: {e.args} \n异常信息: {e}')
        raise Exception(f"创建目录失败")
        


def initialize_result_dict(node_info: Dict[str, Any], args: Any, upload: bool = False, download: bool = False) -> Dict[str, Any]:
    """初始化结果字典"""
    result = {
        "ip": node_info.get("ip"),
        "connect_bool": None,
        "exit_bool": None,
        "result_category": None,
        "thread_cost_time": 0.000,
        "disk_free": None,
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
        del result["disk_free"]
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
        logger.info("收到中断信号...")
        print(f"{config.COLOR_RED}收到中断信号，正在停止任务...{config.COLOR_RESET}")


