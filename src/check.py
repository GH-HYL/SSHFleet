# -*- coding: utf-8 -*-
# SSHexec 检查文件

# 系统或第三方模块
import base64
import re
import os
import sys
from importlib.metadata import version

# 源代码模块
import src.utils as utils
import src.dict as dict
import src.config as config


def check_all(args):

    # 执行配置文件检查
    try:
        check_configs()
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_configs]{config.COLOR_RESET} 配置文件检查失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 执行系统环境依赖检查
    try:
        check_dependencies()
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_dependencies]{config.COLOR_RESET} 系统环境依赖检查失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 执行危险字典内容检查
    try:
        check_dangerous_dict(dict.DANGEROUS_PATTERNS)
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_dangerous_dict]{config.COLOR_RESET} 危险命令筛查失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 执行危险命令检查
    try:
        if args.c or args.s:
            check_dangerous_patterns(args, dict.DANGEROUS_PATTERNS)
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_dangerous_patterns]{config.COLOR_RESET} 危险命令检查失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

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
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} 必须指定且只能指定一个执行模式参数：-c、-s、-u、-d 或 -z", file=sys.stderr)

        sys.exit(1)

    # -c -s -u -d -z 必须有一个，且只能有一个
    if not any(lock_args):
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} 必须指定且只能指定一个执行模式参数：-c、-s、-u、-d 或 -z", file=sys.stderr)
        sys.exit(1)


    # -p 参数检查
    if args.p:
        # -p 两种情况 一种是 -u 就检查 参数指定的上传文件或目录存不存在 ，一种是 -d 就检查 必须是绝对路径 
        if args.u:
            if not os.path.exists(args.p):
                print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -p 参数指定的上传文件或目录不存在：{args.p}", file=sys.stderr)
                sys.exit(1)
        elif args.d:
            if not args.p.startswith('/'):
                print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -p 参数指定的下载文件目录必须是远程绝对路径，当前值：{args.p}", file=sys.stderr)
                sys.exit(1)
        # -p 不能搭配 -c 或 -s使用
        elif args.c or args.s:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -p 参数不能搭配 -c 或 -s 使用，请单独使用 -u 参数指定上传文件或目录后再使用 -c 或 -s", file=sys.stderr)
            sys.exit(1)


    if args.e:
        # 内容必须是 环境变量=值 格式 值可以是单引号或双引号包裹的字符串
        env_pattern = r'^[a-zA-Z_]+=[\'"]?[a-zA-Z0-9_./-]+[\'"]?$'
        if not re.match(env_pattern, args.e):
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -e 参数格式错误，必须是 环境变量=值 格式 值可以是单引号或双引号包裹的字符串", file=sys.stderr)
            sys.exit(1)

    # -d 参数检查
    # 有 -d 必须有 -p ，且-d 后面的字符串（路径或目录）一定是绝对路径 / 符号开头
    if args.d:
        if not args.p:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -d 参数必须搭配 -p 参数使用", file=sys.stderr)
            sys.exit(1)
        if not args.d.startswith('/'):
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -d 参数必须是远程绝对路径，当前值：{args.d}", file=sys.stderr)
            sys.exit(1)


    # -m 参数检查
    if args.m:
        if args.m not in ['direct', 'sudo']:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -m 参数必须是 'direct' 或 'sudo'，当前值：{args.m}", file=sys.stderr)

    # -c 参数检查
    if args.c:
        if not args.c.strip():
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -c 参数不能为空，请提供要执行的命令", file=sys.stderr)
            sys.exit(1)
        # 如果字符串的第一字母到第一空格之间截取的字符串是 for、while、until、if、case ，则提示-c命令模式不复杂命令
        first_word = re.findall(r'^[^a-zA-Z]*([a-zA-Z]+)', args.c.strip())
        if first_word and first_word[0] in ['for', 'while', 'until', 'if', 'case']:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -c 参数指定的命令是复杂命令，不支持直接执行，请使用 -s 参数指定脚本文件", file=sys.stderr)
            sys.exit(1)
        # 检测到含有 export 的环境变量配置，请使用-e 参数指定环境变量
        if 'export' in args.c:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -c 参数指定的命令包含 export 环境变量配置，请使用 -e 参数指定环境变量", file=sys.stderr)
            sys.exit(1)
    



    # -s 参数检查
    # 检查脚本文件是否为空
    # 检查脚本文件扩展名，可以是sh，也可以是py
    if args.s:
        script_path = args.s
        if os.path.getsize(script_path) == 0:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -s 参数指定的脚本文件为空：{script_path}", file=sys.stderr)
            sys.exit(1)
        if not script_path.endswith(('.sh', '.py')):
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -s 参数指定的脚本文件扩展名必须是 .sh 或 .py，当前值：{script_path}", file=sys.stderr)
            sys.exit(1)
        # 检查脚本文件内容的有效性
        check_script_file(args.s)


    # -f 参数检查
    # 检查CSV文件是否为空
    # 检查CSV文件扩展名，必须是csv
    if args.f:
        if not os.path.exists(args.f):
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -f 参数指定的 CSV 文件不存在：{args.f}", file=sys.stderr)
            sys.exit(1)
        if os.path.getsize(args.f) == 0:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -f 参数指定的 CSV 文件为空：{args.f}", file=sys.stderr)
            sys.exit(1)
        if not args.f.endswith('.csv'):
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -f 参数指定的 CSV 文件扩展名必须是 .csv，当前值：{args.f}", file=sys.stderr)
            sys.exit(1)

    # -t 参数检查
    if args.t:
        try:
            connect_timeout, cmd_timeout = map(int, args.t.split('-'))
            if connect_timeout <= 0 or cmd_timeout <= 0:
                raise ValueError("超时时间必须是正整数")
        except ValueError as e:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -t 参数格式错误，必须是 '连接超时-执行超时' 格式的正整数，当前值：{args.t}", file=sys.stderr)
            sys.exit(1)

    # -n 参数检查
    if args.n is not None:
        if args.n < 0:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} -n 参数必须是非负整数，当前值：{args.n}", file=sys.stderr)
            sys.exit(1)

    # --disinteractive 参数检查
    if args.disinteractive:
        if args.z:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_arguments]{config.COLOR_RESET} --disinteractive 参数不能与 -z 一起使用", file=sys.stderr)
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
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_script_file]{config.COLOR_RESET} 错误: {script_path} 不是UTF-8编码", file=sys.stderr)
            sys.exit(1)

    # 必须使用LF换行符(Unix格式)
    if b'\r\n' in data:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_script_file]{config.COLOR_RESET} 错误: {script_path} 不是LF换行符(Unix格式)", file=sys.stderr)
        sys.exit(1)


def check_configs():
    """检查配置文件的有效性"""

    if config.DEFAULT_SUDO_MODE not in ['direct', 'sudo']:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_configs]{config.COLOR_RESET} 'config.DEFAULT_SUDO_MODE'执行权限默认值必须是'direct'或'sudo'，当前值：'{config.DEFAULT_SUDO_MODE}'", file=sys.stderr)
        sys.exit(1)

    timeout_values = [
        config.DEFAULT_TIMEOUT_CONNECT,
        config.DEFAULT_TIMEOUT_CMD,

    ]
    for timeout_values in [config.DEFAULT_TIMEOUT_CONNECT, config.DEFAULT_TIMEOUT_CMD]:
        if not isinstance(timeout_values, int) or timeout_values <= 0:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_configs]{config.COLOR_RESET} 等待超时默认值必须是正整数（单位：秒），存在错误配置数值：'{timeout_values}'", file=sys.stderr)
            sys.exit(1)


    if config.DEFAULT_PORT is not None:
        if not isinstance(config.DEFAULT_PORT, int) or not (1 <= config.DEFAULT_PORT <= 65535):
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_configs]{config.COLOR_RESET} 'config.DEFAULT_PORT'CSV文件默认端口必须是正整数，且范围在1-65535之间，当前值：'{config.DEFAULT_PORT}'", file=sys.stderr)
            sys.exit(1)

    if config.DEFAULT_USER is not None:
        if not isinstance(config.DEFAULT_USER, str) :
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_configs]{config.COLOR_RESET} 'config.DEFAULT_USER'CSV文件默认用户名必须是非空字符串，当前值：'{config.DEFAULT_USER}'", file=sys.stderr)
            sys.exit(1)

    if config.DEFAULT_PASSWORD is not None:
        if not isinstance(config.DEFAULT_PASSWORD, str) :
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_configs]{config.COLOR_RESET} 'config.DEFAULT_PASSWORD'CSV文件默认密码必须是字符串格式（base64编码后的字符串），当前值类型：'{type(config.DEFAULT_PASSWORD).__name__}'", file=sys.stderr)
            sys.exit(1)

        try:
            base64.b64decode(config.DEFAULT_PASSWORD.encode()).decode('utf-8')
        except Exception as e:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_csv_file]{config.COLOR_RESET} 错误: 'config.DEFAULT_PASSWORD'配置的base64编码字符串解码失败: {str(e)}", file=sys.stderr)
            print("提示: 请检查配置文件中的'config.DEFAULT_PASSWORD'是否正确（base64编码后的字符串）", file=sys.stderr)
            sys.exit(1)



def check_dependencies():
    """检查系统环境依赖"""

    min_version = (3, 8)  
    if sys.version_info < min_version:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_dependencies]{config.COLOR_RESET} Python 版本过低 (需要 >= {'.'.join(map(str, min_version))})，当前版本: {'.'.join(map(str, sys.version_info[:3]))}", file=sys.stderr)
        sys.exit(1)

    required_versions = {'paramiko': '2.7.1'}
    for package, min_version in required_versions.items():
        installed_version = version(package)
        if tuple(map(int, installed_version.split('.'))) < tuple(map(int, min_version.split('.'))):
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_dependencies]{config.COLOR_RESET} {package} 版本过低 (需要 >= {min_version})，当前版本: {installed_version}", file=sys.stderr)
            sys.exit(1)


def check_dangerous_dict(DANGEROUS_PATTERNS, validation_code=None):
    """
    检查命令或脚本内容是否包含危险模式
    包含规则完整性检查和防篡改验证
    """
    
    # 1. 检查规则是否为空
    if not DANGEROUS_PATTERNS:
        print(f"{config.COLOR_RED}危险命令检测规则为空，程序退出！{config.COLOR_RESET}")
        sys.exit(1)
    
    # 2. 检查规则数量是否足够（至少10行）
    if len(DANGEROUS_PATTERNS) < 10:
        print(f"{config.COLOR_RED}危险命令检测规则不足（当前{len(DANGEROUS_PATTERNS)}条，需要至少10条），程序退出！{config.COLOR_RESET}")
        sys.exit(1)
    
    # 3. 检查规则完整性（每个规则必须包含必要的字段）
    required_fields = ['name', 'example', 'regex', 'risk_level']
    for i, pattern in enumerate(DANGEROUS_PATTERNS):
        for field in required_fields:
            if field not in pattern:
                print(f"{config.COLOR_RED}危险命令检测规则不完整（第{i+1}条缺少字段'{field}'），程序退出！{config.COLOR_RESET}")
                sys.exit(1)
            if not pattern[field]:
                print(f"{config.COLOR_RED}危险命令检测规则不完整（第{i+1}条字段'{field}'为空），程序退出！{config.COLOR_RESET}")
                sys.exit(1)
    
    # 4. 校验危险模式规则是否被篡改
    if validation_code:
        try:
            import hashlib
            import json
            
            # 将规则转换为JSON字符串并进行标准化（确保顺序一致）
            patterns_json = json.dumps(DANGEROUS_PATTERNS, sort_keys=True, ensure_ascii=False)
            
            # 计算哈希值
            actual_hash = hashlib.sha256(patterns_json.encode('utf-8')).hexdigest()
            
            if actual_hash != validation_code:
                print(f"{config.COLOR_RED}风险命令检测规则已被篡改，程序退出！{config.COLOR_RESET}")
                sys.exit(1)
        except Exception as e:
            print(f"{config.COLOR_RED}规则校验失败: {e}{config.COLOR_RESET}")
            sys.exit(1)
    
    # # 计算校验码（只需要执行一次）
    # import hashlib
    # import json
    # patterns_json = json.dumps(DANGEROUS_PATTERNS, sort_keys=True, ensure_ascii=False)
    # validation_code = hashlib.sha256(patterns_json.encode('utf-8')).hexdigest()
    # print(f"校验码: {validation_code}")

    # # 调用函数（必须提供校验码）
    # check_command_dangerous_patterns(args, DANGEROUS_PATTERNS, validation_code=validation_code)


def check_dangerous_patterns(args, dangerous_dict, disinteractive=False):
    """检查命令或脚本内容是否包含危险模式"""
    
    is_script = True if args.s else False
    script_path = args.s if args.s else ""
    
    # 检查是否是脚本文件路径
    if args.s:
        try:
            # 读取脚本文件内容
            with open(args.s, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        except Exception as e:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_dangerous_patterns]{config.COLOR_RESET} 读取脚本内容失败: {str(e)}", file=sys.stderr)
            exit(1)
    else:
        lines = [args.c]
    
    # 预处理所有行：分割命令和处理前缀
    processed_lines = []
    for line_num, line_content in enumerate(lines, 1):
        stripped_line = line_content.strip()
        
        # 跳过注释行和空行
        if not stripped_line or stripped_line.startswith('#'):
            continue
        
        # 第一步：按命令分隔符分割
        commands = []
        temp_line = stripped_line
        
        # 处理所有可能的分隔符
        separators = [';', '&&', '||', '|', '&']
        for sep in separators:
            if sep in temp_line:
                parts = temp_line.split(sep)
                # 将分隔符前后的部分分别处理
                for i, part in enumerate(parts):
                    if part.strip():  # 非空部分
                        commands.append(part.strip())
                break  # 一次只处理一种分隔符，避免复杂嵌套
        else:
            # 如果没有分隔符，整个作为一条命令
            commands = [temp_line]
        
        # 第二步：处理每条命令的前缀（如sudo）
        final_commands = []
        for cmd in commands:
            # 去除常见的前缀命令
            prefixes = ['sudo', 'time', 'nohup', 'setsid', 'stdbuf']
            for prefix in prefixes:
                if cmd.startswith(prefix + ' '):
                    # 去掉前缀和后面的空格
                    cmd = cmd[len(prefix):].strip()
                    break  # 一次只去除一个前缀
            
            if cmd:  # 如果去除前缀后还有内容
                final_commands.append(cmd)
        
        # 将处理后的命令添加到最终行列表
        processed_lines.extend([(line_num, cmd) for cmd in final_commands])
    
    all_matches = []
    
    # 检查处理后的命令
    for line_info in processed_lines:
        line_num, command = line_info
        
        # 检查每个危险模式
        for pattern in dangerous_dict:
            # 跳过注释掉的正则规则
            if pattern['regex'].strip().startswith('#'):
                continue

            # 使用正则表达式在命令中搜索匹配模式
            if re.search(pattern['regex'], command, re.IGNORECASE):
                match_info = {
                    'line': line_num,
                    'content': command,
                    'pattern': pattern,
                    'is_script': is_script,
                    'script_path': script_path if is_script else None
                }
                all_matches.append(match_info)
    
    # 如果没有匹配，直接返回
    if not all_matches:
        return
    
    # 按风险级别排序：forbidden > high > medium > low
    risk_order = {'forbidden': 0, 'high': 1, 'medium': 2, 'low': 3}
    highest_risk_match = min(all_matches, key=lambda x: risk_order[x['pattern']['risk_level']])
    
    # 根据最高风险级别处理
    if highest_risk_match['pattern']['risk_level'] == 'forbidden':
        print_danger_warning([highest_risk_match], is_forbidden=True)
        sys.exit(1)
    elif not disinteractive:
        print_danger_warning([highest_risk_match], is_forbidden=False)
        
        # 获取用户确认
        if not utils.get_user_confirmation(f"\n{config.COLOR_YELLOW}已明确风险继续执行？{config.COLOR_RESET}", yorn=False):
            print(f"{config.COLOR_YELLOW}操作已取消{config.COLOR_RESET}")
            sys.exit(1)

def print_danger_warning(matches, is_forbidden=False):
    """打印危险命令警告信息（合并函数）"""
    
    if is_forbidden:
        title = "🚫  发现禁止命令 🚫"
        footer = "此命令被禁止执行，程序将立即退出！"
    else:
        title = "⚠️  发现危险命令 ⚠️"
        footer = "是否继续执行？这可能会带来安全风险！"
    

    for match in matches:
        source_info = f"来源: {'脚本: ' + match['script_path'] if match['is_script'] else '命令'}"
        
        # 根据风险级别选择颜色
        risk_level = match['pattern']['risk_level']
        if risk_level == 'forbidden':
            risk_color = config.COLOR_RED
        elif risk_level == 'high':
            risk_color = config.COLOR_RED
        elif risk_level == 'medium':
            risk_color = config.COLOR_YELLOW
        else:
            risk_color = config.COLOR_WHITE
        
        warning_msg = [
            f"{risk_color}\n╔════════════════════════════════════════════════════════════╗",
            f"{risk_color}║                  {title.center(15)}                   ",
            f"{risk_color}╠════════════════════════════════════════════════════════════╣"
        ]
        warning_msg.extend([
            f"{risk_color}║    {risk_color}{source_info.ljust(55)}{risk_color}",
            f"{risk_color}║    {risk_color}行号: {match['line']}{' '*(53-len(str(match['line'])))}",
            f"{risk_color}║    内容:{config.COLOR_RED} {match['content'][:46]}{' '*(50-len(match['content'][:46]))}",
            f"{risk_color}║    {risk_color}分类: {match['pattern']['name'][:46]}{' '*(50-len(match['pattern']['name'][:46]))}",
            f"{risk_color}║    {risk_color}级别: {risk_level.upper()}{' '*(50-len(risk_level))}",
            f"{risk_color}╠════════════════════════════════════════════════════════════╢"
        ])

    warning_msg.extend([
        f"{risk_color}║ {risk_color}{footer.center(40)}",
        f"{risk_color}╚════════════════════════════════════════════════════════════╝"
    ])
    
    print("\n".join(warning_msg))


