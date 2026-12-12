# 远程编译机

在远程编译机上编译和运行测试，本机只用于编辑代码。只改文档的任务不使用本插件。

## 同步代码

先确认目标目录专用于构建。每次同步都会删除目标目录中不在本次清单内的文件，包括上次构建的产物。确认后，在同一 Bash 会话中运行以下两段命令。同步失败时停止构建。

```bash
sync_sources() (
    set -eu
    root=$(git rev-parse --show-toplevel)
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    git -C "$root" ls-files -z --cached --others --exclude-standard >"$tmp/files"
    mkdir "$tmp/src"
    rsync -a --ignore-missing-args --from0 --files-from="$tmp/files" "$root/" "$tmp/src/"
    rsync -az --delete --exclude=.git "$tmp/src/" "$1/"
)
```

```bash
ssh {{SSH 主机别名，例如 build-box}} 'mkdir -p {{远程目录：绝对路径，或相对于远程主目录的路径，例如 src/app}}' &&
sync_sources '{{SSH 主机别名，例如 build-box}}:{{远程目录：绝对路径，或相对于远程主目录的路径，例如 src/app}}'
```

清单包含已跟踪文件的工作副本和 Git 未忽略的新文件。Git 根据 `.gitignore`、`.git/info/exclude` 和用户级排除规则筛选新文件。已跟踪的文件即使后来被加入忽略规则，仍会同步。项目包含子模块时，另行确认子模块源码的同步方式。

## 编译和测试

```bash
ssh {{SSH 主机别名，例如 build-box}} 'cd {{远程目录：绝对路径，或相对于远程主目录的路径，例如 src/app}} && {{编译命令，例如 make build}}'
ssh {{SSH 主机别名，例如 build-box}} 'cd {{远程目录：绝对路径，或相对于远程主目录的路径，例如 src/app}} && {{测试命令，例如 make test}}'
```

需要编译产物时，用 `rsync` 从远程目录取回，不要把产物提交进仓库。

SSH 因暂时性网络故障中断时，分别等待 2、5、10 秒后重连，最多重试 3 次。身份验证失败或主机密钥不符时，停止重试并报告原因。重连后先核对远端进程、日志和产物，只补做确认未完成且可安全重试的步骤。无法确认执行状态时，保留现场并汇报。不要自行改为本机编译。
