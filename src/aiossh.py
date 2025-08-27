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
import os
import asyncio
import asyncssh
import threading
import queue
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
    full_command: str,
    connect_timeout: int, 
    exec_timeout: int, 
    env: Dict[str, str] = {},
    use_sudo: bool = False,
    ) -> Dict[str, Optional[str]]:
    """
    执行远程命令的异步函数
    
    Args:
        runner: 目标节点信息字典，包含ip, port, user, password
        command: 要执行的命令
        full_command: 要执行的命令，包含sudo和转义引号
        connect_timeout: 连接超时时间
        exec_timeout: 执行超时时间
        env: 环境变量字典
        use_sudo: 是否使用sudo执行
        
    Returns:
        Dict: 包含执行结果的字典
    """
    thread_start_time = datetime.now()              # 线程开始时间
    result = {
        "ip": runner.get("ip"),                     # 目标节点IP
        "connect_bool": None,                       # 连接状态：是否成功
        "connect_str": None,                        # 连接结果内容
        "exit_bool": None,                          # 执行状态：是否成功
        "exit_status": None,                        # 退出状态码
        "result_category": None,                    # 结果分类，包括连接成功、执行成功、执行失败、执行超时、执行代码异常等

        "command": command,                         # 执行命令
        "stdout": None,                             # 标准输出 含 标准错误输出

        "thread_start_time": thread_start_time,     # 线程开始时间 
        "thread_end_time": None,                    # 线程结束时间
        "shell_start_time": None,                   # shell开始时间
        "shell_end_time": None,                     # shell结束时间
        "thread_time_cost": 0.0,                    # 执行耗时
        "shell_time_cost": None,                    # shell执行耗时
        
        "port": runner.get("port"),                 # 目标节点端口
        "user": runner.get("user"),                 # 目标节点用户名 
        "password": runner.get("password"),         # 目标节点密码
        
        "full_command": full_command,               # 执行命令，包含sudo和转义引号
        "env": env,                                 # 环境变量
        "use_sudo": use_sudo,                       # 是否使用sudo执行
        "connect_timeout": connect_timeout,         # 连接超时时间
        "exec_timeout": exec_timeout,               # 执行超时时间
        
    }
    
    try:
        # 创建异步协程，建立SSH连接 as conn
        async with asyncssh.connect(
            host=runner["ip"],
            port=runner["port"],
            username=runner["user"],
            password=runner["password"],
            known_hosts=None,
            connect_timeout=connect_timeout
        ) as conn:
            # 连接成功，记录连接结果
            result["connect_str"] = "连接成功"
            # 连接成功，记录连接状态
            result["connect_bool"] = True
            
            try:
                # 获取shell开始时间
                date_cmd = "date +%s%N"
                # 异步等待指向性，获取目标开始时间
                date_result = await conn.run(date_cmd, timeout=3, check=False, stdout=asyncssh.PIPE, stderr=asyncssh.STDOUT)
                # 在值（已处理\n）不为空的情况下，而且标准输出不为空的情况下（如果是 None 使用.stdout会直接报错），才记录目标开始时间
                shell_start_time_str_ns = date_result.stdout.strip() if date_result and date_result.stdout else "命令开始时间获取失败，请检查date命令返回结果"
                # 开始计算纳秒级的目标执行时间，转化成'%Y-%m-%d_%H:%M:%S'
                result["shell_start_time"] = datetime.fromtimestamp(int(shell_start_time_str_ns) / 1_000_000_000).strftime('%Y-%m-%d_%H:%M:%S.%f')[:-3]
                
                # 执行命令
                cmd_result = await conn.run(full_command, timeout=exec_timeout, check=False, stdout=asyncssh.PIPE, stderr=asyncssh.STDOUT)
                
                # 获取shell结束时间
                date_result = await conn.run(date_cmd, timeout=3, check=False, stdout=asyncssh.PIPE, stderr=asyncssh.STDOUT)
                shell_end_time_str_ns = date_result.stdout.strip() if date_result and date_result.stdout else "命令结束时间获取失败，请检查date命令返回结果"  
                # 开始计算纳秒级的目标执行时间，转化成'%Y-%m-%d_%H:%M:%S'
                result["shell_end_time"] = datetime.fromtimestamp(int(shell_end_time_str_ns) / 1_000_000_000).strftime('%Y-%m-%d_%H:%M:%S.%f')[:-3]

                # 开始计算纳秒级的目标执行时间
                shell_time_cost_ns = int(shell_end_time_str_ns) - int(shell_start_time_str_ns)
                # 转换为秒级
                shell_time_cost = shell_time_cost_ns / 1_000_000_000
                # 记录目标执行时间 单位：秒 保留小数点后3位，并转为字符串
                result["shell_time_cost"] = f"{round(shell_time_cost, 3)}"


                # 记录执行结果
                result["stdout"] = cmd_result.stdout.strip() if cmd_result.stdout else ""
                result["exit_status"] = cmd_result.exit_status
                result["exit_bool"] = cmd_result.exit_status == 0
                
                # 执行结果分类
                if result["exit_status"] == 0:
                    result["result_category"] = "执行成功"
                else:
                    result["result_category"] = f'返回值：{result["exit_status"]}'

            except Exception as e:
                # 协程处理执行中的异常的错误分类
                result["exit_status"] = -999
                result["result_category"] = "连接成功后，执行命令时代码发出异常，异常信息：" + str(e)
                
            
    except Exception as e:
        # 协程处理连接中的异常的错误分类
        result["connect_str"] = str(e)
        result["connect_bool"] = False
        result["result_category"] = utils.async_classify_error(str(e))

    # 记录执行结束时间和耗时
    thread_end_time = datetime.now()
    result["thread_end_time"] = thread_end_time
    result["thread_time_cost"] = f"{round((thread_end_time - thread_start_time).total_seconds(), 3)}"
    
    return result

async def create_asyncio_task(
    runners: List[Dict[str, str]], 
    env: Dict[str, str], 
    use_sudo: bool,
    command: str, 
    full_command: str,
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
                runner, command, full_command, connect_timeout, exec_timeout, env, use_sudo
            )
    
    # 循环字典列表，创建所有任务，创建len(runners)个task任务（创建一组协程对象）， run_with_semaphore(runner)调用返回一个协程对象
    tasks = [run_with_semaphore(runner) for runner in runners]
    
    # 并发执行所有tasks任务，未激活状态的任务会被激活，激活后会进入事件循环，等待信号量释放，释放后会再次进入事件循环，直到所有任务都执行完毕
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    # 结果数据字典列表
    final_results = []

    # 处理结果 放入enumerate(results)是 Python 中用于 ​​同时获取迭代元素的索引和值​​ 的高效工具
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

    if args.m == "sudo":
        use_sudo = True
    else:
        use_sudo = False

    # 解析超时参数
    timeout_parts = args.t.split('-')
    connect_timeout = int(timeout_parts[0])
    exec_timeout = int(timeout_parts[1])
    
    # 确定要执行的命令
    if args.c:
        command = args.c
        full_command = utils.add_env_sudo_to_commands(args)
    else:
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        # 读取脚本文件内容，这里可能存在重大隐患，直接读写作为命令执行，可能直接破坏脚本内容
        with open(args.s, 'r', encoding='utf-8') as f:
            command = f.read()
    
    # 1. 启动输出线程（非守护线程）
    output_thread = threading.Thread(target=output_processor, args=(log_dir,))
    # output_thread.daemon = True
    output_thread.start()
    
    try:
        # 2. 执行远程命令
        final_results = await create_asyncio_task(
            runners=runners,
            command=command,
            full_command=full_command,
            env=args.e,
            use_sudo=use_sudo,
            connect_timeout=connect_timeout,
            exec_timeout=exec_timeout,
            max_concurrency=args.n
        )
        
        # 3. 将结果放入队列
        for final_result in final_results:
            result_queue.put(final_result)
        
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

    return final_results

def execute_asyncssh(args, nodesinfos, log_dir):
    # 将asyncio模块加载到确认执行后，优化main文件启动速度
        final_results = asyncio.run(asyncssh_executor_manager(args, nodesinfos, log_dir))
        return final_results
