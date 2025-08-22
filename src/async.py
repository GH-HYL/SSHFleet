# -*- coding: utf-8 -*-
# SSHexec 异步执行模块

import asyncio
import asyncssh
import threading
import queue

from datetime import datetime
from typing import Dict, List, Optional, Tuple
from concurrent.futures import ThreadPoolExecutor


from src.config import COLOR_CYAN, COLOR_GREEN, COLOR_RED, COLOR_YELLOW, COLOR_RESET
from src.config import TOOL_NAME, DEFAULT_SUDO_MODE, DEBUG, DEFAULT_TIMEOUT_CONNECT, DEFAULT_TIMEOUT_CMD

from src.config import COLOR_RESET
from src.dict import ERROR_CATEGORIES

# 全局结果队列，用于生产者-消费者模式
result_queue = queue.Queue()

def async_classify_error(error_text: str) -> str:
    """根据错误文本内容进行分类函数"""
    
    if not error_text:
        return "连接成功"
    
    # 转换为小写进行匹配
    error_lower = error_text.lower()
    
    for category, keywords in ERROR_CATEGORIES.items():
        # 获取单个中文的多个关键词
        for keyword in keywords:
            # 检查关键词是否在错误文本中
            if keyword in error_lower:
                return category
    if DEBUG:
        print(f"{COLOR_RED}[ERROR]{COLOR_RESET}{COLOR_YELLOW}[function:async_classify_error]{COLOR_RESET} 错误分类失败: {error_text}", file=sys.stderr)     

    return "未知连接错误"

def async_classify_result(error_category: str, exit_status: int) -> str:
    """根据错误分类和退出状态码进行最终结果分类"""
    
    if error_category != "执行成功" and error_category != "未知错误":
        return error_category
    
    if exit_status == 0:
        return "执行成功"
    else:
        return f"返回值：{exit_status}"

async def execute_remote_command(
    runner: Dict[str, str], 
    command: str, 
    connect_timeout: int, 
    exec_timeout: int, 
    env: str = "",
    use_sudo: bool = False
) -> Dict[str, Optional[str]]:
    """
    执行远程命令的异步函数
    
    Args:
        runner: 目标节点信息字典，包含ip, port, user, password
        command: 要执行的命令
        connect_timeout: 连接超时时间
        exec_timeout: 执行超时时间
        env: 环境变量字符串
        use_sudo: 是否使用sudo执行
        
    Returns:
        Dict: 包含执行结果的字典
    """
    start_time = datetime.now()
    result = {
        "ip": runner.get("ip"),
        "port": runner.get("port"),
        "user": runner.get("user"),
        "password": runner.get("password"),
        "connect_timeout": connect_timeout,
        "exec_timeout": exec_timeout,
        "env": env,
        "command": command,
        "output": None,
        "stdout": None,
        "stderr": None,
        "result_code": None,
        "result_bool": None,
        "result_type": None,
        "target_start_time": None,
        "target_end_time": None,
        "exec_start_time": start_time,
        "exec_end_time": None,
        "exec_time": 0.0
    }
    
    try:
        # 建立SSH连接
        async with asyncssh.connect(
            host=runner["ip"],
            port=int(runner.get("port", 22)),
            username=runner["user"],
            password=runner["password"],
            known_hosts=None,
            connect_timeout=connect_timeout
        ) as conn:
            # 获取目标开始时间
            date_cmd = "date '+%Y-%m-%d %H:%M:%S'"
            date_result = await conn.run(date_cmd, timeout=10)
            result["target_start_time"] = date_result.stdout.strip() if date_result else "未知"
            
            # 构建完整命令
            full_command = command
            
            # 添加环境变量
            if env:
                full_command = f"export {env} && {full_command}"
            
            # 添加sudo前缀
            if use_sudo:
                full_command = f"sudo {full_command}"
            
            # 执行命令
            cmd_result = await conn.run(
                full_command, 
                timeout=exec_timeout,
                check=False  # 不抛出异常，让我们自己处理退出码
            )
            
            # 获取目标结束时间
            date_result = await conn.run(date_cmd, timeout=10)
            result["target_end_time"] = date_result.stdout.strip() if date_result else "未知"
            
            # 记录执行结果
            result["stdout"] = cmd_result.stdout or ""
            result["stderr"] = cmd_result.stderr or ""
            result["output"] = f"{cmd_result.stdout or ''}\n{cmd_result.stderr or ''}".strip()
            result["result_code"] = cmd_result.exit_status
            result["result_bool"] = cmd_result.exit_status == 0
            
            # 分类结果
            error_category = async_classify_error(result["stderr"])
            result["result_type"] = async_classify_result(error_category, result["result_code"])
            
    except Exception as e:
        # 处理连接或执行过程中的异常
        error_msg = str(e)
        result["stderr"] = error_msg
        result["output"] = error_msg
        result["result_bool"] = False
        
        # 分类错误
        error_category = async_classify_error(error_msg)
        result["result_type"] = error_category
    
    # 记录执行结束时间和耗时
    end_time = datetime.now()
    result["exec_end_time"] = end_time
    result["exec_time"] = (end_time - start_time).total_seconds()
    
    return result

async def run_remote_commands(
    runners: List[Dict[str, str]], 
    command: str, 
    connect_timeout: int, 
    exec_timeout: int, 
    env: str = "", 
    use_sudo: bool = False,
    max_concurrency: int = 0
) -> List[Dict[str, Optional[str]]]:
    """
    并发执行远程命令
    
    Args:
        runners: 目标节点信息列表
        command: 要执行的命令
        connect_timeout: 连接超时时间
        exec_timeout: 执行超时时间
        env: 环境变量
        use_sudo: 是否使用sudo
        max_concurrency: 最大并发数，0表示无限制
        
    Returns:
        List[Dict]: 所有节点的执行结果列表
    """
    # 如果没有指定最大并发数，则使用节点数量
    if max_concurrency <= 0:
        max_concurrency = len(runners)
    
    # 使用信号量控制并发
    semaphore = asyncio.Semaphore(max_concurrency)
    
    async def run_with_semaphore(runner):
        async with semaphore:
            return await execute_remote_command(
                runner, command, connect_timeout, exec_timeout, env, use_sudo
            )
    
    # 创建所有任务
    tasks = [run_with_semaphore(runner) for runner in runners]
    
    # 并发执行所有任务
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    # 处理异常结果
    final_results = []
    for i, result in enumerate(results):
        if isinstance(result, Exception):
            # 创建错误结果字典
            error_result = {
                "ip": runners[i].get("ip"),
                "port": runners[i].get("port"),
                "user": runners[i].get("user"),
                "password": runners[i].get("password"),
                "connect_timeout": connect_timeout,
                "exec_timeout": exec_timeout,
                "env": env,
                "command": command,
                "output": str(result),
                "stdout": None,
                "stderr": str(result),
                "result_code": None,
                "result_bool": False,
                "result_type": async_classify_error(str(result)),
                "target_start_time": None,
                "target_end_time": None,
                "exec_start_time": datetime.now(),
                "exec_end_time": datetime.now(),
                "exec_time": 0.0
            }
            final_results.append(error_result)
        else:
            final_results.append(result)
    
    return final_results

def output_processor(output_file: str, debug: bool = False):
    """
    输出处理器 - 消费者函数，从队列中取出结果并输出
    
    Args:
        output_file: 输出文件路径
        debug: 是否启用调试模式
    """
    # 打开输出文件
    with open(output_file, 'w', encoding='utf-8') as f:
        while True:
            try:
                # 从队列中获取结果
                result = result_queue.get(timeout=1)
                
                # 如果收到结束信号，退出循环
                if result == "DONE":
                    break
                
                # 格式化输出
                output_text = format_result(result, debug)
                
                # 输出到终端
                print(output_text)
                
                # 输出到文件
                f.write(output_text + "\n" + "-" * 80 + "\n")
                f.flush()  # 确保立即写入文件
                
            except queue.Empty:
                # 队列为空，继续等待
                continue

def format_result(result: Dict, debug: bool = False) -> str:
    """
    格式化执行结果用于输出
    
    Args:
        result: 执行结果字典
        debug: 是否输出调试信息
        
    Returns:
        str: 格式化后的输出字符串
    """
    lines = [
        f"IP: {result['ip']}",
        f"端口: {result['port']}",
        f"用户: {result['user']}",
        f"命令: {result['command']}",
        f"执行结果: {result['result_type']}",
        f"返回码: {result['result_code']}",
        f"目标开始时间: {result['target_start_time']}",
        f"目标结束时间: {result['target_end_time']}",
        f"本地执行耗时: {result['exec_time']:.2f}秒",
        f"标准输出:",
        f"{result['stdout']}",
        f"标准错误:",
        f"{result['stderr']}",
    ]
    
    # 添加调试信息
    if debug:
        lines.insert(0, "=== 调试信息 ===")
        lines.extend([
            f"连接超时: {result['connect_timeout']}",
            f"执行超时: {result['exec_timeout']}",
            f"环境变量: {result['env']}",
            f"本地开始时间: {result['exec_start_time']}",
            f"本地结束时间: {result['exec_end_time']}",
        ])
    
    return "\n".join(lines)

async def main_executor(args, runners: List[Dict[str, str]]):
    """
    主执行函数，协调远程命令执行和结果输出
    
    Args:
        args: 命令行参数对象
        runners: 目标节点信息列表
    """
    # 解析超时参数
    timeout_parts = args.t.split('-')
    connect_timeout = int(timeout_parts[0])
    exec_timeout = int(timeout_parts[1])
    
    # 确定要执行的命令
    if hasattr(args, 'c') and args.c:
        command = args.c
    else:
        # 读取脚本文件内容
        with open(args.s, 'r', encoding='utf-8') as f:
            command = f.read()
    
    # 启动输出处理器线程
    output_thread = threading.Thread(
        target=output_processor, 
        args=(args.output_file, args.debug)
    )
    output_thread.daemon = True
    output_thread.start()
    
    try:
        # 执行远程命令
        results = await run_remote_commands(
            runners=runners,
            command=command,
            connect_timeout=connect_timeout,
            exec_timeout=exec_timeout,
            env=args.e,
            use_sudo=hasattr(args, 'm') and args.m == 'sudo',
            max_concurrency=args.n if hasattr(args, 'n') and args.n > 0 else 0
        )
        
        # 将结果放入队列
        for result in results:
            result_queue.put(result)
        
    finally:
        # 发送结束信号
        result_queue.put("DONE")
        # 等待输出线程结束
        output_thread.join(timeout=5)

# 使用示例
if __name__ == "__main__":
    # 示例参数对象
    class Args:
        c = "pwd; ls -l"
        t = "10-30"
        m = "sudo"
        e = "PATH=/usr/local/bin:$PATH"
        n = 5
        debug = True
        output_file = "results.txt"
    
    args = Args()
    
    # 示例 runners
    runners = [
        {"ip": "192.168.1.100", "port": "22", "user": "user1", "password": "pass1"},
        {"ip": "192.168.1.101", "port": "22", "user": "user2", "password": "pass2"},
    ]
    
    # 运行主执行器
    asyncio.run(main_executor(args, runners))