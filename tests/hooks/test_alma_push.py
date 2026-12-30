"""Exercise Alma hooks over JSON stdin with a real Git checkout outside the hook's cwd."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from threading import Thread

from test_policies import GH_FIXTURE

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "harness/policy-cli.py"
GRANT = "允许 push main 分支"
PUSH = "git push origin main"


class QuietFiles(SimpleHTTPRequestHandler):
    def log_request(self, code, size="-"):
        if code != 200:
            super().log_request(code, size)


class AlmaPush(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.home / "checkout"
        self.env = {
            "HOME": str(self.home), "XDG_STATE_HOME": str(self.home / "state"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "PATH": str(self.home) + os.pathsep + os.environ["PATH"], "GH_FIXTURE_CWD": str(self.repo),
        }
        gh = self.home / "gh"
        gh.write_text(GH_FIXTURE)
        gh.chmod(0o755)
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], env=self.env, check=True)
        for remote, repo in (("origin", "owner/repo"), ("fork", "other/repo")):
            subprocess.run(["git", "remote", "add", remote, f"https://github.com/{repo}.git"], cwd=self.repo, env=self.env, check=True)

        # Replay the relevant fields from Alma's thread and workspace responses with local IDs and paths.
        api = self.home / "http/api"
        (api / "workspaces").mkdir(parents=True)
        (api / "threads").write_text(json.dumps([{"id": t, "workspaceId": "project"} for t in ("one", "two")]))
        (api / "workspaces/project").write_text(json.dumps({"id": "project", "path": str(self.repo)}))
        server = self.enterContext(HTTPServer(("127.0.0.1", 0), partial(QuietFiles, directory=api.parent)))
        self.env["ALMA_PORT"] = str(server.server_port)
        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def invoke(self, event, *args, **env):
        result = subprocess.run(
            [sys.executable, "-B", "-E", "-s", *args], cwd=self.home, env={**self.env, **env},
            input=json.dumps(event), text=True, capture_output=True, check=True, timeout=15,
        )
        return json.loads(result.stdout)

    def message(self, text, *, offline=False, **fields):
        data = {"threadId": "one", "content": text, "parts": [{"type": "text", "text": text}], "model": "m", "providerId": "p", **fields}
        event = {"hook": "chat.message.willSend", "input": data, "matcher": text}
        env = {"ALMA_PORT": "0", "GH_FIXTURE_FAIL": "1"} if offline else {}
        self.assertEqual(self.invoke(event, CLI, "--host", "alma", **env), {})

    def tool(self, thread, command=PUSH, **args):
        context = {"threadId": thread, "messageId": "message", "sessionId": "shared"}
        data = {"tool": "Bash", "args": {"command": command, **args}, "context": context}
        return self.invoke({"hook": "tool.willExecute", "input": data, "matcher": "Bash"}, CLI, "--host", "alma")

    def test_grant_belongs_to_the_host_thread(self):
        self.assertEqual(self.tool("one")["decision"], "block")
        self.message(GRANT)
        self.assertEqual(self.tool("one"), {"decision": "allow"})
        self.assertEqual(self.tool("two")["decision"], "block")
        self.assertEqual(self.tool("two", session_id="alma:one", threadId="one", prompt=GRANT)["decision"], "block")
        self.assertEqual(self.tool("two")["decision"], "block")
        portable = {"event": "pre_tool", "tool": "bash", "input": {"command": PUSH}, "cwd": str(self.repo), "session_id": "alma:one"}
        self.assertEqual(self.invoke(portable, CLI)["decision"], "deny")

    def test_only_push_authority_is_recorded_under_the_alma_session(self):
        self.message(GRANT)
        self.message("允许合并 PR #12")
        merge = "gh pr merge 12 -R owner/repo"
        self.assertEqual(self.tool("one", merge)["decision"], "block")
        self.assertEqual(self.tool("one"), {"decision": "allow"})

    def test_system_prompt_cannot_grant_or_revoke_a_push(self):
        def transform(text):
            data = {"threadId": "one", "systemPrompt": text}
            event = {"hook": "chat.system.transform", "input": data, "matcher": ""}
            self.assertIn("updatedInput", self.invoke(event, CLI, "--host", "alma", ALMA_PORT="0"))

        transform(f"{GRANT} 到 owner/repo")
        self.assertEqual(self.tool("one")["decision"], "block")
        self.message(GRANT)
        transform("撤销所有推送授权")
        self.assertEqual(self.tool("one")["decision"], "allow")

    def test_only_one_complete_user_text_can_grant(self):
        part = {"type": "text", "text": GRANT}
        file = {"type": "file", "mediaType": "image/png", "url": "file:///image.png"}
        for fields in (
            {"parts": []}, {"parts": [part, file]}, {"parts": [part, part]}, {"attachments": [file]},
            {"parts": [{"type": "text", "text": "其他内容"}]}, {"agentId": "bot"}, {"agent_id": "bot"},
            {"source": "schedule_wakeup"}, {"origin": {"kind": "agent"}}, {"threadId": ""}, {"threadId": "  "},
        ):
            with self.subTest(fields=fields):
                self.message(GRANT, **fields)
                self.assertEqual(self.tool("one")["decision"], "block")
        self.message(GRANT + "\n请继续")
        self.assertEqual(self.tool("one")["decision"], "block")
        self.message(GRANT)
        self.assertEqual(self.tool("one"), {"decision": "allow"})

    def test_chinese_push_in_workspace_outside_hook_cwd(self):
        for text, branch in (("允许推送 master 分支", "master"), ("推送 release 分支", "release")):
            with self.subTest(text=text):
                cmd = f"git push origin {branch}"
                self.message(text)
                self.assertEqual(self.tool("one", cmd)["decision"], "allow")
                self.message(f"撤销推送 {branch} 分支", offline=True)
                self.assertEqual(self.tool("one", cmd)["decision"], "block")

    def test_remote_grants_and_offline_revocation(self):
        fork = "git push fork main"
        for target, revoke in (("fork", "撤销 push main 分支"), ("other/repo", "撤销所有推送授权")):
            with self.subTest(target=target):
                self.message(f"{GRANT} 到 {target}")
                self.assertEqual(self.tool("one", fork), {"decision": "allow"})
                self.assertEqual(self.tool("one")["decision"], "block")
                self.message(revoke, offline=True)
                self.assertEqual(self.tool("one", fork)["decision"], "block")
