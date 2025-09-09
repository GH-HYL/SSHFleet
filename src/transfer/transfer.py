# -*- coding: utf-8 -*-
# SSHexec 传输文件

# 系统或第三方模块
import os
import signal
from loguru import logger
from collections import Counter
from posixpath import join as posix_join
from datetime import datetime
from typing import List, Dict, Any
from fabric import Connection, Config
from rich.live import Live
from rich.console import Console
from rich.table import Table
from rich.progress import Progress, BarColumn, TextColumn, TimeRemainingColumn, TimeElapsedColumn, TransferSpeedColumn, DownloadColumn, TaskID

# 自定义模块
import src.transfer.transfer_utils as transfer_utils
import src.transfer.transfer_check as transfer_check
import src.utils as utils

# 全局console对象，进度条
console=Console()

def create_ssh_connection(node_info: Dict[str, Any], args: Any) -> Connection:
    """
    创建SSH连接对象
    Args:
        node_info: 节点信息字典，包含ip/port/user/password等
        args: 命令行参数对象
    Returns:
        fabric.Connection对象
    """
    # connect_ssh_config = Config(overrides={'sudo': {}})  # 不提供密码参数

    # 使用目标节点的密码进行sudo交互密码验证，虽然不是最优解，但在目标节点密码已知的情况下，是一个简单的解决方案
    # 注意：如果目标节点密码为空，或者目标节点密码与当前用户密码不同，那么使用该方法可能失败（sudo不需要密码验证，可无视）
    # 重要这行是为了在sudo不需要密码的情况下，也能使用conn.sudo来执行命令，可以使代码清晰，且兼顾上面的情况
    connect_ssh_config = Config(overrides={'sudo': {'password': node_info.get("password")}})

    if args.k:
        # 秘钥连接
        conn = Connection(
            host=node_info["ip"],
            port=node_info["port"],
            user=node_info["user"],
            connect_timeout=getattr(args, 'conntime', 10),  # 默认连接超时10秒
            connect_kwargs={
                "key_filename": args.k,  # 最常用：直接指定密钥文件路径
                "look_for_keys": True,   # 备用：自动查找本地密钥
                "timeout": 10,  # 默认执行超时10秒
            },
            config=connect_ssh_config,
        )

    else:
        # 密码连接
        conn = Connection(
            host=node_info["ip"],
            port=node_info["port"],
            user=node_info["user"],
            connect_timeout=getattr(args, 'conntime', 10),  # 默认连接超时10秒
            connect_kwargs={
                "password": node_info["password"],
            },
            config=connect_ssh_config,
        )

    return conn


def sftp_upload(conn: Connection, node_info: Dict[str, Any], local_path: str, remote_path: str, transfer_progress: Progress, task_id: TaskID, info_progress: Progress, info_task: TaskID, use_sudo: bool = False) -> None:
    """
    功能：
        使用SFTP上传文件的核心函数

    参数：
        conn: 已建立的SSH连接
        node_info: 节点信息字典，包含ip/port/user/password等
        local_path: 本地路径
        remote_path: 远程路径(必须是绝对路径的目录)
        transfer_progress: 进度条对象
        task_id: 进度条任务ID
        info_progress: 进度条对象
        info_task: 进度条任务ID
        use_sudo: 是否使用sudo

    返回：
        None
    """
    # 初始化变量
    duplicate_items = []
    # 获取node_info['user'] 的家目录 的绝对地址
    try:
        home_dir = conn.run(f"echo ~{node_info['user']}", hide=True).stdout.strip()
        logger.info(f'获取家目录成功：{home_dir}')
    except Exception as e:
        logger.error(f'获取家目录失败：{e}')
        raise Exception(f"获取家目录失败")

    chmod_chown_dir = f'{home_dir}/.sshexec_packages'
    all_bytes_completed = 0
    LARGE_FILE_THRESHOLD = 100 * 1024 * 1024  # 100MB

    def progress_callback(bytes_sent, _):
        """回调函数：基于累计字节数更新进度"""
        nonlocal all_bytes_completed
        current_total = all_bytes_completed + bytes_sent
        transfer_progress.update(task_id, completed=current_total)

    try:
        info_progress.update(info_task, status='传输中')
        with conn.sftp() as sftp:
            logger.info(f'打开sftp成功')
            # 检查远程路径是否存在
            test_command = f"test -e '{remote_path}'"
            if use_sudo:
                test_result = conn.sudo(test_command, hide=True, warn=True)
            else:
                test_result = conn.run(test_command, hide=True, warn=True)
            if test_result.ok:
                logger.info(f'remote_path远程路径存在')
                try:
                    # 获取远程文件列表（递归）
                    if use_sudo:
                        ls_result = conn.sudo(f"find '{remote_path}' -type f -printf '%P\\n'", hide=True, warn=True)
                    else:
                        ls_result = conn.run(f"find '{remote_path}' -type f -printf '%P\\n'", hide=True, warn=True)
                    logger.info(f'获取remote_path远程路径下所有文件成功')
                    remote_files = set(ls_result.stdout.strip().split('\n')) if ls_result.ok else set()
                    logger.info(f'获取remote_path远程路径下所有文件成功，共{len(remote_files)}个文件')
                    logger.debug(f'文件名：{remote_files}')

                except Exception as e:
                    logger.error(f'获取remote_path远程路径下所有文件失败：{e}')
                    raise Exception(f"获取远程文件名失败")

                # 获取本地文件列表（递归）
                local_files = set()
                if os.path.isfile(local_path):
                    local_files.add(os.path.basename(local_path))
                else:
                    for root, _, files in os.walk(local_path):
                        for file in files:
                            # 计算相对于local_path的相对路径
                            rel_path = os.path.relpath(os.path.join(root, file), local_path)
                            local_files.add(rel_path)
                            
                duplicate_items = []
                duplicate_items = local_files & remote_files
                
                if duplicate_items:
                    logger.info(f'发现 {len(duplicate_items)} 个重名文件')
                    logger.debug(f'重名文件：{duplicate_items}')
                    raise Exception("存在重名")
                else:
                    logger.info(f'无重名文件，可安全上传')
            else:
                logger.info(f'remote_path远程路径不存在，可安全上传')

            # 创建临时目录（确保父目录存在）
            # 拼接临时目录绝对路径
            tmp_dir = f"{home_dir}/.sshexec_packages/upload_tmp/{os.urandom(4).hex()}"
            
            if transfer_utils.create_dir(conn, tmp_dir, use_sudo=False):
                logger.info(f'创建临时目录成功：{tmp_dir}')
            else:
                logger.error(f'创建临时目录失败：{tmp_dir}')
                raise Exception(f"创建临时目录失败")

            # 文件/目录上传到临时目录
            if os.path.isfile(local_path):
                logger.info(f'上传内容为单个文件：{local_path}')
                remote_file = f"{tmp_dir}/{os.path.basename(local_path)}"
                # 文件传输（保持你原来的逻辑）
                if os.path.getsize(local_path) > LARGE_FILE_THRESHOLD:
                    logger.info(f'上传文件为大文件，超过设定的值：{LARGE_FILE_THRESHOLD}，采用流式传输')
                    with open(local_path, 'rb') as f:
                        sftp.putfo(f, remote_file, callback=progress_callback)
                else:
                    sftp.put(local_path, remote_file, callback=progress_callback)
                logger.info(f'上传文件成功 {remote_file}')
                all_bytes_completed += os.path.getsize(local_path)
            else:
                logger.info(f'上传内容为目录：{local_path}')
                # 预创建所有需要的目录结构（提高效率）
                dirs_to_create = set()
                for root, dirs, files in os.walk(local_path):
                    dirs[:] = [d for d in dirs if not os.path.islink(posix_join(root, d))]
                    for dir_name in dirs:
                        local_dir = posix_join(root, dir_name).replace('\\', '/')
                        relative_path = os.path.relpath(local_dir, local_path).replace('\\', '/')
                        remote_dir = posix_join(tmp_dir, relative_path).replace('\\', '/')
                        dirs_to_create.add(remote_dir)
                        logger.debug(f'需要创建的目录：{remote_dir}')
                
                # 批量创建可能存在递归目录
                if dirs_to_create:
                    for remote_dir in sorted(dirs_to_create):
                        transfer_utils.create_dir(conn, remote_dir, use_sudo=False)
                        logger.info(f'创建目录成功：{remote_dir}')

                # 上传前，统一修改临时目录的权限和所有者
                transfer_utils.chmod_chown_remote_files(conn, chmod_chown_dir, node_info["user"])

                # 上传文件
                for root, _, files in os.walk(local_path):
                    files = [f for f in files if not os.path.islink(posix_join(root, f))]
                    for file in files:
                        local_file = posix_join(root, file)
                        remote_file = posix_join(tmp_dir, os.path.relpath(local_file, local_path).replace('\\', '/'))
                        
                        # 大文件流式传输
                        if os.path.getsize(local_file) > LARGE_FILE_THRESHOLD:
                            logger.info(f'上传文件为大文件，超过设定的值：{LARGE_FILE_THRESHOLD}，采用流式传输')
                            with open(local_file, 'rb') as f:
                                sftp.putfo(f, remote_file, callback=progress_callback)
                        else:
                            sftp.put(local_file, remote_file, callback=progress_callback)
                        logger.info(f'上传文件成功 {remote_file}')
                        all_bytes_completed += os.path.getsize(local_file)
                
            # 上传完，再统一修改临时目录的权限和所有者
            transfer_utils.chmod_chown_remote_files(conn, chmod_chown_dir, node_info["user"])


        # 确保 remote_path 存在
        transfer_utils.create_dir(conn, remote_path, use_sudo)

        # 移动文件到最终位置
        try:
            # 使用 find + mv 避免参数过长
            mv_cmd = f"find {tmp_dir} -mindepth 1 -maxdepth 1 -exec \\mv -n {{}} {remote_path}/ \\;"
            if use_sudo:
                conn.sudo(mv_cmd, hide=True, warn=True)
            else:
                conn.run(mv_cmd, hide=True, warn=True)
            logger.info(f'移动文件成功')
        except Exception as e:
            logger.error(f'移动文件失败：{e}')
            raise Exception(f"移动文件失败: {e}")


    finally:
        # 清理临时目录
        try:
            clear_dir = f"{home_dir}/.sshexec_packages"
            cleanup_cmd = f"rm -rf {clear_dir}"
            if use_sudo:
                conn.sudo(cleanup_cmd, hide=True, warn=True)
            else:
                conn.run(cleanup_cmd, hide=True, warn=True)
            logger.info(f'删除临时目录成功 {clear_dir}')
        except Exception as e:
            logger.error(f'删除临时目录失败 {clear_dir}：{e}')


def sftp_download(
    conn: Connection,
    node_info: Dict[str, Any],
    remote_path: str,
    local_path: str,
    transfer_progress: Progress,
    task_id: TaskID,
    use_sudo: bool = False
) -> None:
    """
    使用SFTP下载文件的核心函数
    Args:
        conn: 已建立的SSH连接
        node_info: 节点信息字典
        remote_path: 远程路径
        local_path: 本地存储路径
        transfer_progress: 进度条对象
        task_id: 进度条任务ID
        use_sudo: 是否使用sudo
    """
    # 初始化变量
    base_name = os.path.basename(remote_path.rstrip('/'))
    renamed_local_path = f"{base_name}_{conn.host}"
    final_local_path = posix_join(local_path, renamed_local_path)
    
    try:
        with conn.sftp() as sftp:
            logger.info(f'打开sftp成功')
            
            # 检查远程路径是否存在
            test_command = f"test -e '{remote_path}'"
            if use_sudo:
                test_result = conn.sudo(test_command, hide=True, warn=True)
            else:
                test_result = conn.run(test_command, hide=True, warn=True)
                
            if not test_result.ok:
                logger.error(f'远程路径不存在：{remote_path}')
                raise Exception(f"远程路径不存在")
                
            logger.info(f'远程路径存在：{remote_path}')
            
            # 创建本地目录（如果不存在）
            os.makedirs(local_path, exist_ok=True)
            logger.info(f'创建本地目录成功：{local_path}')

            # def process_item(remote_item: str, local_item: str) -> None:
            #     """递归处理远程项目(文件/目录)"""
            #     nonlocal interrupted
            #     if interrupted:
            #         raise Exception("传输被中断")
                    
            #     attrs = sftp.stat(remote_item)
                
            #     # 处理符号链接
            #     if attrs.st_mode & 0o170000 == 0o120000:
            #         link_target = sftp.readlink(remote_item)
            #         if not link_target.startswith(('..', '/')):
            #             os.symlink(link_target, local_item)
            #         transfer_progress.update(task_id, advance=1)
            #         logger.debug(f'处理符号链接成功：{remote_item} -> {local_item}')
            #         return
                
            #     # 处理目录
            #     if attrs.st_mode & 0o40000:
            #         os.makedirs(local_item, exist_ok=True)
            #         logger.debug(f'创建本地目录：{local_item}')
            #         for item in sftp.listdir(remote_item):
            #             process_item(
            #                 posix_join(remote_item, item),
            #                 posix_join(local_item, item)
            #             )
                
            #     # 处理文件
            #     else:
            #         with sftp.file(remote_item, 'rb') as remote_f:
            #             with open(local_item, 'wb') as local_f:
            #                 while True:
            #                     if interrupted:
            #                         raise Exception("传输被中断")
            #                     data = remote_f.read(32768)
            #                     if not data:
            #                         break
            #                     local_f.write(data)
            #                     transfer_progress.update(task_id, advance=len(data))
            #         logger.info(f'下载文件成功：{remote_item} -> {local_item}')
            
            # process_item(remote_path, final_local_path)
            # logger.info(f'下载完成：{remote_path} -> {final_local_path}')

    except Exception as e:
        logger.error(f'下载过程中出现异常：{e}')
        raise Exception(f"下载失败: {e}")


def upload_file_or_dir(node_info: Dict[str, Any], args: Any, transfer_progress: Progress, task_id: TaskID, info_progress: Progress, info_task: TaskID, use_sudo: bool = False, total_size: int = 0) -> Dict[str, Any]:
    """
    功能：
        上传文件或目录到远程节点

    参数：
        node_info: 节点信息字典
        args: 命令行参数
        transfer_progress: 进度条对象
        task_id: 进度条任务ID
        info_progress: 进度条对象
        info_task: 进度条任务ID
        use_sudo: 是否使用sudo
        total_size: 本地文件总大小(字节)

    返回：
        包含传输结果的字典
    """

    # 结果字典初始化
    result = transfer_utils.initialize_result_dict(node_info, args, upload=True)

    result["thread_start_time"] = datetime.now()
    
    try:
        # 创建连接对象
        try:
            conn = create_ssh_connection(node_info, args)
            logger.debug(f"创建连接对象成功")
        except Exception as e:
            logger.error(f"创建连接对象失败，异常信息：{e}")
            utils.print_error_informantion_and_exit('create_ssh_connection',f'创建连接对象失败：{e}')
        
        # 建立连接
        try:
            conn.open()
            result["connect_bool"] = True
            logger.info(f"建立连接成功")
        except Exception as e:
            logger.error(f"建立连接失败，异常信息：{e}")
            result["connect_bool"] = False
            result["exit_bool"] = False
            result["result_category"] = utils.error_classify(str(e))
            return result

        info_progress.update(info_task, status='检查中')
        # 检查远程操作系统
        try:
            transfer_check.check_unix_os(conn)
            logger.debug(f"检查远程操作系统成功")
        except Exception as e:
            logger.error(f"检查远程操作系统失败，非Unix系统，检查/bin和/usr目录是否存在，异常信息：{e}")
            result["exit_bool"] = False
            result["result_category"] = "非Unix系统"
            return result
        
        # 预检查执行
        try:
            transfer_check.perform_pre_checks(conn, args.p, total_size, use_sudo, result)
            logger.info(f"预检查执行成功")
        except Exception as e:
            result["exit_bool"] = False
            result["result_category"] = str(e)
            return result
        
        try:
            sftp_upload(conn, node_info, args.u, args.p, transfer_progress, task_id, info_progress, info_task, use_sudo)
            logger.info(f"单个节点的上传文件或目录任务成功完成")
        except Exception as e:
            logger.error(f"上传文件或目录失败，异常信息：{e}")
            result["exit_bool"] = False
            result["result_category"] = str(e)
            return result
        
        # 传输后空间检查
        result["disk_free2"] = transfer_check.check_disk_space(conn, args.p, total_size, use_sudo)
        logger.info(f"上传后可用磁盘空间: {result['disk_free2']} KB")
        result["exit_bool"] = True
        result["result_category"] = "传输成功"
        
    finally:
        cleanup_resources(conn)
        result["thread_end_time"] = datetime.now()
        result["thread_cost_time"] = round((result["thread_end_time"] - result["thread_start_time"]).total_seconds(), 3)

        return result

def download_file_or_dir(node_info: Dict[str, Any], args: Any, transfer_progress: Progress, task_id: TaskID, use_sudo: bool = False) -> Dict[str, Any]:
    """
    从远程节点下载文件或目录
    Args:
        node_info: 节点信息字典
        args: 命令行参数
        transfer_progress: 进度条对象
        task_id: 进度条任务ID
        use_sudo: 是否使用sudo
    Returns:
        包含传输结果的字典
    """
    # 结果字典初始化
    result = transfer_utils.initialize_result_dict(node_info, args, download=True)
    result["thread_start_time"] = datetime.now()
    
    try:
        # 创建连接对象
        try:
            conn = create_ssh_connection(node_info, args)
            logger.debug(f"创建连接对象成功")
        except Exception as e:
            logger.error(f"创建连接对象失败，异常信息：{e}")
            utils.print_error_informantion_and_exit('create_ssh_connection',f'创建连接对象失败：{e}')
        
        # 建立连接
        try:
            conn.open()
            result["connect_bool"] = True
            logger.info(f"建立连接成功")
        except Exception as e:
            logger.error(f"建立连接失败，异常信息：{e}")
            result["connect_bool"] = False
            result["exit_bool"] = False
            result["result_category"] = utils.error_classify(str(e))
            return result

        # 检查远程操作系统
        try:
            transfer_check.check_unix_os(conn)
            logger.debug(f"检查远程操作系统成功")
        except Exception as e:
            logger.error(f"检查远程操作系统失败，非Unix系统，检查/bin和/usr目录是否存在，异常信息：{e}")
            result["exit_bool"] = False
            result["result_category"] = "非Unix系统"
            return result
        
        # 检查下载路径是否存在
        try:
            transfer_check.check_path_exists(conn, args.d, use_sudo)
            logger.info(f"下载路径存在")
        except Exception as e:
            logger.error(f"下载路径不存在，异常信息：{e}")
            result["exit_bool"] = False
            result["result_category"] = "下载路径不存在"
            return result

        # 估算远程文件大小
        try:
            size_cmd = f"sudo du -sb {args.d} | cut -f1" if use_sudo else f"du -sb {args.d} | cut -f1"
            size_result = conn.run(size_cmd, hide=True)
            total_size = int(size_result.stdout.strip())
            logger.info(f'估算远程文件大小成功：{total_size}字节')
        except Exception as e:
            logger.error(f'估算远程文件大小失败，异常信息：{e}')
            result["exit_bool"] = False
            result["result_category"] = "估算文件大小失败"
            return result
        
        # 更新进度条
        transfer_progress.update(task_id, description=f"下载 {node_info['ip']}", total=total_size, ip=node_info["ip"])
        
        # 执行下载
        try:
            sftp_download(conn, node_info, args.d, args.p, transfer_progress, task_id, use_sudo)
            logger.info(f"单个节点的下载文件或目录任务成功完成")
            result["exit_bool"] = True
            result["result_category"] = "传输成功"
            
        except Exception as e:
            logger.error(f"下载文件或目录失败，异常信息：{e}")
            result["exit_bool"] = False
            result["result_category"] = str(e)
            return result
        
    finally:
        cleanup_resources(conn)
        result["thread_end_time"] = datetime.now()
        result["thread_cost_time"] = round((result["thread_end_time"] - result["thread_start_time"]).total_seconds(), 3)
        return result




def cleanup_resources(conn: Connection) -> None:
    """清理资源并计算耗时"""
    if conn:
        try:
            # 确保 sftp 是属性而不是方法
            if hasattr(conn, 'sftp') and conn.sftp is not None and not callable(conn.sftp):
                conn.sftp.close()
            if hasattr(conn, 'is_connected') and conn.is_connected:
                conn.close()
            logger.info(f'关闭ssh连接成功')
        except Exception as e:
            logger.error(f'关闭ssh连接失败：\n{e}')



def execute_transfer(args: Any, nodesinfos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    主执行函数
    Args:
        nodesinfos: 节点信息列表
        args: 命令行参数
    Returns:
        传输结果列表
    """

    # 注册全局中断信号处理器
    signal.signal(signal.SIGINT, transfer_utils.handle_interrupt)
    signal.signal(signal.SIGTERM, transfer_utils.handle_interrupt)

    logger.info(f"开始执行transfer，参数：{args}")

    # 初始化参数
    use_sudo = True if args.m == "sudo" else False
    total_size = transfer_utils.calculate_local_size(args.u) if hasattr(args, 'u') else 0
    
    # 创建进度条progress
    info_progress = Progress(
        TextColumn("       "),
        TextColumn("{task.fields[ip]}", justify="right"),
        TextColumn("{task.fields[status]}", justify="right"),
        TextColumn("  {task.fields[statistics]}", justify="right"),
    )
    transfer_progress = Progress(
        TextColumn("       "),
        BarColumn(bar_width=40, complete_style="green", finished_style="blue"),
        "[progress.percentage]{task.percentage:>3.0f}%",
        DownloadColumn(),  # 自动处理文件大小单位转换
        TimeRemainingColumn(),
        TransferSpeedColumn(),
    )
    
    node_progress = Progress(
        TextColumn("       "),
        BarColumn(bar_width=40, complete_style="green", finished_style="blue"),
        "[progress.percentage]{task.percentage:>3.0f}%",
        "[green]{task.completed}/{task.total}",
        TimeElapsedColumn(),
    )

    # 创建表格布局
    progress_table = Table.grid()
    progress_table.add_row(info_progress)
    progress_table.add_row(transfer_progress)
    progress_table.add_row(node_progress)

    # 添加任务
    info_task = info_progress.add_task("", ip="", status="", statistics="")
    transfer_task = transfer_progress.add_task("", total=0)
    node_task = node_progress.add_task("", total=len(nodesinfos))
    
    results = []
    
    try:
        # 使用 Rich 库的语法，用于创建一个实时更新的控制台界面
        with Live(progress_table, console=console, refresh_per_second=10):
            logger.info(f"开始执行进度条progress任务")
            for i, node_info in enumerate(nodesinfos):
                logger.info(f"开始处理节点：{node_info['ip']}，i值为：{i}")
                # 成功/失败统计
                exit_counts = Counter(d.get('exit_bool') for d in results)
                success_counts = exit_counts.get(True, 0)
                fail_counts = exit_counts.get(False, 0)    
                statistics_str = f'[bright_yellow]Success: [bright_black]{success_counts}[bright_yellow] Fail: [bright_black]{fail_counts}'

                # 更新进度条描述
                info_progress.update(info_task, ip=f'[bright_yellow]Current: [bright_black]{node_info["ip"]}', status='准备中', statistics=statistics_str)
                node_progress.update(node_task, completed=i, total=len(nodesinfos))
                logger.debug(f"完成初始更新进度条progress任务")
                    
                try:
                    # 执行传输
                    if hasattr(args, 'u') and args.u:
                        transfer_progress.update(transfer_task, completed=0, total=total_size)
                        logger.info(f"开始上传文件或目录")
                        result = upload_file_or_dir(node_info, args, transfer_progress, transfer_task, info_progress, info_task, use_sudo, total_size)
                    elif hasattr(args, 'd') and args.d:
                        logger.info(f"开始下载文件或目录")
                        result = download_file_or_dir(node_info, args, transfer_progress, transfer_task, use_sudo)
                    else:
                        logger.error(f"参数错误,请联系开发者检查args.u和.args.d值的有效性，当前值：{args.u},{args.d}")
                        utils.print_error_informantion_and_exit("execute_transfer", f"参数错误,请联系开发者检查args.u和.args.d值的有效性，当前值：{args.u},{args.d}")

                    results.append(result)
                    logger.info(f"完成上传或下载文件或目录，返回结果字典到字典列表")
                    
                    # 单节点完成传输后，更新进度条progress任务
                    node_progress.update(node_task, completed=i+1)
                    logger.info(f"单节点完成传输，更新进度条progress任务")
                    
                except Exception as e:
                    logger.error(f"单节点传输过程中出现异常，异常信息：{e}")
                    if 'result' not in locals():
                        logger.warning(f"单节点传输过程中出现异常，未来得及未初始化结果字典，初始化结果字典result")
                        result = transfer_utils.initialize_result_dict(node_info, args, upload=hasattr(args, 'u'), download=hasattr(args, 'd'))
                    
                    logger.error(f"单节点传输过程中出现异常，更新结果字典")
                    result.update({
                        "connect_bool": False if result["connect_bool"] is None else result["connect_bool"],
                        "exit_bool": False if result["exit_bool"] is None else result["exit_bool"],
                        "result_category": f"传输失败，执行过程中出现异常： {e}" if result["result_category"] is None else result["result_category"]
                    })
                    results.append(result)
                    logger.error(f"单节点传输过程中出现异常，更新结果字典列表完成")

                    continue

            # 所有节点传输完成后，更新进度条progress任务
            exit_counts = Counter(d.get('exit_bool') for d in results)
            success_counts = exit_counts.get(True, 0)
            fail_counts = exit_counts.get(False, 0)    
            statistics_str = f'[bright_yellow]Success: [bright_black]{success_counts}[bright_yellow] Fail: [bright_black]{fail_counts}'
            info_progress.update(info_task, ip=f'[bright_yellow]Current: [bright_black]{node_info["ip"]}', status='已完成', statistics=statistics_str)
            logger.info(f"所有节点传输完成，更新进度条progress任务")
            
    except KeyboardInterrupt:
        logger.error("检测到Ctrl+C中断信号，正在处理后续资源回收")
        print("\033[91m检测到Ctrl+C中断信号，正在处理后续资源回收\033[0m")
        if 'result' not in locals():
            logger.warning(f"检未初始化结果字典")
            result = transfer_utils.initialize_result_dict(node_info, args, upload=hasattr(args, 'u'), download=hasattr(args, 'd'))
        result.update({
            "connect_bool": False if result["connect_bool"] is None else result["connect_bool"],
            "exit_bool": False if result["exit_bool"] is None else result["exit_bool"],
            "result_category": "传输被用户Ctrl+C中断"
        })
        logger.error(f"检更新结果字典")
        results.append(result)
        logger.error(f"检更新结果字典列表完成")

        transfer_progress.remove_task(transfer_task)
        logger.error(f"检移除传输进度条任务")
        node_progress.remove_task(node_task)
        logger.error(f"检移除节点进度条任务")

    except Exception as e:
        if 'result' not in locals():
            logger.warning(f"实时更新的控制台界面后出现异常，未来得及未初始化结果字典，初始化结果字典result")
            result = transfer_utils.initialize_result_dict(node_info, args, upload=hasattr(args, 'u'), download=hasattr(args, 'd'))
        error_msg = f"{type(e).__name__}: {str(e)}"
        logger.error(f"实时更新的控制台界面后出现异常，异常信息：{error_msg}")
        result.update({
            "connect_bool": False if result["connect_bool"] is None else result["connect_bool"],
            "exit_bool": False if result["exit_bool"] is None else result["exit_bool"],
            "result_category": f"传输失败，异常信息未识别分类：{type(e).__name__}"
        })
        logger.error(f"实时更新的控制台界面后出现异常，更新结果字典")
        results.append(result)
        logger.error(f"实时更新的控制台界面后出现异常，更新结果字典列表完成")
    finally:
        logger.info(f"execute_transfer传输任务结束，返回结果字典列表")
        return results






