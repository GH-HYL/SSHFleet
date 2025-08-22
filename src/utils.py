# -*- coding: utf-8 -*-
import base64
import csv
import os
import re
import sys
import zipfile
import tarfile

from pathlib import Path

from src.core import parse_args

from src.config import DEFAULT_TIMEOUT_CONNECT, DEFAULT_TIMEOUT_CMD
from src.config import TOOL_NAME, VERSION, DEFAULT_SUDO_MODE, DEFAULT_PORT, DEFAULT_USER, DEFAULT_PASSWORD
from src.config import COLOR_CYAN, COLOR_GREEN, COLOR_RED, COLOR_YELLOW, COLOR_BLUE, COLOR_RESET


from src.tools import tools_get_user_confirmation

def utils_arguments_confirm( args, nodes ):
    """输出显示参数信息并确认执行"""

    # 非交互模式
    if args.disinteractive:
        print(f"{COLOR_YELLOW} [非交互模式] 跳过执行参数确认，直接执行{COLOR_RESET}\n")
        return

    # 构建标题横幅
    title = f"           {TOOL_NAME} - 执行参数确认           "
    border = "═" * (len(title) + 10)
    
    print(f"\n{COLOR_CYAN}╔{border}╗{COLOR_RESET}")
    print(f"{COLOR_CYAN}║  {title}  ║{COLOR_RESET}")
    print(f"{COLOR_CYAN}╚{border}╝{COLOR_RESET}\n")
    
    # 1.构建显示信息的表格
    info_table = []
    
    # 2. 填充参数信息
    if args.c:
        # 检测并移除命令的边界符号
        remove_symbol, args.c = utils_remove_cmd_fist_last_same_symbol(args.c)
        if remove_symbol:
            print(f"{COLOR_YELLOW}▶ 重要提示      : {COLOR_RESET}系统检测并移除了命令的边界符号 [ {COLOR_RED}{remove_symbol}{COLOR_RESET} ] \n")


        info_table.append(("执行模式", "命令模式"))
        info_table.append(("执行命令", args.c))
        info_table.append(("", ""))
    if args.s:
        info_table.append(("执行模式", "脚本模式"))
        info_table.append(("脚本路径", args.s))
        info_table.append(("", ""))
    if args.u:
        info_table.append(("执行模式", "上传模式"))
        info_table.append(("本地路径", args.u))
        info_table.append(("远程路径", args.p if args.p else "默认路径"))
        info_table.append(("", ""))
    if args.d:
        info_table.append(("执行模式", "下载模式"))
        info_table.append(("远程路径", args.d))
        info_table.append(("本地路径", args.p if args.p else "默认路径"))
        info_table.append(("", ""))

    info_table.append(("CSV文件路径", args.f))
    info_table.append(("权限模式", args.m))
    info_table.append(("", ""))
    info_table.append(("目标节点数", len(nodes)))
    info_table.append(("并发线程数", len(nodes) if args.n is None else args.n))
    info_table.append(("", ""))

    # 3. 超时设置
    if args.t:
        timeouts = args.t.split('-')
        timeout_info = f"连接超时: {timeouts[0]}s, 执行超时: {timeouts[1]}s"
        if len(timeouts) == 3:
            timeout_info += f", 上传超时: {timeouts[2]}s"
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
            print(f"{COLOR_GREEN}▶ {display_label}: {COLOR_RESET}{COLOR_BLUE}{value}{COLOR_RESET}")

    # 4. 显示-p参数内容 (如果有)
    if args.p and args.d is None:
        print(f"\n{COLOR_YELLOW}📁 附加文件/目录内容 (-p 参数):{COLOR_RESET}")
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
            print(f"{COLOR_YELLOW}[警告] 无法解析路径内容: {e}{COLOR_RESET}")
            sys.exit(1)

    
    # 5. 获取用户确认
    print("\n" + "═" * (len(title) + 4))
    if not tools_get_user_confirmation(f"\n{COLOR_YELLOW}请核实上述参数，是否执行（ Enter = Yes ）：{COLOR_RESET}", yorn=True):
        print(f"{COLOR_YELLOW}操作已取消{COLOR_RESET}")
        sys.exit(1)
    print(f"{COLOR_GREEN}开始执行...{COLOR_RESET}\n")



def utils_zip_latest_history(args):
    '''打包最新的历史记录日志文件为 ZIP 或 TAR 格式'''

    history_dir = 'historys'

    # -z 参数需要单独使用，与所有其他参数互斥
    if args.z:
        if len(sys.argv) > 2:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -z 模式不能与其他参数一起使用", file=sys.stderr)
            sys.exit(1)

    if not os.path.isdir(history_dir):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:utils_package_latest_history]{COLOR_RESET} 历史记录目录 '{history_dir}' 不存在", file=sys.stderr)
        print("提示: 请先至少一次执行任务以生成历史记录")
        exit(1)

    log_dirs = [d for d in os.listdir(history_dir) if os.path.isdir(os.path.join(history_dir, d))]
    if not log_dirs:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:utils_package_latest_history]{COLOR_RESET} 历史记录目录 '{history_dir}' 中没有日志文件夹", file=sys.stderr)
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
     
def utils_remove_cmd_fist_last_same_symbol(cmd_str):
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

def utils_create_latest_log_symlink():
    if not os.path.isdir('historys'):
        print("错误: 历史记录目录 (historys) 不存在")
        return

    # 获取historys目录下所有子目录，并按创建时间倒序排序
    log_dirs = []
    for entry in os.scandir('historys'):
        if entry.is_dir():
            log_dirs.append(entry)
    # 按创建时间排序，最新在前
    log_dirs.sort(key=lambda x: x.stat().st_ctime, reverse=True)

    if not log_dirs:
        print("错误: 历史记录目录中没有日志文件夹")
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
