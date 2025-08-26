import os
import re
import subprocess
import signal
from datetime import datetime
from tqdm import tqdm
from typing import List, Dict, Any, Optional
from fabric import Connection, Config
from invoke.exceptions import UnexpectedExit
from paramiko.ssh_exception import SSHException

# 全局变量用于跟踪是否被中断
interrupted = False

def handle_interrupt(signum, frame):
    """处理Ctrl+C中断信号"""
    global interrupted
    interrupted = True
    print("\n检测到中断信号，正在清理资源并退出...")

def register_interrupt_handler():
    """注册中断信号处理器"""
    signal.signal(signal.SIGINT, handle_interrupt)

def check_rsync_available() -> bool:
    """检查本地系统是否有rsync工具"""
    try:
        subprocess.run(["rsync", "--version"], capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False

def create_progress_bar(desc: str, total: int, position: int) -> tqdm:
    """创建进度条"""
    return tqdm(
        total=total,
        desc=desc,
        position=position,
        unit="B",
        unit_scale=True,
        unit_divisor=1024,
        leave=True,
        colour='green',
        bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}] {desc}"
    )

def check_remote_rsync(conn: Connection) -> bool:
    """检查远程主机是否有rsync工具"""
    try:
        conn.run("rsync --version", hide=True)
        return True
    except UnexpectedExit:
        return False

def check_disk_space(conn: Connection, path: str) -> int:
    """检查远程路径所在磁盘的剩余空间(KB)"""
    try:
        # 获取路径所在磁盘的剩余空间(KB)
        cmd = f"df -k --output=avail {path} | tail -n 1"
        result = conn.run(cmd, hide=True)
        return int(result.stdout.strip())
    except UnexpectedExit:
        return -1

def check_path_writable(conn: Connection, path: str, use_sudo: bool = False) -> bool:
    """检查远程路径是否可写"""
    test_file = f"{path}/.write_test_{os.urandom(4).hex()}"
    try:
        if use_sudo:
            conn.sudo(f"touch {test_file}", hide=True)
            conn.sudo(f"rm -f {test_file}", hide=True)
        else:
            conn.run(f"touch {test_file}", hide=True)
            conn.run(f"rm -f {test_file}", hide=True)
        return True
    except UnexpectedExit:
        return False

def calculate_local_size(path: str) -> int:
    """计算本地文件/目录的总大小(字节)"""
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

def rsync_upload(local_path: str, remote_path: str, node_info: Dict[str, Any], progress_bar: tqdm, result: Dict[str, Any], use_sudo: bool = False) -> None:
    """使用rsync上传文件"""
    user_host = f"{node_info['user']}@{node_info['ip']}"
    port = node_info['port']
    

    # 没有传输密码！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！！
    rsync_path = "sudo rsync" if use_sudo else "rsync"
    
    cmd = [
        "rsync",
        "-avz",
        "--progress",
        "--rsync-path", rsync_path,
        "-e", f"ssh -p {port} -o StrictHostKeyChecking=no",
        local_path,
        f"{user_host}:{remote_path}"
    ]
    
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
        
        try:
            match = re.search(r'(\d+)%', line)
            if match:
                percent = int(match.group(1))
                progress_bar.update(percent - progress_bar.n)
        except (ValueError, IndexError):
            stdout_match_error.append(f"标准输出匹配传输进度失败: {line}")

    process.wait()

    result["transfer_stdout"] = ''.join(stdout_lines)
    result["transfer_stderr"] = process.stderr.read() if process.stderr else ""
    result["stdout_match_error_str"] = '\n'.join(stdout_match_error)
    result["exit_status"] = process.returncode

    if process.returncode != 0:
        raise Exception(f"rsync上传失败: {result['transfer_stderr']}")

def rsync_download(remote_path: str, local_path: str, node_info: Dict[str, Any], 
                  progress_bar: tqdm, result: Dict[str, Any], use_sudo: bool = False) -> None:
    """使用rsync下载文件"""
    user_host = f"{node_info['user']}@{node_info['ip']}"
    port = node_info['port']
    
    rsync_path = "sudo rsync" if use_sudo else "rsync"
    
    base_name = os.path.basename(remote_path.rstrip('/'))
    renamed_local_path = f"{base_name}_{node_info['ip']}"
    final_local_path = os.path.join(local_path, renamed_local_path)
    
    cmd = [
        "rsync",
        "-avz",
        "--progress",
        "--no-links",
        "--rsync-path", rsync_path,
        "-e", f"ssh -p {port} -o StrictHostKeyChecking=no",
        f"{user_host}:{remote_path}",
        final_local_path
    ]
    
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
        
        if line.strip() and line.endswith('%'):
            try:
                percent = int(line.split()[-1].replace('%', ''))
                progress_bar.update(percent - progress_bar.n)
            except:
                stdout_match_error.append(f"标准输出匹配传输进度失败: {line}")

    process.wait()

    result["transfer_stdout"] = ''.join(stdout_lines)
    result["transfer_stderr"] = process.stderr.read() if process.stderr else ""
    result["stdout_match_error_str"] = '\n'.join(stdout_match_error)
    result["exit_status"] = process.returncode

    if process.returncode != 0:
        raise Exception(f"rsync下载失败: {result['transfer_stderr']}")

def sftp_upload_with_sudo(conn: Connection, local_path: str, remote_path: str, 
                         progress_bar: tqdm, size: int) -> None:
    """使用SFTP上传文件并通过sudo移动到目标位置"""
    home_dir = conn.run("echo $HOME", hide=True).stdout.strip()
    tmp_dir = f"{home_dir}/.sshexec/upload_tmp/{os.urandom(4).hex()}"
    
    try:
        # 创建临时目录
        conn.run(f"mkdir -p {tmp_dir}", hide=True)
        
        # 上传到临时目录
        with conn.sftp() as sftp:
            if os.path.isdir(local_path):
                for root, dirs, files in os.walk(local_path):
                    remote_dir = root.replace(local_path, tmp_dir).replace('\\', '/')
                    sftp.mkdir(remote_dir)
                    
                    for file in files:
                        local_file = os.path.join(root, file)
                        remote_file = os.path.join(remote_dir, file).replace('\\', '/')
                        
                        with open(local_file, 'rb') as f:
                            with sftp.file(remote_file, 'wb') as remote_f:
                                while True:
                                    if interrupted:
                                        raise Exception("传输被中断")
                                    data = f.read(32768)
                                    if not data:
                                        break
                                    remote_f.write(data)
                                    progress_bar.update(len(data))
            else:
                remote_file = f"{tmp_dir}/{os.path.basename(local_path)}"
                with open(local_path, 'rb') as f:
                    with sftp.file(remote_file, 'wb') as remote_f:
                        while True:
                            if interrupted:
                                raise Exception("传输被中断")
                            data = f.read(32768)
                            if not data:
                                break
                            remote_f.write(data)
                            progress_bar.update(len(data))
        
        # 使用sudo移动到目标位置
        conn.sudo(f"mkdir -p {remote_path}", hide=True)
        conn.sudo(f"mv {tmp_dir}/* {remote_path}/", hide=True)
        
    finally:
        # 清理临时目录
        conn.run(f"rm -rf {tmp_dir}", hide=True)

def sftp_upload_without_sudo(conn: Connection, local_path: str, remote_path: str, 
                            progress_bar: tqdm, size: int) -> None:
    """使用SFTP直接上传文件到目标位置"""
    with conn.sftp() as sftp:
        if os.path.isdir(local_path):
            for root, dirs, files in os.walk(local_path):
                remote_dir = root.replace(local_path, remote_path).replace('\\', '/')
                try:
                    sftp.mkdir(remote_dir)
                except IOError:
                    pass
                
                for file in files:
                    local_file = os.path.join(root, file)
                    remote_file = os.path.join(remote_dir, file).replace('\\', '/')
                    
                    with open(local_file, 'rb') as f:
                        with sftp.file(remote_file, 'wb') as remote_f:
                            while True:
                                if interrupted:
                                    raise Exception("传输被中断")
                                data = f.read(32768)
                                if not data:
                                    break
                                remote_f.write(data)
                                progress_bar.update(len(data))
        else:
            remote_file = f"{remote_path}/{os.path.basename(local_path)}"
            with open(local_path, 'rb') as f:
                with sftp.file(remote_file, 'wb') as remote_f:
                    while True:
                        if interrupted:
                            raise Exception("传输被中断")
                        data = f.read(32768)
                        if not data:
                            break
                        remote_f.write(data)
                        progress_bar.update(len(data))

def sftp_download(conn: Connection, remote_path: str, local_path: str, 
                 progress_bar: tqdm, size: int) -> None:
    """使用SFTP下载文件"""
    base_name = os.path.basename(remote_path.rstrip('/'))
    renamed_local_path = f"{base_name}_{conn.host}"
    final_local_path = os.path.join(local_path, renamed_local_path)
    
    with conn.sftp() as sftp:
        def process_item(remote_item, local_item):
            if interrupted:
                raise Exception("传输被中断")
                
            attrs = sftp.stat(remote_item)
            if attrs.st_mode & 0o170000 == 0o120000:  # 符号链接
                link_target = sftp.readlink(remote_item)
                os.symlink(link_target, local_item)
                progress_bar.update(1)
                return
            
            if attrs.st_mode & 0o40000:  # 目录
                os.makedirs(local_item, exist_ok=True)
                for item in sftp.listdir(remote_item):
                    process_item(
                        f"{remote_item}/{item}", 
                        os.path.join(local_item, item)
                    )
            else:  # 文件
                with sftp.file(remote_item, 'rb') as remote_f:
                    with open(local_item, 'wb') as local_f:
                        while True:
                            if interrupted:
                                raise Exception("传输被中断")
                            data = remote_f.read(32768)
                            if not data:
                                break
                            local_f.write(data)
                            progress_bar.update(len(data))
        
        process_item(remote_path, final_local_path)

def upload_file_or_dir(node_info: Dict[str, Any], args: Any, use_rsync: bool, use_sudo: bool = False) -> Dict[str, Any]:
    """上传文件或目录到远程节点"""
    thread_start_time = datetime.now()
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
        "upload_local": args.u,
        "upload_remote": args.p,
        "download_loacl": None,
        "download_remote": None,
        "thread_start_time": thread_start_time,
        "thread_end_time": None,
        "thread_time_cost": 0.0,
        "port": node_info.get("port"),
        "user": node_info.get("user"),
        "password": node_info.get("password"),
        "connect_timeout": 10,
        "transfer_timeout": args.t,
    }
    
    try:
        # 计算本地文件大小
        total_size = calculate_local_size(args.u)
        
        # 建立连接
        config = Config(overrides={'sudo': {'password': node_info.get("password")}})
        conn = Connection(
            host=node_info["ip"],
            port=node_info["port"],
            user=node_info["user"],
            connect_kwargs={"password": node_info["password"]},
            config=config
        )
        
        try:
            conn.open()
            result["connect_bool"] = True
            result["connect_str"] = "连接成功"
        except Exception as e:
            result["connect_bool"] = False
            result["connect_str"] = str(e)
            raise
        
        # 预检查 # 这里检查目标路径是否存在，如果不存在，直接就报错了返回 -1了，没法检查真实的路径disk_free
        disk_free = check_disk_space(conn, args.p)
        result["disk_free1"] = disk_free
        
        if disk_free < total_size / 1024:  # 转换为KB比较
            result["result_category"] = "磁盘空间不足"
            raise Exception("目标磁盘空间不足")
            
        if not check_path_writable(conn, args.p, use_sudo):
            result["result_category"] = "目标路径写失败"
            raise Exception("目标路径不可写")
        
        # 优先使用rsync
        if use_rsync and check_remote_rsync(conn):
            result["usd_rsync"] = True
            with create_progress_bar(f"上传 {node_info['ip']}", total_size, 0) as pbar:
                rsync_upload(args.u, args.p, node_info, pbar, result, use_sudo)
        else:
            result["usd_rsync"] = False
            with create_progress_bar(f"上传 {node_info['ip']}", total_size, 0) as pbar:
                if use_sudo:
                    sftp_upload_with_sudo(conn, args.u, args.p, pbar, total_size)
                else:
                    sftp_upload_without_sudo(conn, args.u, args.p, pbar, total_size)
        
        # 传输后检查
        result["disk_free2"] = check_disk_space(conn, args.p)
        
        result["exit_bool"] = True
        result["exit_str"] = "传输成功"
        result["result_category"] = "传输成功"
        
    except Exception as e:
        result["connect_bool"] = False if result["connect_bool"] is None else result["connect_bool"]
        result["exit_bool"] = False
        result["exit_status"] = str(e)
        result["transfer_error_str"] = str(e)
        
        if "磁盘空间不足" not in str(e) and "目标路径写失败" not in str(e):
            result["result_category"] = "传输失败"
            
        # 清理部分上传的文件
        if "upload_remote" in result and result["upload_remote"]:
            try:
                if use_sudo:
                    conn.sudo(f"rm -rf {result['upload_remote']}", hide=True)
                else:
                    conn.run(f"rm -rf {result['upload_remote']}", hide=True)
            except:
                pass
    finally:
        if 'conn' in locals() and conn.is_connected:
            conn.close()
        
        result["thread_end_time"] = datetime.now()
        result["thread_time_cost"] = (result["thread_end_time"] - result["thread_start_time"]).total_seconds()
    
    return result

def download_file_or_dir(node_info: Dict[str, Any], args: Any, 
                        use_rsync: bool, use_sudo: bool = False) -> Dict[str, Any]:
    """从远程节点下载文件或目录"""
    thread_start_time = datetime.now()
    result = {
        "ip": node_info.get("ip"),
        "connect_bool": None,
        "connect_str": None,
        "usd_rsync": None,
        "transfer_stdout": None,
        "transfer_stderr": None,
        "stdout_match_error_str": None,
        "transfer_error_str": None,
        "exit_bool": None,
        "exit_status": None,
        "exit_str": None,
        "result_category": None,
        "upload_local": None,
        "upload_remote": None,
        "download_loacl": args.p,
        "download_remote": args.d,
        "thread_start_time": thread_start_time,
        "thread_end_time": None,
        "thread_time_cost": 0.0,
        "port": node_info.get("port"),
        "user": node_info.get("user"),
        "password": node_info.get("password"),
        "connect_timeout": 10,
        "transfer_timeout": args.t,
    }
    
    try:
        # 建立连接
        config = Config(overrides={'sudo': {'password': node_info.get("password")}})
        conn = Connection(
            host=node_info["ip"],
            port=node_info["port"],
            user=node_info["user"],
            connect_kwargs={"password": node_info["password"]},
            config=config
        )
        
        try:
            conn.open()
            result["connect_bool"] = True
            result["connect_str"] = "连接成功"
        except Exception as e:
            result["connect_bool"] = False
            result["connect_str"] = str(e)
            raise
        
        # 估算远程文件大小
        try:
            if use_sudo:
                size_cmd = f"sudo du -sb {args.d} | cut -f1"
            else:
                size_cmd = f"du -sb {args.d} | cut -f1"
            size_result = conn.run(size_cmd, hide=True)
            total_size = int(size_result.stdout.strip())
        except:
            total_size = 1024 * 1024  # 默认1MB
        
        # 优先使用rsync
        if use_rsync and check_remote_rsync(conn):
            result["usd_rsync"] = True
            with create_progress_bar(f"下载 {node_info['ip']}", total_size, 0) as pbar:
                rsync_download(args.d, args.p, node_info, pbar, result, use_sudo)
        else:
            result["usd_rsync"] = False
            with create_progress_bar(f"下载 {node_info['ip']}", total_size, 0) as pbar:
                sftp_download(conn, args.d, args.p, pbar, total_size)
        
        result["exit_bool"] = True
        result["exit_str"] = "传输成功"
        result["result_category"] = "传输成功"
        
    except Exception as e:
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
    finally:
        if 'conn' in locals() and conn.is_connected:
            conn.close()
        
        result["thread_end_time"] = datetime.now()
        result["thread_time_cost"] = (result["thread_end_time"] - result["thread_start_time"]).total_seconds()
    
    return result

def execute_transfer(nodesinfos: List[Dict[str, Any]], args: Any, use_sudo: bool = False) -> List[Dict[str, Any]]:
    """主执行函数"""
    register_interrupt_handler()
    
    # 检查是否安装了rsync
    use_rsync = check_rsync_available()
    
    results = []
    
    # 创建节点进度条
    with create_progress_bar("节点完成进度", len(nodesinfos), 1) as node_pbar:
        for node_info in nodesinfos:
            if interrupted:
                break
                
            try:
                if hasattr(args, 'u') and args.u:
                    result = upload_file_or_dir(node_info, args, use_rsync, use_sudo)
                elif hasattr(args, 'd') and args.d:
                    result = download_file_or_dir(node_info, args, use_rsync, use_sudo)
                else:
                    raise ValueError("必须指定上传(-u)或下载(-d)参数")
                
                results.append(result)
                node_pbar.update(1)
                node_pbar.set_postfix(ip=node_info["ip"], status="完成" if result["exit_bool"] else "失败")
            except Exception as e:
                node_pbar.update(1)
                node_pbar.set_postfix(ip=node_info["ip"], status="错误")
                continue
    
    return results

def __init__():
    """初始化函数"""
    from src.core import parse_args
    args = parse_args()

    args.u = "D:/Desktop/python/sshexec_async/test.txt"
    args.p = "/tmp/"
    args.t = 10

    nodesinfos = [
        {
            "ip": "192.168.31.230",
            "port": 10022,
            "user": "root",
            "password": "Dm3r*ysy4g"
        },
        {
            "ip": "192.168.31.230",
            "port": 10022,
            "user": "jx_zyc",
            "password": "Dm3r*ysy4g"
        }
    ]

    results = execute_transfer(nodesinfos, args, use_sudo=True)
    print(results)

if __name__ == "__main__":
    __init__()