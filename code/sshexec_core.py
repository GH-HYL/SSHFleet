# -*- coding: utf-8 -*- 
# SSHexec 核心文件


def core_read_nodes(csv_path):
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
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:core_read_nodes]{COLOR_RESET} CSV文件中发现错误:", file=sys.stderr)
        for error in nodes_error:
            print(f"行 {error['row']} (IP: {error['ip']}):")
            for msg in error['errors']:
                print(f"  - {msg}", file=sys.stderr)
        sys.exit(1)
    
    return nodes
