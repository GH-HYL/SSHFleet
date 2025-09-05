# 查询远程仓库别名
git remote -v

# 获取远程更新（Fetch）​
git fetch origin

# 如果你的主分支叫 main（GitHub 等平台现在的默认分支）
git diff main origin/main

# 或者如果你的主分支叫 master（较早仓库的默认分支）
git diff master origin/master

# 合并到本地分支（Merge）​
# 1. 确保你当前在要同步的分支（例如 main 或 master）
git checkout main

# 2. 确保你当前在你要更新的分支上（比如 main）
git checkout main

# 3.执行合并
git merge origin/main

# 3.若上面合并不成功，执行以下强制重置同步命令，该命令会删除本地所有未保存的文件，谨慎使用
git reset --hard gitee/main

# 执行拉取=fetch+merge
git pull origin main












# 删除 Git 远程仓库中的文件
# 先删除本地文件
git rm --cached <文件名>
# 提交删除操作
git commit -m "删除远程文件"
# 推送到远程仓库
git push gitee main



# 清除所有未跟踪的文件 -f 强制删除 -d 删除目录 -x 被.gitignore 忽略的文件
# 注意：这会永久删除所有未跟踪的文件，包括在 .gitignore 中指定的文件
# 请谨慎使用，确保不会删除重要文件
git clean -fdx



# 删除文件的历史记录，之后再commit、publish
git rm --cached <文件名>
git commit -am "停止跟踪 publish 文件"
git push gitee-xxx main

# 暂存时添加描述信息（便于后续识别）
git stash push -m "暂存未完成的配置修改"
# 查看所有暂存的修改列表
git stash list
# 恢复最近一次的暂存修改
git stash pop
# 丢弃本地冲突的修改
git restore core/sshexec_get.py




# 处理文件跟踪的三种不同方式：

# “永远不要跟踪这些文件”，即使它们被添加到仓库中
# 全局生效，对所有协作者有效、只影响未被跟踪的文件，对已被 Git 跟踪的文件无效
.gitignore

# 从 Git 跟踪中删除文件，但保留本地文件（相当于 “移除历史记录”）
# 应用场景：删除误提交的文件（如大文件、敏感信息）、停止跟踪某个文件，但仍需在本地使用它
# 需要提交并推送到远程仓库才能生效，删除后，文件会变成 “未被跟踪” 状态，可能被 .gitignore 影响
git rm --cached <文件名>

# 告诉 Git “假装这个文件不会被修改”，暂时忽略文件的变化，文件仍被 Git 跟踪，只是暂时忽略变化
# 本地生效，不影响其他协作者
# 使用 --no-assume-unchanged 可恢复跟踪
git update-index --assume-unchanged <文件名>

# 丢弃工作区的修改，恢复为 HEAD 中的版本，用于临时恢复
git checkout <文件名>

#当前远程仓库
git remote -v

# 添加新的远程仓库
git remote add <仓库的别名> https://gitee.com/new-username/new-repo.git

# 丢弃本地所有修改,慎用
git reset --hard

# 删除原远程仓库
git remote remove origin  

# 重命名远程仓库
git remote rename origin xxxx

# 绑定本地分支到远程分支
# 绑定后，使用 git push/pull 时会自动推送到指定的远程分支
# -u 表示将本地分支与远程分支建立追踪关系
git branch -u <远程仓库>/<分支名> <本地分支名>



# 处理 push 时的冲突（正确流程）
# 1. 首先拉取远程仓库的最新代码
git pull origin main




# 将本地main分支推送到远程xxx分支
git push origin main:xxx



# 停止跟踪文件的本地修改（但保留在版本控制中）
git update-index --assume-unchanged core/sshexec_get.py
#1. 恢复跟踪文件的本地修改
git update-index --no-assume-unchanged core/sshexec_get.py
# 查看文件是否不再被标记为"假设未修改"
git ls-files -v | grep '^[hH]' 
# 方式1：创建分支但不切换
git branch <分支名> 

# 方式2：创建并立即切换到新分支
git checkout -b <分支名> 

# 切换分支
git switch <分支名>









