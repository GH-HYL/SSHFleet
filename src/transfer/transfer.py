import os
import errno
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

# 全局中断标志
interrupted = False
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

def process_local_symbolic_link(local_path: str, remote_path: str, sftp, progress: Progress, task_id: TaskID) -> bool:
    """
    处理本地符号链接文件
    Args:
        local_path: 本地符号链接路径
        remote_path: 远程目标路径
        sftp: SFTP客户端对象
        progress: 进度条对象
        task_id: 进度条任务ID
    Returns:
        bool: 是否是符号链接
    """
    if os.path.islink(local_path):
        link_target = os.readlink(local_path)
        sftp.symlink(link_target, remote_path)
        progress.update(task_id, advance=1)
        return True
    return False


def sftp_upload(conn: Connection, node_info: Dict[str, Any], local_path: str, remote_path: str, transfer_progress: Progress, task_id: TaskID, result: dict, use_sudo: bool = False) -> None:
    """
    使用SFTP上传文件的核心函数
    Args:
        conn: 已建立的SSH连接
        local_path: 本地路径
        remote_path: 远程路径(必须是绝对路径的目录)
        transfer_progress: 进度条对象
        task_id: 进度条任务ID
        result: 存储结果的字典
        use_sudo: 是否使用sudo
    """
    # 初始化变量
    duplicate_items = []

    # 获取node_info['user'] 的家目录 的绝对地址
    try:
        home_dir = conn.run(f"echo ~{node_info['user']}", hide=True).stdout.strip()
        result["transfer_str"] = f'获取家目录成功：{home_dir}'
    except Exception as e:
        result["transfer_str"] = f'获取家目录失败：{e}'
        raise Exception(f"获取家目录失败")

    # 拼接临时目录路径
    tmp_dir = f"{home_dir}/.sshexec_packages/upload_tmp/{os.urandom(4).hex()}"
    all_bytes_completed = 0
    LARGE_FILE_THRESHOLD = 100 * 1024 * 1024  # 100MB

    def progress_callback(bytes_sent, _):
        """回调函数：基于累计字节数更新进度"""
        nonlocal all_bytes_completed
        current_total = all_bytes_completed + bytes_sent
        transfer_progress.update(task_id, completed=current_total)

    try:
        with conn.sftp() as sftp:
            # ========== 核心修改：用 shell 命令检查路径是否存在 ==========
            # 检查远程路径是否存在（不依赖SFTP，直接使用 sudo/run）
            test_command = f"test -d '{remote_path}' && ls -a'{remote_path}'"
            if use_sudo:
                ls_result = conn.sudo(test_command, hide=True, warn=True)
            else:
                ls_result = conn.run(test_command, hide=True, warn=True)

            # 解析结果
            existing_items = set()
            if ls_result.ok: 
                existing_items = set(ls_result.stdout.strip().split())
                result["transfer_str"] += f'\n远程路径存在，共 {len(existing_items)-2} 个文件'
            else:  # 路径不存在或无权限（但sudo已处理权限问题）
                result["transfer_str"] += f'\n远程路径不存在，可安全上传'

            # ========== 重名检查逻辑 ==========
            duplicate_items = []
            if existing_items:
                if os.path.isfile(local_path):
                    if os.path.basename(local_path) in existing_items:
                        duplicate_items.append(os.path.basename(local_path))
                else:
                    for item in os.listdir(local_path):
                        if item in existing_items:
                            duplicate_items.append(item)

                if duplicate_items:
                    result["transfer_str"] += f'\n重名文件: {", ".join(duplicate_items)}'
                    raise Exception("存在重名文件")
                else:
                    result["transfer_str"] += f'\n无重名文件'

                if duplicate_items:
                    result["transfer_str"] += f'\n目标路径已存在同名文件: {", ".join(duplicate_items)}'
                    raise Exception("文件重名")
                else:
                    result["transfer_str"] += f'\n无重名文件，可安全上传'

            # --- 后续保持你的原始逻辑（临时目录+sudo移动）---
            # 创建临时目录
            mkdir_cmd = f"mkdir -p {tmp_dir}"
            try:
                conn.run(mkdir_cmd, hide=True)
                result["transfer_str"] += f'\n创建临时目录 {tmp_dir} 成功'
            except Exception as e:
                raise Exception(f"创建临时目录失败: {str(e)}")

            # 文件/目录上传到临时目录
            if os.path.isfile(local_path):
                remote_file = f"{tmp_dir}/{os.path.basename(local_path)}"
                # 大文件流式传输
                if os.path.getsize(local_path) > LARGE_FILE_THRESHOLD:
                    with open(local_path, 'rb') as f:
                        sftp.putfo(f, remote_file, callback=progress_callback)
                else:
                    sftp.put(local_path, remote_file, callback=progress_callback)
                all_bytes_completed += os.path.getsize(local_path)
            else:
                for root, dirs, files in os.walk(local_path):
                    dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
                    files = [f for f in files if not os.path.islink(os.path.join(root, f))]
                    for file in files:
                        local_file = os.path.join(root, file)
                        remote_file = posix_join(tmp_dir, os.path.relpath(local_file, local_path))
                        
                        # 自动创建目录
                        remote_dir = os.path.dirname(remote_file)
                        try:
                            conn.run(f"mkdir -p {remote_dir}", hide=True)
                            result["transfer_str"] += f'\n创建远程目录 {remote_dir} 成功'
                        except Exception as e:
                            raise Exception(f"创建远程目录失败: {str(e)}")
                        
                        # 大文件流式传输
                        if os.path.getsize(local_file) > LARGE_FILE_THRESHOLD:
                            with open(local_file, 'rb') as f:
                                sftp.putfo(f, remote_file, callback=progress_callback)
                        else:
                            sftp.put(local_file, remote_file, callback=progress_callback)
                        all_bytes_completed += os.path.getsize(local_file)
    

        # 移动文件到最终位置
        try:
            if use_sudo:
                conn.sudo(f"\\mv -n {tmp_dir}/* {remote_path}/", hide=True, warn=True)
            else:
                conn.run(f"\\mv -n {tmp_dir}/* {remote_path}/", hide=True, warn=True)
        except Exception as e:
            raise Exception(f"移动文件到最终位置失败: {str(e)}")

    finally:
        # 清理临时目录
        try:
            clear_dir = f"{home_dir}/.sshexec_packages"
            cleanup_cmd = f"rm -rf {clear_dir}"
            if use_sudo:
                conn.sudo(cleanup_cmd, hide=True, warn=True)
            else:
                conn.run(cleanup_cmd, hide=True, warn=True)
            result["transfer_str"] += "\n" + f'删除传输文件的临时目录{clear_dir}成功'
        except Exception as e:
            result["transfer_str"] += "\n" + f'删除传输文件的临时目录{clear_dir}失败: \n{str(e)}'


def sftp_download(
    conn: Connection,
    remote_path: str,
    local_path: str,
    transfer_progress: Progress,
    task_id: TaskID,
    size: int
) -> None:
    """
    使用SFTP下载文件的核心函数
    Args:
        conn: 已建立的SSH连接
        remote_path: 远程路径
        local_path: 本地存储路径
        transfer_progress: 进度条对象
        task_id: 进度条任务ID
        size: 总大小(用于进度条)
    """
    base_name = os.path.basename(remote_path.rstrip('/'))
    renamed_local_path = f"{base_name}_{conn.host}"
    final_local_path = os.path.join(local_path, renamed_local_path)
    
    with conn.sftp() as sftp:
        def process_item(remote_item: str, local_item: str) -> None:
            """递归处理远程项目(文件/目录)"""
            if interrupted:
                raise Exception("传输被中断")
                
            attrs = sftp.stat(remote_item)
            
            # 处理符号链接
            if attrs.st_mode & 0o170000 == 0o120000:
                link_target = sftp.readlink(remote_item)
                if not link_target.startswith(('..', '/')):
                    os.symlink(link_target, local_item)
                transfer_progress.update(task_id, advance=1)
                return
            
            # 处理目录
            if attrs.st_mode & 0o40000:
                os.makedirs(local_item, exist_ok=True)
                for item in sftp.listdir(remote_item):
                    process_item(
                        posix_join(remote_item, item),
                        os.path.join(local_item, item)
                    )
            
            # 处理文件
            else:
                with sftp.file(remote_item, 'rb') as remote_f:
                    with open(local_item, 'wb') as local_f:
                        while True:
                            if interrupted:
                                raise Exception("传输被中断")
                            data = remote_f.read(32768)
                            if not data:
                                break
                            local_f.write(data)
                            transfer_progress.update(task_id, advance=len(data))
        
        process_item(remote_path, final_local_path)


def upload_file_or_dir(node_info: Dict[str, Any], args: Any, transfer_progress: Progress, task_id: TaskID, use_sudo: bool = False, total_size: int = 0) -> Dict[str, Any]:
    """
    上传文件或目录到远程节点
    Args:
        node_info: 节点信息字典
        args: 命令行参数
        use_rsync: 是否使用rsync
        transfer_progress: 进度条对象
        task_id: 进度条任务ID
        use_sudo: 是否使用sudo
        total_size: 本地文件总大小(字节)
    Returns:
        包含传输结果的字典
    """

    # 结果字典初始化
    result = initialize_result_dict(node_info, args, upload=True)

    result["thread_start_time"] = datetime.now()
    
    try:
        # 创建连接对象
        try:
            conn = create_ssh_connection(node_info, args)
        except Exception as e:
            utils.print_error_informantion_and_exit('create_ssh_connection',f'创建连接对象失败：{e}')
        
        # 建立连接
        try:
            conn.open()
            result["connect_bool"] = True
            result["connect_str"] = "连接成功"
        except Exception as e:
            result["connect_bool"] = False
            result["connect_str"] = str(e)
            result["exit_str"] = utils.connect_error_classify(str(e))
            result["result_category"] = utils.connect_error_classify(str(e))
            return result

        # 检查远程操作系统
        try:
            result["check_str"] = ""
            transfer_check.check_unix_os(conn, result)
        except Exception as e:
            result["check_str"] = "非Unix系统，检查/bin和/usr目录是否存在失败"
            result["exit_str"] = "非Unix系统"
            result["result_category"] = "非Unix系统"
            return result
        
        # 预检查执行
        try:
            transfer_check.perform_pre_checks(conn, args.p, total_size, use_sudo, result)
        except Exception as e:
            result["check_str"] += "\n" + f"预检查失败: {e}\n"
            result["exit_str"] = str(e)
            result["result_category"] = str(e)
            return result
        
        try:
            result["transfer_str"] = ""
            sftp_upload(conn, node_info, args.u, args.p, transfer_progress, task_id, result, use_sudo)
        except Exception as e:
            result["exit_bool"] = False
            result["exit_str"] = str(e) if not result["exit_str"] else result["exit_str"]
            result["result_category"] = str(e) if not result["result_category"] else result["result_category"]
            return result
        
        # 传输后空间检查
        result["disk_free2"] = transfer_check.check_disk_space(conn, args.p, total_size, use_sudo, result)
        result.update({"exit_bool": True, "exit_str": "传输成功", "result_category": "传输成功"})

    except KeyboardInterrupt:
        if result['check_str'] == '预检查全部通过':
            if args.u.isdir():
                conn.sudo('rm -rf ' + args.p + '.sshexec/')
            else:
                conn.sudo('rm -f ' + args.p)
        raise KeyboardInterrupt

    except Exception as e:
        pass
    finally:
        cleanup_resources(conn, result)
        return result

def download_file_or_dir(
    node_info: Dict[str, Any],
    args: Any,
    progress: Progress,
    task_id: TaskID,
    use_sudo: bool = False,
    total_size: int = 0
) -> Dict[str, Any]:
    """
    从远程节点下载文件或目录
    Args:
        node_info: 节点信息字典
        args: 命令行参数
        use_rsync: 是否使用rsync
        progress: 进度条对象
        task_id: 进度条任务ID
        use_sudo: 是否使用sudo
        total_size: 远程文件估算大小(字节)
    Returns:
        包含传输结果的字典
    """
    result = initialize_result_dict(node_info, args, download=True)
    result["thread_start_time"] = datetime.now()
    
    try:
        # 创建连接对象
        try:
            conn = create_ssh_connection(node_info, args)
        except Exception as e:
            utils.print_error_informantion_and_exit('create_ssh_connection',f'创建连接对象失败：{e}')
        # 建立连接
        try:
            conn.open()
            result["connect_bool"] = True
            result["connect_str"] = "连接成功"
        except Exception as e:
            result["connect_bool"] = False
            result["connect_str"] = str(e)
        
        # 估算远程文件大小
        try:
            size_cmd = f"sudo du -sb {args.d} | cut -f1" if use_sudo else f"du -sb {args.d} | cut -f1"
            size_result = conn.run(size_cmd, hide=True)
            total_size = int(size_result.stdout.strip())
        except:
            total_size = 1024 * 1024  # 默认1MB
        
        # 更新进度条
        progress.update(
            task_id,
            description=f"下载 {node_info['ip']}",
            total=total_size,
            ip=node_info["ip"]
        )
        
        result["usd_rsync"] = False
        sftp_download(conn, args.d, args.p, progress, task_id, total_size)
        
        result.update({"exit_bool": True, "exit_str": "传输成功", "result_category": "传输成功"})
        
    except Exception as e:
        handle_download_error(e, result)
    finally:
        cleanup_resources(conn, result)
    
    return result

# ======================
# 结果处理函数区
# ======================
def initialize_result_dict(node_info: Dict[str, Any], args: Any, upload: bool = False, download: bool = False) -> Dict[str, Any]:
    """初始化结果字典"""
    result = {
        "ip": node_info.get("ip"),
        "connect_bool": None,
        "exit_bool": None,
        "exit_str": None,
        "result_category": None,
        "thread_time_cost": 0.000,
        "connect_str": None,
        "check_str": None,
        "transfer_str": None,
        "disk_free1": None,
        "disk_free2": None,
        "upload_local": args.u if upload else None,
        "upload_remote": args.p if upload else None,
        "download_loacl": args.p if download else None,
        "download_remote": args.d if download else None,
        "thread_start_time": None,
        "thread_end_time": None,
        "port": node_info.get("port"),
        "user": node_info.get("user"),
        "password": node_info.get("password"),
        "connect_timeout": args.conntime,
        "transfer_timeout": args.t,
    }
    if upload:
        del result["download_loacl"]
        del result["download_remote"]
    elif download:
        del result["disk_free1"]
        del result["disk_free2"]
        del result["upload_local"]
        del result["upload_remote"]
    else:
        utils.print_error_informantion_and_exit("initialize_result_dict", f"参数错误,请联系开发者检查args.u（upload）和.args.d（download）值的有效性，当前值：{args.u}{upload},{args.d}{download}")

    return result


def handle_download_error(e: Exception, result: Dict[str, Any]) -> None:
    """处理下载错误"""
    result["connect_bool"] = False if result["connect_bool"] is None else result["connect_bool"]
    result["exit_bool"] = False
    result["transfer_error_str"] = str(e)
    
    if "Permission denied" in str(e):
        result["result_category"] = "权限不足"
    elif "传输被中断" in str(e):
        result["result_category"] = "传输中断"
    else:
        result["result_category"] = "传输失败"

def cleanup_resources(conn: Connection, result: Dict[str, Any]) -> None:
    """清理资源并计算耗时"""
    if conn:
        try:
            
            # 确保 sftp 是属性而不是方法
            if hasattr(conn, 'sftp') and conn.sftp is not None and not callable(conn.sftp):
                conn.sftp.close()
            if hasattr(conn, 'is_connected') and conn.is_connected:
                conn.close()
            result["transfer_str"] += "\n" + f'关闭ssh连接成功'
        except Exception as e:
            result["transfer_str"] += "\n" + f'关闭ssh连接失败：\n{e}'
    
    result["thread_end_time"] = datetime.now()
    if result["thread_start_time"]:
        # 小数点后保留3位
        result["thread_time_cost"] = round((result["thread_end_time"] - result["thread_start_time"]).total_seconds(), 3)
    else:
        result["thread_time_cost"] = 0.000


def execute_transfer(nodesinfos: List[Dict[str, Any]], args: Any) -> List[Dict[str, Any]]:
    """
    主执行函数
    Args:
        nodesinfos: 节点信息列表
        args: 命令行参数
    Returns:
        传输结果列表
    """
    # 启用中断
    transfer_utils.register_interrupt_handler()
    
    # 初始化参数
    use_sudo = True if args.m == "sudo" else False
    total_size = transfer_utils.calculate_local_size(args.u) if hasattr(args, 'u') else 0
    
    # 创建进度条组件
    info_progress = Progress(
        TextColumn("       "),
        TextColumn("{task.fields[ip]}", justify="right"),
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
    info_task = info_progress.add_task("", ip="")
    transfer_task = transfer_progress.add_task("", total=total_size)
    node_task = node_progress.add_task("", total=len(nodesinfos))
    
    results = []
    
    try:
        # 使用 Rich 库的语法，用于创建一个实时更新的控制台界面
        with Live(progress_table, console=console, refresh_per_second=10):
            for i, node_info in enumerate(nodesinfos):
                try:
                    # 更新进度条描述
                    info_progress.update(
                        info_task,
                        ip=f'[bright_yellow]Current: [bright_black]{node_info["ip"]}',
                    )
                    transfer_progress.update(
                        transfer_task,
                        completed=0,
                    )
                    node_progress.update(
                        node_task,
                        completed=i,
                    )
                    # 执行传输
                    if hasattr(args, 'u') and args.u:
                        result = upload_file_or_dir(node_info, args, transfer_progress, transfer_task, use_sudo, total_size)
                    elif hasattr(args, 'd') and args.d:
                        result = download_file_or_dir(node_info, args, transfer_progress, transfer_task, use_sudo, total_size)
                    else:
                        utils.print_error_informantion_and_exit("execute_transfer", f"参数错误,请联系开发者检查args.u和.args.d值的有效性，当前值：{args.u},{args.d}")

                    results.append(result)
                    # 更新传输进度条描述
                    info_progress.update(
                        info_task,
                        ip=f'[bright_green]Complete: [white]传输任务结束',
                    )
                    if result["exit_bool"]:
                        node_progress.update(
                            node_task,
                            completed=i+1,
                        )
                    else:
                        node_progress.update(
                        node_task,
                        completed=i+1,
                    )
                except Exception as e:
                    if 'result' not in locals():
                        result = initialize_result_dict(node_info, args, upload=hasattr(args, 'u'), download=hasattr(args, 'd'))
                    result.update({
                        "connect_bool": False if result["connect_bool"] is None else result["connect_bool"],
                        "connect_str": str(e) if result["connect_str"] is None else result["connect_str"],
                        "exit_bool": False if result["exit_bool"] is None else result["exit_bool"],
                        "exit_str": str(e) if result["exit_str"] is None else result["exit_str"],
                        "result_category": f"传输失败，执行过程中出现异常： {e}" if result["result_category"] is None else result["result_category"]
                    })
                    results.append(result)
                    transfer_progress.update(transfer_task, description="[red]✗✗✗✗✗✗✗✗ 异常", ip=node_info["ip"])
                    node_progress.update(node_task, advance=1)

                    continue
        
    except KeyboardInterrupt:
        print("\n检测到中断信号，正在清理资源并退出...")
        if 'result' not in locals():
            result = initialize_result_dict(node_info, args, upload=hasattr(args, 'u'), download=hasattr(args, 'd'))
        result.update({
            "connect_bool": False if result["connect_bool"] is None else result["connect_bool"],
            "connect_str": "传输被用户Ctrl+C中断" if result["connect_str"] is None else result["connect_str"],
            "exit_bool": False if result["exit_bool"] is None else result["exit_bool"],
            "exit_str": "传输被用户Ctrl+C中断" if result["exit_str"] is None else result["exit_str"],
            "result_category": "传输被用户Ctrl+C中断"
        })
        results.append(result)
        transfer_progress.remove_task(transfer_task)
        node_progress.remove_task(node_task)

    except Exception as e:
        if 'result' not in locals():
            result = initialize_result_dict(node_info, args, upload=hasattr(args, 'u'), download=hasattr(args, 'd'))
        error_msg = f"{type(e).__name__}: {str(e)}"
        result.update({
            "connect_bool": False if result["connect_bool"] is None else result["connect_bool"],
            "connect_str": error_msg if result["connect_str"] is None else result["connect_str"],
            "exit_bool": False if result["exit_bool"] is None else result["exit_bool"],
            "exit_str": error_msg if result["exit_str"] is None else result["exit_str"],
            "result_category": f"传输失败，异常信息未识别分类：{type(e).__name__}"
        })
    finally:
        return results






