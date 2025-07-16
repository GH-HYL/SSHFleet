# -*- coding: utf-8 -*-

import os
import sys
import stat
import paramiko
import socket
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from core.sshexec_config import ( COLOR_GREEN, COLOR_RED, COLOR_CYAN, COLOR_YELLOW, COLOR_RESET, DEFAULT_CONN_TIMEOUT, DOWNLOAD_TIMEOUT)


class DownloadResult:
    def __init__(self):
        self.start_time = datetime.now()
        self.end_time = None
        self.duration = None
        self.success = False
        self.error_type = None
        self.status = ""
        self.files_downloaded = []
        self.files_failed = []
        self.dirs_created = []
        self.download_timeout = DOWNLOAD_TIMEOUT


class Downloader:
    def __init__(self, remote_path, nodes, conn_timeout=DEFAULT_CONN_TIMEOUT, download_timeout=DOWNLOAD_TIMEOUT):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.remote_path = remote_path
        self.nodes = nodes
        self.conn_timeout = conn_timeout
        self.download_timeout = DOWNLOAD_TIMEOUT
        self.shutdown_event = threading.Event()
        self.active_clients = []
        self.client_lock = threading.Lock()
        self.use_rsync = self.check_rsync_available() 
        self.report_dir = os.path.join("historys", f"download_report_{timestamp}")
        self.report_path = os.path.join(self.report_dir, "download_report.txt")
        self.download_dir = os.path.join(self.report_dir, "downloads")


    def log(self, message, level="info"):
        """同时输出到屏幕和日志文件"""
        colors = {"info": COLOR_CYAN, "warning": COLOR_YELLOW, "error": COLOR_RED}
        print(f"{colors.get(level, COLOR_RESET)}[{level.upper()}] {message}{COLOR_RESET}")
        
        if level in ("warning", "error"):
            try:
                with open(self.report_path, "a", encoding="utf-8") as f:
                    f.write(f"[{level.upper()}] {message}\n")
            except Exception as e:
                print(f"{COLOR_RED}日志写入失败: {str(e)}{COLOR_RESET}")


    def is_windows(self):
        return sys.platform.startswith('win')

    def connect_ssh(self, ip, port, user, pwd):
        if self.shutdown_event.is_set():
            return None, "用户终止操作"

        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        try:
            if self.is_windows():
                client.connect(
                    ip, int(port),
                    username=user, password=pwd,
                    timeout=self.conn_timeout,
                    banner_timeout=self.conn_timeout,
                    allow_agent=False,
                    look_for_keys=False
                )
            else:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(self.conn_timeout)
                sock.connect((ip, int(port)))
                
                client.connect(
                    ip, int(port),
                    username=user, password=pwd,
                    timeout=self.conn_timeout,
                    banner_timeout=self.conn_timeout,
                    sock=sock
                )
            
            with self.client_lock:
                self.active_clients.append(client)
            return client, None
        except (socket.timeout, socket.error) as e:
            error_msg = f"连接错误: {str(e)}"
            if hasattr(e, 'winerror') and e.winerror == 10038:
                error_msg = "Windows套接字错误 (10038)"
            return None, error_msg
        except paramiko.AuthenticationException:
            return None, "用户名/密码错误"
        except paramiko.SSHException as e:
            return None, f"SSH协议错误: {str(e)}"
        except Exception as e:
            return None, f"连接错误: {str(e)}"

    def check_rsync_available(self):
        import subprocess
        try:
            # 检查rsync命令
            rsync_check = subprocess.run(
                ["rsync", "--version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=5
            )
            if rsync_check.returncode != 0:
                return False
            
            # 检查SSH相关命令
            ssh_check = subprocess.run(
                ["ssh", "-V"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=5
            )
            return ssh_check.returncode == 0
        except Exception:
            return False

    def download_with_rsync(self, remote_path, local_path, ip, port, user, pwd):
        """基于SSH连接的rsync下载实现"""
        try:
            # 使用paramiko建立的连接通道
            transport = paramiko.Transport((ip, port))
            transport.connect(username=user, password=pwd)
            
            # 获取临时目录路径（跨平台）
            temp_dir = os.environ.get('TEMP', '/tmp')
            control_path = os.path.join(temp_dir, f"ssh_mux_{ip}_{port}")
            
            # 建立SSH控制主连接
            ssh_cmd = [
                "ssh", "-N", "-f",
                "-M", "-S", control_path,
                "-p", str(port),
                f"{user}@{ip}"
            ]
            
            # 执行SSH主连接
            import subprocess
            ssh_proc = subprocess.run(
                ssh_cmd,
                input=f"{pwd}\n",
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.conn_timeout
            )
            
            if ssh_proc.returncode != 0:
                return False, f"SSH主连接建立失败: {ssh_proc.stderr.strip()}"
            
            # 执行rsync命令
            rsync_cmd = [
                "rsync", "-avz",
                "--rsh", f"ssh -S {control_path}",
                "--timeout", str(self.download_timeout),
                f"{user}@{ip}:{remote_path}",
                local_path
            ]
            
            rsync_proc = subprocess.run(
                rsync_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.download_timeout
            )
            
            # 关闭SSH主连接
            close_cmd = ["ssh", "-S", control_path, "-O", "exit", f"{user}@{ip}"]
            subprocess.run(close_cmd, timeout=5)
            
            if rsync_proc.returncode != 0:
                return False, f"rsync失败: {rsync_proc.stderr.strip()}"
                
            return True, None

        except subprocess.TimeoutExpired:
            return False, f"操作超时（>{self.download_timeout}秒）"
        except Exception as e:
            return False, f"系统错误: {str(e)}"
        finally:
            try:
                transport.close()
            except:
                pass


    def _check_sshpass_available(self):
        """检查sshpass是否可用"""
        try:
            import subprocess
            result = subprocess.run(
                ["sshpass", "-V"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=5
            )
            return result.returncode == 0
        except:
            return False     
            
    def download_file(self, sftp, remote_path, local_path, ip, port, user, pwd):
        if self.use_rsync:
            print(f"正在使用 rsync 下载文件: {remote_path} ")
            success, error = self.download_with_rsync(remote_path, local_path, ip, port, user, pwd)
            if not success and "No such file or directory" in error:
                # 如果是路径问题，回退到SFTP尝试
                print(f"{COLOR_YELLOW}rsync失败，尝试SFTP: {error}{COLOR_RESET}")
                self.use_rsync = False
                return self.download_file(sftp, remote_path, local_path, ip, port, user, pwd)
            return success, error
        else:
            print(f"正在使用 SFTP 下载文件: {remote_path}")
            try:
                remote_attr = sftp.stat(remote_path)
                if remote_attr.st_uid == 0 and remote_attr.st_mode & 0o77 != 0:
                    warning_msg = f"警告: {ip} 下载root文件 {remote_path} (权限:{oct(remote_attr.st_mode)})"
                    self.log(warning_msg, level="warning") 

                if not os.path.exists(os.path.dirname(local_path)):
                    os.makedirs(os.path.dirname(local_path), exist_ok=True)
                    
                sftp.get(remote_path, local_path)
                return True, None
            except Exception as e:
                return False, f"文件下载失败: {str(e)}"

    def is_sftp_directory(self, sftp, path):
        try:
            return stat.S_ISDIR(sftp.stat(path).st_mode)
        except:
            return False

    def process_node(self, node):
        """处理单个节点的下载任务"""
        ip, port, user, pwd = node

        if not pwd:
            result = DownloadResult()
            result.error_type = "empty_password"
            result.status = "密码为空"
            return result, ip
        
        result = DownloadResult()
        
        if self.shutdown_event.is_set():
            result.error_type = "user_abort"
            result.status = "用户终止操作"
            return result, ip
            
        client, error = self.connect_ssh(ip, port, user, pwd)
        if not client:
            result.error_type = "connection_error"
            result.status = error
            return result, ip
        
        try:
            # 定义本地路径（在两种下载方式前定义）
            file_ext = os.path.splitext(self.remote_path)[1]
            file_name = os.path.splitext(os.path.basename(self.remote_path))[0]
            local_path = os.path.join(self.download_dir, f"{file_name}_{ip}{file_ext}")

            # 确保本地目录存在
            os.makedirs(os.path.dirname(local_path), exist_ok=True)

            if self.use_rsync:
                print(f"正在使用 rsync 下载文件: {self.remote_path} 到 {local_path}")
                success, error = self.download_with_rsync(
                    self.remote_path, local_path, ip, port, user, pwd
                )
            else:
                print(f"正在使用 SFTP 下载文件: {self.remote_path} 到 {local_path}")
                sftp = client.open_sftp()
                try:
                    remote_stat = sftp.stat(self.remote_path)
                    if remote_stat.st_uid == 0 and remote_stat.st_mode & 0o77 != 0:
                        warning_msg = f"警告: {ip} 下载root文件 {self.remote_path} (权限:{oct(remote_stat.st_mode)})"
                        self.log(warning_msg, level="warning")
                    
                    sftp.get(self.remote_path, local_path)
                    success, error = True, None
                except FileNotFoundError:
                    success, error = False, f"远程路径不存在: {self.remote_path}"
                except Exception as e:
                    success, error = False, f"文件下载失败: {str(e)}"
                finally:
                    sftp.close()

            if success:
                result.success = True
                result.status = f"文件下载成功: {self.remote_path}"
                result.files_downloaded.append({
                    'remote': self.remote_path,
                    'local': local_path,
                    'size': os.path.getsize(local_path) if os.path.exists(local_path) else 0
                })
            else:
                result.error_type = "download_error"
                result.status = error
                
        except Exception as e:
            result.error_type = "unknown_error"
            result.status = f"未知错误: {str(e)}"
            traceback.print_exc()
        finally:
            result.end_time = datetime.now()
            result.duration = result.end_time - result.start_time
            try:
                client.close()
            except:
                pass
            with self.client_lock:
                if client in self.active_clients:
                    self.active_clients.remove(client)
                    
        return result, ip


    def download_all(self, max_workers=5):
        
        print(f"\n{COLOR_CYAN}配置信息确认{COLOR_RESET}")
        print(f"远程路径: {COLOR_YELLOW}{self.remote_path}{COLOR_RESET}")
        print(f"下载目录: {COLOR_YELLOW}{self.download_dir}{COLOR_RESET}")
        print(f"节点数量: {COLOR_CYAN}{len(self.nodes)}{COLOR_RESET}")

        self.download_dir = os.path.abspath(self.download_dir)
        try:
            user_input = input("\n是否确认执行？(y/n) ").lower()
            if user_input != 'y':
                print("操作已被用户取消")
                sys.exit(0)

            os.makedirs(self.download_dir, exist_ok=True)
            os.makedirs(self.report_dir, exist_ok=True)
            
            print(f"下载开始\n")

            with open(self.report_path, "a", encoding="utf-8") as f:
                f.write("下载开始\n")  
                
        except Exception as e:
            print(f"创建报告文件失败: {e}")
            sys.exit(1)
        
        results = []
        success_count = 0
        failure_count = 0
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(self.process_node, node): node for node in self.nodes}
            
            for future in as_completed(futures):
                if self.shutdown_event.is_set():
                    executor.shutdown(wait=False)
                    break
                    
                node = futures[future]
                try:
                    result, ip = future.result()
                    results.append(result)
                    
                    if result.success:
                        success_count += 1
                        status_color = COLOR_GREEN
                    else:
                        failure_count += 1
                        status_color = COLOR_RED
                        
                    print(f"【{ip}】{status_color}{result.status}{COLOR_RESET}")
                    
                except Exception as e:
                    print(f"节点处理异常: {str(e)}")
                    traceback.print_exc()
        
        self.generate_report(results, success_count, failure_count)
    
        print(f"成功: {COLOR_GREEN}{success_count}{COLOR_RESET} | 失败: {COLOR_RED}{failure_count}{COLOR_RESET}")
        print(f"总耗时: {COLOR_CYAN}{(datetime.now() - results[0].start_time).total_seconds():.2f}{COLOR_RESET}秒\n")
        
    def generate_report(self, results, success_count, failure_count):
                
        with open(self.report_path, "a", encoding="utf-8") as f:
            f.write(f"{'='*40} 下载报告 {'='*40}\n")
            f.write(f"远程路径: {self.remote_path}\n")
            f.write(f"下载目录: {self.download_dir}\n")
            
            f.write(f"开始时间: {results[0].start_time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"结束时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"节点总数: {len(results)}\n")
            f.write(f"成功: {success_count} | 失败: {failure_count}\n\n")

            f.write(f"{'='*40} 警告信息 {'='*40}\n")
            for result in results:
                if hasattr(result, 'warnings') and result.warnings:
                    for warning in result.warnings:
                        f.write(f"{warning}\n")
            f.write("\n")
            
            f.write(f"{'='*40} 成功下载 {'='*40}\n")
            for result in results:
                if result.success:
                    f.write(f"节点: {result.files_downloaded[0]['local'].split('_')[-1]}\n")
                    f.write(f"状态: {result.status}\n")
                    
                    if hasattr(result, 'dirs_created') and result.dirs_created:
                        f.write(f"创建的目录: {result.dirs_created[0]}\n")
                    
                    for file_info in result.files_downloaded:
                        f.write(f"  - 远程: {file_info['remote']}\n")
                        f.write(f"    本地: {file_info['local']}\n")
                        f.write(f"    大小: {file_info['size']} 字节\n")
                    f.write("\n")
            
            f.write(f"{'='*40} 失败详情 {'='*40}\n")
            for result in results:
                if not result.success:
                    ip = "未知"
                    if result.files_downloaded:
                        ip = result.files_downloaded[0]['local'].split('_')[-1]
                    elif result.dirs_created:
                        ip = result.dirs_created[0].split('_')[-1]
                        
                    f.write(f"节点: {ip}\n")
                    f.write(f"错误类型: {result.error_type}\n")
                    f.write(f"错误信息: {result.status}\n")
                    f.write(f"耗时: {result.duration.total_seconds():.2f}秒\n\n")
                    if hasattr(result, 'traceback'):
                        f.write("\n错误追踪:\n")
                        f.write(result.traceback)
                        
                    f.write("\n")
            f.write(f"{'='*40} 统计信息 {'='*40}\n")
            f.write(f"总文件数: {sum(len(r.files_downloaded) for r in results)}\n")
            f.write(f"总目录数: {sum(len(r.dirs_created) for r in results if hasattr(r, 'dirs_created'))}\n")
        
        print(f"\n下载报告已保存至：{COLOR_GREEN}{self.report_path}{COLOR_RESET}")