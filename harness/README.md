# Safety hooks

[Install the hooks](../README.md#safety-hooks) for Claude Code, Pi, Alma, or dsh. Rerun the installer and restart the agent after updating the checkout to refresh event registrations.

## Cleanup in Alma

Some Alma versions tell the agent only that a tool call was canceled. The local `chat.system.transform` hook reminds the agent to use `trash-put -- <paths>` (or `trash <paths>` if unavailable) for authorized cleanup and verify the result. Blocking `rm` does not change permissions. The hook never rewrites or runs the command.

The adapter appends the reminder once per prompt without logging the prompt or sending it over the network. It leaves the prompt unchanged if it is blank or the encoded response would exceed Alma’s 1 MiB limit. Alma skips this hook in isolated threads.

## Branch permissions

The hooks protect the repository’s default branch, branches that match the [configured patterns](../hooks/protected-branches.json), and branches GitHub marks as protected.

Send one plain-text instruction per message. You can use `推送` or `push`, with or without `允许`. Pi accepts interactive input only.

| Message | Push destination |
| --- | --- |
| `允许推送 master 分支` | `master` at the workspace’s `origin` push URL |
| `推送 main 分支 到 fork` | `main` at the workspace’s `fork` push URL |
| `推送 release/v2 分支 到 owner/repo` | `release/v2` in `github.com/owner/repo` |

A grant lets the agent run a separate Git command. The hook does not run Git. For example, after you authorize `main` on `fork`, the agent can run:

```sh
git -C /work/repo push fork main:refs/heads/main
```

The hook resolves `fork` in `/work/repo`. If that checkout points `fork` at another repository, the grant does not apply. The Git host, repository, and case-sensitive branch name must match.

Each command can update one protected branch at one destination. A grant excludes force pushes, deletions, and bulk updates. GitHub still enforces its branch rules. [Revoke grants in the originating session](../README.md#authorize-a-protected-push).

In Claude Code’s `bypassPermissions` mode, send `允许合并 PR #12` to authorize a separate merge into a protected branch. The other adapters block recognized PR merges.

## Custom adapters

Run [policy-cli.py](policy-cli.py) once per event. Use a Python environment with the parser dependencies from [the installer](install.py). Pass one JSON object on stdin and read one JSON decision from stdout.

Use the workspace directory as `cwd`. Take the session ID from the host and prefix it with the adapter name. Use the same ID for both events. Never take the session ID or message source from tool arguments.

1. Forward a standalone user message as `user_prompt`. Set `source` to `user` only when the host identifies the sender as a user.

   ```json
   {"event":"user_prompt","source":"user","session_id":"editor:42","cwd":"/work/repo","input":{"text":"推送 release 分支"}}
   ```

   An `allow` decision lets the message through. It does not confirm that the text granted permission.

2. Before running a command, submit the actual tool call as `pre_tool`.

   ```json
   {"event":"pre_tool","session_id":"editor:42","cwd":"/work/repo","tool":"bash","input":{"command":"git push origin release"}}
   ```

   Run the command only if this call returns `{"decision":"allow"}`. On `deny`, show the user the `reason` and leave the command unexecuted.

Some hosts flatten attachments or forward automated input as plain text. If the adapter cannot identify a trusted user message, skip the prompt event and keep checking tool calls.

The hooks use `tree-sitter-bash` to inspect shell commands. They do not isolate scripts run through interpreters such as `python3 -c` or `node -e`, or handle every shell dialect.
