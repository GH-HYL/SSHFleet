# -*- coding: utf-8 -*-
# SSHexec 检查文件

# 系统模块导入
import base64
import re
import csv
import ipaddress
import os
import paramiko
import getpass
import sys

from importlib.metadata import version

# 源代码模块导入

from src.rules import DANGEROUS_PATTERNS

from src.config import DEFAULT_TIMEOUT_CONNECT, DEFAULT_TIMEOUT_CMD
from src.config import DEFAULT_SUDO_MODE, DEFAULT_PORT, DEBUG, DEFAULT_USER, DEFAULT_PASSWORD
from src.config import COLOR_CYAN, COLOR_GREEN, COLOR_RED, COLOR_YELLOW, COLOR_RESET

from src.tools import tools_get_user_confirmation


#aaaaa 定位注释，无视即可
def check_all(args):

    # 执行配置文件检查
    try:
        check_configs()
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_all]{COLOR_RESET} 配置文件检查失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 执行系统环境依赖检查
    try:
        check_dependencies()
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_all]{COLOR_RESET} 系统环境依赖检查失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    if not args.disinteractive:
        try:
            if args.c:
                check_cmd_dangerous_patterns(args.c)
            elif args.s:
                check_cmd_dangerous_patterns(args.s)
        except Exception as e:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_all]{COLOR_RESET} 危险命令筛查失败: {str(e)}", file=sys.stderr)
            sys.exit(1)
    else:
        print(f"{COLOR_YELLOW}[WARNING]{COLOR_RESET} [非交互模式] 忽略危险命令筛查存在风险，请注意！{COLOR_RESET}`\n")

    if DEBUG:
        print(f"{COLOR_CYAN}[DEBUG]{COLOR_RESET}{COLOR_YELLOW}[function:check_all]{COLOR_RESET} 执行全量检查函数成功")

def check_arguments(args):
    '''检查命令行参数的有效性'''


    # windows路径兼容处理
    if args.s:
        args.s = args.s.replace("\\", "/")
    if args.f:
        args.f = args.f.replace("\\", "/")
    if args.p:
        args.p = args.p.replace("\\", "/")

    # 检查互斥参数
    lock_args = [args.c, args.s, args.u, args.d, args.z]

    if sum(1 for arg in lock_args if arg) != 1:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} 必须指定且只能指定一个执行模式参数：-c、-s、-u、-d 或 -z", file=sys.stderr)

        sys.exit(1)

    # -c -s -u -d -z 必须有一个，且只能有一个
    if not any(lock_args):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} 必须指定且只能指定一个执行模式参数：-c、-s、-u、-d 或 -z", file=sys.stderr)
        sys.exit(1)


    # -p 参数检查
    if args.p:
        # -p 两种情况 一种是 -u 就检查 参数指定的上传文件或目录存不存在 ，一种是 -d 就检查 必须是绝对路径 
        if args.u:
            if not os.path.exists(args.p):
                print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -p 参数指定的上传文件或目录不存在：{args.p}", file=sys.stderr)
                sys.exit(1)
        elif args.d:
            if not args.p.startswith('/'):
                print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -p 参数指定的下载文件目录必须是远程绝对路径，当前值：{args.p}", file=sys.stderr)
                sys.exit(1)
        # -p 不能搭配 -c 或 -s使用
        elif args.c or args.s:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -p 参数不能搭配 -c 或 -s 使用，请单独使用 -u 参数指定上传文件或目录后再使用 -c 或 -s", file=sys.stderr)
            sys.exit(1)






    # -d 参数检查
    # 有 -d 必须有 -p ，且-d 后面的字符串（路径或目录）一定是绝对路径 / 符号开头
    if args.d:
        if not args.p:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -d 参数必须搭配 -p 参数使用", file=sys.stderr)
            sys.exit(1)
        if not args.d.startswith('/'):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -d 参数必须是远程绝对路径，当前值：{args.d}", file=sys.stderr)
            sys.exit(1)


    # -m 参数检查
    if args.m:
        if args.m not in ['direct', 'sudo']:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -m 参数必须是 'direct' 或 'sudo'，当前值：{args.m}", file=sys.stderr)

    # -c 参数检查
    if args.c:
        if not args.c.strip():
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -c 参数不能为空，请提供要执行的命令", file=sys.stderr)
            sys.exit(1)
        # 如果字符串的第一字母到第一空格之间截取的字符串是 for、while、until、if、case ，则提示-c命令模式不复杂命令
        first_word = re.findall(r'^[^a-zA-Z]*([a-zA-Z]+)', args.c.strip())
        if first_word and first_word[0] in ['for', 'while', 'until', 'if', 'case']:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -c 参数指定的命令是复杂命令，不支持直接执行，请使用 -s 参数指定脚本文件", file=sys.stderr)
            sys.exit(1)



    # -s 参数检查
    # 检查脚本文件是否为空
    # 检查脚本文件扩展名，可以是sh，也可以是py
    if args.s:
        script_path = args.s
        if os.path.getsize(script_path) == 0:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -s 参数指定的脚本文件为空：{script_path}", file=sys.stderr)
            sys.exit(1)
        if not script_path.endswith(('.sh', '.py')):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -s 参数指定的脚本文件扩展名必须是 .sh 或 .py，当前值：{script_path}", file=sys.stderr)
            sys.exit(1)
        # 检查脚本文件内容的有效性
        check_script_file(args.s)


    # -f 参数检查
    # 检查CSV文件是否为空
    # 检查CSV文件扩展名，必须是csv
    if args.f:
        if not os.path.exists(args.f):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -f 参数指定的 CSV 文件不存在：{args.f}", file=sys.stderr)
            sys.exit(1)
        if os.path.getsize(args.f) == 0:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -f 参数指定的 CSV 文件为空：{args.f}", file=sys.stderr)
            sys.exit(1)
        if not args.f.endswith('.csv'):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -f 参数指定的 CSV 文件扩展名必须是 .csv，当前值：{args.f}", file=sys.stderr)
            sys.exit(1)

    # -t 参数检查
    if args.t:
        try:
            connect_timeout, cmd_timeout = map(int, args.t.split('-'))
            if connect_timeout <= 0 or cmd_timeout <= 0:
                raise ValueError("超时时间必须是正整数")
        except ValueError as e:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -t 参数格式错误，必须是 '连接超时-执行超时' 格式的正整数，当前值：{args.t}", file=sys.stderr)
            sys.exit(1)

    # -n 参数检查
    if args.n is not None:
        if args.n < 0:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -n 参数必须是非负整数，当前值：{args.n}", file=sys.stderr)
            sys.exit(1)

    # --disinteractive 参数检查
    if args.disinteractive:
        if args.z:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} --disinteractive 参数不能与 -z 一起使用", file=sys.stderr)
            sys.exit(1)


def check_cmd_dangerous_patterns(cmd_str, dangerous_dict=DANGEROUS_PATTERNS):
    """检查命令或脚本内容是否包含危险模式"""

    if not cmd_str or not dangerous_dict:
        return

    # 存储匹配到的危险模式
    matches = []
    is_script = False
    script_path = ""
    
    # 检查是否是脚本文件路径
    if isinstance(cmd_str, str) and os.path.isfile(cmd_str):
        file_ext = os.path.splitext(cmd_str)[1].lower()
        if file_ext in ('.sh', '.py'):
            is_script = True
            script_path = cmd_str
            try:
                # 读取脚本文件内容
                with open(cmd_str, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
            except Exception as e:
                print(f"{COLOR_RED}无法读取脚本文件: {cmd_str}, 错误: {e}{COLOR_RESET}")
                return
        else:
            print(f"{COLOR_YELLOW}警告: 不支持的文件类型: {file_ext}{COLOR_RESET}")
            return
    else:
        # 处理单行命令
        lines = [cmd_str]
    
    # 按行检查内容
    for line_num, line_content in enumerate(lines, 1):
        stripped_line = line_content.strip()
        
        # 跳过注释行和空行
        if not stripped_line or stripped_line.startswith('#'):
            continue
            
        # 检查每个危险模式
        for pattern in dangerous_dict:
            # 跳过注释掉的正则规则
            if pattern['regex'].strip().startswith('#'):
                continue
                
            if re.search(pattern['regex'], stripped_line, re.IGNORECASE):
                matches.append({
                    'line': line_num,
                    'content': stripped_line,
                    'pattern': pattern,
                    'is_script': is_script,
                    'script_path': script_path if is_script else None
                })
    
    # 如果发现危险模式
    if matches:
        # 生成漂亮的警告信息
        warning_msg = [
            f"{COLOR_RED}╔════════════════════════════════════════════════════════════╗{COLOR_RESET}",
            f"{COLOR_RED}║                    ⚠️   发现危险命令 ⚠️                      ║{COLOR_RESET}",
            f"{COLOR_RED}╠════════════════════════════════════════════════════════════╣{COLOR_RESET}"
        ]

        # 添加每个匹配项的详细信息
        for match in matches:
            source_info = f"来源: {'脚本: ' + match['script_path'] if match['is_script'] else '命令'}"
            warning_msg.extend([
                f"{COLOR_RED}║ {COLOR_YELLOW}{source_info.ljust(55)}{COLOR_RED}{COLOR_RESET}",
                f"{COLOR_RED}║ {COLOR_YELLOW}行号: {match['line']}{' '*(53-len(str(match['line'])))}{COLOR_RED}{COLOR_RESET}",
                f"{COLOR_RED}║ {COLOR_RED}内容: {match['content'][:46]}{' '*(50-len(match['content'][:46]))}{COLOR_RED}{COLOR_RESET}",
                f"{COLOR_RED}║ {COLOR_CYAN}分类: {match['pattern']['name'][:46]}{' '*(50-len(match['pattern']['name'][:46]))}{COLOR_RED}{COLOR_RESET}",
                f"{COLOR_RED}║ {COLOR_CYAN}正则: {match['pattern']['regex'][:46]}{' '*(50-len(match['pattern']['regex'][:46]))}{COLOR_RED}{COLOR_RESET}",
                f"{COLOR_RED}╠════════════════════════════════════════════════════════════╢{COLOR_RESET}"
            ])

        warning_msg.extend([
            f"{COLOR_RED}║ {COLOR_RED}{' '*11}是否继续执行？这可能会带来安全风险！{' '*12}║{COLOR_RESET}",
            f"{COLOR_RED}╚════════════════════════════════════════════════════════════╝{COLOR_RESET}"
        ])
        
        # 打印警告信息
        print("\n".join(warning_msg))
        
        # 获取用户确认
        if not tools_get_user_confirmation(f"\n{COLOR_YELLOW}已明确风险继续执行（ Enter = Yes ）？{COLOR_RESET}", yorn=True):
            print(f"{COLOR_YELLOW}操作已取消{COLOR_RESET}")
            sys.exit(1)



def check_script_file(script_path):
    """检查脚本文件内容的有效性"""

    # 脚本必须使用UTF-8编码（支持带BOM）
    with open(script_path, 'rb') as f:
        raw_data = f.read()
        if raw_data.startswith(b'\xEF\xBB\xBF'):
            # 有BOM，去掉BOM
            data = raw_data[3:]
        else:
            data = raw_data
        if not data.decode('utf-8', errors='ignore').encode('utf-8') == data:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_script_file]{COLOR_RESET} 错误: {script_path} 不是UTF-8编码", file=sys.stderr)
            sys.exit(1)

    # 必须使用LF换行符(Unix格式)
    if b'\r\n' in data:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_script_file]{COLOR_RESET} 错误: {script_path} 不是LF换行符(Unix格式)", file=sys.stderr)
        sys.exit(1)



def check_field_value(field: str, key_value_input: str) -> tuple[bool, str]:
    """core_read_nodes函数的附属检查函数"""
    """检查交互输入node字典键值是否合规，返回是否合法和错误信息（field仅包括'port'、'user'、'password'）"""
    
    # 去除首尾空格
    key_value_input = key_value_input.strip() 
    
    if field == 'port':
        if not key_value_input:
            return False, f"端口号不能为空:{key_value_input}"
        if not key_value_input.isdigit():
            return False, f"端口必须是整数数字:{key_value_input}"
        if not (1 <= int(key_value_input) <= 65535):
            return False, f"端口必须在 1-65535 之间:{key_value_input}"
        return True, ""
    
    elif field == 'user':
        if not key_value_input:
            return False, f"用户名不能为空:{key_value_input}"
        if len(key_value_input) > 32:
            return False, f"用户名长度不能超过32字符:{key_value_input}"
        return True, ""
    
    elif field == 'password':
        if not key_value_input:
            return False, f"密码不能为空"
        if len(key_value_input) > 32:
            return False, f"用户名长度不能超过32字符:{key_value_input}"
        return True, ""
    
    else:  # 未知字段
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_field_value]{COLOR_RESET} 出现未知字段{field}值为{key_value_input}", file=sys.stderr)
        sys.exit(1)



def check_configs():
    """检查配置文件的有效性"""

    if DEFAULT_SUDO_MODE not in ['direct', 'sudo']:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_SUDO_MODE'执行权限默认值必须是'direct'或'sudo'，当前值：'{DEFAULT_SUDO_MODE}'", file=sys.stderr)
        sys.exit(1)

    timeout_values = [
        DEFAULT_TIMEOUT_CONNECT,
        DEFAULT_TIMEOUT_CMD,

    ]
    for timeout_values in [DEFAULT_TIMEOUT_CONNECT, DEFAULT_TIMEOUT_CMD]:
        if not isinstance(timeout_values, int) or timeout_values <= 0:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 等待超时默认值必须是正整数（单位：秒），存在错误配置数值：'{timeout_values}'", file=sys.stderr)
            sys.exit(1)


    if DEFAULT_PORT is not None:
        if not isinstance(DEFAULT_PORT, int) or not (1 <= DEFAULT_PORT <= 65535):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_PORT'CSV文件默认端口必须是正整数，且范围在1-65535之间，当前值：'{DEFAULT_PORT}'", file=sys.stderr)
            sys.exit(1)

    if DEFAULT_USER is not None:
        if not isinstance(DEFAULT_USER, str) :
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_USER'CSV文件默认用户名必须是非空字符串，当前值：'{DEFAULT_USER}'", file=sys.stderr)
            sys.exit(1)

    if DEFAULT_PASSWORD is not None:
        if not isinstance(DEFAULT_PASSWORD, str) :
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_PASSWORD'CSV文件默认密码必须是字符串格式（base64编码后的字符串），当前值类型：'{type(DEFAULT_PASSWORD).__name__}'", file=sys.stderr)
            sys.exit(1)

        try:
            base64.b64decode(DEFAULT_PASSWORD.encode()).decode('utf-8')
        except Exception as e:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_csv_file]{COLOR_RESET} 错误: 'DEFAULT_PASSWORD'配置的base64编码字符串解码失败: {str(e)}", file=sys.stderr)
            print("提示: 请检查配置文件中的'DEFAULT_PASSWORD'是否正确（base64编码后的字符串）", file=sys.stderr)
            sys.exit(1)



def check_dependencies():
    """检查系统环境依赖"""

    if not hasattr(paramiko, "SSHClient"):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_dependencies]{COLOR_RESET} 未检测到 Paramiko 库，请安装后重试", file=sys.stderr)
        sys.exit(1)

    min_version = (3, 8)  
    if sys.version_info < min_version:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_dependencies]{COLOR_RESET} Python 版本过低 (需要 >= {'.'.join(map(str, min_version))})，当前版本: {'.'.join(map(str, sys.version_info[:3]))}", file=sys.stderr)
        sys.exit(1)

    required_versions = {'paramiko': '2.7.1'}
    for package, min_version in required_versions.items():
        installed_version = version(package)
        if tuple(map(int, installed_version.split('.'))) < tuple(map(int, min_version.split('.'))):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_dependencies]{COLOR_RESET} {package} 版本过低 (需要 >= {min_version})，当前版本: {installed_version}", file=sys.stderr)
            sys.exit(1)
