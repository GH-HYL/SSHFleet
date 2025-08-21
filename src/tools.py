# -*- coding: utf-8 -*-
# SSHexec 工具文件
import sys
import os

from src.config import COLOR_YELLOW, COLOR_RED, COLOR_RESET



def tools_get_user_confirmation(prompt, yorn=False):
    """获取用户确认的通用函数，优雅处理 Ctrl+C """
    
    try:
        if yorn:
            confirm = input(f"{prompt} {COLOR_RED}[Y/n]{COLOR_RESET}: ").strip().lower() or 'y'
        else:
            confirm = input(f"{prompt} {COLOR_RED}[y/N]{COLOR_RESET}: ").strip().lower() or 'n'
        return confirm == 'y'
    except KeyboardInterrupt:
        print(f"\n{COLOR_YELLOW}操作已取消{COLOR_RESET}")
        sys.exit(1)
    except EOFError:  # 处理管道输入等情况
        print(f"\n{COLOR_YELLOW}输入结束，操作已取消{COLOR_RESET}")
        sys.exit(1)

