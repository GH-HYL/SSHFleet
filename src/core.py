# -*- coding: utf-8 -*- 
# SSHexec 核心文件

import sys
import csv
import base64
import getpass
import ipaddress

from typing import Optional

from src.check import check_arguments, check_field_value

from src.SSHExecutionAttribute import SSHExecutionAttribute

from src.config import COLOR_GREEN, COLOR_RED, COLOR_CYAN, COLOR_YELLOW, COLOR_RESET
from src.config import TOOL_NAME, VERSION, DEBUG,DEFAULT_SUDO_MODE, DEFAULT_TIMEOUT
from src.config import DEFAULT_PORT, DEFAULT_USER, DEFAULT_PASSWORD, DEFAULT_ENV



def parse_args():
    '''参数解析函数'''
    import argparse
    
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
        parser.add_argument('-c', metavar='command', help='（命令模式）          远程执行命令')
        parser.add_argument('-s', metavar='script', help='（脚本模式）          远程执行脚本')
        parser.add_argument('-u', metavar='upload', help=' （上传模式）          本地上传文件或目录路径（绝对路径）')
        parser.add_argument('-d', metavar='download', help=' （下载模式）          远程下载文件或目录路径（绝对路径）')
        parser.add_argument('-z', action='store_true', help='            （打包模式）           打包最新日志到当前路径，注意：打包前会删除当前旧打包文件')
        parser.add_argument('-f', metavar='file', help='                      节点信息的 CSV 文件 （ -c 或 -s 或 -u 或 -d 时必填）')
        parser.add_argument('-e', metavar='env', default=DEFAULT_ENV, type=str, help=f'             环境变量，默认为空，可在配置文件进行配置 （ -c 或 -s 专用，可选填）') 
        parser.add_argument('-n', metavar='number', type=int, default=0, help='                 工作线程数，默认使用最大并发线程数执行，其他值为指定并发线程数 （ -c 或 -s 专用，可选填）') 
        # parser.add_argument('-n', metavar='number', type=int, help='             工作线程数，默认使用最大并发线程数执行，其他值为指定并发线程数 （ -c 或 -s 专用，可选填）') 
        parser.add_argument('-p', metavar='packages', help='                          上传文件或目录的路径、下载文件存放的目录路径（ -u 或 -d 时必填）')
        parser.add_argument('-m', metavar='mode', choices=['direct', 'sudo'], default=DEFAULT_SUDO_MODE, help=f'     [默认值: {DEFAULT_SUDO_MODE}]       执行命令或脚本的权限模式 ，“direct” 为普通执行，“sudo” 为以 sudo 权限执行 （ -c 或 -s 专用，可选填）')
        parser.add_argument('-t', metavar='timeout', default=DEFAULT_TIMEOUT, help=f'     [默认值: {DEFAULT_TIMEOUT}]   设置超时时间（秒），格式：连接超时-执行超时')
        parser.add_argument('--disinteractive', action='store_true', help='                                  取消高危命令告警和配置信息确认的交互确认，直接执行命令')
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:parse_args]{COLOR_RESET} 参数初始化失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 未提供任何参数，输出帮助信息
    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    args = parser.parse_args()

    # 输入的参数合规性检查
    try:
        check_arguments(args)
    except Exception as e:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:parse_args]{COLOR_RESET} 输入的参数合规性检查失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    if DEBUG:
        print(f"{COLOR_CYAN}[DEBUG]{COLOR_RESET}{COLOR_YELLOW}[function:parse_args]{COLOR_RESET} 参数解析成功，输入的参数信息: {args}")

    return args

def core_read_nodeinfos(csv_path):
    '''读取CSV文件中的节点信息，返回一个包含节点信息的列表'''

    # 初始化变量
    ip_set = set()
    nodeinfos = []
    nodeinfos_error = []
    default_values = {
        'port': DEFAULT_PORT,
        'user': DEFAULT_USER,
        'password': DEFAULT_PASSWORD
    }
    last_input_values:dict [str,Optional[str]] = {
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
        
        node_dict = {}  # 临时存储字典格式的节点信息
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
                    node_dict['ip'] = ip
            except ValueError:
                error_rows_msgs.append(f"IP地址格式错误: {ip}")
        
        # 如果有IP错误，跳过该行后续处理
        if error_rows_msgs:
            nodeinfos_error.append({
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
                    node_dict[field] = key_value
                    continue
                else:
                    error_rows_msgs.append(error_msg)
                    continue
            
            # CSV中无数值，尝试配置文件中默认值
            if default_values[field] is not None:

                # 这里的问题很大 ！！！！！！！！！！！！！！！！！！！！！！！！！！
                if field == 'password':
                    try:
                        node_dict[field] = base64.b64decode(default_values[field].encode()).decode('utf-8')
                        continue
                    except Exception:
                        default_values[field] = None
                        # 这里要有个输入，并且覆盖配置文件的默认值，还有提示，而且如输入内容不合规，还得重新输入，还要注意continue的时机
                else:
                    node_dict[field] = default_values[field]
                    continue
            
            # CSV中无数值，配置文件中无数值，尝试使用上次输入值
            if last_input_values[field] is not None:
                node_dict[field] = last_input_values[field]
                continue
            
            # CSV中无数值，配置文件中无数值，上次输入值也无数值
            while True:
                prompt = f"请输入 IP {node_dict['ip']} 的 {field} （行 {row_num}）: "
                key_value_input = getpass.getpass(prompt) if field == 'password' else input(prompt).strip()
                
                is_valid, error_msg = check_field_value(field, key_value_input)
                
                if not is_valid:
                    print(f"{COLOR_RED}输入错误:{COLOR_RESET} {error_msg}，请重新输入")
                    continue
                
                node_dict[field] = key_value_input
                
                if input(f"是否所有后续未填写 {field} 的行都使用此值? (y/n): ").lower() == 'y':
                    last_input_values[field] = key_value_input
                
                break
        
        # 检查是否有其他错误
        if error_rows_msgs:
            nodeinfos_error.append({
                'row': row_num,
                'ip': ip,
                'errors': error_rows_msgs
            })
        else:
            # 将没有错误信息的字典，添加到 nodeinfos
            nodeinfos.append(node_dict)


    
    # 输出错误信息（如果有）
    if nodeinfos_error:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:core_read_nodeinfos]{COLOR_RESET} CSV文件中发现错误:", file=sys.stderr)
        for error in nodeinfos_error:
            print(f"行 {error['row']} (IP: {error['ip']}):")
            for msg in error['errors']:
                print(f"  - {msg}", file=sys.stderr)
        sys.exit(1)

    if len(nodeinfos) == 0:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:core_read_nodeinfos]{COLOR_RESET} 有效节点信息列表为空，请检查CSV文件的节点信息配置", file=sys.stderr)
        sys.exit(1)
    elif len(nodeinfos) > 2000:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:core_read_nodeinfos]{COLOR_RESET} 节点实际运行数量{len(nodeinfos)},超过2000个节点的阈值", file=sys.stderr)
        sys.exit(1)

    return nodeinfos

def core_create_ssh_execution_attribute(args, nodeinfos: list) -> list[SSHExecutionAttribute]:
    """
    创建SSHExecutionAttribute实例化对象列表
    参数:
        args: 命令行参数对象
        nodeinfos: 节点信息列表，每个元素是一个包含节点信息的字典
    返回:
        list[SSHExecutionAttribute]: 实例化后的对象列表
    """

    # SSHExecutionAttribute实例化对象的列表，包含了所有执行需要的消息
    runners: list[SSHExecutionAttribute] = []

    for nodeinfo in nodeinfos:
        try:
            # 创建runner实例
            runner = SSHExecutionAttribute(args, nodeinfo)

            runners.append(runner)
            
        except Exception as e:
            print(f"{COLOR_RED}[ERROR]{COLOR_RESET} 创建SSHExecutionAttribute实例失败: {str(e)}", file=sys.stderr)
            continue
    
    if runners == 0:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:core_create_ssh_execution_attribute]{COLOR_RESET} 实例化对象runner失败，无有效runner生成", file=sys.stderr)
        sys.exit(1)
    elif len(runners) != len(nodeinfos):
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:core_create_ssh_execution_attribute]{COLOR_RESET} 实例化对象runner异常，与有效节点信息数量不一致： 生成对象数量为{len(runners)}，有效节点数量为{len(nodeinfos)}", file=sys.stderr)
        sys.exit(1)

    if DEBUG:
        print(f"{COLOR_GREEN}[INFO]{COLOR_RESET}{COLOR_YELLOW}[function:core_create_ssh_execution_attribute]{COLOR_RESET} 实例化对象runner成功，生成对象数量为{len(runners)}，有效节点数量为{len(nodeinfos)}，生成对象集合为{runners}")


    return runners