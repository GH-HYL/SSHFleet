from nt import close
import os
import re
import subprocess
import signal
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
from unittest import result
from invoke.exceptions import UnexpectedExit
from posixpath import join as posix_join
from fabric import Connection, Config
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

def safe_remote_remove(conn: Connection, path: str, use_sudo: bool = False) -> Tuple[bool, Optional[str]]:
    """
    安全删除远程路径（不跟随符号链接）
    Args:
        conn: 已建立的连接
        path: 要删除的路径
        use_sudo: 是否使用sudo
    Returns:
        (是否成功, 错误信息)
    """
    clean_cmd = f"""
        find {path} -type f -exec rm -f {{}} \\; && 
        find {path} -type d -empty -delete
    """
    try:
        if use_sudo:
            conn.sudo(clean_cmd, hide=True)
        else:
            conn.run(clean_cmd, hide=True)
        return True, None
    except Exception as e:
        return False, str(e)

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

def prepare_remote_directory_structure(local_path: str, remote_base: str, sftp, tmp_dir: str = None) -> str:
    """
    准备远程目录结构
    Args:
        local_path: 本地路径
        remote_base: 远程基础路径
        sftp: SFTP客户端对象
        tmp_dir: 临时目录路径(用于sudo模式)
    Returns:
        str: 最终远程路径
    """
    if os.path.isdir(local_path):
        basename = os.path.basename(local_path.rstrip('/'))
        remote_path = posix_join(remote_base.rstrip('/'), basename)
        
        # 在临时目录或目标目录创建结构
        target_path = posix_join(tmp_dir, basename) if tmp_dir else remote_path
        for root, dirs, _ in os.walk(local_path):
            for dir_name in dirs:
                rel_path = os.path.join(root, dir_name).replace(local_path, target_path).replace('\\', '/')
                try:
                    sftp.mkdir(rel_path)
                except IOError as e:
                    if "File exists" not in str(e):
                        raise
        return remote_path
    return remote_base

# ======================
# 核心传输函数区
# ======================
def rsync_transfer(
    mode: str,  # 'upload' or 'download'
    local_path: str,
    remote_path: str,
    node_info: Dict[str, Any],
    progress: Progress,
    task_id: TaskID,
    result: Dict[str, Any],
    use_sudo: bool = False,
    total_size: int = 0  # 新增总大小参数
) -> None:
    """
    使用rsync进行文件传输的核心函数
    Args:
        mode: 传输模式，上传(upload)或下载(download)
        local_path: 本地路径
        remote_path: 远程路径
        node_info: 节点信息字典
        progress: 进度条对象
        task_id: 进度条任务ID
        result: 用于存储传输结果的字典
        use_sudo: 是否使用sudo
        total_size: 总字节数(用于进度计算)
    """
    user_host = f"{node_info['user']}@{node_info['ip']}"
    port = node_info['port']
    rsync_path = "sudo rsync" if use_sudo else "rsync"
    
    # 处理目录传输的路径
    if mode == 'upload':
        if os.path.isfile(local_path):
            remote_path = posix_join(remote_path.rstrip('/'), os.path.basename(local_path))
        elif os.path.isdir(local_path):
            remote_path = posix_join(remote_path.rstrip('/'), os.path.basename(local_path.rstrip('/')))
    
    # 构建rsync命令
    if mode == 'upload':
        source = local_path
        dest = f"{user_host}:{remote_path}"
    else:  # download
        base_name = os.path.basename(remote_path.rstrip('/'))
        renamed_local = f"{base_name}_{node_info['ip']}"
        dest = os.path.join(local_path, renamed_local)
        source = f"{user_host}:{remote_path}"
    
    cmd = [
        "rsync",
        "-avz",
        "--progress",
        "--rsync-path", rsync_path,
        "-e", f"ssh -p {port} -o StrictHostKeyChecking=no",
        "--no-links" if mode == 'download' else None,  # 下载时不跟随符号链接
        source,
        dest
    ]
    cmd = [c for c in cmd if c is not None]  # 移除None参数
    
    # 执行rsync命令
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    stdout_lines = []
    stdout_match_error = []

    while True:
        if interrupted:
            process.terminate()
            raise Exception("传输被中断")
            
        line = process.stdout.readline() if process.stdout else ""
        if not line and process.poll() is not None:
            break
        
        stdout_lines.append(line)
        
        # 更新进度条(统一使用字节)
        try:
            if mode == 'upload':
                match = re.search(r'(\d+)%', line)
                if match and total_size > 0:
                    percent = int(match.group(1))
                    bytes_transferred = int(total_size * percent / 100)
                    progress.update(task_id, advance=bytes_transferred - progress.tasks[task_id].completed)
            else:  # download
                if line.strip() and line.endswith('%') and total_size > 0:
                    percent = int(line.split()[-1].replace('%', ''))
                    bytes_transferred = int(total_size * percent / 100)
                    progress.update(task_id, advance=bytes_transferred - progress.tasks[task_id].completed)
        except (ValueError, IndexError):
            stdout_match_error.append(f"标准输出匹配传输进度失败: {line}")

    process.wait()
    
    # 记录结果
    result.update({
        "transfer_stdout": ''.join(stdout_lines),
        "transfer_stderr": process.stderr.read() if process.stderr else "",
        "stdout_match_error_str": '\n'.join(stdout_match_error),
        "exit_status": process.returncode
    })

    if process.returncode != 0:
        raise Exception(f"rsync传输失败: {result['transfer_stderr']}")

def sftp_upload(
    conn: Connection,
    local_path: str,
    remote_path: str,
    progress: Progress,
    task_id: TaskID,
    size: int,
    use_sudo: bool = False
) -> None:
    """
    使用SFTP上传文件的核心函数
    Args:
        conn: 已建立的SSH连接
        local_path: 本地路径
        remote_path: 远程路径
        progress: 进度条对象
        task_id: 进度条任务ID
        size: 总大小(用于进度条)
        use_sudo: 是否使用sudo
    """
    if use_sudo:
        # sudo模式需要先上传到临时目录
        home_dir = conn.run("echo $HOME", hide=True).stdout.strip()
        tmp_dir = f"{home_dir}/.sshexec/upload_tmp/{os.urandom(4).hex()}"
        
        try:
            conn.run(f"mkdir -p {tmp_dir}", hide=True)
            
            with conn.sftp() as sftp:
                final_remote = prepare_remote_directory_structure(local_path, remote_path, sftp, tmp_dir)
                
                # 上传文件
                if os.path.isdir(local_path):
                    for root, _, files in os.walk(local_path):
                        for file in files:
                            local_file = os.path.join(root, file)
                            remote_file = os.path.join(root, file).replace(local_path, posix_join(tmp_dir, os.path.basename(local_path.rstrip('/')))).replace('\\', '/')
                            
                            if process_local_symbolic_link(local_file, remote_file, sftp, progress, task_id):
                                continue
                                
                            transfer_file_via_sftp(local_file, remote_file, sftp, progress, task_id)
                else:
                    remote_file = f"{tmp_dir}/{os.path.basename(local_path)}"
                    if not process_local_symbolic_link(local_path, remote_file, sftp, progress, task_id):
                        transfer_file_via_sftp(local_path, remote_file, sftp, progress, task_id)
            
            # 移动到最终位置
            basename = os.path.basename(local_path.rstrip('/'))
            if os.path.isdir(local_path):
                conn.sudo(f"mkdir -p {remote_path}/{basename}", hide=True)
                conn.sudo(f"cp -r {tmp_dir}/{basename}/* {remote_path}/{basename}/", hide=True)
            else:
                conn.sudo(f"mkdir -p {remote_path}", hide=True)
                conn.sudo(f"mv {tmp_dir}/* {remote_path}/", hide=True)
                
        finally:
            # 清理临时目录
            cleanup_result = conn.run(f"rm -rf {tmp_dir}", hide=True, warn=True)
            if cleanup_result.failed:
                print(f"警告: 临时目录清理失败: {cleanup_result.stderr}")
    else:
        # 非sudo模式直接上传
        with conn.sftp() as sftp:
            remote_path = prepare_remote_directory_structure(local_path, remote_path, sftp)
            
            if os.path.isdir(local_path):
                for root, _, files in os.walk(local_path):
                    for file in files:
                        local_file = os.path.join(root, file)
                        remote_file = os.path.join(root, file).replace(local_path, remote_path).replace('\\', '/')
                        
                        if process_local_symbolic_link(local_file, remote_file, sftp, progress, task_id):
                            continue
                            
                        transfer_file_via_sftp(local_file, remote_file, sftp, progress, task_id)
            else:
                remote_file = posix_join(remote_path.rstrip('/'), os.path.basename(local_path))
                if not process_local_symbolic_link(local_path, remote_file, sftp, progress, task_id):
                    transfer_file_via_sftp(local_path, remote_file, sftp, progress, task_id)

def sftp_download(
    conn: Connection,
    remote_path: str,
    local_path: str,
    progress: Progress,
    task_id: TaskID,
    size: int
) -> None:
    """
    使用SFTP下载文件的核心函数
    Args:
        conn: 已建立的SSH连接
        remote_path: 远程路径
        local_path: 本地存储路径
        progress: 进度条对象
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
                progress.update(task_id, advance=1)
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
                            progress.update(task_id, advance=len(data))
        
        process_item(remote_path, final_local_path)


def upload_file_or_dir(node_info: Dict[str, Any], args: Any, use_rsync: bool, progress: Progress, task_id: TaskID, use_sudo: bool = False, total_size: int = 0) -> Dict[str, Any]:
    """
    上传文件或目录到远程节点
    Args:
        node_info: 节点信息字典
        args: 命令行参数
        use_rsync: 是否使用rsync
        progress: 进度条对象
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

        # 检查远程操作系统
        try:
            transfer_ckeck.check_unix_os(conn)
        except Exception as e:
            result["result_category"] = str(e)
            result["check_str"] = str(e)
            result["check_bool"] = False
            return result
        
        # 预检查执行
        try:
            transfer_ckeck.perform_pre_checks(conn, args.p, args.u, total_size, use_sudo, result)
        except Exception as e:
            result["result_category"] = str(e)
            result["check_str"] = str(e)
            result["check_bool"] = False
            return result
        
        # 选择传输方式
        if use_rsync and transfer_ckeck.check_remote_command(conn, use_sudo):
            result["usd_rsync"] = True
            rsync_transfer('upload', args.u, args.p, node_info, progress, task_id, result, use_sudo, total_size)
        else:
            result["usd_rsync"] = False
            sftp_upload(conn, args.u, args.p, progress, task_id, total_size, use_sudo)
        
        # 传输后检查
        result["disk_free2"] = transfer_ckeck.check_disk_space(conn, args.p, total_size, use_sudo, result)
        result.update({"exit_bool": True, "exit_str": "传输成功", "result_category": "传输成功"})

    except KeyboardInterrupt:
        if conn:
            conn.close()
        raise KeyboardInterrupt
    except Exception as e:
        handle_upload_error(e, conn, args, result, use_sudo)
    finally:
        cleanup_resources(conn, result)
    
    return result

def download_file_or_dir(
    node_info: Dict[str, Any],
    args: Any,
    use_rsync: bool,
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
        
        # 选择传输方式
        if use_rsync and transfer_ckeck.check_remote_command(conn, use_sudo):
            result["usd_rsync"] = True
            rsync_transfer('download', args.p, args.d, node_info, progress, task_id, result, use_sudo)
        else:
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
        "check_bool": None,
        "check_str": None,
        "disk_free1": None,
        "disk_free2": None,
        "usd_rsync": None,
        "transfer_stdout": None,
        "transfer_stderr": None,
        "stdout_match_error_str": None,
        "transfer_error_str": None,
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
        "connect_timeout": 10,
        "transfer_timeout": getattr(args, 't', None),
    }
    if upload:
        del result["download_loacl"]
        del result["download_remote"]
    elif download:
        del result["disk_free1"]
        del result["disk_free2"]
        del result["stdout_match_error_str"]
        del result["upload_local"]
        del result["upload_remote"]
    else:
        utils.print_error_informantion_and_exit("initialize_result_dict", f"参数错误,请联系开发者检查args.u（upload）和.args.d（download）值的有效性，当前值：{args.u}{upload},{args.d}{download}")

    return result


def handle_upload_error(
    e: Exception,
    conn: Connection,
    args: Any,
    result: Dict[str, Any],
    use_sudo: bool
) -> None:
    """处理上传错误"""
    result["connect_bool"] = False if result["connect_bool"] is None else result["connect_bool"]
    result["exit_bool"] = False
    result["exit_status"] = str(e)
    result["transfer_error_str"] = str(e)
    
    if "磁盘空间不足" not in str(e) and "目标路径写失败" not in str(e):
        result["result_category"] = "传输失败"
        
    # 只在特定条件下清理
    should_cleanup = (
        interrupted or
        "disk space" in str(e).lower() or
        "no space" in str(e).lower()
    )

    if should_cleanup and "upload_remote" in result:
        try:
            remote_path = result["upload_remote"]
            if os.path.isdir(args.u):
                basename = os.path.basename(args.u.rstrip('/'))
                remote_path = posix_join(remote_path.rstrip('/'), basename)
            
            success, error = safe_remote_remove(conn, remote_path, use_sudo)
            if not success:
                result["cleanup_error"] = error
        except Exception as cleanup_err:
            result["cleanup_error"] = str(cleanup_err)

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
# ======================
# 主执行函数
# ======================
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
    use_rsync = transfer_ckeck.check_rsync_available()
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
        # 使用 ​​Rich 库​​的语法，用于创建一个实时更新的控制台界面，允许内容在控制台中动态刷新，而不是每次更新都创建新输出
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
                        result = upload_file_or_dir(node_info, args, use_rsync, transfer_progress, transfer_task, use_sudo, total_size)
                    elif hasattr(args, 'd') and args.d:
                        result = download_file_or_dir(node_info, args, use_rsync, transfer_progress, transfer_task, use_sudo, total_size)
                    else:
                        # 参数错误时创建错误结果
                        utils.print_error_informantion_and_exit("execute_transfer", f"参数错误,请联系开发者检查args.u和.args.d值的有效性，当前值：{args.u},{args.d}")

                    # 结果放到results字典列表中，继续下一个ip的传输
                    results.append(result)
                    
                    # 更新进度条状态
                    if result["exit_bool"]:
                        transfer_progress.update(transfer_task, description="[green]✓ 完成",ip=node_info["ip"])
                    else:
                        transfer_progress.update(transfer_task, description="[red]✗✗ 失败",ip=node_info["ip"])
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
                    transfer_progress.update(transfer_task, description="[red]✗✗ 异常", ip=node_info["ip"])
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
            "result_category": f"传输失败（{type(e).__name__}）"
        })
    finally:
        return results



