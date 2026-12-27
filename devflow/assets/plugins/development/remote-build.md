# 远程编译机

远端编译测试、本机仅改代码（纯文档跳过）。不含 `.git`，以 `DEVFLOW_VERSION`/`DEVFLOW_COMMIT` 传版本（需 Git 则远端独立克隆核对提交，勿拷 `.git`/私有分支/凭据）。同步前核对 `git ls-files --cached --recurse-submodules`（勿自暂存），确认远端目录专用且会删清单外文件；仅同步已跟踪普通文件（含已初始化子模块），排除 `.env`/`*.key`/`*.pem` 与未跟踪文件，遇软链即停（需 `dir_fd` POSIX）。

```bash
sync_sources() (
    set -eu
    root=$(git rev-parse --show-toplevel); tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
    git -C "$root" submodule status --recursive | grep -q '^[-U]' && { echo '子模块未初始化或有冲突。' >&2; exit 1; }
    git -C "$root" ls-files -z --cached --recurse-submodules >"$tmp/files"; mkdir -m 700 "$tmp/src"
    python3 - "$root" "$tmp/files" "$tmp/src" <<'STAGE_SOURCES'
import hashlib, os, stat, sys
from contextlib import ExitStack
from pathlib import Path
root, manifest, staging = map(Path, sys.argv[1:])
def cap(p, copy):
    with ExitStack() as st:
        d = os.open(root, os.O_DIRECTORY | os.O_RDONLY); st.callback(os.close, d)
        try:
            for part in p.parts[:-1]:
                d = os.open(part, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=d); st.callback(os.close, d)
            fd = os.open(p.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=d)
        except FileNotFoundError: return None
        st.callback(os.close, fd); m = os.fstat(fd).st_mode
        if not stat.S_ISREG(m): sys.exit(f"非普通文件：{p}")
        src, out, h = st.enter_context(os.fdopen(fd, "rb", closefd=False)), None, hashlib.sha256()
        if copy:
            dst = staging / p; dst.parent.mkdir(parents=True, exist_ok=True)
            out = st.enter_context(dst.open("wb")); dst.chmod(m & 0o777)
        while c := src.read(1 << 20):
            h.update(c)
            if out: out.write(c)
        return m, h.digest()
snap = {p: cap(p, True) for r in manifest.read_bytes().split(b"\0") if r and (p := Path(os.fsdecode(r))).name != ".env" and not p.name.endswith((".key", ".pem"))}
if any(cap(p, False) != v for p, v in snap.items()): sys.exit("准备源码期间文件变化，请重同步。")
STAGE_SOURCES
    git -C "$root" ls-files -z --cached --recurse-submodules >"$tmp/cur" && cmp "$tmp/files" "$tmp/cur"
    if [ -n "${commit:-}" ]; then
        after=$(git -C "$root" status --porcelain --untracked-files=normal --ignore-submodules=none)
        [ "$(git -C "$root" rev-parse --verify HEAD)" = "$commit" ] && [ "$after" = "$changes" ] || { echo '版本变化，请重试。' >&2; exit 1; }
    fi
    rsync -azsc --chmod=go-rwx --delete --exclude=.git "$tmp/src/" "$1/"
)
```

```bash
set -euo pipefail
host='{{SSH 主机别名，例如 build-box}}' remote_dir='{{远程目录，例如 src/app}}'
: "${remote_dir:?必须指定远程构建目录}"
q() { python3 -c 'import shlex, sys; print(shlex.quote(sys.argv[1]))' "$1"; }
commit='' version=''
if commit=$(git rev-parse --verify --quiet HEAD); then
    git -C "$(git rev-parse --show-toplevel)" ls-files -v --full-name --recurse-submodules | LC_ALL=C grep -q '^[a-zS] ' && { echo '存在 assume-unchanged/skip-worktree 文件。' >&2; exit 1; }
    version=$(git describe --always); changes=$(git status --porcelain --untracked-files=normal --ignore-submodules=none)
    [ -n "$changes" ] && version="$version-dirty"
fi
qd=$(q "$remote_dir") qv=$(q "$version")
ssh "$host" "umask 077 && mkdir -p -- $qd && chmod 700 -- $qd"
sync_sources "$host:$remote_dir"
ssh "$host" "cd -- $qd && env DEVFLOW_COMMIT=$commit DEVFLOW_VERSION=$qv bash -se" <<'REMOTE_BUILD'
{
    {{编译命令，例如 make build}}
    {{测试命令，例如 make test}}
} </dev/null
REMOTE_BUILD
```

产物用 `rsync` 取回。SSH 中断按 2/5/10 秒最多重试 3 次，认证/主机密钥错即停；重连后仅补未完成可重试步骤，勿改本机编译。
