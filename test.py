# -*- coding: utf-8 -*-
import argparse
import sys
from typing import Tuple, Optional
from enum import Enum, auto
import src.config as config

class Mode(Enum):
    COMMAND = auto()
    SCRIPT = auto()
    UPLOAD = auto()
    DOWNLOAD = auto()
    PACK = auto()

def parse_args() -> argparse.Namespace:
    """优化后的参数解析函数
    
    使用枚举类明确区分不同模式
    添加参数分组使帮助信息更清晰
    使用更简洁的参数验证方式
    """
    parser = argparse.ArgumentParser(
        description=f"\n{config.TOOL_NAME} v{config.VERSION} - SSH 批量执行和下载工具",
        formatter_class=argparse.RawTextHelpFormatter,
        usage=f"\npython3 {config.TOOL_NAME}.py  ( -c | -s | -g | -z )  ( -f ) [其他可选参数]\n"
    )
    
    # 模式选择参数组 (互斥参数)
    mode_group = parser.add_argument_group('模式选择 (必须选择一项)')
    mode = mode_group.add_mutually_exclusive_group(required=True)
    mode.add_argument('-c', metavar='command', help='命令模式 - 远程执行命令')
    mode.add_argument('-s', metavar='script', help='脚本模式 - 远程执行脚本')
    mode.add_argument('-u', metavar='upload', help='上传模式 - 本地上传文件或目录路径')
    mode.add_argument('-d', metavar='download', help='下载模式 - 远程下载文件或目录路径')
    mode.add_argument('-z', action='store_true', help=f'打包模式 - 打包最新日志到指定路径，输出路径为 {config.DEFAULT_PACK_LATEST_LOG_FILE_DIR}')
    
    # 必需参数组
    required_group = parser.add_argument_group('必需参数')
    required_group.add_argument('-f', metavar='file', help='节点信息的 CSV 文件 (除打包模式外必填)')
    required_group.add_argument('-p', metavar='packages', help='上传/下载的文件路径 (上传/下载模式必填)')
    
    # 可选参数组
    optional_group = parser.add_argument_group('可选参数')
    optional_group.add_argument('-m', metavar='mode', choices=['direct', 'sudo'],
                              default=config.DEFAULT_SUDO_MODE,
                              help=f'执行权限模式 [默认: {config.DEFAULT_SUDO_MODE}]')
    optional_group.add_argument('-t', metavar='timeout', default=config.DEFAULT_TIMEOUT,
                              help=f'超时设置 [默认: {config.DEFAULT_TIMEOUT}] (格式: 连接超时-执行超时)')
    optional_group.add_argument('-n', metavar='number', type=int, default=0,
                              help='工作线程数 [默认: 最大并发]')
    optional_group.add_argument('-e', metavar='env', default="",
                              help='环境变量 [默认: 空]')
    optional_group.add_argument('--disinteractive', action='store_true',
                              help='取消交互确认直接执行')
    
    # 处理无参数情况
    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)
    
    args = parser.parse_args()
    
    # 自动处理环境变量中的'export '
    if args.e and args.e.startswith("export "):
        args.e = args.e[len("export "):]
        print("环境变量不需要输入'export '，已自动去除")
    
    return args

def check_arguments(args: argparse.Namespace) -> None:
    """优化后的参数检查函数
    
    使用更结构化的检查方式
    提前返回错误而不是嵌套if
    更清晰的错误消息
    """
    def get_current_mode() -> Optional[Mode]:
        if args.c: return Mode.COMMAND
        if args.s: return Mode.SCRIPT
        if args.u: return Mode.UPLOAD
        if args.d: return Mode.DOWNLOAD
        if args.z: return Mode.PACK
        return None
    
    def validate_timeout(timeout_str: str) -> Tuple[int, int]:
        try:
            connect, cmd = map(int, timeout_str.split('-'))
            if connect <= 0 or cmd <= 0:
                raise ValueError("超时值必须为正整数")
            return connect, cmd
        except ValueError as e:
            raise ValueError(f"无效的超时格式: {e}. 应为'连接超时-执行超时'")
    
    mode = get_current_mode()
    
    # 检查必需参数
    if mode != Mode.PACK and not args.f:
        raise ValueError("非打包模式必须指定节点文件(-f)")
    
    if mode in (Mode.UPLOAD, Mode.DOWNLOAD) and not args.p:
        raise ValueError("上传/下载模式必须指定文件路径(-p)")
    
    # 检查超时格式
    try:
        validate_timeout(args.t)
    except ValueError as e:
        raise ValueError(f"超时参数错误: {e}")
    
    # 检查线程数
    if args.n < 0:
        raise ValueError("线程数不能为负数")
    
    # 检查环境变量格式
    if args.e and '=' not in args.e:
        raise ValueError("环境变量格式应为'VAR=value'")
    
    # 模式特定检查
    if mode == Mode.COMMAND and not args.c.strip():
        raise ValueError("命令模式必须指定非空命令")
    
    if mode == Mode.SCRIPT and not args.s.strip():
        raise ValueError("脚本模式必须指定非空脚本路径")
    
    if mode == Mode.UPLOAD and not args.u.strip():
        raise ValueError("上传模式必须指定非空上传路径")
    
    if mode == Mode.DOWNLOAD and not args.d.strip():
        raise ValueError("下载模式必须指定非空下载路径")