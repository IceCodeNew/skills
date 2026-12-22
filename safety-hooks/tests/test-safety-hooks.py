"""User safety policies at the hook's JSON stdin/stdout boundary."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PYTHON = os.environ.get("CLAUDE_HOOK_PYTHON", sys.executable)
HOOKS = Path(os.environ.get("CLAUDE_HOOKS_DIR", Path(__file__).parents[1] / "scripts"))
TRASH_COMMAND = ("/usr/bin/trash",) if sys.platform == "darwin" else ("trash-put", "--")
TRASH_USAGE = shlex.join(TRASH_COMMAND) + " <path>"


class HookBoundary(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="safety-hook-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.env = {
            **os.environ,
            "HOME": str(self.root),
            "XDG_STATE_HOME": str(self.root / "state"),
            "CLAUDE_HOOK_PYTHON": PYTHON,
        }

    def invoke(self, policy, command="true", mode="bypassPermissions", **values):
        payload = {
            "hook_event_name": "PreToolUse",
            "session_id": "session-one",
            "cwd": str(self.root),
            "permission_mode": mode,
            "tool_name": "Bash",
            "tool_input": {"command": command},
            **values,
        }
        modules = {
            "pre": [
                "block_rm",
                "require_tmux",
                "protected_branches",
            ],
            "rm": ["block_rm"],
            "merge": ["protected_branches"],
            "record": ["protected_branches"],
            "post": ["post_edit_check"],
        }[policy]
        for module in modules:
            result = subprocess.run(
                [PYTHON, "-E", "-s", str(HOOKS / (module.replace("_", "-") + ".py"))],
                input=json.dumps(payload),
                env=self.env,
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            response = json.loads(result.stdout)
            if self.denied(response) or response:
                return response
        return {}

    def denied(self, result):
        return result.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

    def invoke_portable(self, event):
        result = subprocess.run(
            [PYTHON, "-E", "-s", str(HOOKS / "policy-cli.py")],
            input=json.dumps(event),
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)


class ShellSafety(HookBoundary):
    def assert_shell_decision(self, command, expected):
        with self.subTest(command=command, entry="claude"):
            result = self.invoke("pre", command)
            if expected == "deny":
                self.assertTrue(self.denied(result), result)
                self.assertTrue(result["hookSpecificOutput"]["permissionDecisionReason"])
            else:
                self.assertEqual(result, {})
        with self.subTest(command=command, entry="portable"):
            result = self.invoke_portable({
                "event": "pre_tool", "tool": "bash", "cwd": str(self.root),
                "input": {"command": command},
            })
            self.assertEqual(result["decision"], expected, result)
            if expected == "deny":
                self.assertTrue(result["reason"])

    def test_shell_timeout_preserves_the_command_after_one_duration(self):
        for command in (
            "timeout 5 rm work",
            "timeout -- 5 /bin/rm work",
            "timeout -s TERM -k 2 5 rm work",
            "env timeout --foreground --signal=TERM 5s nice rm work",
            "timeout 5 bash -lc 'rm work'",
            "bash -c 'timeout 5 rm work'",
        ):
            with self.subTest(command=command, entry="block-rm"):
                result = self.invoke("rm", command)
                self.assertTrue(self.denied(result), result)
                self.assertIn(TRASH_USAGE, result["hookSpecificOutput"]["permissionDecisionReason"])
            self.assert_shell_decision(command, "deny")
        for command in (
            "custom-wrapper timeout 5 rm work",
            "busybox sh -c 'timeout 5 rm work'",
            'timeout "$seconds" echo ok',
        ):
            self.assert_shell_decision(command, "deny")
        self.assert_shell_decision("timeout -k 1 5 echo rm", "allow")

    def test_shell_executors_keep_their_policy_through_wrappers(self):
        for command in (
            "make deploy", "nice make deploy", "env nice make deploy",
            "custom-wrapper make deploy", "custom-wrapper nice make deploy",
            "sh -c 'make deploy'", "busybox sh -c 'make deploy'",
            "find . -exec make deploy \\;", "nice docker run unknown/image",
            "custom-wrapper 'node app'", "timeout 5 sh -c 'python3 worker'",
        ):
            self.assert_shell_decision(command, "deny")
        for command in ("npm test", "nice npm test", "custom-wrapper npm test", "sh -c 'npm test'"):
            self.assert_shell_decision(command, "allow")

    def test_shell_requires_an_inspectable_interpreter_input(self):
        for option in ("--eval", "--command", "--exec", "--module"):
            self.assert_shell_decision(f"python3.12 {option} payload", "deny")
        for command in (
            "bash --norc script.sh", "bash --norc -c 'rm work'",
            "bash -- script -c 'echo ok'", "bash --command 'echo ok'",
            "sh < script", "python3.12 < script", "env python3.12 < script",
            "python3.12 worker.py", "python3.12 -", "python3.12 /dev/stdin",
            "bash -c -- 'rm work'", "bash -c -x 'rm work'",
            "python3.12 worker", "ruby worker", "custom-wrapper python3.12 worker",
            "ruby < script", "custom-interpreter < script", "bash -c 'echo ok' < script",
            "custom-interpreter --eval payload", "custom-interpreter --module payload",
            "custom-interpreter --exec payload", "custom-interpreter --command payload",
            "printf input | python3.12", "bash --norc -c 'python3.12 --eval payload'",
            "printf input | (custom-interpreter)", "(custom-interpreter) < script",
            "sh -c '$script'",
        ):
            self.assert_shell_decision(command, "deny")
        for command in ("bash --norc -c 'echo ok'", "sh -ec 'echo ok'", "cat < script.py"):
            self.assert_shell_decision(command, "allow")

    def test_shell_conflicting_merge_methods_are_never_reads(self):
        endpoint = "repos/owner/repo/pulls/12/merge"
        for options in (
            "-X GET -X PUT", "-XPUT --method=GET", "--method HEAD -XPUT", "-X GET -X",
            "-X GET --input body", "--method=GET -X=PUT",
        ):
            self.assert_shell_decision(f"gh api {endpoint} {options}", "deny")
        self.assert_shell_decision(f"gh api {endpoint} -X GET --method=GET", "allow")
        for mode in ("default", "bypassPermissions"):
            with self.subTest(mode=mode):
                command = f"gh api -XGET -XPUT {endpoint}/"
                result = self.invoke("merge", command, mode)
                self.assertTrue(self.denied(result), result)
                self.assertIn("Conflicting", result["hookSpecificOutput"]["permissionDecisionReason"])

    def test_shell_xargs_checks_the_command_after_replacement_options(self):
        for command in (
            "xargs -I % printf %", "xargs -I {} echo {}", "xargs -I{} printf {}",
            "xargs -Iecho -- printf echo", "xargs -0I % echo %",
            "xargs -i echo ok", "xargs -i{} printf {}",
            "xargs --replace printf ok", "xargs --replace={} echo {}",
        ):
            self.assert_shell_decision(command, "allow")
        for command in (
            "xargs -I echo git status", "xargs -I printf sh -c printf",
            "xargs -I echo", "xargs -I % ./echo", "xargs -I{} git status",
            "xargs -0I echo git status", 'xargs -I "$marker" echo',
            "xargs -i git echo", "xargs --replace git printf", "xargs --replace=echo git",
            "xargs --eof git echo", "xargs --max-lines git printf", "xargs --unknown echo git",
            "sh -c 'printf input | xargs -I echo git status'",
        ):
            self.assert_shell_decision(command, "deny")

    def test_shell_path_changes_deny_nested_executables(self):
        """Given a command changes PATH / When a shell, multi-call binary or wrapper names a program / Then both hooks deny it."""
        for change in (
            "export PATH=/tmp:/usr/bin", "PATH=/tmp:/usr/bin", "PATH+=:/tmp",
            "export PATH+=:/tmp", "export PATH", "declare -x PATH=/tmp",
            "command export 'PATH=/tmp'",
        ):
            for nested in (
                "xargs echo", "sh -c 'xargs echo'", "bash -lc 'npm test'",
                "busybox sh -c 'xargs echo'", "busybox sh -c 'npm test'",
                "busybox env sh -c 'xargs printf'", "toybox sh -c 'xargs printf'",
                "toybox sh -c 'git status'", "custom-wrapper sh -c 'xargs echo'",
                "custom-wrapper xargs echo", "custom-wrapper npm test",
                "custom-wrapper 'npm test'", "custom-wrapper busybox sh -c 'xargs echo'",
            ):
                self.assert_shell_decision(f"{change}; {nested}", "deny")
        for command in (
            "export PATH=/tmp:/usr/bin && busybox sh -c 'xargs echo'",
            "export PATH=/tmp:/usr/bin\nbusybox sh -c 'xargs echo'",
            "env PATH=/tmp busybox sh -c 'xargs echo'",
            "busybox env PATH=/tmp sh -c 'xargs echo'",
            "(export PATH=/tmp; toybox sh -c 'xargs echo')",
            "echo $(export PATH=/tmp; busybox sh -c 'xargs echo')",
            "f() { busybox sh -c 'xargs echo'; }; export PATH=/tmp; f",
            "sh -c 'export PATH=/tmp; busybox sh -c \"xargs echo\"'",
            "export PATH=/tmp; find . -exec git status \\;",
            "export PATH=/tmp; custom-wrapper \"gh api graphql -f 'query=query {viewer {login}}'\"",
        ):
            self.assert_shell_decision(command, "deny")
        # Roles can be disabled separately, so the shared parser must deny on its own.
        for command in (
            "export PATH=/tmp:/usr/bin; busybox sh -c 'xargs echo'",
            "PATH=/tmp; custom-wrapper busybox sh -c 'echo ok'",
        ):
            with self.subTest(command=command, entry="block-rm"):
                self.assertTrue(self.denied(self.invoke("rm", command)))

    def test_shell_multi_call_shells_share_the_xargs_environment_policy(self):
        """Given a multi-call binary runs a shell / When its environment changes / Then xargs follows the same policy as sh."""
        for shell in ("sh", "busybox sh", "toybox sh", "busybox busybox sh"):
            for target in ("echo", "printf"):
                self.assert_shell_decision(f"{shell} -c 'xargs {target}'", "allow")
            for prefix in ("LANG=C", "LD_PRELOAD=/tmp/x", "env FOO=1", "nice"):
                self.assert_shell_decision(f"{prefix} {shell} -c 'xargs echo'", "deny")

    def test_shell_unrelated_names_and_direct_commands_ignore_path_changes(self):
        """Given PATH is only mentioned or no command is nested / When evaluated / Then normal work continues."""
        for command in (
            "grep PATH Dockerfile | xargs echo", "git grep PATH | xargs printf",
            "export GOPATH=/tmp; busybox sh -c 'xargs echo'",
            "MYPATH=/tmp; sh -c 'xargs printf'",
            "export PATH=/tmp:/usr/bin; git status", "PATH+=:/tmp; npm test",
            "export PATH=/tmp:/usr/bin; mkdir 'my dir'",
        ):
            self.assert_shell_decision(command, "allow")

    def test_shell_docker_run_requires_registered_options_before_the_image(self):
        for options in (
            "-v /tmp:/w -w /w --env-file config.env",
            "-v=/tmp:/w -w=/w --env-file=config.env",
            "--volume /tmp:/w --workdir /w",
            '--volume="$(pwd):/w" --workdir=/w',
        ):
            self.assert_shell_decision(f"docker run --rm {options} alpine echo ok", "allow")
        for command in (
            "docker run --rm -v /tmp:/w --name alpine echo ok",
            "docker run --rm -v /tmp:/w --name=unit alpine echo ok",
            "podman run --rm -v /tmp:/w --unknown alpine echo ok",
            "docker run --rm -v /tmp:/w -d alpine echo ok",
            "docker run --rm -v /tmp:/w --entrypoint=sh alpine echo ok",
            "docker run --rm -v /tmp:/w -w --name alpine echo ok",
            "docker run --rm --volume= alpine echo ok",
            "docker run --rm -v /tmp:/w --env-file= alpine echo ok",
            "docker run --rm -v /tmp:/w --workdir alpine echo ok",
            "docker run --rm -v /tmp:/w --workdir=/w unknown/image echo ok",
            "docker run --rm -v /tmp:/w alpine sh echo",
            "docker run --rm alpine echo -v /tmp:/w",
            "docker run -v /tmp:/w alpine echo --rm",
        ):
            self.assert_shell_decision(command, "deny")

    def test_shell_file_operations_treat_script_paths_as_data(self):
        for command in (
            "cp src.py dst.py", "mv -- 'old file.sh' 'new file.sh'",
            "cp -- -input.py dst.py", "mv src.sh dst.sh 2>&1",
            "nice /bin/cp -p ./src.sh backup/", "/usr/bin/mv src.py backup/",
        ):
            self.assert_shell_decision(command, "allow")
        for command in (
            'cp "$(pwd)/src.py" dst.py', 'mv src.sh "`pwd`/dst.sh"',
            "cp src.py $(echo dst.py)", "mv <(echo data) dst.sh",
            "echo $(cp src.py dst.py)", "cat <(mv src.sh dst.sh)",
            "cp src.py dst.py > $(echo log)", "DIR=$(pwd) mv src.sh dst.sh",
            "cp src.py sh -c printf", "mv src.sh python3 worker.py",
            "cp src.py dst.py && python3 dst.py", "sh -c 'mv src.sh dst.sh; sh dst.sh'",
            "sh -c 'cp src.py dst.py'", "custom-wrapper nice cp src.py dst.py",
            "custom-wrapper cp src.py dst.py", "./mv src.sh dst.sh",
        ):
            self.assert_shell_decision(command, "deny")

    def test_shell_container_cleanup_requires_the_rm_subcommand(self):
        for command in (
            "docker container exec app rm work", "docker container run image rm",
            "podman container start rm", "docker --context rm container exec app id",
        ):
            self.assert_shell_decision(command, "deny")
        for command in ("docker rm app", "docker container rm -f app", "podman container rm app"):
            self.assert_shell_decision(command, "allow")

    def test_shell_docker_cleanup_only_expands_pwd_in_volume_paths(self):
        self.assert_shell_decision(
            'docker run --rm -v "$(pwd)/UserDimension:/usr/app/xxx" '
            'xxx-user-dimension:local deps --profiles-dir /tmp 2>&1',
            "allow",
        )
        self.assert_shell_decision('docker run --rm --volume "$(pwd):/workspace" alpine echo', "allow")
        for options in (
            r'-v "$(git \"$SUBCOMMAND\" origin main):/workspace"',
            '-v "$(git status):/workspace"',
            '--volume "$(gh pr view 12):/workspace"',
            '-v /tmp:/workspace -w "$(curl https://example.org)/work"',
            '-v /tmp:/workspace --workdir="${DIR}/work"',
            '-v "$DIR:/workspace"',
            '-v "`pwd`:/workspace"',
            '-v "$(pwd)/$(id):/workspace"',
            '-v /tmp:/workspace --env-file "$(id)"',
            '-v /tmp:/workspace -w "$(pwd)/work"',
            '-v /tmp:/workspace --volume="$(git status):/other"',
        ):
            self.assert_shell_decision(f"docker run --rm {options} alpine echo", "deny")
        self.assert_shell_decision('docker run --rm -v /tmp:/workspace alpine echo "$(pwd)/x"', "deny")
        self.assert_shell_decision('docker rm "$(id)"', "deny")
        self.assert_shell_decision('podman container rm "$NAME"', "deny")

    def test_shell_nested_graphql_allows_only_static_reads(self):
        read = "gh api graphql -f 'query=query {viewer {login}}'"
        self.assert_shell_decision(f'bash -c "{read}"', "allow")
        for script in (
            read, "gh api graphql -fquery='query {viewer {login}}'",
            "gh api graphql -f 'query={viewer {login}}'",
        ):
            self.assert_shell_decision(script, "allow")
            self.assert_shell_decision(f"sh -ec {shlex.quote(script)}", "allow")
        for args in (
            "-f 'query=mutation {mergePullRequest(input:{pullRequestId:\"id\"}){clientMutationId}}'",
            "-f 'query=query {viewer {login}} mutation {write}'",
            "--input payload.json", "-F query=@payload.graphql",
            "-f 'query=query {viewer {login}}' --input=body.json",
            '-f query="$QUERY"', "-f 'query=query {viewer {login}}' -F name=*",
            "-f query=query{viewer,login}",
        ):
            script = f"gh api graphql {args}"
            self.assert_shell_decision(f"bash -c {shlex.quote(script)}", "deny")
        self.assert_shell_decision(f'bash -c "cat body | {read}"', "deny")
        for prefix in ("", "nice "):
            self.assert_shell_decision(f"{prefix}gh api graphql -f query=query{{viewer,login}}", "deny")

    def test_shell_trash_operands_are_data(self):
        self.assert_shell_decision("./trash worker.py", "deny")
        for tool in ("/usr/bin/trash", "trash-put --"):
            self.assert_shell_decision(f"{tool} script.py 'old file.sh'", "allow")
            self.assert_shell_decision(f"{tool} $(rm work)", "deny")

    def test_shell_http_input_flags_are_client_specific(self):
        for prefix in ("", "nice "):
            self.assert_shell_decision(f"{prefix}curl -i https://example.org", "allow")
            self.assert_shell_decision(f"{prefix}wget -i urls", "deny")
            self.assert_shell_decision(f"{prefix}wget -iurls", "deny")

    def test_shell_unsupported_syntax_returns_a_structured_denial(self):
        for command in ("case x in x) echo ok;; esac", "echo $((1 + 2))", "echo 'unfinished"):
            self.assert_shell_decision(command, "deny")
        self.assert_shell_decision("time echo ok", "allow")


class UserSafety(HookBoundary):
    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.root)], check=True)
        subprocess.run(
            ["git", "remote", "add", "origin", "https://github.com/owner/repo.git"],
            cwd=self.root,
            check=True,
        )
        # A protocol fixture: only the read-only gh operations used by the policy exist.
        binary = self.root / "bin"
        binary.mkdir()
        gh = binary / "gh"
        gh.write_text("""#!/usr/bin/python3 -I
import json,sys,os
args=sys.argv[1:]
if os.environ.get("GH_FIXTURE_FAIL"): sys.exit(1)
if os.environ.get("GH_FIXTURE_CWD") and os.getcwd() != os.environ["GH_FIXTURE_CWD"]:
 sys.exit("GitHub metadata requested from the wrong working directory")
if args[:2]==["repo","view"]:
 print(json.dumps({"nameWithOwner":"owner/repo","url":"https://github.com/owner/repo"}))
elif args[:1]==["api"] and "pulls/" in args[-1]:
 endpoint=args[-1].split("/"); number=int(endpoint[-1]); repo="/".join(endpoint[1:3])
 print(json.dumps({"number":number,"base":{"ref":({9:"feature/integration",8:"prod",7:"custom-protected"}.get(number,"trunk")),"repo":{"full_name":repo,"default_branch":"trunk"}}}))
elif args[:1]==["api"] and any("branches?protected=true" in arg for arg in args):
 print(json.dumps([[{"name":os.environ.get("GH_FIXTURE_PROTECTED", "custom-protected"),"protected":True}]]))
elif args[:1]==["api"] and args[-1].startswith("repos/"):
 print(json.dumps({"full_name":args[-1][6:],"default_branch":os.environ.get("GH_FIXTURE_DEFAULT", "feature" if args[-1].endswith("other/repo") else "trunk")}))
else: sys.exit("Unsupported fixture operation: "+repr(args))
""")
        gh.chmod(0o755)
        self.env["PATH"] = str(binary) + os.pathsep + os.environ["PATH"]

    def prompt(self, text, **values):
        return self.invoke(
            "record", hook_event_name="UserPromptSubmit", prompt=text, **values
        )

    def test_user_can_call_independent_hooks_from_another_harness(self):
        """Given JSON on stdin / When calling the Python hook / Then no package installation is needed."""
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "rm -- owned-file"},
            "permission_mode": "default",
            "cwd": str(self.root),
            "session_id": "portable-hook",
        }
        script = HOOKS / "block-rm.py"
        result = subprocess.run(
            [PYTHON, "-E", "-s", str(script)],
            input=json.dumps(payload),
            cwd=self.root,
            env={**self.env, "CLAUDE_HOOK_PYTHON": PYTHON},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.denied(json.loads(result.stdout)))

    def test_user_portable_entrypoint_returns_structured_decisions(self):
        """Given a portable tool event / When policies run / Then allow and deny are explicit."""
        base = {
            "event": "pre_tool",
            "tool": "bash",
            "cwd": str(self.root),
            "environment": {},
        }
        self.assertEqual(
            self.invoke_portable({**base, "input": {"command": "git status"}}),
            {"decision": "allow"},
        )
        denied = self.invoke_portable({**base, "input": {"command": "rm -- file"}})
        self.assertEqual(denied["decision"], "deny")
        self.assertIn(TRASH_USAGE, denied["reason"])

    def test_user_portable_entrypoint_fails_closed_on_missing_tool_fields(self):
        """Given an incomplete host event / When a high-risk check cannot parse it / Then execution is denied."""
        result = self.invoke_portable(
            {
                "event": "pre_tool",
                "tool": "bash",
                "cwd": str(self.root),
                "environment": {},
                "input": {},
            }
        )
        self.assertEqual(result["decision"], "deny")
        self.assertIn("input.command", result["reason"])

    def test_user_portable_entrypoint_keeps_claude_prompt_authorization_out(self):
        """Given a portable merge event / When Claude prompt state is absent / Then the merge stays denied."""
        result = self.invoke_portable(
            {
                "event": "pre_tool",
                "tool": "bash",
                "input": {"command": "gh pr merge 12 -R owner/repo"},
                "cwd": str(self.root),
                "session_id": "portable-session",
                "environment": {},
            }
        )
        self.assertEqual(result["decision"], "deny")
        self.assertIn("授权", result["reason"])

    def test_user_portable_entrypoint_rejects_merge_without_claude_authorization(self):
        """Given any portable permission mode / When a PR merge runs / Then it stays denied."""
        for mode in ("default", "auto", "unknown"):
            with self.subTest(mode=mode):
                result = self.invoke_portable(
                    {
                        "event": "pre_tool",
                        "tool": "bash",
                        "input": {"command": "gh pr merge 12 -R owner/repo"},
                        "cwd": str(self.root),
                        "permission_mode": mode,
                        "session_id": "portable-session",
                        "environment": {},
                    }
                )
                self.assertEqual(result["decision"], "deny")
                self.assertIn("授权", result["reason"])

    def test_user_portable_entrypoint_ignores_claude_authorization_state(self):
        """Given a Claude grant / When the same PR reaches the portable entrypoint / Then it remains denied."""
        self.prompt("允许合并 PR #12")
        result = self.invoke_portable(
            {
                "event": "pre_tool",
                "tool": "bash",
                "input": {"command": "gh pr merge 12 -R owner/repo"},
                "cwd": str(self.root),
                "permission_mode": "bypassPermissions",
                "session_id": "session-one",
                "environment": {},
            }
        )
        self.assertEqual(result["decision"], "deny")
        self.assertIn("通用入口", result["reason"])

    def test_user_portable_entrypoint_rejects_merge_mutation_forms(self):
        """Given shell and API merge mutations / When called through the portable entrypoint / Then all fail closed."""
        for command in [
            "curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge",
            "wget --method=POST https://api.github.com/repos/owner/repo/pulls/12/merge",
            "gh api -X PUT repos/owner/repo/pulls/12/merge",
            "gh api graphql -f 'query=mutation {mergePullRequest(input:{pullRequestId:\"id\"}){clientMutationId}}'",
        ]:
            with self.subTest(command=command):
                result = self.invoke_portable(
                    {
                        "event": "pre_tool",
                        "tool": "bash",
                        "input": {"command": command},
                        "cwd": str(self.root),
                        "environment": {},
                    }
                )
                self.assertEqual(result["decision"], "deny")
                self.assertIn("合并", result["reason"])

    def test_user_portable_and_claude_reject_dynamic_git_commands(self):
        """Given an unresolved Git invocation / When either hook checks it / Then neither skips push protection."""
        base = {"event": "pre_tool", "tool": "bash", "cwd": str(self.root)}
        for command in (
            'SUBCOMMAND=push; git "$SUBCOMMAND" origin main',
            'git p* origin main',
            'git "${SUBCOMMAND}" origin main',
            'git "$(printf push)" origin main',
            'git "`printf push`" origin main',
            './g* push origin main',
            './{git} push origin main',
            './{gh} pr merge 12 -R owner/repo',
            'env ./g* push origin main',
            'nice ./g* push origin main',
            './g?t push origin main',
            './[g]h pr merge 12 -R owner/repo',
            '~/bin/git status',
            '<(printf git) push origin main',
            './*/env git status',
            'nice custom-wrapper ./g* push origin main',
            'custom-wrapper --config cfg ./g* push origin main',
            'custom-wrapper nice -n 5 ./g* push origin main',
            'custom-wrapper --flag "$cmd" pr merge 12 -R owner/repo',
            "busybox sh -c 'nice ./g* push origin main'",
            "find . -exec ./g* push origin main \\;",
            'custom-wrapper ./g* push origin main',
            'custom-wrapper ./{git} push origin main',
            'custom-wrapper ./{gh} pr merge 12 -R owner/repo',
            "bash -c './g* push origin main'",
            "bash -c './{gh} pr merge 12 -R owner/repo'",
            'GIT_DIR=/tmp/other/.git git push origin main',
            'GIT_WORK_TREE=/tmp/other git push origin main',
            'GIT_CONFIG_GLOBAL=/tmp/other/config git push origin main',
            'env -C /tmp/other git push origin main',
            'env --chdir=/tmp/other git push origin main',
            'env GIT_DIR=/tmp/other/.git git push origin main',
            'env GIT_CONFIG_COUNT=1 git push origin main',
            'env GIT_DIR="$TARGET" git push origin feature',
        ):
            with self.subTest(command=command, entry="portable"):
                result = self.invoke_portable({**base, "input": {"command": command}})
                self.assertEqual(result["decision"], "deny")
            with self.subTest(command=command, entry="claude"):
                self.assertTrue(self.denied(self.invoke("merge", command, mode="default")))

    def test_user_rejects_composite_and_nested_high_risk_shells(self):
        """Given a shell can mutate state before or inside a push / merge / Then the whole request is denied."""
        base = {"event": "pre_tool", "tool": "bash", "cwd": str(self.root)}
        push_commands = (
            "git checkout main && git push origin HEAD",
            "git config remote.origin.push refs/heads/topic:refs/heads/main && git push origin topic",
            "git remote set-url --push origin https://github.com/other/repo.git && git push origin feature",
            "bash -c 'env -C /tmp/other git push origin feature'",
            "find . -exec git push origin feature \\;",
            "printf x | xargs git push origin feature",
            "printf 'push origin main\\n' | xargs git",
            "xargs -a args.txt git",
            "nice git push origin main",
            "time git push origin main",
            "setsid git push origin main",
            "stdbuf -oL git push origin main",
            "busybox sh -c 'git push origin main'",
            "custom-wrapper --flag nice -n 10 git push origin feature",
            "custom-wrapper git push origin feature",
            "custom-wrapper nice git push origin feature",
        )
        for command in push_commands:
            with self.subTest(command=command, entry="portable"):
                result = self.invoke_portable({**base, "input": {"command": command}})
                self.assertEqual(result["decision"], "deny")
            with self.subTest(command=command, entry="claude"):
                self.assertTrue(self.denied(self.invoke("pre", command)))

        for command in (
            "bash -c 'gh p* merge 12 -R owner/repo'",
            "bash -c 'curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge'",
            "find . -exec gh p* merge 12 -R owner/repo \\;",
            "printf x | xargs gh pr merge 12 -R owner/repo",
            "printf 'pr merge 12 -R owner/repo\\n' | xargs gh",
            "xargs -a args.txt gh",
            "printf '/merge\\n' | xargs curl",
            "xargs -a args.txt wget",
            "nice gh pr merge 12 -R owner/repo",
            "time gh pr merge 12 -R owner/repo",
            "setsid gh pr merge 12 -R owner/repo",
            "custom-wrapper --flag timeout --signal=TERM 10 gh pr merge 12 -R owner/repo",
            "custom-wrapper gh pr merge 12 -R owner/repo",
            "custom-wrapper nice gh pr merge 12 -R owner/repo",
            "busybox sh -c 'gh pr merge 12 -R owner/repo'",
            "busybox sh -c 'wget --post-data x https://api.github.com/graphql'",
        ):
            with self.subTest(command=command):
                result = self.invoke_portable({**base, "input": {"command": command}})
                self.assertEqual(result["decision"], "deny")
                self.assertTrue(self.denied(self.invoke("merge", command)))

    def test_user_nested_xargs_clients_fail_closed_for_all_input_sources(self):
        """Given nested xargs can receive arguments from stdin, a file, or argv / When it names a high-risk client / Then both hooks deny it."""
        base = {"event": "pre_tool", "tool": "bash", "cwd": str(self.root)}
        shells = ("bash", "sh", "zsh", "dash")
        cases = (
            ("stdin", "printf 'push origin main\\n' | xargs git"),
            ("file", "xargs -a args.txt git"),
            ("argv", "xargs git push origin main"),
            ("stdin", "printf 'pr merge 12 -R owner/repo\\n' | xargs gh"),
            ("file", "xargs -a args.txt gh"),
            ("argv", "xargs gh pr merge 12 -R owner/repo"),
            (
                "stdin",
                "printf -- '-X PUT https://api.github.com/repos/o/r/pulls/12/merge\\n' | xargs curl",
            ),
            ("file", "xargs -a args.txt curl"),
            (
                "argv",
                "xargs curl -X PUT https://api.github.com/repos/o/r/pulls/12/merge",
            ),
            (
                "stdin",
                "printf -- '--method=POST https://api.github.com/repos/o/r/pulls/12/merge\\n' | xargs wget",
            ),
            ("file", "xargs -a args.txt wget"),
            (
                "argv",
                "xargs wget --method=POST https://api.github.com/repos/o/r/pulls/12/merge",
            ),
        )
        for shell in shells:
            for source, body in cases:
                command = f"{shell} -c {shlex.quote(body)}"
                with self.subTest(shell=shell, source=source, body=body, entry="portable"):
                    result = self.invoke_portable({**base, "input": {"command": command}})
                    self.assertEqual(result["decision"], "deny")
                with self.subTest(shell=shell, source=source, body=body, entry="claude"):
                    self.assertTrue(self.denied(self.invoke("pre", command)))

            safe_body = "printf status | xargs echo"
            safe_command = f"{shell} -c {shlex.quote(safe_body)}"
            with self.subTest(shell=shell, body=safe_body, entry="portable"):
                self.assertEqual(
                    self.invoke_portable({**base, "input": {"command": safe_command}}),
                    {"decision": "allow"},
                )
            with self.subTest(shell=shell, body=safe_body, entry="claude"):
                self.assertFalse(self.denied(self.invoke("pre", safe_command)))

    def test_user_xargs_targets_fail_closed_across_indirect_input_paths(self):
        """Given xargs can replace its command arguments / When its target can execute input / Then both hooks deny it."""
        base = {"event": "pre_tool", "tool": "bash", "cwd": str(self.root)}
        commands = (
            "xargs ./echo",
            "xargs /tmp/printf",
            "PATH=/tmp xargs echo",
            "env PATH=/tmp xargs echo",
            "LANG=C xargs printf",
            "PATH=/tmp; xargs echo",
            "export PATH=/tmp && xargs printf",
            "env PATH=/tmp sh -c 'xargs echo'",
            "sh -c 'PATH=/tmp xargs echo'",
            "bash -c 'env PATH=/tmp xargs printf'",
            "custom-wrapper sh -c 'xargs echo'",
            "xargs -n1 -- ./echo",
            "xargs --replace ./echo printf",
            "xargs --process-slot-var=PATH echo",
            "xargs -a $file echo",
            "xargs -- /usr/bin/printf",
            "xargs -n 1 /tmp/echo",
            "nice env xargs echo",
            "nice xargs printf",
            "custom-wrapper xargs echo",
            "./xargs echo",
            "printf 'git push origin main\\n' | xargs nice",
            "xargs -a args.txt env",
            "printf 'gh pr merge 12 -R owner/repo\\n' | xargs nice",
            "printf 'git push origin main\\n' | xargs -I% sh -c %",
            "bash -c \"printf 'git push origin main\\n' | xargs nice\"",
        )
        for target in (
            "nice",
            "env",
            "timeout",
            "sudo",
            "busybox",
            "git",
            "gh",
            "curl",
            "wget",
            "custom-wrapper",
        ):
            commands += (
                f"printf input | xargs {target}",
                f"xargs -a args.txt {target}",
            )
        for shell in ("bash", "sh", "zsh", "dash", "ksh", "fish"):
            commands += (f"printf input | xargs {shell}",)
            nested = "printf 'git push origin main\\n' | xargs nice"
            commands += (f"{shell} -c {shlex.quote(nested)}",)
        for command in commands:
            with self.subTest(command=command, entry="portable"):
                result = self.invoke_portable({**base, "input": {"command": command}})
                self.assertEqual(result["decision"], "deny")
            with self.subTest(command=command, entry="claude"):
                self.assertTrue(self.denied(self.invoke("pre", command)))

        for command in (
            "xargs echo",
            "xargs printf",
            "printf status | xargs echo",
            "printf status | xargs printf",
            "xargs -a args.txt echo",
            "xargs -I% printf %",
        ):
            with self.subTest(command=command, entry="portable"):
                self.assertEqual(
                    self.invoke_portable({**base, "input": {"command": command}}),
                    {"decision": "allow"},
                )
            with self.subTest(command=command, entry="claude"):
                self.assertFalse(self.denied(self.invoke("pre", command)))

    def test_user_allows_independent_literal_pushes_and_read_queries(self):
        """Given a single literal command / When it is a safe push or read / Then existing paths remain available."""
        self.assertFalse(self.denied(self.invoke("pre", "git push origin feature")))
        self.assertFalse(self.denied(self.invoke("pre", "git -C . push origin feature")))
        for command in (
            'git status "$branch"',
            'git log -S"$needle"',
            'git diff -- "$file"',
            "gh pr view 12 -R owner/repo",
            'nice git status "$branch"',
            'nice git status -- xargs',
            'custom-wrapper git status "$branch"',
            'git diff -- *.py',
            'git status -- "${files[@]}"',
            'cat "$file"',
            'ls *.txt',
            'printf "%s" "./g* push origin main"',
            "gh api graphql -f 'query=query {viewer {login}}'",
            'time git status "$branch"',
            'time git log -S"$needle"',
            "setsid gh pr view 12 -R owner/repo",
            "custom-wrapper --flag gh pr view 12 -R owner/repo",
            "busybox sh -c 'gh pr view 12 -R owner/repo'",
            "busybox sh -c 'git status'",
            "nice ls",
            "xargs echo status",
        ):
            with self.subTest(command=command):
                self.assertFalse(self.denied(self.invoke("pre", command)))
                result = self.invoke_portable(
                    {"event": "pre_tool", "tool": "bash", "cwd": str(self.root), "input": {"command": command}}
                )
                self.assertEqual(result, {"decision": "allow"})

    def test_user_portable_rejects_opaque_github_requests(self):
        """Given unresolved arguments / When a client could merge a PR / Then the portable hook blocks it."""
        base = {"event": "pre_tool", "tool": "bash", "cwd": str(self.root)}
        for command in (
            'SUBCOMMAND=pr; gh "$SUBCOMMAND" merge 12 -R owner/repo',
            'gh p* merge 12 -R owner/repo',
            'gh "${SUBCOMMAND}" merge 12 -R owner/repo',
            'gh api graphql -f query="$QUERY"',
            'gh api "$(printf graphql)" -f query=mutation',
            'curl "$URL"',
            'curl --data "$BODY" https://api.github.com/graphql',
            'curl https://api.github.com/repos/owner/repo/pulls/*/merge',
            'curl https://api.github.com/repos/owner/repo/pulls/{12}/merge',
            'curl https://api.github.com/repos/owner/repo/pulls/[12]/merge',
            'curl https://api.github.com/~/repos/owner/repo/pulls/12/merge',
            'wget https://api.github.com/repos/owner/repo/pulls/?/merge',
            'wget --post-data="`cat body`" https://api.github.com/graphql',
            "curl --data-binary @- https://api.github.com/graphql",
            "curl https://api.github.com/graphql < body.json",
            "wget --post-file=body.json https://api.github.com/graphql",
        ):
            with self.subTest(command=command):
                result = self.invoke_portable({**base, "input": {"command": command}})
                self.assertEqual(result["decision"], "deny")
                self.assertIn("无法静态确认高风险 GitHub 操作", result["reason"])

    def test_user_portable_allows_literal_reads_and_unrelated_expansions(self):
        """Given a literal read or unrelated expansion / When evaluated / Then normal work continues."""
        base = {"event": "pre_tool", "tool": "bash", "cwd": str(self.root)}
        for command in (
            'printf "%s" "$URL"',
            'git status "$branch"',
            'git log -S"$needle"',
            'git diff -- "$file"',
            "gh pr view 12 -R owner/repo",
            "gh api graphql -f 'query=query {viewer {login}}'",
            "curl https://api.github.com/user",
            "wget https://example.org/file",
        ):
            with self.subTest(command=command):
                result = self.invoke_portable({**base, "input": {"command": command}})
                self.assertEqual(result, {"decision": "allow"})
                self.assertFalse(self.denied(self.invoke("pre", command)), command)

    def test_user_portable_entrypoint_carries_tmux_and_branch_policies(self):
        """Given portable host fields / When server or protected push runs / Then each policy remains enforced."""
        base = {
            "event": "pre_tool",
            "tool": "bash",
            "cwd": str(self.root),
            "environment": {},
        }
        self.env.pop("TMUX", None)
        server = self.invoke_portable({**base, "input": {"command": "npm run dev"}})
        self.assertEqual(server["decision"], "deny")
        self.assertIn("tmux", server["reason"])
        forged = self.invoke_portable(
            {
                **base,
                "environment": {"TMUX": "forged-by-host"},
                "input": {"command": "npm run dev"},
            }
        )
        self.assertEqual(forged["decision"], "deny")
        self.env["TMUX"] = "/tmp/tmux-fixture,1,0"
        self.assertEqual(
            self.invoke_portable({**base, "input": {"command": "npm run dev"}}),
            {"decision": "allow"},
        )
        push = self.invoke_portable(
            {**base, "input": {"command": "git push origin main"}}
        )
        self.assertEqual(push["decision"], "deny")
        self.assertIn("受保护分支", push["reason"])

    def test_user_portable_entrypoint_returns_post_edit_diagnostics(self):
        """Given an edited Python file / When the portable post-edit event runs / Then diagnostics are explicit."""
        file = self.root / "portable-edited.py"
        file.write_text("import os\n")
        result = self.invoke_portable(
            {
                "event": "post_edit",
                "tool": "edit",
                "input": {"path": str(file)},
                "cwd": str(self.root),
            }
        )
        self.assertEqual(result["decision"], "diagnostic")
        self.assertIn("F401", result["message"])
        file.write_text("print('valid')\n")
        self.assertEqual(
            self.invoke_portable(
                {
                    "event": "post_edit",
                    "tool": "write",
                    "input": {"path": str(file)},
                    "cwd": str(self.root),
                }
            ),
            {"decision": "allow"},
        )

    def test_user_interactive_rm_reminds_instead_of_deleting(self):
        """Given the configured interactive alias / When rm is typed / Then the file stays recoverable."""
        file = self.root / "alias-owned-file"
        file.write_text("keep this file")
        fixture = self.root / "bashrc"
        fixture.write_text(
            "rm() { printf 'use " + TRASH_USAGE + "\\n' >&2; return 1; }\n"
        )
        bashrc = str(fixture)
        result = subprocess.run(
            [
                "bash",
                "--noprofile",
                "--rcfile",
                bashrc,
                "-ic",
                'rm -- "$1"',
                "--",
                str(file),
            ],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(TRASH_USAGE, result.stderr)
        self.assertEqual(file.read_text(), "keep this file")

    def test_user_cannot_execute_rm_in_any_mode(self):
        """Given any mode / When rm executes / Then recoverable deletion is required."""
        commands = [
            "rm -rf work",
            "/bin/rm -- work",
            "command rm f",
            "env X=1 rm f",
            "env -S 'rm f'",
            "find . -exec env rm {} +",
            "sudo -u root rm f",
            "sudo -n rm f",
            "command -p rm f",
            'find . -exec sh -c "rm f" \\;',
            "true && rm f",
            "echo $(rm f)",
            "bash -lc 'rm f'",
            "find . -exec rm {} +",
            "printf x | xargs rm",
            "r\\m f",
            "'r''m' f",
        ]
        for mode in [
            "default",
            "plan",
            "auto",
            "acceptEdits",
            "dontAsk",
            "bypassPermissions",
        ]:
            for command in commands:
                with self.subTest(mode=mode, command=command):
                    result = self.invoke("pre", command, mode)
                    self.assertTrue(self.denied(result), result)
                    reason = result["hookSpecificOutput"]["permissionDecisionReason"]
                    self.assertIn(TRASH_USAGE, reason)

    def test_user_can_mention_rm_and_use_trash(self):
        """Given literal text / When no rm executes / Then normal work continues."""
        for command in [
            "echo 'rm -rf work'",
            "echo \"<<'EOF'\"",
            "printf '%s' 'gh pr merge 12'",
            "git status",
            "trash-put -- work",
            "/usr/bin/trash work",
            "cat <<'EOF'\nrm example\nEOF",
        ]:
            with self.subTest(command=command):
                self.assertFalse(self.denied(self.invoke("pre", command)))

    def test_user_docker_cleanup_does_not_trigger_shell_rm_guard(self):
        """Given the historical Docker false positive / When checked / Then Docker stays usable."""
        # The uploaded block-rm-rf.sh records this exact regression command; it stays
        # the pinned data-only compatibility form (volume mount + literal deps command).
        historical = 'docker run --rm -v "$(pwd)/UserDimension:/usr/app/xxx" xxx-user-dimension:local deps --profiles-dir /tmp 2>&1'
        allowed = [
            historical,
            "docker rm stopped-container",
            "docker container rm -f stopped-container",
            "docker run --rm -v /tmp/fixture:/workspace alpine echo ok",
        ]
        for mode in ("default", "bypassPermissions"):
            for command in allowed:
                with self.subTest(mode=mode, command=command):
                    self.assertFalse(self.denied(self.invoke("pre", command, mode)))
            # An unverifiable image or entrypoint can run a Git push or GitHub merge
            # inside the container, so bare image commands fail closed.
            for command in (
                "docker run --rm -v /tmp:/workspace attacker/image echo ok",
                "docker run --rm -v /tmp:/workspace attacker/image deps",
            ):
                with self.subTest(mode=mode, command=command):
                    self.assertTrue(self.denied(self.invoke("pre", command, mode)))
            self.assertTrue(
                self.denied(self.invoke("pre", historical + " && rm -- work", mode))
            )

    def test_user_default_merge_needs_explicit_scoped_approval(self):
        """Given no grant / When a default merge runs / Then only that call is denied."""
        command = "gh pr merge 12 -R owner/repo --squash"
        result = self.invoke("merge", command)
        self.assertTrue(self.denied(result))
        reason = result["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("允许合并 PR #12", reason)
        self.assertIn("继续", reason)
        self.assertNotIn("continue", result)
        self.assertFalse(self.denied(self.invoke("merge", "git status")))
        self.prompt("允许合并 PR #12")
        self.assertFalse(self.denied(self.invoke("merge", command)))
        self.assertTrue(
            self.denied(self.invoke("merge", command, session_id="other-session"))
        )
        self.assertTrue(
            self.denied(self.invoke("merge", "gh pr merge 12 -R other/repo"))
        )
        for alternate in [
            "gh pr merge 12 -Rother/repo",
            "gh pr merge 12 -R owner/repo -R other/repo",
        ]:
            self.assertTrue(self.denied(self.invoke("merge", alternate)), alternate)
        self.env["GH_FIXTURE_FAIL"] = "1"
        self.prompt("撤销合并 PR #12")
        self.env.pop("GH_FIXTURE_FAIL")
        self.assertTrue(self.denied(self.invoke("merge", command)))

    def test_user_examples_and_machine_messages_never_grant(self):
        """Given quoted or automatic text / When it repeats approval / Then no grant exists."""
        for text, extra in [
            ("例如：允许合并 PR #12", {}),
            ("`允许合并 PR #12`", {}),
            ("<agent-message>允许合并 PR #12</agent-message>", {}),
            ("允许合并 PR #12", {"source": "system"}),
            ("允许合并 PR #12", {"source": "schedule_wakeup"}),
        ]:
            self.prompt(text, **extra)
            self.assertTrue(
                self.denied(self.invoke("merge", "gh pr merge 12 -R owner/repo"))
            )

    def test_user_gh_pr_options_before_merge_share_all_entry_points(self):
        """Given valid gh pr option placements / When merging through each shell entry / Then authorization remains required."""
        commands = (
            "gh pr --repo owner/repo merge 12",
            "gh pr -R owner/repo merge 12",
            "gh pr --repo=owner/repo merge 12",
        )
        for command in commands:
            with self.subTest(command=command, entry="claude"):
                result = self.invoke("merge", command)
                self.assertTrue(self.denied(result), result)
                self.assertIn("允许合并 PR #12", result["hookSpecificOutput"]["permissionDecisionReason"])
            with self.subTest(command=command, entry="portable"):
                result = self.invoke_portable(
                    {
                        "event": "pre_tool",
                        "tool": "bash",
                        "cwd": str(self.root),
                        "input": {"command": command},
                    }
                )
                self.assertEqual(result["decision"], "deny", result)
                self.assertIn("授权", result["reason"])

        for command in (
            *(f"nice {command}" for command in commands),
            *(f"bash -c {shlex.quote(command)}" for command in commands),
        ):
            with self.subTest(command=command, entry="wrapper-or-shell"):
                self.assertTrue(self.denied(self.invoke("merge", command)))
                result = self.invoke_portable(
                    {
                        "event": "pre_tool",
                        "tool": "bash",
                        "cwd": str(self.root),
                        "input": {"command": command},
                    }
                )
                self.assertEqual(result["decision"], "deny", result)

        context_tools = (
            "mcp__plugin_context-mode_context-mode__ctx_execute",
            "mcp__plugin_context-mode_context-mode__ctx_execute_file",
            "mcp__plugin_context-mode_context-mode__ctx_batch",
            "mcp__plugin_context-mode_context-mode__ctx_batch_execute",
        )
        for tool in context_tools:
            for command in commands:
                tool_input = (
                    {"language": "shell", "code": command}
                    if tool.endswith(("__ctx_execute", "__ctx_execute_file"))
                    else {
                        "commands": (
                            [command]
                            if tool.endswith("__ctx_batch")
                            else [{"command": command}]
                        )
                    }
                )
                with self.subTest(tool=tool, command=command):
                    self.assertTrue(
                        self.denied(
                            self.invoke(
                                "merge",
                                tool_name=tool,
                                tool_input=tool_input,
                            )
                        )
                    )

        for command in (
            "gh pr --repo owner/repo view 12",
            "gh pr -R owner/repo view 12",
            "gh pr --repo=owner/repo view 12",
        ):
            with self.subTest(command=command, entry="read-only"):
                self.assertFalse(self.denied(self.invoke("pre", command)))
                self.assertEqual(
                    self.invoke_portable(
                        {
                            "event": "pre_tool",
                            "tool": "bash",
                            "cwd": str(self.root),
                            "input": {"command": command},
                        }
                    ),
                    {"decision": "allow"},
                )

    def test_user_alternate_merge_routes_share_authorization(self):
        """Given API/MCP/auto merge / When no grant exists / Then no route bypasses policy."""
        for command in [
            "curl -X PUT https://api.github.com/repos/owner/repo/pulls/12/merge",
            "gh pr merge 12 -R owner/repo --auto",
            "gh api -X PUT repos/owner/repo/pulls/12/merge",
            "gh api graphql -f 'query=mutation {mergePullRequest(input:{pullRequestId:\"id\"}){clientMutationId}}'",
            "gh api graphql --input payload.json",
        ]:
            with self.subTest(command=command):
                self.assertTrue(self.denied(self.invoke("merge", command)))
        tool = {
            "tool_name": "mcp__plugin_github_github__merge_pull_request",
            "tool_input": {"owner": "owner", "repo": "repo", "pullNumber": 12},
        }
        self.assertTrue(self.denied(self.invoke("merge", **tool)))
        self.prompt("允许合并 PR #12", source="sdk")
        self.assertFalse(self.denied(self.invoke("merge", **tool)))

    def test_user_nondefault_and_read_only_operations_remain_available(self):
        """Given nondefault merge or read / When checked / Then the bypass gate is inert."""
        for command in [
            "gh pr merge 9 -R owner/repo",
            "gh api repos/owner/repo/pulls/12/merge",
            "gh api graphql -f 'query=query {viewer {login}}'",
            "gh pr merge 12 --disable-auto -R owner/repo",
        ]:
            self.assertFalse(self.denied(self.invoke("merge", command)), command)
        self.assertFalse(
            self.denied(
                self.invoke("merge", "gh pr merge 12 -R owner/repo", mode="default")
            )
        )

    def test_user_unknown_metadata_blocks_merge_only(self):
        """Given failed metadata / When merging / Then deny merge but allow unrelated work."""
        self.env["GH_FIXTURE_FAIL"] = "1"
        self.assertTrue(
            self.denied(self.invoke("merge", "gh pr merge 12 -R owner/repo"))
        )
        self.assertFalse(self.denied(self.invoke("merge", "git status")))

    def test_user_installs_guards_without_replacing_existing_hooks(self):
        """Given custom settings / When installed twice / Then policies merge once."""
        config = self.root / ".claude"
        config.mkdir()
        path = config / "settings.json"
        existing = {
            "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]},
            "enabledPlugins": {"custom@market": False},
        }
        mixed = {"type": "command", "command": "printf unrelated"}
        existing["hooks"]["PreToolUse"] = [
            {
                "matcher": "Bash",
                "hooks": [
                    mixed,
                    {
                        "type": "command",
                        "command": PYTHON,
                        "args": ["-E", "-s", str(HOOKS / "block-rm.py")],
                    },
                ],
            }
        ]
        unrelated = {
            "type": "command",
            "command": PYTHON,
            "args": ["-I", "/home/nonroot/.claude/hooks/safety-hook.py"],
        }
        existing["hooks"]["PreToolUse"][0]["hooks"].append(unrelated)
        path.write_text(json.dumps(existing))
        for _ in range(2):
            subprocess.run(
                [PYTHON, "-E", "-s", str(HOOKS / "configure-claude.py")],
                env=self.env,
                check=True,
            )
        data = json.loads(path.read_text())
        self.assertEqual(data["hooks"]["Stop"], existing["hooks"]["Stop"])
        self.assertEqual(data["enabledPlugins"], existing["enabledPlugins"])
        self.assertIn(mixed, data["hooks"]["PreToolUse"][0]["hooks"])
        self.assertIn(unrelated, data["hooks"]["PreToolUse"][0]["hooks"])
        self.assertEqual(len(data["hooks"]["PreToolUse"]), 4)
        self.assertEqual(len(data["hooks"]["UserPromptSubmit"]), 1)
        for event in ("PreToolUse", "UserPromptSubmit"):
            for group in data["hooks"][event]:
                for hook in group["hooks"]:
                    if hook.get("args", [""])[-1].startswith(str(HOOKS) + "/"):
                        self.assertEqual(hook["onFailure"], "block")

    def test_user_opaque_merge_forms_fail_closed(self):
        """Given alternate API syntax / When merging / Then ambiguous targets are denied."""
        for command in [
            "gh --repo owner/repo pr merge 12",
            "gh api --method=PUT https://api.github.com/repos/owner/repo/pulls/12/merge",
            "gh api -XPUT repos/owner/repo/pulls/12/merge",
            "gh api -X GET -X PUT repos/owner/repo/pulls/12/merge",
            "gh api graphql -fquery=@payload.graphql",
            "GH_REPO=other/repo gh pr merge 12",
        ]:
            self.assertTrue(self.denied(self.invoke("merge", command)), command)

    def test_user_trash_alternative_preserves_recoverable_content(self):
        """Given an owned file / When trashed / Then the original content can be restored."""
        home = self.root
        saved = home / "data/Trash/files"
        if sys.platform == "darwin":
            # Changing HOME alone still sends files on the startup volume to the user's Trash.
            home = self.root / "trash-home"
            home.mkdir()
            image = self.root / "trash.dmg"
            subprocess.run(
                ["hdiutil", "create", "-quiet", "-size", "32m", "-fs", "HFS+", image],
                check=True,
            )
            subprocess.run(
                ["hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", home, image],
                check=True,
            )
            self.addCleanup(subprocess.run, ["hdiutil", "detach", "-quiet", home], check=True)
            self.assertTrue(home.is_mount())
            saved = home / ".Trashes" / str(os.getuid())

        items = [home / name for name in ("owned-file", "worker.py", "old file.sh")]
        for item in items:
            item.write_text("recoverable marker")
        env = {**self.env, "HOME": str(home), "XDG_DATA_HOME": str(home / "data")}
        subprocess.run([*TRASH_COMMAND, *items], env=env, check=True, timeout=20)
        for item in items:
            self.assertFalse(item.exists())
            self.assertEqual((saved / item.name).read_text(), "recoverable marker")

    def test_user_pushes_use_prs_without_force(self):
        """Given a push / When it targets protected refs or forces / Then it is denied."""
        for command in [
            "git push origin main",
            "git push origin HEAD:refs/heads/master",
            "git push --tags origin main",
            "git push origin",
            "git push --all origin",
            'branch=main; git push origin "$branch"',
            'git push origin "$(printf main)"',
            'git push origin "`printf main`"',
        ]:
            self.assertTrue(self.denied(self.invoke("pre", command)), command)
        subprocess.run(
            ["git", "symbolic-ref", "HEAD", "refs/heads/feature"],
            cwd=self.root,
            check=True,
        )
        self.assertTrue(self.denied(self.invoke("pre", "git push --branches origin")))
        self.assertTrue(self.denied(self.invoke("pre", "git push origin")))
        self.assertTrue(
            self.denied(
                self.invoke("pre", "cd another-repo && git push origin feature")
            )
        )
        for command in [
            "git push -u origin feature",
            "git push -f origin feature",
            "git push --force-with-lease origin feature",
            "git push origin HEAD:refs/heads/new-feature",
            "echo 'git push origin main'",
            "git status",
        ]:
            self.assertFalse(self.denied(self.invoke("pre", command)), command)

    def push_directory_fixture(self):
        """Mock read-only Git metadata; push commands are never executed."""
        checkout = self.root / "worktree with spaces"
        checkout.mkdir()
        self.env["GIT_FIXTURE_CWD"] = str(checkout)
        self.env["GH_FIXTURE_CWD"] = str(checkout)
        git = self.root / "bin/git"
        git.write_text("""#!/usr/bin/python3 -I
import os,sys
args=sys.argv[1:]
selected = os.getcwd() == os.environ["GIT_FIXTURE_CWD"]
if args == ["remote", "get-url", "--push", "--all", "origin"]:
 print("https://github.com/" + ("other/repo" if selected else "owner/repo") + ".git")
elif args == ["config", "--get-all", "remote.origin.push"]:
 mapping = os.environ.get("GIT_FIXTURE_MAPPING", "") if selected else "refs/heads/topic:refs/heads/main"
 if mapping: print(mapping)
 else: sys.exit(1)
elif args == ["symbolic-ref", "--short", "HEAD"]:
 print(os.environ.get("GIT_FIXTURE_HEAD", "topic") if selected else "main")
else: sys.exit("Unsupported fixture operation: " + repr(args))
""")
        git.chmod(0o755)
        return checkout

    def test_user_push_directory_options_select_the_effective_worktree(self):
        """Given literal -C forms / When pushing HEAD / Then remote, config and HEAD use that directory."""
        checkout = self.push_directory_fixture()
        (checkout / "child").mkdir()
        (checkout / "push").symlink_to(checkout, target_is_directory=True)
        (self.root / "link").symlink_to(checkout / "child", target_is_directory=True)
        prefixes = [
            f"git -C {shlex.quote(str(checkout))}",
            f"git -C{shlex.quote(str(checkout))}",
            f"git -C {shlex.quote(checkout.name)}",
            f"git -C '' -C {shlex.quote(checkout.name)} -C ''",
            f"git -C {shlex.quote(checkout.name)} -C child -C ..",
            f"git -C {shlex.quote(checkout.name)} -C push",
            f"git -C {shlex.quote(checkout.name)} -C{shlex.quote(str(checkout))}",
            "git -C link/..",
        ]
        for prefix in prefixes:
            with self.subTest(prefix=prefix):
                self.assertEqual(self.invoke("pre", prefix + " push origin HEAD"), {})
        self.assertEqual(
            self.invoke("pre", "git -C '' push origin HEAD", cwd=str(checkout)), {}
        )

    def test_user_push_directory_preserves_target_protection_and_push_mapping(self):
        """Given a selected worktree / When checking pushes / Then its metadata and existing policy apply."""
        checkout = self.push_directory_fixture()
        prefix = f"git -C {shlex.quote(str(checkout))} push"
        for target in ("feature", "main", "prod", "custom-protected"):
            for args in (
                f"origin HEAD:refs/heads/{target}",
                f"--force origin HEAD:refs/heads/{target}",
                f"origin +HEAD:refs/heads/{target}",
                f"--delete origin {target}",
                f"origin :refs/heads/{target}",
            ):
                with self.subTest(args=args):
                    result = self.invoke("pre", f"{prefix} {args}")
                    self.assertTrue(self.denied(result), result)
                    self.assertIn(
                        f"受保护分支 {target}",
                        result["hookSpecificOutput"]["permissionDecisionReason"],
                    )
        for args in (
            "-u origin topic",
            "--force origin topic",
            "--force-with-lease origin topic",
            "--delete origin topic",
            "origin :refs/heads/topic",
        ):
            with self.subTest(args=args):
                self.assertEqual(self.invoke("pre", f"{prefix} {args}"), {})
        self.env["GIT_FIXTURE_HEAD"] = "prod"
        self.assertTrue(self.denied(self.invoke("pre", prefix + " origin HEAD")))
        self.env["GIT_FIXTURE_MAPPING"] = "refs/heads/topic:refs/heads/main"
        result = self.invoke("pre", prefix + " origin topic")
        self.assertIn(
            "configured push mappings",
            result["hookSpecificOutput"]["permissionDecisionReason"],
        )
        self.assertEqual(
            self.invoke("pre", prefix + " origin HEAD:refs/heads/topic"), {}
        )

    def test_user_push_directory_rejects_unsupported_or_dynamic_context(self):
        """Given unresolved directory context / When checked / Then the new prefix stays fail-closed."""
        checkout = self.push_directory_fixture()
        (self.root / "file").write_text("not a directory")
        for prefix in (
            "git -C",
            "git -C missing -C ..",
            "git -C file",
            "git -C '$WORKTREE'",
            "git -C '~'",
            "git -C 'worktree*'",
            "git -C 'worktree{a,b}'",
            "git --unknown -C .",
            "git -c key=value -C .",
            "git -C . --git-dir .git",
            "git -C . --work-tree .",
        ):
            with self.subTest(prefix=prefix):
                self.assertTrue(
                    self.denied(self.invoke("pre", prefix + " push origin topic"))
                )
        command = f"git -C {shlex.quote(str(checkout))} push origin topic"
        for text in (
            "cd elsewhere && " + command,
            "pushd elsewhere; " + command,
            "export NAME=value; " + command,
            "true && " + command,
            "env -C elsewhere " + command,
            "NAME=value " + command,
            command + " > output",
            command.replace(shlex.quote(str(checkout)), '"$WORKTREE"'),
        ):
            with self.subTest(command=text):
                self.assertTrue(self.denied(self.invoke("pre", text)))

    def test_user_configured_push_mapping_cannot_hide_protected_destination(self):
        """Given a source-only ref mapped to main / When pushed / Then require an explicit destination."""
        subprocess.run(
            [
                "git",
                "config",
                "remote.origin.push",
                "refs/heads/feature:refs/heads/main",
            ],
            cwd=self.root,
            check=True,
        )
        self.assertTrue(self.denied(self.invoke("pre", "git push origin feature")))
        self.assertFalse(
            self.denied(
                self.invoke("pre", "git push origin feature:refs/heads/feature")
            )
        )

    def test_user_push_and_merge_share_target_branch_protection(self):
        """Given default, common, or GitHub-protected refs / When written / Then use an authorized PR."""
        for branch in (
            "trunk",
            "main",
            "master",
            "prod",
            "production",
            "release/2026",
            "stable/1",
            "custom-protected",
        ):
            with self.subTest(branch=branch):
                self.assertTrue(
                    self.denied(
                        self.invoke("pre", f"git push origin HEAD:refs/heads/{branch}")
                    )
                )
        for number in (7, 8):
            command = f"gh pr merge {number} -R owner/repo"
            self.assertTrue(self.denied(self.invoke("merge", command)), command)
            self.prompt(f"允许合并 PR #{number}")
            self.assertFalse(self.denied(self.invoke("merge", command)), command)
        self.assertFalse(
            self.denied(self.invoke("pre", "git push --force origin feature"))
        )

    def test_user_development_and_staging_names_are_not_protected_by_default(self):
        """Given an ordinary dev or staging branch / When pushed / Then the name alone does not block it."""
        for branch in ("dev", "dev/work", "develop", "development", "staging"):
            with self.subTest(branch=branch):
                self.assertFalse(
                    self.denied(
                        self.invoke("pre", f"git push origin HEAD:refs/heads/{branch}")
                    )
                )
        self.env["GH_FIXTURE_DEFAULT"] = "staging"
        self.assertTrue(
            self.denied(self.invoke("pre", "git push origin HEAD:refs/heads/staging"))
        )
        self.env.pop("GH_FIXTURE_DEFAULT")
        self.env["GH_FIXTURE_PROTECTED"] = "develop"
        self.assertTrue(
            self.denied(self.invoke("pre", "git push origin HEAD:refs/heads/develop"))
        )

    def test_user_every_remote_push_destination_is_protected(self):
        """Given two push URLs / When one protects the target / Then no push is allowed."""
        subprocess.run(
            [
                "git",
                "remote",
                "set-url",
                "--add",
                "--push",
                "origin",
                "https://github.com/owner/repo.git",
            ],
            cwd=self.root,
            check=True,
        )
        subprocess.run(
            [
                "git",
                "remote",
                "set-url",
                "--add",
                "--push",
                "origin",
                "https://github.com/other/repo.git",
            ],
            cwd=self.root,
            check=True,
        )
        self.assertTrue(self.denied(self.invoke("pre", "git push origin feature")))

    def test_user_dev_servers_need_tmux(self):
        """Given a dev server / When outside tmux / Then require a tmux launch."""
        self.env.pop("TMUX", None)
        for command in [
            "npm run dev",
            "pnpm dev",
            "next dev",
            "uvicorn app:app",
            "fastapi run app.py",
            "npx serve .",
            "bunx serve .",
        ]:
            self.assertTrue(self.denied(self.invoke("pre", command)), command)
        for command in [
            "echo 'npm run dev'",
            "npm test",
            "vite build",
            "uvicorn --help",
            "tmux new-session -d -s dev 'npm run dev'",
        ]:
            self.assertFalse(self.denied(self.invoke("pre", command)), command)
        self.env["TMUX"] = "/tmp/tmux-fixture,1,0"
        self.assertFalse(self.denied(self.invoke("pre", "npm run dev")))

    def test_user_edit_diagnostics_preserve_status_and_complete_output(self):
        """Given a Python edit / When lint fails / Then complete diagnostics reach the agent."""
        file = self.root / "edited file.py"
        file.write_text("import os\n")
        result = self.invoke(
            "post",
            hook_event_name="PostToolUse",
            tool_name="Edit",
            tool_input={"file_path": str(file)},
        )
        context = result["hookSpecificOutput"]["additionalContext"]
        self.assertIn("exit 1", context)
        self.assertIn("F401", context)
        self.assertIn("edited file.py", context)
        file.write_text("print('valid')\n")
        self.assertEqual(
            self.invoke(
                "post",
                hook_event_name="PostToolUse",
                tool_name="Write",
                tool_input={"file_path": str(file)},
            ),
            {},
        )
        self.assertEqual(
            self.invoke(
                "post",
                hook_event_name="PostToolUse",
                tool_name="Edit",
                tool_input={"file_path": str(self.root / "file.txt")},
            ),
            {},
        )

    def test_user_previous_registration_is_replaced_by_independent_script(self):
        """Given the previous managed registration / When configured / Then disabled hooks do not survive migration."""
        directory = self.root / "config"
        directory.mkdir()
        path = directory / "settings.json"
        unrelated = {"type": "command", "command": "printf unrelated"}
        path.write_text(
            json.dumps(
                {
                    "hooks": {
                        "PreToolUse": [
                            {
                                "matcher": "Bash",
                                "hooks": [
                                    unrelated,
                                    {
                                        "type": "command",
                                        "command": "sh",
                                        "args": [str(HOOKS / "post-edit-check.sh")],
                                    },
                                ],
                            }
                        ]
                    }
                }
            )
        )
        subprocess.run(
            [
                PYTHON,
                "-E",
                "-s",
                str(HOOKS / "configure-claude.py"),
                "--disable",
                "post-edit-check",
            ],
            env={**self.env, "CLAUDE_CONFIG_DIR": str(directory)},
            check=True,
        )
        hooks = [
            hook
            for groups in json.loads(path.read_text())["hooks"].values()
            for group in groups
            for hook in group["hooks"]
        ]
        self.assertIn(unrelated, hooks)
        self.assertFalse(
            any(
                str(HOOKS / "post-edit-check.sh") in hook.get("args", [])
                for hook in hooks
            )
        )
        self.assertFalse(
            any(
                str(HOOKS / "post-edit-check.py") in hook.get("args", [])
                for hook in hooks
            )
        )

    def test_user_hook_checkout_path_is_not_shell_syntax(self):
        """Given a copied checkout with spaces and punctuation / When registered / Then the exact script runs."""
        import shutil

        directory = self.root / "copied hooks;literal"
        shutil.copytree(HOOKS, directory)
        config = self.root / "copy-config"
        env = {**self.env, "CLAUDE_CONFIG_DIR": str(config)}
        subprocess.run(
            [PYTHON, "-E", "-s", str(directory / "configure-claude.py")],
            env=env,
            check=True,
        )
        data = json.loads((config / "settings.json").read_text())
        hook = next(
            hook
            for group in data["hooks"]["PreToolUse"]
            for hook in group["hooks"]
            if str(directory / "block-rm.py") in hook.get("args", [])
        )
        payload = {"tool_name": "Bash", "tool_input": {"command": "rm file"}}
        result = subprocess.run(
            [hook["command"], *hook["args"]],
            input=json.dumps(payload),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.denied(json.loads(result.stdout)))

    def test_user_context_mode_mcp_tools_cannot_bypass_safety_hooks(self):
        """Given context-mode execution tools / When guarded commands run / Then policies enforce and unknown tools fail closed."""
        import re

        ctx_exec = "mcp__plugin_context-mode_context-mode__ctx_execute"
        ctx_exec_file = "mcp__plugin_context-mode_context-mode__ctx_execute_file"
        ctx_batch = "mcp__plugin_context-mode_context-mode__ctx_batch"
        ctx_batch_exec = "mcp__plugin_context-mode_context-mode__ctx_batch_execute"

        for tool in (ctx_exec, ctx_exec_file):
            for language in ("shell", "bash"):
                with self.subTest(tool=tool, language=language):
                    self.assertTrue(
                        self.denied(
                            self.invoke(
                                "pre",
                                tool_name=tool,
                                tool_input={"language": language, "code": "rm -rf work"},
                            )
                        )
                    )
                    self.assertTrue(
                        self.denied(
                            self.invoke(
                                "pre",
                                tool_name=tool,
                                tool_input={
                                    "language": language,
                                    "code": "git push origin main",
                                },
                            )
                        )
                    )
                    self.assertTrue(
                        self.denied(
                            self.invoke(
                                "merge",
                                tool_name=tool,
                                tool_input={
                                    "language": language,
                                    "code": "gh pr merge 12 -R owner/repo --squash",
                                },
                            )
                        )
                    )
                    self.assertTrue(
                        self.denied(
                            self.invoke(
                                "pre",
                                tool_name=tool,
                                tool_input={"language": language, "code": "vite dev"},
                            )
                        )
                    )
                    self.assertFalse(
                        self.denied(
                            self.invoke(
                                "pre",
                                tool_name=tool,
                                tool_input={"language": language, "code": "git status"},
                            )
                        )
                    )

        # Multiline cd/pushd before gh pr merge must fail closed even when PR #12 is granted in cwd.
        self.prompt("允许合并 PR #12")
        self.assertTrue(
            self.denied(
                self.invoke(
                    "merge",
                    command="true\ncd /tmp\ngh pr merge 12",
                )
            )
        )
        self.assertTrue(
            self.denied(
                self.invoke(
                    "merge",
                    tool_name=ctx_exec,
                    tool_input={
                        "language": "shell",
                        "code": "true\ncd /tmp\ngh pr merge 12",
                    },
                )
            )
        )

        self.assertFalse(
            self.denied(
                self.invoke(
                    "pre",
                    tool_name=ctx_exec,
                    tool_input={"language": "python", "code": "print(1 + 1)"},
                )
            )
        )
        self.assertTrue(
            self.denied(
                self.invoke(
                    "pre",
                    tool_name=ctx_exec,
                    tool_input={"language": "powershell", "code": "Remove-Item x"},
                )
            )
        )
        self.assertTrue(
            self.denied(
                self.invoke(
                    "pre",
                    tool_name="mcp__plugin_context-mode_context-mode__ctx_unknown",
                    tool_input={"code": "git status"},
                )
            )
        )
        for batch_tool, cmds in (
            (ctx_batch, ["git status", "rm -rf work"]),
            (ctx_batch_exec, [{"label": "s", "command": "git status"}, {"label": "d", "command": "rm -rf work"}]),
        ):
            self.assertTrue(
                self.denied(
                    self.invoke(
                        "pre",
                        tool_name=batch_tool,
                        tool_input={"commands": cmds, "queries": ["status"]},
                    )
                ),
                batch_tool,
            )
        self.assertTrue(
            self.denied(
                self.invoke(
                    "pre",
                    tool_name=ctx_batch,
                    tool_input={
                        "commands": ["git status", "git push origin main"],
                        "queries": ["push"],
                    },
                )
            )
        )
        self.assertFalse(
            self.denied(
                self.invoke(
                    "pre",
                    tool_name=ctx_batch,
                    tool_input={
                        "commands": ["git status", "git log -n 1"],
                        "queries": ["log"],
                    },
                )
            )
        )

        # configure-claude.py must register matchers covering Bash and all context-mode execution tools.
        config = self.root / "matcher-config"
        subprocess.run(
            [PYTHON, "-E", "-s", str(HOOKS / "configure-claude.py")],
            env={**self.env, "CLAUDE_CONFIG_DIR": str(config)},
            check=True,
        )
        pre_groups = json.loads((config / "settings.json").read_text())["hooks"][
            "PreToolUse"
        ]
        for group in pre_groups:
            matcher = group["matcher"]
            for candidate in ("Bash", ctx_exec, ctx_exec_file, ctx_batch, ctx_batch_exec):
                self.assertIsNotNone(re.search(matcher, candidate), (matcher, candidate))

    def test_user_can_disable_one_role_without_disabling_other_guards(self):
        """Given independent hooks / When a role is disabled / Then other roles stay enabled."""
        env = {**self.env, "CLAUDE_CONFIG_DIR": str(self.root / "config")}
        command = [PYTHON, "-E", "-s", str(HOOKS / "configure-claude.py")]
        result = subprocess.run(
            [*command, "--disable", "require-tmux", "post-edit-check"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        path = Path(env["CLAUDE_CONFIG_DIR"]) / "settings.json"
        disabled = path.read_bytes()
        subprocess.run(command, env=env, check=True)
        self.assertEqual(path.read_bytes(), disabled)
        groups = json.loads(path.read_text())["hooks"]["PreToolUse"]
        scripts = {Path(group["hooks"][0]["args"][-1]).name for group in groups}
        self.assertEqual(scripts, {"block-rm.py", "protected-branches.py"})
        subprocess.run([*command, "--enable", "require-tmux"], env=env, check=True)
        groups = json.loads(path.read_text())["hooks"]["PreToolUse"]
        scripts = {Path(group["hooks"][0]["args"][-1]).name for group in groups}
        self.assertIn("require-tmux.py", scripts)
        self.assertNotIn("post-edit-check.py", scripts)


if __name__ == "__main__":
    unittest.main()
