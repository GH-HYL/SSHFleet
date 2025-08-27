# -*- coding: utf-8 -*-
# SSHexec 主程序

# 项目目录/
# ├── sshexec.py                # 主程序
# └── src/                      # 源代码文件夹
#     ├── core/                 # 核心代码文件夹
#     │   ├── procedural.py     # 面向过程核心文件
#     │   └── object.py         # 面向对象核心文件
#     ├── utils.py              # 通用文件  
#     ├── check.py              # 检查文件
#     ├── class.py              # 类文件
#     ├── config.py             # 配置文件
#     ├── download.py           # 下载文件
#     ├── tools.py              # 工具文件
#     ├── upload.py             # 裂变上传文件  
#     └── rules.py              # 警告规则文件

# 系统或第三方模块
import sys

# 自定义模块
import src.utils as utils
import src.check as check
import src.core as core
import src.config as config


def main():
    '''主程序入口'''

    # 检查颜色配置是否安全配置
    try:
        check.check_color_configs()
    except Exception as e:
        print(f"\033[31m[ERROR]\033[0m\033[33m[function:check.check_color_configs]\033[0m 检查颜色配置是否安全配置失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 执行配置文件检查
    try:
        check.check_configs()
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check_configs]{config.COLOR_RESET} 配置文件检查失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 检查代码文件是否都存在
    # check.check_files_exist()

    # 检查config文件内容是否齐全
    # check.check_config()

    # 参数解析
    try:
        args = core.parse_args()
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:core.parse_args]{config.COLOR_RESET} 解析参数失败: {str(e)}", file=sys.stderr) 
        sys.exit(1)

    # 参数合规性检查
    try:
        check.check_arguments(args)
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:parse_args]{config.COLOR_RESET} 输入的参数合规性检查失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 执行打包历史记录
    if args.z:
        try:
            utils.zip_latest_history(args)
        except Exception as e:
            print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:utils.zip_latest_history]{config.COLOR_RESET} 打包历史记录失败: {str(e)}", file=sys.stderr)
            sys.exit(1)
            
    # 执行全量检查函数（n个）
    try:
        check.check_all(args)
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:check.check_all]{config.COLOR_RESET} 检查函数执行失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 读取节点信息
    try:
        nodesinfos = core.read_nodes_infos(args.f)
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:core.read_nodeinfos]{config.COLOR_RESET} 读取节点信息失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 参数信息确认
    try:
        utils.arguments_confirm(args,nodesinfos)
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:utils.arguments_confirm]{config.COLOR_RESET} 参数信息确认失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 生成日志目录
    try:
        log_dir = utils.create_log_dir(args)
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:utils.create_log_dir]{config.COLOR_RESET} 生成日志目录失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    if args.c or args.s:
        import src.aiossh as aiossh
        # 运行asyncssh主执行器
        final_results = aiossh.execute_asyncssh(args, nodesinfos, log_dir)

    if args.u or args.d:
        # 运行传输文件主执行器
        import src.transfer as transfer
        final_results = transfer.execute_transfer(nodesinfos, args)
    
    try:
        import src.output as output
        # debug信息：输出results字典列表到xlsx文件
        output.debug_print_dict_list(final_results, log_dir)
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:output.debug_print_dict_list]{config.COLOR_RESET} 调试打印字典列表失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

    # 结果统计梳理
    # try:
    #     utils.statistics(final_results)
    # except Exception as e:
    #     print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:utils.statistics]{config.COLOR_RESET} 结果统计梳理失败: {str(e)}", file=sys.stderr)
    #     sys.exit(1)

    # 创建最新日志符号链接
    try:
        utils.create_latest_log_symlink()
    except Exception as e:
        print(f"{config.COLOR_RED}[ERROR]{config.COLOR_RESET}{config.COLOR_YELLOW}[function:utils.create_latest_log_symlink]{config.COLOR_RESET} 创建最新日志符号链接失败: {str(e)}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()


