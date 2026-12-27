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
        d = tempfile.TemporaryDirectory(prefix="hook config 'test';")
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        (self.root / "example.py").write_text("import os\n")

    def install(self, host, *paths):
        cmd = [sys.executable, "-B", INSTALL, host, "--config-dir", self.root]
        subprocess.run(cmd, check=True, capture_output=True)
        snap = [p.read_bytes() for p in paths]
        subprocess.run(cmd, check=True, capture_output=True)
        self.assertEqual(snap, [p.read_bytes() for p in paths])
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
        path, orig = self.root / "settings.json", {"env": {"KEEP": "yes"}, "hooks": {"Stop": [{"hooks": [{"command": "true"}]}]}}
        path.write_text(json.dumps(orig))
        rm = self.install("claude", path)
        grps = json.loads(path.read_text())["hooks"]["PreToolUse"]
        self.assertEqual(len(grps), 3)
        pl = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "rm x"}, "cwd": str(self.root)}
        (denial,) = [r["hookSpecificOutput"] for g in grps if (r := self.call([g["hooks"][0]["command"], *g["hooks"][0]["args"]], pl))]
        self.assertEqual(denial["permissionDecision"], "deny")
        self.assertIn("trash", denial["permissionDecisionReason"])
        self.uninstall(rm)
        self.assertEqual(json.loads(path.read_text()), orig)

    def test_alma(self):
        path, orig = self.root / "hooks.json", {"hooks": {"tool.willExecute": [{"matcher": "Read", "hooks": [{"command": "true"}]}]}}
        path.write_text(json.dumps(orig))
        rm = self.install("alma", path)
        grps = json.loads(path.read_text())["hooks"]
        send = lambda ev, tool, args: self.call(["sh", "-c", next(g for g in grps[ev] if re.search(g["matcher"], tool))["hooks"][0]["command"]], {"hook": ev, "input": {"tool": tool, "args": args, "context": {}, "result": {"changed": True}}, "matcher": tool})
        self.assertEqual(send("tool.willExecute", "Bash", {"command": "npm install"}), {"decision": "allow"})
        d = send("tool.willExecute", "Bash", {"command": "time rm x"})
        self.assertTrue(d["decision"] == "block" and "trash" in d["reason"] and "updatedInput" not in d)
        self.assertEqual(send("tool.willExecute", "github__merge_pull_request", {})["decision"], "block")
        post = send("tool.didExecute", "Edit", {"file_path": "example.py"})["updatedInput"]["result"]
        self.assertTrue(post["changed"] and "F401" in post["postEditDiagnostic"])
        self.uninstall(rm)
        self.assertEqual(json.loads(path.read_text()), orig)

    def test_dsh(self):
        path, magpie = self.root / "safety-hooks.json", self.root / "magpie-hooks.json"
        magpie.write_text("{}")
        profs = [self.root / "profiles" / n / "cordis.patch.yml" for n in ("desktop", "headless")]
        orig = "- insert: # magpie\n    - id: magpie-hooks\n      config: {}\n"
        for p in profs:
            p.parent.mkdir(parents=True)
            p.write_text(orig)
        rm = self.install("dsh", path, *profs)
        for p in profs:
            old, new = yaml.safe_load(p.read_text())
            (plug,) = new["insert"]
            self.assertEqual((old, plug["name"], Path(plug["config"]["configPath"])), (yaml.safe_load(orig)[0], "@deepseek-ai/dsh-hooks-claude-code", path.resolve()))
        grps = json.loads(path.read_text())
        send = lambda ev, tool, args, code=0: self.call(["sh", "-c", next(g for g in grps[ev] if re.search(g["matcher"], tool))["hooks"][0]["command"]], {"hook_event_name": ev, "tool_name": tool, "tool_input": args, "cwd": str(self.root)}, code)
        self.assertEqual(send("PreToolUse", "bash", {"command": "make test", "workdir": None}), {})
        self.assertIn("trash", send("PreToolUse", "bash", {"command": "nice rm x"}, 2))
        self.assertIn("请用户自行合并", send("PreToolUse", "mcp__github__merge_pull_request", {}, 2))
        for tool, args in [("write", {"file_path": "example.py"}), ("edit", {"file_path": "example.py"}), ("apply_patch", {"input": "*** Begin Patch\n*** Update File: example.py\n*** End Patch"})]:
            out = send("PostToolUse", tool, args)["hookSpecificOutput"]
            self.assertEqual(out["hookEventName"], "PostToolUse")
            self.assertIn("F401", out["additionalContext"])
        self.uninstall(rm)
        self.assertTrue(all(p.read_text() == orig for p in profs) and magpie.read_text() == "{}" and not path.exists())

    def test_dsh_keeps_profiles_loadable(self):
        prof, linked = self.root / "profiles/desktop/cordis.patch.yml", self.root / "dotfiles.yml"
        prof.parent.mkdir(parents=True)
        prof.symlink_to(linked)
        for orig in ("# Your patch layer\n[]\n", "[]\n", "- id: a\n  disabled: true\n"):
            with self.subTest(original=orig):
                linked.write_text(orig)
                linked.chmod(0o644)
                rm = self.install("dsh", prof)
                self.assertEqual(yaml.safe_load(prof.read_text())[-1]["insert"][0]["id"], "safety-hooks")
                self.uninstall(rm)
                self.assertTrue(prof.read_text() == orig and prof.is_symlink() and linked.stat().st_mode & 0o777 == 0o644)
        for orig in ("[{id: a}]\n", "[] # none yet\n", "  - id: a\n"):
            with self.subTest(original=orig):
                linked.write_text(orig)
                with self.assertRaises(subprocess.CalledProcessError):
                    self.install("dsh", prof)
                self.assertTrue(prof.read_text() == orig and not (self.root / "safety-hooks.json").exists())

    def test_pi(self):
        ext = self.root / "extensions/pi-safety.ts"
        ext.parent.mkdir()
        ex = ext.with_name("keep.ts")
        ex.write_text("export default function keep() {}")
        rm = self.install("pi", ext)
        js = "import { readFileSync } from 'node:fs'; import { pathToFileURL } from 'node:url'; const { hooks } = await import(pathToFileURL(process.argv[1])); const { phase, event } = JSON.parse(readFileSync(0, 'utf8')); console.log(JSON.stringify((await hooks[phase](event, process.cwd())) ?? null));"
        cmd = ["node", "--experimental-strip-types", "--input-type=module", "-e", js, ext]
        ev = {"toolName": "bash", "input": {"command": "npm run build"}}
        self.assertIsNone(self.call(cmd, {"phase": "before", "event": ev}))
        ev["input"]["command"] = "setsid rm x"
        d = self.call(cmd, {"phase": "before", "event": ev})
        self.assertTrue(d["block"] and "trash" in d["reason"])
        ev = {"toolName": "write", "input": {"path": "example.py"}, "content": [], "structuredContent": {"ok": True}, "usage": {"input": 1}, "isError": False, "details": {}}
        res = self.call(cmd, {"phase": "after", "event": ev})
        self.assertIn("F401", res["content"].pop()["text"])
        self.assertEqual(res, ev)
        self.uninstall(rm)
        self.assertTrue(not ext.exists() and ex.read_text() == "export default function keep() {}")
