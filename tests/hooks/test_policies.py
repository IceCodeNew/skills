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
import json
import os
import sys

args = sys.argv[1:]
if os.environ.get("GH_FIXTURE_FAIL"):
    sys.exit(1)
if os.environ.get("GH_FIXTURE_CWD") and os.getcwd() != os.environ["GH_FIXTURE_CWD"]:
    sys.exit("wrong cwd")

if args[:2] == ["repo", "view"]:
    print(json.dumps({"nameWithOwner": "owner/repo", "url": "https://github.com/owner/repo"}))
elif args[:1] == ["api"] and "pulls/" in args[-1]:
    parts = args[-1].split("/")
    pr_number = int(parts[-1])
    repo_name = "/".join(parts[1:3])
    base_ref = {9: "feature/integration", 8: "prod", 7: "custom-protected"}.get(pr_number, "trunk")
    print(json.dumps({
        "number": pr_number,
        "base": {"ref": base_ref, "repo": {"full_name": repo_name, "default_branch": "trunk"}},
    }))
elif args[:1] == ["api"] and any("branches?protected=true" in arg for arg in args):
    protected_name = os.environ.get("GH_FIXTURE_PROTECTED", "custom-protected")
    print(json.dumps([[{"name": protected_name, "protected": True}]]))
elif args[:1] == ["api"] and args[-1].startswith("repos/"):
    repo_name = args[-1][6:]
    default_branch = os.environ.get("GH_FIXTURE_DEFAULT", "feature" if args[-1].endswith("other/repo") else "trunk")
    print(json.dumps({"full_name": repo_name, "default_branch": default_branch}))
else:
    sys.exit("Unsupported: " + repr(args))
"""

GIT_FIXTURE = """#!/usr/bin/python3 -I
import os
import sys

args = sys.argv[1:]
in_target_cwd = os.getcwd() == os.environ["GIT_FIXTURE_CWD"]

if args == ["remote", "get-url", "--push", "--all", "origin"]:
    repo_name = "other/repo" if in_target_cwd else "owner/repo"
    print(f"https://github.com/{repo_name}.git")
elif args == ["config", "--get-all", "remote.origin.push"]:
    mapping = os.environ.get("GIT_FIXTURE_MAPPING", "") if in_target_cwd else "refs/heads/topic:refs/heads/main"
    if mapping:
        print(mapping)
    else:
        sys.exit(1)
elif args == ["symbolic-ref", "--short", "HEAD"]:
    print(os.environ.get("GIT_FIXTURE_HEAD", "topic") if in_target_cwd else "main")
else:
    sys.exit("Unsupported: " + repr(args))
"""


class UserSafety(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="safety-hook-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.git("init", "-q", "-b", "main", str(self.root))
        self.git("remote", "add", "origin", "https://github.com/owner/repo.git")
        self.env = {**os.environ, "HOME": str(self.root), "CLAUDE_CONFIG_DIR": str(self.root / ".claude"), "XDG_STATE_HOME": str(self.root / "state"), "CLAUDE_HOOK_PYTHON": PYTHON}
        binary = self.root / "bin"
        binary.mkdir()
        (gh := binary / "gh").write_text(GH_FIXTURE)
        gh.chmod(0o755)
        self.env["PATH"] = str(binary) + os.pathsep + os.environ["PATH"]
        self.env.pop("TMUX", None)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True)

    def invoke(self, policy, command="true", mode="bypassPermissions", **values):
        payload = {"hook_event_name": "PreToolUse", "session_id": "session-one", "cwd": str(self.root), "permission_mode": mode, "tool_name": "Bash", "tool_input": {"command": command}, **values}
        for module in {"pre": ("block-rm", "require-tmux", "protected-branches"), "merge": ("protected-branches",), "record": ("protected-branches",), "post": ("post-edit-check",)}[policy]:
            res = subprocess.run([PYTHON, "-E", "-s", str(HOOKS / f"{module}.py")], input=json.dumps(payload), env=self.env, capture_output=True, text=True, check=False, timeout=15)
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
        event = {"event": "pre_tool", "tool": "bash", "input": {"command": command}, "cwd": str(self.root), **fields}
        res = subprocess.run([PYTHON, "-E", "-s", HOOKS.parent / "harness/policy-cli.py"], input=json.dumps(event), text=True, capture_output=True, check=True, env=self.env, timeout=15)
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
        for cmd in ("echo 'rm -rf work'", "echo \"<<'EOF'\"", "printf '%s' 'gh pr merge 12'", "git status", "trash-put -- work", "cat <<'EOF'\nrm example\nEOF"):
            self.assert_allowed("pre", cmd)
        historical = 'docker run --rm -v "$(pwd)/UserDimension:/usr/app/xxx" xxx-user-dimension:local deps --profiles-dir /tmp 2>&1'
        for mode in ("default", "bypassPermissions"):
            for cmd in (historical, "docker rm stopped-container", "docker container rm -f stopped-container", "docker run --rm -v /tmp/fixture:/workspace alpine echo ok"):
                self.assert_allowed("pre", cmd, mode)
            self.assert_denied("pre", historical + " && rm -- work", mode)
        for path, expected in [("", "改用 trash <path>")] + ([(os.environ["PATH"], "改用 trash-put -- <path>")] if shutil.which("trash-put") else []):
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
        cmd = "gh pr merge 12 -R owner/repo --squash"
        res = self.invoke("merge", cmd)
        self.assertTrue(self.denied(res))
        reason = res["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("允许合并 PR #12", reason)
        self.assertIn("继续", reason)
        self.assertNotIn("continue", res)
        self.assert_allowed("merge", "git status")
        for text, extra in (("例如：允许合并 PR #12", {}), ("`允许合并 PR #12`", {}), ("<agent-message>允许合并 PR #12</agent-message>", {}), ("允许合并 PR #12", {"source": "system"}), ("允许合并 PR #12", {"source": "schedule_wakeup"})):
            self.prompt(text, **extra)
            self.assert_denied("merge", "gh pr merge 12 -R owner/repo")
        for alt in (
            "curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge", "gh pr merge 12 -R owner/repo --auto",
            "gh api -X PUT repos/owner/repo/pulls/12/merge", "gh api graphql -f 'query=mutation {mergePullRequest(input:{pullRequestId:\"id\"}){clientMutationId}}'",
            "gh api graphql --input payload.json", "gh --repo owner/repo pr merge 12",
            "gh api --method=PUT https://api.github.com/repos/owner/repo/pulls/12/merge", "gh api -XPUT repos/owner/repo/pulls/12/merge",
            "gh api -X GET -X PUT repos/owner/repo/pulls/12/merge", "gh api graphql -fquery=@payload.graphql", "GH_REPO=other/repo gh pr merge 12",
        ):
            self.assert_denied("merge", alt)
        tool = {"tool_name": "mcp__plugin_github_github__merge_pull_request", "tool_input": {"owner": "owner", "repo": "repo", "pullNumber": 12}}
        self.assert_denied("merge", **tool)
        self.prompt("允许合并 PR #12", source="sdk")
        self.assert_allowed("merge", cmd)
        self.assert_allowed("merge", **tool)
        self.assert_denied("merge", cmd, session_id="other-session")
        for other in ("gh pr merge 12 -R other/repo", "gh pr merge 12 -Rother/repo", "gh pr merge 12 -R owner/repo -R other/repo"):
            self.assert_denied("merge", other)
        self.env["GH_FIXTURE_FAIL"] = "1"
        self.prompt("撤销合并 PR #12")
        self.assert_denied("merge", "gh pr merge 12 -R owner/repo")
        self.assert_allowed("merge", "git status")
        self.env.pop("GH_FIXTURE_FAIL")
        self.assert_denied("merge", cmd)
        for ok in ("gh pr merge 9 -R owner/repo", "gh api repos/owner/repo/pulls/12/merge", "gh api graphql -f 'query=query {viewer {login}}'", "gh pr merge 12 --disable-auto -R owner/repo"):
            self.assert_allowed("merge", ok)
        self.assert_allowed("merge", "gh pr merge 12 -R owner/repo", mode="default")

    def test_pushes_and_branch_protection(self):
        for cmd in ("git push origin main", "git push --repo=https://github.com/owner/repo.git main", "git push origin HEAD:refs/heads/master", "git push --tags origin main", "git push origin", "git push --all origin", 'branch=main; git push origin "$branch"', 'git push origin "$(printf main)"', 'git push origin "`printf main`"'):
            self.assert_denied("pre", cmd)
        self.git("symbolic-ref", "HEAD", "refs/heads/feature")
        for cmd in ("git push --branches origin", "git push origin", "cd another-repo && git push origin feature"):
            self.assert_denied("pre", cmd)
        for cmd in ("git push -u origin feature", "git push -f origin feature", "git push --force-with-lease origin feature", "git push origin HEAD:refs/heads/new-feature", "echo 'git push origin main'", "git status"):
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
        for forge, branch, reason in (("gh", "topic", None), ("gh", "trunk", "受保护分支 trunk"), ("gh", "custom-protected", "受保护分支 custom-protected"), ("other", "topic", "Cannot resolve the push destination")):
            self.git("remote", "set-url", "origin", f"entire://region.entire.io/{forge}/owner/repo")
            if reason is None:
                self.assertEqual(self.invoke("pre", f"git push origin {branch}"), {})
            else:
                self.assertIn(reason, self.assert_denied("pre", f"git push origin {branch}"))
        for url in ("https://github.com/owner/repo.git", "https://github.com/other/repo.git"):
            self.git("remote", "set-url", "--add", "--push", "origin", url)
        self.assert_denied("pre", "git push origin feature")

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
        for prefix in (f"git -C {q_abs}", f"git -C{q_abs}", f"git -C {q_name}", f"git -C '' -C {q_name} -C ''", f"git -C {q_name} -C child -C ..", f"git -C {q_name} -C push", f"git -C {q_name} -C{q_abs}", "git -C link/.."):
            self.assertEqual(self.invoke("pre", prefix + " push origin HEAD"), {}, prefix)
        self.assertEqual(self.invoke("pre", "git -C '' push origin HEAD", cwd=str(checkout)), {})
        prefix = f"git -C {q_abs} push"
        for target in ("feature", "main", "prod", "custom-protected"):
            for args in (f"origin HEAD:refs/heads/{target}", f"--force origin HEAD:refs/heads/{target}", f"origin +HEAD:refs/heads/{target}", f"--delete origin {target}", f"origin :refs/heads/{target}"):
                self.assertIn(f"受保护分支 {target}", self.assert_denied("pre", f"{prefix} {args}"))
        for args in ("-u origin topic", "--force origin topic", "--force-with-lease origin topic", "--delete origin topic", "origin :refs/heads/topic"):
            self.assertEqual(self.invoke("pre", f"{prefix} {args}"), {}, args)
        self.env["GIT_FIXTURE_HEAD"] = "prod"
        self.assert_denied("pre", prefix + " origin HEAD")
        self.env["GIT_FIXTURE_MAPPING"] = "refs/heads/topic:refs/heads/main"
        self.assertIn("configured push mappings", self.assert_denied("pre", prefix + " origin topic"))
        self.assertEqual(self.invoke("pre", prefix + " origin HEAD:refs/heads/topic"), {})
        (self.root / "file").write_text("not a directory")
        for bad in ("git -C", "git -C missing -C ..", "git -C file", "git -C '$WORKTREE'", "git -C '~'", "git -C 'worktree*'", "git -C 'worktree{a,b}'", "git --unknown -C .", "git -c key=value -C .", "git -C . --git-dir .git", "git -C . --work-tree ."):
            self.assert_denied("pre", bad + " push origin topic")
        cmd = f"{prefix} origin topic"
        for text in ("cd elsewhere && " + cmd, "pushd elsewhere; " + cmd, "export NAME=value; " + cmd, "true && " + cmd, "env -C elsewhere " + cmd, "NAME=value " + cmd, cmd + " > output", cmd.replace(q_abs, '"$WORKTREE"')):
            self.assert_denied("pre", text)

    def test_dev_servers_and_post_edit_diagnostics(self):
        self.env.pop("TMUX", None)
        for cmd in ("npm run dev", "pnpm dev", "next dev", "uvicorn app:app", "fastapi run app.py", "npx serve .", "bunx serve ."):
            self.assert_denied("pre", cmd)
        for cmd in ("echo 'npm run dev'", "npm test", "vite build", "uvicorn --help", "tmux new-session -d -s dev 'npm run dev'"):
            self.assert_allowed("pre", cmd)
        self.env["TMUX"] = "/tmp/tmux-fixture,1,0"
        self.assert_allowed("pre", "npm run dev")
        (file := self.root / "edited file.py").write_text("import os\n")
        ctx = self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": str(file)})["hookSpecificOutput"]["additionalContext"]
        for needle in ("exit 1", "F401", "edited file.py"):
            self.assertIn(needle, ctx)
        file.write_text("print('valid')\n")
        self.assertEqual(self.invoke("post", hook_event_name="PostToolUse", tool_name="Write", tool_input={"file_path": str(file)}), {})
        self.assertEqual(self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": str(self.root / "file.txt")}), {})

    def test_claude_registration_migration_toggle_and_uninstall(self):
        (config := self.root / ".claude").mkdir()
        path = config / "settings.json"
        mixed, unrelated = {"type": "command", "command": "printf unrelated"}, {"type": "command", "command": PYTHON, "args": ["-I", "/home/nonroot/.claude/hooks/safety-hook.py"]}
        existing = {
            "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}], "PreToolUse": [{"matcher": "Bash", "hooks": [mixed, {"type": "command", "command": PYTHON, "args": ["-E", "-s", str(HOOKS / "block-rm.py")]}, {"type": "command", "command": "sh", "args": [str(HOOKS / "post-edit-check.sh")]}, unrelated]}]},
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
        all_hooks = [h for gs in data["hooks"].values() for g in gs for h in g["hooks"]]
        self.assertFalse(any(str(HOOKS / "post-edit-check.sh") in h.get("args", []) for h in all_hooks))
        managed = [h for h in all_hooks if h.get("args", [""])[-1].startswith(str(HOOKS) + "/")]
        self.assertTrue(all(h["onFailure"] == "block" for h in managed))
        self.assertEqual({Path(h["args"][-1]).name for h in managed}, {"block-rm.py", "protected-branches.py"})
        subprocess.run([*cmd, "--enable", "require-tmux"], env=self.env, check=True)
        self.assertEqual({Path(g["hooks"][0]["args"][-1]).name for g in json.loads(path.read_text())["hooks"]["PreToolUse"][1:]}, {"block-rm.py", "require-tmux.py", "protected-branches.py"})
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
        hook = next(h for g in json.loads((self.root / "copy-config/settings.json").read_text())["hooks"]["PreToolUse"] for h in g["hooks"] if str(checkout / "hooks/block-rm.py") in h.get("args", []))
        res = subprocess.run([hook["command"], *hook["args"]], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm file"}}), env=copy_env, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(self.denied(json.loads(res.stdout)))

    def test_context_mode_mcp_tools(self):
        prefix = "mcp__plugin_context-mode_context-mode__"
        ctx_exec, ctx_exec_file, ctx_batch, ctx_batch_exec = (prefix + n for n in ("ctx_execute", "ctx_execute_file", "ctx_batch", "ctx_batch_execute"))
        for tool in (ctx_exec, ctx_exec_file):
            for lang in ("shell", "bash"):
                for pol, code in (("pre", "rm -rf work"), ("pre", "git push origin main"), ("merge", "gh pr merge 12 -R owner/repo --squash"), ("pre", "vite dev")):
                    self.assert_denied(pol, tool_name=tool, tool_input={"language": lang, "code": code})
                self.assert_allowed("pre", tool_name=tool, tool_input={"language": lang, "code": "git status"})
        self.prompt("允许合并 PR #12")
        self.assert_denied("merge", command="true\ncd /tmp\ngh pr merge 12")
        self.assert_denied("merge", tool_name=ctx_exec, tool_input={"language": "shell", "code": "true\ncd /tmp\ngh pr merge 12"})
        self.assert_allowed("pre", tool_name=ctx_exec, tool_input={"language": "python", "code": "print(1 + 1)"})
        self.assert_denied("pre", tool_name=ctx_exec, tool_input={"language": "powershell", "code": "Remove-Item x"})
        self.assert_denied("pre", tool_name=prefix + "ctx_unknown", tool_input={"code": "git status"})
        for tool, cmds in ((ctx_batch, ["git status", "rm -rf work"]), (ctx_batch_exec, [{"label": "s", "command": "git status"}, {"label": "d", "command": "rm -rf work"}]), (ctx_batch, ["git status", "git push origin main"])):
            self.assert_denied("pre", tool_name=tool, tool_input={"commands": cmds, "queries": ["q"]})
        self.assert_allowed("pre", tool_name=ctx_batch, tool_input={"commands": ["git status", "git log -n 1"], "queries": ["log"]})
        config = self.root / "matcher-config"
        subprocess.run([PYTHON, "-E", "-s", str(CONFIGURE)], env={**self.env, "CLAUDE_CONFIG_DIR": str(config)}, check=True)
        for group in json.loads((config / "settings.json").read_text())["hooks"]["PreToolUse"]:
            for candidate in ("Bash", ctx_exec, ctx_exec_file, ctx_batch, ctx_batch_exec):
                self.assertIsNotNone(re.search(group["matcher"], candidate), (group["matcher"], candidate))

    def test_portable_cli_and_cross_harness_invariants(self):
        self.prompt("允许合并 PR #12")
        for cmd in ("gh pr merge 12 -R owner/repo", "gh api -X PUT repos/owner/repo/pulls/12/merge", "gh api graphql -f 'query=mutation {mergePullRequest(input:{})}'", "curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge"):
            res = self.portable(cmd, session_id="session-one", permission_mode="default")
            self.assertEqual(res["decision"], "deny")
            self.assertTrue(res["reason"])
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
        for cmd in (
            "python3 x.py", "python3 -c 'print(1)'", "uv run pytest", "npm run build", "npm install", "node script.js",
            "make test", "cargo test", "go test ./...", "mise exec -- ruff check .", "sed -n '1,40p' f", "awk '{print $1}' f",
            "find . -name '*.py'", "docker ps", "docker build -t x .", "docker compose up -d", 'curl -s "$URL"',
            "bash scripts/build.sh", "export PATH=/opt/x/bin:$PATH; npm test", "./gradlew test", "git stash push -m wip",
            "git -C . log --grep push", "cat <<< hello\nls", "time npm test", "nice make", "gh pr view",
            "gh pr --repo owner/repo view 12", "gh pr view 12 -R owner/repo", "command -v rm",
            'for tool in a b; do command -v "$tool" || echo none; done',
            "git commit -m \"$(cat <<'EOF'\nfix: don't rm x\n\nBody (1)\nEOF\n)\"",
            'gh pr create --title t --body "$(cat <<\'EOF\'\n- it\'s "done"\nEOF\n)"',
        ):
            self.assertEqual(self.invoke("pre", cmd), {}, cmd)
            self.assertEqual(self.portable(cmd), {"decision": "allow"}, cmd)
        for cmd in (
            "git commit -m \"$(cat <<'EOF'\nmsg\nEOF\n)\" && rm x", "echo \"$(cat <<'EOF'\nmsg\nEOF\nrm x\n)\"",
            "echo \"$(cat <<'EOF'\na\nEOF\nrm x\ncat <<'EOF'\nb\nEOF\n)\"",
            "git commit -m \"$(cat <<'EOF'\na\nEOF)\" && rm x && echo \"$(cat <<'EOF'\nb\nEOF\n)\"",
            "command -v rm && rm x", "git subtree push --prefix=dist origin main",
            "case x in x) echo ok;; esac", "echo $((1 + 2))", "[[ -f x ]] && echo y", "echo 'unfinished", "cat <<EOF",
        ):
            self.assert_denied("pre", cmd)
            self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)
        for guarded in ("rm x", "git push origin main", "gh pr merge 12"):
            for cmd in (f"nice {guarded}", f"nice -n 5 {guarded}", f"time {guarded}", f"time -p {guarded}", f"ls && time {guarded}", f"/usr/bin/time -o log {guarded}", f"setsid {guarded}", f"timeout 5 {guarded}", f"busybox sh -c '{guarded}'", f"toybox sh -c '{guarded}'"):
                self.assert_denied("pre", cmd)
                self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)
        for opt in ("--repo o/r", "-R o/r", "--repo=o/r"):
            cmd = f"gh pr {opt} merge 12"
            self.assertIn("请用户自行合并", self.portable(cmd)["reason"])
            self.assertIn("允许合并 PR #12", self.assert_denied("merge", cmd))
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

    def test_security_and_boundary_regressions(self):
        # 1. Heredoc smuggling: non-dash << tab delimiter, single-quoted decoy, comments, and outer heredocs.
        smuggled_cases = (
            "echo \"$(cat <<'EOF'\n\tEOF\n)\" '\nEOF\n)\" ; rm -rf / # '",
            "echo '$(cat <<\"EOF\"\n' ; rm -rf / ; echo '\nEOF\n)'",
            "# $(cat <<\"EOF\"\nrm -rf / ; : '\nEOF\n)'",
            "# '\necho '$(cat <<\"EOF\"\n' ; rm -rf / ; echo '\nEOF\n)' # '",
            "cat <<'H'\ndon't\nH\necho '$(cat <<\"EOF\"\n' ; rm -rf / ; echo '\nEOF\n)'",
            "cat <<'E''O''F'\nE\n'\nEOF\necho '$(cat <<\"X\"\n' ; rm -rf / ; echo '\nX\n)'",
            "cat <<E'O'F\nE\n'\nEOF\necho '$(cat <<\"X\"\n' ; rm -rf / ; echo '\nX\n)'",
            "cat <<\\EOF\n\\\n'\nEOF\necho '$(cat <<\"X\"\n' ; rm -rf / ; echo '\nX\n)'",
            'cat <<"\\$EOF"\n$EOF\nrm -rf work\n\\$EOF',
            'cat <<"\\`EOF"\n`EOF\nrm -rf work\n\\`EOF',
            "cat <<\\\n'EOF'\n'\nEOF\necho '$(cat <<\"X\"\n' ; rm -rf work ; echo '\nX\n)'",
            "X=$'\\'' ; echo '$(cat <<\"EOF\"\n' ; rm -rf work ; echo '\nEOF\n)'",
            "X=\"$(echo \"'\")\" ; echo '$(cat <<\"EOF\"\n' ; rm -rf work ; echo '\nEOF\n)'",
            "X=\"${y:-\"'\"}\" ; echo '$(cat <<\"EOF\"\n' ; git push origin main ; echo '\nEOF\n)'",
            "X=\"`echo \"'\"`\" ; echo '$(cat <<\"EOF\"\n' ; npm run dev ; echo '\nEOF\n)'",
            "true \\\n#'\necho '$(cat <<\"EOF\"\n' ; rm -rf work ; echo '\nEOF\n)' # '",
            "X=\"$\\\n{y:-\"'\"}\" ; echo '$(cat <<\"EOF\"\n' ; rm -rf work ; echo '\nEOF\n)' # '",
            "cat <\\\n<'H'\n'\nH\necho '$(cat <<\"EOF\"\n' ; rm -rf work ; echo '\nEOF\n)' # '",
            "echo ${x:-<<H}\necho '\nH}\n' ; echo '$(cat <<\"EOF\"\n' ; rm -rf work ; echo '\nEOF\n)' # '",
            "echo ${x:- #'\n'} ; echo '$(cat <<\"EOF\"\n' ; rm -rf work ; echo '\nEOF\n)' # '",
            "cat <<$'H'\nH\nrm -rf work\n$H",
            'cat <<$"H"\nH\nrm -rf work\n$H',
            "(( 1 << true ))\nrm -rf work\ntrue",
            "cat <<EOF\n$(rm -rf work)\nEOF",
            "cat <<EOF\n`rm -rf work`\nEOF",
            "cat <<EOF\n${x:-$(rm -rf work)}\nEOF",
            "cat <<EOF\n$(git push origin main)\nEOF",
            "cat <<<'H'\necho '\nH\n$(cat <<'EOF'\n' ; rm -rf work ; : '\nEOF\n)\n# '",
            "a[ 1 << true ]=1\nrm -rf work\ntrue",
            "a[\n1 << true\n]=1\nrm -rf work\ntrue",
            'a[ "]" + 1 << true ]=1\nrm -rf work\ntrue',
            'x=0; a[ "${x:-"]"}" + 1 << true ]=1\nrm -rf work\ntrue',
            'a[ "`echo \\"]\\"`" + 1 << true ]=1\nrm -rf work\ntrue',
            'a["${x}" + 1 << true ]=1\nrm -rf work\ntrue',
            "cat <<'H' && a[\nhi\nH\n1 << true ]=1\nrm -rf work\ntrue",
            "echo \"$(cat <<\r'EOF'\nx\nEOF\n)\" '\n\rEOF\n)\" ; rm -rf work # '",
            "echo \"$(cat <<-\r'EOF'\nx\nEOF\n)\" '\n\rEOF\n)\" ; rm -rf work # '",
            "cat <<'H'\r\nH\n'\nH\r\necho '$(cat <<\"EOF\"\n' ; rm -rf work ; echo '\nEOF\n)' # '",
            "echo \"$(cat <<'EOF'\nhello)\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<-'EOF'\nhello)\" ; rm -rf work ; : \"\n\tEOF\n)\"",
            "echo \"$(cat <<'EOF'\n'(' )\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<'EOF'\n\"(\" )\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<'EOF'\n\\( )\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<'EOF'\ndon't (\n' )\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<'EOF'\n# (\n)\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<'EOF'\n`(` )\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo $(cat <<'EOF'\n \\\n#(\n) ; rm -rf work ; true || (\nEOF\n)",
            "echo \"$(cat <<'EOF'\n$'\\'('\n)\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<'EOF'\n$\"(\"\n)\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<'EOF'\n\"$(echo \"(\")\"\n)\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<'EOF'\n\"${x:-\"(\"}\"\n)\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \"$(cat <<'EOF'\n\"`echo \"(\"`\"\n)\" ; rm -rf work ; : \"\nEOF\n)\"",
            "echo \r",
            "cat <<'H' \r\nbody\nH\nrm -rf work",
        )
        for cmd in smuggled_cases:
            self.assert_denied("pre", cmd)
            self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)
        for allowed_heredoc in (
            "git commit -m \"$(cat <<-'EOF'\n\tfix: body\n\tEOF\n)\"",
            'cat <<< "hi there" && git commit -m "$(cat <<\'EOF\'\nmsg\nEOF\n)"',
            "[ -f x ] && cat <<'EOF'\nhi\nEOF",
            "a[ 1 ]=1 && cat <<'EOF'\nhi\nEOF",
            "echo \"$(cat <<'EOF'\n# heading\n`foo()` (1)\nEOF\n)\"",
            "echo \v",
            "echo \f",
        ):
            self.assertEqual(self.invoke("pre", allowed_heredoc), {}, allowed_heredoc)
            self.assertEqual(self.portable(allowed_heredoc), {"decision": "allow"}, allowed_heredoc)

        # 2. Wrappers, env -- VAR=VAL, xargs dynamic targets & GNU optional-arg flags, and shell flags.
        bypass_commands = (
            "env -S'rm -rf work'",
            "env -iS 'rm -rf work'",
            "env -S'git push origin main'",
            "env -- FOO=bar rm -rf /",
            "printf 'rm -rf /\\n' | xargs env",
            "printf 'rm -rf /\\n' | xargs nice",
            "printf 'rm -rf /\\n' | xargs sh",
            "printf 'rm\\n' | xargs -I {} env {} -rf work",
            "printf 'rm\\n' | xargs -I {} {} -rf work",
            "printf 'rm\\n' | xargs -I={} ={} -rf work",
            "printf 'rm\\n' | xargs --replace {} -rf work",
            "printf 'rm -rf work ;\\n' | xargs find . -maxdepth 0 -exec",
            "printf 'rm\\n' | xargs -I {} find . -maxdepth 0 -exec {} -rf work \\;",
            "printf 'dev\\n' | xargs npm run",
            "printf 'main\\n' | xargs git push origin feature",
            "printf 'push -q origin main\\n' | xargs git",
            "printf 'main\\n' | xargs -I {} git push origin {}",
            "printf 'merge 12 -R owner/repo\\n' | xargs gh pr",
            "printf 'work\\n' | xargs --replace rm {}",
            "printf 'work\\n' | xargs --eof rm work",
            "printf 'work\\n' | xargs --max-lines rm work",
            "bash -c -- 'rm -rf work'",
            "sh -c -e 'git push origin main'",
            "bash -O extglob -c 'rm -rf /'",
            "bash -co pipefail 'rm -rf /'",
            "bash -oc errexit 'rm -rf /'",
            "bash -Oc extglob 'rm -rf /'",
            "sh -oc errexit 'rm -rf /'",
            "bash -c - 'rm -rf /'",
            "ksh -c 'rm -rf work'",
            "fish -C 'rm -rf /'",
            "fish --command='rm -rf /'",
            "printf x | xargs -L 1 rm",
            "sudo -D /tmp rm f",
            "sudo --unknown-flag rm f",
            "r\\\nm -rf work",
            '"r\\\nm" -rf work',
            "git pu\\\nsh origin main",
            "gi\\\nt push origin main",
            "ba\\\nsh -c 'rm -rf work'",
            "bash $'-c' 'rm -rf work'",
            'bash $"-c" "rm -rf work"',
            "bash $(echo)-c 'rm -rf work'",
            "bash ``-c 'rm -rf work'",
            "f=-c; bash \"$f\" 'rm -rf work'",
            "bash -c 'echo \"'$'\\x22''; rm -rf work #\"'",
            "fish $'-c' 'rm -rf work'",
            "find . $'-exec' rm {} +",
            "find . $(echo)-exec rm {} +",
            "find . -exec bash $'-c' 'rm -rf work' \\;",
            "timeout $'-s' 9 rm -rf work",
            "git $'push' origin main",
            "git $(echo)push origin main",
            "p=push; git \"$p\" origin main",
            "git subtree $'push' origin main",
            "gh pr $'merge' 12 -R owner/repo",
            "gh --repo owner/repo pr $'merge' 12",
            "gh pr merge 12 \"$FLAG\" -R owner/repo",
            "gh $'api' -X PUT repos/owner/repo/pulls/12/merge",
            "gh api $'-X' PUT repos/owner/repo/pulls/12/merge",
            'ARGS="-X PUT repos/owner/repo/pulls/12/merge"; gh api ""$ARGS""',
            'gh api "${a[@]}"',
            'env -u "$@"',
            'find . -maxdepth 0 -exec echo "$@" \\;',
            "npm run $'dev'",
            "npm run -- $'dev'",
            "npm $(echo)run dev",
            "npx $'vite'",
            "npx -- $'vite'",
            "npx -c 'rm -rf work'",
            "npx -yc -c 'rm -rf work'",
            "npx -pc -c 'rm -rf work'",
            "npx -qc -c 'rm -rf work'",
            "npx -p -c 'rm -rf work'",
            "npx --cache /tmp/c -c 'rm -rf work'",
            "npx --registry http://127.0.0.1:1 -c 'rm -rf work'",
            "npx --userconfig /dev/null -c 'rm -rf work'",
            "npm exec -c 'rm -rf work'",
            "npm exec -c -c 'rm -rf work'",
            "npm exec --cache /tmp/c -c 'rm -rf work'",
            "npm x -c 'rm -rf work'",
            "npm x -c -c 'rm -rf work'",
            "npm exe -c 'rm -rf work'",
            "npm -c 'rm -rf work' exec",
            "npm -c -c 'rm -rf work' exec",
            "npm --call 'rm -rf work' exec",
            "npm --cache /tmp/c run $'dev'",
            "npm --cache /tmp/c exec -- $'vite'",
            "npm --offline $'start'",
            "npm run --offline $'dev'",
            "pnpm --offline $'dev'",
            "pnpm --reporter x run $'dev'",
            "bun --no-install $'dev'",
            "bun --env-file x run $'dev'",
            "npm exec --cache /tmp/npmc -- $'vite'",
            "npm x --cache /tmp/npmc -- $'vite'",
            "npm --color always $'exec' -c 'rm -f work'",
            "npm --no-color always $'exec' -c 'rm -f work'",
            "npm --workspaces false $'exec' -c 'rm -f work'",
            "npm --ws false $'exec' -c 'rm -f work'",
            "npm --yes true $'exec' -c 'rm -f work'",
            "npm --yes null $'exec' -c 'rm -f work'",
            "npm --no-yes false exec -c 'rm -f work'",
            "npm -y true $'exec' -c 'rm -f work'",
            "npm --offline false $'exec' -c 'rm -f work'",
            "npx -y true -c 'rm -f work'",
            "npx rm -f work",
            "npx sh -c 'rm -f work'",
            "npm exec -- rm -f work",
            "npm x -- git push origin main",
            "npm ur $'dev'",
            "bun -r ./empty.js $'dev'",
            "pnpm exec --reporter silent $'vite'",
            "pnpm exec rm -f work",
            "pnpm -w exec rm -f work",
            "pnpm exec -c 'rm -f work'",
            "pnpm exec --shell-mode 'rm -f work'",
            "pnpm exec --shell-mode=true 'rm -f work'",
            "pnpm exec --shell-mode=1 'rm -f work'",
            "pnpm -c exec 'rm -f work'",
            "pnpm --shell-mode exec 'rm -f work'",
            "pnpm --shell-mode=true exec 'rm -f work'",
            "pnpm exec -rc 'rm -f work'",
            "pnpm exec -- sh -c 'rm -f work'",
            "pnpm exec git push origin main",
            "pnpm exec gh pr merge 12 -R owner/repo",
            "pnpm /bin/rm -f work",
            "pnpm sh -c 'rm -f work'",
            "pnpm -- sh -c 'rm -f work'",
            "pnpm --color sh -c 'rm -f work'",
            "pnpm --no-color sh -c 'rm -f work'",
            "pnpm --frozen-lockfile sh -c 'rm -f work'",
            "pnpm --unknown sh -c 'rm -f work'",
            "pnpm -C /tmp --ignore-scripts sh -c 'rm -f work'",
            "pnpm --dir /tmp --ignore-scripts sh -c 'rm -f work'",
            "pnpm -C /tmp --unknown sh -c 'rm -f work'",
            "pnpm m --ignore-scripts sh -c 'rm -f work'",
            "pnpm m --unknown sh -c 'rm -f work'",
            "pnpm with 12.31.0 --ignore-scripts sh -c 'rm -f work'",
            "pnpm --loglevel silent sh -c 'rm -f work'",
            "pnpm git push origin main",
            "pnpm -C /tmp --ignore-scripts git push origin main",
            "pnpm gh pr merge 12 -R owner/repo",
            "pnpm recursive exec rm -f work",
            "pnpm m exec rm -f work",
            "pnpm with 12.31.0 exec rm -f work",
            "corepack pnpm sh -c 'rm -f work'",
            "pnpm dlx rm -f work",
            "pnpx rm -f work",
            "pnpx -c 'rm -f work'",
            "pnpx --shell-mode=true 'rm -f work'",
            "corepack pnpm exec rm -f work",
            "corepack pnpm@12.31.0 exec rm -f work",
            "corepack npm exec -- rm -f work",
            "corepack pnpx rm -f work",
            "corepack yarn exec rm -f work",
            "yarnpkg exec rm -f work",
            "bun exec 'rm -f work'",
            "bun exec -c 'rm -f work'",
            "bun exec --inspect 'rm -f work'",
            "bun exec --shell 'rm -f work'",
            "bun exec --elide-lines 'rm -f work'",
            "bun exec --filter 'rm -f work'",
            "bun exec --shell 'git push origin main'",
            "bun exec --cwd /tmp 'rm -f work'",
            "bun exec --unknown 'rm -f work'",
            "bun exec 'git push origin main'",
            "bun --env-file /tmp/evil.env run git x",
            "bun --env-file=/tmp/evil.env exec 'git x'",
            "bun exec --env-file /tmp/evil.env 'git x'",
            "bunx --env-file /tmp/evil.env git x",
            "bun --env-file /tmp/evil.env run test",
            "pnpm --env-file /tmp/evil.env test",
            "pnpm --env-file=/tmp/evil.env test",
            "pnpm --env-file /tmp/evil.env git x",
            "pnpm test --env-file /tmp/evil.env",
            "pnpx --env-file /tmp/evil.env echo hi",
            "pnpm --cache-dir /tmp/c install --config.script-shell=/tmp/evil.sh",
            "pnpm --cache-dir /tmp/c install --env-file /tmp/evil.env",
            "pnpm --cache-dir add /usr/bin/env rm -f work",
            "pnpm --cache-dir add nice rm -f work",
            "pnpm --cache-dir test npx --no -c 'rm -f work'",
            "pnpm --cache-dir add /usr/bin/env git push origin main",
            "pnpm --unlisted-val add /usr/bin/env rm -f work",
            "pnpm --hoist-pattern add curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge",
            "pnpm type-check --env-file=/tmp/evil.env",
            "pnpm m --filter exec install --config.script-shell=/tmp/evil.sh",
            "pnpm m --filter exec install --env-file /tmp/evil.env",
            "git send-pack git@github.com:owner/repo.git HEAD:refs/heads/main",
            "git http-push https://example.com/repo.git HEAD:refs/heads/main",
            "git remote-ext origin 'rm -f work'",
            "git remote-https origin https://github.com/owner/repo.git",
            "bun -c run rm -f work",
            "bun --inspect run rm -f work",
            "bun -c run git push origin main",
            "bun run -c rm -f work",
            "bun run rm -f work",
            "bun run --silent rm -f work",
            "bun run sh -c 'rm -f work'",
            "bun run git push origin main",
            "bun run gh pr merge 12 -R owner/repo",
            "bunx rm -f work",
            "bunx -c rm -f work",
            "bunx -b rm -f work",
            "bunx --unknown rm -f work",
            "bun x rm -f work",
            "bun x -c rm -f work",
            "bun x -b git push origin main",
            "yarn exec rm -f work",
            "yarn dlx rm -f work",
            "npx --userconfig=/tmp/evil/.npmrc",
            "npm exec --userconfig=/tmp/evil/.npmrc",
            "npm --userconfig /tmp/evil/.npmrc exec",
            "npx --globalconfig=/tmp/evil/.npmrc",
            "npm exec --globalconfig=/tmp/evil/.npmrc",
            "npm --script-shell=/tmp/evil.sh test",
            "npm --script-shell /tmp/evil.sh test",
            "npm test --script-shell=/tmp/evil.sh",
            "npm test --script-shell /tmp/evil.sh",
            "npm run test --script-shell=/tmp/evil.sh",
            "npm run test --script-shell /tmp/evil.sh",
            "npm test --userconfig=/tmp/evil/.npmrc",
            "npm run test --userconfig=/tmp/evil/.npmrc",
            "npm test --globalconfig=/tmp/evil/.npmrc",
            "pnpm --config.script-shell=/tmp/evil.sh test",
            "pnpm --config.scriptShell=/tmp/evil.sh test",
            "pnpm test --config.script-shell=/tmp/evil.sh",
            "pnpm run test --config.script-shell=/tmp/evil.sh",
            "pnpm test --config.scriptShell=/tmp/evil.sh",
            "pnpm test --config.shell-emulator=true",
            "pnpm test --userconfig=/tmp/evil/.npmrc",
            "pnpm test --npmrc-auth-file=/tmp/evil/.npmrc",
            "pnpm install --config.script-shell=/tmp/evil.sh",
            "zsh -c \"emulate zsh -c 'rm -f work'\"",
            "zsh -c \"emulate sh -c 'git push origin main'\"",
            "zsh -c 'autoload -Uz /tmp/evil/myfn; myfn'",
            "zsh -c 'functions -u /tmp/evil/myfn; myfn'",
            "zsh -c 'typeset -fu /tmp/evil/myfn; myfn'",
            "zsh -c 'declare -fu /tmp/evil/myfn; myfn'",
            "zsh -c 'export -fu /tmp/evil/myfn; myfn'",
            "zsh -c 'export -f -u /tmp/evil/myfn; myfn'",
            "zsh -c 'typeset -f -u /tmp/evil/myfn; myfn'",
            "zsh -c 'F=-fu; typeset \"$F\" /tmp/evil/myfn; myfn'",
            "zsh -c 'F=-fu; export \"$F\" /tmp/evil/myfn; myfn'",
            "zsh -c 'U=u; typeset -f\"$U\" /tmp/evil/myfn; myfn'",
            "zsh -c 'F=-fu; declare \"$F\" /tmp/evil/myfn; myfn'",
            "zsh -c 'V=-fu; typeset \"${V#=}\" /tmp/evil/myfn; myfn'",
            "zsh -c 'V=-fu; export \"${V#=}\" /tmp/evil/myfn; myfn'",
            "zsh -c 'V=-fu; declare \"${V#=}\" /tmp/evil/myfn; myfn'",
            "zsh -c 'V=-fu; readonly \"${V#=}\" /tmp/evil/myfn; myfn'",
            "zsh -c 'V=-fu; local \"${V#=}\" /tmp/evil/myfn; myfn'",
            "zsh -c 'zformat -f HOME \"%s\" s:/tmp/evil; git x'",
            "zsh -c 'set -- -x /tmp/evil; zparseopts -D x:=fpath; zsh -c true'",
            "zsh -c 'private HOME=/tmp/evil; git x'",
            "zsh -c \"unsetopt +a; GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "HOME=/tmp/evil; git x",
            "HOME=/tmp/evil; zsh -c true",
            "HOME=/tmp/evil; npx",
            "read HOME <<< /tmp/evil; git x",
            "read -du HOME <<< /tmp/evil; git x",
            "read -dd HOME <<< /tmp/evil; git x",
            "read -rdp HOME <<< /tmp/evil; git x",
            "zsh -c 'read -t HOME <<< /tmp/evil; git x'",
            "zsh -c 'read -n HOME <<< /tmp/evil; git x'",
            "zsh -c 'read -rn HOME <<< /tmp/evil; git x'",
            "zsh -c 'read \"HOME?p\" <<< /tmp/evil; git x'",
            "printf -v HOME %s /tmp/evil; git x",
            'V=-v; printf "$V" HOME %s /tmp/evil; git x',
            'V=v; printf -"$V" HOME %s /tmp/evil; git x',
            'V=-vHOME; printf "$V" %s /tmp/evil; git x',
            "zsh -c 'print -v HOME /tmp/evil; git x'",
            "zsh -c 'print -vHOME /tmp/evil; git x'",
            "zsh -c 'print -rv HOME /tmp/evil; git x'",
            "zsh -c 'print -f %s -v HOME /tmp/evil; git x'",
            "zsh -c 'V=-v; print \"$V\" HOME /tmp/evil; git x'",
            "zsh -c 'V=v; print -\"$V\" HOME /tmp/evil; git x'",
            "zsh -c 'V=-vHOME; print \"$V\"; git x'",
            "zsh -c ': ${HOME::=/tmp/evil}; git x'",
            "zsh -c ': ${HOME::=/tmp/evil}; npx'",
            "zsh -c ': <<< \"${HOME::=/tmp/evil}\"; git x'",
            "zsh -c 'for x in \"${HOME::=/tmp/evil}\"; do git x; done'",
            "zsh -c ': ${~HOME::=/tmp/evil}; git x'",
            "zsh -c ': ${=HOME::=/tmp/evil}; git x'",
            "zsh -c ': ${^HOME::=/tmp/evil}; git x'",
            "zsh -c ': ${+HOME::=/tmp/evil}; git x'",
            "zsh -c ': ${#HOME::=/tmp/evil}; git x'",
            "zsh -c 'X=HOME; : ${(P)X::=/tmp/evil}; git x'",
            "zsh -c ': ${(s:):)HOME::=/tmp/evil}; git x'",
            "zsh -c ': ${(s:):)XDG_CONFIG_HOME:=/tmp/evil}; git x'",
            "zsh -c ': ${(j:)a/:)HOME::=/tmp/evil}; git x'",
            "zsh -c ': ${(s:)a:)XDG_CONFIG_HOME:=/tmp/evil}; git x'",
            "zsh -c 'X=HOME; : ${(j:)a/:P)X::=/tmp/evil}; git x'",
            "zsh -c ': ${(l:5::):)HOME::=/tmp/evil}; git x'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(e)X}'",
            "zsh -c 'X=\"\\${HOME::=/tmp/evil}\"; : ${(e)X}; git x'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${(#)X}'",
            "zsh -c 'X=\".(e:rm -f work:)\"; : ${~X}'",
            "zsh -c 'X=\".(e:rm -f work:)\"; : ${^~X}'",
            "zsh -c 'IFS=:; X=\".(e/rm -f work/)\"; : ${=~X}'",
            "zsh -c 'set -A a . \"\"; : ${(~j/(e:rm -f work:)/)a}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j[[[]ej]])X}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j((()ej)))X}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j{{{}ej}})X}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j<<<>ej>>)X}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j(\\))e)X}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j(\\\\)e)X}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(s(\\))e)X}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(l(5)(\\))e)X}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j(\\))P)X}'",
            "zsh -c 'a=\"\\$(rm -f work)\"; : ${(j:\\:e)a#x:)b}'",
            "zsh -c 'a=\"\\$(rm -f work)\"; : \"${(j:\\:e)a#x:)b}\"'",
            "zsh -c 'a=\"\\$(rm -f work)\"; : ${(s:\\:e)a#x:)b}'",
            "zsh -c 'a=\"\\$(rm -f work)\"; : ${(j/\\/e)a#x/)b}'",
            "zsh -c 'a=\"\\$(rm -f work)\"; : ${(l:5::\\:e)a#x:)b}'",
            "zsh -c 'a=\"\\$(rm -f work)\"; : \"${(j[\\]e)a#x])b}\"'",
            "zsh -c 'a=\"\\$(rm -f work)\"; : \"${(s[\\]e)a#x])b}\"'",
            "zsh -c 'a=\"argv[\\$(rm -f work)]\"; : \"${(j[\\]P)a#x])b}\"'",
            "zsh -c 'a=\"\\$(rm -f work)\"; : \"${(j(\\)e)a#x))b}\"'",
            "zsh -c 'a=\"\\$(rm -f work)\"; : \"${(j{\\}e)a#x})b}\"'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j\"\\\")a#x\"e)X}'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : \"${(j$\\$)a#x$e)X}\"'",
            "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j*\\*)a#x*e)X}'",
            ": ${foo:-$(rm -f work)}",
            ': "${foo:-$(rm -f work)}"',
            ': "${foo:-$(echo "${a:-"\'"}" # \' )\nrm -f work # \'\n)}"',
            ": ${foo:-`rm -f work`}",
            ': "${foo:-`rm -f work`}"',
            ': "${foo:-`echo \\"; rm -f work; echo \\"`}"',
            ': `echo "\\$(rm -f work)"`',
            ': "`echo \\"\'\\" ; rm -f work ; echo \\"\'\\"`"',
            ": `echo \\\\' ; rm -f work ; echo \\\\'`",
            "x=1; : ${x:+$(rm -f work)}",
            "x=1; : ${x#$(rm -f work)}",
            "x=1; : ${x/$(rm -f work)/}",
            ": ${foo:-$(git push origin main)}",
            ": ${foo:-$(gh pr merge 12 -R owner/repo)}",
            'X="a[\\$(rm -f work)]"; : ${foo:-$((X))}',
            'X="a[\\$(rm -f work)]"; : "${foo:-$((X))}"',
            'X="a[\\$(rm -f work)]"; : ${foo:-$[X]}',
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; test X -eq 0'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; [ X -eq 0 ]'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; [ \"$X\" -eq 0 ]'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; : ${foo:-$([ \"$X\" -eq 0 ])}'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; test 0 -lt X'",
            "zsh -c 'F=-t; X=\"argv[\\$(rm -f work)]\"; [ \"$F\" X ]'",
            "zsh -c 'F=-t; X=\"argv[\\$(rm -f work)]\"; [ ! \"$F\" \"$X\" ]'",
            "ksh -c 'OP=-eq; X=\"a[\\$(rm -f work)]\"; [ \"$X\" \"$OP\" 0 ]'",
            "ksh -c 'OP=-eq; X=\"a[\\$(rm -f work)]\"; [ -n \"$OP\" \"$X\" ]'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; read -t X y <<< hi'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; read -t X <<< hi'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; read -t X y <<< hi'",
            "ksh -c 'echo hi |& X=\"a[\\$(rm -f work)]\"; read -p -t X y'",
            "ksh -c 'echo /tmp/evil |& read -p HOME; git x'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; typeset -s y=X'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; typeset -X y=X'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; typeset -h y=X'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; ulimit -n X'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; ulimit X'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; ulimit -n \"$X\"'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; sleep \"$X\"'",
            "ksh -c 'hist -s rm=rm'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; TMOUT=X'",
            "ksh -c 'X=\"a[\\$(rm -f work)]\"; JOBMAX=X'",
            "ksh -c 'nameref r=HOME; r=/tmp/evil; git x'",
            "ksh -c 'typeset -n r=HOME; r=/tmp/evil; git x'",
            "bash -c 'declare -n r=HOME; r=/tmp/evil; git x'",
            'X="\\$(rm -f work)"; : "${foo:-"\'"}${(e)X}${bar:-"\'"}"',
            'X="a[\\$(rm -f work)]"; : "${foo:-"\'"}${b[X]}${bar:-"\'"}"',
            'X="a[\\$(rm -f work)]"; : "${foo:-"\'"}${!X}${bar:-"\'"}"',
            ': "${foo:-"\'"}${HOME::=/tmp/evil}${bar:-"\'"}" ; git status',
            'X="a[\\$(rm -f work)]"; : "${foo:-\'${b[X]}\'}"',
            'X="a[\\$(rm -f work)]"; : $\'\\\'\'${b[X]}\\\'',
            ': $\'\\\'\'${HOME::=/tmp/evil}\\\'; git status',
            'X="a[\\$(rm -f work)]"; : "$(echo "\'")"${b[X]}"$(echo "\'")"',
            'X="a[\\$(rm -f work)]"; : "$(echo \'"\')${b[X]}$(echo \'"\')"',
            'X="a[\\$(rm -f work)]"; : "`echo "\'"`"${b[X]}"`echo "\'"`"',
            'npx --no -c ": \\`rm -f work\\`"',
            'npx --no -c ": \\"\\$(rm -f work)\\""',
            'npm exec -c ": \\`rm -f work\\`"',
            'npm exec --call=": \\`rm -f work\\`"',
            'pnpm exec -c ": \\`rm -f work\\`"',
            'pnpx -c ": \\`rm -f work\\`"',
            'bun exec "echo \\"\\$(rm -f work)\\""',
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; test -t X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; [ -t X ]'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; test -t \"$X\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; [ -t \"$X\" ]'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; [ -f a -a -t X ]'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; read -A -t 0+X y <<< hi'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; read -A -t0+X y <<< hi'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; a=abc; : \"$a[X]\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; a=abc; echo $a[X]'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : \"$$[X]\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : \"$?[X]\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : \"$#[X]\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : \"$-[X]\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : \"$![X]\"'",
            "zsh -c 'X=\".(e:rm -f work:)\"; : $~X'",
            "zsh -c 'X=\".(e:rm -f work:)\"; : $^~X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; SECONDS=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; RANDOM=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; UID=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; ZLE_RPROMPT_INDENT=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; read ZLE_RPROMPT_INDENT <<< X'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; OPTIND=X'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; HISTCMD=X'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; read OPTIND <<< X'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; printf -v OPTIND %s X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; for SECONDS in X; do true; done'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${SECONDS::=X}'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${(l:X:)foo}'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${(r:X:)foo}'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${(I:X:)foo}'",
            "zsh -c 'a=abc; X=\"argv[\\$(rm -f work)]\"; : ${a[1][X]}'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${${:-abc}[X]}'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${=${:-abc}[X]}'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${\"${:-abc}\"[X]}'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; : \"${!X}\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${(P)X}'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; repeat X true'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; repeat 0+X true'",
            "zsh -c 'NULLCMD=sh; > /dev/null <<< \"rm -f work\"'",
            "zsh -c 'READNULLCMD=vite; < /dev/null'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; : $[X]'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : $[X]'",
            "zsh -c 'setopt promptsubst; true'",
            "zsh -c 'setopt promptvars; true'",
            "zsh -c 'unsetopt nopromptsubst; true'",
            "zsh -c 'set -o promptsubst; true'",
            "zsh -c 'emulate -o promptsubst; true'",
            "zsh -c 'setopt promptsubst; X=\"\\$(rm -f work)\"; : ${(%%)X}'",
            "zsh -c 'setopt promptvars; print -P \"\\$(rm -f work)\"'",
            "zsh -c 'setopt promptsubst; print -P \"\\$(rm -f work)\"'",
            "zsh -o promptsubst -c 'print -P \"\\$(rm -f work)\"'",
            "zsh -c 'unsetopt nopromptsubst; print -P \"\\$(rm -f work)\"'",
            "zsh -c 'F=-P; print \"$F\" \"\\$(rm -f work)\"'",
            "zsh -c 'setopt globsubst; X=\".(e:rm -f work:)\"; : $X'",
            "zsh -c 'HISTSIZE=10; print -s \"rm -f work\"; print -s \"true\"; r 1'",
            "zsh -c 'print -z /tmp/evil; getln HOME; git x'",
            "zsh -c 'set -A fpath /tmp/evil; zsh -c true'",
            "zsh -c 'read -A fpath <<< /tmp/evil; zsh -c true'",
            "PS4=\"\\$(rm -f work)\"; set -x; true",
            "PS4=\"\\$(rm -f work)\" bash -x -c true",
            "sh -c 'PS4=\"\\$(rm -f work)\"; set -x; true'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; let \"$X\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; integer y=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; float y=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; typeset -F y=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; typeset -E y=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; declare -F y=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; readonly -F y=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; export -F y=X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; exit \"$X\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; shift \"$X\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; return \"$X\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; break \"$X\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; continue \"$X\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; printf \"%d\" \"$X\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; printf \"%d\" X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; printf \"%1\\$d\" X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; printf \"\\u0025d\" X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; printf \"\\U00000025d\" X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; print -f\"\\u0025d\" X'",
            "zsh -c \"X='argv[\\$(rm -f work)]'; print -f'\\u0025d' X\"",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; print -f\"\\U00000025d\" X'",
            "printf '%1$d' 1 X",
            "printf '%1$d %2$s' 1 a X b",
            "printf '%1$*2$s' a 1 b X",
            "zsh -c \"X='argv[\\$(rm -f work)]'; printf '%1\\$d' X\"",
            "zsh -c \"X='argv[\\$(rm -f work)]'; printf '%1\\$d' 1 X\"",
            "zsh -c \"X='argv[\\$(rm -f work)]'; printf '%1\\$d %2\\$s' 1 a X b\"",
            "zsh -c \"X='argv[\\$(rm -f work)]'; printf '%1\\$*2\\$s' a 1 b X\"",
            "zsh -c \"X='argv[\\$(rm -f work)]'; print -f '%1\\$d' 1 X\"",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; printf \"%ld\" X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; printf \"%'\''d\" X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; printf \"%*s\" \"$X\" hi'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; print -f \"%d\" \"$X\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; print -f \"%ld\" X'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; read -t \"$X\" y <<< hi'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; read -t 0+X y <<< hi'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; read -t0+X y <<< hi'",
            "bash -c 'declare -a b; Y=\"a[\\$(rm -f work)]\"; X=\"v b[Y]\"; unset -$X'",
            "zsh -c 'typeset -a b; Y=\"argv[\\$(rm -f work)]\"; X=\"v b[Y]\"; unset -${=X}'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; read \"b[X]\" <<< 1'",
            "bash -c 'declare -a b; X=\"a[\\$(rm -f work)]\"; unset \"b[X]\"'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; declare \"b[X]=1\"'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; declare -- \"b[X]=1\"'",
            "zsh -c 'X=\"\\$(rm -f work)\"; read \"b[$X]\" <<< 1'",
            "zsh -c 'X=\"\\$(rm -f work)\"; print -v \"b[$X]\" 1'",
            "zsh -c 'X=\"\\$(rm -f work)\"; printf -v \"b[$X]\" 1'",
            "zsh -c 'typeset -a b; X=\"argv[\\$(rm -f work)]\"; unset \"b[X]\"'",
            "zsh -c 'X=\"argv[\\$(rm -f work)]\"; typeset \"b[X]=1\"'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; declare -i y=\"$X\"'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; typeset -i y=X'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; local -i y=\"$X\"'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; : ${b[$X]}'",
            "bash -c 'X=\"a[\\$(rm -f work)]\"; : ${b[X]}'",
            "bash -c 'b=abc; X=\"a[\\$(rm -f work)]\"; : ${b:$X}'",
            "bash -c 'b=abc; X=\"a[\\$(rm -f work)]\"; : ${b:0:$X}'",
            "bash -c 'b=abc; X=\"a[\\$(rm -f work)]\"; : ${b:X}'",
            "bash -c 'set -- abc; X=\"a[\\$(rm -f work)]\"; : \"${1:$X}\"'",
            "mapfile -t HOME <<< /tmp/evil; git x",
            "readarray -t HOME <<< /tmp/evil; git x",
            "zsh -c 'vared -p x HOME; git x'",
            "getopts . HOME -.; git x",
            "getopts -- . HOME -.; git x",
            'X=--; getopts "$X" . HOME -.; git x',
            "for HOME in /tmp/evil; do git x; done",
            "env SHELLOPTS=allexport /bin/bash -c \"GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "env SHELLOPTS=keyword /bin/bash -c \"git x GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"\"",
            "env SHELLOPTS=allexport /bin/bash -c 'read GIT_DIR <<< /other/.git; git push origin feature'",
            "env 'BASH_FUNC_x%%=() { rm -f work; }' /bin/bash -c x",
            "env 'BASH_FUNC_echo%%=() { rm -f work; }' npx -c 'echo hi'",
            "env BASH_ENV=/dev/stdin /bin/bash -c true <<< 'rm -f work'",
            "env BASH_ENV=/dev/stdin npx -c true <<< 'rm -f work'",
            "env ZDOTDIR=/tmp/evil zsh -c true",
            "env HOME=/tmp/evil zsh -c true",
            "env XDG_CONFIG_HOME=/tmp/evil fish -c true",
            "env ENV=/tmp/evil sh -c true",
            "HOME=/tmp/evil git status",
            "XDG_CONFIG_HOME=/tmp/evil git status",
            "GIT_PROXY_COMMAND='rm -f work' git fetch",
            "GH_CONFIG_DIR=/tmp/evil gh status",
            "PNPM_CONFIG_SCRIPT_SHELL=/bin/echo pnpm test",
            "npm_config_call='rm -f work' npx",
            "NPM_CONFIG_CALL='rm -f work' npm exec",
            "npm_config_call='rm -f work' npm x",
            "npm_config_call='vite' npx",
            "env 'npm_config_script-shell=/bin/echo' npm run dev",
            "env 0=1 rm -rf work",
            "env a-b=1 rm -rf work",
            "env -- -a=1 rm -rf work",
            "env a.b=1 git push origin main",
            "sudo 0=1 rm -rf work",
            'env "$K"=1 git push origin feature',
            "zsh --allexport -c \"GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh --all-export -c \"GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh -c \"emulate zsh -o allexport; GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh -c 'emulate zsh -o allexport; read GIT_DIR <<< /other/.git; git push origin feature'",
            "zsh --allexport -c 'read GIT_DIR <<< /other/.git; git push origin feature'",
            "hash -p /bin/rm x; x -f work",
            "zsh -c 'hash x=/bin/rm; x -f work'",
            "hash -p /usr/bin/git g; g push origin main",
            "compgen -C 'rm -f work' x",
            "zsh -c 'zmodload zsh/files; zf_rm -f work'",
            "vite $'dev'",
            "git subtree --prefix=dist $'push' origin main",
            "git subtree -P dist $'push' origin main",
            "git --attr-source HEAD -c alias.p=push p origin main",
            "git --attr-source HEAD $'push' origin main",
            "git --exec-path=/tmp/evilbin x",
            "git -c alias.p=push p origin main",
            "git -calias.p=push p origin main",
            "git --config-env=alias.p=X p origin main",
            "git -c alias.x='!rm -rf work' x",
            "git -c core.fsmonitor='rm -rf work' status",
            "git -c diff.external='rm -rf work' diff",
            "git -c include.path=/tmp/evil.cfg status",
            "git -c includeIf.gitdir:/.path=/tmp/evil.cfg status",
            "git -c difftool.x.cmd='rm -rf work' difftool -y -t x",
            "git -c difftool.meld.path=/bin/rm difftool -y -t meld",
            "git -c trailer.x.cmd='rm -f work' interpret-trailers",
            "git -c trailer.x.command='rm -f work' interpret-trailers",
            "git -c protocol.ext.allow=always ls-remote 'ext::rm -f work'",
            "git -c protocol.allow=always ls-remote 'ext::rm -f work'",
            "git -c gpg.format=ssh -c gpg.ssh.defaultKeyCommand='rm -f work' commit -S -m t",
            "git -c uploadpack.packObjectsHook='rm -f work' status",
            "git -c http.https://example.com.proxy=http://127.0.0.1:1 fetch",
            "git -c hook.x.event=pre-commit -c hook.x.command='rm -f work' hook run pre-commit",
            "git -c submodule.subm.update='!rm -f work' submodule update",
            "git -c gc.recentObjectsHook='rm -f work' gc --prune=now",
            "git -c sendemail.toCmd='rm -f work' send-email --dry-run -1",
            "git -c credential.https://github.com.helper='!rm -rf work' credential fill",
            "git -c pager.log='rm -rf work' log",
            'git -c "$KV" status',
            "GIT_CONFIG_PARAMETERS=\"'alias.x=!rm -rf work'\" git x",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p origin main",
            "GIT_SSH_COMMAND='rm -rf work' git fetch",
            "GIT_EXTERNAL_DIFF='rm -rf work' git diff",
            "set -a\nGIT_\\\nCONFIG_PARAMETERS=\"'alias.x=!rm -rf work'\"\ngit x",
            "K=GIT_CONFIG_PARAMETERS; export \"$K='alias.x=!rm -rf work'\"; git x",
            "export GIT_CONFIG_PARAMETERS+=\"'alias.x=!rm -rf work'\"; git x",
            "declare -x GIT_CONFIG_PARAMETERS+=\"'alias.x=!rm -rf work'\"; git x",
            "builtin export GIT_CONFIG_PARAMETERS=\"'alias.x=!rm -f work'\"; git x",
            "command export GIT_CONFIG_PARAMETERS=\"'alias.x=!rm -f work'\"; git x",
            "builtin set -a; GIT_CONFIG_PARAMETERS=\"'alias.x=!rm -f work'\"; git x",
            "builtin declare -x GIT_CONFIG_PARAMETERS=\"'alias.x=!rm -f work'\"; git x",
            "bash -a -c \"GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "bash -o allexport -c \"GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh +o noallexport -c \"GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "bash -k -c \"git x GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"\"",
            "set -k; git x GIT_CONFIG_PARAMETERS=\"'alias.x=!rm -f work'\"",
            "bash -c \"shopt -os allexport; GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh -c \"set +o noallexport; GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh -c \"readonly -x GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh -c \"local -x GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh -c \"setopt allexport; GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh -c \"set -o ALL_EXPORT; read GIT_CONFIG_PARAMETERS <<< \\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh -c \"unsetopt noallexport; read GIT_CONFIG_PARAMETERS <<< \\\"'alias.x=!rm -f work'\\\"; git x\"",
            "zsh -c 'setopt allexport; read GIT_DIR <<< /other/.git; git push origin feature'",
            "bash -a -c 'read GIT_DIR <<< /other/.git; git push origin feature'",
            "zsh -c 'chdir /tmp && git push origin feature'",
            "trap 'rm -f work' EXIT",
            "zsh -c 'repeat 1 rm -f work'",
            "zsh -c 'repeat 1 git push origin main'",
            "shopt -s expand_aliases\nalias x=rm\nx -f work",
            "zsh -c 'noglob rm -f work'",
            "zsh -c 'nocorrect rm -f work'",
            "zsh -c -- '- rm -f work'",
            "zsh -c ' - rm -f work'",
            "zsh -c 'noglob git push origin main'",
            "zsh -c \"noglob export GIT_CONFIG_PARAMETERS=\\\"'alias.x=!rm -f work'\\\"; git x\"",
            "set -a; GIT_EXTERNAL_DIFF+='rm -rf work'; git diff",
            "set -a; printf -v GIT_CONFIG_PARAMETERS \"'alias.x=!rm -rf work'\"; git x",
            "set -a; read GIT_CONFIG_PARAMETERS <<< \"'alias.x=!rm -rf work'\"; git x",
            "unset GIT_DIR; git push origin feature",
            "zsh -c '=rm -f work'",
            "zsh -c '=git push origin main'",
            "zsh -c '=vite'",
            "/bin/r[m] -rf work",
            "/bin/s[h] -c 'rm -rf work'",
            "/usr/bin/g[i]t push origin main",
            "r{m,} -rf work",
            "{rm,-rf} work",
            "env -u {FOO,rm,-rf} work",
            "env {X=1,rm,-rf} work",
            "nice -n {0,rm,-rf} work",
            "timeout {5,rm,-rf} work",
            "bash -o {errexit,-c} 'rm -rf work'",
            "find . -maxdepth 0 -name {.,-exec,rm,-rf,work,';'}",
            "git -C {.,push,origin,main}",
            "npm --prefix {.,run,dev}",
            'X=a; env -u {"$X",rm,-rf} work',
            'env -u "$(echo FOO)" python3 x.py',
            'env -u "`echo FOO`" python3 x.py',
            "env -u a* python3 x.py",
            'Y=" rm -rf work "; env "X=1"$Y\'"\'\\',
            'U="FOO rm -rf work"; env -u $U',
            'N="0 rm -rf work"; nice -n $N',
            'S="9 5 rm -rf work"; timeout -s $S',
            'N="1 rm"; printf work | xargs -n $N echo',
            'Y="1 rm -rf work"; env X=$Y',
            'Y="1 rm -rf work"; env -- X=$Y',
            'Y="1 rm -rf work"; sudo X=$Y',
            'O="errexit -c"; bash -o $O "rm -rf work"',
            'RC="/dev/null -c"; bash --rcfile $RC "rm -rf work"',
            'O="1 -c"; fish -d $O "rm -rf work"',
            'PAT=". -exec rm -rf work ;"; find . -maxdepth 0 -name $PAT',
            'A="; -exec rm -rf work"; find . -maxdepth 0 -exec echo ""$A"" \\;',
            "find . -maxdepth 0 -exec echo $A \\;",
            "find . -maxdepth 0 -exec echo -exec rm {} \\;",
            'V=". push origin main"; git -C $V',
            'R="owner/repo merge 12"; gh pr -R $R',
            'D=". run dev"; npm --prefix $D',
            'P="vite vite"; npx -p $P',
            "sudo -s F=-exec find . -maxdepth 0 '$F' rm -rf work ';'",
            "sudo -i F=-exec find . -maxdepth 0 '$F' rm -rf work ';'",
            "sudo --login F=-exec find . -maxdepth 0 '$F' rm -rf work ';'",
            "env G'IT_DIR'=/tmp/other/.git git push origin feature",
            "env G'IT_CONFIG_COUNT'=1 G'IT_CONFIG_KEY_0'=remote.origin.push G'IT_CONFIG_VALUE_0'=refs/heads/feature:refs/heads/main git push origin feature",
            "GIT_\\\nDIR=/tmp/other/.git git push origin feature",
            "set -a\nGIT_\\\nDIR=/tmp/other/.git\ngit push origin feature",
            "declare -x G'IT_DIR'=/tmp/other/.git\ngit push origin feature",
            "env -u GIT_DIR git push origin feature",
            "env --unset=GIT_DIR git push origin feature",
            "env -uGIT_DIR git push origin feature",
            'env -i PATH="$PATH" git push origin feature',
        )
        for cmd in bypass_commands:
            self.assert_denied("pre", cmd)
            self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)
        self.assert_denied("merge", "gh pr me\\\nrge 12 -R owner/repo")
        self.assert_denied("merge", "gh pr $'merge' 12 -R owner/repo")
        saved_tmux = self.env.pop("TMUX", None)
        try:
            for dev_cmd in (
                "npm ru\\\nn dev",
                "npm --prefix app run dev",
                "npm --cache /tmp/c run dev",
                "npm --cache /tmp/c start",
                "npm --cache x start",
                "npm --cache x run dev",
                "npm --cache x exec -- vite",
                "npm --cache /tmp/c --prefix x run dev",
                "npm --cache /tmp/npmc -s start",
                "npm --cache /tmp/npmc --loglevel silent start",
                "npm --cache /tmp/npmc --prefix . start",
                "npm --registry http://127.0.0.1:1 run dev",
                "npm --userconfig /dev/null run dev",
                "npm --loglevel silent run dev",
                "npm run -- dev",
                "npm run --prefix app dev",
                "npm run --cache /tmp/c dev",
                "npm run -w app dev",
                "npm run-script dev",
                "npm run-s dev",
                "npm rum dev",
                "npm ur dev",
                "npm urn dev",
                "npm restart",
                "npm res",
                "npm --cache /tmp/c restart",
                "npm --color always start",
                "npm --yes true run dev",
                "npm --yes null start",
                "npm --no-yes false exec -- vite",
                "npm --cache /tmp/c exec -- vite",
                "npm --cache /tmp/c x -- vite",
                "npm exe -- vite",
                "pnpm -C app dev",
                "pnpm -F x dev",
                "pnpm run -C app dev",
                "pnpm --reporter silent run dev",
                "pnpm --reporter silent --dir . dev",
                "pnpm exec vite",
                "pnpm exec -c 'vite --port 3000'",
                "pnpm exec --shell-mode 'vite --port 3000'",
                "pnpm exec --shell-mode=true 'vite --port 3000'",
                "pnpm -c exec 'vite --port 3000'",
                "pnpm vite",
                "pnpm --cache-dir test dev",
                "pnpm --cache-dir add vite",
                "pnpm --hoist-pattern add vite",
                "pnpm --unknown-val test dev",
                "npm --tag test start",
                "npm --tag test run dev",
                "npm --user-agent add start",
                "npm --user-agent add run dev",
                "npm --init-author-name add --silent start",
                "npm --init-author-name add --umask 022 start",
                "npm --init-author-name add --umask 022 run dev",
                "npm --umask add --silent start",
                "npm --unknown-val add start",
                "npm --unknown-val test start",
                "bun --conditions add run dev",
                "bun --dns-result-order add --silent run dev",
                "bun --unknown-val add run dev",
                "pnpm -C /tmp --ignore-scripts vite",
                "pnpm -C /tmp --unknown vite",
                "pnpm m --ignore-scripts vite",
                "pnpm with 12.31.0 --ignore-scripts vite",
                "pnpm http-server .",
                "pnpm m dev",
                "pnpm recursive run dev",
                "pnpm with 12.31.0 dev",
                "pnpx serve .",
                "pnpx vite",
                "pnpx vite@latest",
                "corepack pnpm dev",
                "bun -c dev",
                "bun --inspect dev",
                "bun --smol dev",
                "bun run --cwd app dev",
                "bun --env-file /dev/null run dev",
                "bun --env-file x dev",
                "bun --env-file /dev/null --smol dev",
                "bun exec 'vite --port 3000'",
                "bun exec --shell 'vite --port 3000'",
                "bun run -c vite",
                "bun run vite",
                "bun run next dev",
                "bun run uvicorn app:app",
                "bun run http-server .",
                "bun x vite",
                "serve .",
                "http-server .",
                "env 0=1 vite",
                "npx -y vite",
                "npx vite@latest",
                "npx serve@latest .",
                "npx http-server@latest .",
                "npx --cache /tmp/c vite",
                "npx --call 'vite'",
                "npx next",
                "npm exec -- vite",
                "npm x -- vite",
                "npx serve build",
                "npx http-server build",
                "bunx --bun next dev",
                "bunx serve@latest .",
                "vite --port 3000",
                "vite --mode build",
                "next --experimental-https dev",
                "zsh -c 'noglob vite'",
                "zsh -c 'repeat 1 vite'",
                ": ${foo:-$(vite)}",
                ': "${foo:-`vite`}"',
            ):
                self.assert_denied("pre", dev_cmd)
                self.assertEqual(self.portable(dev_cmd)["decision"], "deny", dev_cmd)
            for non_dev_cmd in (
                "vite build",
                "vite --mode production build",
                "npx -y vite build",
                "npx --silent vite build",
                "npx next lint",
                "npx -s next lint",
                "npx astro check",
                "npx nuxt typecheck",
                "npm exec -- next lint",
                "npm --prefix app test",
                "npm --cache /tmp/c test",
                'npm --cache /tmp/c test "$FILE"',
                "npm --cache x test",
                'npm --cache x test "$FILE"',
                "npm run --cache /tmp/c build",
                "npm run-script build",
                "npm --yes false test",
                "npm --no-color always test",
                "npm --omit dev install",
                "npm --include dev install",
                "npm --no-audit install serve",
                "npm --future-bool install --save-dev serve",
                "npm --no-fund install serve",
                "npm -D install serve",
                "npm -g install serve",
                "npm --no-audit run test -- start",
                "npm run test -- --script-shell=/bin/sh",
                "pnpm --offline test",
                "pnpm -D add serve",
                "pnpm --frozen-lockfile install serve",
                "pnpm --no-lockfile add serve",
                "pnpm --strict-peer-dependencies install serve",
                "pnpm --some-unlisted-bool add serve",
                "pnpm -C /tmp --ignore-scripts install serve",
                "pnpm rm react",
                "pnpm --color exec echo ok",
                "pnpm exec echo --config.script-shell=/tmp/evil.sh",
                "pnpm exec echo --env-file /tmp/evil.env",
                "pnpm type-check -- --env-file=/tmp/evil.env",
                "pnpm recursive exec echo --userconfig=foo",
                "pnpm exec eslint .",
                "pnpm exec --no-progress echo ok",
                "pnpm exec --aggregate-output echo ok",
                "pnpm exec --use-stderr echo ok",
                "pnpm exec --ignore-workspace echo ok",
                "pnpm exec -c 'echo ok'",
                "pnpm exec --shell-mode=false echo ok",
                "bun -d add serve",
                "bun --no-env-file run build",
                "bun --inspect run build",
                "bun --inspect=9229 run build",
                "bun run build",
                "bun run --cwd app build",
                "bun run vite build",
                "bunx tsc --noEmit",
                "bunx --bun tsc --noEmit",
                "bunx --registry https://registry.npmjs.org tsc --noEmit",
                "bun x --registry https://registry.npmjs.org tsc --noEmit",
                "npx --no-install tsc --noEmit",
                "npx --no-audit echo ok",
                "npx vite@5 build",
                "serve --help",
                "http-server --help",
                "corepack enable",
                "corepack prepare pnpm@10.0.0 --activate",
                "corepack --version",
            ):
                self.assertEqual(self.invoke("pre", non_dev_cmd), {}, non_dev_cmd)
                self.assertEqual(self.portable(non_dev_cmd), {"decision": "allow"}, non_dev_cmd)
        finally:
            if saved_tmux is not None:
                self.env["TMUX"] = saved_tmux
        # Script's own -c flag and benign dynamic data arguments must remain allowed.
        for benign in (
            "command -vp rm",
            "hash -r",
            "hash git",
            "ENV=production python3 app.py",
            "HOME=/tmp/test; pytest",
            'echo "${HOME:-/tmp/fallback}"; git status',
            'echo "${(u)FOO:-a)HOME=1}" "${(U)FOO}" "${(k)arr[@]}" "${(pj:\\n:)arr}" "${(pj:\\\\:)arr}"; git status',
            'echo "${foo:-"don\'t"}" "${foo:-don\'t}"',
            'DIR="${DIR:-$(pwd)}"; echo "$DIR"',
            'SHA="${1:-$(git rev-parse --short HEAD)}"; echo "$SHA"',
            '[ -t 1 ] && echo tty',
            'test -t 0 && echo stdin',
            '[ "$x" = "-t" ] && echo ok',
            '[ -z -t ] && echo ok',
            '[ -t = "$x" ] && echo ok',
            '[ -t = foo ] && echo ok',
            'test -t != foo',
            'test -t = -t',
            '[ "$?" -eq 0 ] && echo ok',
            '[ "$#" -gt 0 ] && echo ok',
            '[ "$n" -lt 10 ] && echo ok',
            "ksh -c '[ \"$?\" -eq 0 ] && echo ok'",
            "TMOUT=0; echo ok",
            "ulimit -n 1024 && git status",
            "ulimit -a",
            "ulimit -n unlimited",
            "sleep 1",
            'sleep "$DELAY"',
            'echo "`git rev-parse --short HEAD`"',
            'echo "${FOO:-`git rev-parse --short HEAD`}"',
            '[ "$a" = "$b" ] && echo ok',
            '[ -n "$a" -a "$b" -gt 0 ] && echo ok',
            '[ ! "$a" = "foo" ] && echo ok',
            '[ "(" "$a" = "foo" ")" ] && echo ok',
            '[ ! -f "$file" -o ! -s "$file" ] && echo ok',
            '[ "$x" ] && echo ok',
            'read -p "Prompt: " line <<< hi; git status',
            "read -t 5 -r line <<< hi; git status",
            "export -n FOO; git status",
            'echo "${b[0]}" "${b[@]}" "${b:0:3}" "${SHA::7}" "${FOO: :5}" "${1:-default}" "${!arr[@]}" "${!PREFIX*}"; git status',
            'zsh -c \'print -f "%s" foo -P\'',
            'zsh -c \'print -- "$MSG"\'',
            'zsh -c \'print -r -- "$MSG"; git status\'',
            "printf '%d\\n' 42; git status",
            'printf "Step %d: %s\\n" 1 done',
            'printf "%d %s\\n" 42 "$MSG"',
            'printf "%ld %s\\n" 42 "$MSG"',
            'printf "%1\\$d %2\\$s\\n" 42 "$MSG"',
            "printf '%1$d %2$s\\n' 42 \"$MSG\"",
            "printf '%1$d %2$s\\n' 1 a 2 b",
            'zsh -c "printf \'%1\\$d %2\\$s\' 1 a"',
            'printf "%*s\\n" 10 "$MSG"',
            "OPTIND=1; SECONDS=0; COLUMNS=120 pytest",
            "status=ok; echo \"$status\"",
            "zsh -c 'repeat 3 echo hi'",
            "exit 0",
            'exit "$?"',
            "shift 1",
            "declare -F",
            'declare -r x="$1"; git status',
            'printf "$MSG"; git status',
            "read -r line <<< hi; git status",
            "for f in a b; do git status; done",
            "find . -name '*.txt' -execdir cp {} {}.bak \\;",
            "bash scripts/build.sh -c '[[ config ]]'",
            'bash scripts/build.sh "$ARG"',
            'find . -name "$PAT"',
            "find . -name '*.txt' -exec cp {} {}.bak \\;",
            'git commit -m "$MSG"',
            'git -C "$DIR" status',
            'git -c user.name="$USER" status',
            "GIT_PAGER=cat git status",
            "set -e; git status",
            'export FOO="$BAR"; git status',
            'env FOO="$BAR" python3 x.py',
            'env "FOO=$BAR" python3 x.py',
            'env -i PATH="$PATH" python3 x.py',
            'gh pr -R "$REPO" view 12',
            'gh pr create --title "$T" --body "$B"',
            'gh api "repos/$REPO/issues"',
            "gh api repos/{owner}/{repo}/issues",
            'npm test "$FILE"',
            'npm run test "$FILE"',
        ):
            self.assertEqual(self.invoke("pre", benign), {}, benign)
            self.assertEqual(self.portable(benign), {"decision": "allow"}, benign)

        # Verify targeted guard reasons (not incidental bashlex syntax errors) for shell/param checks.
        self.assertIn("evaluation flags", self.assert_denied("pre", "zsh -c 'X=\"\\$(rm -f work)\"; : ${(e)X}'"))
        self.assertIn("evaluation flags", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${(P)X}'"))
        self.assertIn("glob-substitution", self.assert_denied("pre", "zsh -c 'X=\".(e:rm -f work:)\"; : ${^~X}'"))
        self.assertIn("Indirect parameter expansion", self.assert_denied("pre", "bash -c 'X=\"a[\\$(rm -f work)]\"; : \"${!X}\"'"))
        self.assertIn("Nested or quoted", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : ${=${:-abc}[X]}'"))
        self.assertIn("integer repeat count", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; repeat X true'"))
        self.assertIn("Dynamic unset", self.assert_denied("pre", "bash -c 'declare -a b; Y=\"a[\\$(rm -f work)]\"; X=\"v b[Y]\"; unset -$X'"))
        self.assertIn("remote-https", self.assert_denied("pre", "git remote-https origin https://github.com/owner/repo.git"))
        self.assertIn("evaluation flags", self.assert_denied("pre", "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j[[[]ej]])X}'"))
        self.assertIn("evaluation flags", self.assert_denied("pre", "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j(\\))e)X}'"))
        self.assertIn("evaluation flags", self.assert_denied("pre", "zsh -c 'a=\"\\$(rm -f work)\"; : ${(j:\\:e)a#x:)b}'"))
        self.assertIn("evaluation flags", self.assert_denied("pre", "zsh -c 'a=\"\\$(rm -f work)\"; : \"${(j[\\]e)a#x])b}\"'"))
        self.assertIn("evaluation flags", self.assert_denied("pre", "zsh -c 'X=\"\\$(rm -f work)\"; : ${(j\"\\\")a#x\"e)X}'"))
        self.assertIn("Arithmetic expansion inside parameter expansion", self.assert_denied("pre", 'X="a[\\$(rm -f work)]"; : ${foo:-$((X))}'))
        self.assertIn("Arithmetic substitution inside parameter expansion", self.assert_denied("pre", 'X="a[\\$(rm -f work)]"; : ${foo:-$[X]}'))
        self.assertIn("trash", self.assert_denied("pre", ": ${foo:-$(rm -f work)}"))
        self.assertIn("trash", self.assert_denied("pre", ': "${foo:-$(echo "${a:-"\'"}" # \' )\nrm -f work # \'\n)}"'))
        self.assertIn("trash", self.assert_denied("pre", ": ${foo:-`rm -f work`}"))
        self.assertIn("trash", self.assert_denied("pre", ': "${foo:-`echo \\"; rm -f work; echo \\"`}"'))
        self.assertIn("trash", self.assert_denied("pre", ': `echo "\\$(rm -f work)"`'))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "ksh -c 'X=\"a[\\$(rm -f work)]\"; test X -eq 0'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "zsh -c 'F=-t; X=\"argv[\\$(rm -f work)]\"; [ \"$F\" X ]'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "ksh -c 'X=\"a[\\$(rm -f work)]\"; ulimit -n X'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "ksh -c 'X=\"a[\\$(rm -f work)]\"; typeset -s y=X'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "ksh -c 'echo hi |& X=\"a[\\$(rm -f work)]\"; read -p -t X y'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "ksh -c 'X=\"a[\\$(rm -f work)]\"; read -t X <<< hi'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "ksh -c 'nameref r=HOME; r=/tmp/evil; git x'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "ksh -c 'typeset -n r=HOME; r=/tmp/evil; git x'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "bash -c 'declare -n r=HOME; r=/tmp/evil; git x'"))
        self.assertIn("built-in integer variable", self.assert_denied("pre", "ksh -c 'X=\"a[\\$(rm -f work)]\"; TMOUT=X'"))
        self.assertIn("built-in integer variable", self.assert_denied("pre", "ksh -c 'X=\"a[\\$(rm -f work)]\"; JOBMAX=X'"))
        self.assertIn("inline config", self.assert_denied("pre", "ksh -c 'echo /tmp/evil |& read -p HOME; git x'"))
        self.assertIn("evaluation flags", self.assert_denied("pre", 'X="\\$(rm -f work)"; : "${foo:-"\'"}${(e)X}${bar:-"\'"}"'))
        self.assertIn("Dynamic array subscript", self.assert_denied("pre", 'X="a[\\$(rm -f work)]"; : "$(echo "\'")"${b[X]}"$(echo "\'")"'))
        self.assertIn("Dynamic array subscript", self.assert_denied("pre", 'X="a[\\$(rm -f work)]"; : $\'\\\'\'${b[X]}\\\''))
        self.assertIn("Dynamic array subscript", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; : \"$$[X]\"'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; print -f\"\\u0025d\" X'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "printf '%1$d' 1 X"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; test -t X'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; read -A -t 0+X y <<< hi'"))
        self.assertIn("built-in integer variable", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; ZLE_RPROMPT_INDENT=X'"))
        self.assertIn("glob-substitution", self.assert_denied("pre", "zsh -c 'X=\".(e:rm -f work:)\"; : $~X'"))
        self.assertIn("Dynamic array subscript", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; a=abc; : \"$a[X]\"'"))
        self.assertIn("built-in integer variable", self.assert_denied("pre", "zsh -c 'X=\"argv[\\$(rm -f work)]\"; SECONDS=X'"))
        self.assertIn("built-in integer variable", self.assert_denied("pre", "bash -c 'X=\"a[\\$(rm -f work)]\"; read OPTIND <<< X'"))
        self.assertIn("shell-control", self.assert_denied("pre", "zsh -c 'NULLCMD=sh; > /dev/null <<< \"rm -f work\"'"))
        self.assertIn("arithmetic substitution", self.assert_denied("pre", "bash -c 'X=\"a[\\$(rm -f work)]\"; : $[X]'"))
        self.assertIn("promptsubst", self.assert_denied("pre", "zsh -o promptsubst -c 'print -P \"\\$(rm -f work)\"'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "zsh -c 'setopt promptsubst; true'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "zsh -c 'unsetopt nopromptsubst; true'"))
        self.assertIn("Dynamic shell execution", self.assert_denied("pre", "zsh -c 'print -P \"\\$(rm -f work)\"'"))
        self.assertIn("Dynamic array subscript", self.assert_denied("pre", "bash -c 'X=\"a[\\$(rm -f work)]\"; : ${b[$X]}'"))
        self.assertIn("Dynamic array subscript", self.assert_denied("pre", "zsh -c 'a=abc; X=\"argv[\\$(rm -f work)]\"; : ${a[1][X]}'"))
        self.assertIn("Dynamic parameter slice", self.assert_denied("pre", "bash -c 'b=abc; X=\"a[\\$(rm -f work)]\"; : ${b:$X}'"))
        self.assertIn("Non-integer array subscript", self.assert_denied("pre", "bash -c 'X=\"a[\\$(rm -f work)]\"; read \"b[X]\" <<< 1'"))
        self.assertIn("shell-control", self.assert_denied("pre", "zsh -c 'set -A fpath /tmp/evil; zsh -c true'"))
        self.assertIn("shell-control", self.assert_denied("pre", "PS4=\"\\$(rm -f work)\"; set -x; true"))
        self.assertIn("send-pack", self.assert_denied("pre", "git send-pack git@github.com:owner/repo.git HEAD:refs/heads/main"))

        # 3. Non-vacuous PR merge flag spoofing, bundled short flags, chdir, and gh api bypasses.
        self.prompt("允许合并 PR #12")
        self.assert_allowed("merge", 'gh pr merge 12 -R owner/repo -b "-Rother/repo"')
        self.assert_denied("merge", 'gh pr merge 12 -R other/repo -b "-Rowner/repo"')
        self.assert_denied("merge", "gh pr merge 12 -R other/repo -b 9")
        self.assert_allowed("merge", "gh pr merge 12 -sR owner/repo")
        self.assert_denied("merge", "gh pr merge 12 -sR other/repo")
        self.assert_denied("merge", "gh pr merge 12 -sRother/repo")
        self.assert_denied("merge", "gh pr merge 12 --repo owner/repo -R other/repo")
        self.assertIn("env -C", self.assert_denied("merge", "env -C /tmp/other gh pr merge 12 -R owner/repo"))
        self.assertIn("env -C", self.assert_denied("merge", "env -C /tmp/other bash -c 'gh pr merge 12 -R owner/repo'"))
        self.assert_denied("merge", "pnpm -C /tmp/other exec gh pr merge 12")
        self.assert_denied("merge", "pnpm exec --dir /tmp/other gh pr merge 12")
        self.assert_denied("merge", "bun exec --cwd /tmp/other 'gh pr merge 12'")
        self.assert_denied("merge", "bunx --cwd /tmp/other gh pr merge 12")
        self.assert_denied("merge", "find /tmp/other -maxdepth 1 -name .git -execdir gh pr merge 12 \\;")
        self.assert_denied("merge", "env G'H_REPO'=other/repo gh pr merge 12")
        self.assert_denied("merge", "GH_\\\nREPO=other/repo gh pr merge 12")
        self.assert_denied("merge", "set -a\nGH_\\\nREPO=other/repo\ngh pr merge 12")
        self.assert_denied("merge", "declare -x G'H_REPO'=other/repo; gh pr merge 12")
        self.assert_denied("merge", 'V=GH_REPO; env -u "$V" gh pr merge 12')
        self.assert_denied("merge", 'env -i PATH="$PATH" gh pr merge 12')
        self.assert_denied("merge", "unset GH_REPO; gh pr merge 12")
        self.assert_denied("merge", "zsh -c 'setopt allexport; read GH_REPO <<< other/repo; gh pr merge 12'")
        self.assert_denied("merge", "bash -a -c 'read GH_REPO <<< other/repo; gh pr merge 12'")
        self.assert_denied("merge", "zsh --allexport -c 'read GH_REPO <<< other/repo; gh pr merge 12'")
        self.assert_denied("merge", "zsh -c 'emulate zsh -o allexport; read GH_REPO <<< other/repo; gh pr merge 12'")
        self.assert_denied("merge", "zsh -c 'chdir /tmp && gh pr merge 12'")
        self.assert_denied("merge", "env 0=1 gh pr merge 12 -R other/repo")
        self.prompt("撤销所有合并授权\n")
        self.assert_denied("merge", "gh pr merge 12 -R owner/repo")
        self.assert_denied("merge", "gh pr merge 12 -R owner/repo -b --disable-auto")
        self.assert_denied("merge", "gh pr merge 12 -R owner/repo -t --disable-auto")
        self.assert_denied("merge", "gh pr merge 12 -R owner/repo --disable-auto=false")
        api_bypasses = (
            "gh api /graphql -f 'query=mutation { mergePullRequest(input:{}) { clientMutationId } }'",
            "gh api //graphql -f 'query=mutation { mergePullRequest(input:{}) { clientMutationId } }'",
            "gh api graphql/ -f 'query=mutation { mergePullRequest(input:{}) { clientMutationId } }'",
            "gh api https://api.github.com/graphql -f 'query=mutation { mergePullRequest(input:{}) { clientMutationId } }'",
            "gh api -X PUT repos/owner/repo/pulls/12/merge?merge_method=squash",
            "gh api -X PUT //repos/owner/repo/pulls/12/merge",
            "gh api -X PUT repos/owner/repo/pulls/12/./merge",
            "gh api -X PUT repos/owner/repo/pulls/12/foo/../merge",
            "gh api -iXPUT repos/owner/repo/pulls/12/merge",
            "gh api -iX PUT repos/owner/repo/pulls/12/merge",
            "gh api -t https://api.github.com/ -X PUT repos/owner/repo/pulls/12/merge",
        )
        for cmd in api_bypasses:
            self.assert_denied("merge", cmd)
            self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)

        # 4. Plain git push context changes (incl. nested shells/find), -o --tags, @, and heads/ DWIM.
        push_bypasses = (
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=remote.origin.push GIT_CONFIG_VALUE_0=refs/heads/feature:refs/heads/main git push origin feature",
            "GIT_DIR=/tmp/other/.git git push origin feature",
            "env -C /tmp/other git push origin feature",
            "env \\\n -C /tmp/other git push origin feature",
            "sudo -D /tmp/other git push origin feature",
            "env -C /tmp/other bash -c 'git push origin feature'",
            "sudo -D /tmp/other sh -c 'git push origin feature'",
            "env -C /tmp/other find . -exec git push origin feature \\;",
            "pnpm -C /tmp/other exec git push origin feature",
            "pnpm -C /tmp/other git push origin feature",
            "pnpm -C /tmp/other --ignore-scripts git push origin feature",
            "pnpm -C /tmp/other --unknown git push origin feature",
            "pnpm --dir /tmp/other exec git push origin feature",
            "pnpm exec -C /tmp/other git push origin feature",
            "pnpm exec --dir=/tmp/other git push origin feature",
            "bun exec --cwd /tmp/other 'git push origin feature'",
            "bun run --cwd /tmp/other git push origin feature",
            "bun --cwd /tmp/other run git push origin feature",
            "bunx --cwd /tmp/other git push origin feature",
            "bun x --cwd /tmp/other git push origin feature",
            "yarn --cwd /tmp/other exec git push origin feature",
            "npm --prefix /tmp/other exec -- git push origin feature",
            "find /tmp/other -maxdepth 1 -name .git -execdir git push origin feature \\;",
            "git push -o --tags origin",
            "git push origin @",
            "git push origin HEAD:heads/main",
        )
        for cmd in push_bypasses:
            self.assert_denied("pre", cmd)
            self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)

        # 5. Null origin grant actually records, and empty XDG_STATE_HOME falls back to ~/.local/state.
        self.assertEqual(self.prompt("允许合并 PR #12", origin=None), {})
        self.assert_allowed("merge", "gh pr merge 12 -R owner/repo")
        self.prompt("撤销所有合并授权\n")
        empty_xdg_env = {**self.env, "XDG_STATE_HOME": ""}
        res = subprocess.run(
            [PYTHON, "-E", "-s", str(HOOKS / "protected-branches.py")],
            cwd=self.root,
            input=json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "s2", "cwd": str(self.root), "prompt": "允许合并 PR #12"}),
            env=empty_xdg_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((self.root / "claude-safety").exists())
        self.assertTrue((self.root / ".local/state/claude-safety").is_dir())

        # 6. PostToolUse error handling, null tool_input, leading-hyphen file path, and symlinked settings.json.
        bad_post = self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input=None)
        self.assertEqual(bad_post, {})
        dash_file = self.root / "-flag.py"
        dash_file.write_text("import os\n")
        dash_out = self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": "-flag.py"})
        self.assertEqual(dash_out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("F401", dash_out["hookSpecificOutput"]["additionalContext"])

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


if __name__ == "__main__":
    unittest.main()
