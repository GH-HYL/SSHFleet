import os
import paramiko
import subprocess
from datetime import datetime
from tqdm import tqdm
from typing import List, Dict, Any, Tuple  
import re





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
        total=total,        # 总字节数，用于计算进度，调用时传入了文件（夹）的总字节数
        desc=desc,          # 进度条的描述信息
        position=position,  # 进度条位置，调用时赋值0，指定进度条位置（用于多个进度条）
        unit="B",           # 进度条单位，字节
        unit_scale=True,    # 自动缩放单位，如1024B->1KB
        unit_divisor=1024,  # 单位除数，用于缩放单位，如1024B->1KB
        leave=True,         # 上传完成后是否保留进度条
        colour='green',      # 进度条颜色
        # 进度条格式，{l_bar}左边部分（描述+百分比），{bar}进度条本身，{r_bar}- 右边部分（数值+时间）,
        # {n_fmt}当前数值格式化，{total_fmt}总值格式化，{elapsed}已用时间，{remaining}预计剩余时间，{desc}进度条的描述信息,{rate_fmt}速率
        bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}] {desc}"  
    )

def sftp_upload_with_progress(sftp, local_path: str, remote_path: str, progress_bar: tqdm) -> None:
    """使用SFTP上传文件并显示进度"""
    if os.path.isdir(local_path):
        # 上传目录
        for root, dirs, files in os.walk(local_path):
            remote_dir = root.replace(local_path, remote_path).replace('\\', '/')
            try:
                sftp.mkdir(remote_dir)
            except IOError:
                pass  # 目录可能已存在
            
            for file in files:
                local_file = os.path.join(root, file)
                remote_file = os.path.join(remote_dir, file).replace('\\', '/')
                
                # 检查远程文件是否已存在
                try:
                    sftp.stat(remote_file)
                    raise Exception(f"目标文件已存在: {remote_file}")
                except IOError:
                    pass  # 文件不存在，可以继续上传
                
                # 上传文件
                file_size = os.path.getsize(local_file)
                with open(local_file, 'rb') as f:
                    with sftp.file(remote_file, 'wb') as remote_f:
                        while True:
                            data = f.read(32768)
                            if not data:
                                break
                            remote_f.write(data)
                            progress_bar.update(len(data))
    else:
        # 上传单个文件
        file_name = os.path.basename(local_path)
        remote_file_path = os.path.join(remote_path, file_name).replace('\\', '/')
        
        # 检查远程文件是否已存在
        try:
            sftp.stat(remote_file_path)
            raise Exception(f"目标文件已存在: {remote_file_path}")
        except IOError:
            pass  # 文件不存在，可以继续上传
        
        file_size = os.path.getsize(local_path)
        with open(local_path, 'rb') as f:
            with sftp.file(remote_file_path, 'wb') as remote_f:
                while True:
                    data = f.read(32768)
                    if not data:
                        break
                    remote_f.write(data)
                    progress_bar.update(len(data))

def sftp_download_with_progress(sftp, remote_path: str, local_path: str, ip: str, progress_bar: tqdm) -> None:
    """使用SFTP下载文件并显示进度"""
    def process_item(remote_item, local_item):
        try:
            attrs = sftp.stat(remote_item)
            if attrs.st_mode & 0o170000 == 0o120000:  # 符号链接
                link_target = sftp.readlink(remote_item)
                os.symlink(link_target, local_item)
                progress_bar.update(1)  # 符号链接计为1个单位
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
                            data = remote_f.read(32768)
                            if not data:
                                break
                            local_f.write(data)
                            progress_bar.update(len(data))
        except Exception as e:
            raise e
    
    # 重命名文件/文件夹
    base_name = os.path.basename(remote_path.rstrip('/'))
    renamed_local_path = f"{base_name}_{ip}"
    final_local_path = os.path.join(local_path, renamed_local_path)
    
    process_item(remote_path, final_local_path)


def rsync_upload(local_path: str, remote_path: str, node_info: Dict[str, Any], progress_bar: tqdm) -> Tuple[str, str, bool]:
    """使用rsync上传文件，返回所有输出内容"""
    user_host = f"{node_info['user']}@{node_info['ip']}"
    port = node_info['port']
    
    # 构建rsync命令
    cmd = [
        "rsync",
        "-avz",
        "--progress",
        "-e", f"ssh -p {port} -o StrictHostKeyChecking=no",
        local_path,
        f"{user_host}:{remote_path}"
    ]
    
    # 执行rsync命令并捕获输出（stderr重定向到stdout）
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    
    # 收集所有输出
    all_output_lines = []
    
    match_error = []

    # 解析rsync输出更新进度条
    while True:
        line = process.stdout.readline() if process.stdout else ""
        if not line and process.poll() is not None:
            break
        
        all_output_lines.append(line)  # 收集所有输出内容
        
        # if line.strip() and '%' in line:
        #     try:
        #         # 分割行内容，提取百分比
        #         parts = line.split()
        #         for part in parts:
        #             # if '%' in part:
        #             #     percent = int(part.replace('%', ''))
        #             #     progress_bar.update(percent - progress_bar.n)

        #             # 检查是否有足够的部分，且第二个部分包含%
        #             if len(parts) >= 2 and '%' in parts[1]:
        #                 percent = int(parts[1].replace('%', ''))
        #                 progress_bar.update(percent - progress_bar.n)
        #                 break
        #     except (ValueError, IndexError):
        #         # 可以添加日志记录错误，但不要中断流程
        #         pass
        try:
            match = re.search(r'(\d+)%', line)
            if match:
                percent = int(match.group(1))
                progress_bar.update(percent - progress_bar.n)
        except (ValueError, IndexError) as e:
            # 可以添加日志记录错误，但不要中断流程
            match_error.append(f"rsync上传失败 (返回码: {process.returncode}): {line}:异常信息{e}")
            pass

    # 等待进程完全结束并获取返回码
    process.wait()
    all_output = ''.join(all_output_lines)
    match_error_str = '\n'.join(match_error)

    if process.returncode != 0:
        exit_bool = False
        raise Exception(f"rsync上传失败 (返回码: {process.returncode}): {all_output}")
    else:
        exit_bool = True


    return all_output, match_error_str, exit_bool


def rsync_download(remote_path: str, local_path: str, node_info: Dict[str, Any], progress_bar: tqdm) -> None:
    """使用rsync下载文件"""
    user_host = f"{node_info['user']}@{node_info['ip']}"
    port = node_info['port']
    
    # 重命名文件/文件夹
    base_name = os.path.basename(remote_path.rstrip('/'))
    renamed_local_path = f"{base_name}_{node_info['ip']}"
    final_local_path = os.path.join(local_path, renamed_local_path)
    
    # 构建rsync命令
    cmd = [
        "rsync",
        "-avz",
        "--progress",
        "--no-links",  # 不跟随符号链接
        "-e", f"ssh -p {port} -o StrictHostKeyChecking=no",
        f"{user_host}:{remote_path}",
        final_local_path
    ]
    
    # 执行rsync命令并捕获输出
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    
    # 解析rsync输出更新进度条
    while True:
        line = process.stdout.readline()
        if not line and process.poll() is not None:
            break
        
        if line.strip():
            # 简单的进度解析
            if line.endswith('%'):
                try:
                    percent = int(line.split()[-1].replace('%', ''))
                    progress_bar.update(percent - progress_bar.n)
                except:
                    pass
    
    # 检查执行结果
    if process.returncode != 0:
        raise Exception(f"rsync下载失败: {process.stderr.read()}")

def upload_file_or_dir(node_info: Dict[str, Any], args, use_rsync: bool) -> Dict[str, Any]:
    """上传文件或目录到远程节点"""
    thread_start_time = datetime.now()
    result = {
        "ip": node_info.get("ip"),
        "connect_bool": None,
        "connect_str": None,
        "transfer_stdout": None,
        "match_error_str": None,
        "exit_bool": None,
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
        # 创建SSH客户端实例
        ssh = paramiko.SSHClient()
        # 设置主机密钥策略 - 自动添加未知主机到本地known_hosts
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            # 建立SSH连接
            ssh.connect(
                hostname=node_info["ip"],
                port=node_info["port"],
                username=node_info["user"],
                password=node_info["password"],
                timeout=10
            )
            # 标记连接成功
            result["connect_bool"] = True
        except Exception as e:
            result["connect_bool"] = False
            result["connect_str"] = str(e)

        if use_rsync:
            # 使用rsync上传
            total_size = calculate_total_size(args.u)
            try:
                with create_progress_bar(f"上传 {node_info['ip']}", total_size, 0) as pbar:
                    result["transfer_stdout"] ,result["match_error_str"], result["exit_bool"] = rsync_upload(args.u, args.p, node_info, pbar)
            except Exception as e:
                result["exit_bool"] = False
                result["exit_str"] = str(e)
        else:
            # 使用SFTP上传
            sftp = ssh.open_sftp()
            total_size = calculate_total_size(args.u)
            with create_progress_bar(f"上传 {node_info['ip']}", total_size, 0) as pbar:
                sftp_upload_with_progress(sftp, args.u, args.p, pbar)
            sftp.close()
        
        result["exit_bool"] = True
        
    except Exception as e:
        result["connect_bool"] = False if result["connect_bool"] is None else result["connect_bool"]
        result["exit_bool"] = False
        result["exit_str"] = str(e)
        if result["connect_bool"]:
            result["connect_str"] = str(e)
        else:
            result["connect_str"] = str(e)
    finally:
        if 'ssh' in locals():
            ssh.close()
    
    result["thread_end_time"] = datetime.now()
    result["thread_time_cost"] = (result["thread_end_time"] - result["thread_start_time"]).total_seconds()
    
    return result

def download_file_or_dir(node_info: Dict[str, Any], args, use_rsync: bool) -> Dict[str, Any]:
    """从远程节点下载文件或目录"""
    thread_start_time = datetime.now()
    result = {
        "ip": node_info.get("ip"),
        "connect_bool": None,
        "connect_str": None,
        "exit_bool": None,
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
        if use_rsync:
            # 使用rsync下载
            # 估算远程文件大小（这里简化处理，实际可能需要SSH连接获取）
            estimated_size = 1024 * 1024  # 默认1MB
            with create_progress_bar(f"下载 {node_info['ip']}", estimated_size, 0) as pbar:
                rsync_download(args.d, args.p, node_info, pbar)
            result["connect_bool"] = True
            result["exit_bool"] = True
        else:
            # 使用SFTP下载
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh.connect(
                hostname=node_info["ip"],
                port=node_info["port"],
                username=node_info["user"],
                password=node_info["password"],
                timeout=10
            )
            result["connect_bool"] = True
            
            sftp = ssh.open_sftp()
            
            # 估算远程文件大小
            try:
                total_size = sftp_stat_recursive(sftp, args.d)
            except:
                total_size = 1024 * 1024  # 默认1MB如果无法获取大小
            
            with create_progress_bar(f"下载 {node_info['ip']}", total_size, 0) as pbar:
                sftp_download_with_progress(sftp, args.d, args.p, node_info["ip"], pbar)
            
            sftp.close()
            result["exit_bool"] = True
        
    except Exception as e:
        result["connect_bool"] = False if result["connect_bool"] is None else result["connect_bool"]
        result["exit_bool"] = False
        result["exit_str"] = str(e)
        if result["connect_bool"]:
            result["connect_str"] = str(e)
        else:
            result["connect_str"] = str(e)
    finally:
        if 'ssh' in locals():
            ssh.close()
    
    result["thread_end_time"] = datetime.now()
    result["thread_time_cost"] = (result["thread_end_time"] - result["thread_start_time"]).total_seconds()
    
    return result

def calculate_total_size(path: str) -> int:
    """计算本地文件/目录的总大小"""
    if os.path.isfile(path):
        return os.path.getsize(path)
    elif os.path.isdir(path):
        total_size = 0
        # 使用os.walk()递归遍历目录
        for dirpath, dirnames, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                if not os.path.islink(fp):  # 不计算符号链接
                    total_size += os.path.getsize(fp)
        return total_size
    return 0

def sftp_stat_recursive(sftp, remote_path: str) -> int:
    """递归计算远程文件/目录的总大小"""
    try:
        attrs = sftp.stat(remote_path)
        if attrs.st_mode & 0o40000:  # 目录
            total_size = 0
            for item in sftp.listdir(remote_path):
                item_path = f"{remote_path}/{item}"
                total_size += sftp_stat_recursive(sftp, item_path)
            return total_size
        else:  # 文件
            return attrs.st_size
    except:
        return 0

def execute_transfer(nodesinfos: List[Dict[str, Any]], args: Any) -> List[Dict[str, Any]]:
    """主执行函数"""

    # 检查是否安装了rsync
    use_rsync = check_rsync_available()
    
    # 字典列表声明：用于存放所有节点执行结果
    results = []
    
    # 创建节点进度条
    node_pbar = create_progress_bar("节点完成进度", len(nodesinfos), 1)
    
    try:
        for i, node_info in enumerate(nodesinfos):
            # 检查上传还是下载操作
            if hasattr(args, 'u') and args.u:
                # 上传操作
                result = upload_file_or_dir(node_info, args, use_rsync)
            elif hasattr(args, 'd') and args.d:
                # 下载操作
                result = download_file_or_dir(node_info, args, use_rsync)
            else:
                raise ValueError("必须指定上传(-u)或下载(-d)参数")
            
            results.append(result)
            node_pbar.update(1)
            node_pbar.set_postfix(ip=node_info["ip"], status="完成" if result["exit_bool"] else "失败")
    
    finally:
        node_pbar.close()
    
    return results

def __init__(self):

    from src.core import parse_args
    args = parse_args()

    args.u = True
    args.p = "D:/Desktop/python/sshexec_async/test.txt"
    # args.d = “”
    # args.p = “”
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

    execute_transfer(nodesinfos, args)



