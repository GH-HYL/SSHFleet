import re
from typing import Dict, Union

def convert_env_vars(env_input: Union[str, Dict[str, str]]) -> Dict[str, str]:
    """
    将多种格式的环境变量转换为 asyncssh 需要的字典格式
    
    Args:
        env_input: 输入的环境变量，可以是：
                  - 字符串 (如 "KEY1=value1;KEY2=value2")
                  - 字典 (如 {'KEY1': 'value1'})
    
    Returns:
        标准化后的环境变量字典
    """
    if isinstance(env_input, dict):
        return env_input
    
    if not isinstance(env_input, str):
        raise ValueError("环境变量输入必须是字符串或字典")
    
    # 统一替换所有键值对分隔符为冒号
    normalized = env_input.replace('=', ':')
    
    # 处理多种分隔符（支持, ; 空格和换行）
    pairs = re.split(r'[,;\s\n]+', normalized.strip())
    
    env_dict = {}
    for pair in pairs:
        if not pair:
            continue
            
        # 分割键值对（现在统一用冒号分隔）
        if ':' not in pair:
            raise ValueError(f"无效的环境变量格式: {pair}")
            
        key, value = pair.split(':', 1)
        env_dict[key.strip()] = value.strip()
    
    return env_dict

# 测试用例
test_cases = [
    "KEY1=value1,KEY2=value2",    # 逗号分隔
    "KEY1:value1;KEY2:value2",    # 分号分隔（已经是目标格式）
    "KEY1=value1 KEY2=value2",     # 空格分隔
    "KEY1=value1\nKEY2=value2",    # 换行分隔
    {'KEY1': 'value1'},           # 直接传入字典
    "KEY1=value1=extra",          # 值包含等号
]

for case in test_cases:
    try:
        result = convert_env_vars(case)
        print(f"输入: {repr(case)}")
        print(f"输出: {result}\n")
    except ValueError as e:
        print(f"错误: {e}\n")

# # 输出到 args.e 的示例
# args_e = "PATH=/usr/bin,LANG=en_US.UTF-8;HOME=/user"
# args.env = convert_env_vars(args_e)
# print(f"最终转换结果: {args.env}")