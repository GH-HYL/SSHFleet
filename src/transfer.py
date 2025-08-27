import os
import re
import subprocess
import signal
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
from fabric import Connection, Config
from invoke.exceptions import UnexpectedExit
from posixpath import join as posix_join
from rich.progress import Progress, BarColumn, TextColumn, TimeRemainingColumn, TransferSpeedColumn
from rich.live import Live
from rich.layout import Layout
from rich.console import Console

# 全局中断标志
interrupted = False

# ======================
# 工具函数区
# ======================
def handle_interrupt(signum, frame):
    """全局中断信号处理器"""
    global interrupted
    interrupted = True
    print("\n检测到中断信号，正在清理资源并退出...")

def register_interrupt_handler():
    """注册中断信号处理器"""
    signal.signal(signal.SIGINT, handle_interrupt)

def create_ssh_connection(node_info: Dict[str, Any], args: Any) -> Connection:
    """
    创建SSH连接对象
    Args:
        node_info: 节点信息字典，包含ip/port/user/password等
        args: 命令行参数对象
    Returns:
        fabric.Connection对象
    """
    config = Config(overrides={'sudo': {'password': node_info.get("password")}})
    return Connection(
        host=node_info["ip"],
        port=node_info["port"],
        user=node_info["user"],
        connect_kwargs={
            "password": node_info["password"],
            "timeout": getattr(args, 't', 10),  # 默认超时10秒
        },
        config=config
    )

def check_remote_command(conn: Connection, command: str, use_sudo: bool = False) -> bool:
    """
    检查远程命令是否可用
    Args:
        conn: 已建立的连接
        command: 要检查的命令
        use_sudo: 是否使用sudo
    Returns:
        bool: 命令是否可用
    """
    try:
        if use_sudo:
            conn.sudo(f"{command} --version", hide=True)
        else:
            conn.run(f"{command} --version", hide=True)
        return True
    except UnexpectedExit:
        return False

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

# ======================
# 检查函数区
# ======================
def check_rsync_available() -> bool:
    """检查本地系统是否有rsync工具"""
    try:
        subprocess.run(["rsync", "--version"], capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False

def check_remote_rsync(conn: Connection) -> bool:
    """检查远程主机是否有rsync工具"""
    return check_remote_command(conn, "rsync")

def check_disk_space(conn: Connection, path: str) -> int:
    """
    检查远程路径所在磁盘的剩余空间(KB)
    Returns:
        int: 剩余空间(KB)，-1表示检查失败
    """
    try:
        cmd = f"df -k --output=avail {path} | tail -n 1"
        result = conn.run(cmd, hide=True)
        return int(result.stdout.strip())
    except UnexpectedExit:
        return -1

def check_path_writable(conn: Connection, path: str, use_sudo: bool = False) -> bool:
    """
    检查远程路径是否可写
    实现方式：
    1. 尝试创建临时文件
    2. 写入后删除
    """
    test_file = f"{path}/.write_test_{os.urandom(4).hex()}"
    try:
        # 先尝试删除可能存在的测试文件
        if use_sudo:
            conn.sudo(f"rm -f {test_file}", hide=True)
            conn.sudo(f"touch {test_file}", hide=True)
            conn.sudo(f"rm -f {test_file}", hide=True)
        else:
            conn.run(f"rm -f {test_file}", hide=True)
            conn.run(f"touch {test_file}", hide=True)
            conn.run(f"rm -f {test_file}", hide=True)
        return True
    except UnexpectedExit:
        return False

def remote_path_exists(conn: Connection, path: str, use_sudo: bool = False) -> bool:
    """
    检查远程路径是否存在
    Args:
        conn: 已建立的SSH连接
        path: 要检查的路径
        use_sudo: 是否使用sudo权限检查
    Returns:
        bool: 路径是否存在
    """
    cmd = f"test -e {path} && echo exists || echo not_exists"
    try:
        result = conn.sudo(cmd, hide=True) if use_sudo else conn.run(cmd, hide=True)
        return "exists" in result.stdout
    except UnexpectedExit:
        return False

# ======================
# 文件操作函数区
# ======================
def calculate_local_size(path: str) -> int:
    """
    计算本地文件/目录的总大小(字节)
    注意：不统计符号链接指向的文件大小
    """
    if os.path.isfile(path):
        return os.path.getsize(path)
    elif os.path.isdir(path):
        total = 0
        for dirpath, _, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                if not os.path.islink(fp):
                    total += os.path.getsize(fp)
        return total
    return 0

def process_local_symbolic_link(local_path: str, remote_path: str, sftp, progress: Progress, task_id: int) -> bool:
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

def transfer_file_via_sftp(local_file: str, remote_file: str, sftp, progress: Progress, task_id: int, chunk_size: int = 32768) -> None:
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
    with open(local_file, 'rb') as f:
        with sftp.file(remote_file, 'wb') as remote_f:
            while True:
                if interrupted:
                    raise Exception("传输被中断")
                data = f.read(chunk_size)
                if not data:
                    break
                remote_f.write(data)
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
    task_id: int,
    result: Dict[str, Any],
    use_sudo: bool = False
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
    """
    user_host = f"{node_info['user']}@{node_info['ip']}"
    port = node_info['port']
    rsync_path = "sudo rsync" if use_sudo else "rsync"
    
    # 处理目录传输的路径
    if mode == 'upload' and os.path.isdir(local_path):
        basename = os.path.basename(local_path.rstrip('/'))
        remote_path = posix_join(remote_path.rstrip('/'), basename)
    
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
        
        # 更新进度条
        try:
            if mode == 'upload':
                match = re.search(r'(\d+)%', line)
                if match:
                    percent = int(match.group(1))
                    progress.update(task_id, advance=percent - progress.tasks[task_id].completed)
            else:  # download
                if line.strip() and line.endswith('%'):
                    percent = int(line.split()[-1].replace('%', ''))
                    progress.update(task_id, advance=percent - progress.tasks[task_id].completed)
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
    task_id: int,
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
    task_id: int,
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

# ======================
# 高级传输函数区
# ======================
def upload_file_or_dir(
    node_info: Dict[str, Any],
    args: Any,
    use_rsync: bool,
    progress: Progress,
    task_id: int,
    use_sudo: bool = False,
    total_size: int = 0
) -> Dict[str, Any]:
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
    result = initialize_result_dict(node_info, args, upload=True)
    result["thread_start_time"] = datetime.now()
    
    try:
        # 建立连接
        conn = create_ssh_connection(node_info, args)
        result.update(establish_connection(conn))
        
        # 预检查
        remote_path = args.p
        if os.path.isdir(args.u):
            basename = os.path.basename(args.u.rstrip('/'))
            remote_path = posix_join(args.p.rstrip('/'), basename)

        perform_pre_checks(conn, remote_path, args.p, args.u, total_size, use_sudo, result)
        
        # 更新进度条
        progress.update(
            task_id,
            description=f"上传 {node_info['ip']}",
            total=total_size,
            ip=node_info["ip"]
        )
        
        # 选择传输方式
        if use_rsync and check_remote_rsync(conn):
            result["usd_rsync"] = True
            rsync_transfer('upload', args.u, args.p, node_info, progress, task_id, result, use_sudo)
        else:
            result["usd_rsync"] = False
            sftp_upload(conn, args.u, args.p, progress, task_id, total_size, use_sudo)
        
        # 传输后检查
        result["disk_free2"] = check_disk_space(conn, args.p)
        mark_success(result)
        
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
    task_id: int,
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
        # 建立连接
        conn = create_ssh_connection(node_info, args)
        result.update(establish_connection(conn))
        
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
        if use_rsync and check_remote_rsync(conn):
            result["usd_rsync"] = True
            rsync_transfer('download', args.p, args.d, node_info, progress, task_id, result, use_sudo)
        else:
            result["usd_rsync"] = False
            sftp_download(conn, args.d, args.p, progress, task_id, total_size)
        
        mark_success(result)
        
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
    return result

def establish_connection(conn: Connection) -> Dict[str, Any]:
    """建立SSH连接并返回连接结果"""
    try:
        conn.open()
        return {
            "connect_bool": True,
            "connect_str": "连接成功"
        }
    except Exception as e:
        return {
            "connect_bool": False,
            "connect_str": str(e)
        }

def perform_pre_checks(
    conn: Connection,
    remote_path: str,
    base_remote_path: str,
    local_path: str,
    total_size: int,
    use_sudo: bool,
    result: Dict[str, Any]
) -> None:
    """执行所有预检查"""
    # 检查路径是否存在
    if remote_path_exists(conn, remote_path, use_sudo):
        result["result_category"] = "目标已存在"
        raise Exception(f"目标路径 {remote_path} 已存在")
    
    # 检查磁盘空间
    disk_free = check_disk_space(conn, base_remote_path)
    result["disk_free1"] = disk_free
    
    if disk_free < total_size / 1024:  # 转换为KB比较
        result["result_category"] = "磁盘空间不足"
        raise Exception("目标磁盘空间不足")
        
    # 检查可写性
    if not check_path_writable(conn, base_remote_path, use_sudo):
        result["result_category"] = "目标路径写失败"
        raise Exception("目标路径不可写")

def mark_success(result: Dict[str, Any]) -> None:
    """标记传输成功"""
    result.update({
        "exit_bool": True,
        "exit_str": "传输成功",
        "result_category": "传输成功"
    })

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
        if hasattr(conn, 'sftp') and conn.sftp is not None:
            conn.sftp.close()
        if conn.is_connected:
            conn.close()
    
    result["thread_end_time"] = datetime.now()
    result["thread_time_cost"] = (result["thread_end_time"] - result["thread_start_time"]).total_seconds()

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
    register_interrupt_handler()
    
    # 初始化参数
    use_sudo = getattr(args, 'm', None) == "sudo"
    use_rsync = check_rsync_available()
    total_size = calculate_local_size(args.u) if hasattr(args, 'u') else 0
    
    # 创建进度条布局
    layout = Layout()
    layout.split_column(
        Layout(name="transfer_progress", size=1),
        Layout(name="node_progress", size=1)
    )
    
    transfer_progress = Progress(
        TextColumn("[bold blue]{task.description}", justify="right"),
        BarColumn(bar_width=40, complete_style="green", finished_style="blue"),
        "[progress.percentage]{task.percentage:>3.0f}%",
        TimeRemainingColumn(),
        TransferSpeedColumn(),
        TextColumn("[bold]{task.fields[ip]}"),
    )
    
    node_progress = Progress(
        TextColumn("[bold blue]节点进度", justify="right"),
        BarColumn(bar_width=40, complete_style="yellow", finished_style="green"),
        "[progress.percentage]{task.percentage:>3.0f}%",
        "[{task.completed}/{task.total}]",
        TimeRemainingColumn(),
    )
    
    layout["transfer_progress"].update(transfer_progress)
    layout["node_progress"].update(node_progress)
    
    # 添加任务
    transfer_task = transfer_progress.add_task("准备传输...", total=100, ip="")
    node_task = node_progress.add_task("节点进度", total=len(nodesinfos))
    
    results = []
    
    with Live(layout, console=Console(), refresh_per_second=10):
        for node_info in nodesinfos:
            if interrupted:
                break
                
            try:
                # 更新传输进度条描述
                transfer_progress.update(
                    transfer_task,
                    description="传输中",
                    ip=node_info["ip"],
                    total=100 if use_rsync else total_size,
                    completed=0
                )
                
                # 执行传输
                if hasattr(args, 'u') and args.u:
                    result = upload_file_or_dir(node_info, args, use_rsync, transfer_progress, transfer_task, use_sudo, total_size)
                elif hasattr(args, 'd') and args.d:
                    result = download_file_or_dir(node_info, args, use_rsync, transfer_progress, transfer_task, use_sudo, total_size)
                else:
                    raise ValueError("必须指定上传(-u)或下载(-d)参数")
                
                results.append(result)
                node_progress.update(node_task, advance=1)
                
                # 更新传输状态
                update_transfer_status(transfer_progress, transfer_task, node_info["ip"], result["exit_bool"])
                
            except Exception as e:
                node_progress.update(node_task, advance=1)
                transfer_progress.update(
                    transfer_task,
                    description="[red]✗✗ 错误",
                    ip=node_info["ip"]
                )
                continue
    
    return results

def update_transfer_status(progress: Progress, task_id: int, ip: str, success: bool) -> None:
    """更新传输进度条状态"""
    if success:
        progress.update(
            task_id,
            description="[green]✓ 完成",
            ip=ip
        )
    else:
        progress.update(
            task_id,
            description="[red]✗✗ 失败",
            ip=ip
        )