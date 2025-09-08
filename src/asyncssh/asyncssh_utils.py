# -*- coding: utf-8 -*-
# SSHexec asyncssh工具文件

# 系统或第三方模块
from datetime import datetime
import time
from loguru import logger

# 自定义模块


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
        full_command = f"{env_prefix} {sudo_prefix} bash -c {safe_command}"
        logger.info(f"full_command: {full_command}")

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
