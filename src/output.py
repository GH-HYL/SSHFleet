
# -*- coding: utf-8 -*-
# SSHexec 打印结果文件

# 系统或第三方模块
import argparse
from shlex import join
import sys
import os
from typing import Dict
from posixpath import join as posix_join

# 自定义模块
import src.config as config


def format_terminal_output(result: Dict) -> str:
    """
    功能：格式化终端输出

    参数：
        result: 执行结果字典

    返回值：
        str: 格式化后的输出字符串
    """
    # 提取变量
    ip = result['ip']
    
    connect_bool = result['connect_bool']
    connect_str = result['connect_str'] if  result['connect_str'] else '连接异常信息没有正确截取'
    exit_bool = result['exit_bool']
    exit_status = result['exit_status']
    result_category = result['result_category'] if result['result_category'] else f'结果没有正常分类，连接异常信息为：{connect_str}，命令退出码为：{exit_status}'
    
    env = result['env']
    command = result['command'] if 'command' in result else result['script']  
    stdout = result['stdout']
    
    thread_cost_time = result['thread_cost_time']
    shell_cost_time = result['shell_cost_time']

    result_category = result['result_category'] if result['result_category'] else f'结果没有正常分类，异常结果内容为：{connect_str}'

    lines = []
    
    # 分割线
    lines.append(f"{'═' * 48}")

    # 第一行：连接状态
    if connect_bool:
        lines.append(f"【{ip}】 连接: 成功")
    else:
        lines.append(f"【{ip}】 连接: 异常")
        lines.append(f"【{ip}】 异常原因: {connect_str}")
        lines.append(f"【{ip}】 结果分类: {result_category}")
        # 如果连接失败，直接返回
        return "\n".join(lines)

    # 第二行：命令和环境变量
    lines.append(f'【{ip}】 执行: "{command}"' + (f' 环境变量: {env}' if env else ''))

    # 第三行：执行结果
    lines.append(f"【{ip}】 执行: {'成功' if exit_bool else '失败'}")

    # 第四行：标准输出
    lines.append(f"{stdout}")

    # 第五行：退出码
    lines.append(f"【{ip}】 退出码: {exit_status}")

    # 第六行：执行耗时
    # lines.append(f"【{ip}】 线程耗时: {thread_cost_time}秒")
    lines.append(f"【{ip}】 耗时: {shell_cost_time}秒")
    
    # 第七行：结果分类
    lines.append(f"【{ip}】 结果分类: {result_category}")

    
    debug = False
    # 添加调试信息
    if debug:
        lines.append(f"=== 以下为调试信息 ===")
        lines.append(f"{ip}】 本地开始时间: {result['exec_start_time']}")
        lines.append(f"{ip}】 本地结束时间: {result['exec_end_time']}")
        lines.append(f"{ip}】 本地开始时间: {result['exec_start_time']}")
        lines.append(f"{ip}】 本地结束时间: {result['exec_end_time']}")
        lines.append(f"{ip}】 连接超时: {result['connect_timeout']}")
        lines.append(f"{ip}】 执行超时: {result['exec_timeout']}")
        lines.append(f"{ip}】 环境变量: {env}")
        lines.append(f"{ip}】 本地开始时间: {result['exec_start_time']}")
    # 字符串的列表 用\n连接，并返回连接后的字符串
    return "\n".join(lines)


def debug_print_dict_list(final_results: list[dict], log_dir: str):
    
    """
    功能：
        调试打印字典列表，并保存到xlsx文件

    参数：
        final_results: 字典列表
        log_dir: 日志目录
        
    返回值：
        None
    """
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    from pandas import DataFrame

    # debug开启，输出results字典列表到xlsx文件
    debug = True
    if not debug:
        return
    
    # 生成输出路径
    os.makedirs(log_dir, exist_ok=True)
    
    dict_path = posix_join(log_dir, f"debug_result_dict.xlsx")
    
    try:
        # 将数据转换为DataFrame并保存为Excel
        df = DataFrame(final_results)
        
        # 保存到xlsx文件
        df.to_excel(dict_path, index=False, engine='openpyxl')
        
        # 加载工作簿
        wb = load_workbook(dict_path)   
        ws = wb.active
        
        # 检查工作表是否为None
        if ws is None:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:debug_print_dict_list]{config.COLOR_RESET} 警告:  无法获取活动工作表，自动列宽调整失败", file=sys.stderr)
            return
        
        # 检查columns属性是否存在
        if not hasattr(ws, 'columns'):
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:debug_print_dict_list]{config.COLOR_RESET} 警告: 工作表没有columns属性，自动列宽调整失败", file=sys.stderr)
            return
        
        # 遍历所有列，调整列宽
        for column in ws.columns:
            max_length = 0
            # 安全获取列字母
            if column and column[0] and column[0].column is not None:
                column_letter = get_column_letter(column[0].column)
            else:
                continue
            
            # 查找该列中最长的内容
            for cell in column:
                try:
                    if cell and cell.value:
                        # 计算单元格内容的长度
                        cell_length = len(str(cell.value))
                        if cell_length > max_length:
                            max_length = cell_length
                except:
                    pass
            
            # 设置列宽（稍微增加一些边距）
            adjusted_width = min(max_length + 2, 100)  # 最大宽度限制为100
            
            # 检查column_dimensions属性是否存在
            if hasattr(ws, 'column_dimensions'):
                ws.column_dimensions[column_letter].width = adjusted_width
        
        # 保存修改
        wb.save(dict_path)
            
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:debug_print_dict_list]{config.COLOR_RESET} 输出xlsx文件时出错: {str(e)}", file=sys.stderr)


def print_results_statistic(results_statistics: dict) -> None:
    """
    功能：打印结果统计信息
    参数：
        results_statistics: 结果统计信息字典
    返回值：
        None
    """

    print(f'\n')
    print('═' * 48)
    print(f"  执行耗时： {results_statistics['global_cost_time']}  秒")
    print(f"  {config.COLOR_CYAN}节点总数:{config.COLOR_RESET} {results_statistics['nodeinofs_total']}  {config.COLOR_CYAN}完成总数：{config.COLOR_RESET}{results_statistics['results_total']}  {config.COLOR_CYAN}总数校验：{config.COLOR_RESET}{results_statistics['verify_color']}{results_statistics['verify']}{config.COLOR_RESET}")
    print(f"  {config.COLOR_GREEN}成功:{config.COLOR_RESET} {results_statistics['success_counts']}   {config.COLOR_RED}失败:{config.COLOR_RESET} {results_statistics['fail_counts']}")
    
    if results_statistics['sorted_fail_categories']:
        print(f'  {config.COLOR_RED}失败分类统计{config.COLOR_RESET} -→  {"  ".join(f"{config.COLOR_YELLOW}{k}：{config.COLOR_RESET}{v}" for k, v in results_statistics["sorted_fail_categories"])}')
    print('═' * 48)
    
    return None

def generate_statistic_report(results_statistics: dict, log_dir: str, args: argparse.Namespace) -> None:
    """
    功能：
        生成结果统计报告文件
    
    参数：
        results_statistics: 结果统计信息字典
        log_dir: 日志目录路径
        args: 命令行参数

    返回值：
        None
    """
    report_file = posix_join(log_dir, 'report.txt')
    
    # 执行命令内容
    args_set = sys.argv[1:]
    args_content = " ".join(args_set) if args_set else ""
    command = f"python {sys.argv[0]} {args_content}"
    
    
    with open(report_file, 'w', encoding='utf-8') as f:
        f.write('=============================执行结果统计报告=============================\n')
        f.write(f'执行开始时间： {results_statistics["global_start_time"]}\n')
        f.write(f'执行结束时间： {results_statistics["global_stop_time"]}\n')
        f.write(f'执行耗时： {results_statistics["global_cost_time"]}  秒\n')
        f.write(f'\n【执行命令】 \n  {command}\n')
        f.write(f'\n【执行参数】\n')
        if args.c:
            f.write(f'  执行模式： 命令模式\n')
            f.write(f'  执行命令： {args.c}\n')
        if args.s:
            f.write(f'  执行模式： 脚本模式\n')
            f.write(f'  脚本路径： {args.s}\n')
        if args.e:
            f.write(f'  环境变量： {args.e}\n')
        if args.u:
            f.write(f'  执行模式： 上传模式\n')
            f.write(f'  本地路径： {args.u}\n')
            f.write(f'  远程路径： {args.p}\n')
        if args.d:
            f.write(f'  执行模式： 下载模式\n')
            f.write(f'  远程路径： {args.d}\n')
            f.write(f'  本地路径： {args.p}\n')

        f.write(f'  CSV文件路径： {args.f}\n')
        f.write(f'  节点数量： {results_statistics["nodeinofs_total"]}\n')
        if args.c or args.s:
            f.write(f'  并发数值： {args.n}\n')
        if args.conntime:
            f.write(f'  连接超时： {args.conntime}s\n')
        if args.t:
            if args.c or args.s:
                f.write(f'  执行超时： {args.t}s\n')
            if args.u or args.d:
                f.write(f'  传输超时： {args.t}s\n')
        
        f.write(f'\n【结果统计】\n')
        f.write(f"  执行耗时： {results_statistics['global_cost_time']}  秒\n")
        f.write(f"  节点总数: {results_statistics['nodeinofs_total']}  完成总数：{results_statistics['results_total']}  总数校验：{results_statistics['verify']}\n")
        f.write(f"  成功: {results_statistics['success_counts']}    失败: {results_statistics['fail_counts']}\n")
        
        if results_statistics['sorted_fail_categories']:
            f.write(f'  失败分类统计 -→  {"  ".join(f"{k}：{v}" for k, v in results_statistics["sorted_fail_categories"])}\n')
        
        f.write(f'\n【IP清单统计】\n')
        
        # 先输出失败分类（按IP数量升序排列）
        sorted_fail_items = sorted(results_statistics['category_ip_map'].items(), key=lambda x: len(x[1]))
        for category, ips in sorted_fail_items:
            f.write(f'\n{category}（{len(ips)}）：\n')
            for ip in ips:
                f.write(f'{ip}\n')
        
        # 最后输出成功分类
        if results_statistics['sorted_success_ips']:
            f.write(f'\n{results_statistics["success_category"]}（{results_statistics["success_ips_count"]}）：\n')
            for ip in results_statistics['sorted_success_ips']:
                f.write(f'{ip}\n')
