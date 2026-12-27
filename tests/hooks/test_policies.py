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

GH_FIXTURE = (
    '#!/usr/bin/python3 -I\nimport json,sys,os\na=sys.argv[1:]\n'
    'if os.environ.get("GH_FIXTURE_FAIL"): sys.exit(1)\n'
    'if os.environ.get("GH_FIXTURE_CWD") and os.getcwd()!=os.environ["GH_FIXTURE_CWD"]: sys.exit("wrong cwd")\n'
    'if a[:2]==["repo","view"]: print(json.dumps({"nameWithOwner":"owner/repo","url":"https://github.com/owner/repo"}))\n'
    'elif a[:1]==["api"] and "pulls/" in a[-1]:\n'
    ' e=a[-1].split("/"); n=int(e[-1]); r="/".join(e[1:3])\n'
    ' print(json.dumps({"number":n,"base":{"ref":{9:"feature/integration",8:"prod",7:"custom-protected"}.get(n,"trunk"),"repo":{"full_name":r,"default_branch":"trunk"}}}))\n'
    'elif a[:1]==["api"] and any("branches?protected=true" in x for x in a): print(json.dumps([[{"name":os.environ.get("GH_FIXTURE_PROTECTED","custom-protected"),"protected":True}]]))\n'
    'elif a[:1]==["api"] and a[-1].startswith("repos/"): print(json.dumps({"full_name":a[-1][6:],"default_branch":os.environ.get("GH_FIXTURE_DEFAULT","feature" if a[-1].endswith("other/repo") else "trunk")}))\n'
    'else: sys.exit("Unsupported: "+repr(a))\n'
)
GIT_FIXTURE = (
    '#!/usr/bin/python3 -I\nimport os,sys\na=sys.argv[1:]; sel=os.getcwd()==os.environ["GIT_FIXTURE_CWD"]\n'
    'if a==["remote","get-url","--push","--all","origin"]: print("https://github.com/"+("other/repo" if sel else "owner/repo")+".git")\n'
    'elif a==["config","--get-all","remote.origin.push"]:\n'
    ' m=os.environ.get("GIT_FIXTURE_MAPPING","") if sel else "refs/heads/topic:refs/heads/main"\n'
    ' print(m) if m else sys.exit(1)\n'
    'elif a==["symbolic-ref","--short","HEAD"]: print(os.environ.get("GIT_FIXTURE_HEAD","topic") if sel else "main")\n'
    'else: sys.exit("Unsupported: "+repr(a))\n'
)


class UserSafety(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="safety-hook-")
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        self.git("init", "-q", "-b", "main", str(self.root))
        self.git("remote", "add", "origin", "https://github.com/owner/repo.git")
        self.env = {**os.environ, "HOME": str(self.root), "CLAUDE_CONFIG_DIR": str(self.root / ".claude"), "XDG_STATE_HOME": str(self.root / "state"), "CLAUDE_HOOK_PYTHON": PYTHON}
        b = self.root / "bin"
        b.mkdir()
        (gh := b / "gh").write_text(GH_FIXTURE)
        gh.chmod(0o755)
        self.env["PATH"] = str(b) + os.pathsep + os.environ["PATH"]
        self.env.pop("TMUX", None)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True)

    def invoke(self, policy, command="true", mode="bypassPermissions", **vals):
        pl = {"hook_event_name": "PreToolUse", "session_id": "session-one", "cwd": str(self.root), "permission_mode": mode, "tool_name": "Bash", "tool_input": {"command": command}, **vals}
        for mod in {"pre": ("block-rm", "require-tmux", "protected-branches"), "merge": ("protected-branches",), "record": ("protected-branches",), "post": ("post-edit-check",)}[policy]:
            res = subprocess.run([PYTHON, "-E", "-s", str(HOOKS / f"{mod}.py")], input=json.dumps(pl), env=self.env, capture_output=True, text=True, check=False, timeout=15)
            self.assertEqual(res.returncode, 0, res.stderr)
            if out := json.loads(res.stdout):
                return out
        return {}

    def denied(self, r):
        return r.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

    def deny(self, pol, command="true", mode="bypassPermissions", **vals):
        r = self.invoke(pol, command, mode, **vals)
        self.assertTrue(self.denied(r), (command, r))
        return r["hookSpecificOutput"]["permissionDecisionReason"]

    def allow(self, pol, command="true", mode="bypassPermissions", **vals):
        r = self.invoke(pol, command, mode, **vals)
        self.assertFalse(self.denied(r), (command, r))
        return r

    def prompt(self, text, **vals):
        return self.invoke("record", hook_event_name="UserPromptSubmit", prompt=text, **vals)

    def portable(self, command=None, **fields):
        ev = {"event": "pre_tool", "tool": "bash", "input": {"command": command}, "cwd": str(self.root), **fields}
        return json.loads(subprocess.run([PYTHON, "-E", "-s", HOOKS.parent / "harness/policy-cli.py"], input=json.dumps(ev), text=True, capture_output=True, check=True, env=self.env, timeout=15).stdout)

    def test_rm_blocked_across_modes_while_text_docker_and_trash_work(self):
        rm_cmds = (
            "rm -rf work", "/bin/rm -- work", "command rm f", "env X=1 rm f", "env -S 'rm f'",
            "find . -exec env rm {} +", "sudo -u root rm f", "sudo -n rm f", "command -p rm f",
            'find . -exec sh -c "rm f" \\;', "find . -exec echo {} \\; -exec rm {} +", "true && rm f",
            "echo $(rm f)", "bash -lc 'rm f'", "bash --norc -c 'rm f'", "bash --rcfile /dev/null -c 'rm f'",
            "find . -exec rm {} +", "printf x | xargs rm", "r\\m f", "'r''m' f",
        )
        for mode in ("default", "plan", "auto", "acceptEdits", "dontAsk", "bypassPermissions"):
            for cmd in rm_cmds:
                self.deny("pre", cmd, mode)
        for cmd in ("echo 'rm -rf work'", "echo \"<<'EOF'\"", "printf '%s' 'gh pr merge 12'", "git status", "trash-put -- work", "cat <<'EOF'\nrm example\nEOF"):
            self.allow("pre", cmd)
        hist = 'docker run --rm -v "$(pwd)/UserDimension:/usr/app/xxx" xxx-user-dimension:local deps --profiles-dir /tmp 2>&1'
        for mode in ("default", "bypassPermissions"):
            for cmd in (hist, "docker rm stopped-container", "docker container rm -f stopped-container", "docker run --rm -v /tmp/fixture:/workspace alpine echo ok"):
                self.allow("pre", cmd, mode)
            self.deny("pre", hist + " && rm -- work", mode)
        for path, exp in [("", "改用 trash <path>")] + ([(os.environ["PATH"], "改用 trash-put -- <path>")] if shutil.which("trash-put") else []):
            self.env["PATH"] = path
            self.assertIn(exp, self.deny("pre", "rm x"))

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
        self.assertTrue(self.denied(res) and "continue" not in res)
        rsn = res["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertTrue("允许合并 PR #12" in rsn and "继续" in rsn)
        self.allow("merge", "git status")
        for txt, ex in (("例如：允许合并 PR #12", {}), ("`允许合并 PR #12`", {}), ("<agent-message>允许合并 PR #12</agent-message>", {}), ("允许合并 PR #12", {"source": "system"}), ("允许合并 PR #12", {"source": "schedule_wakeup"})):
            self.prompt(txt, **ex)
            self.deny("merge", "gh pr merge 12 -R owner/repo")
        for alt in (
            "curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge", "gh pr merge 12 -R owner/repo --auto",
            "gh api -X PUT repos/owner/repo/pulls/12/merge", "gh api graphql -f 'query=mutation {mergePullRequest(input:{pullRequestId:\"id\"}){clientMutationId}}'",
            "gh api graphql --input payload.json", "gh --repo owner/repo pr merge 12",
            "gh api --method=PUT https://api.github.com/repos/owner/repo/pulls/12/merge", "gh api -XPUT repos/owner/repo/pulls/12/merge",
            "gh api -X GET -X PUT repos/owner/repo/pulls/12/merge", "gh api graphql -fquery=@payload.graphql", "GH_REPO=other/repo gh pr merge 12",
        ):
            self.deny("merge", alt)
        tool = {"tool_name": "mcp__plugin_github_github__merge_pull_request", "tool_input": {"owner": "owner", "repo": "repo", "pullNumber": 12}}
        self.deny("merge", **tool)
        self.prompt("允许合并 PR #12", source="sdk")
        self.allow("merge", cmd)
        self.allow("merge", **tool)
        self.deny("merge", cmd, session_id="other-session")
        for other in ("gh pr merge 12 -R other/repo", "gh pr merge 12 -Rother/repo", "gh pr merge 12 -R owner/repo -R other/repo"):
            self.deny("merge", other)
        self.env["GH_FIXTURE_FAIL"] = "1"
        self.prompt("撤销合并 PR #12")
        self.deny("merge", "gh pr merge 12 -R owner/repo")
        self.allow("merge", "git status")
        self.env.pop("GH_FIXTURE_FAIL")
        self.deny("merge", cmd)
        for ok in ("gh pr merge 9 -R owner/repo", "gh api repos/owner/repo/pulls/12/merge", "gh api graphql -f 'query=query {viewer {login}}'", "gh pr merge 12 --disable-auto -R owner/repo"):
            self.allow("merge", ok)
        self.allow("merge", "gh pr merge 12 -R owner/repo", mode="default")

    def test_pushes_and_branch_protection(self):
        for cmd in ("git push origin main", "git push --repo=https://github.com/owner/repo.git main", "git push origin HEAD:refs/heads/master", "git push --tags origin main", "git push origin", "git push --all origin", 'branch=main; git push origin "$branch"', 'git push origin "$(printf main)"', 'git push origin "`printf main`"'):
            self.deny("pre", cmd)
        self.git("symbolic-ref", "HEAD", "refs/heads/feature")
        for cmd in ("git push --branches origin", "git push origin", "cd another-repo && git push origin feature"):
            self.deny("pre", cmd)
        for cmd in ("git push -u origin feature", "git push -f origin feature", "git push --force-with-lease origin feature", "git push origin HEAD:refs/heads/new-feature", "echo 'git push origin main'", "git status"):
            self.allow("pre", cmd)
        for b in ("trunk", "main", "master", "prod", "production", "release/2026", "stable/1", "custom-protected"):
            self.deny("pre", f"git push origin HEAD:refs/heads/{b}")
        for num in (7, 8):
            cmd = f"gh pr merge {num} -R owner/repo"
            self.deny("merge", cmd)
            self.prompt(f"允许合并 PR #{num}")
            self.allow("merge", cmd)
        for b in ("dev", "dev/work", "develop", "development", "staging"):
            self.allow("pre", f"git push origin HEAD:refs/heads/{b}")
        for k, v, b in (("GH_FIXTURE_DEFAULT", "staging", "staging"), ("GH_FIXTURE_PROTECTED", "develop", "develop")):
            self.env[k] = v
            self.deny("pre", f"git push origin HEAD:refs/heads/{b}")
            self.env.pop(k)
        self.git("config", "remote.origin.push", "refs/heads/feature:refs/heads/main")
        self.deny("pre", "git push origin feature")
        self.allow("pre", "git push origin feature:refs/heads/feature")
        self.git("config", "--unset-all", "remote.origin.push")
        for forge, b, rsn in (("gh", "topic", None), ("gh", "trunk", "受保护分支 trunk"), ("gh", "custom-protected", "受保护分支 custom-protected"), ("other", "topic", "Cannot resolve the push destination")):
            self.git("remote", "set-url", "origin", f"entire://region.entire.io/{forge}/owner/repo")
            self.assertEqual(self.invoke("pre", f"git push origin {b}"), {}) if rsn is None else self.assertIn(rsn, self.deny("pre", f"git push origin {b}"))
        for url in ("https://github.com/owner/repo.git", "https://github.com/other/repo.git"):
            self.git("remote", "set-url", "--add", "--push", "origin", url)
        self.deny("pre", "git push origin feature")

    def test_push_directory_options(self):
        co = self.root / "worktree with spaces"
        co.mkdir()
        self.env["GIT_FIXTURE_CWD"] = self.env["GH_FIXTURE_CWD"] = str(co)
        (g := self.root / "bin/git").write_text(GIT_FIXTURE)
        g.chmod(0o755)
        (co / "child").mkdir()
        (co / "push").symlink_to(co, target_is_directory=True)
        (self.root / "link").symlink_to(co / "child", target_is_directory=True)
        qa, qn = shlex.quote(str(co)), shlex.quote(co.name)
        for pfx in (f"git -C {qa}", f"git -C{qa}", f"git -C {qn}", f"git -C '' -C {qn} -C ''", f"git -C {qn} -C child -C ..", f"git -C {qn} -C push", f"git -C {qn} -C{qa}", "git -C link/.."):
            self.assertEqual(self.invoke("pre", pfx + " push origin HEAD"), {}, pfx)
        self.assertEqual(self.invoke("pre", "git -C '' push origin HEAD", cwd=str(co)), {})
        pfx = f"git -C {qa} push"
        for tgt in ("feature", "main", "prod", "custom-protected"):
            for args in (f"origin HEAD:refs/heads/{tgt}", f"--force origin HEAD:refs/heads/{tgt}", f"origin +HEAD:refs/heads/{tgt}", f"--delete origin {tgt}", f"origin :refs/heads/{tgt}"):
                self.assertIn(f"受保护分支 {tgt}", self.deny("pre", f"{pfx} {args}"))
        for args in ("-u origin topic", "--force origin topic", "--force-with-lease origin topic", "--delete origin topic", "origin :refs/heads/topic"):
            self.assertEqual(self.invoke("pre", f"{pfx} {args}"), {}, args)
        self.env["GIT_FIXTURE_HEAD"] = "prod"
        self.deny("pre", pfx + " origin HEAD")
        self.env["GIT_FIXTURE_MAPPING"] = "refs/heads/topic:refs/heads/main"
        self.assertIn("configured push mappings", self.deny("pre", pfx + " origin topic"))
        self.assertEqual(self.invoke("pre", pfx + " origin HEAD:refs/heads/topic"), {})
        (self.root / "file").write_text("not a directory")
        for bad in ("git -C", "git -C missing -C ..", "git -C file", "git -C '$WORKTREE'", "git -C '~'", "git -C 'worktree*'", "git -C 'worktree{a,b}'", "git --unknown -C .", "git -c key=value -C .", "git -C . --git-dir .git", "git -C . --work-tree ."):
            self.deny("pre", bad + " push origin topic")
        cmd = f"{pfx} origin topic"
        for txt in ("cd elsewhere && " + cmd, "pushd elsewhere; " + cmd, "export NAME=value; " + cmd, "true && " + cmd, "env -C elsewhere " + cmd, "NAME=value " + cmd, cmd + " > output", cmd.replace(qa, '"$WORKTREE"')):
            self.deny("pre", txt)

    def test_dev_servers_and_post_edit_diagnostics(self):
        self.env.pop("TMUX", None)
        for cmd in ("npm run dev", "pnpm dev", "next dev", "uvicorn app:app", "fastapi run app.py", "npx serve .", "bunx serve ."):
            self.deny("pre", cmd)
        for cmd in ("echo 'npm run dev'", "npm test", "vite build", "uvicorn --help", "tmux new-session -d -s dev 'npm run dev'"):
            self.allow("pre", cmd)
        self.env["TMUX"] = "/tmp/tmux-fixture,1,0"
        self.allow("pre", "npm run dev")
        (f := self.root / "edited file.py").write_text("import os\n")
        ctx = self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": str(f)})["hookSpecificOutput"]["additionalContext"]
        for needle in ("exit 1", "F401", "edited file.py"):
            self.assertIn(needle, ctx)
        f.write_text("print('valid')\n")
        self.assertEqual(self.invoke("post", hook_event_name="PostToolUse", tool_name="Write", tool_input={"file_path": str(f)}), {})
        self.assertEqual(self.invoke("post", hook_event_name="PostToolUse", tool_name="Edit", tool_input={"file_path": str(self.root / "file.txt")}), {})

    def test_claude_registration_migration_toggle_and_uninstall(self):
        (cfg := self.root / ".claude").mkdir()
        path = cfg / "settings.json"
        mixed, unrel = {"type": "command", "command": "printf unrelated"}, {"type": "command", "command": PYTHON, "args": ["-I", "/home/nonroot/.claude/hooks/safety-hook.py"]}
        ex = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}], "PreToolUse": [{"matcher": "Bash", "hooks": [mixed, {"type": "command", "command": PYTHON, "args": ["-E", "-s", str(HOOKS / "block-rm.py")]}, {"type": "command", "command": "sh", "args": [str(HOOKS / "post-edit-check.sh")]}, unrel]}]}, "enabledPlugins": {"custom@market": False}}
        path.write_text(json.dumps(ex))
        cmd = [PYTHON, "-E", "-s", str(CONFIGURE)]
        for _ in range(2):
            subprocess.run([*cmd, "--disable", "require-tmux", "post-edit-check"], env=self.env, check=True)
        dis = path.read_bytes()
        subprocess.run(cmd, env=self.env, check=True)
        self.assertEqual(path.read_bytes(), dis)
        data = json.loads(path.read_text())
        self.assertEqual((data["hooks"]["Stop"], data["enabledPlugins"]), (ex["hooks"]["Stop"], ex["enabledPlugins"]))
        self.assertTrue(mixed in data["hooks"]["PreToolUse"][0]["hooks"] and unrel in data["hooks"]["PreToolUse"][0]["hooks"])
        all_h = [h for gs in data["hooks"].values() for g in gs for h in g["hooks"]]
        self.assertFalse(any(str(HOOKS / "post-edit-check.sh") in h.get("args", []) for h in all_h))
        mng = [h for h in all_h if h.get("args", [""])[-1].startswith(str(HOOKS) + "/")]
        self.assertTrue(all(h["onFailure"] == "block" for h in mng))
        self.assertEqual({Path(h["args"][-1]).name for h in mng}, {"block-rm.py", "protected-branches.py"})
        subprocess.run([*cmd, "--enable", "require-tmux"], env=self.env, check=True)
        self.assertEqual({Path(g["hooks"][0]["args"][-1]).name for g in json.loads(path.read_text())["hooks"]["PreToolUse"][1:]}, {"block-rm.py", "require-tmux.py", "protected-branches.py"})
        subprocess.run([*cmd, "--uninstall"], env=self.env, check=True)
        cleaned = json.loads(path.read_text())
        self.assertNotIn("env", cleaned)
        self.assertEqual(cleaned["hooks"]["PreToolUse"], [{"matcher": "Bash", "hooks": [mixed, unrel]}])
        subprocess.run([*cmd, "--uninstall"], env={**self.env, "CLAUDE_CONFIG_DIR": str(self.root / "missing-config")}, check=True)
        self.assertFalse((self.root / "missing-config/settings.json").exists())
        co = self.root / "copied hooks;literal"
        shutil.copytree(HOOKS, co / "hooks")
        shutil.copytree(CONFIGURE.parents[1], co / "harness")
        cenv = {**self.env, "CLAUDE_CONFIG_DIR": str(self.root / "copy-config")}
        subprocess.run([PYTHON, "-E", "-s", str(co / "harness/claude/configure-claude.py")], env=cenv, check=True)
        hook = next(h for g in json.loads((self.root / "copy-config/settings.json").read_text())["hooks"]["PreToolUse"] for h in g["hooks"] if str(co / "hooks/block-rm.py") in h.get("args", []))
        res = subprocess.run([hook["command"], *hook["args"]], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm file"}}), env=cenv, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(self.denied(json.loads(res.stdout)))

    def test_context_mode_mcp_tools(self):
        pfx = "mcp__plugin_context-mode_context-mode__"
        ce, cef, cb, cbe = (pfx + n for n in ("ctx_execute", "ctx_execute_file", "ctx_batch", "ctx_batch_execute"))
        for tool in (ce, cef):
            for lang in ("shell", "bash"):
                for pol, code in (("pre", "rm -rf work"), ("pre", "git push origin main"), ("merge", "gh pr merge 12 -R owner/repo --squash"), ("pre", "vite dev")):
                    self.deny(pol, tool_name=tool, tool_input={"language": lang, "code": code})
                self.allow("pre", tool_name=tool, tool_input={"language": lang, "code": "git status"})
        self.prompt("允许合并 PR #12")
        self.deny("merge", command="true\ncd /tmp\ngh pr merge 12")
        self.deny("merge", tool_name=ce, tool_input={"language": "shell", "code": "true\ncd /tmp\ngh pr merge 12"})
        self.allow("pre", tool_name=ce, tool_input={"language": "python", "code": "print(1 + 1)"})
        self.deny("pre", tool_name=ce, tool_input={"language": "powershell", "code": "Remove-Item x"})
        self.deny("pre", tool_name=pfx + "ctx_unknown", tool_input={"code": "git status"})
        for tool, cmds in ((cb, ["git status", "rm -rf work"]), (cbe, [{"label": "s", "command": "git status"}, {"label": "d", "command": "rm -rf work"}]), (cb, ["git status", "git push origin main"])):
            self.deny("pre", tool_name=tool, tool_input={"commands": cmds, "queries": ["q"]})
        self.allow("pre", tool_name=cb, tool_input={"commands": ["git status", "git log -n 1"], "queries": ["log"]})
        cfg = self.root / "matcher-config"
        subprocess.run([PYTHON, "-E", "-s", str(CONFIGURE)], env={**self.env, "CLAUDE_CONFIG_DIR": str(cfg)}, check=True)
        for g in json.loads((cfg / "settings.json").read_text())["hooks"]["PreToolUse"]:
            for c in ("Bash", ce, cef, cb, cbe):
                self.assertIsNotNone(re.search(g["matcher"], c), (g["matcher"], c))

    def test_portable_cli_and_cross_harness_invariants(self):
        self.prompt("允许合并 PR #12")
        for cmd in ("gh pr merge 12 -R owner/repo", "gh api -X PUT repos/owner/repo/pulls/12/merge", "gh api graphql -f 'query=mutation {mergePullRequest(input:{})}'", "curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge"):
            res = self.portable(cmd, session_id="session-one", permission_mode="default")
            self.assertTrue(res["decision"] == "deny" and res["reason"])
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
            self.assertEqual((self.invoke("pre", cmd), self.portable(cmd)), ({}, {"decision": "allow"}), cmd)
        for cmd in (
            "git commit -m \"$(cat <<'EOF'\nmsg\nEOF\n)\" && rm x", "echo \"$(cat <<'EOF'\nmsg\nEOF\nrm x\n)\"",
            "echo \"$(cat <<'EOF'\na\nEOF\nrm x\ncat <<'EOF'\nb\nEOF\n)\"",
            "git commit -m \"$(cat <<'EOF'\na\nEOF)\" && rm x && echo \"$(cat <<'EOF'\nb\nEOF\n)\"",
            "command -v rm && rm x", "git subtree push --prefix=dist origin main",
            "case x in x) echo ok;; esac", "echo $((1 + 2))", "[[ -f x ]] && echo y", "echo 'unfinished", "cat <<EOF",
        ):
            self.deny("pre", cmd)
            self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)
        for g in ("rm x", "git push origin main", "gh pr merge 12"):
            for cmd in (f"nice {g}", f"nice -n 5 {g}", f"time {g}", f"time -p {g}", f"ls && time {g}", f"/usr/bin/time -o log {g}", f"setsid {g}", f"timeout 5 {g}", f"busybox sh -c '{g}'", f"toybox sh -c '{g}'"):
                self.deny("pre", cmd)
                self.assertEqual(self.portable(cmd)["decision"], "deny", cmd)
        for opt in ("--repo o/r", "-R o/r", "--repo=o/r"):
            cmd = f"gh pr {opt} merge 12"
            self.assertIn("请用户自行合并", self.portable(cmd)["reason"])
            self.assertIn("允许合并 PR #12", self.deny("merge", cmd))
        ep = "repos/owner/repo/pulls/12/merge"
        for m in ("-X GET -X PUT", "-X PUT -X GET", "-X PUT --method GET", "--method GET -X PUT", "--method=GET -XPUT", "-X PUT -X PUT"):
            self.deny("merge", f"gh api {m} {ep}")
            self.assertEqual(self.portable(f"gh api {m} {ep}")["decision"], "deny", m)
        self.assertEqual((self.invoke("merge", f"gh api -X GET {ep}"), self.portable(f"gh api -X GET {ep}")), ({}, {"decision": "allow"}))
        for w in ("EOF", "'EOF'"):
            hd = f"cat <<{w}\nit's rm x\nEOF"
            self.assertEqual(self.invoke("pre", hd), {})
            self.deny("pre", hd + "\nrm x")


if __name__ == "__main__":
    unittest.main()
