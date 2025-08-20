# -*- coding: utf-8 -*-
import base64
import csv
import os
import re
import sys
import zipfile
import tarfile

from pathlib import Path

from src.sshexec_core import parse_args

from src.sshexec_config import DEFAULT_TIMEOUT_CONNECT, DEFAULT_TIMEOUT_CMD, DEFAULT_TIMEOUT_UPLOAD, DEFAULT_TIMEOUT_CLEANUP, DEFAULT_TIMEOUT_DOWNLOAD
from src.sshexec_config import TOOL_NAME, VERSION, DEFAULT_SUDO_MODE, DEFAULT_DOWNLOAD_NUMBERS, DEFAULT_PORT, DEFAULT_USER, DEFAULT_PASSWORD
from src.sshexec_config import COLOR_CYAN, COLOR_GREEN, COLOR_RED, COLOR_YELLOW, COLOR_BLUE, COLOR_RESET


from src.sshexec_tools import tools_get_user_confirmation

def utils_arguments_confirm( args, nodes ):
    """输出显示参数信息并确认执行"""

    # 构建标题横幅
    title = f"           {TOOL_NAME} - 执行参数确认           "
    border = "═" * (len(title) + 10)
    
    print(f"\n{COLOR_CYAN}╔{border}╗{COLOR_RESET}")
    print(f"{COLOR_CYAN}║  {title}  ║{COLOR_RESET}")
    print(f"{COLOR_CYAN}╚{border}╝{COLOR_RESET}\n")
    
    # 1.构建信息表格
    info_table = []
    
    # 2. 填充参数信息
    if args.c:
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

    
    # 5. 确认提示
    print("\n" + "═" * (len(title) + 4))
    if not args.disinteractive:
        # 获取用户确认
        if not tools_get_user_confirmation(f"\n{COLOR_YELLOW}请核实上述参数，是否执行（ Enter = Yes ）：{COLOR_RESET}", yorn=True):
            print(f"{COLOR_YELLOW}操作已取消{COLOR_RESET}")
            sys.exit(1)
        print(f"{COLOR_GREEN}开始执行...{COLOR_RESET}\n")
    else:
        print(f"{COLOR_YELLOW} [非交互模式] 直接执行{COLOR_RESET}\n")


def final_csplicing_command(args):
    """最终拼接命令"""
    if not args.c:
        return ""
    
    # 处理多命令分割和清理
    commands = re.split(r'[;\n]', args.c)
    content = '\n'.join([cmd.strip() for cmd in commands if cmd.strip()])
    
    # 处理sudo模式
    if args.m == 'sudo':
        content = f"sudo {content}"
    
    # 处理超时设置
    timeout_parts = []
    if args.t:
        timeout_values = args.t.split('-')
        if len(timeout_values) >= 2:
            # 连接超时和命令执行超时
            timeout_parts.append(f"connect_timeout={timeout_values[0]}")
            timeout_parts.append(f"command_timeout={timeout_values[1]}")
            if len(timeout_values) >= 3:
                # 上传超时
                timeout_parts.append(f"upload_timeout={timeout_values[2]}")
    
    # 构建最终命令
    final_command = content
    
    # 如果有超时设置，添加环境变量
    if timeout_parts:
        env_vars = " ".join([f"export {part};" for part in timeout_parts])
        final_command = f"{env_vars} {final_command}"
    
    return final_command

        





def validate_args(args, parser, nodes):
    if args.s:
        args.mode = 's'
        try:
            validate_script_security(args.s)
        except SecurityCheckError as e:

            print_security_warnings(e, mode='script')
            if args.disinteractive:
                print(f"\033[93m非交互模式直接继续执行！\033[0m")
            else:
                try:
                    choice = input("\033[93m确认继续执行？(y/n) \033[0m").lower()
                except KeyboardInterrupt:
                    print(f"\n\033[93m操作已被用户取消\033[0m")
                    sys.exit(0)
                if choice != 'y':
                    print(f"\033[93m操作已被用户取消\033[0m")
                    sys.exit(0)
                print(f"\033[93m注意：您选择忽略安全检查继续执行！\033[0m\n")

        if os.path.getsize(args.s) == 0:
            parser.error("错误: 脚本文件为空")
        with open(args.s, 'rb') as f:
            content = f.read()
            if b'\r\n' in content:
                parser.error("错误：脚本使用了 Windows 换行符（CRLF），请转换为 Linux 换行符（LF）后再运行。")
            elif b'\r' in content and b'\n' not in content:
                parser.error("错误：脚本使用了 macOS 换行符（CR），请转换为 Linux 换行符（LF）后再运行。")

    if args.c:
        args.mode = 'cmd'
        if not args.c.strip():
            parser.error("错误: -c 参数不能为空")
        try:
            validate_command_security(args.c)
        except SecurityCheckError as e:

            print_security_warnings(e, mode='command')
            if args.disinteractive:
                print(f"\033[93m非交互模式直接继续执行！\033[0m")
            else:
                try:
                    choice = input("\033[93m确认继续执行？(y/n) \033[0m").lower()
                except KeyboardInterrupt:
                    print(f"\n\033[93m操作已被用户取消\033[0m")
                    sys.exit(0)
                if choice != 'y':
                    print(f"\033[93m操作已被用户取消\033[0m")
                    sys.exit(0)
                print(f"\033[93m注意：您选择忽略安全检查继续执行！\033[0m\n")

    if args.p:
        local_path = os.path.abspath(args.p)
        if not os.path.exists(local_path):
            parser.error(f"错误: 上传路径 {local_path} 不存在")
        
        if os.path.isfile(local_path) and not os.access(local_path, os.R_OK):
            parser.error(f"错误: 文件 {local_path} 不可读")
        
        if os.path.isdir(local_path) and not any(os.listdir(local_path)):
            parser.error(f"错误: 上传目录 {local_path} 为空")


    if args.n < 0 or args.n > 10000:
        parser.error("错误: 线程数必须为 0 - 10000 之间的整数")
    args.n = min(args.n, len(nodes)) or len(nodes)
    args.n = max(1, args.n)
    return args


def utils_zip_latest_history():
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

    # 判断并处理
    if (len(cmd_str) > 1 and 
        cmd_str[0] == cmd_str[-1] and 
        not cmd_str[0].isalnum() and 
        cmd_str[0] not in forbidden_chars):
        
        removed_symbol = cmd_str[0]  # 记录被移除的符号
        cmd_str = cmd_str[1:-1]     # 实际移除操作
        return removed_symbol, cmd_str
    else:
        return removed_symbol = None, cmd_str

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

def rename_nodelog_folders(log_base):
    import shutil

    nodelog_dir = os.path.join(log_base, 'nodelogs')
    if not os.path.exists(nodelog_dir):
        return

    for category in os.listdir(nodelog_dir):
        category_dir = os.path.join(nodelog_dir, category)
        if os.path.isdir(category_dir):
            log_files = [f for f in os.listdir(category_dir) if f.endswith('.log')]
            count = len(log_files)

            new_category_name = f"{category}-{count}"
            new_category_dir = os.path.join(nodelog_dir, new_category_name)

            if os.path.exists(new_category_dir):
                try:
                    shutil.rmtree(new_category_dir) 
                    print(f"[INFO] 已清理旧目录: {new_category_dir}")
                except Exception as e:
                    print(f"[ERROR] 清理旧目录失败: {new_category_dir} - {str(e)}")
                    continue  
            try:
                os.rename(category_dir, new_category_dir)
            except PermissionError as e:
                print(f"[ERROR] 权限不足，无法重命名目录: {category_dir} -> {new_category_dir}")
                print(f"[ERROR] 详情: {str(e)}")
            except Exception as e:
                print(f"[ERROR] 重命名目录失败: {str(e)}")

def convert_combined_log_to_xlsx(log_base):
    import openpyxl

    try: 
        combined_log_path = os.path.join(log_base, "combined.log")
        if not os.path.exists(combined_log_path):
            raise FileNotFoundError(f"合并日志文件 {combined_log_path} 不存在")
        if os.path.getsize(combined_log_path) == 0:
            raise ValueError("合并日志文件为空")

        xlsx_path = os.path.join(log_base, "combined.xlsx")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "执行日志"
        
        ws.column_dimensions['A'].width = 16  
        ws.column_dimensions['B'].width = 70  
        ws.column_dimensions['C'].width = 100 
        
        header = ["IP地址", "日志内容", "输出详情"]
        ws.append(header)
        from openpyxl.styles import Font
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FF0000")

        ws.freeze_panes = 'A2'  
        ws.auto_filter.ref = 'A1:C1' 

        log_pattern = re.compile(
            r'^【(?P<ip>\d+\.\d+\.\d+\.\d+)】'
            r'(?P<content>.*?)(?:》》)?'
            r'(?P<detail>》》.*)?$'  
        )

        ansi_escape = re.compile(r'\x1B\[[0-?]*[ -/]*[@-~]')
        non_printable = re.compile(r'[\x00-\x1F\x7F-\x9F]')

        with open(combined_log_path, 'r', encoding='utf-8') as f:
            for line in f:
                try:
                    clean_line = ansi_escape.sub('', line)
                    clean_line = non_printable.sub('', clean_line).strip()
                    if not clean_line:
                        continue
                    if clean_line.startswith("===="):
                        ws.append(["", "分隔线", ""])
                        continue
                    if clean_line.startswith("时间:"):
                        ws.append(["", clean_line.replace("开始", "").replace("结束", "").strip(), ""])
                        continue
                    match = log_pattern.match(clean_line)
                    if match:
                        ip = match.group('ip')
                        content = match.group('content').strip()
                        detail = match.group('detail') or ""
                        if detail:
                            ws.append([ip, "》》", detail[2:].strip()]) 
                        else:
                            ws.append([ip, content, ""])
                    else:
                        ws.append(["", clean_line, ""])
                        
                except Exception as e:
                    print(f"处理行时出错：{str(e)}")
                    raise
        try:
            wb.save(xlsx_path)
        except PermissionError:
            raise PermissionError("请关闭Excel文件后重试")
            
    except ImportError:
        print(f"{'错误：缺少openpyxl库，请执行 pip install openpyxl'}")
        raise
    except Exception as e:
        print(f"生成Excel失败：{str(e)}")
        if os.path.exists(xlsx_path):
            try: os.remove(xlsx_path)
            except: pass
        raise

def merge_nodelogs_to_combined(log_base):
    from collections import defaultdict
    combined_path = os.path.join(log_base, "combined.log")
    nodelog_dir = os.path.join(log_base, "nodelogs")
    
    category_stats = defaultdict(list)
    for category in os.listdir(nodelog_dir):
        category_dir = os.path.join(nodelog_dir, category)
        if os.path.isdir(category_dir):
            for filename in os.listdir(category_dir):
                if filename.endswith(".log"):
                    ip = filename.split(".log")[0]
                    if not re.match(r"^(\d{1,3}\.){3}\d{1,3}$", ip):
                        continue
                    category_stats[category].append((ip, os.path.join(category_dir, filename)))
    
    sorted_categories = sorted(category_stats.items(), key=lambda x: len(x[1]))
    
    log_files = []
    for category, files in sorted_categories:
        sorted_files = sorted(files, key=lambda x: tuple(map(int, x[0].split('.'))))
        log_files.append((category, len(sorted_files), sorted_files))
    
    with open(combined_path, "w", encoding="utf-8") as combined_file:
        for category, count, files in log_files:
            for ip, file_path in files:
                with open(file_path, "r", encoding="utf-8") as log_file:
                    combined_content = log_file.read()
                    combined_file.write(combined_content)
                    combined_file.write("\n" + "="*80 + "\n")

