---
name: safety-hooks
description: "Provides fail-closed safety hooks for shell execution, protected Git branches, development servers, and post-edit diagnostics across Claude and portable harnesses. Use when installing or adapting repository safety hooks. Not for project-specific routing, CCR profile management, or host configuration."
when_to_use: "safety hooks, shell safety, rm guard, protected branches, PR merge guard, tmux dev server, post-edit diagnostics, Claude hooks, portable policy adapter, Pi extension, 安全 hooks, 删除保护, 受保护分支"
dispatch_intent: "Install or adapt the self-contained safety policies and their Claude, portable, or Pi adapters while preserving fail-closed behavior"
---

# Safety hooks

This skill packages reusable safety policies for shell execution, Git writes, GitHub merge requests, development servers, and edit diagnostics. The files under `scripts/` are self-contained. They can be copied with the skill directory and do not depend on the source project's router, CCR profiles, README, or Docker image.

## Use cases

Use these hooks when a harness needs to enforce one or more of the following policies.

- Block `rm` and require recoverable deletion through the platform trash command.
- Keep development servers in a real tmux session.
- Protect default, common protected, and GitHub-protected branches from direct pushes.
- Require explicit Claude session authorization for merges into protected branches.
- Reject opaque shell wrappers, dynamic interpreters, unsafe `xargs` targets, ambiguous GitHub requests, and unverifiable container commands.
- Run bounded file-local diagnostics after edits.

The policies preserve safe read-only work and registered compatibility cases such as the approved Docker cleanup form. High-risk inputs that cannot be inspected are denied.

## Files

- `_hook_common.py` contains shell extraction, parsing, wrapper handling, risk classification, GitHub request checks, and the Claude hook protocol.
- `block-rm.py` denies shell `rm` at every permission mode and includes the platform-specific recovery hint.
- `require-tmux.py` denies recognized development servers outside a real tmux process.
- `protected-branches.py` protects pushes and Claude-authorized PR merges. It stores scoped authorization under the user's state directory with a per-session lock.
- `protected-branches.json` lists branch-name patterns that are protected by default.
- `post-edit-check.py` reports bounded diagnostics for Python, TypeScript/JavaScript, Rust, and Go files when the corresponding local tool is installed.
- `configure-claude.py` installs independent Claude hooks while preserving unrelated hooks and each role's enable or disable setting.
- `policy-cli.py` exposes the portable structured event boundary.
- `pi-safety.ts` is a Pi extension that calls `policy-cli.py` without a shell and preserves Pi tool-result fields when appending diagnostics.

## Dependencies

The Python scripts require Python 3.10 or newer and the `bashlex` package. `configure-claude.py` uses the interpreter that invokes it for the registered hook commands. `post-edit-check.py` uses local `ruff`, `oxlint`, `rustfmt`, or `gofmt` when available and reports a skipped check when a tool is absent. It never downloads a package.

The Pi adapter requires a Pi installation that provides `@earendil-works/pi-coding-agent`, Node or the TypeScript runtime supported by that Pi version, and the adjacent `policy-cli.py` file. The adapter launches Python with `-E -s`, passes JSON over stdin, uses a 25-second timeout, and denies startup, timeout, invalid JSON, invalid result, or non-zero exit failures.

## Claude installation and invocation

From a checkout containing this skill, install the default Claude registrations with the Python interpreter that has `bashlex` installed.

```bash
python3 -E -s safety-hooks/scripts/configure-claude.py
```

Set `CLAUDE_CONFIG_DIR` to configure a different Claude settings directory. Roles are independent and can be disabled or re-enabled without replacing unrelated settings or hooks.

```bash
python3 -E -s safety-hooks/scripts/configure-claude.py --disable require-tmux post-edit-check
python3 -E -s safety-hooks/scripts/configure-claude.py --enable require-tmux
```

The registered scripts read the Claude hook JSON object from stdin and write the Claude hook result to stdout. `block-rm`, `require-tmux`, and `protected-branches` use `PreToolUse`. `protected-branches` also records exact human `UserPromptSubmit` authorization phrases. `post-edit-check` uses `PostToolUse` for `Write` and `Edit`. Every command hook is registered with `onFailure: block`.

## Portable harness boundary

Call `policy-cli.py` with one JSON event on stdin. It accepts `pre_tool` for `bash` and `post_edit` for `edit` or `write`.

```json
{
  "event": "pre_tool",
  "tool": "bash",
  "input": {"command": "rm -- example"},
  "cwd": "/path/to/repository"
}
```

The output is one of the following shapes.

```json
{"decision": "allow"}
{"decision": "deny", "reason": "..."}
{"decision": "diagnostic", "message": "..."}
```

The host must turn `deny` into a real execution block and display `diagnostic` to the agent. Printing the JSON without enforcing it does not provide a safety boundary.

The portable adapter does not read Claude merge authorization state. It also does not trust an event-provided `environment.TMUX`, `session_id`, or `permission_mode`. `require-tmux` reads the actual environment of the process running `policy-cli.py`. PR merges, GitHub REST or GraphQL mutations, and equivalent `curl` or `wget` merge requests remain denied through this generic entrypoint.

## Pi boundary

Load the extension from the skill checkout in Pi.

```bash
pi -e "$PWD/safety-hooks/scripts/pi-safety.ts"
```

The `tool_call` handler checks Bash calls before execution. The `tool_result` handler checks edit and write results and appends a diagnostic while preserving structured content, details, error status, and usage fields. Pi does not implement Claude's `UserPromptSubmit` authorization flow, so protected PR merges stay denied when they reach the portable policy boundary.

## Safety invariants

The policies fail closed when shell syntax, tool fields, wrapper arguments, interpreter input, request bodies, redirects, Git context, GitHub metadata, or merge targets cannot be inspected. Dynamic shell commands, unsafe nested execution, unknown `xargs` targets, unregistered container forms, and opaque GitHub requests are denied. A metadata failure denies the protected operation while unrelated work remains available.

Deletion guidance is platform-specific and does not trust the user's `PATH`.

- macOS uses `/usr/bin/trash <path>`.
- Linux uses `trash-put -- <path>`.

The branch policy checks all push destinations, rejects protected targets and ambiguous push mappings, and requires a separate literal command for a push. Claude merge authorization is scoped to the session, repository, host, and PR number. Revocation works without GitHub metadata. Portable and Pi entrypoints do not inherit that Claude-only authorization.

## Tests

Run the Python intent and regression suite from the repository root.

```bash
python3 -E -s safety-hooks/tests/test-safety-hooks.py
```

Run the Pi result-field regression with the TypeScript runner available in the Pi environment.

```bash
bun run safety-hooks/tests/test-pi-safety.ts
```

Python compilation, optional `ruff` checks, and `git diff --check` are useful release checks. Tests use real local subprocesses and temporary Git repositories. They keep fail-closed assertions for rm, xargs, Docker, cp/mv, trash, Git/GitHub, context-mode, portable, Claude, and Pi boundaries.
