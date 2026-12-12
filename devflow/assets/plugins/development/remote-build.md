# 远程编译机

在远程编译机上编译和运行测试，本机只用于编辑代码。只改文档的任务不使用本插件。

## 同步代码

每次编译或测试之前，把仓库同步到远程目录：

```bash
ssh {{SSH 主机别名，例如 build-box}} 'mkdir -p {{远程目录：绝对路径，或相对于远程主目录的路径，例如 src/app}}'
rsync -az --delete --exclude .git --filter=':- .gitignore' "$(git rev-parse --show-toplevel)/" {{SSH 主机别名，例如 build-box}}:{{远程目录：绝对路径，或相对于远程主目录的路径，例如 src/app}}/
```

`--filter=':- .gitignore'` 跳过被 git 忽略的文件，例如 `.env` 和本机的构建产物。`--delete` 删除远程目录中本机已经删除的文件，所以远程目录只用于编译，不存放其他内容。

## 编译和测试

```bash
ssh {{SSH 主机别名，例如 build-box}} 'cd {{远程目录：绝对路径，或相对于远程主目录的路径，例如 src/app}} && {{编译命令，例如 make build}}'
ssh {{SSH 主机别名，例如 build-box}} 'cd {{远程目录：绝对路径，或相对于远程主目录的路径，例如 src/app}} && {{测试命令，例如 make test}}'
```

需要编译产物时，用 `rsync` 从远程目录取回，不要把产物提交进仓库。

无法连接远程编译机时，停止并告知用户，不要改为在本机编译。
