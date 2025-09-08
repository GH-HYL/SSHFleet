# -*- coding: utf-8 -*-
# SSHexec 工具文件

# 系统或第三方模块
import os
import re
import sys
import signal
from datetime import datetime
from posixpath import join as posix_join
import time
from loguru import logger
from functools import wraps

# 自定义模块
import src.config as config


def get_user_confirmation(prompt, yorn=False):
    """
    功能：
        获取用户确认的通用函数

    参数：
        prompt: 确认提示信息
        yorn: 是否为 yes/no 确认，默认 False

    返回：
        confirm: 用户确认结果，True 或 False
    """

    try:
        if yorn:
            confirm = input(f"{prompt} {config.COLOR_RED}[Y/n]{config.COLOR_RESET}: ").strip().lower() or 'y'
        else:
            confirm = input(f"{prompt} {config.COLOR_RED}[y/N]{config.COLOR_RESET}: ").strip().lower() or 'n'
        return confirm == 'y'
    except KeyboardInterrupt:
        print(f"\n{config.COLOR_YELLOW}操作已取消{config.COLOR_RESET}")
        sys.exit(1)
    except EOFError:  # 处理管道输入等情况
        print(f"\n{config.COLOR_YELLOW}输入结束，操作已取消{config.COLOR_RESET}")
        sys.exit(1)


def zip_latest_history(args):
    '''打包最新的历史记录日志文件为 ZIP 或 TAR 格式'''

    history_dir = config.DEFAULT_DIR_HISTORYS

    # -z 参数需要单独使用，与所有其他参数互斥
    if args.z:
        if len(sys.argv) > 2:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -z 模式不能与其他参数一起使用", file=sys.stderr)
            sys.exit(1)

    if not os.path.isdir(history_dir):
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:package_latest_history]{config.COLOR_RESET} 历史记录目录 '{history_dir}' 不存在", file=sys.stderr)
        print("提示: 请先至少一次执行任务以生成历史记录")
        exit(1)

    log_dirs = [d for d in os.listdir(history_dir) if os.path.isdir(posix_join(history_dir, d))]
    if not log_dirs:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:package_latest_history]{config.COLOR_RESET} 历史记录目录 '{history_dir}' 中没有日志文件夹", file=sys.stderr)
        print("提示: 请先至少一次执行任务以生成历史记录")
        exit(1)

    # 按目录名排序，假设目录名格式为 log-YYYYMMDD_HHMMSS
    log_dirs.sort(reverse=True, key=lambda x: x.replace('_', '')) 
    latest_log_dir = log_dirs[0]

    # 拼接压缩包名称
    working_dir = os.getcwd()
    package_name = f"log-{latest_log_dir}"
    zip_path = posix_join(working_dir, f"{package_name}.zip")
    tar_path = posix_join(working_dir, f"{package_name}.tar")


    # 筛选已存在的 ZIP 文件并删除
    zip_pattern = re.compile(r'log-\d{8}_\d{6}\.zip') 
    existing_zip_files = [f for f in os.listdir(working_dir) if zip_pattern.match(f)]
    for f in existing_zip_files:
        file_path = posix_join(working_dir, f)
        os.remove(file_path)
        print(f"已删除旧打包文件 {f}")

    # 筛选已存在的 TAR 文件并删除
    tar_pattern = re.compile(r'log-\d{8}_\d{6}\.tar') 
    existing_tar_files = [f for f in os.listdir(working_dir) if tar_pattern.match(f)] 
    for f in existing_tar_files:
        file_path = posix_join(working_dir, f)
        os.remove(file_path)
        print(f"已清理当前路径下旧打包文件 {f}")

    success = False
    # 尝试使用 ZIP 打包
    if not success:
        try:
            import zipfile
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_STORED) as zipf:
                source_dir = posix_join(history_dir, latest_log_dir)
                for root, _, files in os.walk(source_dir):
                    for file in files:
                        file_path = posix_join(root, file)
                        arcname = os.path.relpath(file_path, source_dir)
                        zipf.write(file_path, arcname)
            print(f"ZIP打包成功: {os.path.basename(zip_path)}")
            success = True
        except Exception as e:
            print(f"ZIP打包失败: {str(e)}", file=sys.stderr)

    # 如果 ZIP 打包失败，尝试使用 TAR 打包
    if not success:
        try:
            import tarfile
            source_dir = posix_join(history_dir, latest_log_dir)
            with tarfile.open(tar_path, "w") as tar:
                tar.add(source_dir, arcname=os.path.basename(source_dir))
            print(f"TAR打包成功: {os.path.basename(tar_path)}")
            success = True
        except Exception as e:
            print(f"TAR打包失败: {str(e)}", file=sys.stderr)

    if not success:
        print("未找到可用的打包工具 (zipfile 或 tarfile)", file=sys.stderr)
     
def remove_command_fist_last_same_symbol(cmd_str):
    """
    功能：
        去除 command 命令 首尾相同的特殊符号

    参数：
        cmd_str: 命令字符串

    返回：
        removed_symbol: 被移除的特殊符号
        cmd_str: 处理后的命令字符串
    """


    # 特殊符号黑名单，以下符号不移除
    forbidden_chars = r'^$*+?.()[]{}|\/'

    # 判断并处理 , 命令大于一个字符、首尾相同、首尾不是字母或数字、首尾不在特殊符号黑名单中
    if len(cmd_str) > 1 and cmd_str[0] == cmd_str[-1] and not cmd_str[0].isalnum() and cmd_str[0] not in forbidden_chars:
        
        removed_symbol = cmd_str[0]  # 记录被移除的符号
        cmd_str = cmd_str[1:-1]     # 实际移除操作
        return removed_symbol, cmd_str
    else:
        return None, cmd_str




def create_latest_log_symlink():
    """
    功能：
        创建最新日志符号链接

    参数：
        None

    返回：
        None
    """

    # 检查一下当前系统环境
    if os.name != 'posix':
        return

    if not os.path.isdir(config.DEFAULT_DIR_HISTORYS):
        print("错误: 历史记录目录 (historys) 不存在")
        return

    # 获取historys目录下所有子目录，并按创建时间倒序排序
    log_dirs = []
    for entry in os.scandir(config.DEFAULT_DIR_HISTORYS):
        if entry.is_dir():
            log_dirs.append(entry)
    # 按创建时间排序，最新在前
    log_dirs.sort(key=lambda x: x.stat().st_ctime, reverse=True)

    if not log_dirs:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:package_latest_history]{config.COLOR_RESET} 历史记录目录 '{config.DEFAULT_DIR_HISTORYS}' 中没有日志文件夹", file=sys.stderr)
        print("提示: 请先至少一次执行任务以生成历史记录")
        return

    latest_log_dir = posix_join(config.DEFAULT_DIR_HISTORYS, log_dirs[0].name)
    latest_link = 'latest_history'

    try:
        if os.path.exists(latest_link):
            if os.path.islink(latest_link):
                os.remove(latest_link)
            else:
                print(f"警告: 已存在同名文件 {latest_link}，无法创建符号链接")
                return
        os.symlink(latest_log_dir, latest_link)
    except OSError as e:
        print(f"创建符号链接失败: {str(e)}")
        if e.errno == 1:
            print("提示: 请尝试使用管理员/root权限运行")



def error_classify(error_text: str) -> str:
    """
    功能：
        根据错误文本内容进行分类

    参数：
        error_text: 错误文本内容
        
    返回：
        错误类型分类
    """
    import src.dict as dict
    
    # 转换为小写进行匹配
    error_lower = error_text.lower()
    logger.info(f"错误类型原始文本: {error_text}")
    # 注意：这里的关键词是英文，字典关键词全为小写
    for category, keywords in dict.ERROR_CATEGORIES.items():
        # 获取单个中文的多个关键词
        for keyword in keywords:
            # 检查关键词是否在错误文本中
            if keyword in error_lower:
                return category
                
    logger.error(f"未匹配到错误类型")
    return "错误未分类"


def create_log_dir(args) -> str:
    """
    功能：
        创建日志目录

    参数：
        args: 命令行参数
        
    返回：
        日志目录路径
    """
    
    # 使用可读的日期时间格式，而不是时间戳
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    
    if args.c:
        file_name = "command"
    elif args.s:
        file_name = "script"
    elif args.u:
        file_name = "upload"
    elif args.d:
        file_name = "download"
    else:
        file_name = "unknown"  # 添加默认值避免未定义

    # 最后拼接成的大概路径样子是 history/2025-08-20_12-12-12_command/
    log_dir = posix_join(config.DEFAULT_DIR_HISTORYS, f"{timestamp}_{file_name}")
    
    # 生成日志目录（创建完整路径）
    os.makedirs(log_dir, exist_ok=True)

    return log_dir


def loguru_logger_config(log_dir: str) -> None:
    """
    功能：
        配置loguru日志记录器

    参数：
        log_dir: 日志目录路径
        
    返回：
        None
    """

    # 配置日志 - 只写入文件，不在终端显示
    os.makedirs(log_dir, exist_ok=True)
    log_file_path = posix_join(log_dir, config.DEFAULT_FILE_LOG)
    
    logger.remove()  # 移除默认的终端输出处理器
    logger.add(
        log_file_path,  # 替换为你想要的文件路径
        level="DEBUG",  # 记录DEBUG及以上级别的日志
        enqueue=True,  # 多进程安全
        encoding="utf-8",  # 使用UTF-8编码
        # format="{time:YYYY-MM-DD HH:mm:ss.SSS} - {function}({line}) [{level}] - {message}"  # 自定义格式
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} - [{level}] - {message}"  # 自定义格式
    )


def print_error_informantion_and_exit( func_name: str, error_str: str ):
    """
    功能：
        打印错误信息并退出程序

    参数：
        func_name: 函数名
        error_str: 错误信息
        
    返回：
        None
    """
    print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:{func_name}]{config.COLOR_RESET} {error_str}", file=sys.stderr)
    exit(1)


def args_normalize_path(path):
    """
    功能：
        纯字符串层面的路径规范化处理（不涉及实际文件系统）

    规则：
      - 统一分隔符为 `/`
      - 处理 `.` 和 `..`（仅字符串层面）
      - 不强制添加或删除结尾 `/`
      - 保留原始路径类型（绝对/相对）
      - Windows 盘符转为 `C:/` 格式

    参数：
        path: 待处理的路径字符串

    返回：
        处理后的路径字符串
    """

    path = str(path).strip()

    # 统一转换分隔符（\ → /）
    path = path.replace("\\", "/")

    # 记录是否以 / 结尾
    ends_with_slash = path.endswith("/")

    # 处理 Windows 盘符路径（如 C:\ → C:/）
    if re.match(r'^[A-Za-z]:', path):
        drive = path[0].upper()
        rest = path[2:].lstrip("/")
        path = f"{drive}:/{rest}" if rest else f"{drive}:/"
        return path  # Windows 路径不处理结尾 /

    # 使用 normpath 处理 . 和 ..（但会去掉结尾 /）
    path = os.path.normpath(path).replace("\\", "/")

    # 还原用户输入的结尾 /
    if ends_with_slash and path != "/":
        path += "/"

    return path

# 全局中断标志
interrupted = False 

def handle_interrupt(signum, frame):
    """全局中断信号处理器"""
    global interrupted
    interrupted = True
    logger.warning("收到中断信号，正在停止任务...")
    print(f"{config.COLOR_RED}收到中断信号，正在停止任务...{config.COLOR_RESET}")


def register_interrupt_handler():
    """注册中断信号处理器"""
    global interrupted
    if not interrupted:
        signal.signal(signal.SIGINT, handle_interrupt)
        signal.signal(signal.SIGTERM, handle_interrupt)



# 测试函数执行耗时的装饰器
def time_decorator(func):
    """
    功能：
        统计函数执行耗时
    
    参数：
        func: 被装饰的函数
        
    返回：
        被装饰函数的返回值
    """
    def wrapper(*args, **kwargs):
        start_time = time.time()
        result = func(*args, **kwargs)
        end_time = time.time()
        func_cost_time = round(end_time -start_time, 3)
        print(f"{config.COLOR_RED}函数 {func.__name__} 执行耗时: {func_cost_time} 秒{config.COLOR_RESET}")
        return result
    return wrapper


def time_imports(func):
    """
    功能：
        统计导入模块的耗时
    
    参数：
        func: 被装饰的函数

    返回：
        被装饰函数的返回值
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        original_import = __import__

        def timed_import(name, *args, **kwargs):
            start_time = time.perf_counter()
            module = original_import(name, *args, **kwargs)
            end_time = time.perf_counter()
            print(f"导入模块 {name} 耗时: {end_time - start_time:.6f} 秒")
            return module

        # 临时替换 __import__ 以计时
        builtins = __import__("builtins")
        builtins.__import__ = timed_import

        try:
            result = func(*args, **kwargs)
        finally:
            # 恢复原始 __import__
            builtins.__import__ = original_import

        return result
    return wrapper




def func_cost_time(func):
    """
    函数装饰器，为函数添加执行前后时间耗时计算，使用datetime获取时间
    Args:
        func: 被装饰的函数
    Returns:
        wrapper: 包装后的函数
    """
    from functools import wraps
    
    @wraps(func)
    def wrapper(*args, **kwargs):
        start_time = datetime.now()
        result = func(*args, **kwargs)
        end_time = datetime.now()
        # 计算耗时
        cost_time = end_time - start_time
        # 转换为毫秒
        cost_time_ms = cost_time.total_seconds() * 1000
        print(f"{config.COLOR_GREEN}[DEBUG]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:{func.__name__}]{config.COLOR_RESET} 执行耗时: {cost_time_ms:.2f}ms.")
        return result
    return wrapper
