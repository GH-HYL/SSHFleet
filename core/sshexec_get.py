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
        
    def set_completed(self):
        """标记任务完成，计算耗时"""
        self.end_time = datetime.now()
        self.duration = self.end_time - self.start_time


class Downloader:
    def __init__(self, remote_path, nodes, conn_timeout=DEFAULT_CONN_TIMEOUT, download_timeout=DOWNLOAD_TIMEOUT):
        import base64
        from core.sshexec_config import (DEFAULT_IP_PORT, DEFAULT_USER, DEFAULT_PASSWORD)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.remote_path = remote_path
        self.nodes = []
        
        for node in nodes:
            if not isinstance(node, (tuple, list)) or len(node) < 4:
                raise ValueError(f"无效的节点格式，应为(ip, port, user, pwd)元组，实际得到: {node}")
            
            ip = str(node[0]).strip()
            port = node[1] 
            user = str(node[2]).strip() if len(node) > 2 else ''
            pwd = str(node[3]).strip() if len(node) > 3 else ''
            
            port_str = str(port).strip() if port is not None else ''
            if not port_str:
                if not DEFAULT_IP_PORT:
                    raise ValueError(f"节点 {ip} 端口为空且未配置默认端口")
                port_str = str(DEFAULT_IP_PORT).strip()
            
            if not user:
                if not DEFAULT_USER:
                    raise ValueError(f"节点 {ip} 用户名为空且未配置默认用户")
                user = str(DEFAULT_USER).strip()
                
            if not pwd:
                if not DEFAULT_PASSWORD:
                    raise ValueError(f"节点 {ip} 密码为空且未配置默认密码")
                try:
                    pwd = base64.b64decode(DEFAULT_PASSWORD.encode()).decode('utf-8')
                except Exception as e:
                    raise ValueError(f"默认密码BASE64解码失败: {str(e)}")
            
            try:
                port_int = int(port_str)
                if not (1 <= port_int <= 65535):
                    raise ValueError(f"端口值 {port_int} 超出范围(1-65535)")
            except ValueError:
                raise ValueError(f"端口 '{port_str}' 不是有效数字")
            
            self.nodes.append((ip, port_int, user, pwd))
            
        self.conn_timeout = conn_timeout
        self.download_timeout = download_timeout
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
        """连接SSH服务器，返回SSH客户端和错误信息"""
        import subprocess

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
                try:
                    sock.connect((ip, int(port)))
                except (socket.timeout, socket.error) as e:
                    error_msg = f"连接错误: {str(e)}"
                    if hasattr(e, 'winerror') and e.winerror == 10038:
                        error_msg = "Windows套接字错误 (10038)"
                    return None, error_msg
                
                try:
                    client.connect(
                        ip, int(port),
                        username=user, password=pwd,
                        timeout=self.conn_timeout,
                        banner_timeout=self.conn_timeout,
                        sock=sock
                    )
                except Exception as e:
                    sock.close()
                    raise
            
            with self.client_lock:
                self.active_clients.append(client)
            return client, None
            
        except paramiko.AuthenticationException as e:
            print(f"[DEBUG] 认证失败: {str(e)}")
            test_cmd = ["sshpass", "-p", pwd, "ssh", "-p", str(port), 
                    "-o", "PreferredAuthentications=password",
                    "-o", "StrictHostKeyChecking=no",
                    f"{user}@{ip}", "echo test"]
                    
            test_proc = subprocess.run(test_cmd, 
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE)
            
            if "Permission denied" in test_proc.stderr.decode():
                return None, "认证失败：密码正确但服务器可能禁止了密码认证（检查PasswordAuthentication）"
            return None, "用户名/密码错误"
        except paramiko.SSHException as e:
            print(f"[DEBUG] SSH协议错误: {str(e)}")
            return None, f"SSH协议错误: {str(e)}"
        except Exception as e:
            print(f"[DEBUG] 连接错误: {str(e)}")
            return None, f"连接错误: {str(e)}"


    def check_rsync_available(self):
        import subprocess
        try:
            rsync_check = subprocess.run(
                ["rsync", "--version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=5
            )
            if rsync_check.returncode != 0:
                return False
            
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
        """完全非交互式rsync下载实现"""
        import subprocess
        import tempfile
        import shutil
        
        temp_dir = tempfile.mkdtemp()
        control_path = os.path.join(temp_dir, f"ssh_mux_{ip}_{port}")
        
        try:
            try:
                ssh = paramiko.SSHClient()
                ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                ssh.connect(ip, port=port, username=user, password=pwd, 
                        timeout=self.conn_timeout, banner_timeout=self.conn_timeout)
                ssh.close()
            except paramiko.AuthenticationException:
                return False, "认证失败：密码错误（paramiko验证失败）"
            except Exception as e:
                print(f"[WARN] Paramiko预验证失败: {str(e)}")
                
            rsync_cmd = [
                "sshpass", "-p", pwd,
                "rsync", "-avz",
                "--rsh", f"ssh -p {port} -o StrictHostKeyChecking=no",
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
            
            if rsync_proc.returncode == 0:
                return True, None
            else:
                error_msg = rsync_proc.stderr.decode().strip()
                if "Permission denied" in error_msg:
                    test_cmd = ["sshpass", "-p", pwd, "ssh", "-p", str(port), 
                            "-o", "PreferredAuthentications=password",
                            "-o", "StrictHostKeyChecking=no",
                            f"{user}@{ip}", "echo test"]
                            
                    test_proc = subprocess.run(test_cmd, 
                                            stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE)
                    
                    if test_proc.returncode != 0:
                        return False, "服务器可能禁止了密码认证，请检查sshd_config中的PasswordAuthentication设置"
                    
                return False, f"rsync失败: {error_msg}"

        except subprocess.TimeoutExpired:
            return False, f"操作超时（>{self.download_timeout}秒）"
        except Exception as e:
            return False, f"系统错误: {str(e)}"
        finally:
            try:
                shutil.rmtree(temp_dir)
            except:
                pass



    def download_file(self, sftp, remote_path, local_path, ip, port, user, pwd):
        if self.use_rsync:
            print(f"正在使用 rsync 下载文件: {remote_path} ")
            success, error = self.download_with_rsync(remote_path, local_path, ip, port, user, pwd)
            if not success and "No such file or directory" in error:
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
        result = DownloadResult()
        
        try:
            if self.shutdown_event.is_set():
                result.error_type = "user_abort"
                result.status = "用户终止操作"
                result.set_completed()  
                return result, ip
                
            if self.use_rsync:
                file_ext = os.path.splitext(self.remote_path)[1]
                file_name = os.path.splitext(os.path.basename(self.remote_path))[0]
                local_path = os.path.join(self.download_dir, f"{file_name}_{ip}{file_ext}")
                
                os.makedirs(os.path.dirname(local_path), exist_ok=True)
                
                success, error = self.download_with_rsync(
                    self.remote_path, local_path, ip, port, user, pwd
                )
                
                if success:
                    result.success = True
                    result.status = f"文件下载成功: {self.remote_path}"
                    result.files_downloaded.append({
                        'remote': self.remote_path,
                        'local': local_path,
                        'size': os.path.getsize(local_path) if os.path.exists(local_path) else 0
                    })
                    result.set_completed()
                    return result, ip
                elif "认证失败" in error:
                    result.error_type = "authentication_failed"
                    result.status = error
                    result.set_completed()
                    return result, ip
            
            client, error = self.connect_ssh(ip, port, user, pwd)
            if not client:
                result.error_type = "connection_error"
                result.status = error
                result.set_completed()
                return result, ip
            
            try:
                sftp = client.open_sftp()
                file_ext = os.path.splitext(self.remote_path)[1]
                file_name = os.path.splitext(os.path.basename(self.remote_path))[0]
                local_path = os.path.join(self.download_dir, f"{file_name}_{ip}{file_ext}")
                
                os.makedirs(os.path.dirname(local_path), exist_ok=True)
                
                try:
                    remote_stat = sftp.stat(self.remote_path)
                    if remote_stat.st_uid == 0 and remote_stat.st_mode & 0o77 != 0:
                        warning_msg = f"警告: {ip} 下载root文件 {self.remote_path} (权限:{oct(remote_stat.st_mode)})"
                        self.log(warning_msg, level="warning")
                    
                    sftp.get(self.remote_path, local_path)
                    result.success = True
                    result.status = f"文件下载成功: {self.remote_path}"
                    result.files_downloaded.append({
                        'remote': self.remote_path,
                        'local': local_path,
                        'size': os.path.getsize(local_path)
                    })
                except FileNotFoundError:
                    result.error_type = "file_not_found"
                    result.status = f"远程路径不存在: {self.remote_path}"
                except Exception as e:
                    result.error_type = "download_error"
                    result.status = f"文件下载失败: {str(e)}"
                    
            except Exception as e:
                result.error_type = "unknown_error"
                result.status = f"未知错误: {str(e)}"
                traceback.print_exc()
            finally:
                result.set_completed()
                try:
                    sftp.close()
                except:
                    pass
                try:
                    client.close()
                except:
                    pass
                with self.client_lock:
                    if client in self.active_clients:
                        self.active_clients.remove(client)
                        
        except Exception as e:
            result.error_type = "process_error"
            result.status = f"处理节点时出错: {str(e)}"
            result.set_completed()
            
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
        if results and results[0].duration is not None:
            print(f"总耗时: {COLOR_CYAN}{(datetime.now() - results[0].start_time).total_seconds():.2f}{COLOR_RESET}秒\n")
        
    def generate_report(self, results, success_count, failure_count):
                
        try:            
            with open(self.report_path, "a", encoding="utf-8") as f:
                f.write(f"{'='*40} 下载报告 {'='*40}\n")
                f.write(f"远程路径: {self.remote_path}\n")
                f.write(f"下载目录: {self.download_dir}\n")
                
                if results:
                    start_time = results[0].start_time.strftime('%Y-%m-%d %H:%M:%S')
                    f.write(f"开始时间: {start_time}\n")
                
                f.write(f"结束时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"节点总数: {len(results)}\n")
                f.write(f"成功: {success_count} | 失败: {failure_count}\n\n")

                durations = []
                for result in results:
                    if hasattr(result, 'duration') and result.duration is not None:
                        durations.append(result.duration.total_seconds())
                
                if durations:
                    avg_duration = sum(durations) / len(durations)
                    f.write(f"平均耗时: {avg_duration:.2f}秒 (最快: {min(durations):.2f}秒, 最慢: {max(durations):.2f}秒)\n\n")
                    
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
        except Exception as e:
            print(f"生成报告时出错: {str(e)}")
            raise