
import os
import signal

def handle_interrupt(signum, frame):
    """全局中断信号处理器"""
    global interrupted
    interrupted = True

def register_interrupt_handler():
    """注册中断信号处理器"""
    signal.signal(signal.SIGINT, handle_interrupt)

def calculate_local_size(path: str) -> int:
    """
    计算本地文件/目录的总大小(字节)，跳过符号链接和无权限文件。
    注意：不处理快捷方式（.lnk）和硬链接去重。
    """
    try:
        path = os.path.abspath(os.path.normpath(path))  # 标准化路径
        if os.path.isfile(path):
            return os.path.getsize(path)
        elif os.path.isdir(path):
            total = 0
            with os.scandir(path) as entries:
                for entry in entries:
                    try:
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat().st_size
                        elif entry.is_dir(follow_symlinks=False):
                            total += calculate_local_size(entry.path)  # 递归处理子目录
                    except (PermissionError, OSError):
                        continue
            return total
    except (PermissionError, OSError):
        pass
    return 0


def update_transfer_progress(progress, task_id, completed, description=None, ip=None):
    """更新传输进度条"""
    update_args = {"completed": completed}
    if description:
        update_args["description"] = description
    if ip:
        update_args["ip"] = ip
    progress.update(task_id, **update_args)

def update_node_progress(progress, task_id, completed, description=None):
    """更新节点进度条"""
    update_args = {"completed": completed}
    if description:
        update_args["description"] = description
    progress.update(task_id, **update_args)
