# -*- coding: utf-8 -*- 
# SSHexec 类文件

from curses import noecho
import os
from datetime import datetime
from platform import node
from typing import Optional

from src.config import DEFAULT_HISTORYS_DIR

class SSHExecutionManager:
    """SSH批量执行管理类，用于管理执行过程中的各种属性和状态"""

    # ###########################
    # 全局时间属性
    # ###########################
    global_start_time: datetime             # 全局执行开始时间，使用datetime.now()获取当前时间
    global_end_time: datetime               # 全局执行结束时间，使用datetime.now()获取当前时间初始化，后续再赋值
    global_exec_time: float                 # 全局执行耗时，单位：秒


    # ###########################
    # 远程执行相关属性
    # ###########################
    ip: Optional[str]               # 远程执行的IP
    port: Optional[int]             # 远程执行的端口
    user: Optional[str]             # 远程执行的用户
    password: Optional[str]         # 远程执行的密码

    timeout: str                    # 连接超时时间和执行超时，用-号隔开，例如：10-30
    env: str                        # 远程执行的环境变量，默认空字符串
    command: Optional[str]              # 远程执行的命令

    output: str                     # 命令执行的所有输出
    stdout: str                     # 命令执行的标准输出内容
    stderr: str                     # 命令执行的标准错误内容

    result_code: Optional[int]      # 远程执行的返回值
    result_bool: Optional[bool]     # 远程执行的结果，true或false   
    result_type: Optional[dict]     # 远程执行的结果分类



    # 远程节点的本地执行时间：不参与后续代码逻辑，不计算执行耗时，只是用于后续人工追踪复盘，可使用命令 Linux系统命令 date 获取 ，但需要统一时间格式为：%Y-%m-%d %H:%M:%S，字符串格式保存
    target_start_time: Optional[str]               # 目标执行开始时间，字符串格式，用于记录目标执行开始的节点时间
    target_end_time: Optional[str]                 # 目标执行结束时间，字符串格式，用于记录目标执行结束的节点时间

    connect_start_time: datetime                   # 远程连接开始时间，使用datetime.now()获取当前时间
    connect_end_time: Optional[datetime]           # 远程连接结束时间
    connect_time: float                            # 远程连接耗时，单位：秒

    exec_start_time: datetime                      # 远程执行开始时间，使用datetime.now()获取当前时间
    exec_end_time: Optional[datetime]              # 远程执行结束时间
    exec_time: float                               # 远程执行耗时，单位：秒




    # ###########################
    # 路径相关属性
    # ###########################
    history_dir: str                        # 历史记录目录路径
    log_exec_file_name: str                 # -c 模式文件夹名
    log_script_file_name: str               # -s 模式文件夹名
    log_exec_file_dir: str                  # 执行拼接后 -c 模式文件夹名
    log_script_file_dir: str                # 执行拼接后 -s 模式文件夹名
    log_upload_file_name: str               # -u 模式文件夹名
    log_download_file_name: str             # -d 模式文件夹名
    log_upload_file_dir: str                # 执行拼接后 -u 模式文件夹名   
    log_download_file_dir: str              # 执行拼接后 -d 模式文件夹名
    
    # ###########################
    # 结果统计相关属性
    # ###########################
    total_nodes: int                        # 节点总数
    success_nodes: int                      # 成功节点数
    failed_nodes: int                       # 失败节点数
    
    def __init__(self, args, nodeinfo: tuple):
        """初始化所有属性"""
        # ###########################
        # 全局时间属性
        # ###########################
        self.global_start_time = datetime.now()         # 全局执行开始时间，使用datetime.now()获取当前时间
        self.global_end_time = datetime.now()           # 全局执行结束时间，使用datetime.now()获取当前时间
        self.global_exec_time = 0.0                     # 全局执行耗时，单位：秒

        # ###########################
        # 远程执行相关属性
        # ###########################
        
        # 数据来源：nodeinfos
        self.ip = None                            # 远程执行的IP
        self.port = None                           # 远程执行的端口
        self.user = None                          # 远程执行的用户
        self.password = None                      # 远程执行的密码

        # 数据来源： args
        self.timeout = args.t                   # 连接超时时间和执行超时，用-号隔开，例如：10-30
        self.env = args.e                           # 远程执行的环境变量，默认空字符串
        self.command = args.c                         # 远程执行的命令

        # 数据来源： 执行结果
        self.output = ""                    # 命令执行的所有输出
        self.stdout = ""                        # 命令执行的标准输出内容
        self.stderr = ""                        # 命令执行的标准错误内容
        self.result_code = None                      # 远程执行的返回值
        self.result_bool = None                      # 远程执行的结果，true或false   
        self.result_type = {}                   # 远程执行的结果分类

        # 数据来源：远端和本地
        # 远程节点的本地执行时间：不参与后续代码逻辑，不计算执行耗时，只是用于后续人工追踪复盘，可使用命令 Linux系统命令 date 获取 ，但需要统一时间格式为：%Y-%m-%d %H:%M:%S，字符串格式保存
        self.target_start_time = None                  # 目标执行开始时间，字符串格式，用于记录目标执行开始的节点时间
        self.target_end_time = None                    # 目标执行结束时间，字符串格式，用于记录目标执行结束的节点时间
        self.connect_start_time = datetime.now()     # 远程连接开始时间，使用datetime.now()获取当前时间
        self.connect_end_time = None                 # 远程连接结束时间
        self.connect_time = 0.0                      # 远程连接耗时，单位：秒
        self.exec_start_time = datetime.now()        # 远程执行开始时间，使用datetime.now()获取当前时间
        self.exec_end_time = None                    # 远程执行结束时间
        self.exec_time = 0.0                         # 远程执行耗时，单位：秒
                
        # ###########################       
        # 路径相关属性      
        # ###########################       
        self.history_dir = DEFAULT_HISTORYS_DIR         # 历史记录目录路径
        self.log_exec_file_name = "command"             # -c 模式文件夹名
        self.log_script_file_name = "script"            # -s 模式文件夹名
        self.log_exec_file_dir = ""                     # 执行拼接后 -c 模式文件夹名
        self.log_script_file_dir = ""                   # 执行拼接后 -s 模式文件夹名
        self.log_upload_file_name = "upload"            # -u 模式文件夹名
        self.log_download_file_name = "download"        # -d 模式文件夹名
        self.log_upload_file_dir = ""                   # 执行拼接后 -u 模式文件夹名     
        self.log_download_file_dir = ""                 # 执行拼接后 -d 模式文件夹名
                
        # ###########################       
        # 结果统计相关属性
        # ###########################       
        self.total_nodes = 0        # 节点总数
        self.success_nodes = 0      # 成功节点数
        self.failed_nodes = 0       # 失败节点数

        # 初始化路径
        self._init_paths()

    def _init_paths(self):
        """初始化路径相关属性"""
        timestamp = str(int(datetime.now().timestamp()))

        # 确保历史目录存在
        os.makedirs(self.history_dir, exist_ok=True)
        
        # 最后拼接成的大概路径样子是 history/2025-08-20_12-12-12_command/
        self.log_exec_file_dir = os.path.join(self.history_dir, timestamp, self.log_exec_file_name)
        self.log_script_file_dir = os.path.join(self.history_dir, timestamp, self.log_script_file_name)
        self.log_upload_file_dir = os.path.join(self.history_dir, timestamp, self.log_upload_file_name)
        self.log_download_file_dir = os.path.join(self.history_dir, timestamp, self.log_download_file_name)

        # 确保日志目录存在
        os.makedirs(self.log_exec_file_dir, exist_ok=True)
        os.makedirs(self.log_script_file_dir, exist_ok=True)
        os.makedirs(self.log_upload_file_dir, exist_ok=True)
        os.makedirs(self.log_download_file_dir, exist_ok=True)

    def record_global_end(self):
        """记录全局结束时间并计算总耗时"""
        self.global_exec_time = (self.global_end_time - self.global_start_time).total_seconds()  # 全局执行耗时，单位：秒


# # 在文档4的ExecutionInit类中添加以下属性
# class ExecutionInit:
#     # ... 原有属性保持不变 ...
    
#     # 添加重试相关属性
#     max_retries: int = 3               # 最大重试次数
#     current_retry: int = 0              # 当前重试次数
    
#     # 添加命令拆分相关属性
#     command_list: list = []             # 拆分后的命令列表
#     current_command_index: int = 0      # 当前执行的命令索引
    
#     # 添加环境变量属性
#     remote_exec_env: str = ""           # 远程执行的环境变量
    
#     # 添加时间记录相关属性
#     remote_connect_start_time: datetime  # 远程连接开始时间
#     remote_connect_end_time: datetime    # 远程连接结束时间
#     remote_exec_start_time: datetime     # 远程执行开始时间
#     remote_exec_end_time: datetime       # 远程执行结束时间
