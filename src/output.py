
# -*- coding: utf-8 -*-
# SSHexec 打印结果文件

# 系统或第三方模块
import sys
import os
from typing import Dict
from posixpath import join as posix_join

def format_terminal_output(result: Dict) -> str:
    """
    格式化执行结果用于输出
    
    Args:
        result: 执行结果字典
        debug: 是否输出调试信息
        
    Returns:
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
    
    thread_time_cost = result['thread_time_cost']
    shell_time_cost = result['shell_time_cost']

    result_category = result['result_category'] if result['result_category'] else f'结果没有正常分类，异常结果内容为：{connect_str}'

    lines = []
    # 第一行：连接状态
    if connect_bool:
        lines.append(f"【{ip}】 连接: 成功")
    else:
        lines.append(f"【{ip}】 连接: 异常")
        lines.append(f"【{ip}】 异常原因: {connect_str}")
        lines.append(f"【{ip}】 结果分类: {result_category}")
        lines.append(f"{'=' * 50}")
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
    lines.append(f"【{ip}】 线程耗时: {thread_time_cost}秒")
    lines.append(f"【{ip}】 命令耗时: {shell_time_cost}秒")
    
    # 第七行：结果分类
    lines.append(f"【{ip}】 结果分类: {result_category}")

    # 分割线
    lines.append(f"{'=' * 50}")
    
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
    调试打印字典列表，并保存到xlsx文件
    Args:
        final_results: 字典列表
        log_dir: 日志目录
    """
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    from pandas import DataFrame
    import src.config as config

    # debug开启，输出results字典列表到xlsx文件
    debug = True
    if not debug:
        return
    
    # 生成输出路径
    output_dir = log_dir
    os.makedirs(output_dir, exist_ok=True)
    
    output_path = posix_join(output_dir, f"debug_result_dict.xlsx")
    
    try:
        # 将数据转换为DataFrame并保存为Excel
        df = DataFrame(final_results)
        
        # 保存到xlsx文件
        df.to_excel(output_path, index=False, engine='openpyxl')
        
        # 加载工作簿
        wb = load_workbook(output_path)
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
        wb.save(output_path)
            
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:debug_print_dict_list]{config.COLOR_RESET} 输出xlsx文件时出错: {str(e)}", file=sys.stderr)
