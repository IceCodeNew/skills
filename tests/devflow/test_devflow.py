"""The tests run the real age binaries, so `age` and `age-keygen` must be on PATH."""

import http.client
import io
import json
import os
import re
import select
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "devflow" / "scripts" / "devflow.py"
BRANCH = "_local/devflow"
TEMPLATE_STAGES = {
    "requirements": "需求澄清",
    "design": "方案设计",
    "review-input": "评审意见收集",
    "development": "开发",
    "testing": "测试",
    "review": "代码评审",
    "ci": "推送与流水线监控",
    "merge": "合并",
    "delivery": "交付",
}
TEMPLATE_TITLES = list(TEMPLATE_STAGES.values())


def run(cwd, *args, env, check=True, input=None):
    result = subprocess.run(
        [str(arg) for arg in args],
        cwd=cwd,
        env=env,
        input=input,
        capture_output=True,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"{args} exited with {result.returncode}\n"
            f"stdout: {result.stdout.decode(errors='replace')}\n"
            f"stderr: {result.stderr.decode(errors='replace')}"
        )
    return result


class Project:
    def __init__(self, base: Path):
        self.base = base
        self.path = base / "project"
        self.remote = base / "remote.git"
        home = base / "home"
        home.mkdir()
        (home / ".gitconfig").write_text("")
        self.identity = home / ".config" / "devflow" / "age-identity.txt"
        self.env = {
            **os.environ,
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        run(base, "git", "init", "-q", "--bare", self.remote, env=self.env)
        run(base, "git", "init", "-q", "-b", "main", self.path, env=self.env)
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        (self.path / "README.md").write_text("demo\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "init")
        self.git("remote", "add", "origin", self.remote)

    def git(self, *args, check=True):
        return run(self.path, "git", *args, env=self.env, check=check)

    def devflow(self, *args, check=True):
        return run(self.path, sys.executable, CLI, *args, env=self.env, check=check)

    def init(self):
        return self.devflow("init")

    def init_result(self):
        return self.devflow("init", check=False)

    def status(self) -> str:
        return self.devflow("status").stdout.decode()

    @property
    def workflow(self) -> Path:
        return self.path / ".git" / "devflow" / "workflow"

    def entry(self) -> str:
        return (self.path / ".git" / "devflow" / "AGENTS.md").read_text()

    def entry_section(self, title: str) -> str:
        sections = re.split(r"^## ", self.entry(), flags=re.MULTILINE)
        matches = [s for s in sections if re.match(rf"\d+\. {re.escape(title)}\n", s)]
        if not matches:
            raise AssertionError(f"no section for {title} in:\n{self.entry()}")
        return matches[0]

    def snapshot_count(self) -> int:
        return int(self.git("rev-list", "--count", BRANCH).stdout)

    def decrypted_snapshot(self, rev: str = BRANCH) -> tarfile.TarFile:
        blob = self.git("cat-file", "blob", f"{rev}:workflow.tar.age").stdout
        plain = run(
            self.path, "age", "--decrypt", "--identity", self.identity,
            env=self.env, input=blob,
        ).stdout
        return tarfile.open(fileobj=io.BytesIO(plain))


class Server:
    def __init__(self, project: Project):
        self.process = subprocess.Popen(
            [sys.executable, str(CLI), "serve", "--port", "0"],
            cwd=project.path,
            env=project.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        line = self.process.stdout.readline()
        match = re.search(r"http://127\.0\.0\.1:(\d+)(/\S+/)", line)
        if not match:
            self.process.kill()
            raise AssertionError(f"no URL in {line!r}: {self.process.stderr.read()}")
        self.port = int(match[1])
        self.prefix = match[2]

    def request(self, method, path, form=None, host=None, origin=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        headers = {}
        if origin is not None:
            headers["Origin"] = origin
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form, doseq=True)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        if host is not None:
            headers["Host"] = host
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        text = response.read().decode()
        connection.close()
        return response.status, dict(response.getheaders()), text

    def page(self, query=""):
        status, headers, text = self.request("GET", self.prefix + query)
        if status != 200:
            raise AssertionError(f"GET returned {status}: {text}")
        return headers, text

    def post(self, action, form, opened_page=None):
        if opened_page is None:
            _, opened_page = self.page()
        revision = re.search(r'name="revision" value="([^"]*)"', opened_page)[1]
        status, headers, text = self.request(
            "POST", self.prefix + action, {**form, "revision": revision}
        )
        if status != 303:
            raise AssertionError(f"POST {action} returned {status}: {text}")
        return headers["Location"]

    def close(self):
        self.process.terminate()
        self.process.communicate(timeout=10)


class TestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Project(Path(directory.name))


class InitTest(TestCase):
    def test_init_stores_full_template_encrypted_on_local_branch(self):
        head = self.project.git("rev-parse", "HEAD").stdout

        self.project.init()

        tree = self.project.git("ls-tree", "--name-only", BRANCH).stdout.decode()
        self.assertEqual(tree.split(), ["workflow.tar.age"])
        blob = self.project.git("cat-file", "blob", f"{BRANCH}:workflow.tar.age").stdout
        self.assertTrue(blob.startswith(b"age-encryption.org/v1"))
        self.assertNotIn("需求澄清".encode(), blob)
        names = self.project.decrypted_snapshot().getnames()
        self.assertIn("flow.json", names)
        self.assertIn("stages/development/STAGE.md", names)
        self.assertEqual(self.project.git("rev-parse", "HEAD").stdout, head)
        self.assertEqual(self.project.git("branch", "--show-current").stdout, b"main\n")
        self.assertEqual(self.project.git("status", "--porcelain").stdout, b"")

    def test_entry_lists_every_template_stage_in_order(self):
        self.project.init()

        headings = re.findall(r"^## \d+\. (.+)$", self.project.entry(), re.MULTILINE)
        self.assertEqual(headings, TEMPLATE_TITLES)

    def test_template_sends_pr_review_tasks_straight_to_review_input(self):
        self.project.init()

        self.assertRegex(
            self.project.entry(),
            r"\| 评审并修复已有 PR \| [^|]+ \| 评审意见收集 → 开发 → 测试 → 代码评审 → 推送与流水线监控 → 合并 → 交付 \|",
        )

    def test_entry_says_where_each_failure_returns(self):
        self.project.init()

        section = self.project.entry_section("推送与流水线监控")
        self.assertIn("未通过时：回到「开发」", section)

    def test_snapshot_commits_reveal_no_author_or_time_zone(self):
        self.project.init()

        log = self.project.git("log", "-1", "--format=%an <%ae> %cn <%ce> %ad", "--date=raw", BRANCH)
        self.assertRegex(
            log.stdout.decode(),
            r"^devflow <devflow@localhost> devflow <devflow@localhost> \d+ \+0000\n$",
        )

    def test_entry_tells_sessions_how_to_change_the_workflow(self):
        self.project.init()

        self.assertIn(f"{CLI} save", self.project.entry())

    def test_init_creates_the_default_key_and_says_where_it_is(self):
        result = self.project.init()

        self.assertIn(str(self.project.identity), result.stdout.decode())

    def test_init_never_creates_private_keys_inside_a_linked_worktree(self):
        linked = self.project.base / "linked"
        self.project.git("worktree", "add", "-q", "--detach", linked)
        target = linked / "private" / "key.txt"
        result = self.project.devflow("init", "--identity", target, check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("工作树", result.stderr.decode())
        self.assertFalse(target.parent.exists())
        self.assertEqual(self.project.git("branch", "--list", BRANCH).stdout, b"")

    def test_entry_points_to_the_format_reference(self):
        self.project.init()

        reference = re.search(r"格式和校验规则见 `([^`]+)`", self.project.entry())[1]
        self.assertIn("## flow.json", Path(reference).read_text())

    def test_entry_lets_sessions_run_the_listed_steps_without_asking(self):
        self.project.init()

        self.assertIn("本流程各环节写明要做的操作，用户已经同意", self.project.entry())

    def test_entry_tells_sessions_to_hand_the_entry_to_delegated_sessions(self):
        self.project.init()
        entry_path = self.project.path / ".git" / "devflow" / "AGENTS.md"

        self.assertIn(f"在委派内容中写明本文件的路径 `{entry_path}`", self.project.entry())

        for operation in ("创建子任务", "查询状态", "获取结果", "取消任务", "当前会话完成"):
            self.assertIn(operation, self.project.entry())

    def test_template_routes_read_only_reviews_through_the_review_stages(self):
        self.project.init()

        self.assertRegex(self.project.entry(), r"\| 只评审，不修改 \| [^|]+ \| 评审意见收集 → 交付 \|")

    def test_second_init_is_refused(self):
        self.project.init()

        result = self.project.devflow(
            "init", "--identity", self.project.identity, check=False
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.project.snapshot_count(), 1)


class PushGuardTest(TestCase):
    def setUp(self):
        super().setUp()
        self.project.init()

    def remote_heads(self) -> str:
        return self.project.git("ls-remote", "--heads", "origin").stdout.decode()

    def test_guard_losing_execute_permission_is_reported_and_repairable(self):
        hook = self.project.path / ".git/hooks/pre-push"
        hook.chmod(0o644)
        self.assertIn("推送保护：未安装", self.project.status())
        self.project.devflow("guard")
        self.assertIn("推送保护：已安装", self.project.status())
        self.assertNotEqual(self.project.git("push", "origin", BRANCH, check=False).returncode, 0)

    def test_push_all_is_rejected(self):
        result = self.project.git("push", "origin", "--all", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(BRANCH, result.stderr.decode())
        self.assertNotIn(BRANCH, self.remote_heads())

    def test_push_under_another_name_is_rejected(self):
        result = self.project.git(
            "push", "origin", f"{BRANCH}:refs/heads/backup", check=False
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("backup", self.remote_heads())

    def test_push_of_snapshot_commit_by_hash_is_rejected(self):
        tip = self.project.git("rev-parse", BRANCH).stdout.decode().strip()

        result = self.project.git("push", "origin", f"{tip}:refs/heads/copy", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("copy", self.remote_heads())

    def test_annotated_tag_on_a_snapshot_is_rejected(self):
        self.project.git("tag", "-a", "leak", "-m", "leak", BRANCH)

        result = self.project.git("push", "origin", "leak", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("leak", self.project.git("ls-remote", "origin").stdout.decode())

    def test_commit_built_on_a_snapshot_is_rejected(self):
        child = self.project.git(
            "commit-tree", f"{BRANCH}^{{tree}}", "-p", BRANCH, "-m", "child"
        ).stdout.decode().strip()

        result = self.project.git("push", "origin", f"{child}:refs/heads/child", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("child", self.remote_heads())

    def test_project_branches_still_push(self):
        self.project.git("push", "origin", "main")

        self.assertIn("refs/heads/main", self.remote_heads())


class UnprotectedRepositoryTest(TestCase):
    def test_init_fails_and_status_reports_it_when_hooks_live_outside_git(self):
        self.project.git("config", "core.hooksPath", ".husky")

        result = self.project.init_result()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("core.hooksPath", result.stdout.decode())
        self.assertRegex(self.project.status(), r"问题：\n(- .*\n)*- 推送保护未安装")

    def test_external_hook_preserves_input_and_refuses_private_pushes(self):
        self.project.git("config", "core.hooksPath", ".hooks")
        self.assertNotEqual(self.project.init_result().returncode, 0)
        hook = self.project.path / ".hooks/pre-push"
        hook.parent.mkdir()
        guide = (ROOT / "devflow/SKILL.md").read_text().split("## 外部推送钩子", 1)[1]
        wrapper = guide.split("```sh\n", 1)[1].split("```", 1)[0]
        hook.write_text(wrapper + 'cat > "$HOME/refs"\n')
        hook.chmod(0o755)
        self.project.git("push", "origin", "main")
        self.assertIn("refs/heads/main", (self.project.base / "home/refs").read_text())
        self.assertNotEqual(self.project.git("push", "origin", BRANCH, check=False).returncode, 0)
        self.assertIn("外部管理", self.project.status())


class ExistingHookTest(TestCase):
    def test_existing_pre_push_hook_keeps_running(self):
        marker = self.project.base / "hook-ran"
        hook = self.project.path / ".git" / "hooks" / "pre-push"
        hook.write_text(f'#!/bin/sh\ncat > "{marker}"\n')
        hook.chmod(0o755)
        self.project.init()

        self.project.git("push", "origin", "main")

        self.assertIn("refs/heads/main", marker.read_text())


class EditorTest(TestCase):
    def setUp(self):
        super().setUp()
        self.project.init()
        self.server = Server(self.project)
        self.addCleanup(self.server.close)

    def stage_form(self, stage, **changes):
        form = {
            "stage": stage,
            "title": TEMPLATE_STAGES[stage],
            "summary": "摘要",
            "enabled": "on",
            "on_failure": "",
        }
        form.update(changes)
        return {key: value for key, value in form.items() if value is not None}

    def test_page_runs_without_javascript(self):
        headers, page = self.server.page()

        self.assertNotIn("<script", page.lower())
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("script-src", headers["Content-Security-Policy"])

    def test_preview_treats_a_failure_label_as_an_ordinary_stage_title(self):
        self.server.post("stage", self.stage_form("requirements", title="未通过"))
        self.assertIn("演示路径：未通过 → 方案设计", self.server.page()[1])

    def test_preview_shows_every_enabled_stage(self):
        _, page = self.server.page()

        for title in TEMPLATE_TITLES:
            self.assertIn(title, page)

    def test_preview_demonstrates_pipeline_failure_returning_to_development(self):
        _, page = self.server.page()

        self.assertIn("「推送与流水线监控」未通过，回到「开发」", page)
        self.assertIn("@keyframes", page)

    def test_disabled_stage_leaves_the_entry_and_creates_a_snapshot(self):
        before = self.project.snapshot_count()

        self.server.post("stage", self.stage_form("design", enabled=None))

        self.assertNotIn("方案设计", self.project.entry())
        self.assertEqual(self.project.snapshot_count(), before + 1)

    def test_changed_failure_target_reaches_the_entry(self):
        self.server.post("stage", self.stage_form("ci", on_failure="testing"))

        section = self.project.entry_section("推送与流水线监控")
        self.assertIn("未通过时：回到「测试」", section)

    def test_confirmation_gate_reaches_the_entry(self):
        self.server.post("stage", self.stage_form("testing", confirm="on", on_failure="development"))

        section = self.project.entry_section("测试")
        self.assertIn("等用户确认后再进入「代码评审」", section)

    def test_template_plugin_takes_effect_only_after_it_is_filled(self):
        self.server.post(
            "plugin",
            {"stage": "development", "op": "template", "template": "development/remote-build.md"},
        )
        _, page = self.server.page("?stage=development")
        self.assertIn("待填写", page)
        self.assertNotIn("remote-build.md", self.project.entry())

        plugin = self.project.workflow / "stages" / "development" / "plugins" / "remote-build.md"
        filled = re.sub(r"\{\{[^}]*\}\}", "build-box", plugin.read_text())
        self.server.post(
            "plugin",
            {"stage": "development", "op": "update", "name": "remote-build.md", "body": filled},
        )

        self.assertIn("remote-build.md", self.project.entry_section("开发"))

    def test_deleted_plugin_leaves_the_entry(self):
        self.server.post(
            "plugin",
            {"stage": "ci", "op": "template", "template": "ci/github-actions.md"},
        )
        self.assertIn("github-actions.md", self.project.entry_section("推送与流水线监控"))

        self.server.post("plugin", {"stage": "ci", "op": "delete", "name": "github-actions.md"})

        self.assertNotIn("github-actions.md", self.project.entry())

    def test_page_opened_before_a_chat_edit_cannot_undo_it(self):
        _, opened_page = self.server.page()
        flow = self.project.workflow / "flow.json"
        data = json.loads(flow.read_text())
        next(stage for stage in data["stages"] if stage["id"] == "design")["enabled"] = False
        flow.write_text(json.dumps(data, ensure_ascii=False))
        self.project.devflow("save")

        self.server.post("stage", self.stage_form("design"), opened_page)

        self.assertNotIn("方案设计", self.project.entry())

    def test_any_template_can_be_added_to_any_stage(self):
        self.server.post(
            "plugin",
            {"stage": "testing", "op": "template", "template": "development/remote-build.md"},
        )

        plugin = self.project.workflow / "stages" / "testing" / "plugins" / "remote-build.md"
        self.assertTrue(plugin.is_file())

    def test_stage_instructions_edited_in_the_page_are_saved(self):
        self.server.post("doc", {"stage": "testing", "body": "# 测试\n\n只运行 `make check`。\n"})

        stage = self.project.decrypted_snapshot().extractfile("stages/testing/STAGE.md")
        self.assertIn("make check", stage.read().decode())

    def test_requests_without_the_token_are_refused(self):
        status, _, _ = self.server.request("GET", "/")

        self.assertEqual(status, 404)

    def test_cross_site_form_posts_are_refused(self):
        before = self.project.snapshot_count()

        status, _, _ = self.server.request(
            "POST",
            self.server.prefix + "stage",
            self.stage_form("design", enabled=None),
            origin="http://attacker.example",
        )

        self.assertEqual(status, 403)
        self.assertEqual(self.project.snapshot_count(), before)

    def test_a_short_body_is_rejected_before_processing_the_form(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("POST", self.server.prefix + "stage", b"stage=testing", {"Content-Length": "100"})
        connection.sock.shutdown(1)
        self.assertEqual(connection.getresponse().status, 400)
        self.server.page()

    def test_a_second_editor_cannot_write_during_a_pending_save(self):
        other = Server(self.project)
        self.addCleanup(other.close)
        entered = self.project.base / "entered"
        release = self.project.base / "release"
        os.mkfifo(entered)
        os.mkfifo(release)
        hook = self.project.path / ".git/hooks/reference-transaction"
        hook.write_text(
            '#!/bin/sh\n[ "$1" = prepared ] || exit 0\n'
            f'echo ready > "{entered}"\nread -r line < "{release}"\n'
        )
        hook.chmod(0o755)
        with (
            ThreadPoolExecutor(max_workers=1) as pool,
            entered.open("r+b", buffering=0) as signal,
            release.open("r+b", buffering=0) as resume,
        ):
            first = pool.submit(self.server.post, "doc", {"stage": "testing", "body": "# First"})
            try:
                self.assertTrue(select.select([signal], [], [], 10)[0])
                second = other.post("doc", {"stage": "testing", "body": "# Second"})
            finally:
                resume.write(b"continue\n")
            self.assertIn("msg=saved", first.result())
        self.assertIn("error=", second)
        self.assertEqual((self.project.workflow / "stages/testing/STAGE.md").read_text(), "# First\n")

    def test_negative_content_length_is_refused_without_stalling(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        connection.putrequest("POST", self.server.prefix + "stage")
        connection.putheader("Content-Length", "-1")
        connection.endheaders()

        self.assertEqual(connection.getresponse().status, 400)
        connection.close()

    def test_stage_ids_that_leave_the_workflow_directory_are_not_followed(self):
        outside = self.project.path / ".git" / "devflow" / "leak"
        outside.mkdir()
        (outside / "STAGE.md").write_text("outside the workflow\n")
        flow = self.project.workflow / "flow.json"
        data = json.loads(flow.read_text())
        data["stages"][0]["id"] = "../../leak"
        flow.write_text(json.dumps(data, ensure_ascii=False))

        _, page = self.server.page("?stage=../../leak")

        self.assertNotIn("outside the workflow", page)

    def test_requests_for_a_foreign_host_are_refused(self):
        before = self.project.snapshot_count()

        status, _, _ = self.server.request(
            "POST",
            self.server.prefix + "stage",
            self.stage_form("design", enabled=None),
            host="attacker.example",
        )

        self.assertEqual(status, 403)
        self.assertEqual(self.project.snapshot_count(), before)


ALL_STAGES = list(TEMPLATE_STAGES)


def set_routes(project, routes):
    flow = project.workflow / "flow.json"
    data = json.loads(flow.read_text())
    data["routes"] = routes
    flow.write_text(json.dumps(data, ensure_ascii=False))


FEATURE = {"id": "feature", "title": "新功能", "summary": "新增或修改功能", "stages": ALL_STAGES}
PR_REVIEW = {
    "id": "pr-review",
    "title": "评审已有 PR",
    "summary": "评审并修复已经提交的 PR",
    "stages": ["development", "testing", "ci", "delivery"],
}


class TaskTypeTest(TestCase):
    def setUp(self):
        super().setUp()
        self.project.init()

    def test_entry_lists_each_task_type_with_its_stages(self):
        set_routes(self.project, [FEATURE, PR_REVIEW])

        self.project.devflow("save")

        self.assertIn(
            "| 评审已有 PR | 评审并修复已经提交的 PR | 开发 → 测试 → 推送与流水线监控 → 交付 |",
            self.project.entry(),
        )

    def test_stage_followed_by_different_stages_names_each_task_type(self):
        set_routes(self.project, [FEATURE, PR_REVIEW])

        self.project.devflow("save")

        self.assertIn(
            "- 完成后：按任务类型继续：「新功能」进入「代码评审」；「评审已有 PR」进入「推送与流水线监控」。",
            self.project.entry_section("测试"),
        )

    def test_failure_returns_through_stages_the_task_type_normally_skips(self):
        merge_only = {"id": "merge", "title": "只合并", "summary": "合并已完成的 PR", "stages": ["ci", "delivery"]}
        set_routes(self.project, [FEATURE, PR_REVIEW, merge_only])

        self.project.devflow("save")

        self.assertIn(
            "- 未通过时：回到「开发」，修正后按任务类型继续：「新功能」「只合并」依次重新经过「测试」「代码评审」，"
            "再回到本环节；「评审已有 PR」依次重新经过「测试」，再回到本环节。",
            self.project.entry_section("推送与流水线监控"),
        )

    def test_enabled_stage_in_no_task_type_blocks_the_save(self):
        set_routes(self.project, [PR_REVIEW])

        result = self.project.devflow("save", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("「需求澄清」已启用，但不属于任何任务类型", result.stdout.decode())


class TaskTypeEditorTest(TestCase):
    def setUp(self):
        super().setUp()
        self.project.init()
        set_routes(self.project, [FEATURE, PR_REVIEW])
        self.project.devflow("save")
        self.server = Server(self.project)
        self.addCleanup(self.server.close)

    def test_task_type_edited_in_the_page_reaches_the_entry(self):
        self.server.post(
            "route",
            {
                "route": "pr-review",
                "op": "update",
                "title": "评审已有 PR",
                "summary": "评审并修复已经提交的 PR",
                "stages": ["review", "development", "testing", "ci", "delivery"],
            },
        )

        self.assertIn(
            "| 评审已有 PR | 评审并修复已经提交的 PR | 开发 → 测试 → 代码评审 → 推送与流水线监控 → 交付 |",
            self.project.entry(),
        )

    def test_preview_plays_the_chosen_task_type(self):
        _, page = self.server.page("?route=pr-review")

        self.assertIn(
            "演示路径：开发 → 测试 → 推送与流水线监控（未通过） → 开发 → 测试 → 推送与流水线监控 → 交付 → 完成",
            page,
        )

    def test_preview_follows_a_failure_back_to_a_stage_the_task_type_skips(self):
        push_only = {"id": "push", "title": "只推送", "summary": "推送已提交的改动", "stages": ["ci", "delivery"]}
        set_routes(self.project, [FEATURE, PR_REVIEW, push_only])
        self.project.devflow("save")

        _, page = self.server.page("?route=push&fail=ci")

        self.assertIn(
            "演示路径：推送与流水线监控（未通过） → 开发 → 测试 → 代码评审 → 推送与流水线监控 → 交付 → 完成",
            page,
        )


class PluginFileTest(TestCase):
    def test_plugin_file_written_by_hand_is_listed_after_save(self):
        self.project.init()
        plugins = self.project.workflow / "stages" / "testing" / "plugins"
        plugins.mkdir(parents=True, exist_ok=True)
        (plugins / "database.md").write_text("# 测试数据库\n\n运行 `make db` 启动数据库。\n")

        self.project.devflow("save")

        section = self.project.entry_section("测试")
        self.assertIn("plugins/database.md`：测试数据库", section)


class ReadOnlyInstallTest(TestCase):
    def test_workflow_stays_editable_when_the_skill_is_installed_read_only(self):
        installed = self.project.base / "devflow"
        run(self.project.base, "cp", "-r", ROOT / "devflow", installed, env=self.project.env)
        run(self.project.base, "chmod", "-R", "a-w", installed, env=self.project.env)
        self.addCleanup(subprocess.run, ["chmod", "-R", "u+w", str(installed)])
        cli = installed / "scripts" / "devflow.py"
        run(self.project.path, sys.executable, cli, "init", env=self.project.env)

        run(
            self.project.path, sys.executable, cli, "add-plugin",
            "--stage", "testing", "--template", "testing/services.md", env=self.project.env,
        )
        (self.project.workflow / "stages" / "review" / "STAGE.md").write_text("# 代码评审\n\n只看 diff。\n")

        self.assertTrue((self.project.workflow / "stages" / "testing" / "plugins" / "services.md").is_file())


class RemoteBuildTest(TestCase):
    def test_sync_uses_git_exclusions_and_removes_obsolete_build_sources(self):
        repo = self.project.path
        destination = self.project.base / "build"
        destination.mkdir()
        (destination / "obsolete").write_text("old")
        (repo / ".gitignore").write_text("local.env\n")
        (repo / ".git/info/exclude").write_text("repo.env\n")
        ignore = self.project.base / "ignore"
        ignore.write_text("user.env\n")
        self.project.git("config", "core.excludesFile", ignore)
        for name in ("local.env", "repo.env", "user.env", "new source.c"):
            (repo / name).write_text(name)
        (repo / "README.md").write_text("edited")
        plugin = ROOT / "devflow/assets/plugins/development/remote-build.md"
        script = plugin.read_text().split("```bash\n", 1)[1].split("```", 1)[0]
        run(repo, "bash", "-c", script + 'sync_sources "$1"', "bash", destination, env=self.project.env)

        self.assertEqual(sorted(p.name for p in destination.iterdir()), [".gitignore", "README.md", "new source.c"])
        self.assertEqual((destination / "README.md").read_text(), "edited")


class AddPluginTest(TestCase):
    def test_repeated_template_additions_can_go_beyond_two_digits(self):
        self.project.init()
        plugins = self.project.workflow / "stages/testing/plugins"
        plugins.mkdir(exist_ok=True)
        (plugins / "services.md").touch()
        for number in range(2, 100):
            (plugins / f"services-{number}.md").touch()
        self.project.devflow("add-plugin", "--stage", "testing", "--template", "testing/services.md")
        self.assertTrue((plugins / "services-100.md").is_file())

    def test_template_added_from_the_command_line_lands_in_the_stage(self):
        self.project.init()

        self.project.devflow("add-plugin", "--stage", "testing", "--template", "development/remote-build.md")

        plugin = self.project.workflow / "stages" / "testing" / "plugins" / "remote-build.md"
        self.assertTrue(plugin.is_file())


class StatusTest(TestCase):
    def test_status_flags_an_instruction_file_that_lost_the_pointer(self):
        self.project.init()
        rules = self.project.base / "CLAUDE.md"
        self.project.devflow("sync", "--file", rules)
        rules.write_text("# 我的规则\n")

        self.assertIn(f"{rules}（缺少指引块", self.project.status())

    def test_status_tells_an_outdated_pointer_block_from_a_missing_one(self):
        self.project.init()
        rules = self.project.base / "CLAUDE.md"
        self.project.devflow("sync", "--file", rules)
        rules.write_text("<!-- devflow:begin -->\n旧的指引\n<!-- devflow:end -->\n")

        self.assertIn(f"{rules}（指引块已过时", self.project.status())

    def test_missing_identity_is_named_and_status_still_reports_the_rest(self):
        self.project.init()
        self.project.identity.rename(self.project.identity.with_name("moved.txt"))

        status = self.project.devflow("status", check=False)
        save = self.project.devflow("save", check=False)

        self.assertIn("推送保护：已安装", status.stdout.decode())
        self.assertIn(f"身份文件 {self.project.identity} 不存在", status.stdout.decode())
        self.assertNotEqual(save.returncode, 0)
        self.assertIn(f"身份文件 {self.project.identity} 不存在", save.stderr.decode())

    def test_status_flags_an_entry_file_that_no_longer_matches(self):
        self.project.init()
        (self.project.path / ".git" / "devflow" / "AGENTS.md").write_text("旧内容\n")

        self.assertIn("与流程目录不一致", self.project.status())


class SaveTest(TestCase):
    def test_rejected_plugin_edits_leave_readers_on_the_saved_instructions(self):
        self.project.init()
        plugin = self.project.workflow / "stages/testing/plugins/database.md"
        plugin.parent.mkdir(exist_ok=True)
        plugin.write_text("# 测试数据库\n使用本地数据库。\n")
        self.project.devflow("save")
        section = self.project.entry_section("测试")
        published = Path(re.search(r"`([^`]+/database.md)`", section)[1])

        plugin.write_text("# 测试数据库\n连接 {{主机}}。\n")
        result = self.project.devflow("save", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(published.read_text(), "# 测试数据库\n使用本地数据库。\n")
        plugin.unlink()
        self.assertTrue(published.is_file())

    def test_a_successful_save_retires_the_old_plaintext_instructions(self):
        self.project.init()
        old_doc = Path(re.search(r"说明文件：`([^`]+)`", self.project.entry_section("测试"))[1])
        (self.project.workflow / "stages/testing/STAGE.md").write_text("# 新测试说明\n")
        self.project.devflow("save")
        new_doc = Path(re.search(r"说明文件：`([^`]+)`", self.project.entry_section("测试"))[1])
        self.assertEqual(new_doc.read_text(), "# 新测试说明\n")
        self.assertFalse(old_doc.exists())
        self.assertIn("stages/testing/STAGE.md", self.project.decrypted_snapshot(BRANCH + "~1").getnames())

    def test_snapshot_failure_keeps_the_active_entry_and_previous_revision(self):
        self.project.init()
        previous = self.project.entry()
        flow = self.project.workflow / "flow.json"
        flow.write_text(flow.read_text().replace('"confirm": true', '"confirm": false', 1))
        lock = self.project.path / ".git/refs/heads/_local/devflow.lock"
        lock.touch()
        result = self.project.devflow("save", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.project.entry(), previous)
        self.assertEqual(self.project.snapshot_count(), 1)

    def test_save_refuses_a_recipient_that_cannot_be_decrypted_locally(self):
        self.project.init()
        other = self.project.base / "other.key"
        run(self.project.path, "age-keygen", "-o", other, env=self.project.env)
        recipient = run(self.project.path, "age-keygen", "-y", other, env=self.project.env).stdout.decode().strip()
        self.project.git("config", "devflow.recipient", recipient)
        (self.project.workflow / "stages/testing/STAGE.md").write_text("# 测试\n新规则\n")
        result = self.project.devflow("save", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("devflow.recipient", result.stderr.decode())
        self.assertEqual(self.project.snapshot_count(), 1)

    def test_save_without_changes_adds_no_snapshot(self):
        self.project.init()

        self.project.devflow("save")

        self.assertEqual(self.project.snapshot_count(), 1)

    def test_missing_failure_field_reports_a_configuration_error(self):
        self.project.init()
        path = self.project.workflow / "flow.json"
        flow = json.loads(path.read_text())
        del flow["stages"][0]["on_failure"]
        path.write_text(json.dumps(flow))
        result = self.project.devflow("save", check=False)
        self.assertIn("on_failure", result.stdout.decode())
        self.assertEqual(self.project.snapshot_count(), 1)

    def test_invalid_failure_target_blocks_the_save(self):
        self.project.init()
        flow = self.project.workflow / "flow.json"
        flow.write_text(flow.read_text().replace('"on_failure": "development"', '"on_failure": "delivery"', 1))

        result = self.project.devflow("save", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("delivery", result.stdout.decode() + result.stderr.decode())
        self.assertEqual(self.project.snapshot_count(), 1)


class SyncTest(TestCase):
    def test_sync_adds_one_pointer_and_keeps_existing_rules(self):
        self.project.init()
        rules = self.project.base / "CLAUDE.md"
        rules.write_text("# 我的规则\n\n- 先写测试。\n")

        self.project.devflow("sync", "--file", rules)
        self.project.devflow("sync", "--file", rules)

        text = rules.read_text()
        self.assertTrue(text.startswith("# 我的规则\n\n- 先写测试。\n"))
        self.assertEqual(text.count("<!-- devflow:begin -->"), 1)
        self.assertIn("devflow/AGENTS.md", text)

    def test_default_sync_reaches_the_claude_project_directory(self):
        self.project.init()
        rules = self.project.path / ".claude/CLAUDE.md"
        rules.parent.mkdir()
        rules.write_text("项目规则\n")
        self.project.devflow("sync")
        self.assertIn("<!-- devflow:begin -->", rules.read_text())
        self.assertIn(f"{rules}（已写入）", self.project.status())

    def test_default_sync_rejects_external_links_before_writing_any_target(self):
        self.project.init()
        shared = self.project.base / "shared.md"
        shared.write_text("shared\n")
        (self.project.path / "CLAUDE.md").symlink_to(shared)
        result = self.project.devflow("sync", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.project.path / "AGENTS.md").exists())
        self.assertEqual(shared.read_text(), "shared\n")
        self.project.devflow("sync", "--file", shared)
        self.assertIn("<!-- devflow:begin -->", shared.read_text())

    def test_sync_writes_the_repository_agents_md_by_default(self):
        self.project.init()

        self.project.devflow("sync")

        self.assertIn("devflow/AGENTS.md", (self.project.path / "AGENTS.md").read_text())
        self.assertFalse((self.project.path / "CLAUDE.md").exists())
        self.assertIn(f"指引块：{self.project.path / 'AGENTS.md'}（已写入）", self.project.status())

    def test_sync_also_writes_claude_md_when_the_repository_has_one(self):
        self.project.init()
        (self.project.path / "CLAUDE.md").write_text("# 项目规则\n")

        self.project.devflow("sync")

        for name in ("AGENTS.md", "CLAUDE.md"):
            self.assertIn("devflow/AGENTS.md", (self.project.path / name).read_text())

    def test_each_worktree_checks_its_own_pointer_file(self):
        self.project.init()
        self.project.devflow("sync", "--file", self.project.path / "AGENTS.md")
        self.project.git("add", "AGENTS.md")
        self.project.git("commit", "-q", "-m", "Add the devflow pointer")
        linked = self.project.base / "linked"
        self.project.git("worktree", "add", "-q", linked)

        status = run(linked, sys.executable, CLI, "status", env=self.project.env).stdout.decode()

        self.assertIn(f"指引块：{linked / 'AGENTS.md'}（已写入）", status)


class RollbackTest(TestCase):
    def setUp(self):
        super().setUp()
        self.project.init()
        self.first = self.project.git("rev-parse", BRANCH).stdout.decode().strip()
        stage = self.project.workflow / "stages" / "testing" / "STAGE.md"
        stage.write_text("# 测试\n\n只运行冒烟测试。\n")
        self.project.devflow("save")

    def test_load_restores_an_earlier_version_as_a_new_snapshot(self):
        self.project.devflow("load", "--rev", self.first)

        stage = (self.project.workflow / "stages" / "testing" / "STAGE.md").read_text()
        self.assertNotIn("冒烟", stage)
        self.assertEqual(self.project.snapshot_count(), 3)

    def test_load_refuses_to_discard_unsaved_edits(self):
        stage = self.project.workflow / "stages" / "testing" / "STAGE.md"
        stage.write_text("# 测试\n\n未保存的修改。\n")

        result = self.project.devflow("load", "--rev", self.first, check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("未保存的修改", stage.read_text())


if __name__ == "__main__":
    unittest.main()
