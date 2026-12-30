"""Post-edit feedback at the Claude and dsh JSON boundaries."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]


class PostEdit(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def post(self, path, *, cwd=None):
        event = {
            "hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(cwd or self.root),
            "tool_input": {"file_path": str(path)},
        }
        result = subprocess.run(
            [sys.executable, "-B", "-E", "-s", ROOT / "hooks/post-edit-check.py"],
            input=json.dumps(event), text=True, capture_output=True, check=True, timeout=15,
        )
        return json.loads(result.stdout)

    def patch(self, *paths):
        patch = "*** Begin Patch\n" + "".join(f"*** Update File: {path}\n" for path in paths) + "*** End Patch"
        event = {
            "hook_event_name": "PostToolUse", "tool_name": "apply_patch", "cwd": str(self.root),
            "tool_input": {"input": patch},
        }
        # Decode Ruff's UTF-8 output in the C locale to exercise a real decoding failure.
        start = monotonic()
        result = subprocess.run(
            [sys.executable, "-B", "-E", "-s", "-X", "utf8=0", ROOT / "harness/policy-cli.py", "--host", "dsh"],
            input=json.dumps(event), env={**os.environ, "LC_ALL": "C", "RUFF_OUTPUT_FORMAT": "concise"},
            text=True, capture_output=True, check=False, timeout=45,
        )
        self.assertLess(monotonic() - start, 35)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "PostToolUse")
        return output["additionalContext"]

    def test_linter_launch_failure_is_private_feedback_not_denial(self):
        file = self.root / "edited.py"
        file.write_text("import os\n")
        self.assertIn("F401", self.post(file)["hookSpecificOutput"]["additionalContext"])
        output = self.post(file, cwd=self.root / "private-missing-cwd")["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "PostToolUse")
        message = output["additionalContext"]
        self.assertIn("ruff could not start", message)
        self.assertNotIn("private-missing-cwd", message)
        self.assertLess(len(message), 200)

    def test_patch_keeps_feedback_when_it_cannot_inspect_a_path(self):
        (self.root / "first.py").write_text("import os\n")
        # resolve() rejects NUL; on Python 3.13 is_file() raises for an overlong name.
        message = self.patch("first.py", "private\0name.py", "private" + "x" * 4096 + ".py")
        self.assertIn("F401", message)
        self.assertIn("could not inspect", message)
        self.assertNotIn("private", message)

    def test_patch_keeps_diagnostics_on_both_sides_of_undecodable_output(self):
        (self.root / "first.py").write_text("import os\n")
        (self.root / "middle.py").write_text("import private_café\n", encoding="utf-8")
        (self.root / "last.py").write_text("import sys\n")
        message = self.patch("first.py", "middle.py", "last.py", "first.py")
        self.assertEqual(message.count("F401"), 2)
        self.assertLess(message.index("first.py"), message.index("decode"))
        self.assertLess(message.index("decode"), message.index("last.py"))
        self.assertNotIn("private_caf", message)
        self.assertNotIn("codec", message)

    @unittest.skipUnless(shutil.which("oxlint"), "oxlint is not installed")
    def test_oxlint_reports_warnings_and_errors_but_not_clean_summaries(self):
        file = self.root / "edited.js"
        file.write_text("export const answer = 42;\n")
        self.assertEqual(self.post(file), {})
        file.write_text("const unused = 42;\n")
        self.assertIn("no-unused-vars", self.post(file)["hookSpecificOutput"]["additionalContext"])
        file.write_text("const x = ;\n")
        self.assertIn("Unexpected token", self.post(file)["hookSpecificOutput"]["additionalContext"])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires a FIFO")
    def test_patch_returns_earlier_diagnostics_before_dsh_times_out(self):
        (self.root / "first.py").write_text("import os\n")
        (self.root / "last.py").write_text("import sys\n")
        slow = self.root / "slow"
        slow.mkdir()
        # Each Ruff process waits for a writer while loading its extended configuration.
        os.mkfifo(slow / "wait.toml")
        (slow / "ruff.toml").write_text('extend = "wait.toml"\n')
        for name in ("one.py", "two.py"):
            (slow / name).write_text("import os\n")
        message = self.patch("first.py", "slow/one.py", "slow/two.py", "last.py")
        self.assertIn("F401", message)
        self.assertIn("first.py", message)
        self.assertIn("timed out after 20 seconds", message)
        self.assertIn("time limit", message)
        self.assertNotIn("last.py", message)
