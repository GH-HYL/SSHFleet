
# -*- coding: utf-8 -*-
# 打印结果模块

import sys
from typing import Dict
import pandas as pd
import os
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from src import config

def format_terminal_output(result: Dict) -> str:
    """
    格式化执行结果用于输出
    
    Args:
        result: 执行结果字典
        debug: 是否输出调试信息
        
    Returns:
        str: 格式化后的输出字符串
    """

    # 计算输出行数
    
    # 确定使用的命令
    command = result.get('script', result['command']) if 'script' in result else result['command']
    
    lines = [
        f"【{result['ip']}】 本次使用的命令是: {command}",
        f"【{result['ip']}】 执行状态: {'成功' if result['exit_status_bool'] else '失败'} 执行耗时: {result['exec_time']}秒",
        f"【{result['ip']}】 退出码: {result['exit_status'] } 退出分类: {result['result_type']}",
        f"【{result['ip']}】 输出内容: {result.get('stdout', '')}",
        f"【{result['ip']}】 输出: {result.get('output', '')}",
        f"【{result['ip']}】 " + "-" * 50  # 分割线
    ]
    
    debug = False
    # 添加调试信息
    if debug:
        debug_lines = [
            "=== 调试信息 ===",
            f"连接超时: {result['connect_timeout']}",
            f"执行超时: {result['exec_timeout']}",
            f"环境变量: {result['env']}",
            f"本地开始时间: {result['exec_start_time']}",
            f"本地结束时间: {result['exec_end_time']}",
        ]
        # 在主要信息前插入调试信息
        lines = [f"【{result['ip']}】 {line}" for line in debug_lines] + lines
    
    return "\n".join(lines)



def debug_print_dict_list(final_results: list[dict], log_dir: str):
    """
    调试打印字典列表，并保存到xlsx文件
    Args:
        final_results: 字典列表
        log_dir: 日志目录
    """

    # debug开启，输出results字典列表到xlsx文件
    debug = True
    if not debug:
        return
    
    # 生成输出路径
    # output_dir = log_dir+"/debug"
    output_dir = log_dir
    os.makedirs(output_dir, exist_ok=True)
    
    output_path = os.path.join(output_dir, f"debug_result_dict.xlsx")
    
    try:
        # 将数据转换为DataFrame并保存为Excel
        df = pd.DataFrame(final_results)
        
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
