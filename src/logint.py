# -*- coding: utf-8 -*-
# SSHexec 日志文件

# 系统或第三方模块
import os
from posixpath import join as posix_join
from re import L

# 自定义模块
import src.config as config
from loguru import logger
__all__ = ['tlog', 'elog', 'init_tool_logger', 'init_exection_logger']



def init_tool_logger(log_dir: str):
    """
    功能：
        初始化准备日志记录器

    参数：
        log_dir: 日志目录路径
        
    返回：
        工具日志记录器
    """

    # 配置日志 - 只写入文件，不在终端显示
    os.makedirs(log_dir, exist_ok=True)
    tool_log_file_path = posix_join(log_dir, config.DEFAULT_TOOL_LOG)
    
    logger.remove()  # 移除默认的终端输出处理器
    logger.add(
        tool_log_file_path,  # 文件路径
        filter=lambda r: r["extra"].get("log_type") == "tool_logger",  # 过滤工具日志
        rotation="50 MB", # 50M 日志文件分割
        level="DEBUG",  # 记录DEBUG及以上级别的日志
        encoding="utf-8",  # 使用UTF-8编码
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} - [{level}] - {message}"  # 自定义格式
    )
    global tlog
    tlog = logger.bind(log_type="tool_logger")

def init_exection_logger(log_dir: str):
    """
    功能：
        初始化执行日志记录器

    参数：
        log_dir: 日志目录路径
        
    返回：
        执行日志记录器
    """

    # 配置日志 - 只写入文件，不在终端显示
    os.makedirs(log_dir, exist_ok=True)
    exection_log_file_path = posix_join(log_dir, config.DEFAULT_EXEC_LOG)
    
    logger.add(
        exection_log_file_path,  # 文件路径
        filter=lambda r: r["extra"].get("log_type") == "exec_logger",  # 过滤执行日志
        level="DEBUG",  # 记录DEBUG及以上级别的日志
        enqueue=True,  # 多进程安全
        encoding="utf-8",  # 使用UTF-8编码
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} - [{level}] - {message}"  # 自定义格式
    )
    global elog
    elog = logger.bind(log_type="exec_logger")
