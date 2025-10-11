# -*- coding: utf-8 -*-
# SSHexec 日志器文件

# 系统或第三方模块
from loguru import logger
import os
from posixpath import join as posix_join

# 自定义模块
import src.config as config

# 确保全局变量在模块加载时就初始化
tlog = logger  # 默认先指向原始logger
elog = logger  # 默认先指向原始logger

def init_tool_logger(log_dir: str):
    """
    功能：
        初始化工具日志记录器（必须先调用）

    参数：
        log_dir: 日志目录路径

    返回：
        工具日志记录器
    """

    global tlog
    
    try:
        os.makedirs(log_dir, exist_ok=True)
        tool_log_file_path = posix_join(log_dir, config.DEFAULT_TOOL_LOG)
        
        # 创建完全独立的工具logger
        tlog = logger.bind(tool_log=True)
        tlog.remove()  # 清除默认handler
        tlog.add(
            tool_log_file_path,
            rotation="50 MB",
            level="DEBUG",
            encoding="utf-8",
            format="{time:YYYY-MM-DD HH:mm:ss.SSS} - [{level}] - {message}"
        )
        return tlog
        
    except Exception as e:
        print(f"初始化工具日志失败: {str(e)}")
        exit(1)

def init_execution_logger(log_dir: str):
    """
    功能：
        初始化执行日志记录器
        
    参数：
        log_dir: 日志目录路径

    返回：
        执行日志记录器
    """

    global elog
    
    try:
        os.makedirs(log_dir, exist_ok=True)
        exec_log_file_path = posix_join(log_dir, config.DEFAULT_EXEC_LOG)
        
        # 创建完全独立的执行logger
        elog = logger.bind(exec_log=True)
        elog.remove()  # 清除默认handler
        elog.add(
            exec_log_file_path,
            level="DEBUG",
            enqueue=True,
            encoding="utf-8",
            format="{time:YYYY-MM-DD HH:mm:ss.SSS} - [{level}] - {message}"
        )
        return elog
        
    except Exception as e:
        tlog.error(f"初始化执行日志失败: {str(e)}")
        exit(1)
