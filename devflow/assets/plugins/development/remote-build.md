# 远程编译机

在远程编译机上编译和运行测试，本机只用于编辑代码。只改文档的任务不使用本插件。

## 版本来源

同步清单不包含 `.git`。脚本通过 `DEVFLOW_VERSION`（`git describe --always`，有未提交改动时追加 `-dirty`）和 `DEVFLOW_COMMIT` 传递版本信息，映射给项目构建参数，例如 `make VERSION="$DEVFLOW_VERSION"`。若构建必须直接运行 Git，从远端准备独立构建副本并核对提交和标签；不要复制本机 `.git`、私有分支或凭据。

## 同步代码

同步前核对 `git ls-files --cached --recurse-submodules` 清单和实际改动，排除凭据和私有文件；不要自行暂存。确认目标目录专用于构建，每次同步都会删除清单外文件（包括旧产物）。确认后在同一 Bash 会话中执行，路径含单引号时按 Bash 单引号规则转义。

```bash
sync_sources() (
    set -euo pipefail
    root=$(git rev-parse --show-toplevel)
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    git -C "$root" submodule status --recursive >"$tmp/submodules"
    if grep -q '^[-U]' "$tmp/submodules"; then
        echo '子模块尚未初始化或存在冲突。请准备好完整源码后重试。' >&2
        exit 1
    fi
    git -C "$root" ls-files -z --cached --recurse-submodules >"$tmp/files"
    mkdir -m 700 "$tmp/src"
    python3 - "$root" "$tmp/files" "$tmp/src" <<'STAGE_SOURCES'
import hashlib, os, stat, sys
from contextlib import ExitStack
from pathlib import Path

root, manifest, staging = map(Path, sys.argv[1:])

def capture(path, copy):
    with ExitStack() as stack:
        dfd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
        stack.callback(os.close, dfd)
        try:
            for part in path.parts[:-1]:
                dfd = os.open(part, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dfd)
                stack.callback(os.close, dfd)
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
        except FileNotFoundError:
            return None
        stack.callback(os.close, fd)
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode):
            sys.exit(f"需要单独确认的非普通文件：{path}")
        src = stack.enter_context(os.fdopen(fd, "rb", closefd=False))
        out = None
        if copy:
            dst = staging / path
            dst.parent.mkdir(parents=True, exist_ok=True)
            out = stack.enter_context(dst.open("wb"))
            dst.chmod(mode & 0o777)
        digest = hashlib.sha256()
        while chunk := src.read(1 << 20):
            digest.update(chunk)
            if out:
                out.write(chunk)
        return mode, digest.digest()

paths = [Path(os.fsdecode(r)) for r in manifest.read_bytes().split(b"\0") if r]
paths = [p for p in paths if p.name != ".env" and not p.name.endswith((".key", ".pem"))]
snapshot = {p: capture(p, True) for p in paths}
for p, expected in snapshot.items():
    if capture(p, False) != expected:
        sys.exit(f"准备源码期间文件发生变化：{p}。请重新同步。")
STAGE_SOURCES
    git -C "$root" ls-files -z --cached --recurse-submodules >"$tmp/current"
    cmp "$tmp/files" "$tmp/current"
    if [ -n "${commit:-}" ]; then
        after=$(git -C "$root" status --porcelain --untracked-files=normal --ignore-submodules=none)
        if [ "$(git -C "$root" rev-parse --verify HEAD)" != "$commit" ] || [ "$after" != "$changes" ]; then
            echo '准备源码期间版本或工作树状态有变化，请重新同步。' >&2
            exit 1
        fi
    fi
    rsync -azsc --chmod=go-rwx --delete --exclude=.git "$tmp/src/" "$1/"
)
```

```bash
set -euo pipefail
host='{{SSH 主机别名，例如 build-box}}'
remote_dir='{{远程目录，例如 src/app}}'
: "${remote_dir:?必须指定远程构建目录}"
q() { python3 -c 'import shlex, sys; print(shlex.quote(sys.argv[1]))' "$1"; }
commit='' version=''
if commit=$(git rev-parse --verify --quiet HEAD); then
    if git -C "$(git rev-parse --show-toplevel)" ls-files -v --full-name --recurse-submodules | LC_ALL=C grep '^[a-zS] ' >/dev/null; then
        echo '存在设置了 assume-unchanged 或 skip-worktree 的文件，无法核对构建版本。请先确认文件状态。' >&2
        exit 1
    fi
    version=$(git describe --always)
    changes=$(git status --porcelain --untracked-files=normal --ignore-submodules=none)
    [ -n "$changes" ] && version="$version-dirty"
fi
quoted_dir=$(q "$remote_dir")
quoted_version=$(q "$version")
ssh "$host" "umask 077 && mkdir -p -- $quoted_dir && chmod 700 -- $quoted_dir"
sync_sources "$host:$remote_dir"
```

同步仅包含已跟踪文件（含已初始化子模块），排除 `.env`、`*.key`、`*.pem` 和未跟踪文件，遇到符号链接即停止，需要支持 `dir_fd` 的 POSIX 环境。

## 编译和测试

```bash
ssh "$host" "cd -- $quoted_dir && env DEVFLOW_COMMIT=$commit DEVFLOW_VERSION=$quoted_version bash -se" <<'REMOTE_BUILD'
{
    {{编译命令，例如 make build}}
    {{测试命令，例如 make test}}
} </dev/null
REMOTE_BUILD
```

需要产物时用 `rsync` 取回。SSH 暂时性中断时依次等待 2、5、10 秒重试（最多 3 次）；认证失败或主机密钥不符时停止并报告。重连后核对远端状态，只补做未完成且可安全重试的步骤，不要自行改为本机编译。
