

# 颜色
COLOR_GREEN = "\033[32m"                # 绿色
COLOR_RED = "\033[31m"                  # 红色
COLOR_CYAN = "\033[36m"                 # 青色
COLOR_YELLOW = "\033[33m"               # 黄色
COLOR_RESET = "\033[0m"                 # 重置颜色


class FissionTransmission:
    def __init__(self, nodes, package_path, conn_timeout, upload_timeout):
        self.nodes = nodes
        self.package_path = package_path 
        self.conn_timeout = conn_timeout
        self.upload_timeout = upload_timeout
        self.layer0 = None  # 中心节点（执行脚本的机器）
        self.layer1 = []    # 一级中继节点（5个）
        self.layer2 = []    # 二级中继节点（25个）
        self.layer3 = []    # 三级中继节点（最多625个）
        self.remaining_nodes = []  # 剩余节点
        self.failed_nodes = []
        self.transfer_stats = {
            'success': 0,
            'failed': 0,
            'retries': 0
        }
        self.rsync_available = self.check_rsync_available()
        
    def check_rsync_available(self):
        """检查rsync是否可用"""
        import subprocess
        try:
            rsync_check = subprocess.run(
                ["rsync", "--version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=5
            )
            return rsync_check.returncode == 0
        except Exception:
            return False
    
    def build_fission_layers(self):
        """构建裂变传输层级"""
        if not self.nodes:
            return False
        
        # 按IP排序保证分配一致性
        sorted_nodes = sorted(self.nodes, key=lambda x: tuple(map(int, x[0].split('.'))))
        
        # Layer0是执行脚本的机器（本地）
        self.layer0 = ('127.0.0.1', 0, 'local', '')
        
        # 分配Layer1（5个一级中继节点）
        self.layer1 = sorted_nodes[:5]
        remaining = sorted_nodes[5:]
        
        # 分配Layer2（每个Layer1节点负责5个，共25个）
        layer2_count = min(25, len(remaining))
        self.layer2 = remaining[:layer2_count]
        remaining = remaining[layer2_count:]
        
        # 分配Layer3（每个Layer2节点负责25个，最多625个）
        layer3_count = min(625, len(remaining))
        self.layer3 = remaining[:layer3_count]
        remaining = remaining[layer3_count:]
        
        # 剩余节点
        self.remaining_nodes = remaining
        
        return True
    
    def start_transmission(self):
        """启动裂变传输"""
        if not self.build_fission_layers():
            return False
        
        print(f"\n{COLOR_CYAN}裂变传输层级分配完成{COLOR_RESET}")
        print(f"Layer1 (一级中继): {len(self.layer1)}个节点")
        print(f"Layer2 (二级中继): {len(self.layer2)}个节点")
        print(f"Layer3 (三级中继): {len(self.layer3)}个节点")
        print(f"剩余节点: {len(self.remaining_nodes)}个")
        print(f"传输工具: {'rsync' if self.rsync_available else 'scp/sftp'}")
        
        # 中心节点传输给Layer1
        if not self.transmit_to_layer(self.layer0, self.layer1):
            print(f"{COLOR_RED}Layer1传输失败，将回退到传统传输模式{COLOR_RESET}")
            return False
        
        # Layer1传输给Layer2
        if not self.distribute_to_child_layer(self.layer1, self.layer2, 5):
            print(f"{COLOR_YELLOW}部分Layer2传输失败，已动态调整层级{COLOR_RESET}")
        
        # Layer2传输给Layer3
        if not self.distribute_to_child_layer(self.layer2, self.layer3, 25):
            print(f"{COLOR_YELLOW}部分Layer3传输失败，已动态调整层级{COLOR_RESET}")
        
        # Layer3传输给剩余节点
        if self.remaining_nodes:
            if not self.distribute_to_child_layer(self.layer3, self.remaining_nodes, len(self.remaining_nodes)):
                print(f"{COLOR_YELLOW}部分剩余节点传输失败，将尝试直传{COLOR_RESET}")
        
        # 对失败节点尝试直传
        if self.failed_nodes:
            print(f"{COLOR_YELLOW}尝试对{len(self.failed_nodes)}个失败节点进行直传{COLOR_RESET}")
            self.transmit_to_layer(self.layer0, self.failed_nodes)
        
        return True
    
    def transmit_to_layer(self, source_node, target_nodes):
        """从源节点传输到目标节点层"""
        from concurrent.futures import ThreadPoolExecutor

        success_nodes = []
        failed_nodes = []
        
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = []
            for node in target_nodes:
                future = executor.submit(
                    self.transmit_single, 
                    source_node, 
                    node
                )
                futures.append((future, node))
            
            for future, node in futures:
                try:
                    result = future.result()
                    if result:
                        success_nodes.append(node)
                    else:
                        failed_nodes.append(node)
                except Exception as e:
                    print(f"{COLOR_RED}节点 {node[0]} 传输异常: {str(e)}{COLOR_RESET}")
                    failed_nodes.append(node)
        
        self.failed_nodes.extend(failed_nodes)
        self.transfer_stats['success'] += len(success_nodes)
        self.transfer_stats['failed'] += len(failed_nodes)
        
        return len(failed_nodes) == 0
    
    def distribute_to_child_layer(self, parent_layer, child_layer, per_parent_count):
        """父层节点分发到子层节点"""
        from concurrent.futures import ThreadPoolExecutor
        if not parent_layer or not child_layer:
            return True
        
        # 将子层节点分配给父层节点
        node_assignments = {}
        for i, node in enumerate(child_layer):
            parent_idx = i // per_parent_count
            if parent_idx >= len(parent_layer):
                parent_idx = len(parent_layer) - 1
            parent_node = parent_layer[parent_idx]
            if parent_node not in node_assignments:
                node_assignments[parent_node] = []
            node_assignments[parent_node].append(node)
        
        # 并行处理每个父节点的传输任务
        all_success = True
        with ThreadPoolExecutor(max_workers=len(parent_layer)) as executor:
            futures = []
            for parent_node, children in node_assignments.items():
                future = executor.submit(
                    self.handle_parent_transmission,
                    parent_node,
                    children
                )
                futures.append(future)
            
            for future in futures:
                try:
                    if not future.result():
                        all_success = False
                except Exception as e:
                    print(f"{COLOR_RED}层级传输异常: {str(e)}{COLOR_RESET}")
                    all_success = False
        
        return all_success
    
    def handle_parent_transmission(self, parent_node, children):
        """处理父节点到子节点的传输"""
        # 首先检查父节点是否活跃
        if not self.check_node_active(parent_node):
            print(f"{COLOR_YELLOW}父节点 {parent_node[0]} 不活跃，将重新分配其子节点{COLOR_RESET}")
            self.failed_nodes.extend(children)
            return False
        
        # 传输到父节点（如果还未传输）
        if parent_node not in [self.layer0] + self.layer1 + self.layer2 + self.layer3:
            if not self.transmit_single(self.layer0, parent_node):
                self.failed_nodes.extend(children)
                return False
        
        # 父节点传输到子节点
        success = self.transmit_from_parent(parent_node, children)
        
        # 如果失败，尝试重新分配子节点
        if not success:
            print(f"{COLOR_YELLOW}父节点 {parent_node[0]} 传输失败，重新分配其子节点{COLOR_RESET}")
            self.failed_nodes.extend(children)
            return False
        
        return True
    
    def transmit_from_parent(self, parent_node, children):
        """从父节点传输到子节点"""
        # 在父节点上执行远程命令进行传输
        client = None
        try:
            client = self.connect_ssh(parent_node)
            if not client:
                return False
            
            # 准备传输命令
            if self.rsync_available:
                cmd = self.build_rsync_command(parent_node, children)
            else:
                cmd = self.build_scp_command(parent_node, children)
            
            # 执行传输命令
            stdin, stdout, stderr = client.exec_command(cmd, timeout=self.upload_timeout)
            exit_code = stdout.channel.recv_exit_status()
            
            if exit_code != 0:
                error = stderr.read().decode().strip()
                print(f"{COLOR_RED}父节点 {parent_node[0]} 传输失败: {error}{COLOR_RESET}")
                return False
            
            return True
        except Exception as e:
            print(f"{COLOR_RED}父节点 {parent_node[0]} 传输异常: {str(e)}{COLOR_RESET}")
            return False
        finally:
            if client:
                client.close()
    
    def build_rsync_command(self, parent_node, children):
        """构建rsync传输命令"""
        import os
        # 获取父节点上的包路径
        remote_path = f"/tmp/.sshexec_packages/{os.path.basename(self.package_path)}"
        
        # 构建目标节点列表
        targets = []
        for child in children:
            targets.append(f"{child[2]}@{child[0]}:{remote_path}")
        
        # 构建rsync命令
        cmd = f"rsync -avz --timeout={self.upload_timeout} --rsh='ssh -p {parent_node[1]}' {remote_path} {' '.join(targets)}"
        return cmd
    
    def build_scp_command(self, parent_node, children):
        """构建scp传输命令"""
        import os
        # 获取父节点上的包路径
        remote_path = f"/tmp/.sshexec_packages/{os.path.basename(self.package_path)}"
        
        # 构建scp命令（逐个传输）
        commands = []
        for child in children:
            commands.append(
                f"scp -P {parent_node[1]} -r {remote_path} {child[2]}@{child[0]}:{remote_path}"
            )
        
        return " && ".join(commands)
    
    def transmit_single(self, source_node, target_node):
        """单节点传输"""
        if source_node == self.layer0:
            # 从本地传输到目标节点
            return self.upload_to_node(target_node)
        else:
            # 从源节点传输到目标节点（通过SSH执行）
            return self.transmit_between_nodes(source_node, target_node)
    
    def upload_to_node(self, node):
        """从本地传输到目标节点"""
        import os
        client = None
        try:
            client = self.connect_ssh(node)
            if not client:
                return False
            
            # 使用SFTP上传
            sftp = client.open_sftp()
            
            # 创建远程目录
            remote_base = "/tmp/.sshexec_packages"
            remote_path = f"{remote_base}/{os.path.basename(self.package_path.rstrip(os.sep))}"
            
            try:
                sftp.stat(remote_base)
            except FileNotFoundError:
                sftp.mkdir(remote_base, mode=0o755)
            
            # 上传文件或目录
            if os.path.isfile(self.package_path):
                sftp.put(self.package_path, remote_path)
            else:
                for root, dirs, files in os.walk(self.package_path):
                    for dirname in dirs:
                        remote_dir = f"{remote_path}/{os.path.relpath(os.path.join(root, dirname), self.package_path)}"
                        try:
                            sftp.stat(remote_dir)
                        except FileNotFoundError:
                            sftp.mkdir(remote_dir, mode=0o755)
                    
                    for filename in files:
                        local_file = os.path.join(root, filename)
                        remote_file = f"{remote_path}/{os.path.relpath(local_file, self.package_path)}"
                        sftp.put(local_file, remote_file)
            
            return True
        except Exception as e:
            print(f"{COLOR_RED}节点 {node[0]} 上传失败: {str(e)}{COLOR_RESET}")
            return False
        finally:
            if client:
                client.close()
   


    def transmit_between_nodes(self, source_node, target_node):
        """在两个节点之间传输"""
        client = None
        try:
            client = self.connect_ssh(source_node)
            if not client:
                return False
            
            # 构建传输命令
            if self.rsync_available:
                cmd = self.build_rsync_command(source_node, [target_node])
            else:
                cmd = self.build_scp_command(source_node, [target_node])
            
            # 执行传输命令
            stdin, stdout, stderr = client.exec_command(cmd, timeout=self.upload_timeout)
            exit_code = stdout.channel.recv_exit_status()
            
            return exit_code == 0
        except Exception as e:
            print(f"{COLOR_RED}节点 {source_node[0]} -> {target_node[0]} 传输失败: {str(e)}{COLOR_RESET}")
            return False
        finally:
            if client:
                client.close()
    
    def connect_ssh(self, node):
        """连接SSH节点"""
        import paramiko

        if node == self.layer0:
            return None
        
        try:
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(
                node[0], node[1],
                username=node[2], password=node[3],
                timeout=self.conn_timeout,
                banner_timeout=self.conn_timeout
            )
            return client
        except Exception as e:
            print(f"{COLOR_RED}连接节点 {node[0]} 失败: {str(e)}{COLOR_RESET}")
            return None
    
    def check_node_active(self, node):
        """检查节点是否活跃"""
        if node == self.layer0:
            return True
        
        client = None
        try:
            client = self.connect_ssh(node)
            if not client:
                return False
            
            # 执行简单命令测试
            stdin, stdout, stderr = client.exec_command("echo test", timeout=5)
            exit_code = stdout.channel.recv_exit_status()
            return exit_code == 0
        except Exception:
            return False
        finally:
            if client:
                client.close()
    
    def get_transfer_stats(self):
        """获取传输统计信息"""
        return self.transfer_stats