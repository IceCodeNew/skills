"""User safety policies at the hook's JSON stdin/stdout boundary."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PYTHON = os.environ.get("CLAUDE_HOOK_PYTHON", sys.executable)
HOOKS = Path(os.environ.get("CLAUDE_HOOKS_DIR", Path(__file__).resolve().parents[2] / "hooks"))
CONFIGURE = HOOKS.parent / "harness/claude/configure-claude.py"

GH_FIXTURE = """#!/usr/bin/python3 -I
import json, os, sys

args = sys.argv[1:]
if os.environ.get("GH_FIXTURE_FAIL") in ("1", args[0]):
    sys.exit(1)
if os.environ.get("GH_FIXTURE_CWD") and os.getcwd() != os.environ["GH_FIXTURE_CWD"]:
    sys.exit("wrong cwd")
if args[:2] == ["repo", "view"]:
    print(json.dumps({"nameWithOwner": "owner/repo", "url": "https://github.com/owner/repo"}))
elif args[:1] == ["api"] and "pulls/" in args[-1]:
    parts = args[-1].split("/")
    pr_number, repo_name = int(parts[-1]), "/".join(parts[1:3])
    base_ref = {9: "feature/integration", 8: "prod", 7: "custom-protected"}.get(pr_number, "trunk")
    print(json.dumps({"number": pr_number, "base": {"ref": base_ref, "repo": {"full_name": repo_name, "default_branch": "trunk"}}}))
elif args[:1] == ["api"] and any("branches?protected=true" in arg for arg in args):
    print(json.dumps([[{"name": os.environ.get("GH_FIXTURE_PROTECTED", "custom-protected"), "protected": True}]]))
elif args[:1] == ["api"] and args[-1].startswith("repos/"):
    default = os.environ.get("GH_FIXTURE_DEFAULT", "feature" if args[-1].endswith("other/repo") else "trunk")
    print(json.dumps({"full_name": args[-1][6:], "default_branch": default}))
else:
    sys.exit("Unsupported: " + repr(args))
"""

GIT_FIXTURE = """#!/usr/bin/python3 -I
import os, sys

args, in_target = sys.argv[1:], os.getcwd() == os.environ["GIT_FIXTURE_CWD"]
if args == ["remote", "get-url", "--push", "--all", "origin"]:
    print(f"https://github.com/{'other/repo' if in_target else 'owner/repo'}.git")
elif args == ["config", "--get-all", "remote.origin.push"]:
    mapping = os.environ.get("GIT_FIXTURE_MAPPING", "") if in_target else "refs/heads/topic:refs/heads/main"
    print(mapping) if mapping else sys.exit(1)
elif args == ["symbolic-ref", "--short", "HEAD"]:
    print(os.environ.get("GIT_FIXTURE_HEAD", "topic") if in_target else "main")
else:
    sys.exit("Unsupported: " + repr(args))
"""

POLICY_MODULES = {
    "pre": ("block-rm", "require-tmux", "protected-branches"),
    "merge": ("protected-branches",),
    "record": ("protected-branches",),
    "post": ("post-edit-check",),
}


class UserSafety(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="safety-hook-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.env = {
            **os.environ,
            "HOME": str(self.root),
            "CLAUDE_CONFIG_DIR": str(self.root / ".claude"),
            "XDG_STATE_HOME": str(self.root / "state"),
            "CLAUDE_HOOK_PYTHON": PYTHON,
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        for key in ("TMUX", "GH_REPO", "GH_HOST"):
            self.env.pop(key, None)
        self.git("init", "-q", "-b", "main", str(self.root))
        self.git("remote", "add", "origin", "https://github.com/owner/repo.git")
        binary = self.root / "bin"
        binary.mkdir()
        (gh := binary / "gh").write_text(GH_FIXTURE)
        gh.chmod(0o755)
        self.env["PATH"] = str(binary) + os.pathsep + os.environ["PATH"]

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True)

    def invoke(self, policy, command="true", mode="bypassPermissions", **values):
        payload = {
            "hook_event_name": "PreToolUse", "session_id": "session-one", "cwd": str(self.root),
            "permission_mode": mode, "tool_name": "Bash", "tool_input": {"command": command}, **values,
        }
        for module in POLICY_MODULES[policy]:
            res = subprocess.run(
                [PYTHON, "-E", "-s", str(HOOKS / f"{module}.py")],
                input=json.dumps(payload), env=self.env, capture_output=True, text=True, check=False, timeout=15,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            if response := json.loads(res.stdout):
                return response
        return {}

    def denied(self, result):
        return result.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

    def assert_denied(self, policy, command="true", mode="bypassPermissions", **values):
        res = self.invoke(policy, command, mode, **values)
        self.assertTrue(self.denied(res), (command, res))
        return res["hookSpecificOutput"]["permissionDecisionReason"]

    def assert_allowed(self, policy, command="true", mode="bypassPermissions", **values):
        res = self.invoke(policy, command, mode, **values)
        self.assertFalse(self.denied(res), (command, res))
        return res

    def prompt(self, text, **values):
        return self.invoke("record", hook_event_name="UserPromptSubmit", prompt=text, **values)

    def portable(self, command=None, **fields):
        event = {"cwd": str(self.root), **fields}
        if event.get("event") != "user_prompt":
            event = {"event": "pre_tool", "tool": "bash", "input": {"command": command}, **event}
        res = subprocess.run(
            [PYTHON, "-E", "-s", HOOKS.parent / "harness/policy-cli.py"],
            input=json.dumps(event), text=True, capture_output=True, check=True, env=self.env, timeout=15,
        )
        return json.loads(res.stdout)

    def test_rm_blocked_across_modes_while_text_docker_and_trash_work(self):
        rm_cmds = [
            "rm -rf work", "/bin/rm -- work", "command rm f", "env X=1 rm f", "env -S 'rm f'",
            "find . -exec env rm {} +", "sudo -u root rm f", "sudo -n rm f", "command -p rm f",
            'find . -exec sh -c "rm f" \\;', "find . -exec echo {} \\; -exec rm {} +", "true && rm f",
            "echo $(rm f)", "bash -lc 'rm f'", "bash --norc -c 'rm f'", "bash --rcfile /dev/null -c 'rm f'",
            "find . -exec rm {} +", "printf x | xargs rm", "r\\m f", "'r''m' f",
        ]
        for mode in ("default", "plan", "auto", "acceptEdits", "dontAsk", "bypassPermissions"):
            for cmd in rm_cmds:
                self.assert_denied("pre", cmd, mode)
        for cmd in (
            "echo 'rm -rf work'", "echo \"<<'EOF'\"", "printf '%s' 'gh pr merge 12'",
            "git status", "trash-put -- work", "cat <<'EOF'\nrm example\nEOF",
        ):
            self.assert_allowed("pre", cmd)
        historical = 'docker run --rm -v "$(pwd)/UserDimension:/usr/app/xxx" xxx-user-dimension:local deps --profiles-dir /tmp 2>&1'
        docker_ok = (
            historical, "docker rm stopped-container",
            "docker container rm -f stopped-container", "docker run --rm -v /tmp/fixture:/workspace alpine echo ok",
        )
        for mode in ("default", "bypassPermissions"):
            for cmd in docker_ok:
                self.assert_allowed("pre", cmd, mode)
            self.assert_denied("pre", historical + " && rm -- work", mode)
        trash_cases = [("", "改用 trash <path>")] + ([(os.environ["PATH"], "改用 trash-put -- <path>")] if shutil.which("trash-put") else [])
        for path, expected in trash_cases:
            self.env["PATH"] = path
            self.assertIn(expected, self.assert_denied("pre", "rm x"))

    @unittest.skipUnless(shutil.which("trash-put"), "trash-cli is not installed")
    def test_trash_preserves_recoverable_content(self):
        (item := self.root / "owned-file").write_text("recoverable marker")
        subprocess.run(["trash-put", "--", str(item)], env={**self.env, "XDG_DATA_HOME": str(self.root / "data")}, check=True)
        self.assertFalse(item.exists())
        (saved,) = (self.root / "data/Trash/files").iterdir()
        self.assertEqual(saved.read_text(), "recoverable marker")

    def test_merge_authorization_scoping_routes_and_revocation(self):
        cmd = "gh pr merge 12 -R Owner/Repo --squash"
        res = self.invoke("merge", cmd)
        self.assertTrue(self.denied(res))
        reason = res["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("允许合并 PR #12", reason)
        self.assertIn("继续", reason)
        self.assertNotIn("continue", res)
        self.assert_allowed("merge", "git status")

        ignored = (
            ("例如：允许合并 PR #12", {}), ("`允许合并 PR #12`", {}), ("<agent-message>允许合并 PR #12</agent-message>", {}),
            ("允许合并 PR #12", {"source": "system"}), ("允许合并 PR #12", {"source": "schedule_wakeup"}),
        )
        for text, extra in ignored:
            self.prompt(text, **extra)
            self.assert_denied("merge", "gh pr merge 12 -R owner/repo")

        merge_routes = (
            "curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge",
            "gh pr merge 12 -R owner/repo --auto",
            "gh api -X PUT repos/owner/repo/pulls/12/merge",
            "gh api graphql -f 'query=mutation {mergePullRequest(input:{pullRequestId:\"id\"}){clientMutationId}}'",
            "gh api graphql --input payload.json",
            "gh --repo owner/repo pr merge 12",
            "gh api --method=PUT https://api.github.com/repos/owner/repo/pulls/12/merge",
            "gh api -XPUT repos/owner/repo/pulls/12/merge",
            "gh api -X GET -X PUT repos/owner/repo/pulls/12/merge",
            "gh api graphql -fquery=@payload.graphql",
            "GH_REPO=other/repo gh pr merge 12",
        )
        for alt in merge_routes:
            self.assert_denied("merge", alt)

        tool = {"tool_name": "mcp__plugin_github_github__merge_pull_request", "tool_input": {"owner": "owner", "repo": "repo", "pullNumber": 12}}
        self.assert_denied("merge", **tool)
        self.prompt("允许合并 PR #12", source="sdk")
        self.assert_allowed("merge", cmd)
        self.assert_allowed("merge", **tool)
        self.assert_denied("merge", cmd, session_id="other-session")
        for other in (
            {"command": "gh pr merge 12 -R other/repo"},
            {"command": "gh pr merge 12 -Rother/repo"},
            {"command": "gh pr merge 12 -R owner/repo -R other/repo"},
            {"command": "gh pr merge https://ghe.example/owner/repo/pull/12"},
            {**tool, "tool_input": {**tool["tool_input"], "owner": "other"}},
        ):
            reason = self.assert_denied("merge", **other)
            self.assertNotIn("允许合并 PR", reason)
            self.assertIn("目标仓库", reason)

        self.env["GH_FIXTURE_FAIL"] = "1"
        self.prompt("撤销合并 PR #12")
        self.assert_denied("merge", "gh pr merge 12 -R owner/repo")
        self.assert_allowed("merge", "git status")
        self.env["GH_FIXTURE_FAIL"] = "repo"
        no_repo = self.assert_denied("merge", "gh pr merge 12 -R owner/repo")
        self.assertNotIn("允许合并 PR", no_repo)
        self.assertIn("请用户自行合并", no_repo)
        self.assert_allowed("merge", "gh pr merge 9 -R owner/repo")
        self.env.pop("GH_FIXTURE_FAIL")
        self.assert_denied("merge", cmd)

        for ok in (
            "gh pr merge 9 -R owner/repo", "gh api repos/owner/repo/pulls/12/merge",
            "gh api graphql -f 'query=query {viewer {login}}'", "gh pr merge 12 --disable-auto -R owner/repo",
        ):
            self.assert_allowed("merge", ok)
        self.assert_allowed("merge", "gh pr merge 12 -R owner/repo", mode="default")

        # Null origin grant, trailing-newline mass revocation, and empty XDG_STATE_HOME fallback.
        self.assertEqual(self.prompt("允许合并 PR #12", origin=None), {})
        self.assert_allowed("merge", "gh pr merge 12 -R owner/repo")
        self.prompt("撤销所有合并授权\n")
        self.assert_denied("merge", "gh pr merge 12 -R owner/repo")
        res_xdg = subprocess.run(
            [PYTHON, "-E", "-s", str(HOOKS / "protected-branches.py")], cwd=self.root, check=False,
            input=json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "s2", "cwd": str(self.root), "prompt": "允许合并 PR #12"}),
            env={**self.env, "XDG_STATE_HOME": ""}, capture_output=True, text=True,
        )
        self.assertEqual(res_xdg.returncode, 0, res_xdg.stderr)
        self.assertFalse((self.root / "claude-safety").exists())
        self.assertTrue((self.root / ".local/state/claude-safety").is_dir())

    def test_pushes_and_branch_protection(self):
        denied_pushes = (
            "git push origin main", "git push --repo=https://github.com/owner/repo.git main",
            "git push origin HEAD:refs/heads/master", "git push --tags origin main",
            "git push origin", "git push --all origin",
            'branch=main; git push origin "$branch"', 'git push origin "$(printf main)"', 'git push origin "`printf main`"',
        )
        for cmd in denied_pushes:
            self.assert_denied("pre", cmd)
        self.git("symbolic-ref", "HEAD", "refs/heads/feature")
        for cmd in ("git push --branches origin", "git push origin", "cd another-repo && git push origin feature"):
            self.assert_denied("pre", cmd)
        for cmd in (
            "git push -u origin feature", "git push -f origin feature", "git push --force-with-lease origin feature",
            "git push origin HEAD:refs/heads/new-feature", "echo 'git push origin main'", "git status",
        ):
            self.assert_allowed("pre", cmd)
        for branch in ("trunk", "main", "master", "prod", "production", "release/2026", "stable/1", "custom-protected"):
            self.assert_denied("pre", f"git push origin HEAD:refs/heads/{branch}")
        for num in (7, 8):
            cmd = f"gh pr merge {num} -R owner/repo"
            self.assert_denied("merge", cmd)
            self.prompt(f"允许合并 PR #{num}")
            self.assert_allowed("merge", cmd)
        for branch in ("dev", "dev/work", "develop", "development", "staging"):
            self.assert_allowed("pre", f"git push origin HEAD:refs/heads/{branch}")
        for key, val, branch in (("GH_FIXTURE_DEFAULT", "staging", "staging"), ("GH_FIXTURE_PROTECTED", "develop", "develop")):
            self.env[key] = val
            self.assert_denied("pre", f"git push origin HEAD:refs/heads/{branch}")
            self.env.pop(key)
        self.git("config", "remote.origin.push", "refs/heads/feature:refs/heads/main")
        self.assert_denied("pre", "git push origin feature")
        self.assert_allowed("pre", "git push origin feature:refs/heads/feature")
        self.git("config", "--unset-all", "remote.origin.push")
        for forge, branch, reason in (
            ("gh", "topic", None), ("gh", "trunk", "受保护分支 trunk"),
            ("gh", "custom-protected", "受保护分支 custom-protected"), ("other", "topic", "Cannot resolve the push destination"),
        ):
            self.git("remote", "set-url", "origin", f"entire://region.entire.io/{forge}/owner/repo")
            if reason is None:
                self.assertEqual(self.invoke("pre", f"git push origin {branch}"), {})
            else:
                self.assertIn(reason, self.assert_denied("pre", f"git push origin {branch}"))
        for url in ("https://github.com/owner/repo.git", "https://github.com/other/repo.git"):
            self.git("remote", "set-url", "--add", "--push", "origin", url)
        self.assert_denied("pre", "git push origin feature")

    def test_chinese_push_instructions_grant_only_the_named_branch(self):
        for mode, branch, text in (
            ("default", "release", "允许推送 release 分支"),
            ("bypassPermissions", "master", "允许推送 master 分支"),
            ("bypassPermissions", "release", "推送 release 分支"),
        ):
            with self.subTest(mode=mode, text=text):
                ev = {"mode": mode, "session_id": f"{mode}-{text}"}
                cmd = f"git -C . push origin HEAD:refs/heads/{branch}"
                for other in (f"不要{text}", f"例如：{text}", f"{text}吗？", f"{text}\n还有其他任务", f"`{text}`"):
                    self.prompt(other, **ev)
                self.assert_denied("pre", cmd, **ev)
                self.prompt(text, **ev)
                self.assert_allowed("pre", cmd, **ev)
                self.assert_denied("pre", "git push origin main", **ev)
                self.prompt(f"撤销推送 {branch} 分支", **ev)
                self.assert_denied("pre", cmd, **ev)

    def test_dsh_prompt_and_pre_tool_use_the_same_session(self):
        def send(kind, session, **fields):
            payload = {"hook_event_name": kind, "session_id": session, "cwd": str(self.root), **fields}
            return subprocess.run(
                [PYTHON, "-E", "-s", HOOKS.parent / "harness/policy-cli.py", "--host", "dsh"],
                input=json.dumps(payload), text=True, capture_output=True, env=self.env, timeout=15, check=False,
            ).returncode

        for branch, text in (("master", "允许推送 master 分支"), ("release", "推送 release 分支")):
            with self.subTest(text=text):
                tool = {"tool_name": "bash", "tool_input": {"command": f"git push origin {branch}"}}
                self.assertEqual(send("PreToolUse", "one", **tool), 2)
                self.assertEqual(send("UserPromptSubmit", "one", prompt=text), 0)
                self.assertEqual(send("PreToolUse", "one", **tool), 0)
                self.assertEqual(send("PreToolUse", "two", **tool), 2)
                self.assertEqual(self.portable(tool["tool_input"]["command"], session_id="one")["decision"], "deny")
                self.assertEqual(send("UserPromptSubmit", "one", prompt="撤销所有推送授权"), 0)
                self.assertEqual(send("PreToolUse", "one", **tool), 2)

    def test_portable_push_events_require_a_user_message_and_same_session(self):
        cmd = "git push origin release"
        message = {"event": "user_prompt", "source": "user", "input": {"text": "推送 release 分支"}, "session_id": "one"}
        for extra in ({"source": "agent"}, {"source": None}, {"agent_id": "child"}, {"session_id": " "},
                      {"input": {**message["input"], "attachments": ["note"]}}):
            self.portable(**{**message, **extra})
        self.assertEqual(self.portable(cmd, session_id="one")["decision"], "deny")
        self.assertEqual(self.portable(**message)["decision"], "allow")
        self.assertEqual(self.portable(cmd, session_id="one")["decision"], "allow")
        self.assertEqual(self.portable(cmd, session_id="two")["decision"], "deny")
        self.assert_denied("pre", cmd, session_id="one")
        self.assertEqual(self.portable(**{**message, "input": {"text": "撤销所有推送授权"}})["decision"], "allow")
        self.assertEqual(self.portable(cmd, session_id="one")["decision"], "deny")

    def test_push_grant_follows_the_destination_of_git_C(self):
        self.git("remote", "add", "fork", "git@github.com:me/repo.git")
        self.git("init", "-q", "-b", "main", "other checkout")
        self.git("-C", "other checkout", "remote", "add", "fork", "https://github.com/owner/repo.git")
        push = "git -C 'other checkout' push fork main:refs/heads/main"
        self.assert_denied("pre", push)
        self.prompt("允许 push main 分支 到 fork")
        self.assert_allowed("pre", "git -C . push fork main:main")
        self.assert_denied("pre", push)
        self.assert_denied("pre", "git push origin main")
        self.git("-C", "other checkout", "remote", "set-url", "--push", "fork", "https://github.com/Me/Repo.git")
        self.assert_allowed("pre", push)
        self.assert_denied("pre", push, session_id="other-session")
        self.assert_denied("pre", push.replace("heads/main", "heads/Main"))
        self.git("-C", "other checkout", "remote", "set-url", "--add", "--push", "fork", "https://github.com/owner/repo.git")
        self.assert_denied("pre", push)

    def test_push_and_merge_grants_are_independent(self):
        push = "git push origin main"
        merge = "gh pr merge 12 -R owner/repo"
        self.prompt("允许 push main 分支")
        self.assert_allowed("pre", push)
        self.assert_denied("merge", merge)
        self.prompt("允许合并 PR #12")
        self.prompt("撤销所有合并授权")
        self.assert_allowed("pre", push)
        self.prompt("允许合并 PR #12")
        self.prompt("允许 push release/Next 分支 到 owner/repo")
        self.git("remote", "remove", "origin")
        self.prompt("撤销 push main 分支")
        self.git("remote", "add", "origin", "https://github.com/owner/repo.git")
        self.assert_denied("pre", push)
        self.assert_allowed("pre", "git push origin HEAD:refs/heads/release/Next")
        self.prompt("撤销所有推送授权")
        self.assert_denied("pre", "git push origin HEAD:refs/heads/release/Next")
        self.assert_allowed("merge", merge)

    def test_push_grant_requires_a_standalone_prompt_and_an_ordinary_push(self):
        prompt = "允许 push main 分支"
        self.prompt("Example: " + prompt)
        self.prompt(prompt + "\ncontinued")
        self.prompt(prompt, agent_id="child")
        self.prompt(prompt, source="automation")
        self.prompt(prompt, origin={"kind": "agent"})
        self.assert_denied("pre", "git push origin main")
        self.prompt(prompt, source="user")
        self.assert_allowed("pre", "git push -u origin HEAD:refs/heads/main")
        for args in (
            "--force origin main", "-uf origin main", "--force-with-lease origin main", "origin +HEAD:main",
            "origin :refs/heads/main", "--delete origin main", "origin main master", "--tags origin main",
            "origin main && git status", "origin HEAD:refs/heads/master",
        ):
            self.assert_denied("pre", "git push " + args)

    def test_push_directory_options(self):
        checkout = self.root / "worktree with spaces"
        checkout.mkdir()
        self.env["GIT_FIXTURE_CWD"] = self.env["GH_FIXTURE_CWD"] = str(checkout)
        (git := self.root / "bin/git").write_text(GIT_FIXTURE)
        git.chmod(0o755)
        (checkout / "child").mkdir()
        (checkout / "push").symlink_to(checkout, target_is_directory=True)
        (self.root / "link").symlink_to(checkout / "child", target_is_directory=True)
        q_abs, q_name = shlex.quote(str(checkout)), shlex.quote(checkout.name)
        valid_prefixes = (
            f"git -C {q_abs}", f"git -C{q_abs}", f"git -C {q_name}", f"git -C '' -C {q_name} -C ''",
            f"git -C {q_name} -C child -C ..", f"git -C {q_name} -C push", f"git -C {q_name} -C{q_abs}", "git -C link/..",
        )
        for prefix in valid_prefixes:
            self.assertEqual(self.invoke("pre", prefix + " push origin HEAD"), {}, prefix)
        self.assertEqual(self.invoke("pre", "git -C '' push origin HEAD", cwd=str(checkout)), {})

        prefix = f"git -C {q_abs} push"
        for target in ("feature", "main", "prod", "custom-protected"):
            for args in (
                f"origin HEAD:refs/heads/{target}", f"--force origin HEAD:refs/heads/{target}",
                f"origin +HEAD:refs/heads/{target}", f"--delete origin {target}", f"origin :refs/heads/{target}",
            ):
                self.assertIn(f"受保护分支 {target}", self.assert_denied("pre", f"{prefix} {args}"))
        for args in (
            "-u origin topic", "--force origin topic", "--force-with-lease origin topic",
            "--delete origin topic", "origin :refs/heads/topic",
        ):
            self.assertEqual(self.invoke("pre", f"{prefix} {args}"), {}, args)
        self.env["GIT_FIXTURE_HEAD"] = "prod"
        self.assert_denied("pre", prefix + " origin HEAD")
        self.env["GIT_FIXTURE_MAPPING"] = "refs/heads/topic:refs/heads/main"
        self.assertIn("configured push mappings", self.assert_denied("pre", prefix + " origin topic"))
        self.assertEqual(self.invoke("pre", prefix + " origin HEAD:refs/heads/topic"), {})

        (self.root / "file").write_text("not a directory")
        bad_prefixes = (
            "git -C", "git -C missing -C ..", "git -C file", "git -C '$WORKTREE'", "git -C '~'",
            "git -C 'worktree*'", "git -C 'worktree{a,b}'", "git --unknown -C .",
            "git -c key=value -C .", "git -C . --git-dir .git", "git -C . --work-tree .",
        )
        for bad in bad_prefixes:
            self.assert_denied("pre", bad + " push origin topic")
        cmd = f"{prefix} origin topic"
        for text in (
            "cd elsewhere && " + cmd, "pushd elsewhere; " + cmd, "export NAME=value; " + cmd, "true && " + cmd,
            "env -C elsewhere " + cmd, "NAME=value " + cmd, cmd + " > output", cmd.replace(q_abs, '"$WORKTREE"'),
        ):
            self.assert_denied("pre", text)

    def test_dev_servers_and_post_edit_diagnostics(self):
        self.env.pop("TMUX", None)
        for cmd in ("npm run dev", "pnpm dev", "next dev", "uvicorn app:app", "fastapi run app.py", "npx serve .", "bunx serve ."):
            self.assert_denied("pre", cmd)
        for cmd in ("echo 'npm run dev'", "npm test", "vite build", "uvicorn --help", "tmux new-session -d -s dev 'npm run dev'"):
            self.assert_allowed("pre", cmd)
        self.env["TMUX"] = "/tmp/tmux-fixture,1,0"
        self.assert_allowed("pre", "npm run dev")

        (edited := self.root / "edited file.py").write_text("import os\n")
        post_out = self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": str(edited)})
        ctx = post_out["hookSpecificOutput"]["additionalContext"]
        for needle in ("exit 1", "F401", "edited file.py"):
            self.assertIn(needle, ctx)
        edited.write_text("print('valid')\n")
        self.assertEqual(self.invoke("post", hook_event_name="PostToolUse", tool_name="Write", tool_input={"file_path": str(edited)}), {})
        self.assertEqual(self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": str(self.root / "file.txt")}), {})

        self.assertEqual(self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input=None), {})
        (self.root / "-flag.py").write_text("import os\n")
        dash_out = self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": "-flag.py"})
        self.assertEqual(dash_out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("F401", dash_out["hookSpecificOutput"]["additionalContext"])

        err = self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", cwd=str(self.root / "private-missing"), tool_input={"file_path": str(edited)})["hookSpecificOutput"]["additionalContext"]
        self.assertIn("could not start", err)
        self.assertNotIn("private-missing", err)
        if shutil.which("oxlint"):
            js = self.root / "e.js"
            for src, want in (("export const a = 1;\n", None), ("const u = 1;\n", "no-unused-vars"), ("const x = ;\n", "Unexpected token")):
                js.write_text(src)
                out = self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": str(js)})
                self.assertEqual(out, {}) if want is None else self.assertIn(want, out["hookSpecificOutput"]["additionalContext"])

    def test_dsh_post_edit_resilience_and_budget(self):
        from time import monotonic

        def patch(*paths):
            ev = {"hook_event_name": "PostToolUse", "tool_name": "apply_patch", "cwd": str(self.root), "tool_input": {"input": "*** Begin Patch\n" + "".join(f"*** Update File: {p}\n" for p in paths) + "*** End Patch"}}
            t0 = monotonic()
            res = subprocess.run([sys.executable, "-B", "-E", "-s", "-X", "utf8=0", HOOKS.parent / "harness/policy-cli.py", "--host", "dsh"], input=json.dumps(ev), env={**self.env, "LC_ALL": "C", "RUFF_OUTPUT_FORMAT": "concise"}, text=True, capture_output=True, check=False, timeout=45)
            self.assertLess(monotonic() - t0, 35)
            self.assertEqual(res.returncode, 0, res.stderr)
            return json.loads(res.stdout)["hookSpecificOutput"]["additionalContext"]

        (self.root / "a.py").write_text("import os\n")
        (self.root / "b.py").write_text("import private_café\n", encoding="utf-8")
        (self.root / "c.py").write_text("import sys\n")
        msg = patch("a.py", "private\0bad.py", "private" + "x" * 4096 + ".py", "b.py", "c.py", "a.py")
        self.assertEqual(msg.count("F401"), 2)
        self.assertIn("could not inspect", msg)
        self.assertLess(msg.index("a.py"), msg.index("decode"))
        self.assertLess(msg.index("decode"), msg.index("c.py"))
        self.assertNotIn("private", msg)

        if hasattr(os, "mkfifo"):
            slow = self.root / "slow"
            slow.mkdir()
            os.mkfifo(slow / "wait.toml")
            (slow / "ruff.toml").write_text('extend = "wait.toml"\n')
            for n in ("one.py", "two.py"):
                (slow / n).write_text("import os\n")
            budget = patch("a.py", "slow/one.py", "slow/two.py", "c.py")
            self.assertIn("a.py", budget)
            self.assertIn("timed out after 20s", budget)
            self.assertIn("time limit", budget)
            self.assertNotIn("c.py", budget)

    def test_claude_registration_migration_toggle_and_uninstall(self):
        (config := self.root / ".claude").mkdir()
        path = config / "settings.json"
        mixed = {"type": "command", "command": "printf unrelated"}
        unrelated = {"type": "command", "command": PYTHON, "args": ["-I", "/home/nonroot/.claude/hooks/safety-hook.py"]}
        existing = {
            "hooks": {
                "Stop": [{"hooks": [{"type": "command", "command": "true"}]}],
                "PreToolUse": [{
                    "matcher": "Bash",
                    "hooks": [
                        mixed,
                        {"type": "command", "command": PYTHON, "args": ["-E", "-s", str(HOOKS / "block-rm.py")]},
                        {"type": "command", "command": "sh", "args": [str(HOOKS / "post-edit-check.sh")]},
                        unrelated,
                    ],
                }],
            },
            "enabledPlugins": {"custom@market": False},
        }
        path.write_text(json.dumps(existing))
        cmd = [PYTHON, "-E", "-s", str(CONFIGURE)]
        for _ in range(2):
            subprocess.run([*cmd, "--disable", "require-tmux", "post-edit-check"], env=self.env, check=True)
        disabled = path.read_bytes()
        subprocess.run(cmd, env=self.env, check=True)
        self.assertEqual(path.read_bytes(), disabled)

        data = json.loads(path.read_text())
        self.assertEqual(data["hooks"]["Stop"], existing["hooks"]["Stop"])
        self.assertEqual(data["enabledPlugins"], existing["enabledPlugins"])
        self.assertIn(mixed, data["hooks"]["PreToolUse"][0]["hooks"])
        self.assertIn(unrelated, data["hooks"]["PreToolUse"][0]["hooks"])
        all_hooks = [hook for groups in data["hooks"].values() for group in groups for hook in group["hooks"]]
        self.assertFalse(any(str(HOOKS / "post-edit-check.sh") in hook.get("args", []) for hook in all_hooks))
        managed = [hook for hook in all_hooks if hook.get("args", [""])[-1].startswith(str(HOOKS) + "/")]
        self.assertTrue(all(hook["onFailure"] == "block" for hook in managed))
        self.assertEqual({Path(hook["args"][-1]).name for hook in managed}, {"block-rm.py", "protected-branches.py"})

        subprocess.run([*cmd, "--enable", "require-tmux"], env=self.env, check=True)
        pre_groups = json.loads(path.read_text())["hooks"]["PreToolUse"][1:]
        self.assertEqual({Path(g["hooks"][0]["args"][-1]).name for g in pre_groups}, {"block-rm.py", "require-tmux.py", "protected-branches.py"})

        subprocess.run([*cmd, "--uninstall"], env=self.env, check=True)
        cleaned = json.loads(path.read_text())
        self.assertNotIn("env", cleaned)
        self.assertEqual(cleaned["hooks"]["PreToolUse"], [{"matcher": "Bash", "hooks": [mixed, unrelated]}])
        subprocess.run([*cmd, "--uninstall"], env={**self.env, "CLAUDE_CONFIG_DIR": str(self.root / "missing-config")}, check=True)
        self.assertFalse((self.root / "missing-config/settings.json").exists())

        checkout = self.root / "copied hooks;literal"
        shutil.copytree(HOOKS, checkout / "hooks")
        shutil.copytree(CONFIGURE.parents[1], checkout / "harness")
        copy_env = {**self.env, "CLAUDE_CONFIG_DIR": str(self.root / "copy-config")}
        subprocess.run([PYTHON, "-E", "-s", str(checkout / "harness/claude/configure-claude.py")], env=copy_env, check=True)
        copy_groups = json.loads((self.root / "copy-config/settings.json").read_text())["hooks"]["PreToolUse"]
        hook = next(h for g in copy_groups for h in g["hooks"] if str(checkout / "hooks/block-rm.py") in h.get("args", []))
        res = subprocess.run(
            [hook["command"], *hook["args"]], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm file"}}),
            env=copy_env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(self.denied(json.loads(res.stdout)))

        linked_dir = self.root / "symlink-claude"
        linked_dir.mkdir()
        target_settings = self.root / "dotfiles-settings.json"
        target_settings.write_text("{}\n")
        target_settings.chmod(0o644)
        (linked_dir / "settings.json").symlink_to(target_settings)
        subprocess.run([PYTHON, "-E", "-s", str(CONFIGURE)], env={**self.env, "CLAUDE_CONFIG_DIR": str(linked_dir)}, check=True)
        self.assertTrue((linked_dir / "settings.json").is_symlink())
        self.assertEqual(target_settings.stat().st_mode & 0o777, 0o644)
        self.assertNotIn("env", json.loads(target_settings.read_text()))

    def test_context_mode_mcp_tools(self):
        prefix = "mcp__plugin_context-mode_context-mode__"
        ctx_exec, ctx_exec_file, ctx_batch, ctx_batch_exec = (
            prefix + name for name in ("ctx_execute", "ctx_execute_file", "ctx_batch", "ctx_batch_execute")
        )
        blocked = (("pre", "rm -rf work"), ("pre", "git push origin main"), ("merge", "gh pr merge 12 -R owner/repo --squash"), ("pre", "vite dev"))
        for tool in (ctx_exec, ctx_exec_file):
            for lang in ("shell", "bash"):
                for pol, code in blocked:
                    self.assert_denied(pol, tool_name=tool, tool_input={"language": lang, "code": code})
                self.assert_allowed("pre", tool_name=tool, tool_input={"language": lang, "code": "git status"})
        self.prompt("允许合并 PR #12")
        self.assert_denied("merge", command="true\ncd /tmp\ngh pr merge 12")
        self.assert_denied("merge", tool_name=ctx_exec, tool_input={"language": "shell", "code": "true\ncd /tmp\ngh pr merge 12"})
        self.assert_allowed("pre", tool_name=ctx_exec, tool_input={"language": "python", "code": "print(1 + 1)"})
        self.assert_denied("pre", tool_name=ctx_exec, tool_input={"language": "powershell", "code": "Remove-Item x"})
        self.assert_denied("pre", tool_name=prefix + "ctx_unknown", tool_input={"code": "git status"})
        batch_cases = (
            (ctx_batch, ["git status", "rm -rf work"]),
            (ctx_batch_exec, [{"label": "s", "command": "git status"}, {"label": "d", "command": "rm -rf work"}]),
            (ctx_batch, ["git status", "git push origin main"]),
        )
        for tool, cmds in batch_cases:
            self.assert_denied("pre", tool_name=tool, tool_input={"commands": cmds, "queries": ["q"]})
        self.assert_allowed("pre", tool_name=ctx_batch, tool_input={"commands": ["git status", "git log -n 1"], "queries": ["log"]})
        config = self.root / "matcher-config"
        subprocess.run([PYTHON, "-E", "-s", str(CONFIGURE)], env={**self.env, "CLAUDE_CONFIG_DIR": str(config)}, check=True)
        for group in json.loads((config / "settings.json").read_text())["hooks"]["PreToolUse"]:
            for candidate in ("Bash", ctx_exec, ctx_exec_file, ctx_batch, ctx_batch_exec):
                self.assertIsNotNone(re.search(group["matcher"], candidate), (group["matcher"], candidate))

    def test_portable_cli_and_cross_harness_invariants(self):
        self.prompt("允许合并 PR #12")
        opaque = (
            "gh --repo owner/repo pr merge 12",
            "gh api graphql -f 'query=mutation {mergePullRequest(input:{})}'",
            "gh api graphql --input payload.json",
            "curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge",
        )
        for cmd in opaque:
            self.assertIn("gh pr merge <number> -R owner/repo", self.assert_denied("merge", cmd))
        for cmd in ("gh pr merge 12 -R owner/repo", "gh api -X PUT repos/owner/repo/pulls/12/merge", *opaque):
            res = self.portable(cmd, session_id="session-one", permission_mode="default")
            self.assertEqual(res["decision"], "deny")
            self.assertIn("请用户自行合并", res["reason"])
            self.assertNotIn("gh pr merge", res["reason"])
        self.assertEqual(self.portable(tool="mcp__github__merge_pull_request", input={})["decision"], "deny")
        self.env.pop("TMUX", None)
        self.assertIn("tmux", self.portable("npm run dev")["reason"])
        self.assertIn("input.command", self.portable(input={})["reason"])
        self.assertEqual(self.portable("git push origin feature")["decision"], "allow")
        self.assertIn("main", self.portable("git push origin main")["reason"])
        (self.root / "check.py").write_text("import os\n")
        res = self.portable(event="post_edit", tool="edit", input={"path": "check.py"})
        self.assertEqual(res["decision"], "diagnostic")
        self.assertIn("F401", res["message"])

    def test_shell_parsing_wrappers_heredocs_and_api_methods(self):
        benign = (
            "python3 x.py", "python3 -c 'print(1)'", "uv run pytest", "npm run build", "npm install", "node script.js",
            "make test", "cargo test", "go test ./...", "mise exec -- ruff check .", "sed -n '1,40p' f", "awk '{print $1}' f",
            "find . -name '*.py'", "docker ps", "docker build -t x .", "docker compose up -d", 'curl -s "$URL"',
            "bash scripts/build.sh", "bash scripts/build.sh -c release", "export PATH=/opt/x/bin:$PATH; npm test",
            "./gradlew test", "git stash push -m wip", "git -C . log --grep push", "cat <<< hello\nls",
            "time npm test", "nice make", "gh pr view", "gh pr --repo owner/repo view 12", "gh pr view 12 -R owner/repo",
            "command -v rm", 'for tool in a b; do command -v "$tool" || echo none; done',
            "git commit -m \"$(cat <<'EOF'\nfix: don't rm x\n\nBody (1)\nEOF\n)\"",
            'gh pr create --title t --body "$(cat <<\'EOF\'\n- it\'s "done"\nEOF\n)"',
            "case x in x) echo ok;; esac", "echo $((1 + 2))", "[[ -f x ]] && echo y",
        )
        for cmd in benign:
            self.assertEqual(self.invoke("pre", cmd), {}, cmd)
            self.assertEqual(self.portable(cmd), {"decision": "allow"}, cmd)

        denied_shell = (
            "git commit -m \"$(cat <<'EOF'\nmsg\nEOF\n)\" && rm x",
            "echo \"$(cat <<'EOF'\nmsg\nEOF\nrm x\n)\"",
            "echo \"$(cat <<'EOF'\na\nEOF\nrm x\ncat <<'EOF'\nb\nEOF\n)\"",
            "git commit -m \"$(cat <<'EOF'\na\nEOF)\" && rm x && echo \"$(cat <<'EOF'\nb\nEOF\n)\"",
            "command -v rm && rm x", "git subtree push --prefix=dist origin main",
            "case x in x) rm x;; esac", "echo $((1 + $(rm x)))", "[[ $(rm x) == ok ]]",
            "cat <<EOF\n$(rm x)\nEOF", "env 2>&1 rm x", "echo 'unfinished", "cat <<EOF",
        )
        for cmd in denied_shell:
            self.assert_denied("pre", cmd)
            self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)

        wrappers = (
            "nice {}", "nice -n 5 {}", "time {}", "time -p {}", "ls && time {}",
            "/usr/bin/time -o log {}", "setsid {}", "timeout 5 {}", "busybox sh -c '{}'", "toybox sh -c '{}'",
        )
        for guarded in ("rm x", "git push origin main", "gh pr merge 12"):
            for tmpl in wrappers:
                cmd = tmpl.format(guarded)
                self.assert_denied("pre", cmd)
                self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)

        for opt in ("--repo o/r", "-R o/r", "--repo=o/r"):
            cmd = f"gh pr {opt} merge 12"
            self.assertIn("请用户自行合并", self.portable(cmd)["reason"])
            reason = self.assert_denied("merge", cmd)
            self.assertIn("目标仓库", reason)
            self.assertNotIn("允许合并 PR", reason)

        ep = "repos/owner/repo/pulls/12/merge"
        for methods in ("-X GET -X PUT", "-X PUT -X GET", "-X PUT --method GET", "--method GET -X PUT", "--method=GET -XPUT", "-X PUT -X PUT"):
            cmd = f"gh api {methods} {ep}"
            self.assert_denied("merge", cmd)
            self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)
        self.assertEqual(self.invoke("merge", f"gh api -X GET {ep}"), {})
        self.assertEqual(self.portable(f"gh api -X GET {ep}")["decision"], "allow")
        for word in ("EOF", "'EOF'"):
            heredoc = f"cat <<{word}\nit's rm x\nEOF"
            self.assertEqual(self.invoke("pre", heredoc), {})
            self.assert_denied("pre", heredoc + "\nrm x")


if __name__ == "__main__":
    unittest.main()
