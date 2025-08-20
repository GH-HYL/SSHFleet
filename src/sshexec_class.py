# -*- coding: utf-8 -*- 
# SSHexec 类文件

import time
import os
from typing import Optional, Dict, Any
from src.sshexec_config import (
    DEFAULT_TIMEOUT, DEFAULT_SUDO_MODE, DEFAULT_HISTORYS_DIR,
    DEFAULT_TIMEOUT_CONNECT, DEFAULT_TIMEOUT_CMD, DEFAULT_TIMEOUT_UPLOAD,
    DEFAULT_TIMEOUT_CLEANUP, DEFAULT_TIMEOUT_DOWNLOAD
)




class ExecutionInit:
    """SSH批量执行初始化类，用于管理执行过程中的各种属性和状态"""

    def __init__(self, args=None):
        """初始化所有属性"""
        
        # ###########################
        # 基础参数属性（来自命令行参数）
        # ###########################
        
        # 命令模式下的执行命令
        self.command: Optional[str] = None
        
        # 脚本模式下的脚本路径
        self.script: Optional[str] = None
        
        # 节点信息CSV文件路径
        self.nodes_file: Optional[str] = None
        
        # 上传模式下的本地路径
        self.upload_path: Optional[str] = None
        
        # 下载模式下的远程路径
        self.download_path: Optional[str] = None
        
        # 工作线程数
        self.thread_count: Optional[int] = None
        
        # 上传的附加文件/目录路径
        self.packages: Optional[str] = None
        
        # 执行模式（direct/sudo）
        self.mode: str = DEFAULT_SUDO_MODE
        
        # 超时设置（连接-执行-上传）
        self.timeout: str = DEFAULT_TIMEOUT
        
        # 是否打包模式
        self.is_pack_mode: bool = False
        
        # 是否禁用交互确认
        self.disinteractive: bool = False
        
        # ###########################
        # 执行时间相关属性
        # ###########################
        
        # 全局执行开始时间
        self.global_start_time: Optional[float] = None
        
        # 全局执行结束时间
        self.global_end_time: Optional[float] = None
        
        # 全局执行耗时（秒）
        self.global_elapsed: Optional[float] = None
        
        # 各线程开始时间字典 {host: start_time}
        self.thread_start_times: Dict[str, float] = {}
        
        # 各线程结束时间字典 {host: end_time}
        self.thread_end_times: Dict[str, float] = {}
        
        # 各线程耗时字典 {host: elapsed}
        self.thread_elapsed_times: Dict[str, float] = {}
        
        # ###########################
        # 路径相关属性
        # ###########################
        
        # 历史记录目录路径
        self.history_dir: str = DEFAULT_HISTORYS_DIR
        
        # 执行日志文件夹名（包括 -c 和 -s）
        self.log_exec_file_name: Optional[str] = None

        # 执行拼接后的日志文件名路径（包括 -c 和 -s）
        self.log_exec_file_dir: Optional[str] = None
        
        # 上传日志文件夹名（ -u ）
        self.log_upload_file_name: Optional[str] = None
        
        # 上传拼接后的日志文件名路径（包括 -u ）
        self.log_upload_file_dir: Optional[str] = None

        # 下载日志文件夹名（ -d ）
        self.log_download_file_name: Optional[str] = None
        
        # 下载拼接后的日志文件名路径（包括 -d ）
        self.log_download_file_dir: Optional[str] = None

        # 打包文件路径
        self.pack_file: Optional[str] = None
        
        # 目标节点临时文件目录
        self.remote_temp_dir: str = '/tmp/.sshexec_temp'

        # ###########################
        # 执行状态相关属性
        # ###########################
        
        # 节点总数
        self.total_nodes: int = 0
        
        # 成功节点数
        self.success_nodes: int = 0
        
        # 失败节点数
        self.failed_nodes: int = 0
        
        # 跳过节点数
        self.skipped_nodes: int = 0
        
        # 当前活动线程数
        self.active_threads: int = 0
        
        # 节点执行状态字典 {host: status}
        self.node_status: Dict[str, str] = {}
        
        # 节点执行结果字典 {host: result}
        self.node_results: Dict[str, Any] = {}
        
        # ###########################
        # 连接相关属性
        # ###########################
        
        # 默认SSH端口
        self.default_ssh_port: int = 22
        
        # SSH连接超时（秒）
        self.connect_timeout: Optional[int] = DEFAULT_TIMEOUT_CONNECT
        
        # 命令执行超时（秒）
        self.exec_timeout: Optional[int] = DEFAULT_TIMEOUT_CMD
        
        # 文件传输超时（秒）
        self.transfer_timeout: Optional[int] = DEFAULT_TIMEOUT_UPLOAD

        # 上传文件超时（秒）
        self.upload_timeout: Optional[int] = DEFAULT_TIMEOUT_UPLOAD

        # 下载文件超时（秒）
        self.download_timeout: Optional[int] = DEFAULT_TIMEOUT_DOWNLOAD

        # 清理超时（秒）
        self.cleanup_timeout: Optional[int] = DEFAULT_TIMEOUT_CLEANUP

        # ###########################
        # 其他属性
        # ###########################
        
        # 是否启用调试模式
        self.debug_mode: bool = False
        
        # 最大重试次数
        self.max_retries: int = 3
        
        # 当前重试次数
        self.current_retries: int = 0
        
        # 执行环境变量
        self.environment_vars: Dict[str, str] = {}

        # 初始化参数
        if args:
            self._init_from_args(args)
        
        # 初始化时间记录
        self._init_time_records()
        
        # 初始化路径
        self._init_paths()

    # ###########################
    # 初始化相关方法
    # ###########################

    def _init_from_args(self, args):
        """从命令行参数初始化属性"""
        self.command = args.c
        self.script = args.s
        self.nodes_file = args.f
        self.upload_path = args.u
        self.download_path = args.d
        self.thread_count = args.n
        self.packages = args.p
        self.mode = args.m
        self.timeout = args.t
        self.is_pack_mode = args.z
        self.disinteractive = args.disinteractive

    def _init_time_records(self):
        """初始化时间记录相关属性"""
        self.global_start_time = time.time()

    def _init_paths(self):
        """初始化路径相关属性"""
        timestamp = str(int(time.time()))
        
        # 确保历史目录存在
        os.makedirs(self.history_dir, exist_ok=True)
        
        # 初始化日志文件路径
        if self.command or self.script:
            self.log_exec_file_name = f"exec_{timestamp}.log"
            self.log_exec_file_dir = os.path.join(self.history_dir, self.log_exec_file_name)
        
        if self.upload_path:
            self.log_upload_file_name = f"upload_{timestamp}.log"
            self.log_upload_file_dir = os.path.join(self.history_dir, self.log_upload_file_name)
        
        if self.download_path:
            self.log_download_file_name = f"download_{timestamp}.log"
            self.log_download_file_dir = os.path.join(self.history_dir, self.log_download_file_name)
        
        # 打包文件路径
        self.pack_file = os.path.join(self.history_dir, f"execution_{timestamp}.tar.gz")

    # ###########################
    # 状态记录方法
    # ###########################

    def record_thread_start(self, host: str):
        """记录线程开始时间并增加活动线程计数"""
        self.thread_start_times[host] = time.time()
        self.active_threads += 1
        self.total_nodes += 1

    def record_thread_end(self, host: str):
        """记录线程结束时间并减少活动线程计数"""
        self.thread_end_times[host] = time.time()
        self.thread_elapsed_times[host] = self.thread_end_times[host] - self.thread_start_times[host]
        self.active_threads -= 1

    def record_global_end(self):
        """记录全局结束时间并计算总耗时"""
        self.global_end_time = time.time()
        self.global_elapsed = self.global_end_time - self.global_start_time

    # ###########################
    # 状态更新方法
    # ###########################

    def update_node_status(self, host: str, status: str, result: Any = None):
        """更新节点执行状态和结果统计"""
        self.node_status[host] = status
        self.node_results[host] = result
        
        if status == 'success':
            self.success_nodes += 1
        elif status == 'failed':
            self.failed_nodes += 1
        elif status == 'skipped':
            self.skipped_nodes += 1

    # ###########################
    # 工具方法
    # ###########################

    def get_thread_elapsed(self, host: str) -> float:
        """获取指定线程的执行耗时"""
        return self.thread_elapsed_times.get(host, 0.0)

    def reset_counters(self):
        """重置所有计数器"""
        self.total_nodes = 0
        self.success_nodes = 0
        self.failed_nodes = 0
        self.skipped_nodes = 0
        self.active_threads = 0
        self.current_retries = 0