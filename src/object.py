# -*- coding: utf-8 -*-
# 面向对象核心文件
import paramiko

from re import S
from typing import  Dict
from datetime import datetime
from time import sleep

from src.SSHExecutionAttribute import SSHExecutionAttribute


# def core_ssh_exec_command(exec_init: SSHExecutionManager) -> Dict:
#     """SSH执行命令函数，这里还得要记得解决被异常中断或主动中断的情况下，资源回收的问题，比如连接的关闭，文件的关闭等"""

#     # 初始化结果字典
#     result = {
#         exec_init.ip: {
#             'port': exec_init.port,
#             'user': exec_init.user,
#             'password': exec_init.password,
#             'timeout': exec_init.timeout,
#             'env': exec_init.env,
#             'command': exec_init.command,
#             'output': exec_init.output,
#             'stdout': exec_init.stdout,
#             'stderr': exec_init.stderr,
#             'result_code': exec_init.result_code,
#             'result_bool': exec_init.result_bool,
#             'result_type': exec_init.result_type,
#             'target_start_time': exec_init.target_start_time,
#             'target_end_time': exec_init.target_end_time,
#             'connect_start_time': exec_init.connect_start_time,
#             'connect_end_time': exec_init.connect_end_time,
#             'connect_time': exec_init.connect_time,
#             'exec_start_time': exec_init.exec_start_time,
#             'exec_end_time': exec_init.exec_end_time,
#             'exec_time': exec_init.exec_time,
#             }
#     }
    
#     # 拆分命令（如果是命令模式且有分号）
#     if args.c and ';' in args.c:
#         exec_init.command_list = [cmd.strip() for cmd in args.c.split(';') if cmd.strip()]
#     else:
#         exec_init.command_list = [args.c] if args.c else []
    
#     # 记录开始时间
#     exec_init.remote_connect_start_time = datetime.now()
#     result['connect_start_time'] = exec_init.remote_connect_start_time
    
#     try:
#         # 创建SSH客户端
#         client = paramiko.SSHClient()
#         client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
#         # 解析超时时间
#         connect_timeout, exec_timeout = map(int, args.t.split('-'))
        
#         # 尝试连接（带重试机制）
#         connected = False
#         last_error = None
        
#         for attempt in range(exec_init.max_retries + 1):
#             try:
#                 client.connect(ip, port=port, username=username, password=password, 
#                              timeout=connect_timeout)
#                 connected = True
#                 break
#             except Exception as e:
#                 last_error = e
#                 if attempt < exec_init.max_retries:
#                     sleep(1)  # 等待1秒后重试
#                 continue
        
#         if not connected:
#             exec_init.remote_connect_end_time = datetime.now()
#             result['connect_end_time'] = exec_init.remote_connect_end_time
#             result['connect_duration'] = (exec_init.remote_connect_end_time - exec_init.remote_connect_start_time).total_seconds()
            
#             # 分类连接错误
#             error_type = classify_ssh_error(last_error)
#             result['result_type'] = error_type
#             result['return_code'] = 999
#             result['stderr'] = str(last_error)
#             return result
        
#         # 记录连接成功时间
#         exec_init.remote_connect_end_time = datetime.now()
#         result['connect_end_time'] = exec_init.remote_connect_end_time
#         result['connect_duration'] = (exec_init.remote_connect_end_time - exec_init.remote_connect_start_time).total_seconds()
        
#         # 获取远程节点本地时间
#         try:
#             stdin, stdout, stderr = client.exec_command('date "+%Y-%m-%d %H:%M:%S"', timeout=exec_timeout)
#             node_time = stdout.read().decode().strip()
#             result['node_local_start_time'] = node_time
#         except:
#             result['node_local_start_time'] = 'N/A'
        
#         # 执行命令或脚本
#         exec_init.remote_exec_start_time = datetime.now()
#         result['exec_start_time'] = exec_init.remote_exec_start_time
        
#         if args.c:
#             # 命令模式
#             full_command = args.c
#             if args.m == 'sudo':
#                 full_command = f'sudo {args.c}'
            
#             if exec_init.command_list:
#                 last_return_code = 0
#                 all_stdout = []
#                 all_stderr = []
                
#                 for cmd in exec_init.command_list:
#                     try:
#                         if args.m == 'sudo':
#                             cmd = f'sudo {cmd}'
                        
#                         stdin, stdout, stderr = client.exec_command(cmd, timeout=exec_timeout, 
#                                                                   environment={'PATH': exec_init.remote_exec_env} if exec_init.remote_exec_env else None)
                        
#                         # 读取输出
#                         cmd_stdout = stdout.read().decode('utf-8', errors='ignore')
#                         cmd_stderr = stderr.read().decode('utf-8', errors='ignore')
#                         last_return_code = stdout.channel.recv_exit_status()
                        
#                         all_stdout.append(cmd_stdout)
#                         all_stderr.append(cmd_stderr)
                        
#                     except Exception as e:
#                         last_return_code = 1
#                         all_stderr.append(str(e))
#                         break
                
#                 result['stdout'] = '\n'.join(all_stdout)
#                 result['stderr'] = '\n'.join(all_stderr)
#                 result['return_code'] = last_return_code
#                 result['success'] = last_return_code == 0
                
#             else:
#                 try:
#                     stdin, stdout, stderr = client.exec_command(full_command, timeout=exec_timeout,
#                                                               environment={'PATH': exec_init.remote_exec_env} if exec_init.remote_exec_env else None)
                    
#                     result['stdout'] = stdout.read().decode('utf-8', errors='ignore')
#                     result['stderr'] = stderr.read().decode('utf-8', errors='ignore')
#                     result['return_code'] = stdout.channel.recv_exit_status()
#                     result['success'] = result['return_code'] == 0
                    
#                 except Exception as e:
#                     result['return_code'] = 1
#                     result['stderr'] = str(e)
#                     result['success'] = False
        
#         elif args.s:
#             # 脚本模式
#             try:
#                 with open(args.s, 'r') as f:
#                     script_content = f.read()
                
#                 # 通过管道执行脚本
#                 if args.m == 'sudo':
#                     script_content = f'sudo bash -s <<EOF\n{script_content}\nEOF'
#                 else:
#                     script_content = f'bash -s <<EOF\n{script_content}\nEOF'
                
#                 stdin, stdout, stderr = client.exec_command(script_content, timeout=exec_timeout,
#                                                           environment={'PATH': exec_init.remote_exec_env} if exec_init.remote_exec_env else None)
                
#                 result['stdout'] = stdout.read().decode('utf-8', errors='ignore')
#                 result['stderr'] = stderr.read().decode('utf-8', errors='ignore')
#                 result['return_code'] = stdout.channel.recv_exit_status()
#                 result['success'] = result['return_code'] == 0
                
#             except Exception as e:
#                 result['return_code'] = 1
#                 result['stderr'] = str(e)
#                 result['success'] = False
        
#         # 记录执行结束时间
#         exec_init.remote_exec_end_time = datetime.now()
#         result['exec_end_time'] = exec_init.remote_exec_end_time
#         result['exec_duration'] = (exec_init.remote_exec_end_time - exec_init.remote_exec_start_time).total_seconds()
        
#         # 再次获取远程节点本地时间
#         try:
#             stdin, stdout, stderr = client.exec_command('date "+%Y-%m-%d %H:%M:%S"', timeout=exec_timeout)
#             node_time = stdout.read().decode().strip()
#             result['node_local_end_time'] = node_time
#         except:
#             result['node_local_end_time'] = 'N/A'
        
#         # 分类执行结果
#         if result['success']:
#             result['result_type'] = {
#                 'name': '执行成功',
#                 'en_name': 'success',
#                 'keywords': ''
#             }
#         else:
#             error_type = classify_ssh_error(result['stderr'] or f"Exit code {result['return_code']}")
#             result['result_type'] = error_type
        
#         # 合并所有输出
#         result['all_output'] = f"STDOUT:\n{result['stdout']}\n\nSTDERR:\n{result['stderr']}"
        
#     except Exception as e:
#         # 记录异常情况
#         exec_init.remote_exec_end_time = datetime.now()
#         result['exec_end_time'] = exec_init.remote_exec_end_time
#         result['exec_duration'] = (exec_init.remote_exec_end_time - exec_init.remote_exec_start_time).total_seconds()
        
#         error_type = classify_ssh_error(e)
#         result['result_type'] = error_type
#         result['return_code'] = 999
#         result['stderr'] = str(e)
#         result['all_output'] = f"ERROR:\n{str(e)}"
        
#     finally:
#         try:
#             client.close()
#         except:
#             pass
    
#     return result

def classify_ssh_error(error) -> Dict[str, str]:
    """
    分类SSH错误类型
    :param error: 错误对象或错误字符串
    :return: 包含错误分类的字典
    """
    error_str = str(error).lower()
    
    # 定义错误类型映射
    error_types = [
        {'name': 'IP不可达', 'en_name': 'host_unreachable', 'keywords': ['unreachable', 'no route to host']},
        {'name': '端口不可达', 'en_name': 'port_unreachable', 'keywords': ['connection refused', 'port']},
        {'name': '连接超时', 'en_name': 'connection_timeout', 'keywords': ['timeout', 'timed out']},
        {'name': '执行超时', 'en_name': 'execution_timeout', 'keywords': ['timeout', 'timed out']},
        {'name': '密码过期', 'en_name': 'password_expired', 'keywords': ['password expired', 'change password']},
        {'name': '密码错误', 'en_name': 'authentication_failed', 'keywords': ['authentication failed', 'permission denied']},
        {'name': '其他错误', 'en_name': 'other_error', 'keywords': []}
    ]
    
    # 检查错误类型
    for err_type in error_types:
        if any(keyword in error_str for keyword in err_type['keywords']):
            return err_type
    
    # 默认返回其他错误
    return error_types[-1]

def generate_execution_dict(exec_init: SSHExecutionAttribute, result: Dict) -> Dict:
    """
    生成执行结果字典
    :param exec_init: ExecutionInit实例
    :param result: 执行结果字典
    :return: 格式化后的执行结果字典
    """
    # 更新执行初始化对象
    exec_init.remote_exec_result = result['success']
    exec_init.remote_exec_return = result['return_code']
    exec_init.remote_exec_result_type = result['result_type']
    exec_init.remote_exec_all_output = result['all_output']
    exec_init.remote_exec_stdout = result['stdout']
    exec_init.remote_exec_stderr = result['stderr']
    
    # 返回格式化后的结果
    formatted_result = {
        'target_info': {
            'ip': result['target_ip'],
            'port': result['port'],
            'user': result['user']
        },
        'execution_info': {
            'command': result['command'],
            'env': result['env'],
            'timeout': result['timeout'],
            'sudo_mode': exec_init.remote_exec_sudo_mode if hasattr(exec_init, 'remote_exec_sudo_mode') else 'direct'
        },
        'result_info': {
            'success': result['success'],
            'return_code': result['return_code'],
            'result_type': result['result_type'],
            'stdout': result['stdout'],
            'stderr': result['stderr'],
            'all_output': result['all_output']
        },
        'timing_info': {
            'connect': {
                'start': result['connect_start_time'].strftime('%Y-%m-%d %H:%M:%S') if result['connect_start_time'] else None,
                'end': result['connect_end_time'].strftime('%Y-%m-%d %H:%M:%S') if result['connect_end_time'] else None,
                'duration': result['connect_duration']
            },
            'execution': {
                'start': result['exec_start_time'].strftime('%Y-%m-%d %H:%M:%S') if result['exec_start_time'] else None,
                'end': result['exec_end_time'].strftime('%Y-%m-%d %H:%M:%S') if result['exec_end_time'] else None,
                'duration': result['exec_duration']
            },
            'node_local': {
                'start': result['node_local_start_time'],
                'end': result['node_local_end_time']
            }
        }
    }
    
    return formatted_result