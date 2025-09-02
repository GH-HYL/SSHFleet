def sftp_upload(conn: Connection, node_info: Dict[str, Any], local_path: str, remote_path: str,
               transfer_progress: Progress, task_id: TaskID, result: dict, use_sudo: bool = False) -> None:
    # ... [其他初始化代码保持不变] ...

        try:
            # ========== 核心修改：用 shell 命令检查路径是否存在 ==========
            # 检查远程路径是否存在（不依赖SFTP，直接使用 sudo/run）
            check_cmd = f"test -d '{remote_path}' && ls '{remote_path}' || echo ''"
            if use_sudo:
                ls_result = conn.sudo(check_cmd, hide=True, warn=True)
            else:
                ls_result = conn.run(check_cmd, hide=True, warn=True)

            # 解析结果
            existing_items = set()
            if ls_result.ok:  # 路径存在且可访问
                existing_items = set(ls_result.stdout.strip().split())
                result["transfer_str"] = f'远程路径存在，共 {len(existing_items)} 个文件'
            else:  # 路径不存在或无权限（但sudo已处理权限问题）
                result["transfer_str"] = f'远程路径不存在或无内容'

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
                    result["transfer_str"] += f'\n⚠️ 重名文件: {", ".join(duplicate_items)}'
                    raise Exception("存在重名文件")
                else:
                    result["transfer_str"] += '\n无重名文件'

            # ... [后续临时目录上传和sudo移动逻辑保持不变] ...