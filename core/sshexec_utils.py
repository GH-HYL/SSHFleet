# -*- coding: utf-8 -*-
import sys
import os
import re

# from core.sshexec_check import check_arguments

COLOR_GREEN = "\033[32m"                # 绿色
COLOR_RED = "\033[31m"                  # 红色
COLOR_CYAN = "\033[36m"                 # 青色
COLOR_YELLOW = "\033[33m"               # 黄色
COLOR_RESET = "\033[0m"                 # 重置颜色

def parse_args():
    import argparse
    from core.sshexec_config import (TOOL_NAME, VERSION, DEFAULT_SUDO_MODE, DEFAULT_TIMEOUT)
    parser = argparse.ArgumentParser(
        description=f"\n{TOOL_NAME} v{VERSION} - SSH 批量执行和下载工具\n"
                    "\n模式说明:\n"
                    "  执行模式: 使用 -c 或 -s 或 -g 或 -z 参数（互斥）\n"
                    "  模式说明：以上模式分别用于执行命令、执行脚本、下载远程文件或目录、打包日志\n"
                    "\n示例：\n"
                    "  执行命令: python3 sshexec.py -c \"ls -l\" -f nodes.csv -p /root/myfile.txt（-p 选填）\n"
                    "  执行脚本: python3 sshexec.py -s script.sh -f nodes.csv -p /root/myfile.txt（-p 选填）\n"
                    "  下载文件: python3 sshexec.py -g \"/path/to/remote\" -f nodes.csv\n"
                    "  打包日志: python3 sshexec.py -z",
        formatter_class=argparse.RawTextHelpFormatter,
        usage=f"\npython3 {TOOL_NAME}.py  ( -c | -s | -g | -z )  ( -f ) [其他可选参数]\n"
    )
    try:
        parser.add_argument('-c', metavar='command', help='⚠ （必填）⚠ （命令模式）          远程执行命令')
        parser.add_argument('-s', metavar='script', help='⚠ （必填）⚠ （脚本模式）          远程执行脚本')
        parser.add_argument('-f', metavar='file', help='⚠ （必填）⚠                       节点信息的 CSV 文件')
        parser.add_argument('-d', metavar='download', help='⚠ （可选）⚠ （下载模式）          远程下载文件或目录路径（绝对路径）')
        parser.add_argument('-n', metavar='number', type=int, default=0, help='  （选填）   [默认值: 0]          工作线程数，0 表示最大并发线程数执行，其他值为指定并发线程数。')
        parser.add_argument('-p', metavar='packages', help='  （选填）                        上传文件或目录路径')
        parser.add_argument('-m', metavar='mode', choices=['direct', 'sudo'], default=DEFAULT_SUDO_MODE, help=f'  （选填）   [默认值: {DEFAULT_SUDO_MODE}]       执行命令或脚本的权限模式 ，“direct” 为普通执行，“sudo” 为以 sudo 权限执行')
        parser.add_argument('-t', metavar='timeout', default=DEFAULT_TIMEOUT, help=f'  （选填）   [默认值: {DEFAULT_TIMEOUT}]   设置连接和执行超时时间（秒），格式：连接超时-命令执行超时-上传超时')
        parser.add_argument('-z', action='store_true', help='            （打包模式）           打包最新日志，注意：打包前会删除当前旧打包文件')
        parser.add_argument('--disinteractive', action='store_true', help='                                  取消交互确认，直接执行命令')
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:parse_args]{COLOR_RESET} 参数配置失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 未提供任何参数，输出帮助信息
    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    args = parser.parse_args()
    check_arguments(args, parser)

    return parser, args

def check_arguments(args, parser):
    '''检查命令行参数的有效性'''

    # windows路径兼容处理
    if args.s:
        args.s = args.s.replace("\\", "/")
    if args.f:
        args.f = args.f.replace("\\", "/")

    # -z 参数需要单独使用，与所有其他参数互斥
    if args.z:
        if len(sys.argv) > 2:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -z 模式不能与其他参数一起使用", file=sys.stderr)
            sys.exit(1)

    # 检查互斥参数
    lock_args = [args.c, args.s, args.d, args.z]
    if sum(1 for arg in lock_args if arg) != 1:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} 必须指定且只能指定一个执行模式参数：-c、-s、-d 或 -z", file=sys.stderr)
        sys.exit(1)


    # -f 参数检查
    if not args.z:
        if not args.f:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} 必须指定 -f 参数，指定节点信息的 CSV 文件", file=sys.stderr)
            
            sys.exit(1)



    if args.d:
        if args.c or args.s or args.p:
            parser.error("错误: -g 模式不能与 -c、-s 或 -p 参数同时使用")
        if not args.d.startswith('/'):
            parser.error("错误: 远程路径必须是绝对路径(以/开头)")

    if args.m:
        if args.m not in ['direct', 'sudo']:
            parser.error("错误: -m 参数值必须是 'direct' 或 'sudo'，当前值为：{args.m}")



def utils_package_latest_history():
    '''打包最新的历史记录日志文件为 ZIP 或 TAR 格式'''
    import zipfile
    import tarfile

    history_dir = 'historys'
    if not os.path.isdir(history_dir):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:utils_package_latest_history]{COLOR_RESET} 历史记录目录 '{history_dir}' 不存在", file=sys.stderr)
        print("提示: 请先执行至少一次命令或脚本以生成历史记录")
        exit(1)

    log_dirs = [d for d in os.listdir(history_dir) if os.path.isdir(os.path.join(history_dir, d))]
    if not log_dirs:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:utils_package_latest_history]{COLOR_RESET} 历史记录目录 '{history_dir}' 中没有日志文件夹", file=sys.stderr)
        print("提示: 请先执行至少一次命令或脚本以生成历史记录")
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
     

def read_nodes(csv_path):
    from core.sshexec_config import DEFAULT_PORT, DEFAULT_USER, DEFAULT_PASSWORD
    import csv
    import base64
    
    if not csv_path.endswith('.csv'):
        print(f"错误: {csv_path} 不是 CSV 文件")
        sys.exit(1)
    
    default_pwd = ""
    if DEFAULT_PASSWORD:
        try:
            default_pwd = base64.b64decode(DEFAULT_PASSWORD.encode()).decode('utf-8')
        except Exception as e:
            print(f"错误: 默认密码BASE64解码失败 - {str(e)}")
            sys.exit(1)
    
    nodes = []
    ip_set = set()
    line_count = 0
    
    try:
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.reader(f, delimiter=',', skipinitialspace=True)
            
            for row_idx, row in enumerate(reader, 1):
                line_count += 1
                
                if not row or not any(field.strip() for field in row):
                    print(f"提示: 第{row_idx}行为空，已跳过")
                    continue
                    
                if len(row) == 1:
                    parts = [x.strip() for x in row[0].split(None, 1)]
                    if len(parts) > 1:
                        row = parts[:2] + [''] 
                    else:
                        row = [parts[0], '', ''] 
                elif len(row) < 3:
                    row += [''] * (3 - len(row))
                
                row = row[:4]
                
                try:
                    ip = row[0].strip()
                    if not ip:
                        print(f"错误: {csv_path} 第{row_idx}行 - IP地址为空")
                        sys.exit(1)
                        
                    if ip in ip_set:
                        print(f"错误: {csv_path} 第{row_idx}行 - IP地址 {ip} 重复")
                        sys.exit(1)
                    ip_set.add(ip)
                    
                    port_str = row[1].strip() if len(row) > 1 else ''
                    if not port_str:
                        if not DEFAULT_PORT:
                            print(f"错误: {csv_path} 第{row_idx}行 - 端口为空且未配置默认端口")
                            print("提示: 请在配置文件中设置 DEFAULT_PORT 或在CSV中指定端口")
                            sys.exit(1)
                        port_str = DEFAULT_PORT
                    
                    if ':' in ip:
                        ip, port_str = ip.split(':', 1)
                        ip = ip.strip()
                        port_str = port_str.strip()
                        if not port_str:
                            print(f"错误: {csv_path} 第{row_idx}行 - 端口 '{port_str}' 不是数字")
                            sys.exit(1)
                    
                    try:
                        port = int(port_str)
                    except ValueError:
                        print(f"错误: {csv_path} 第{row_idx}行 - 端口 '{port_str}' 不是数字")
                        sys.exit(1)
                        
                    if not (1 <= port <= 65535):
                        print(f"错误: {csv_path} 第{row_idx}行 - 端口值 {port} 超出范围(1-65535)")
                        sys.exit(1)
                    
                    user = row[2].strip() if len(row) > 2 else ''
                    if not user:
                        if DEFAULT_USER:
                            user = DEFAULT_USER
                        else:
                            print(f"错误: {csv_path} 第{row_idx}行 - 用户名为空且未配置默认用户")
                            print("提示: 请在配置文件中设置 DEFAULT_USER 或在CSV中指定用户")
                            sys.exit(1)
                    
                    pwd = row[3].strip() if len(row) > 3 else ''
                    if not pwd:
                        pwd = default_pwd
                    
                    nodes.append((ip, port, user, pwd))
                    
                except ValueError as ve:
                    print(f"格式错误: {csv_path} 第{row_idx}行 - {str(ve)}")
                    sys.exit(1)
                except Exception as e:
                    print(f"处理错误: {csv_path} 第{row_idx}行 - {str(e)}")
                    sys.exit(1)
                    
        if line_count == 0:
            print(f"错误: {csv_path} 是空文件")
            sys.exit(1)
            
    except FileNotFoundError:
        print(f"错误: CSV文件不存在 - {csv_path}")
        sys.exit(1)
    except Exception as e:
        print(f"读取CSV失败: {str(e)}")
        sys.exit(1)
        
    if not nodes:
        print(f"错误: {csv_path} 中无有效节点")
        sys.exit(1)
        
    return nodes




def create_latest_log_symlink():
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

