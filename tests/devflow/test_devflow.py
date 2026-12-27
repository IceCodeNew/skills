"""End-to-end tests using real git repositories, age binaries, rsync, and loopback HTTP."""

import http.client
import io
import json
import os
import re
import select
import shlex
import signal
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "devflow/scripts/devflow.py"
BRANCH = "_local/devflow"
STAGES = {
    "requirements": "需求澄清", "design": "方案设计", "review-input": "评审意见收集",
    "development": "开发", "testing": "测试", "review": "代码评审",
    "ci": "推送与流水线监控", "merge": "合并", "delivery": "交付",
}
FEATURE = {"id": "feature", "title": "新功能", "summary": "新增或修改功能", "stages": list(STAGES)}
PR_REVIEW = {"id": "pr-review", "title": "评审已有 PR", "summary": "评审并修复已经提交的 PR", "stages": ["development", "testing", "ci", "delivery"]}
rt = lambda p: p.read_text(encoding="utf-8")
wt = lambda p, s: p.write_text(s, encoding="utf-8")
unq = urllib.parse.unquote_plus


def run(cwd, *args, env, check=True, input=None):
    res = subprocess.run([str(a) for a in args], cwd=cwd, env=env, input=input, capture_output=True, timeout=10, check=False)
    if check and res.returncode != 0:
        raise AssertionError(f"{args} exited {res.returncode}\nstdout: {res.stdout.decode(errors='replace')}\nstderr: {res.stderr.decode(errors='replace')}")
    return res


class Project:
    def __init__(self, base: Path):
        self.base, self.path, self.remote = base, base / "project", base / "remote.git"
        home = base / "home"
        home.mkdir()
        wt(home / ".gitconfig", "")
        self.identity = home / ".config/devflow/age-identity.txt"
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
            "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
        }
        run(base, "git", "init", "-q", "--bare", self.remote, env=self.env)
        run(base, "git", "init", "-q", "-b", "main", self.path, env=self.env)
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        wt(self.path / "README.md", "demo\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "init")
        self.git("remote", "add", "origin", self.remote)

    def git(self, *args, check=True, input=None):
        return run(self.path, "git", *args, env=self.env, check=check, input=input)

    def devflow(self, *args, check=True):
        return run(self.path, sys.executable, CLI, *args, env=self.env, check=check)

    def init(self, check=True):
        return self.devflow("init", check=check)

    def status(self) -> str:
        return self.devflow("status").stdout.decode()

    def tip(self, ref=BRANCH) -> str:
        return self.git("rev-parse", ref).stdout.decode().strip()

    @property
    def workflow(self) -> Path:
        return self.path / ".git/devflow/workflow"

    def entry(self) -> str:
        return rt(self.path / ".git/devflow/AGENTS.md")

    def entry_section(self, title: str) -> str:
        for s in re.split(r"^## ", self.entry(), flags=re.MULTILINE):
            if re.match(rf"\d+\. {re.escape(title)}\n", s):
                return s
        raise AssertionError(f"no section for {title} in:\n{self.entry()}")

    def stage_doc(self, title: str) -> Path:
        return Path(re.search(r"说明文件：`([^`]+)`", self.entry_section(title))[1])

    def snapshot_count(self) -> int:
        return int(self.git("rev-list", "--count", BRANCH).stdout)

    def decrypted_snapshot(self, rev: str = BRANCH) -> tarfile.TarFile:
        blob = self.git("cat-file", "blob", f"{rev}:workflow.tar.age").stdout
        plain = run(self.path, "age", "--decrypt", "--identity", self.identity, env=self.env, input=blob).stdout
        return tarfile.open(fileobj=io.BytesIO(plain))

    def edit_flow(self, fn):
        path = self.workflow / "flow.json"
        data = json.loads(rt(path))
        fn(data)
        wt(path, json.dumps(data, ensure_ascii=False))
        return data


class Server:
    def __init__(self, project: Project):
        self.process = subprocess.Popen(
            [sys.executable, str(CLI), "serve", "--port", "0"],
            cwd=project.path, env=project.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True, text=True, encoding="utf-8",
        )
        with ThreadPoolExecutor(max_workers=1) as reader:
            try:
                line = reader.submit(self.process.stdout.readline).result(timeout=10)
            except TimeoutError:
                self.process.kill()
                line = "startup timeout"
        if not (m := re.search(r"http://127\.0\.0\.1:(\d+)(/\S+/)", line)):
            self.process.kill()
            raise AssertionError(f"no URL in {line!r}: {self.process.communicate(timeout=10)[1]}")
        self.port, self.prefix = int(m[1]), m[2]

    def request(self, method, path, form=None, host=None, origin=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        hdrs = {**({"Origin": origin} if origin is not None else {}), **({"Host": host} if host is not None else {})}
        body = None
        if form is not None:
            body, hdrs["Content-Type"] = urllib.parse.urlencode(form, doseq=True), "application/x-www-form-urlencoded"
        conn.request(method, path, body=body, headers=hdrs)
        res = conn.getresponse()
        text = res.read().decode()
        conn.close()
        return res.status, dict(res.getheaders()), text

    def page(self, query=""):
        st, hdrs, text = self.request("GET", self.prefix + query)
        if st != 200:
            raise AssertionError(f"GET returned {st}: {text}")
        return hdrs, text

    def post(self, action, form, opened=None):
        rev = re.search(r'name="revision" value="([^"]*)"', opened or self.page()[1])[1]
        st, hdrs, text = self.request("POST", self.prefix + action, {**form, "revision": rev})
        if st != 303:
            raise AssertionError(f"POST {action} returned {st}: {text}")
        return hdrs["Location"]

    def close(self):
        self.process.terminate()
        try:
            self.process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.communicate(timeout=10)


class TestCase(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.p = Project(Path(d.name))

    def fail_df(self, *args):
        res = self.p.devflow(*args, check=False)
        self.assertNotEqual(res.returncode, 0)
        return res

    def fail_git(self, *args):
        res = self.p.git(*args, check=False)
        self.assertNotEqual(res.returncode, 0)
        return res


class InitTest(TestCase):
    def test_init_creates_encrypted_snapshot_entry_and_neutral_metadata(self):
        self.p.env["TZ"] = "Asia/Kolkata"
        head = self.p.git("rev-parse", "HEAD").stdout
        self.assertIn(str(self.p.identity), self.p.init().stdout.decode())
        self.assertEqual(self.p.git("ls-tree", "--name-only", BRANCH).stdout.decode().split(), ["workflow.tar.age"])
        blob = self.p.git("cat-file", "blob", f"{BRANCH}:workflow.tar.age").stdout
        self.assertTrue(blob.startswith(b"age-encryption.org/v1") and "需求澄清".encode() not in blob)
        self.assertTrue({"flow.json", "stages/development/STAGE.md"}.issubset(self.p.decrypted_snapshot().getnames()))
        self.assertEqual((self.p.git("rev-parse", "HEAD").stdout, self.p.git("branch", "--show-current").stdout, self.p.git("status", "--porcelain").stdout), (head, b"main\n", b""))
        self.assertRegex(self.p.git("log", "-1", "--format=%an <%ae> %cn <%ce> %ad %cd", "--date=raw", BRANCH).stdout.decode(), r"^devflow <devflow@localhost> devflow <devflow@localhost> \d+ \+0000 \d+ \+0000\n$")
        for name in ("hooks/pre-push", "devflow/pre-push-guard"):
            h = (self.p.path / ".git" / name).read_bytes()
            self.assertTrue(h.startswith(b"#!/bin/sh\n") and b"\r" not in h)
        self.fail_df("init", "--identity", self.p.identity)
        self.assertEqual(self.p.snapshot_count(), 1)

    def test_init_renders_portable_entry_routes_and_delegation(self):
        self.p.init()
        entry = self.p.entry()
        self.assertEqual(re.findall(r"^## \d+\. (.+)$", entry, re.MULTILINE), list(STAGES.values()))
        self.assertRegex(entry, r"\| 评审并修复已有 PR \| [^|]+ \| 评审意见收集 → 开发 → 测试 → 代码评审 → 推送与流水线监控 → 合并 → 交付 \|")
        self.assertRegex(entry, r"\| 只评审，不修改 \| [^|]+ \| 评审意见收集 → 交付 \|")
        self.assertIn("未通过时：回到「开发」", self.p.entry_section("推送与流水线监控"))
        for needle in (f"{shlex.quote(str(CLI))} edit --", f"{shlex.quote(str(CLI))} save", "已有授权", f"在委派内容中写明本文件的路径 `{self.p.path / '.git/devflow/AGENTS.md'}`", "创建子任务", "查询状态", "获取结果", "取消任务", "当前会话完成"):
            self.assertIn(needle, entry)
        self.assertNotIn("用户已经同意", entry)
        self.assertIn("## flow.json", rt(Path(re.search(r"格式和校验规则见 `([^`]+)`", entry)[1])))
        for title in ("开发", "测试", "代码评审", "推送与流水线监控", "合并"):
            self.assertNotRegex(self.p.entry_section(title) + rt(self.p.stage_doc(title)), r"noreply|提交邮箱|提交身份|每个提交|先写测试|P1|squash|GitHub")

    def test_init_rejects_missing_git_and_keys_inside_repositories(self):
        self.p.git("config", "--global", "safe.bareRepository", "explicit")
        linked = self.p.base / "linked"
        self.p.git("worktree", "add", "-q", "--detach", linked)
        for key in (self.p.remote / "secret.txt", linked / "private/key.txt"):
            self.fail_df("init", "--identity", key)
            self.assertFalse(key.exists())
        self.assertEqual(self.p.git("branch", "--list", BRANCH).stdout, b"")
        self.p.env["PATH"] = str(self.p.base / "empty")
        err = self.fail_df("status").stderr.decode()
        self.assertIn("PATH", err)
        self.assertNotIn("Traceback", err)

    def test_git_overrides_do_not_redirect_initialization_to_another_repository(self):
        other = self.p.base / "other"
        self.p.git("init", "-q", other)
        foreign = other / ".git"
        cfg = (foreign / "config").read_bytes()
        self.p.env.update(GIT_DIR=str(foreign), GIT_WORK_TREE=str(other), GIT_COMMON_DIR=str(foreign), GIT_OBJECT_DIRECTORY=str(foreign / "objects"), GIT_INDEX_FILE=str(foreign / "index"))
        self.p.init()
        self.p.devflow("save")
        self.assertEqual((foreign / "config").read_bytes(), cfg)
        self.assertFalse((foreign / "devflow").exists())
        self.assertIn("与流程分支一致", self.p.status())

    @unittest.skipUnless(os.name == "posix", "requires byte paths")
    def test_non_utf8_worktree_and_identity_paths_survive_round_trip(self):
        linked = self.p.base / os.fsdecode(b"linked-\xff")
        self.p.git("worktree", "add", "-q", "--detach", linked)
        self.assertIn(os.fsencode(linked), run(linked, sys.executable, CLI, "status", env=self.p.env).stdout)
        self.p.devflow("init", "--identity", self.p.base / os.fsdecode(b"key-\xff"))
        self.p.devflow("save")
        self.assertEqual(self.p.snapshot_count(), 1)

    def test_initialization_can_retry_after_a_template_read_error(self):
        inst = self.p.base / "devflow"
        run(self.p.base, "cp", "-r", ROOT / "devflow", inst, env=self.p.env)
        (inst / "assets/template/stages/broken.md").symlink_to(self.p.base / "missing")
        self.assertNotEqual(run(self.p.path, sys.executable, inst / "scripts/devflow.py", "init", env=self.p.env, check=False).returncode, 0)
        self.assertFalse(self.p.workflow.exists())
        self.p.init()
        self.assertEqual(self.p.snapshot_count(), 1)


class PushGuardTest(TestCase):
    def setUp(self):
        super().setUp()
        self.p.init()

    def remote_refs(self) -> str:
        return self.p.git("ls-remote", "origin").stdout.decode()

    def test_guard_blocks_all_private_push_vectors_and_allows_project_branches(self):
        tip = self.p.tip()
        self.p.git("tag", "-a", "leak", "-m", "leak", BRANCH)
        child = self.p.git("commit-tree", f"{BRANCH}^{{tree}}", "-p", BRANCH, "-m", "child").stdout.decode().strip()
        merge = self.p.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-p", BRANCH, "-m", "merge").stdout.decode().strip()
        self.p.git("replace", "--graft", merge, "HEAD")
        for refspec in ("--all", f"{BRANCH}:refs/heads/backup", f"{tip}:refs/heads/copy", "leak", f"{child}:refs/heads/child", f"{merge}:refs/heads/merged"):
            with self.subTest(refspec=refspec):
                self.fail_git("push", "origin", refspec)
        self.assertEqual(self.remote_refs(), "")
        self.p.git("push", "origin", "main")
        self.assertIn("refs/heads/main", self.remote_refs())

    def test_guard_blocks_copied_ciphertext_and_damaged_private_refs(self):
        (self.p.path / "archive.bin").write_bytes(self.p.git("show", f"{BRANCH}:workflow.tar.age").stdout)
        for args in (("add", "archive.bin"), ("commit", "-qm", "Copy"), ("rm", "-q", "archive.bin"), ("commit", "-qm", "Remove")):
            self.p.git(*args)
        self.fail_git("push", "origin", "main")
        self.p.git("reset", "--hard", "HEAD~2")
        self.p.git("tag", "archive", BRANCH)
        wt(self.p.path / ".git/refs/heads/_local/devflow", "broken\n")
        self.fail_git("push", "origin", "archive")
        self.assertEqual(self.remote_refs(), "")

    def test_unreadable_snapshot_history_blocks_normal_pushes(self):
        tip = self.p.tip()
        (self.p.path / ".git/objects" / tip[:2] / tip[2:]).rename(self.p.base / "missing-obj")
        self.fail_git("push", "origin", "main")
        self.assertEqual(self.remote_refs(), "")

    def test_guard_detects_tampered_nonexecutable_and_worktree_hooks(self):
        hook = self.p.path / ".git/hooks/pre-push"
        wt(hook, "#!/bin/sh\n# devflow pre-push guard\nexit 0\n")
        self.assertIn("推送保护：未安装", self.p.status())
        self.p.devflow("guard")
        hook.chmod(0o644)
        self.assertIn("推送保护：未安装", self.p.status())
        self.p.devflow("guard")
        self.p.git("config", "extensions.worktreeConfig", "true")
        linked = self.p.base / "linked"
        self.p.git("worktree", "add", "-q", "--detach", linked)
        self.p.git("-C", linked, "config", "--worktree", "core.hooksPath", ".hooks")
        self.assertIn("推送保护：未安装", self.p.status())
        self.p.git("-C", linked, "config", "--worktree", "--unset", "core.hooksPath")
        self.assertIn("推送保护：已安装", self.p.status())


class HookIntegrationTest(TestCase):
    def _install_external(self, orig_src, dispatch='exec "$(dirname "$0")/pre-push.original" "$@"\n'):
        self.p.git("config", "core.hooksPath", ".hooks")
        hook = self.p.path / ".hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        for p, s in ((hook.with_name("pre-push.original"), orig_src), (hook, rt(ROOT / "devflow/assets/pre-push-wrapper") + dispatch)):
            wt(p, s)
            p.chmod(0o755)
        return hook

    def test_unprotected_external_hooks_block_init_across_worktrees_and_overrides(self):
        self.p.git("config", "core.hooksPath", ".husky")
        self.p.env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.hooksPath", GIT_CONFIG_VALUE_0=str(self.p.path / ".git/hooks"))
        self.fail_df("init")
        self.assertEqual(self.p.git("branch", "--list", BRANCH).stdout, b"")
        self.assertTrue((self.p.path / ".git/devflow/pre-push-guard").is_file())
        self.assertRegex(self.p.status(), r"问题：\n(- .*\n)*- 推送保护未安装")
        # Bare repo with linked worktree must also be protected.
        self.p.git("config", "--unset", "core.hooksPath")
        self.p.git("push", "origin", "main")
        self.p.git("-C", self.p.remote, "config", "core.hooksPath", ".hooks")
        linked = self.p.base / "linked"
        self.p.git("-C", self.p.remote, "worktree", "add", "--detach", linked, "main")
        h = linked / ".hooks/pre-push"
        h.parent.mkdir()
        h.write_bytes((ROOT / "devflow/assets/pre-push-wrapper").read_bytes())
        h.chmod(0o755)
        self.assertNotEqual(run(linked, sys.executable, CLI, "init", env=self.p.env, check=False).returncode, 0)

    def test_external_wrapper_allows_pre_init_pushes_preserves_stdin_and_guards_private_ref(self):
        self._install_external("#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\n(Path.home() / 'refs').write_bytes(sys.stdin.buffer.read())\n")
        self.p.git("push", "origin", "main")
        self.assertIn("refs/heads/main", rt(self.p.base / "home/refs"))
        self.p.init()
        self.assertIn("外部管理", self.p.status())
        self.assertIn("devflow：已拒绝推送", self.fail_git("push", "origin", BRANCH).stderr.decode())

    def test_external_and_chained_hooks_preserve_basename_and_refuse_unsafe_links(self):
        dispatch = rt(ROOT / "devflow/references/hooks.md").split("```sh\n", 1)[1].split("```", 1)[0]
        self._install_external('#!/bin/sh\n[ "$(basename "$0")" = pre-push ] || exit 0\necho dispatched >&2\nexit 1\n', dispatch)
        self.p.init()
        self.assertIn(b"dispatched", self.fail_git("push", "origin", "main").stderr)

    def test_existing_local_hook_chaining_and_safety(self):
        hooks = self.p.path / ".git/hooks"
        hooks.mkdir(exist_ok=True)
        hook, outside = hooks / "pre-push", self.p.base / "outside"
        hook.symlink_to(outside)
        self.fail_df("init")
        self.assertFalse(outside.exists())
        hook.unlink()
        wt(hook, "#!/bin/sh\necho original >&2\nexit 1\n")
        hook.chmod(0o755)
        chained = hook.with_name("pre-push.devflow-chained")
        chained.symlink_to(self.p.base / "missing")
        self.fail_df("init")
        chained.unlink()
        wt(hook.with_name("policy"), "blocked by policy")
        wt(hook, '#!/bin/sh\n[ "$(basename "$0")" = pre-push ] || exit 0\ncat "$(dirname "$0")/policy" >&2\nexit 1\n')
        self.p.init()
        self.p.devflow("guard")
        self.assertIn(b"blocked by policy", self.fail_git("push", "origin", "main").stderr)


class WorkflowLifecycleTest(TestCase):
    def setUp(self):
        super().setUp()
        self.p.init()

    def test_task_types_disambiguate_titles_and_render_recovery_paths(self):
        merge_only = {"id": "merge", "title": "只合并", "summary": "合并\nPR", "stages": ["ci", "delivery"]}
        self.p.edit_flow(lambda d: (
            [s.update(title="检查") for s in d["stages"] if s["id"] in ("testing", "review")],
            [s.update(title="检查（testing）") for s in d["stages"] if s["id"] == "ci"],
            d.update(routes=[FEATURE, dict(PR_REVIEW, title=FEATURE["title"]), merge_only]),
        ))
        self.p.devflow("save")
        entry = self.p.entry()
        heads = re.findall(r"^## \d+\. (.+)$", entry, re.MULTILINE)
        self.assertEqual(len(heads), len(set(heads)))
        self.assertIn("| 只合并 | 合并 PR |", entry)
        self.assertIn("「新功能（pr-review）」", self.p.entry_section("检查（testing）（testing）"))
        self.assertIn("回退期间按失败环节指定的路径执行", entry)
        self.assertIn("「只合并」依次重新经过", self.p.entry_section("检查（testing）"))
        self.p.edit_flow(lambda d: d.update(routes=[PR_REVIEW]))
        self.assertIn("不属于任何任务类型", self.fail_df("save").stdout.decode())

    def test_save_validation_atomicity_and_published_retirement(self):
        old_doc = self.p.stage_doc("测试")
        plugins = self.p.workflow / "stages/testing/plugins"
        plugins.mkdir(exist_ok=True)
        wt(plugins / "checks.md", "Intro\n\n# Later\n")
        wt(plugins / "db.md", "# 测试数据库\n使用本地数据库。\n")
        self.p.devflow("save")
        self.assertFalse(old_doc.exists())
        self.assertEqual(self.p.snapshot_count(), 2)
        self.p.devflow("save")
        self.assertEqual(self.p.snapshot_count(), 2)
        sec = self.p.entry_section("测试")
        self.assertIn("checks.md`：checks", sec)
        pub_db = Path(re.search(r"`([^`]+/db.md)`", sec)[1])
        # Rejected placeholder / schema / failure-target edits preserve active published instructions.
        wt(plugins / "db.md", '# DB\n{{示例 {"k": "v"} }}\n')
        self.fail_df("save")
        self.assertEqual(rt(pub_db), "# 测试数据库\n使用本地数据库。\n")
        (plugins / "db.md").unlink()
        self.assertTrue(pub_db.is_file())
        self.p.edit_flow(lambda d: d["stages"][0].pop("on_failure"))
        self.assertIn("on_failure", self.fail_df("save").stdout.decode())
        self.p.devflow("load", "--force")
        fp = self.p.workflow / "flow.json"
        wt(fp, rt(fp).replace('"on_failure": "development"', '"on_failure": "delivery"', 1))
        self.fail_df("save")

    def test_save_rolls_back_on_ref_lock_entry_error_or_mismatched_recipient(self):
        wt(self.p.workflow / "stages/testing/STAGE.md", "# Valid\n")
        prev_entry, orig_tip = self.p.entry(), self.p.git("rev-parse", BRANCH).stdout
        other = self.p.base / "other.key"
        run(self.p.path, "age-keygen", "-o", other, env=self.p.env)
        orig_rec = self.p.git("config", "devflow.recipient").stdout.decode().strip()
        self.p.git("config", "devflow.recipient", run(self.p.path, "age-keygen", "-y", other, env=self.p.env).stdout.decode().strip())
        self.assertIn("devflow.recipient", self.fail_df("save").stderr.decode())
        self.p.git("config", "devflow.recipient", orig_rec)
        lock = self.p.path / ".git/refs/heads/_local/devflow.lock"
        lock.touch()
        self.assertIn("update-ref", self.fail_df("save").stderr.decode())
        self.assertEqual(self.p.entry(), prev_entry)
        lock.unlink()
        entry = self.p.workflow.parent / "AGENTS.md"
        entry.rename(entry.with_suffix(".bak"))
        entry.mkdir()
        self.fail_df("save")
        self.assertEqual(self.p.git("rev-parse", BRANCH).stdout, orig_tip)
        entry.rmdir()
        self.p.devflow("save")
        self.assertEqual(self.p.snapshot_count(), 2)

    def test_status_reports_unsaved_edits_entry_drift_and_identity_errors(self):
        wt(self.p.workflow / "stages/testing/STAGE.md", "# Unsaved\n")
        st = self.p.status()
        self.assertIn("有未保存的修改", st)
        self.assertNotIn("与流程目录不一致", st)
        wt(self.p.path / ".git/devflow/AGENTS.md", "tampered\n")
        self.assertIn("与流程目录不一致", self.p.status())
        self.p.identity.rename(self.p.identity.with_name("moved.txt"))
        self.assertIn(f"身份文件 {self.p.identity} 不存在", self.p.status())
        self.fail_df("save")
        run(self.p.path, "age-keygen", "-o", self.p.identity, env=self.p.env)
        wrong = self.p.status()
        self.assertTrue("无法解密" in wrong and "推送保护：已安装" in wrong)

    def test_load_restores_versions_protects_unsaved_files_and_recovers_from_corruption(self):
        first, stage = self.p.tip(), self.p.workflow / "stages/testing/STAGE.md"
        wt(stage, "# 测试\n\n只运行冒烟测试。\n")
        self.p.devflow("save")
        notes = self.p.workflow / ".notes.md"
        wt(notes, "keep")
        self.assertIn(".notes.md", self.fail_df("load", "--rev", first).stderr.decode())
        notes.unlink()
        wt(stage, "# 未保存\n")
        self.fail_df("load", "--rev", first)
        self.p.devflow("load", "--force", "--rev", first)
        self.assertNotIn("冒烟", rt(stage))
        self.assertEqual(self.p.snapshot_count(), 3)
        # Invalid & non-portable archive paths rejected without corrupting working copy.
        rec = self.p.git("config", "devflow.recipient").stdout.decode().strip()
        for member in ("flow.json", r"..\outside", "C:/outside", "doc:stream"):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tar:
                info = tarfile.TarInfo(member)
                info.size = 2
                tar.addfile(info, io.BytesIO(b"{}"))
            snap = self.p.base / "snap.age"
            snap.write_bytes(run(self.p.path, "age", "-r", rec, env=self.p.env, input=buf.getvalue()).stdout)
            blob = self.p.git("hash-object", "-w", snap).stdout.decode().strip()
            tree = self.p.git("mktree", input=f"100644 blob {blob}\tworkflow.tar.age\n".encode()).stdout.decode().strip()
            old = self.p.git("commit-tree", tree, "-p", BRANCH, "-m", "old").stdout.decode().strip()
            tip = self.p.git("commit-tree", f"{BRANCH}^{{tree}}", "-p", old, "-m", "cur").stdout.decode().strip()
            self.p.git("update-ref", f"refs/heads/{BRANCH}", tip)
            self.fail_df("load", "--rev", old)
        # Failed ref update preserves working copy; intact rev recovers from damaged tip.
        wt(stage, "# 保留\n")
        self.p.devflow("save")
        lock = self.p.path / ".git/refs/heads/_local/devflow.lock"
        lock.touch()
        self.assertIn("update-ref", self.fail_df("load", "--rev", first).stderr.decode())
        self.assertIn("保留", rt(stage))
        lock.unlink()
        damaged = self.p.git("commit-tree", self.p.tip("HEAD^{tree}"), "-p", BRANCH, "-m", "bad").stdout.decode().strip()
        self.p.git("update-ref", f"refs/heads/{BRANCH}", damaged)
        self.p.workflow.rename(self.p.base / "backup")
        self.p.devflow("load", "--rev", first)
        self.assertEqual(self.p.decrypted_snapshot().extractfile("stages/testing/STAGE.md").read(), stage.read_bytes())

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() != 0, "needs POSIX mode enforcement")
    def test_restore_keeps_entry_and_working_copy_in_sync_if_cleanup_fails(self):
        first = self.p.tip()
        wt(self.p.workflow / "stages/testing/STAGE.md", "# v2\n")
        self.p.devflow("save")
        expected = self.p.decrypted_snapshot(first).extractfile("stages/testing/STAGE.md").read()
        pub = self.p.stage_doc("测试").parents[2]
        pub.chmod(0o555)
        try:
            self.p.devflow("load", "--rev", first)
            self.assertEqual(self.p.stage_doc("测试").read_bytes(), expected)
            self.assertEqual((self.p.workflow / "stages/testing/STAGE.md").read_bytes(), expected)
        finally:
            if pub.exists():
                pub.chmod(0o755)


class IntegrationsTest(TestCase):
    def _sync_cmd(self, dest, prefix=""):
        script = rt(ROOT / "devflow/assets/plugins/development/remote-build.md").split("```bash\n", 1)[1].split("```", 1)[0]
        return ["bash", "-c", prefix + script + 'sync_sources "$1"', "bash", dest]

    def test_add_plugin_readonly_install_and_numbering(self):
        inst = self.p.base / "devflow"
        run(self.p.base, "cp", "-r", ROOT / "devflow", inst, env=self.p.env)
        run(self.p.base, "chmod", "-R", "a-w", inst, env=self.p.env)
        self.addCleanup(subprocess.run, ["chmod", "-R", "u+w", str(inst)], check=False)
        cli = inst / "scripts/devflow.py"
        run(self.p.path, sys.executable, cli, "init", env=self.p.env)
        run(self.p.path, sys.executable, cli, "add-plugin", "--stage", "testing", "--template", "testing/services.md", env=self.p.env)
        plugins = self.p.workflow / "stages/testing/plugins"
        self.assertTrue((plugins / "services.md").is_file())
        for n in range(2, 100):
            (plugins / f"services-{n}.md").touch()
        run(self.p.path, sys.executable, cli, "add-plugin", "--stage", "testing", "--template", "testing/services.md", env=self.p.env)
        self.assertTrue((plugins / "services-100.md").is_file())
        self.assertIn("找不到环节", run(self.p.path, sys.executable, cli, "add-plugin", "--stage", "../..", "--template", "unknown.md", env=self.p.env, check=False).stderr.decode())

    def test_sync_default_targets_explicit_files_crlf_and_worktrees(self):
        self.p.init()
        rules, orig = self.p.path / "AGENTS.md", b"# Project\r\n\r\nRules\r\n"
        rules.write_bytes(orig)
        claude = self.p.path / ".claude/CLAUDE.md"
        claude.parent.mkdir()
        wt(claude, "项目规则\n")
        self.p.devflow("sync")
        self.p.devflow("sync")
        cur = rules.read_bytes()
        self.assertTrue(cur.startswith(orig) and b"\n" not in cur.replace(b"\r\n", b"") and cur.count(b"<!-- devflow:begin -->") == 1)
        self.assertIn("<!-- devflow:begin -->", rt(claude))
        suffix = b"More\nLast\r\n"
        rules.write_bytes(orig + b"\r\n<!-- devflow:begin -->\r\nold\r\n<!-- devflow:end -->\r\n" + suffix)
        self.assertIn("指引块已过时", self.p.status())
        self.p.devflow("sync")
        self.assertEqual(rules.read_bytes(), cur + suffix)
        wt(self.p.path / "CLAUDE.md", "# Rules\n")
        self.assertIn("缺少指引块", self.p.status())
        self.p.devflow("sync")
        self.assertIn(f"{self.p.path / 'CLAUDE.md'}（已写入）", self.p.status())
        self.p.git("add", "AGENTS.md")
        self.p.git("commit", "-qm", "pointer")
        linked = self.p.base / ("linked " if os.name != "nt" else "linked")
        self.p.git("worktree", "add", "-q", "--detach", linked)
        self.assertIn(f"指引块：{linked / 'AGENTS.md'}（已写入）", run(linked, sys.executable, CLI, "status", env=self.p.env).stdout.decode())
        if os.name != "nt":
            nl = self.p.base / "two\nlines.md"
            self.p.devflow("sync", "--file", nl)
            self.assertIn(f"{nl}（已写入）", self.p.status())

    def test_sync_rejects_malformed_markers_git_paths_and_external_symlinks(self):
        self.p.init()
        rules, bad = self.p.path / "AGENTS.md", self.p.path / "CLAUDE.md"
        wt(bad, "<!-- devflow:begin -->\nkeep\n")
        self.fail_df("sync")
        self.assertFalse(rules.exists())
        bad.unlink()
        self.p.devflow("sync")
        blk = rt(rules)
        for text in ("<!-- devflow:end -->\n<!-- devflow:begin -->", "<!-- devflow:begin -->", blk * 2):
            wt(rules, text)
            self.assertIn("指引标记异常", self.p.status())
            self.fail_df("sync")
        rules.unlink()
        shared = self.p.base / "shared.md"
        wt(shared, "shared\n")
        bad.symlink_to(shared)
        self.fail_df("sync")
        self.assertIn("工作树以外", self.p.status())
        self.p.devflow("sync", "--file", shared)
        self.assertNotIn("工作树以外", self.p.status())
        linked = self.p.base / "linked"
        self.p.git("worktree", "add", "-q", "--detach", linked)
        (linked / "AGENTS.md").symlink_to(".git")
        for args in ([], ["--file", "AGENTS.md"]):
            self.assertNotEqual(run(linked, sys.executable, CLI, "sync", *args, env=self.p.env, check=False).returncode, 0)

    def test_remote_build_sync_privacy_exclusions_submodules_symlinks_and_stdin(self):
        bscript = rt(ROOT / "devflow/assets/plugins/development/remote-build.md").split("<<'REMOTE_BUILD'\n", 1)[1].split("\nREMOTE_BUILD", 1)[0]
        for build, exp in (("cat >/dev/null", 0), ("false", 1)):
            body = re.sub(r"\{\{测试命令.*?\}\}", "echo tested", re.sub(r"\{\{编译命令.*?\}\}", build, bscript))
            res = run(self.p.path, "bash", "-se", input=(body + "\n").encode(), env=self.p.env, check=False)
            self.assertEqual((res.returncode, res.stdout), (exp, b"tested\n" if exp == 0 else b""))
        dest = self.p.base / "build"
        dest.mkdir(mode=0o700)
        wt(dest / "obsolete", "old")
        wt(self.p.path / ".gitignore", "local.env\n")
        for name in ("local.env", ".env", "local.key", "new source.c"):
            wt(self.p.path / name, name)
        self.p.git("add", ".gitignore", "new source.c")
        run(self.p.path, *self._sync_cmd(dest, "umask 022\n"), env=self.p.env)
        self.assertEqual((dest.stat().st_mode & 0o777, sorted(p.name for p in dest.iterdir())), (0o700, [".gitignore", "README.md", "new source.c"]))
        (self.p.path / "README.md").write_bytes(b"next\n")
        run(self.p.path, *self._sync_cmd(dest), env=self.p.env)
        self.assertEqual((dest / "README.md").read_bytes(), b"next\n")
        self.p.git("push", "origin", "main")
        self.p.git("-C", self.p.remote, "symbolic-ref", "HEAD", "refs/heads/main")
        self.p.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", self.p.remote, "vendor/lib")
        (self.p.path / "vendor/lib/README.md").write_bytes(b"sub")
        (self.p.path / "vendor/lib/.env").write_bytes(b"secret")
        run(self.p.path, *self._sync_cmd(dest), env=self.p.env)
        self.assertEqual((dest / "vendor/lib/README.md").read_bytes(), b"sub")
        self.assertFalse((dest / "vendor/lib/.env").exists())
        self.p.git("submodule", "deinit", "-f", "--", "vendor/lib")
        self.assertNotEqual(run(self.p.path, *self._sync_cmd(dest), env=self.p.env, check=False).returncode, 0)
        src_dir, priv = self.p.path / "config", self.p.base / "priv"
        src_dir.mkdir()
        (src_dir / "s.json").write_bytes(b"ok")
        self.p.git("add", "config/s.json")
        src_dir.rename(self.p.base / "orig")
        priv.mkdir()
        (priv / "s.json").write_bytes(b"secret")
        src_dir.symlink_to(priv, target_is_directory=True)
        self.assertNotEqual(run(self.p.path, *self._sync_cmd(dest), env=self.p.env, check=False).returncode, 0)
        self.assertFalse((dest / "config/s.json").exists())


class EditorTest(TestCase):
    def setUp(self):
        super().setUp()
        self.p.init()
        self.srv = Server(self.p)
        self.addCleanup(self.srv.close)

    def stage_form(self, stage, **chg):
        return {k: v for k, v in {"stage": stage, "title": STAGES[stage], "summary": "摘要", "enabled": "on", "on_failure": "", **chg}.items() if v is not None}

    @contextmanager
    def _hold(self, tag, fn, *args, hook_phase=None, payload=b"go\n", timeout=10):
        entered, release = self.p.base / f"e-{tag}", self.p.base / f"r-{tag}"
        os.mkfifo(entered)
        os.mkfifo(release)
        hook = None
        if hook_phase:
            hook = self.p.path / ".git/hooks/reference-transaction"
            wt(hook, f'#!/bin/sh\n[ "$1" = {hook_phase} ] || exit 0\necho ok > {shlex.quote(str(entered))}\nread -r _ < {shlex.quote(str(release))}\n')
            hook.chmod(0o755)
        with ThreadPoolExecutor(max_workers=1) as pool, entered.open("r+b", buffering=0) as s, release.open("r+b", buffering=0) as r:
            fut = pool.submit(fn, *(args if hook_phase else (*args, entered, release)))
            try:
                self.assertTrue(select.select([s], [], [], timeout)[0])
                yield fut, hook
            finally:
                r.write(payload)
            fut.result()

    def test_editor_renders_no_js_preview_and_edits_stages_docs_plugins_and_routes(self):
        hdrs, page = self.srv.page()
        self.assertEqual(hdrs["Referrer-Policy"], "origin")
        self.assertIn("default-src 'none'", hdrs["Content-Security-Policy"])
        self.assertNotIn("<script", page.lower())
        self.assertEqual(re.findall(r'<article class="node [^"]+">.*?<h3><a [^>]+>([^<]+)</a></h3>', page), list(STAGES.values()))
        self.assertTrue("「推送与流水线监控」未通过，回到「开发」" in page and "@keyframes" in page)
        self.srv.post("stage", self.stage_form("ci", on_failure="testing"))
        self.assertIn("未通过时：回到「测试」", self.p.entry_section("推送与流水线监控"))
        self.srv.post("stage", self.stage_form("testing", confirm="on", on_failure="development"))
        self.assertIn("等用户确认后再进入「代码评审」", self.p.entry_section("测试"))
        self.srv.post("stage", self.stage_form("design", enabled=None))
        self.assertNotIn("方案设计", self.p.entry())
        (self.p.workflow / "stages/testing").rename(self.p.base / "bak")
        self.srv.post("doc", {"stage": "testing", "body": "# 测试\n\n只运行 `make check`。\n"})
        self.assertIn("make check", self.p.decrypted_snapshot().extractfile("stages/testing/STAGE.md").read().decode())
        self.srv.post("plugin", {"stage": "development", "op": "template", "template": "development/remote-build.md"})
        self.assertIn("待填写", self.srv.page("?stage=development")[1])
        self.assertNotIn("remote-build.md", self.p.entry())
        plug = self.p.workflow / "stages/development/plugins/remote-build.md"
        self.srv.post("plugin", {"stage": "development", "op": "update", "name": "remote-build.md", "body": re.sub(r"\{\{[^}]*\}\}", "build-box", rt(plug))})
        self.assertIn("remote-build.md", self.p.entry_section("开发"))
        self.srv.post("plugin", {"stage": "development", "op": "delete", "name": "remote-build.md"})
        self.assertNotIn("remote-build.md", self.p.entry())
        push_only = {"id": "push", "title": "只推送", "summary": "推送", "stages": ["ci", "delivery"]}
        self.p.edit_flow(lambda d: ([s.update(enabled=True) for s in d["stages"] if s["id"] == "design"], [s.update(on_failure="development") for s in d["stages"] if s["id"] == "ci"], d.update(routes=[FEATURE, PR_REVIEW, push_only])))
        self.p.devflow("save")
        self.assertIn("演示路径：推送与流水线监控（未通过） → 开发 → 测试 → 代码评审 → 推送与流水线监控 → 交付 → 完成", self.srv.page("?route=push&fail=ci")[1])
        self.assertIn("tesing", unq(self.srv.post("route", {"op": "update", "route": "feature", "title": "功能", "stages": ["development", "tesing"]})))
        self.srv.post("route", {"route": "pr-review", "op": "update", "title": "评审已有 PR", "summary": "修复 PR", "stages": ["review", "development", "testing", "ci", "delivery"]})
        self.assertIn("| 评审已有 PR | 修复 PR | 开发 → 测试 → 代码评审 → 推送与流水线监控 → 交付 |", self.p.entry())

    def test_editor_security_boundaries_ports_and_malformed_requests(self):
        for port in ("-1", "65536", str(self.srv.port)):
            self.assertIn("端口", self.fail_df("serve", "--port", port).stderr.decode())
        self.assertEqual(self.srv.request("GET", "/")[0], 404)
        for kw in ({"origin": "http://attacker.example"}, {"host": "attacker.example"}):
            self.assertEqual(self.srv.request("POST", self.srv.prefix + "stage", self.stage_form("design", enabled=None), **kw)[0], 403)
        rev = re.search(r'name="revision" value="([^"]*)"', self.srv.page()[1])[1]
        body = urllib.parse.urlencode({**self.stage_form("design", enabled=None), "revision": rev}).encode()
        for send_fn in (
            lambda c: (c.request("POST", self.srv.prefix + "stage", body, {"Content-Length": str(len(body) + 1)}), c.sock.shutdown(1)),
            lambda c: (c.putrequest("POST", self.srv.prefix + "stage"), c.putheader("Content-Length", "-1"), c.endheaders()),
        ):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=5)
            send_fn(c)
            self.assertEqual(c.getresponse().status, 400)
            c.close()
        idle = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=3)
        self.addCleanup(idle.close)
        idle.connect()
        self.assertEqual(self.srv.request("GET", self.srv.prefix)[0], 200)
        outside = self.p.path / ".git/devflow/leak"
        outside.mkdir()
        wt(outside / "STAGE.md", "outside secret\n")
        self.p.edit_flow(lambda d: d["stages"][0].update(id="../../leak"))
        self.assertNotIn("outside secret", self.srv.page("?stage=../../leak")[1])

    def test_stale_page_cannot_overwrite_concurrent_edits(self):
        _, opened = self.srv.page()
        data = self.p.edit_flow(lambda d: next(s for s in d["stages"] if s["id"] == "design").update(enabled=False))
        self.p.devflow("save")
        self.assertIn("页面打开之后", unq(self.srv.post("stage", self.stage_form("design"), opened)))
        self.assertEqual(json.loads(rt(self.p.workflow / "flow.json")), data)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX FIFOs")
    def test_edit_lock_and_graceful_shutdown_across_cli_and_editors(self):
        _, page = self.srv.page()
        script = "from pathlib import Path; import sys; Path(sys.argv[1]).write_bytes(b'x'); open(sys.argv[2], 'rb').read(1); Path('stages/testing/STAGE.md').write_bytes(b'# Agent')"
        with self._hold("1", self.p.devflow, "edit", "--", sys.executable, "-I", "-c", script, payload=b"x", timeout=5):
            self.assertIn("其他会话", unq(self.srv.post("doc", {"stage": "testing", "body": "# Browser"}, page)))
        self.assertEqual(self.p.decrypted_snapshot().extractfile("stages/testing/STAGE.md").read(), b"# Agent")
        other = Server(self.p)
        self.addCleanup(other.close)
        _, opened = other.page()
        with self._hold("2", self.srv.post, "doc", {"stage": "testing", "body": "# First"}, hook_phase="prepared") as (first, hook):
            self.assertIn("其他会话", self.fail_df("save").stderr.decode())
            self.assertEqual(other.request("GET", other.prefix)[0], 503)
            second = other.post("doc", {"stage": "testing", "body": "# Second"}, opened)
            self.srv.process.send_signal(signal.SIGINT)
            with self.assertRaises(subprocess.TimeoutExpired):
                self.srv.process.wait(timeout=1)
        self.assertIn("msg=saved", first.result())
        hook.unlink()
        self.assertIn("其他会话", unq(second))
        self.assertEqual(rt(self.p.workflow / "stages/testing/STAGE.md"), "# First\n")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX FIFOs")
    def test_interrupt_after_ref_update_rolls_back_snapshot(self):
        before, orig = self.p.git("rev-parse", BRANCH).stdout, self.p.entry()
        with self._hold("3", self.srv.post, "doc", {"stage": "testing", "body": "# Interrupted"}, hook_phase="committed") as (_, hook):
            hook.unlink()
            os.killpg(self.srv.process.pid, signal.SIGINT)
            self.srv.process.wait(timeout=5)
        self.assertEqual((self.p.git("rev-parse", BRANCH).stdout, self.p.entry()), (before, orig))


if __name__ == "__main__":
    unittest.main()
