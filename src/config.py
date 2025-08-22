# -*- coding: utf-8 -*- 
# SSHexec配置文件

# 虚假的版本号
VERSION = "1.0.223"
# 工具名称 
TOOL_NAME = "sshexec"
# debug模式
DEBUG = True


# CSV文件默认IP端口 10022
DEFAULT_PORT = 10022  
# CSV文件默认用户名
DEFAULT_USER = "jx_zyc" 
# CSV文件默认密码（base64编码后的字符串） # 可以为空→"",为空后且csv未配置密码，可以在执行过程中使用交互方式输入密码 
DEFAULT_PASSWORD = "RG0zcip5c3k0Zw=="

# sudo执行模式，默认值 "direct" or "sudo" （ -c 或 -s 专用，可选填）
DEFAULT_SUDO_MODE = "sudo"      
# 环境变量，默认值： 空字符串（ -c 或 -s 专用，可选填）
DEFAULT_ENV = ""      

# 历史记录存放路径
DEFAULT_HISTORYS_DIR = "./historys"      
# 打包最新日志文件目录
DEFAULT_PACK_LATEST_LOG_FILE_DIR = "./"


# 连接超时，连接远程主机的超时，默认值 10秒
DEFAULT_TIMEOUT_CONNECT = 10   
# 执行超时，执行命令或脚本的超时，默认值 60秒           
DEFAULT_TIMEOUT_CMD = 60                   
# 默认超时配置，-c 或 -s 专用，格式为 "连接超时-执行超时"
DEFAULT_TIMEOUT = f"{DEFAULT_TIMEOUT_CONNECT}-{DEFAULT_TIMEOUT_CMD}"  


COLOR_GREEN = "\033[32m"                # 绿色
COLOR_RED = "\033[31m"                  # 红色
COLOR_CYAN = "\033[36m"                 # 青色
COLOR_YELLOW = "\033[33m"               # 黄色
COLOR_BLUE = "\033[34m"                 # 蓝色
COLOR_MAGENTA = "\033[35m"              # 品红色
COLOR_WHITE = "\033[37m"                # 白色
COLOR_RESET = "\033[0m"                 # 重置颜色