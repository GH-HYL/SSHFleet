import csv
import re
import getpass  # 用于安全输入密码（输入时显示星号）
from typing import List, Dict, Tuple, Optional

import src.utils as utils
import src.config as config

# 假设的配置模块，实际使用时需要导入真实的config模块
# import config

def read_node_infos(csv_path: str) -> List[Dict[str, str]]:
    """
    从CSV文件中读取节点信息，并进行数据验证和处理。
    
    函数执行以下主要步骤：
    1. 读取CSV文件内容，跳过空行和注释行（以#开头）
    2. 检查并处理表头（支持中英文关键词）
    3. 验证每个节点的IP、端口、用户名和密码字段
    4. 处理空值并使用默认值或用户输入进行填充
    5. 收集所有验证错误并在存在错误时退出程序
    
    参数:
    csv_path (str): CSV文件的路径
    
    返回:
    List[Dict[str, str]]: 处理后的节点信息列表，每个节点是一个字典，包含ip、port、user和password字段
    
    异常:
    如果验证过程中发现错误，会打印所有错误信息并退出程序
    """
    # 初始化存储字典
    csv_infos = []  # 存储从CSV读取的原始内容
    node_infos = []  # 存储处理后的节点信息
    csv_errors = []  # 存储错误信息
    
    # 定义可能的表头关键词（中英文）
    ip_keywords = ['ip', '地址']
    port_keywords = ['port', '端口']
    user_keywords = ['user', '用户', '账户', '账号']
    password_keywords = ['passwd', 'password', '密码']
    
    # 读取CSV文件
    try:
        with open(csv_path, 'r', encoding='utf-8') as file:
            reader = csv.reader(file)
            for row in reader:
                # 跳过空行和注释行
                if not row or (row[0].startswith('#') and row[0].strip() != ''):
                    continue
                csv_infos.append(row)
    except FileNotFoundError:
        print(f"错误：文件 '{csv_path}' 未找到")
        exit(1)
    except Exception as e:
        print(f"读取文件时发生错误: {e}")
        exit(1)
    
    # 检查表头
    if csv_infos and any(
        field.lower() in ip_keywords + port_keywords + user_keywords + password_keywords 
        for field in csv_infos[0]
    ):
        header = csv_infos.pop(0)  # 移除表头行
        # print(f"检测到表头并已跳过: {header}")
    
    # 处理端口和用户的默认值及用户输入标志
    port_use_input = False  # 是否使用用户输入的端口值
    port_input_value = None  # 用户输入的端口值
    user_use_input = False  # 是否使用用户输入的用户名值
    user_input_value = None  # 用户输入的用户名值
    
    # 处理每个节点
    for idx, row in enumerate(csv_infos, start=1):
        # 确保行有足够的列
        while len(row) < 4:
            row.append('')
        
        ip, port, user, password = row[:4]
        errors = []
        node = {'ip': ip, 'port': port, 'user': user, 'password': password}
        
        # 验证IP地址
        if not ip or ip.strip() == '':
            errors.append("IP必须存在")
        else:
            ip = ip.strip()
            # 简单的IP格式验证
            ip_pattern = r'^(\d{1,3}\.){3}\d{1,3}$'
            if not re.match(ip_pattern, ip):
                errors.append("IP格式不正确")
            # 检查IP是否重复（在当前已处理的节点中）
            for processed_node in node_infos:
                if processed_node['ip'] == ip:
                    errors.append("IP地址重复")
                    break
        
        # 验证端口
        port = port.strip() if port else ''
        if not port:

            # 使用配置的默认端口
            port = config.DEFAULT_PORT 
            
            if not port or port == 'None':
                # 请求用户输入端口
                while True:
                    try:
                        input_port = input(f"行 {idx} (IP: {ip if ip else '空值'}): 端口为空且配置文件中未指定默认端口，请输入该IP端口号: ")
                        if input_port.isdigit() and 1 <= int(input_port) <= 65535:
                            port = input_port
                            # 如果还有其他节点信息
                            if not port_use_input and len(csv_infos) > 1:
                                # 询问是否将此端口号应用于所有后续端口为空的节点，yorn = True 默认回车视为 y
                                if utils.get_user_confirmation(f"\n{config.COLOR_YELLOW}是否将此端口号应用于所有后续端口为空的节点？：{config.COLOR_RESET}", yorn=True):
                                    port_use_input = True
                                    port_input_value = port
                            break
                        else:
                            print("端口必须是1-65535之间的整数")
                    except KeyboardInterrupt:
                        print("\n用户取消输入")
                        exit(1)
            else:
                # 使用配置的默认端口
                pass
        elif not port.isdigit() or not (1 <= int(port) <= 65535):
            errors.append("端口必须是1-65535之间的整数")
        
        # 验证用户名
        user = user.strip() if user else ''
        if not user:
            # 尝试使用配置的默认用户
            try:
                # 假设config.DEFAULT_USER存在
                user = str(getattr(config, 'DEFAULT_USER', None))
            except:
                user = ''
            
            if not user or user == 'None':
                # 请求用户输入用户名
                while True:
                    try:
                        input_user = input(f"行 {idx} (IP: {ip if ip else '空值'}): 用户名为空，请输入用户名: ")
                        if input_user.strip():
                            user = input_user.strip()
                            # 询问是否沿用此用户名到后续空用户节点
                            if not user_use_input and len(csv_infos) > 1:
                                use_for_all = input("是否将此用户名应用于所有后续用户为空的节点? (y/n): ").lower()
                                if use_for_all == 'y':
                                    user_use_input = True
                                    user_input_value = user
                            break
                        else:
                            print("用户名不能为空")
                    except KeyboardInterrupt:
                        print("\n用户取消输入")
                        exit(1)
            else:
                # 使用配置的默认用户
                pass
        
        # 验证密码
        password = password.strip() if password else ''
        if not password:
            # 尝试使用配置的默认密码
            try:
                # 假设config.DEFAULT_PASSWORD存在
                password = str(getattr(config, 'DEFAULT_PASSWORD', None))
            except:
                password = ''
            
            if not password or password == 'None':
                # 安全地请求用户输入密码
                try:
                    password = getpass.getpass(f"行 {idx} (IP: {ip if ip else '空值'}): 密码为空，请输入密码: ")
                except KeyboardInterrupt:
                    print("\n用户取消输入")
                    exit(1)
        
        # 检查是否有沿用值需要应用
        if port_use_input and (not node['port'] or not node['port'].strip()):
            port = port_input_value
        
        if user_use_input and (not node['user'] or not node['user'].strip()):
            user = user_input_value
        
        # 如果有错误，添加到错误列表
        if errors:
            error_msg = "，".join(errors)
            csv_errors.append(f"行 {idx} (IP: {ip if ip else '空值'}): - {error_msg}")
        else:
            # 验证通过，添加到节点列表
            node_infos.append({
                'ip': ip,
                'port': port,
                'user': user,
                'password': password
            })
    
    # 检查是否有错误
    if csv_errors:
        print("发现以下错误:")
        for error in csv_errors:
            print(error)
        exit(1)
    
    return node_infos

