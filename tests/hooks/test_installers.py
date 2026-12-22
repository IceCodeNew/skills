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
        self.root = Path(temp.name)
        (self.root / "example.py").write_text("import os\n")

    def install(self, host, *paths):
        cmd = [sys.executable, "-B", INSTALL, host, "--config-dir", self.root]
        subprocess.run(cmd, check=True, capture_output=True)
        installed = [path.read_bytes() for path in paths]
        subprocess.run(cmd, check=True, capture_output=True)
        self.assertEqual(installed, [path.read_bytes() for path in paths])
        return [*cmd, "--uninstall"]

    def uninstall(self, cmd):
        for _ in range(2):
            subprocess.run(cmd, check=True, capture_output=True)
        self.assertFalse((self.root / "safety-hooks-venv").exists())

    def call(self, cmd, payload, code=0):
        result = subprocess.run(
            cmd,
            cwd=self.root,
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=35,
            check=False,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stderr if code else json.loads(result.stdout)

    def test_claude(self):
        path = self.root / "settings.json"
        original = {
            "env": {"KEEP": "yes"},
            "hooks": {"Stop": [{"hooks": [{"command": "true"}]}]},
        }
        path.write_text(json.dumps(original))
        remove = self.install("claude", path)
        groups = json.loads(path.read_text())["hooks"]["PreToolUse"]
        self.assertEqual(len(groups), 3)
        results = []
        for group in groups:
            hook = group["hooks"][0]
            results.append(
                self.call(
                    [hook["command"], *hook["args"]],
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "Bash",
                        "tool_input": {"command": "rm x"},
                        "cwd": str(self.root),
                    },
                )
            )
        (denial,) = [r["hookSpecificOutput"] for r in results if r]
        self.assertEqual(denial["permissionDecision"], "deny")
        self.assertIn("trash", denial["permissionDecisionReason"])
        self.uninstall(remove)
        self.assertEqual(json.loads(path.read_text()), original)

    def test_alma(self):
        path = self.root / "hooks.json"
        original = {
            "hooks": {
                "tool.willExecute": [
                    {"matcher": "Read", "hooks": [{"command": "true"}]}
                ]
            }
        }
        path.write_text(json.dumps(original))
        remove = self.install("alma", path)
        groups = json.loads(path.read_text())["hooks"]

        def send(event, tool, args):
            (group,) = [g for g in groups[event] if re.search(g["matcher"], tool)]
            cmd = ["sh", "-c", group["hooks"][0]["command"]]
            call = {
                "tool": tool,
                "args": args,
                "context": {},
                "result": {"changed": True},
            }
            return self.call(cmd, {"hook": event, "input": call, "matcher": tool})

        pre = "tool.willExecute"
        self.assertEqual(
            send(pre, "Bash", {"command": "npm install"}), {"decision": "allow"}
        )
        denial = send(pre, "Bash", {"command": "time rm x"})
        self.assertEqual(denial["decision"], "block")
        self.assertIn("trash", denial["reason"])
        self.assertNotIn("updatedInput", denial)
        self.assertEqual(
            send(pre, "github__merge_pull_request", {})["decision"], "block"
        )
        post = send("tool.didExecute", "Edit", {"file_path": "example.py"})[
            "updatedInput"
        ]["result"]
        self.assertTrue(post["changed"])
        self.assertIn("F401", post["postEditDiagnostic"])
        self.uninstall(remove)
        self.assertEqual(json.loads(path.read_text()), original)

    def test_dsh(self):
        path = self.root / "safety-hooks.json"
        magpie = self.root / "magpie-hooks.json"
        magpie.write_text("{}")
        profiles = [
            self.root / "profiles" / name / "cordis.patch.yml"
            for name in ("desktop", "headless")
        ]
        original = "- insert: # magpie\n    - id: magpie-hooks\n      config: {}\n"
        for profile in profiles:
            profile.parent.mkdir(parents=True)
            profile.write_text(original)
        remove = self.install("dsh", path, *profiles)
        for profile in profiles:
            old, new = yaml.safe_load(profile.read_text())
            self.assertEqual(old, yaml.safe_load(original)[0])
            (plugin,) = new["insert"]
            self.assertEqual(plugin["name"], "@deepseek-ai/dsh-hooks-claude-code")
            self.assertEqual(Path(plugin["config"]["configPath"]), path.resolve())
        groups = json.loads(path.read_text())

        def send(event, tool, args, code=0):
            (group,) = [g for g in groups[event] if re.search(g["matcher"], tool)]
            cmd = ["sh", "-c", group["hooks"][0]["command"]]
            return self.call(
                cmd,
                {
                    "hook_event_name": event,
                    "tool_name": tool,
                    "tool_input": args,
                    "cwd": str(self.root),
                },
                code,
            )

        self.assertEqual(send("PreToolUse", "bash", {"command": "make test"}), {})
        self.assertIn("trash", send("PreToolUse", "bash", {"command": "nice rm x"}, 2))
        self.assertIn(
            "请用户自行合并",
            send("PreToolUse", "mcp__github__merge_pull_request", {}, 2),
        )
        for tool, args in [
            ("write", {"file_path": "example.py"}),
            ("edit", {"file_path": "example.py"}),
            (
                "apply_patch",
                {
                    "input": "*** Begin Patch\n*** Update File: example.py\n*** End Patch"
                },
            ),
        ]:
            result = send("PostToolUse", tool, args)["hookSpecificOutput"]
            self.assertEqual(result["hookEventName"], "PostToolUse")
            self.assertIn("F401", result["additionalContext"])
        self.uninstall(remove)
        for profile in profiles:
            self.assertEqual(profile.read_text(), original)
        self.assertEqual(magpie.read_text(), "{}")
        self.assertFalse(path.exists())

    def test_dsh_keeps_profiles_loadable(self):
        profile = self.root / "profiles/desktop/cordis.patch.yml"
        profile.parent.mkdir(parents=True)
        linked = self.root / "dotfiles.yml"
        profile.symlink_to(linked)
        for original in [
            "# Your patch layer\n[]\n",
            "[]\n",
            "- id: a\n  disabled: true\n",
        ]:
            with self.subTest(original=original):
                linked.write_text(original)
                linked.chmod(0o644)
                remove = self.install("dsh", profile)
                plugin = yaml.safe_load(profile.read_text())[-1]["insert"][0]
                self.assertEqual(plugin["id"], "safety-hooks")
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
        extension = self.root / "extensions/pi-safety.ts"
        extension.parent.mkdir()
        existing = extension.with_name("keep.ts")
        existing.write_text("export default function keep() {}")
        remove = self.install("pi", extension)
        script = """
            import { readFileSync } from 'node:fs';
            import { pathToFileURL } from 'node:url';
            const { hooks } = await import(pathToFileURL(process.argv[1]));
            const { phase, event } = JSON.parse(readFileSync(0, 'utf8'));
            const result = await hooks[phase](event, process.cwd());
            console.log(JSON.stringify(result ?? null));
        """
        cmd = [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            script,
            extension,
        ]
        event = {"toolName": "bash", "input": {"command": "npm run build"}}
        self.assertIsNone(self.call(cmd, {"phase": "before", "event": event}))
        event["input"]["command"] = "setsid rm x"
        denied = self.call(cmd, {"phase": "before", "event": event})
        self.assertTrue(denied["block"])
        self.assertIn("trash", denied["reason"])
        event = {
            "toolName": "write",
            "input": {"path": "example.py"},
            "content": [],
            "structuredContent": {"ok": True},
            "usage": {"input": 1},
            "isError": False,
            "details": {},
        }
        result = self.call(cmd, {"phase": "after", "event": event})
        self.assertIn("F401", result["content"].pop()["text"])
        self.assertEqual(result, event)
        self.uninstall(remove)
        self.assertFalse(extension.exists())
        self.assertEqual(existing.read_text(), "export default function keep() {}")
