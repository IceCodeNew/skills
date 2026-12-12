from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

BRANCH_NAME = "_local/devflow"
BRANCH = f"refs/heads/{BRANCH_NAME}"
DATA_DIR = "devflow"
ENTRY_FILE = "AGENTS.md"
MIN_GIT = (2, 31)


class DevflowError(Exception):
    pass


def run(
    command: list[str],
    cwd: Path,
    input: bytes | None = None,
    env: dict[str, str] | None = None,
) -> bytes:
    result = subprocess.run(command, cwd=cwd, input=input, env=env, capture_output=True)
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip()
        raise DevflowError(f"命令 {' '.join(command[:3])} 失败：{detail}")
    return result.stdout


def succeeds(command: list[str], cwd: Path) -> bool:
    return subprocess.run(command, cwd=cwd, capture_output=True).returncode == 0


@dataclass(frozen=True)
class Repo:
    top: Path
    common_dir: Path

    @property
    def data_dir(self) -> Path:
        return self.common_dir / DATA_DIR

    @property
    def workflow_dir(self) -> Path:
        return self.data_dir / "workflow"

    @property
    def entry_file(self) -> Path:
        return self.data_dir / ENTRY_FILE

    @contextmanager
    def edit(self) -> Iterator[None]:
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.data_dir / "edit.lock").open("a+b") as lock:
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, PermissionError) as error:
                raise DevflowError("流程正在由其他会话修改。请在保存结束后刷新页面并重试。") from error
            yield

    def git(self, *args: str, input: bytes | None = None, env: dict[str, str] | None = None) -> str:
        return run(["git", *args], self.top, input=input, env=env).decode().strip()

    def git_bytes(self, *args: str) -> bytes:
        return run(["git", *args], self.top)

    def config(self, key: str) -> str | None:
        result = subprocess.run(
            ["git", "config", "--local", "--get", key], cwd=self.top, capture_output=True
        )
        return result.stdout.decode().strip() if result.returncode == 0 else None

    def config_all(self, key: str) -> list[str]:
        result = subprocess.run(
            ["git", "config", "--local", "--get-all", key], cwd=self.top, capture_output=True
        )
        return result.stdout.decode().splitlines() if result.returncode == 0 else []

    def set_config(self, key: str, value: str) -> None:
        self.git("config", "--local", key, value)


def require_git(cwd: Path) -> None:
    version = run(["git", "version"], cwd).decode()
    match = re.search(r"(\d+)\.(\d+)", version)
    if match is None or (int(match[1]), int(match[2])) < MIN_GIT:
        raise DevflowError(f"需要 git {MIN_GIT[0]}.{MIN_GIT[1]} 及以上版本，当前是 {version.strip()}。")


def find_repo(cwd: Path) -> Repo:
    require_git(cwd)
    try:
        top = run(["git", "rev-parse", "--show-toplevel"], cwd).decode().strip()
        common = run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd
        ).decode().strip()
    except DevflowError as error:
        raise DevflowError(f"当前目录不在 git 工作树中：{cwd}") from error
    return Repo(top=Path(top), common_dir=Path(common))
