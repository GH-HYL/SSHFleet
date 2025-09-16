# -*- coding: utf-8 -*-
# SSHexec asyncssh工具文件

# 系统或第三方模块
from math import log
import time
from loguru import logger
import signal
import asyncssh
import asyncio

# 自定义模块
import src.config as config

# 全局中断标志
asyncssh_interrupted = False 

async def connect_with_retry(runner, connect_timeout, max_retries=3):
    """
    功能：
        异步连接SSH服务器，支持重试机制

    参数：
        runner: 包含SSH连接信息的字典，必须包含'ip', 'port', 'user', 'password'
        connect_timeout: 连接超时时间，单位秒
        max_retries: 最大重试次数，默认3次

    返回：
        asyncssh.Connection: 成功连接后的SSH连接对象

    异常：
        ConnectionError: 所有重试都失败时抛出
    """
    if max_retries < 1:
        raise ValueError("max_retries must be at least 1")

    last_exception = None
    for attempt in range(max_retries):
        try:
            return await asyncssh.connect(
                host=runner["ip"],
                port=runner["port"],
                username=runner["user"],
                password=runner["password"],
                known_hosts=None,
                connect_timeout=connect_timeout
            )

        except (TimeoutError, asyncssh.Error) as e:
            logger.error(f"{runner.get('ip')}：连接超时，当前连接尝试次数 {attempt + 1}，将在 {2 ** attempt} 秒后重试")
            last_exception = e
            if attempt < max_retries - 1:
                await asyncio.sleep(2 ** attempt)  # 指数退避
        
        except Exception as e:
            # 其他错误，不是连接超时，退出重试
            logger.error(f"{runner.get('ip')}： 连接错误: {e}")
            last_exception = e
            break
    
    # 确保 last_exception 不是 None
    if last_exception is None:
        raise RuntimeError("Unexpected error: No exception was captured")
    
    logger.error(f"所有重试都失败")
    raise last_exception  # 现在可以安全地 raise，因为 last_exception 不会是 None


def add_env_sudo_to_commands(args):
    """
    根据参数包装命令字符串，添加环境变量和sudo权限
    
    Args:
        args: 参数字典，包含：
            - c: 命令字符串
            - m: 模式，检测到'sudo'时添加sudo
            - e: 环境变量字符串
    
    Returns:
        str: 组合后的完整命令字符串
    """
    import shlex

    logger.info(f"开始拼接完整可执行命令")
    interpreter = None
    
    # 检查是否需要sudo
    logger.info(f"args.m: {args.m}")
    sudo_prefix = 'sudo' if args.m == "sudo" else ''
    logger.info(f"sudo_prefix: {sudo_prefix}")
    
    # 构建环境变量部分
    logger.info(f"args.e: {args.e}")
    env_prefix = f"{args.e}" if args.e else ''
    logger.info(f"env_prefix: {env_prefix}")
    
    if args.c:
        # 安全处理命令字符串，为命令加上或替换''号，这样操作更安全，不会在解析的时候意外被展开或引用
        logger.info(f"args.c: {args.c}")
        safe_command = shlex.quote(args.c)
        logger.info(f"safe_command: {safe_command}")
        
        # 组合完整命令
        full_command = f"TIMEFORMAT='执行耗时：%R' && {env_prefix} time {sudo_prefix} bash -c {safe_command}"

    else:
        logger.info(f"args.s: {args.s}")
        interpreter = 'bash' if args.s.endswith('.sh') else 'python3'
        logger.info(f"interpreter: {interpreter}")

        with open(args.s, 'r', encoding='utf-8') as f:
            script_content = f.read()
            logger.info(f"读取脚本文件成功")
            # 使用heredoc传递脚本内容
            heredoc_tag = f"EOF_{int(time.time())}"  # 唯一标识符
            full_script_content = f"{interpreter} - <<'{heredoc_tag}'\n{script_content}\n{heredoc_tag}"
            logger.info(f"使用EOF包装脚本内容成功")
        
        # 组合完整命令
        full_command = f"{env_prefix} {sudo_prefix} {full_script_content}"

    return full_command.strip(), interpreter


def handle_interrupt(signum, frame):
    """全局中断信号处理器"""
    global asyncssh_interrupted
    if not asyncssh_interrupted:
        asyncssh_interrupted = True
        # 关键一步：立即屏蔽后续所有Ctrl+C
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        logger.info("收到中断信号，正在停止任务...")
        print(f"{config.COLOR_RED}收到中断信号，正在停止任务...{config.COLOR_RESET}")


