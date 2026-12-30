"""Exercise each installed command with JSON, keeping the real profiles untouched."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

INSTALL = Path(__file__).resolve().parents[2] / "harness/install.py"


class Installation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="hook config 'test';")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "example.py").write_text("import os\n")

    def install(self, host, *paths):
        cmd = [sys.executable, "-B", INSTALL, host, "--config-dir", self.root]
        subprocess.run(cmd, check=True, capture_output=True)
        installed = [p.read_bytes() for p in paths]
        subprocess.run(cmd, check=True, capture_output=True)
        self.assertEqual(installed, [p.read_bytes() for p in paths])
        return [*cmd, "--uninstall"]

    def uninstall(self, cmd):
        for _ in range(2):
            subprocess.run(cmd, check=True, capture_output=True)
        self.assertFalse((self.root / "safety-hooks-venv").exists())

    def call(self, cmd, payload, code=0):
        res = subprocess.run(cmd, cwd=self.root, input=json.dumps(payload), capture_output=True, text=True, timeout=35, check=False)
        self.assertEqual(res.returncode, code, res.stderr)
        return res.stderr if code else json.loads(res.stdout)

    def test_claude(self):
        path = self.root / "settings.json"
        original = {"env": {"KEEP": "yes"}, "hooks": {"Stop": [{"hooks": [{"command": "true"}]}]}}
        path.write_text(json.dumps(original))
        remove = self.install("claude", path)
        groups = json.loads(path.read_text())["hooks"]["PreToolUse"]
        self.assertEqual(len(groups), 3)
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "rm x"}, "cwd": str(self.root)}
        (denial,) = [r["hookSpecificOutput"] for g in groups if (r := self.call([g["hooks"][0]["command"], *g["hooks"][0]["args"]], payload))]
        self.assertEqual(denial["permissionDecision"], "deny")
        self.assertIn("trash", denial["permissionDecisionReason"])
        self.uninstall(remove)
        self.assertEqual(json.loads(path.read_text()), original)

    def test_alma(self):
        path = self.root / "hooks.json"
        original = {"hooks": {
            "tool.willExecute": [{"matcher": "Read", "hooks": [{"command": "true"}]}],
            "chat.message.willSend": [{"matcher": "^note", "hooks": [{"command": "true"}]}, {"matcher": "^draft", "hooks": []}],
        }}
        path.write_text(json.dumps(original))
        remove = self.install("alma", path)
        groups = json.loads(path.read_text())["hooks"]

        event = "chat.message.willSend"
        self.assertEqual(groups[event][:-1], original["hooks"][event])
        chat = groups[event][-1]
        grant = "允许 push main 分支"
        for text in (
            grant, grant + " 到 fork", grant + " 到 owner/repo", "撤销 push main 分支", "撤销所有推送授权",
            "允许推送 master 分支", "推送 release 分支", "撤销推送 master 分支", "push release 分支",
        ):
            self.assertRegex(text, chat["matcher"])
        for text in ("允许合并 PR #12", "例如：" + grant, "允许 pushy", "请帮我 push main 分支", "撤销所有合并授权"):
            self.assertNotRegex(text, chat["matcher"])
        message = {"threadId": "", "content": grant, "parts": [{"type": "text", "text": grant}], "model": "m", "providerId": "p"}
        self.assertEqual(self.call(["sh", "-c", chat["hooks"][0]["command"]], {"hook": event, "input": message, "matcher": grant}), {})

        def send(event, tool, args):
            (group,) = [g for g in groups[event] if re.search(g["matcher"], tool)]
            return self.call(["sh", "-c", group["hooks"][0]["command"]], {"hook": event, "input": {"tool": tool, "args": args, "context": {}, "result": {"changed": True}}, "matcher": tool})

        self.assertEqual(send("tool.willExecute", "Bash", {"command": "npm install"}), {"decision": "allow"})
        denial = send("tool.willExecute", "Bash", {"command": "time rm x"})
        self.assertEqual(denial["decision"], "block")
        self.assertIn("trash", denial["reason"])
        self.assertNotIn("updatedInput", denial)
        self.assertEqual(send("tool.willExecute", "github__merge_pull_request", {})["decision"], "block")
        post = send("tool.didExecute", "Edit", {"file_path": "example.py"})["updatedInput"]["result"]
        self.assertTrue(post["changed"])
        self.assertIn("F401", post["postEditDiagnostic"])
        self.uninstall(remove)
        self.assertEqual(json.loads(path.read_text()), original)

    def test_alma_adds_cleanup_guidance_once_without_replacing_the_prompt(self):
        event = "chat.system.transform"
        path = self.root / "hooks.json"
        other = {"matcher": "^$", "hooks": [{"command": "true"}]}
        original = {"hooks": {event: [other]}}
        path.write_text(json.dumps(original))
        remove = self.install("alma", path)
        prior, group = json.loads(path.read_text())["hooks"][event]
        self.assertEqual(prior, other)
        self.assertRegex("", group["matcher"])
        (hook,) = group["hooks"]
        self.assertTrue(hook["enabled"])

        def transform(prompt):
            data = {"threadId": "one", "model": "m", "providerId": "p", "systemPrompt": prompt}
            payload = {"hook": event, "input": data, "matcher": ""}
            result = subprocess.run(
                ["sh", "-c", hook["command"]], cwd=self.root, env={"HOME": str(self.root), "ALMA_PORT": "0"},
                input=json.dumps(payload, ensure_ascii=False).encode(), capture_output=True, check=True, timeout=5,
            )
            self.assertEqual(result.stderr, b"")
            self.assertTrue(result.stdout.isascii())
            self.assertLessEqual(len(result.stdout), 1024 * 1024)
            self.assertEqual(len(result.stdout.splitlines()), 1)
            return json.loads(result.stdout)

        for prompt in ("  Prior hook: ask before using trash-put -- here.\r\n", "中文🧹" * 40_000):
            result = transform(prompt)
            updated = result["updatedInput"]["systemPrompt"]
            self.assertEqual(result, {"updatedInput": {"systemPrompt": updated}})
            self.assertTrue(updated.startswith(prompt))
            guidance = updated[len(prompt):]
            self.assertEqual(guidance.count("trash-put --"), 1)
            for term in ("trash ", "authorized", "original targets", "rm", "-rf", "verify", "conditions", "other parts", "other cancellations"):
                self.assertIn(term, guidance)
            self.assertEqual(transform(updated + "\nLater hook"), {})
        for skipped in (None, [], "", " \t", "文" * 175_000):
            self.assertEqual(transform(skipped), {})
        self.uninstall(remove)
        self.assertEqual(json.loads(path.read_text()), original)

    def test_dsh(self):
        path, magpie = self.root / "safety-hooks.json", self.root / "magpie-hooks.json"
        magpie.write_text("{}")
        profiles = [self.root / "profiles" / name / "cordis.patch.yml" for name in ("desktop", "headless")]
        original = "- insert: # magpie\n    - id: magpie-hooks\n      config: {}\n"
        for p in profiles:
            p.parent.mkdir(parents=True)
            p.write_text(original)
        remove = self.install("dsh", path, *profiles)
        for p in profiles:
            old, new = yaml.safe_load(p.read_text())
            self.assertEqual(old, yaml.safe_load(original)[0])
            (plugin,) = new["insert"]
            self.assertEqual(plugin["name"], "@deepseek-ai/dsh-hooks-claude-code")
            self.assertEqual(Path(plugin["config"]["configPath"]), path.resolve())
        groups = json.loads(path.read_text())
        tools = {key: group for key, group in groups.items() if key != "UserPromptSubmit"}
        path.write_text(json.dumps(tools, indent=2) + "\n")
        self.install("dsh", path, *profiles)
        self.assertEqual(json.loads(path.read_text()), groups)
        self.assertIn("UserPromptSubmit", groups)
        custom = json.dumps({**tools, "Stop": []}, indent=2) + "\n"
        path.write_text(custom)
        with self.assertRaises(subprocess.CalledProcessError):
            self.install("dsh", path, *profiles)
        self.assertEqual(path.read_text(), custom)
        path.write_text(json.dumps(groups, indent=2) + "\n")

        def send(event, tool, args, code=0):
            (group,) = [g for g in groups[event] if re.search(g["matcher"], tool)]
            return self.call(["sh", "-c", group["hooks"][0]["command"]], {"hook_event_name": event, "tool_name": tool, "tool_input": args, "cwd": str(self.root)}, code)

        self.assertEqual(send("PreToolUse", "bash", {"command": "make test", "workdir": None}), {})
        self.assertIn("trash", send("PreToolUse", "bash", {"command": "nice rm x"}, 2))
        self.assertIn("请用户自行合并", send("PreToolUse", "mcp__github__merge_pull_request", {}, 2))
        for tool, args in [("write", {"file_path": "example.py"}), ("edit", {"file_path": "example.py"}), ("apply_patch", {"input": "*** Begin Patch\n*** Update File: example.py\n*** End Patch"})]:
            out = send("PostToolUse", tool, args)["hookSpecificOutput"]
            self.assertEqual(out["hookEventName"], "PostToolUse")
            self.assertIn("F401", out["additionalContext"])
        post_matcher = groups["PostToolUse"][0]["matcher"]
        for unrelated in ("mcp__fs__write_file", "notebook_edit", "apply_patch_preview"):
            self.assertIsNone(re.search(post_matcher, unrelated), unrelated)
        self.uninstall(remove)
        for p in profiles:
            self.assertEqual(p.read_text(), original)
        self.assertEqual(magpie.read_text(), "{}")
        self.assertFalse(path.exists())

    def test_dsh_keeps_profiles_loadable(self):
        profile = self.root / "profiles/desktop/cordis.patch.yml"
        profile.parent.mkdir(parents=True)
        linked = self.root / "dotfiles.yml"
        profile.symlink_to(linked)
        for original in ["# Your patch layer\n[]\n", "[]\n", "- id: a\n  disabled: true\n"]:
            with self.subTest(original=original):
                linked.write_text(original)
                linked.chmod(0o644)
                remove = self.install("dsh", profile)
                self.assertEqual(yaml.safe_load(profile.read_text())[-1]["insert"][0]["id"], "safety-hooks")
                self.uninstall(remove)
                self.assertEqual(profile.read_text(), original)
                self.assertTrue(profile.is_symlink())
                self.assertEqual(linked.stat().st_mode & 0o777, 0o644)
        for original in ["[{id: a}]\n", "[] # none yet\n", "  - id: a\n"]:
            with self.subTest(original=original):
                linked.write_text(original)
                with self.assertRaises(subprocess.CalledProcessError):
                    self.install("dsh", profile)
                self.assertEqual(profile.read_text(), original)
                self.assertFalse((self.root / "safety-hooks.json").exists())

    def test_pi(self):
        import os

        from test_policies import GH_FIXTURE

        ext = self.root / "extensions/pi-safety.ts"
        ext.parent.mkdir()
        existing = ext.with_name("keep.ts")
        existing.write_text("export default function keep() {}")
        remove = self.install("pi", ext)
        script = (
            "import { readFileSync } from 'node:fs'; import { pathToFileURL } from 'node:url';"
            "const { hooks } = await import(pathToFileURL(process.argv[1]));"
            "const { phase, event, session } = JSON.parse(readFileSync(0, 'utf8'));"
            "console.log(JSON.stringify((await hooks[phase](event, process.cwd(), session)) ?? null));"
        )
        cmd = ["node", "--experimental-strip-types", "--input-type=module", "-e", script, ext]
        event = {"toolName": "bash", "input": {"command": "npm run build"}}
        self.assertIsNone(self.call(cmd, {"phase": "before", "event": event}))
        event["input"]["command"] = "setsid rm x"
        denied = self.call(cmd, {"phase": "before", "event": event})
        self.assertTrue(denied["block"])
        self.assertIn("trash", denied["reason"])
        event = {"toolName": "write", "input": {"path": "example.py"}, "content": [], "structuredContent": {"ok": True}, "usage": {"input": 1}, "isError": False, "details": {}}
        res = self.call(cmd, {"phase": "after", "event": event})
        self.assertIn("F401", res["content"].pop()["text"])
        self.assertEqual(res, event)

        gh = self.root / "gh"
        gh.write_text(GH_FIXTURE)
        gh.chmod(0o755)
        isolated = [
            "env", "-i", f"HOME={self.root}", f"XDG_STATE_HOME={self.root / 'state'}",
            f"PATH={self.root}{os.pathsep}{os.environ['PATH']}", f"GH_FIXTURE_CWD={self.root}",
            f"GIT_CONFIG_GLOBAL={os.devnull}", "GIT_CONFIG_NOSYSTEM=1",
        ]
        subprocess.run([*isolated, "git", "init", "-q", "-b", "main"], cwd=self.root, check=True)
        subprocess.run([*isolated, "git", "remote", "add", "origin", "https://github.com/owner/repo.git"], cwd=self.root, check=True)

        def message(text, **fields):
            event = {"type": "input", "text": text, **fields}
            self.assertIsNone(self.call([*isolated, *cmd], {"phase": "input", "event": event, "session": "one"}))

        def before(session, command, **args):
            event = {"toolName": "bash", "input": {"command": command, **args}}
            return self.call([*isolated, *cmd], {"phase": "before", "event": event, "session": session})

        grant = "推送 release 分支"
        for fields in (
            {}, {"source": "rpc"}, {"source": "extension"},
            {"source": "interactive", "images": [{"type": "image", "mimeType": "image/png", "data": "AA=="}]},
            {"source": "interactive", "attachments": ["note"]},
        ):
            with self.subTest(fields=fields):
                message(grant, **fields)
                self.assertTrue(before("one", "git push origin release")["block"])
        message(grant + "\n还有其他任务", source="interactive")
        message("允许合并 PR #12", source="interactive")
        cli = [*isolated, self.root / "safety-hooks-venv/bin/python", "-E", "-s", INSTALL.with_name("policy-cli.py")]
        for text, branch in ((grant, "release"), ("允许推送 master 分支", "master")):
            with self.subTest(text=text):
                push = f"git push origin {branch}"
                self.assertTrue(before("one", push)["block"])
                message(text, source="interactive", images=[])
                self.assertIsNone(before("one", push))
                check = {"event": "pre_tool", "cwd": str(self.root), "tool": "bash", "session_id": "one", "input": {"command": push}}
                self.assertEqual(self.call([*cli, "--host", "pi"], check)["decision"], "allow")
                self.assertEqual(self.call(cli, check)["decision"], "deny")
                self.assertTrue(before("two", push)["block"])
                self.assertTrue(before("two", push, session_id="one", prompt=text)["block"])
                self.assertTrue(before("one", "git push origin main")["block"])
                self.assertTrue(before("one", "gh pr merge 12 -R owner/repo")["block"])
                message(f"撤销推送 {branch} 分支", source="interactive")
                self.assertTrue(before("one", push)["block"])
        self.uninstall(remove)
        self.assertFalse(ext.exists())
        self.assertEqual(existing.read_text(), "export default function keep() {}")
