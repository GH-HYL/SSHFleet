from logging import warn
from nt import close
import os
import re
import subprocess
from posixpath import join as posix_join
from datetime import datetime
from typing import List, Dict, Any
from fabric import Connection, Config
from numpy import append
from pandas import api
from rich.progress import Progress, BarColumn, TextColumn, TimeRemainingColumn, TransferSpeedColumn, DownloadColumn, TaskID
from rich.live import Live
from rich.layout import Layout
from rich.console import Console

# 自定义模块
import src.transfer.transfer_utils as transfer_utils
import src.transfer.transfer_ckeck as transfer_ckeck
import src.utils as utils

# 全局中断标志
interrupted = False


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
                "timeout": 10,  # 默认执行超时10秒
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

def transfer_file_via_sftp(local_file: str, remote_file: str, sftp, progress: Progress, task_id: TaskID, chunk_size: int = 32768) -> None:
    """
    通过SFTP传输单个文件
    Args:
        local_file: 本地文件路径
        remote_file: 远程文件路径
        sftp: SFTP客户端对象
        progress: 进度条对象
        task_id: 进度条任务ID
        chunk_size: 传输块大小(字节)
    """
    file_size = os.path.getsize(local_file)
    transferred = 0
    
    with open(local_file, 'rb') as f:
        with sftp.file(remote_file, 'wb') as remote_f:
            while True:
                if interrupted:
                    raise Exception("传输被中断")
                data = f.read(chunk_size)
                if not data:
                    break
                remote_f.write(data)
                transferred += len(data)
                progress.update(task_id, advance=len(data))


def sftp_upload(conn: Connection, local_path: str, remote_path: str, transfer_progress: Progress, task_id: TaskID, result: dict, use_sudo: bool = False) -> None:
    """
    使用SFTP上传文件的核心函数
    Args:
        conn: 已建立的SSH连接
        local_path: 本地路径
        remote_path: 远程路径(必须是绝对路径的目录)
        transfer_progress: 进度条对象
        task_id: 进度条任务ID
        total_size: 总大小(用于进度条)
        use_sudo: 是否使用sudo
    """
    # 初始化变量
    duplicate_items = []
    tmp_dir = f"{remote_path}/.sshexec/upload_tmp/{os.urandom(4).hex()}"
    all_bytes_completed = 0
    
    def progress_callback(bytes_sent, _):
        """回调函数：基于累计字节数更新进度"""
        nonlocal all_bytes_completed
        current_total = all_bytes_completed + bytes_sent
        transfer_progress.update(
            task_id,
            description="传输中",
            completed=current_total,
        )
    
    try:
        with conn.sftp() as sftp:
            try:
                # 获取远程目录现有内容
                existing_items = set(sftp.listdir(remote_path))
            except Exception as e:
                result["exit_str"] = str(e) 
                raise Exception(f"无权限浏览远程路径内容")
            
            # 检查冲突（文件和文件夹名）
            if os.path.isfile(local_path):
                # 单个文件情况
                filename = os.path.basename(local_path)
                if filename in existing_items:
                    duplicate_items.append(filename)
            else:
                # 目录情况
                for item in os.listdir(local_path):
                    if item in existing_items:
                        duplicate_items.append(item)
            
            if duplicate_items:
                raise Exception(f"目标路径已存在同名项目: {', '.join(duplicate_items)}")
            
            # 创建临时目录
            mkdir_tmp_dir_command = f"mkdir -p {tmp_dir}"
            if use_sudo:
                mkdir_tmp_dir_result = conn.sudo(mkdir_tmp_dir_command, hide=True, warn=True)
            else:
                mkdir_tmp_dir_result = conn.run(mkdir_tmp_dir_command, hide=True, warn=True)
            
            if mkdir_tmp_dir_result.failed:
                raise Exception("创建传输文件的临时目录失败")
            
            try:
                if os.path.isfile(local_path):
                    # 单个文件上传
                    remote_file = f"{tmp_dir}/{os.path.basename(local_path)}"
                    sftp.put(local_path, remote_file, callback=progress_callback, preserve_mtime=True)
                    all_bytes_completed += os.path.getsize(local_path)
                else:
                    # 目录上传
                    for root, _, files in os.walk(local_path):
                        for file in files:
                            local_file = os.path.join(root, file)
                            relative_path = os.path.relpath(local_file, local_path)
                            remote_file = posix_join(tmp_dir, relative_path).replace('\\', '/')
                            
                            # 确保远程目录存在
                            remote_dir = os.path.dirname(remote_file)
                            try:
                                sftp.stat(remote_dir)
                            except IOError:
                                # 递归创建目录
                                parts = remote_dir.split('/')
                                path = ''
                                for part in parts:
                                    if not part:
                                        continue
                                    path += '/' + part
                                    try:
                                        sftp.stat(path)
                                    except:
                                        sftp.mkdir(path)
                            
                            # 上传文件并更新进度
                            sftp.put(local_file, remote_file, callback=progress_callback, preserve_mtime=True)
                            all_bytes_completed += os.path.getsize(local_file)
                
            except Exception as e:
                raise Exception(f"文件上传失败: {str(e)}")
    
    except Exception as e:
        raise Exception(f"SFTP操作失败: {str(e)}")
    
    finally:
        # 移动文件到最终位置
        try:
            if use_sudo:
                conn.sudo(f"\\mv -n {tmp_dir}/* {remote_path}/", hide=True, warn=True)
            else:
                conn.run(f"\\mv -n {tmp_dir}/* {remote_path}/", hide=True, warn=True)
        except Exception as e:
            raise Exception(f"移动文件到最终位置失败: {str(e)}")
        
        # 清理临时目录
        try:
            cleanup_cmd = f"rm -rf {tmp_dir}"
            if use_sudo:
                conn.sudo(cleanup_cmd, hide=True, warn=True)
            else:
                conn.run(cleanup_cmd, hide=True, warn=True)
        except Exception as e:
            print(f"警告: 临时目录清理失败: {str(e)}")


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
    result["transfer_str"] = []
    result["check_str"] = []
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
            result["result_category"] = utils.connect_error_classify(str(e))
            return result

        # 检查远程操作系统
        try:
            transfer_ckeck.check_unix_os(conn, result)
        except Exception as e:
            result["check_str"].append("非Unix系统，检查/bin和/usr目录是否存在失败")
            result["result_category"] = "非Unix系统"
            return result
        
        # 预检查执行
        try:
            transfer_ckeck.perform_pre_checks(conn, args.p, args.u, total_size, use_sudo, result)
        except Exception as e:
            result["check_str"].append(str(e))
            result["result_category"] = str(e)
            return result
        
        try:
            sftp_upload(conn, args.u, args.p, transfer_progress, task_id, result, use_sudo)
        except Exception as e:
            result["exit_bool"] = False
            result["exit_str"] = str(e) if not result["exit_str"] else result["exit_str"]
            result["transfer_str"].append(str(e))
            result["result_category"] = str(e)
            return result
        
        # 传输后空间检查
        result["disk_free2"] = transfer_ckeck.check_disk_space(conn, args.p, total_size, use_sudo, result)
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
        "connect_str": None,
        "check_str": None,
        "disk_free1": None,
        "disk_free2": None,
        "transfer_str": None,
        "exit_bool": None,
        "exit_status": None,
        "exit_str": None,
        "result_category": None,
        "upload_local": args.u if upload else None,
        "upload_remote": args.p if upload else None,
        "download_loacl": args.p if download else None,
        "download_remote": args.d if download else None,
        "thread_start_time": None,
        "thread_end_time": None,
        "thread_time_cost": 0.0,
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
    result["exit_status"] = str(e)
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
        except Exception as e:
            print(f"清理资源时出错: {str(e)}")
    
    result["thread_end_time"] = datetime.now()
    if result["thread_start_time"]:
        result["thread_time_cost"] = (result["thread_end_time"] - result["thread_start_time"]).total_seconds()
    else:
        result["thread_time_cost"] = 0.0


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
    
    # rich库中的 Layout类来创建一个垂直分割的布局结构，
    # 第一个参数是要显示的内容的名称表示，第二个参数是占用的高度比例
    layout = Layout()
    layout.split_column(
        Layout(name="transfer_progress", size=1),
        Layout(name="node_progress", size=1)
    )
    
    # rich库的 Progress类来创建一个自定义的进度条显示样式
    transfer_progress = Progress(
        BarColumn(bar_width=40, complete_style="green", finished_style="blue"),
        DownloadColumn(),  # 自动处理文件大小单位转换
        "[progress.percentage]{task.percentage:>3.0f}%",
        TimeRemainingColumn(),
        TransferSpeedColumn(),
        TextColumn("[bold]{task.fields[ip]}"),
        TextColumn("[bold blue]{task.description}", justify="right"),
    )
    
    node_progress = Progress(
        BarColumn(bar_width=40, complete_style="yellow", finished_style="green"),
        "   ",
        "[{task.completed}/{task.total}]",
        "       ",
        "[progress.percentage]{task.percentage:>3.0f}%",
        TextColumn("[bold blue]{task.description}", justify="right"),
    )
    
    # 将进度条样式（实际是个对象） 放到layout的布局中
    layout["transfer_progress"].update(transfer_progress)
    layout["node_progress"].update(node_progress)
    
    # 添加任务
    transfer_task = transfer_progress.add_task("     ", total=total_size, ip="")
    node_task = node_progress.add_task("     ", total=len(nodesinfos))
    
    results = []
    
    try:
        # 使用 Rich 库的语法，用于创建一个实时更新的控制台界面，允许内容在控制台中动态刷新，而不是每次更新都创建新输出
        with Live(layout, console=Console(), refresh_per_second=10):
            for node_info in nodesinfos:
                try:
                    # 更新传输进度条描述
                    transfer_progress.update(
                        transfer_task,
                        description="传输中",
                        completed=0,
                        ip=node_info["ip"],
                    )
                    
                    # 执行传输
                    if hasattr(args, 'u') and args.u:
                        result = upload_file_or_dir(node_info, args, transfer_progress, transfer_task, use_sudo, total_size)
                    elif hasattr(args, 'd') and args.d:
                        result = download_file_or_dir(node_info, args, transfer_progress, transfer_task, use_sudo, total_size)
                    else:
                        # 参数错误时创建错误结果
                        utils.print_error_informantion_and_exit("execute_transfer", f"参数错误,请联系开发者检查args.u和.args.d值的有效性，当前值：{args.u},{args.d}")

                    # 结果放到results字典列表中，继续下一个ip的传输
                    results.append(result)
                    
                    # 更新进度条状态
                    if result["exit_bool"]:
                        transfer_progress.update(transfer_task, description="[green]✓ 完成",ip=node_info["ip"])
                    else:
                        transfer_progress.update(transfer_task, description="[red]✗✗✗✗ 失败",ip=node_info["ip"])
                    node_progress.update(node_task, advance=1)


                except Exception as e:
                    # 创建错误结果并记录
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
                    # 更新进度条状态
                    transfer_progress.update(transfer_task, description="[red]✗✗✗✗ 异常", ip=node_info["ip"])
                    node_progress.update(node_task, advance=1)
                    continue
        
    except KeyboardInterrupt:
        # 添加中断结果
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
        # 清理资源
        transfer_progress.remove_task(transfer_task)
        node_progress.remove_task(node_task)

    except Exception as e:
        if 'result' not in locals():
            result = initialize_result_dict(node_info, args, upload=hasattr(args, 'u'), download=hasattr(args, 'd'))
        error_msg = f"{type(e).__name__}: {str(e)}"  # 包含异常类型
        result.update({
            "connect_bool": False if result["connect_bool"] is None else result["connect_bool"],
            "connect_str": error_msg if result["connect_str"] is None else result["connect_str"],
            "exit_bool": False if result["exit_bool"] is None else result["exit_bool"],
            "exit_str": error_msg if result["exit_str"] is None else result["exit_str"],
            "result_category": f"传输失败，异常信息未识别分类：{type(e).__name__}"
        })
    finally:
        return results