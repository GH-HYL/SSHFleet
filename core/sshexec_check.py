# -*- coding: utf-8 -*-
# SSHexec 检查文件

# 系统模块导入
import base64
import csv
import ipaddress
import os
import paramiko
import getpass
import sys


from importlib.metadata import version

# 自定义模块导入
from core.sshexec_config import (
    DEFAULT_SUDO_MODE,
    DEFAULT_TIMEOUT_CONNECT,
    DEFAULT_TIMEOUT_CMD,
    DEFAULT_TIMEOUT_UPLOAD,
    DEFAULT_TIMEOUT_CLEANUP,
    DEFAULT_TIMEOUT_DOWNLOAD,
    DEFAULT_DOWNLOAD_NUMBERS,
    DEFAULT_PORT,
    DEFAULT_USER,
    DEFAULT_PASSWORD
)

# 颜色
COLOR_GREEN = "\033[32m"                # 绿色
COLOR_RED = "\033[31m"                  # 红色
COLOR_CYAN = "\033[36m"                 # 青色
COLOR_YELLOW = "\033[33m"               # 黄色
COLOR_RESET = "\033[0m"                 # 重置颜色


def check_configs():
    """检查配置文件的有效性"""

    if DEFAULT_SUDO_MODE not in ['direct', 'sudo']:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_SUDO_MODE'执行权限默认值必须是'direct'或'sudo'，当前值：'{DEFAULT_SUDO_MODE}'", file=sys.stderr)
        sys.exit(1)

    timeout_values = [
        DEFAULT_TIMEOUT_CONNECT,
        DEFAULT_TIMEOUT_CMD,
        DEFAULT_TIMEOUT_UPLOAD,
        DEFAULT_TIMEOUT_CLEANUP,
        DEFAULT_TIMEOUT_DOWNLOAD,
    ]
    for timeout_values in [DEFAULT_TIMEOUT_CONNECT, DEFAULT_TIMEOUT_CMD, DEFAULT_TIMEOUT_UPLOAD, DEFAULT_TIMEOUT_CLEANUP, DEFAULT_TIMEOUT_DOWNLOAD]:
        if not isinstance(timeout_values, int) or timeout_values <= 0:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 等待超时默认值必须是正整数（单位：秒），存在错误配置数值：'{timeout_values}'", file=sys.stderr)
            sys.exit(1)

    if DEFAULT_DOWNLOAD_NUMBERS is not None:
        if not isinstance(DEFAULT_DOWNLOAD_NUMBERS, int) or DEFAULT_DOWNLOAD_NUMBERS <= 0 and DEFAULT_DOWNLOAD_NUMBERS:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_configs]{COLOR_RESET} 'DEFAULT_DOWNLOAD_NUMBERS'下载并发线程默认值必须是正整数，当前值：'{DEFAULT_DOWNLOAD_NUMBERS}'", file=sys.stderr)
            sys.exit(1)

    if DEFAULT_DOWNLOAD_NUMBERS is not None:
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

def check_arguments(args):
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

    # -m 参数检查
    if args.m:
        if args.m not in ['direct', 'sudo']:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -m 参数必须是 'direct' 或 'sudo'，当前值：{args.m}", file=sys.stderr)

    # -c 参数检查
    if args.c:
        if not args.c.strip():
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -c 参数不能为空，请提供要执行的命令", file=sys.stderr)
            sys.exit(1)

    # -s 参数检查
    if args.s:
        if not os.path.isfile(args.s):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -s 参数指定的脚本文件不存在或不是文件：{args.s}", file=sys.stderr)
            sys.exit(1)

    # -f 参数检查
    if args.f:
        if not os.path.isfile(args.f) :
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -f 参数指定的 CSV 文件不存在或不是文件：{args.f}", file=sys.stderr)
            sys.exit(1)


    # -p 参数检查
    if args.p:
        if not os.path.exists(args.p):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -p 参数指定的上传文件或目录不存在：{args.p}", file=sys.stderr)
            sys.exit(1)


    # -d 参数检查
    if args.d:
        if not args.d.startswith('/'):
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -d 参数必须是远程绝对路径，当前值：{args.d}", file=sys.stderr)
            sys.exit(1)

    # -t 参数检查
    if args.t:
        try:
            connect_timeout, cmd_timeout, upload_timeout = map(int, args.t.split('-'))
            if connect_timeout <= 0 or cmd_timeout <= 0 or upload_timeout <= 0:
                raise ValueError("超时时间必须是正整数")
        except ValueError as e:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_arguments]{COLOR_RESET} -t 参数格式错误，必须是 '连接超时-命令执行超时-上传超时' 格式的正整数，当前值：{args.t}", file=sys.stderr)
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


def check_csv_file(csv_path):
    """检查CSV文件的有效性"""
    
    # 检查CSV文件是否存在且是文件
    if not os.path.isfile(csv_path):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_csv_file]{COLOR_RESET} 错误: {csv_path} 文件不存在或不是文件", file=sys.stderr)
        sys.exit(1)

    # 检查CSV文件扩展名
    if not csv_path.lower().endswith('.csv'):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_csv_file]{COLOR_RESET} 错误: {csv_path} 不是CSV文件", file=sys.stderr)
        sys.exit(1)

    # 检查CSV文件是否为空
    if os.path.getsize(csv_path) == 0:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_csv_file]{COLOR_RESET} 错误: {csv_path} 文件为空", file=sys.stderr)
        sys.exit(1)


    # 一次性读取所有行
    with open(csv_path, 'r', encoding='utf-8') as f:
        rows = list(csv.reader(f, delimiter=',', skipinitialspace=True))
    
    # 建立ip_set和nodes[]列表和nodes_error[]列表,抓取每一行csv内容，
    # 首先检查第一行是否是header（有ip、port、user、passw其中任意一个关键词），
    # 检查使用 ip_set检查 是否有重复的ip
    # 检查ip、port、user、password格式是否正确（格式是否正确可参考def check_configs()）
    # ip需要检查是否符合ip格式，port和user参考check_configs要求 password 没什么要求，可以不检查
    # 注意csv文件第一列必须是ip，其他列可以可以为空，如果其他列为空，就使用config的数值填充，如果config未配置（或者配置是None）,那么就交互提示输入字符串，输入的字符串填充对应的字段，循环检查
    # 如果后面检查再次有相同的字段仍为空（csv为空，config也为空），那么就提示之后所有的对应字段都默认使用上一次输入的数值，这个需要y/n确认
    # 空白行直接抛弃，不加入nodes列表，也不加入nodes_error列表，直接pass
    # 所有符合的要求的 加入nodes列表，不符合的也加入列表，循环到所有的行，只要nodes_error[]不为空，就输出nodes_error[]的内容，提示这些内容不符合规范的内容 ，并退出
    # 只有nodes_error[]空 所有符合要求的都加入了nodes[]，才return nodes （nodes = nodes[]）
def check_csv_file(csv_path):
    """检查CSV文件的有效性"""
    
    # 检查CSV文件是否存在且是文件
    if not os.path.isfile(csv_path):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_csv_file]{COLOR_RESET} 错误: {csv_path} 文件不存在或不是文件", file=sys.stderr)
        sys.exit(1)

    # 检查CSV文件扩展名
    if not csv_path.lower().endswith('.csv'):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_csv_file]{COLOR_RESET} 错误: {csv_path} 不是CSV文件", file=sys.stderr)
        sys.exit(1)

    # 检查CSV文件是否为空
    if os.path.getsize(csv_path) == 0:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:check_csv_file]{COLOR_RESET} 错误: {csv_path} 文件为空", file=sys.stderr)
        sys.exit(1)

def check_field_value(field: str, key_value_input: str) -> tuple[bool, str]:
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

# def utils_read_nodes(csv_path):
#     '''读取CSV文件中的节点信息，返回一个包含节点信息的列表'''

#     # 一次性读取所有行
#     with open(csv_path, 'r', encoding='utf-8') as f:
#         rows = list(csv.reader(f, delimiter=',', skipinitialspace=True))
    
#     # 初始化变量
#     ip_set = set()
#     nodes = []
#     nodes_error = []
#     default_values = {
#         'port': DEFAULT_PORT,
#         'user': DEFAULT_USER,
#         'password': DEFAULT_PASSWORD
#     }
#     last_input_values = {
#         'port': None,
#         'user': None,
#         'password': None
#     }
    
#     # 检查第一行是否是header
#     # 获取首行数据，如果是空就赋值空，防止为空报错
#     first_row = rows[0] if rows else []
#     # 配置header关键词
#     header_keywords = ['ip', 'port', 'user', 'passwd', 'password']
#     # 大写转小写，判断第一行是否有关键词，匹配成功即为True
#     if any(keyword in str(col).lower() for col in first_row for keyword in header_keywords):
#         # 跳过header行，现在的rows的值是第二行的值（移除后，第二行就是新的rows的第一行）
#         rows = rows[1:]  
    
#     # 遍历每一行，row_num是行号，start从第一行开始
#     for row_num, row in enumerate(rows, start=1):
#         # 跳过空行和注释行， col.strip()去掉行首位的空格，for col in表示的当前行的每一列
#         if not row or all(col.strip() == '' for col in row) or row[0].strip().startswith('#'):
#             continue
        
#         # 解析行数据
#         node = {}
#         error_rows_msgs = []
        
#         # 处理IP地址（必填项）
#         ip = row[0].strip()
#         if not ip:
#             error_rows_msgs.append("IP地址不能为空")
#         else:
#             # 使用ipaddress模块检查ip格式的合规性
#             try:
#                 ipaddress.ip_address(ip)
#                 if ip in ip_set:
#                     error_rows_msgs.append(f"IP地址重复: {ip}")
#                 else:
#                     ip_set.add(ip)
#                     node['ip'] = ip
#             except ValueError:
#                 error_rows_msgs.append(f"IP地址格式错误: {ip}")
        
#         # 处理其他字段（port, user, password）
#         # field是键的意思，从第二列开始 

#         # 处理其他字段（port, user, password）
#         for i, field in enumerate(['port', 'user', 'password']):
#             col_index = i + 1
#             key_value = row[col_index].strip() if len(row) > col_index else ''
            
#             # 如果CSV中有值且有效
#             if key_value and check_field_value(field, key_value)[0]:
#                 node[field] = key_value
#                 continue
            
#             # 尝试使用默认值
#             if default_values[field] is not None:
#                 if field == 'password':
#                     try:
#                         node[field] = base64.b64decode(default_values[field].encode()).decode('utf-8')
#                         continue
#                     except:
#                         default_values[field] = None
#                 else:
#                     node[field] = default_values[field]
#                     continue
            
#             # 尝试使用上次输入值
#             if last_input_values[field] is not None:
#                 node[field] = last_input_values[field]
#                 continue
            
#             # 交互式输入（上面优化后的代码）
#             while True:
#                 prompt = f"请输入 IP {node['ip']} 的 {field} （行 {row_num}）: "
#                 key_value_input = getpass.getpass(prompt) if field == 'password' else input(prompt).strip()
                
#                 is_valid, error_msg = check_field_value(field, key_value_input)
                
#                 if not is_valid:
#                     print(f"{COLOR_RED}输入错误:{COLOR_RESET} {error_msg}，请重新输入")
#                     continue
                
#                 node[field] = key_value_input
                
#                 if input(f"是否所有后续未填写 {field} 的行都使用此值? (y/n): ").lower() == 'y':
#                     last_input_values[field] = key_value_input
                
#                 break
                    
            

# # 下面的内容有疑问

#          # 检查是否有错误
#         if error_rows_msgs:
#             nodes_error.append({
#                 'row': row_num,
#                 'ip': ip,
#                 'errors': error_rows_msgs
#             })
#         else:
#             nodes.append(node)       

    
#     # 输出错误信息（如果有）
#     if nodes_error:
#         print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:utils_read_nodes]{COLOR_RESET} CSV文件中发现错误:", file=sys.stderr)
#         for error in nodes_error:
#             print(f"行 {error['row']} (IP: {error['ip']}):")
#             for msg in error['errors']:
#                 print(f"  - {msg}", file=sys.stderr)
#         sys.exit(1)
    
#     return nodes



def utils_read_nodes(csv_path):
    '''读取CSV文件中的节点信息，返回一个包含节点信息的列表'''
    # 初始化变量
    ip_set = set()
    nodes = []
    nodes_error = []
    default_values = {
        'port': DEFAULT_PORT,
        'user': DEFAULT_USER,
        'password': DEFAULT_PASSWORD
    }
    last_input_values = {
        'port': None,
        'user': None,
        'password': None
    }
    
    # 读取CSV文件
    with open(csv_path, 'r', encoding='utf-8') as f:
        rows = list(csv.reader(f, delimiter=',', skipinitialspace=True))
    
    # 检查header行
    header_keywords = ['ip', 'port', 'user', 'passwd', 'password']
    if rows and any(keyword in str(col).lower() for col in rows[0] for keyword in header_keywords):
        rows = rows[1:]
    
    # 处理每一行
    for row_num, row in enumerate(rows, start=1):
        # 跳过空行和注释行
        if not row or all(col.strip() == '' for col in row) or row[0].strip().startswith('#'):
            continue
        
        node = {}
        error_rows_msgs = []
        
        # 处理IP地址
        ip = row[0].strip()
        if not ip:
            error_rows_msgs.append("IP地址不能为空")
        else:
            try:
                ipaddress.ip_address(ip)
                if ip in ip_set:
                    error_rows_msgs.append(f"IP地址重复: {ip}")
                else:
                    ip_set.add(ip)
                    node['ip'] = ip
            except ValueError:
                error_rows_msgs.append(f"IP地址格式错误: {ip}")
        
        # 如果有IP错误，跳过该行后续处理
        if error_rows_msgs:
            nodes_error.append({
                'row': row_num,
                'ip': ip,
                'errors': error_rows_msgs
            })
            continue
        
        # 处理其他字段
        for i, field in enumerate(['port', 'user', 'password']):
            col_index = i + 1
            key_value = row[col_index].strip() if len(row) > col_index else ''
            
            # 如果CSV中有值且有效
            if key_value:
                is_valid, error_msg = check_field_value(field, key_value)
                if is_valid:
                    node[field] = key_value
                    continue
                else:
                    error_rows_msgs.append(error_msg)
                    continue
            
            # CSV中无数值，尝试配置文件中默认值
            if default_values[field] is not None:
                if field == 'password':
                    try:
                        node[field] = base64.b64decode(default_values[field].encode()).decode('utf-8')
                        continue
                    except Exception:
                        default_values[field] = None
                        # 这里要有个输入，并且覆盖配置文件的默认值，还有提示，而且如输入内容不合规，还得重新输入，还要注意continue的时机
                else:
                    node[field] = default_values[field]
                    continue
            
            # CSV中无数值，配置文件中无数值，尝试使用上次输入值
            if last_input_values[field] is not None:
                node[field] = last_input_values[field]
                continue
            
            # CSV中无数值，配置文件中无数值，上次输入值也无数值
            while True:
                prompt = f"请输入 IP {node['ip']} 的 {field} （行 {row_num}）: "
                key_value_input = getpass.getpass(prompt) if field == 'password' else input(prompt).strip()
                
                is_valid, error_msg = check_field_value(field, key_value_input)
                
                if not is_valid:
                    print(f"{COLOR_RED}输入错误:{COLOR_RESET} {error_msg}，请重新输入")
                    continue
                
                node[field] = key_value_input
                
                if input(f"是否所有后续未填写 {field} 的行都使用此值? (y/n): ").lower() == 'y':
                    last_input_values[field] = key_value_input
                
                break
        
        # 检查是否有其他错误
        if error_rows_msgs:
            nodes_error.append({
                'row': row_num,
                'ip': ip,
                'errors': error_rows_msgs
            })
        else:
            nodes.append(node)
    
    # 输出错误信息（如果有）
    if nodes_error:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:utils_read_nodes]{COLOR_RESET} CSV文件中发现错误:", file=sys.stderr)
        for error in nodes_error:
            print(f"行 {error['row']} (IP: {error['ip']}):")
            for msg in error['errors']:
                print(f"  - {msg}", file=sys.stderr)
        sys.exit(1)
    
    return nodes
