import shlex
import re

def add_sudo_to_commands(cmd_string: str) -> str:
    """
    在命令行中的每个独立命令前添加 sudo 前缀，但排除环境变量赋值和export命令
    
    参数:
        cmd_string: 原始命令行字符串，可能包含多个命令和分隔符
        
    返回:
        完整的 bash -c 执行命令，每个子命令前都添加了 sudo，所有特殊字符已正确转义
    """
    
    # 移除注释
    cmd_string = re.sub(r'#.*$', '', cmd_string).strip()
    if not cmd_string:
        return "bash -c ''"
    
    # 使用 shlex 拆分但保留引号信息用于重建
    tokens = shlex.split(cmd_string, posix=True)
    
    result = []
    i = 0
    n = len(tokens)
    in_assignment = False
    current_command = []
    
    def process_command(command_tokens):
        """处理单个命令，决定是否添加sudo"""
        if not command_tokens:
            return ""
        
        # 检查是否是赋值或export命令
        first_token = command_tokens[0]
        if '=' in first_token and not first_token.startswith('='):
            return " ".join(command_tokens)  # 变量赋值，不加sudo
        
        if first_token == 'export' and len(command_tokens) > 1 and '=' in command_tokens[1]:
            return " ".join(command_tokens)  # export命令，不加sudo
        
        # 普通命令，添加sudo
        return "sudo " + " ".join(command_tokens)
    
    while i < n:
        token = tokens[i]
        
        # 检查是否是命令分隔符
        if token in ['&&', '||', ';', '|', '&']:
            # 处理当前积累的命令
            if current_command:
                result.append(process_command(current_command))
                current_command = []
            
            # 添加分隔符（注意空格处理）
            if token in ['&&', '||', ';']:
                result.append(f" {token} ")
            elif token in ['|', '&']:
                result.append(f"{token}")
            i += 1
        else:
            current_command.append(token)
            i += 1
    
    # 处理最后一个命令
    if current_command:
        result.append(process_command(current_command))
    
    # 构建完整命令
    processed_command = "".join(result)
    
    # 安全转义
    escaped_command = shlex.quote(processed_command)
    return f"bash -c {escaped_command}"

# 测试函数
def test_add_sudo():
    test_cases = [
        "ls -la",
        "VAR=value ls -la",
        "export PATH=/usr/bin && ls -la",
        "echo 'hello world' | grep hello",
        "cd /tmp && pwd ; whoami",
        "VAR=value ANOTHER=test echo 'test'",
        "export TEST=123 && echo $TEST",
        "ls -la | grep txt | wc -l",
        "(cd /tmp && pwd)",  # 子shell - 这个会比较复杂
        "echo 'test > file'",  # 引号内的重定向
        "# 这是注释\nls -la",  # 带注释
        "env VAR=value command",  # env命令
    ]
    
    for test in test_cases:
        print(f"输入: {test}")
        print(f"输出: {add_sudo_to_commands(test)}")
        print("-" * 50)

if __name__ == "__main__":
    test_add_sudo()