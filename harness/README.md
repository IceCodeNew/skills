# Safety hooks

[Install the hooks](../README.md#safety-hooks) for Claude Code, Pi, Alma, or dsh. Rerun the installer and restart the agent after updating the checkout.

## Branch permissions & merges

Hooks protect the default branch, [configured patterns](../hooks/protected-branches.json), and GitHub-protected branches. Send one standalone plain-text message (`推送`/`push`, optionally prefixed with `允许`; Pi requires interactive input):

| Message | Push destination |
| --- | --- |
| `允许推送 master 分支` | `master` at `origin` |
| `推送 main 分支 到 fork` | `main` at `fork` |
| `推送 release/v2 分支 到 owner/repo` | `release/v2` in `github.com/owner/repo` |

Grants match exact Git host, repository, and case-sensitive branch name, cover one branch per push, and exclude force pushes, deletions, and bulk updates. [Revoke in the originating session](../README.md#authorize-a-protected-push).

In Claude Code’s `bypassPermissions` mode, `允许合并 PR #12` authorizes a separate merge into a protected branch **in the current repository only**; cross-repo merges and other adapters defer merging to the user.

## Offline & post-edit behavior

- **Alma**: resolves the workspace API lazily only when Git/gh checks need it; local checks (`rm`, `tmux`, absolute-path edits) work offline, while unresolved push targets are blocked rather than falling back to the hook process directory. Oversized edit diagnostics keep the original edit result.
- **Post-edit checks**: report linter failures and `oxlint` warnings as diagnostics; `dsh` shares a 30s budget across multi-file patches to preserve earlier diagnostics before its 35s timeout.

## Custom adapters

Run [policy-cli.py](policy-cli.py) once per event with the parser dependencies from [install.py](install.py). Pass one JSON object on stdin (`cwd`, adapter-prefixed `session_id`, never from tool args) and read one JSON decision from stdout:

1. `user_prompt` (only when the host verifies the sender is a user): `{"event":"user_prompt","source":"user","session_id":"editor:42","cwd":"/work/repo","input":{"text":"推送 release 分支"}}`. Skip if sender identity is untrusted.
2. `pre_tool`: `{"event":"pre_tool","session_id":"editor:42","cwd":"/work/repo","tool":"bash","input":{"command":"git push origin release"}}`. Execute only on `{"decision":"allow"}`; on `deny`, show `reason`.

Command inspection uses `tree-sitter-bash` and does not sandbox interpreter scripts (`python3 -c`, `node -e`) or every shell dialect.
