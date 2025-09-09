# -*- coding: utf-8 -*-
# SSHexec 异步执行文件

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
from unittest import result
from logging import exception
import asyncssh
import threading
import queue
import signal
from loguru import logger
from datetime import datetime
from typing import Dict, List, Optional
from posixpath import join as posix_join

# 自定义模块
import src.config as config
import src.output as output
import src.utils as utils
import src.asyncssh.asyncssh_utils as asyncssh_utils

# 全局结果队列，用于生产者-消费者模式
result_queue = queue.Queue()

async def asyncssh_connect_execute_output(
    runner: Dict[str, str], 
    command: str, 
    full_command: str,
    connect_timeout: int, 
    exec_timeout: int, 
    interpreter:Optional[str],
    env: Dict[str, str] = {},
    use_sudo: bool = False,
    ) -> Dict[str, Optional[str]]:
    """
    功能：
        异步SSH连接执行任务，连接成功后执行命令，将结果输出到结果队列
        
    参数：
        runner: 目标节点信息字典，包含ip, port, user, password
        command: 要执行的命令
        full_command: 要执行的命令，包含sudo和转义引号
        connect_timeout: 连接超时时间
        exec_timeout: 执行超时时间
        env: 环境变量字典
        use_sudo: 是否使用sudo执行
        interpreter: 脚本执行解释器

    返回：
        Dict[str, Optional[str]]: 包含执行结果的字典
    """
    thread_start_time = datetime.now()              # 线程开始时间
    result = {
        "ip": runner.get("ip"),                     # 目标节点IP
        "connect_bool": None,                       # 连接状态：是否成功
        "connect_str": None,                        # 连接结果内容
        "exit_bool": None,                          # 执行状态：是否成功
        "exit_status": None,                        # 退出状态码
        "result_category": None,                    # 结果分类

        "command": command,                         # 执行命令
        "stdout": None,                             # 标准输出 含 标准错误输出

        "thread_start_time": thread_start_time,     # 线程开始时间 
        "thread_end_time": None,                    # 线程结束时间
        "shell_start_time": None,                   # shell开始时间
        "shell_end_time": None,                     # shell结束时间
        "thread_cost_time": 0.0,                    # 执行耗时
        "shell_cost_time": None,                    # shell执行耗时
        
        "port": runner.get("port"),                 # 目标节点端口
        "user": runner.get("user"),                 # 目标节点用户名 
        "password": runner.get("password"),         # 目标节点密码
        
        "full_command": full_command,               # 执行命令，包含sudo和转义引号
        "env": env,                                 # 环境变量
        "use_sudo": use_sudo,                       # 是否使用sudo执行
        "connect_timeout": connect_timeout,         # 连接超时时间
        "exec_timeout": exec_timeout,               # 执行超时时间
        
    }
    if asyncssh_utils.asyncssh_interrupted:
        result["result_category"] = "收到中断信号"
        result_queue.put(result)
        logger.warning(f"ip: {runner.get('ip')}，收到中断信号")
        return result
    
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
            logger.info(f"ip: {runner.get('ip')}，SSH连接成功，主机：{runner['ip']}，端口：{runner['port']}，用户名：{runner['user']}")

            if asyncssh_utils.asyncssh_interrupted:
                result["result_category"] = "收到中断信号"
                result_queue.put(result)
                logger.warning(f"ip: {runner.get('ip')}，收到中断信号")
                return result
            
            try:
                # 如果脚本执行解释器是python
                if interpreter and interpreter == "python":
                    # 检查python环境
                    py_check = await conn.run("command -v python3", check=False)
                    logger.info(f"ip: {runner.get('ip')}，python3 检查结果，退出状态码：{py_check.exit_status}，标准输出：{py_check.stdout.strip() if py_check.stdout else '无标准输出'}")
                    if py_check.exit_status != 0:
                        result["result_category"] = "未找到可用Python3"
                        raise Exception("未找到可用Python3")

                # ":" 是 shell 的空操作命令 过滤连接后输出的异常信息
                await conn.run(":", check=False, timeout=1)

                # 获取shell开始时间
                date_command = "date +%s%N"
                # 异步等待指向性，获取目标开始时间
                date_result = await conn.run(date_command, timeout=3, check=False, stdout=asyncssh.PIPE, stderr=asyncssh.PIPE)
                logger.info(f"ip: {runner.get('ip')}，date命令执行结果，退出状态码：{date_result.exit_status}，标准输出：{date_result.stdout.strip() if date_result.stdout else '无标准输出'}")
                # 在值（已处理\n）不为空的情况下，而且标准输出不为空的情况下（如果是 None 使用.stdout会直接报错），才记录目标开始时间
                shell_start_time_str_ns = date_result.stdout.strip() if date_result and date_result.stdout else "命令开始时间获取失败，请检查date命令返回结果"
                # 开始计算纳秒级的目标执行时间，转化成'%Y-%m-%d_%H:%M:%S'
                result["shell_start_time"] = datetime.fromtimestamp(int(shell_start_time_str_ns) / 1_000_000_000).strftime('%Y-%m-%d_%H:%M:%S.%f')[:-3]
                logger.info(f"ip: {runner.get('ip')}，date命令获取到的shell开始时间（纳秒级）：{shell_start_time_str_ns}，转换为时间：{result['shell_start_time']}")

                # 执行命令
                command_result = await conn.run(full_command, timeout=exec_timeout, check=False, stdout=asyncssh.PIPE, stderr=asyncssh.STDOUT)
                logger.info(f"ip: {runner.get('ip')}，命令执行结果，退出状态码：{command_result.exit_status}，标准输出：{command_result.stdout.strip() if command_result.stdout else '无标准输出'}")

                # 获取shell结束时间
                date_result = await conn.run(date_command, timeout=3, check=False, stdout=asyncssh.PIPE, stderr=asyncssh.PIPE)
                logger.info(f"ip: {runner.get('ip')}，date命令执行结果，退出状态码：{date_result.exit_status}，标准输出：{date_result.stdout.strip() if date_result.stdout else '无标准输出'}")
                shell_end_time_str_ns = date_result.stdout.strip() if date_result and date_result.stdout else "命令结束时间获取失败，请检查date命令返回结果"  
                # 开始计算纳秒级的目标执行时间，转化成'%Y-%m-%d_%H:%M:%S'
                result["shell_end_time"] = datetime.fromtimestamp(int(shell_end_time_str_ns) / 1_000_000_000).strftime('%Y-%m-%d_%H:%M:%S.%f')[:-3]
                logger.info(f"ip: {runner.get('ip')}，date命令获取到的shell结束时间（纳秒级）：{shell_end_time_str_ns}，转换为时间：{result['shell_end_time']}")

                # 开始计算纳秒级的目标执行时间
                shell_cost_time_ns = int(shell_end_time_str_ns) - int(shell_start_time_str_ns)
                # 转换为秒级
                shell_cost_time = shell_cost_time_ns / 1_000_000_000
                # 记录目标执行时间 单位：秒 保留小数点后3位，并转为字符串
                result["shell_cost_time"] = f"{round(shell_cost_time, 3)}"
                logger.info(f"ip: {runner.get('ip')}，shell执行耗时（秒）：{result['shell_cost_time']}")

                # 记录执行结果
                result["stdout"] = command_result.stdout.strip() if command_result.stdout else ""
                result["exit_status"] = command_result.exit_status
                result["exit_bool"] = command_result.exit_status == 0
                
                # 执行结果分类
                if result["exit_status"] == 0:
                    result["result_category"] = "执行成功"
                else:
                    result["result_category"] = f'返回值：{result["exit_status"]}'
                logger.info(f"ip: {runner.get('ip')}，运行结果分类，结果为：{result['result_category']}")

            except Exception as e:
                # 协程处理执行中的异常的错误分类
                result["exit_status"] = -999
                result["result_category"] = str(e)
                logger.error(f"ip: {runner.get('ip')}，命令执行过程中发生异常，退出状态赋值-999，执行结果分类赋值为str(e)值：{str(e)}")
    
    except KeyboardInterrupt:
        result["connect_bool"] = False if not result["connect_bool"] else result["connect_bool"]
        result["connect_str"] = "收到中断信号" if not result["connect_str"] else result["connect_str"]
        result["exit_bool"] = False
        result["result_category"] = "收到中断信号" if not result["result_category"] else result["result_category"]
        logger.warning(f"ip: {runner.get('ip')}，收到中断信号")
        raise KeyboardInterrupt

    except Exception as e:
        # 协程处理连接中的异常的错误分类
        result["connect_bool"] = False if not result["connect_bool"] else result["connect_bool"]
        result["connect_str"] = str(e) if not result["connect_str"] else result["connect_str"]
        result["exit_bool"] = False
        result["result_category"] = utils.error_classify(str(e)) if not result["result_category"] else result["result_category"]
        logger.error(f"ip: {runner.get('ip')}，连接过程中发生异常，连接状态赋值False，执行结果分类赋值为utils.error_classify(str(e))值：{utils.error_classify(str(e))}，连接结果赋值为str(e)值：{str(e)}")

    finally:
        # 记录执行结束时间和耗时
        thread_end_time = datetime.now()
        logger.info(f"ip: {runner.get('ip')}，线程执行结束时间：{thread_end_time}")
        result["thread_end_time"] = thread_end_time
        result["thread_cost_time"] = f"{round((thread_end_time - thread_start_time).total_seconds(), 3)}"
        logger.info(f"ip: {runner.get('ip')}，线程执行耗时（秒）：{result['thread_cost_time']}")
        # 结果放入消费者队列
        result_queue.put(result)
        logger.info(f"ip: {runner.get('ip')}，线程执行结束，已将结果放入消费者队列")
        return result
    

async def create_asyncio_task(
    runners: List[Dict[str, str]], 
    env: Dict[str, str], 
    use_sudo: bool,
    command: str, 
    full_command: str,
    connect_timeout: int, 
    exec_timeout: int, 
    max_concurrency: int,
    interpreter:Optional[str]
    ) -> List[Dict[str, Optional[str]]]:
    """
    功能：
        创建异步任务，用于并发执行远程命令

    参数：
        runners: 目标节点信息列表
        env: 环境变量
        use_sudo: 是否使用sudo
        command: 要执行的命令
        full_command: 完整的命令字符串
        connect_timeout: 连接超时时间
        exec_timeout: 执行超时时间
        max_concurrency: 最大并发数
        interpreter: 脚本执行解释器

    返回：
        List[Dict[str, Optional[str]]]: 所有节点的执行结果列表
    """

    # 使用信号量控制并发
    semaphore = asyncio.Semaphore(max_concurrency)

    
    async def _run_with_semaphore(runner):
        # 尝试获取信号量：成功获取（计数器>0）：立即执行execute_remote_command失败获取（计数器=0）：挂起当前协程，进入等待队列
        async with semaphore:
            # 执行远程命令
            return await asyncssh_connect_execute_output(
                runner, command, full_command, connect_timeout, exec_timeout, interpreter, env, use_sudo
            )
    
    # 循环字典列表，创建所有任务，创建len(runners)个task任务（创建一组协程对象）， run_with_semaphore(runner)调用返回一个协程对象
    tasks = [_run_with_semaphore(runner) for runner in runners]
    logger.info(f"asyncio：创建了 {len(tasks)} 个任务")
    
    # 并发执行所有tasks任务，未激活状态的任务会被激活，激活后会进入事件循环，等待信号量释放，释放后会再次进入事件循环，直到所有任务都执行完毕
    results = await asyncio.gather(*tasks, return_exceptions=True)
    logger.info(f"asyncio：并发执行了 {len(results)} 个任务")
    
    # 结果数据字典列表
    final_results = []

    # 处理结果 放入enumerate(results)是 Python 中用于 ​​同时获取迭代元素的索引和值​​ 的高效工具
    logger.info(f"处理结果，结果数量：{len(results)}")
    for i, result in enumerate(results):
        final_results.append(result)

    return final_results

def output_processor(log_dir: str):
    """
    功能：
        输出处理器 - 消费者函数，从队列中取出结果并输出
    
    参数：
        log_dir: 输出文件路径
    """

    # 配置日志文件路径
    log_file = posix_join(log_dir, config.DEFAULT_FILE_OUTPUT)
    
    # 打开输出文件
    with open(log_file, 'w', encoding='utf-8') as f:
        while True:
            logger.info(f"日志消息队列大小: {result_queue.qsize()}")
            try:
                # 从队列中获取结果
                result = result_queue.get(timeout=3)
                # 如果收到结束信号，退出循环
                if result == "DONE":
                    break
                
                # 格式化输出
                output_text = output.format_terminal_output(result)
                
                # 输出到终端
                print(output_text)
                
                # 输出到文件
                f.write(output_text + "\n" + "═" * 48 + "\n")
                f.flush()  # 确保立即写入文件
                
            except queue.Empty:
                # 队列为空，继续等待
                continue
    


async def asyncssh_executor_manager(args, runners: List[Dict[str, str]], log_dir: str) -> List[Dict[str, Optional[str]]]: 
    """
    功能：
        异步执行ssh命令

    参数：
        args: 命令行参数对象
        runners: 目标节点信息列表
        log_dir: 日志目录

    返回：
        final_results: 所有节点的执行结果列表
    """

    use_sudo = True if args.m == "sudo" else False

    # 仅用于后面字典赋值使用，不参与其他逻辑
    command = args.c if args.c else args.s

    # 确定要执行的命令
    full_command, interpreter = asyncssh_utils.add_env_sudo_to_commands(args)
    logger.info(f"full_command: {full_command}")
    logger.info(f"interpreter: {interpreter}")
                    
    # 1. 启动输出线程（非守护线程）
    output_thread = threading.Thread(target=output_processor, args=(log_dir,))
    logger.info(f"输出线程初始化output_processor，日志文件路径：{log_dir}")

    # output_thread.daemon = True
    output_thread.start()
    logger.info(f"输出线程启动成功")
    
    try:
        # 2. 创执行远程命令
        logger.info(f"远程命令建并执行开始，共建并执行 {len(runners)} 个节点")
        final_results = await create_asyncio_task(
            runners=runners,
            command=command,
            full_command=full_command,
            env=args.e,
            use_sudo=use_sudo,
            connect_timeout=args.conntime,
            exec_timeout=args.t,
            max_concurrency=args.n,
            interpreter=interpreter,
        )
        logger.info(f"远程命令执行完成，共执行 {len(final_results)} 个节点")

    except KeyboardInterrupt:
        pass

    except Exception as e:
        logger.error(f"执行过程中出现异常，异常信息：{str(e)}")
        print(f"{config.COLOR_RED}[WARNING]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:asyncssh_executor_manager]{config.COLOR_RESET} 警告：执行过程中出现异常！异常信息：{str(e)}")
        raise

    finally:
        # 3. 发送结束信号
        result_queue.put("DONE")
        logger.info(f"发送结束信号到队列，已完成")
        
        # 4. 等待消费者线程完成（超时保护）（最多等待10秒）
        output_thread.join(timeout=10)  
        if output_thread.is_alive():
            logger.warning(f"输出线程未在超时时间内完成，已超时10秒")
            print(f"{config.COLOR_RED}[WARNING]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:asyncssh_executor_manager]{config.COLOR_RESET} 警告：消费者线程未在超时时间内完成，已超时10秒！")

        if asyncssh_utils.asyncssh_interrupted:
            logger.info(f"中断信号已收到，已清理所有资源")
            print(f"{config.COLOR_RED}中断信号已收到，已清理所有资源{config.COLOR_RESET}")

        return final_results

def execute_asyncssh(args, nodesinfos, log_dir):
    # 将asyncio模块加载到确认执行后，优化main文件启动速度

    # 注册全局中断信号处理器
    signal.signal(signal.SIGINT, asyncssh_utils.handle_interrupt)
    signal.signal(signal.SIGTERM, asyncssh_utils.handle_interrupt)
    
    logger.info(f"开始执行asyncssh，参数：{args}")
    final_results = asyncio.run(asyncssh_executor_manager(args, nodesinfos, log_dir))
    return final_results
