# Multi-SSHexec - SSH批量运维工具

Multi-SSHexec 是一款企业级？SSH批量运维工具，基于Python 3.8+开发，集成了命令执行、脚本执行、文件上传下载、安全审计等多项功能，专为大规模服务器运维场景设计，支持Windows和Linux双系统。

## 1. 多模式执行引擎

- 命令模式：执行shell命令
- 脚本模式：执行本地脚本（支持.sh/.py）
- 上传模式：上传文件到多个节点
- 下载模式：从多节点批量下载文件
- 打包模式：将最新的历史记录打包

## 2. 智能安全防护

- 危险命令检测（内置50+种危险规则）
- 权限风险预警（root文件检测）
- 交互式安全确认机制
- 丰富的高危操作提醒逻辑

## 3. 高级文件传输

- 支持SFTP传输协议上传和下载
- 自动目录创建与权限管理
- 自动检测目标空间大小和可写行
- 大文件分块传输与断点续传

## 4. 专业级日志系统

- 实时执行日志输出
- 留档种类丰富（工具日志、执行日志、结果字典、结果报告、执行记录、过程材料）
- 执行记录分三种输出：终端输出、txt、xlsx
- 多维度分类归纳（按成功/失败类型）
- 自动生成报告
- 耗时统计
- 日志自动归档

## 5. 企业级特性

- 多线程并发控制（支持千级节点并发）
- 超时熔断机制（连接/命令/传输独立超时）
- 断连自动重试
- 系统终端信号安全处理
- 资源占用监控

# 以上全是废话，下面是干货

## 6. 系统架构

主体结构：

```text
# 项目目录/
# ├── sshexec.py                    # 主程序
# └── src/                          # 源代码文件夹
#     ├── asyncssh/                 # 执行模块
#     │   └── asyncssh.py           # asyncssh文件
#     │   └── asyncssh_utils.py     # asyncssh工具文件
#     ├── transfer/                 # 传输模块
#     │   ├── transfer_check.py     # 传输检查文件
#     │   ├── transfer_utils.py     # 传输工具文件
#     │   └── transfer.py           # 传输文件
#     ├── check.py                  # 检查文件
#     ├── config.py                 # 配置文件
#     ├── core.py                   # 核心代码文件
#     ├── dict.py                   # 字典文件
#     ├── output.py                 # 打印结果文件
#     └── utils.py                  # 工具文件
```


日志结构：

```txt
historys/
└── YYYYMMDD_HHMMSS_执行模式_备注/      # 每次执行独立目录
    ├── msg.log           # 执行日志  
    ├── output.txt        # 输出记录（txt版）
    ├── output.xlsx       # 输出记录（xlsx梳理版）
    ├── report.txt        # 汇总报告
    ├── results_dict.xlsx # 结果字典（xlsx版）
    └── assets/           # 过程材料备份
        ├──ip.csv         # 节点文件
        ├──my.sh          # 执行脚本
        └──myapp/         # 上传包副本
```

## 7. 详细使用指南

### 基础执行模式

1. 单命令执行：

   ```bash
   python sshexec.py -c "df -h" -f nodes.csv
   ```
2. 脚本执行（自动上传）：

   ```bash
   python sshexec.py -s deploy.sh -f nodes.csv
   ```
3. 批量下载：

   ```bash
   python sshexec.py -g "/path/to/remote" -f nodes.csv -l ./downloads
   ```
4. 打包最新日志：

   ```bash
   python sshexec.py -z
   ```

### 组合执行模式

1. 带文件包的命令执行：

   ```bash
   python sshexec.py -c "bash setup.sh" -p software_pkg -f nodes.csv
   ```
2. 带文件包的脚本执行：

   ```bash
   python sshexec.py -s myshell.sh -p software_pkg -f nodes.csv
   ```

## 8. 参数详解

```text
  -h, --help            show this help message and exit
  -c COMMAND            ⚠ （必填）⚠ （命令模式）        后面填写要执行的命令
  -s SCRIPT             ⚠ （必填）⚠ （脚本模式）        后面填写执行的脚本路径
  -g REMOTE_PATH        ⚠ （可选）⚠ （下载模式）        下载远程文件/目录路径（必须用双引号包裹）
  -f FILE               ⚠ （必填）⚠                    后面填写节点信息的 CSV 文件路径
  -p PACKAGE              （选填）                        指定要上传的文件包名，对应当前路径下的 packages 目录下的子目录名称
  -m MODE                 （选填）  [默认值: sudo]        执行权限模式 ，direct 为普通执行，sudo 为以 sudo 权限执行
  -n THREADS              （选填）  [默认值: 0]           设置最大工作线程数，0 表示最大线程数执行，需要填写大于等于0的整数。
  -t TIMEOUT              （选填）  [默认值: 10-60-60]    设置连接和执行超时时间（秒），格式：连接超时-命令超时
  -d DELETE               （选填）  [默认值: y]           需与 -p 一起使用，表示执行命令后是否删除上传的文件，y 为删除，n 为保留
  -l, --local-dir         （必填）（仅用于-g模式）        指定下载文件的本地存放目录
  -z                      （独立功能，仅支持Linux）       打包最新日志，不可与其他参数一起使用，打包前会删除当前旧打包文件
  --disinteractive                                       取消交互确认，直接执行命令
```

## 9. csv文件格式详解

标准格式：IP,端口,用户名,密码

示例：

```txt
   192.168.1.10,22,root,P@ssw0rd   # csv文件全部配置，但注意明文密码存在风险

   192.168.1.10                    # 极简格式，端口号、用户、密码使用默认配置，详见sshexec_config

   192.168.1.10,22,root,           # 密码为空时，密码默认值也未配置时，可以在执行时，在交互模式下，输入密码回车提交
```

注意：sshexec_config默认密码为base64编码（避免明文存储密码）

## 10. 安全规则示例

工具内置的部分安全检测规则，可酌情增删改，详见./core/sshexec_utils.py：

```python
DANGEROUS_PATTERNS = [
    {'name':'强制删除', 'regex':r'\brm\s+-rf\s+/(etc|bin)'},
    {'name':'磁盘操作', 'regex':r'\bdd\s+.*of=/dev/'},
    {'name':'权限提升', 'regex':r'\bchmod\s+777\s+/etc'},
    # ...共30+条规则
]
```

## 11.联系方式

GitHub仓库：[github.com/GH-HYL/Multi-SSHexec](https://github.com/GH-HYL/Multi-SSHexec)

Gitee仓库：[gitee.com/huang-fugui-123/Multi-SSHexec](https://gitee.com/huang-fugui-123/Multi-SSHexec)

技术交流邮箱：465317918@qq.com

# 警告：

该工具可能存在BUG，请在测试环境测试验证后，再投入使用

数据无价，操作前请再三思量
