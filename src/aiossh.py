# -*- coding: utf-8 -*-
# SSHexec 异步执行模块

# [主线程]
# ├── 事件循环 (协程调度器)
# │   ├── 协程1：SSH连接执行任务
# │   ├── 协程2：SSH连接执行任务
# │   └── ...
# └── 输出线程 (消费者)

# [Main Process]
# │
# ├── [Main Thread]
# │   │
# │   ├── asyncio Event Loop
# │   │   ├── Coroutine 1: SSH Task (host1)
# │   │   ├── Coroutine 2: SSH Task (host2)
# │   │   └── ... (max_concurrency)
# │   │
# │   └── Thread-safe Queue
# │
# └── [Output Thread]
#     └── Result Consumer

# 系统或第三方模块
import asyncio
import asyncssh
import threading
import queue
import os
import signal
from datetime import datetime
from typing import Dict, List, Optional

# 自定义模块
import src.config as config
import src.output as output
import src.utils as utils
import src.core as core

# 全局结果队列，用于生产者-消费者模式
result_queue = queue.Queue()



async def asyncssh_connect_execute_output(
    runner: Dict[str, str], 
    command: str, 
    connect_timeout: int, 
    exec_timeout: int, 
    env: str = "",
    use_sudo: bool = False,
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
    start_time = datetime.now()                     # 执行开始时间
    connect_timeout = connect_timeout     # 连接超时时间
    exec_timeout = exec_timeout        # 执行超时时间
    result = {
        "ip": runner.get("ip"),
        "port": runner.get("port"),
        "user": runner.get("user"),
        "password": runner.get("password"),
        "connect_timeout": connect_timeout,
        "exec_timeout": exec_timeout,
        "use_sudo": use_sudo,
        "env": env,
        "command": command,
        "output": None,
        "stdout": None,
        "stderr": None,
        "exit_status": None,
        "exit_status_bool": None,
        "exit_type": None,
        "target_start_time": None,
        "target_end_time": None,
        "exec_start_time": start_time,
        "exec_end_time": None,
        "exec_time": 0.0
    }
    
    try:
        # 创建异步协程，建立SSH连接
        async with asyncssh.connect(
            host=runner["ip"],
            port=runner["port"],
            username=runner["user"],
            password=runner["password"],
            known_hosts=None,
            connect_timeout=connect_timeout
        ) as conn:
            try:
                date_cmd = "date '+%Y-%m-%d %H:%M:%S'"
                # 异步等待指向性，获取目标开始时间
                date_result = await conn.run(date_cmd, timeout=3)
                # 在值（已处理\n）不为空的情况下，而且标准输出不为空的情况下（如果是 None 使用.stdout会直接报错），才记录目标开始时间
                result["target_start_time"] = date_result.stdout.strip() if date_result and date_result.stdout else "命令开始时间获取失败，请检查date命令返回结果"
                
                # 构建完整命令
                full_command = command
                
                # 添加sudo前缀
                if use_sudo:
                    full_command = f"sudo {full_command}"
                
                # 添加环境变量
                if env:
                    full_command = f"export {env} && {full_command}"
                
                # 执行命令
                cmd_result = await conn.run(
                    full_command, 
                    timeout=exec_timeout,
                    check=False,  # 不抛出异常，让我们自己处理退出码
                )
                
                # 获取目标结束时间
                date_result = await conn.run(date_cmd, timeout=3)
                result["target_end_time"] = date_result.stdout.strip() if date_result and date_result.stdout else "命令结束时间获取失败，请检查date命令返回结果"  
                
                # 记录执行结果
                result["output"] = cmd_result.stdout or ""
                result["stdout"] = cmd_result.stdout or ""
                result["stderr"] = cmd_result.stderr or ""
                result["exit_status"] = cmd_result.exit_status
                result["exit_status_bool"] = cmd_result.exit_status == 0
                
                # 执行结果分类
                if result["exit_status"] == 0:
                    result["exit_type"] = "执行成功"
                else:
                    result["exit_type"] = f'返回值：{result["exit_status"]}'
            except Exception as e:
                # 处理执行中的异常的错误分类
                result["output"] = str(e)
                result["exit_status"] = -98
                result["exit_status_bool"] = False
                result["exit_type"] = "执行代码出现异常"
                
            
    except Exception as e:
        # 处理连接中的异常的错误分类
        result["output"] = str(e)
        result["exit_status"] = -99
        result["exit_status_bool"] = False
        result["exit_type"] = utils.async_classify_error(str(e))

    # 记录执行结束时间和耗时
    end_time = datetime.now()
    result["exec_end_time"] = end_time
    result["exec_time"] = (end_time - start_time).total_seconds()
    
    return result

async def create_asyncio_task(
    runners: List[Dict[str, str]], 
    env: str, 
    use_sudo: bool,
    command: str, 
    connect_timeout: int, 
    exec_timeout: int, 
    max_concurrency: int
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
    if max_concurrency == 0:
        max_concurrency = len(runners)

    # 使用信号量控制并发
    semaphore = asyncio.Semaphore(max_concurrency)
    
    async def run_with_semaphore(runner):

        # 尝试获取信号量：成功获取（计数器>0）：立即执行execute_remote_command失败获取（计数器=0）：挂起当前协程，进入等待队列
        async with semaphore:

            # 执行远程命令
            return await asyncssh_connect_execute_output(
                runner, command, connect_timeout, exec_timeout, env, use_sudo
            )
    
    # 循环字典列表，创建所有任务，创建len(runners)个task任务（创建一组协程对象）， run_with_semaphore(runner)调用返回一个协程对象
    tasks = [run_with_semaphore(runner) for runner in runners]
    
    # 并发执行所有任务，未激活状态的任务会被激活，激活后会进入事件循环，等待信号量释放，释放后会再次进入事件循环，直到所有任务都执行完毕
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    # 最终的所有数据字典列表
    final_results = []

    # enumerate(results)是 Python 中用于 ​​同时获取迭代元素的索引和值​​ 的高效工具
    for i, result in enumerate(results):

        final_results.append(result)

    return final_results

def output_processor(log_dir: str):
    """
    输出处理器 - 消费者函数，从队列中取出结果并输出
    
    Args:
        log_dir: 输出文件路径
        debug: 是否启用调试模式
    """

    # 配置日志文件路径
    log_file = os.path.join(log_dir, "output.log")
    
    # 打开输出文件
    with open(log_file, 'w', encoding='utf-8') as f:
        while True:
            try:
                # 从队列中获取结果
                result = result_queue.get(timeout=1)
                
                # 如果收到结束信号，退出循环
                if result == "DONE":
                    break
                
                # 格式化输出
                output_text = output.format_terminal_output(result)
                
                # 输出到终端
                print(output_text)
                
                # 输出到文件
                f.write(output_text + "\n" + "-" * 80 + "\n")
                f.flush()  # 确保立即写入文件
                
            except queue.Empty:
                # 队列为空，继续等待
                continue



async def asyncssh_executor_manager(args, runners: List[Dict[str, str]], log_dir: str): 
    """
    主执行函数，协调远程命令执行和结果输出
    
    Args:
        args: 命令行参数对象
        runners: 目标节点信息列表
    """

    signal.signal(signal.SIGINT, core.handle_interrupt)


    # 解析超时参数
    timeout_parts = args.t.split('-')
    connect_timeout = int(timeout_parts[0])
    exec_timeout = int(timeout_parts[1])
    
    if args.m == 'sudo':
        use_sudo = True
    elif args.m == 'direct':
        use_sudo = False

    # 确定要执行的命令
    if args.c:
        command = args.c
    else:
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        with open(args.s, 'r', encoding='utf-8') as f:
            command = f.read()
    
    # 已废弃：启动了一个 ​​守护线程（daemon thread）​​ 用于处理输出内容 ,这种args=()的方式的传参方式，后面必须是元组，只有一个元素的时候也得有 , 
    # 1. 启动输出线程（非守护线程）
    output_thread = threading.Thread(target=output_processor, args=(log_dir,))
    # output_thread.daemon = True
    output_thread.start()
    
    try:
        # 2. 执行远程命令
        results = await create_asyncio_task(
            runners=runners,
            command=command,
            env=args.e,
            use_sudo=use_sudo,
            connect_timeout=connect_timeout,
            exec_timeout=exec_timeout,
            max_concurrency=args.n
        )
        
        # 3. 将结果放入队列
        for result in results:
            result_queue.put(result)
        
        # 4. 发送结束信号
        result_queue.put("DONE")
        
        # 5. 等待消费者线程完成（超时保护）（最多等待10秒）
        output_thread.join(timeout=10)  
        if output_thread.is_alive():
            print(f"{config.COLOR_RED}[WARNING]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:asyncssh_executor_manager]{config.COLOR_RESET} 警告：消费者线程未在超时时间内完成！")

    except Exception as e:
        print(f"{config.COLOR_RED}[WARNING]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:asyncssh_executor_manager]{config.COLOR_RESET} 警告：执行过程中出现异常！异常信息：{str(e)}")
        raise

    finally:
        # 发送结束信号
        result_queue.put("DONE")
        # 等待输出线程结束
        output_thread.join(timeout=5)

    return results

