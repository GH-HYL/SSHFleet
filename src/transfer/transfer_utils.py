
# -*- coding: utf-8 -*-
# SSHexec 传输工具文件

# 系统或第三方模块
import os
import signal
from loguru import logger
from typing import Dict, Any
from fabric import Connection, Config

# 自定义模块
from src import config
import src.utils as utils

# 全局中断标志
transfer_interrupted = False 



def cleanup_resources(conn: Connection) -> None:
    """清理资源并计算耗时"""
    if conn:
        try:
            # 确保 sftp 是属性而不是方法
            if hasattr(conn, 'sftp') and conn.sftp is not None and not callable(conn.sftp):
                conn.sftp.close()
            if hasattr(conn, 'is_connected') and conn.is_connected:
                conn.close()
            logger.info(f'关闭ssh连接成功')
        except Exception as e:
            logger.error(f'关闭ssh连接失败：\n{e}')


# def create_ssh_connection(node_info: Dict[str, Any], args: Any) -> Connection:
#     """
#     创建SSH连接对象 - 适配Fabric 3.x版本
#     Args:
#         node_info: 节点信息字典，包含ip/port/user/password等
#         args: 命令行参数对象
#     Returns:
#         fabric.Connection对象
#     """
#     # 准备连接参数 - 只保留必要的参数
#     connect_kwargs = {
#         "timeout": getattr(args, 'conntime', 5),  # TCP连接超时
#         "auth_timeout": getattr(args, 'conntime', 5),  # SSH认证超时
#         "banner_timeout": 5,  # SSH banner接收超时
#         # "channel_timeout": getattr(args, 't', 5),  # 通道操作超时（适合文件传输）
#     }

#     # 添加认证信息
#     if args.k:
#         # 密钥认证
#         connect_kwargs.update({
#             "key_filename": args.k,
#             "look_for_keys": True,
#             "allow_agent": True,
#         })
#     else:
#         # 密码认证
#         connect_kwargs.update({
#             "password": node_info["password"],
#             "look_for_keys": False,
#             "allow_agent": False,
#         })

#     # 创建Config对象，禁用SSH配置加载
#     # config_obj = Config(load_ssh_configs=False)
    
#     # 或者使用自定义SSH配置
#     # config_obj = Config(ssh_config=None)

#     # 创建连接对象
#     try:
#         conn = Connection(
#             host=node_info["ip"],
#             port=node_info["port"],
#             user=node_info["user"],
#             connect_kwargs=connect_kwargs,
#             # config=config_obj  # 添加配置对象
#         )

#         logger.info(f"创建SSH连接成功: {node_info['ip']}:{node_info['port']} 账号：{node_info['user']}")
#         return conn
#     except Exception as e:
#         logger.error(f"创建SSH连接失败 {node_info['ip']}:{node_info['port']} 账号：{node_info['user']} 异常信息：\n异常类型: {type(e)} \n异常参数: {e.args} \n异常信息: {e}")
#         raise

def create_ssh_connection(node_info: Dict[str, Any], args: Any) -> Connection:
    """
    创建SSH连接对象 - 简单方案
    """
    import paramiko
    from fabric import Connection
    
    try:
        # 创建Paramiko SSH客户端
        ssh_client = paramiko.SSHClient()
        ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        # 准备连接参数
        connect_kwargs = {
            'hostname': node_info["ip"],
            'port': node_info["port"],
            'username': node_info["user"],
            'timeout': getattr(args, 'conntime', 5),
        }
        
        # 密码认证
        if not args.k:
            connect_kwargs['password'] = node_info["password"]
            connect_kwargs['look_for_keys'] = False
            connect_kwargs['allow_agent'] = False
        else:
            # 密钥认证
            connect_kwargs['key_filename'] = args.k
            connect_kwargs['look_for_keys'] = True
            connect_kwargs['allow_agent'] = True
        
        # 手动创建连接
        ssh_client.connect(**connect_kwargs)
        
        # 创建Fabric Connection
        conn = Connection(
            host=node_info["ip"],
            port=node_info["port"],
            user=node_info["user"]
        )
        
        # 直接设置客户端，不修改任何属性
        conn.client = ssh_client
        
        logger.info(f"创建SSH连接成功: {node_info['ip']}:{node_info['port']} 账号：{node_info['user']}")
        return conn
        
    except Exception as e:
        logger.error(f"创建SSH连接失败: {e}")
        raise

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
        logger.error(f'创建目录失败 {dir}：{e}')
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
        logger.info("收到中断信号...")
        print(f"{config.COLOR_RED}收到中断信号，正在停止任务...{config.COLOR_RESET}")


