# -*- coding: utf-8 -*-
# 辅助模块

# 系统或第三方模块
import os
import re
import sys
import zipfile
import tarfile
import shlex
from datetime import datetime
from pathlib import Path
from typing import Dict

# 自定义模块
import src.config as config
import src.dict as dict


def arguments_confirm( args, nodes ):
    """输出显示参数信息并确认执行"""

    # 检测并移除命令的边界符号
    remove_symbol, args.c = remove_cmd_fist_last_same_symbol(args.c)

    # 非交互模式
    if args.disinteractive:
        print(f"{config.COLOR_YELLOW} [非交互模式] 跳过执行参数确认环节，直接执行{config.COLOR_RESET}\n")
        return

    # 构建标题横幅
    title = f"           {config.TOOL_NAME} - 执行参数确认           "
    border = "═" * (len(title) + 10)
    
    print(f"\n{config.COLOR_CYAN}╔{border}╗{config.COLOR_RESET}")
    print(f"{config.COLOR_CYAN}║  {title}  ║{config.COLOR_RESET}")
    print(f"{config.COLOR_CYAN}╚{border}╝{config.COLOR_RESET}\n")
    
    # 1.构建显示信息的表格
    info_table = []
    
    # 2. 填充参数信息
    if args.c:
        if remove_symbol:
            print(f"{config.COLOR_YELLOW}▶ 重要提示      : {config.COLOR_RESET}系统检测并移除了命令的边界符号 [ {config.COLOR_RED}{remove_symbol}{config.COLOR_RESET} ] \n")
        info_table.append(("执行模式", "命令模式"))
        info_table.append(("执行命令", args.c))
        info_table.append(("", ""))
    if args.s:
        info_table.append(("执行模式", "脚本模式"))
        info_table.append(("脚本路径", args.s))
        info_table.append(("", ""))
    if args.e:
        info_table.append(("环境变量", args.e))
        info_table.append(("", ""))
    if args.u:
        info_table.append(("执行模式", "上传模式"))
        info_table.append(("本地路径", args.u))
        info_table.append(("远程路径", args.p))
        info_table.append(("", ""))
    if args.d:
        info_table.append(("执行模式", "下载模式"))
        info_table.append(("远程路径", args.d))
        info_table.append(("本地路径", args.p))
        info_table.append(("", ""))

    info_table.append(("CSV文件路径", args.f))
    info_table.append(("权限模式", args.m))
    info_table.append(("", ""))
    info_table.append(("目标节点数", len(nodes)))
    if args.c or args.s:
        info_table.append(("并发线程数", len(nodes) if args.n == 0 else args.n))
        info_table.append(("", ""))

    # 3. 超时设置
    if args.t:
        timeouts = args.t.split('-')
        timeout_info = f"连接超时: {timeouts[0]}s, 执行超时: {timeouts[1]}s"
        info_table.append(("超时设置", timeout_info))
        
    # 打印信息表格
    max_label_len = max(len(label) for label, _ in info_table if label)  # 基础字符长度

    for label, value in info_table:
        if not label and not value:
            print()
        else:
            # 动态计算中英文混合的实际显示宽度差
            chinese_count = sum(1 for c in label if '\u4e00' <= c <= '\u9fff')
            english_count = len(label) - chinese_count
            real_width = english_count + chinese_count * 2
            
            # 计算需要补偿的空格数（关键调整：减去基础len已包含的1单位宽度）
            padding = max_label_len - len(label) + (real_width - len(label)) - 1
            
            display_label = label + ' ' * padding
            print(f"{config.COLOR_GREEN}▶ {display_label}: {config.COLOR_RESET}{config.COLOR_BLUE}{value}{config.COLOR_RESET}")

    # 4. 显示-p参数内容 (如果有)
    if args.p and args.d is None:
        print(f"\n{config.COLOR_YELLOW}📁 附加文件/目录内容 (-p 参数):{config.COLOR_RESET}")
        try:
            p_path = Path(args.p)
            if p_path.is_file():
                print(f"└── {p_path.name} (文件)")
            elif p_path.is_dir():
                print(f"└── {p_path.name}/")
                for i, item in enumerate(p_path.iterdir()):
                    prefix = "    ├──" if i < len(list(p_path.iterdir()))-1 else "    └──"
                    if item.is_dir():
                        print(f"{prefix} {item.name}/")
                    else:
                        print(f"{prefix} {item.name}")
        except Exception as e:
            print(f"{config.COLOR_YELLOW}[警告] 无法解析路径内容: {e}{config.COLOR_RESET}")
            sys.exit(1)

    
    # 5. 获取用户确认
    print("\n" + "═" * (len(title) + 4))
    if not get_user_confirmation(f"\n{config.COLOR_YELLOW}是否执行上述参数？{config.COLOR_RESET}", yorn=True):
        print(f"{config.COLOR_YELLOW}操作已取消{config.COLOR_RESET}")
        sys.exit(1)
    print(f"{config.COLOR_GREEN}开始执行...{config.COLOR_RESET}\n")


def get_user_confirmation(prompt, yorn=False):
    """获取用户确认的通用函数，优雅处理 Ctrl+C """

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

    history_dir = config.DEFAULT_HISTORYS_DIR

    # -z 参数需要单独使用，与所有其他参数互斥
    if args.z:
        if len(sys.argv) > 2:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -z 模式不能与其他参数一起使用", file=sys.stderr)
            sys.exit(1)

    if not os.path.isdir(history_dir):
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:package_latest_history]{config.COLOR_RESET} 历史记录目录 '{history_dir}' 不存在", file=sys.stderr)
        print("提示: 请先至少一次执行任务以生成历史记录")
        exit(1)

    log_dirs = [d for d in os.listdir(history_dir) if os.path.isdir(os.path.join(history_dir, d))]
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
    zip_path = os.path.join(working_dir, f"{package_name}.zip")
    tar_path = os.path.join(working_dir, f"{package_name}.tar")


    # 筛选已存在的 ZIP 文件并删除
    zip_pattern = re.compile(r'log-\d{8}_\d{6}\.zip') 
    existing_zip_files = [f for f in os.listdir(working_dir) if zip_pattern.match(f)]
    for f in existing_zip_files:
        file_path = os.path.join(working_dir, f)
        os.remove(file_path)
        print(f"已删除旧打包文件 {f}")

    # 筛选已存在的 TAR 文件并删除
    tar_pattern = re.compile(r'log-\d{8}_\d{6}\.tar') 
    existing_tar_files = [f for f in os.listdir(working_dir) if tar_pattern.match(f)] 
    for f in existing_tar_files:
        file_path = os.path.join(working_dir, f)
        os.remove(file_path)
        print(f"已清理当前路径下旧打包文件 {f}")

    success = False
    # 尝试使用 ZIP 打包
    if not success:
        try:
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_STORED) as zipf:
                source_dir = os.path.join(history_dir, latest_log_dir)
                for root, _, files in os.walk(source_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        arcname = os.path.relpath(file_path, source_dir)
                        zipf.write(file_path, arcname)
            print(f"ZIP打包成功: {os.path.basename(zip_path)}")
            success = True
        except Exception as e:
            print(f"ZIP打包失败: {str(e)}", file=sys.stderr)

    # 如果 ZIP 打包失败，尝试使用 TAR 打包
    if not success:
        try:
            source_dir = os.path.join(history_dir, latest_log_dir)
            with tarfile.open(tar_path, "w") as tar:
                tar.add(source_dir, arcname=os.path.basename(source_dir))
            print(f"TAR打包成功: {os.path.basename(tar_path)}")
            success = True
        except Exception as e:
            print(f"TAR打包失败: {str(e)}", file=sys.stderr)

    if not success:
        print("未找到可用的打包工具 (zipfile 或 tarfile)", file=sys.stderr)
     
def remove_cmd_fist_last_same_symbol(cmd_str):
    """去除 cmd 命令 首尾相同的特殊符号"""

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

    # 检查一下当前系统环境
    if os.name != 'posix':
        return

    if not os.path.isdir(config.DEFAULT_HISTORYS_DIR):
        print("错误: 历史记录目录 (historys) 不存在")
        return

    # 获取historys目录下所有子目录，并按创建时间倒序排序
    log_dirs = []
    for entry in os.scandir(config.DEFAULT_HISTORYS_DIR):
        if entry.is_dir():
            log_dirs.append(entry)
    # 按创建时间排序，最新在前
    log_dirs.sort(key=lambda x: x.stat().st_ctime, reverse=True)

    if not log_dirs:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:package_latest_history]{config.COLOR_RESET} 历史记录目录 '{config.DEFAULT_HISTORYS_DIR}' 中没有日志文件夹", file=sys.stderr)
        print("提示: 请先至少一次执行任务以生成历史记录")
        return

    latest_log_dir = log_dirs[0].name
    latest_link = os.path.join(os.getcwd(), 'latest_history')

    try:
        if os.path.exists(latest_link):
            if os.path.islink(latest_link):
                os.remove(latest_link)
            else:
                print(f"警告: 已存在同名文件 {latest_link}，无法创建符号链接")
                return
        os.symlink(latest_log_dir, latest_link)
        print(f"成功创建符号链接: {latest_link} -> {latest_log_dir}")
    except OSError as e:
        print(f"创建符号链接失败: {str(e)}")
        if e.errno == 1:
            print("提示: 请尝试使用管理员/root权限运行")


def async_classify_error(error_text: str) -> str:
    """根据连接时的错误文本内容进行分类"""
    
    # 转换为小写进行匹配
    error_lower = error_text.lower()
    
    for category, keywords in dict.ERROR_CATEGORIES.items():
        # 获取单个中文的多个关键词
        for keyword in keywords:
            # 检查关键词是否在错误文本中
            if keyword in error_lower:
                return category

    return "未知连接错误"


def create_log_dir(args) -> str:
    """创建日志目录"""
    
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
    log_dir = os.path.join(config.DEFAULT_HISTORYS_DIR, f"{timestamp}_{file_name}")
    
    # 生成日志目录（创建完整路径）
    os.makedirs(log_dir, exist_ok=True)

    return log_dir

def parse_env_variables(env_str: str) -> Dict[str, str]:
    """
    将用户输入的环境变量字符串转换为字典
    
    Args:
        env_str: 环境变量字符串，支持多种分隔符格式
        
    Returns:
        标准化后的环境变量字典
    """
    if not env_str or not env_str.strip():
        return {}
    
    # 将各种键值分隔符统一替换为冒号
    normalized_str = re.sub(r'[=:]', ':', env_str)
    
    # 将各种变量分隔符统一替换为逗号
    normalized_str = re.sub(r'[,\s;]+', ',', normalized_str)
    
    # 分割键值对
    env_pairs = []
    for pair in normalized_str.split(','):
        pair = pair.strip()
        if pair and ':' in pair:
            env_pairs.append(pair)
    
    # 构建字典
    env_dict = {}
    for pair in env_pairs:
        key, value = pair.split(':', 1)
        key = key.strip()
        value = value.strip()
        
        # 移除值可能存在的引号
        if (value.startswith('"') and value.endswith('"')) or \
           (value.startswith("'") and value.endswith("'")):
            value = value[1:-1]
        
        if key:  # 确保键不为空
            env_dict[key] = value
    
    return env_dict


import shlex

def add_sudo_to_commands(cmd_string: str) -> str:
    """
    在命令行中的每个独立命令前添加 sudo 前缀，并生成完整的 bash -c 执行命令
    
    参数:
        cmd_string: 原始命令行字符串，可能包含多个命令和分隔符
        
    返回:
        完整的 bash -c 执行命令，每个子命令前都添加了 sudo，所有特殊字符已正确转义
    """

    # 使用 shlex.split 智能拆分命令行，正确处理引号、转义符和注释
    tokens = shlex.split(cmd_string, comments=True)
    
    if not tokens:
        return "bash -c ''"  # 返回空的 bash 命令
    
    result = []
    i = 0
    n = len(tokens)
    
    # 处理第一个命令
    result.append("sudo " + tokens[i])
    i += 1
    
    # 遍历剩余的 tokens
    while i < n:
        if tokens[i] in ['&&', '||', ';', '|', '&']:
            result.append(" " + tokens[i] + " ")
            i += 1
            if i < n and tokens[i] not in ['&&', '||', ';', '|', '&']:
                result.append("sudo " + tokens[i])
                i += 1
        else:
            # 添加空格分隔普通 token
            result.append(" " + tokens[i])
            i += 1
    
    # 将结果拼接成完整命令
    processed_command = "".join(result)
    
    # 使用 shlex.quote 进行安全转义，处理所有特殊字符
    # 然后将转义后的命令包装在 bash -c 中
    escaped_command = shlex.quote(processed_command)
    full_command = f"bash -c {escaped_command}"

    return full_command

