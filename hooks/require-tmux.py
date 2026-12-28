"""Keep development servers inside tmux sessions."""

import os
from pathlib import Path

from _hook_common import (
    DIRECT_DEV_SERVERS,
    NPX_RUNNERS,
    PKG_BOOL_FLAGS_BY_RUNNER,
    PKG_EXEC_SUBCOMMANDS,
    PKG_RUN_SUBCOMMANDS,
    PKG_RUNNERS,
    PKG_VALUE_FLAGS_BY_RUNNER,
    PNPM_BUILTIN_SUBCOMMANDS,
    canonical_pkg_runner,
    commands,
    deny,
    pkg_exec_option_flags,
    pnpm_candidate_subcommands,
    run,
    shell_texts,
    step_pkg_option,
)

DEV_ACTIONS = {"dev", "start", "serve"}
NPM_RESTART_ACTIONS = {"restart", "res", "rest", "resta", "restar"}
PKG_INSTALL_SUBCOMMANDS = {"install", "i", "add", "remove", "rm", "uninstall", "un", "update", "up"}
PKG_NON_DEV_SUBCOMMANDS = {
    *PKG_INSTALL_SUBCOMMANDS,
    "test", "t", "tst", "build", "lint", "typecheck", "check", "ci", "pack",
    "publish", "info", "view", "list", "ls", "why", "outdated", "audit", "init", "create",
}
NPX_SERVERS = {"vite", "serve", "http-server", "next", "nuxt", "astro"}
HELP_FLAGS = {"--help", "--version"}
VITE_VALUE_FLAGS = {"-c", "--config", "--base", "-l", "--logLevel", "-m", "--mode", "--host", "--port", "--outDir"}


def _pkg_bin_name(token):
    name = Path(token).name
    if not name.startswith("@") and "@" in name:
        return name.split("@", 1)[0]
    return name


def _skip_flags(args, value_flags):
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            return args[index + 1 :]
        index += 2 if flag in value_flags else 1
    return args[index:]


def _is_npx_dev_server(args, runner="npx", sub=None):
    runner = canonical_pkg_runner(runner)
    value_flags, bool_flags = pkg_exec_option_flags(runner, sub)
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            index += 1
            break
        next_word = args[index + 1] if index + 1 < len(args) else None
        step, matched = step_pkg_option(runner, flag, next_word, value_flags, bool_flags)
        if matched:
            index += step
            continue
        # Unknown leading flag (e.g. `--some-opt /tmp/c`): fall back to checking any remaining server name.
        return any(_pkg_bin_name(tok) in NPX_SERVERS for tok in args[index + 1 :]) and not any(tok in HELP_FLAGS for tok in args)
    rest = args[index:]
    if not rest:
        return False
    target, target_args = _pkg_bin_name(rest[0]), rest[1:]
    if target not in NPX_SERVERS or any(arg in HELP_FLAGS for arg in target_args):
        return False
    if target in {"serve", "http-server"}:
        return True
    return _is_dev_server([target, *target_args])


def _is_pkg_run_dev_server(exe, args):
    runner = canonical_pkg_runner(exe)
    value_flags = PKG_VALUE_FLAGS_BY_RUNNER.get(runner, set())
    bool_flags = PKG_BOOL_FLAGS_BY_RUNNER.get(runner, set())
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            index += 1
            break
        next_word = args[index + 1] if index + 1 < len(args) else None
        step, matched = step_pkg_option(runner, flag, next_word, value_flags, bool_flags)
        if matched:
            index += step
            continue
        # Unknown option inside `npm run` (e.g. `--unknown /tmp/c dev`): inspect non-flag args before `--`.
        sep = next((pos for pos in range(index + 1, len(args)) if args[pos] == "--"), len(args))
        tail = [tok for tok in args[index + 1 : sep] if not tok.startswith("-")]
        return any(tok in DEV_ACTIONS for tok in tail)
    return bool(index < len(args) and args[index] in DEV_ACTIONS)


_PNPM_POS_GT0_DEV_TARGETS = {
    "run", "exec", "dlx", "recursive", "multi", "m", "with", "dev", "start",
    *DIRECT_DEV_SERVERS, "uvicorn", "http-server",
}


def _is_pnpm_dev_server(args):
    cands = pnpm_candidate_subcommands(args, 0, is_word_tuple=False)
    if len(cands) == 1 and args[cands[0]] in PKG_NON_DEV_SUBCOMMANDS:
        return False
    first_is_install = bool(cands) and args[cands[0]] in PKG_INSTALL_SUBCOMMANDS
    for pos, cand_idx in enumerate(cands):
        rest = args[cand_idx:]
        if not rest:
            continue
        if pos > 0 and first_is_install and rest[0] not in _PNPM_POS_GT0_DEV_TARGETS:
            continue
        if rest[0] in {"recursive", "multi", "m"} and _is_pnpm_dev_server(rest[1:]):
            return True
        if rest[0] == "with" and len(rest) > 1 and _is_pnpm_dev_server(rest[2:]):
            return True
        if rest[0] in DEV_ACTIONS:
            return True
        if rest[0] in PKG_RUN_SUBCOMMANDS and _is_pkg_run_dev_server("pnpm", rest[1:]):
            return True
        if rest[0] in PKG_EXEC_SUBCOMMANDS and _is_npx_dev_server(rest[1:], "pnpm", rest[0]):
            return True
        if rest[0] not in PNPM_BUILTIN_SUBCOMMANDS and _is_dev_server(rest):
            return True
    return False


def _is_pkg_dev_server(exe, args):
    runner = canonical_pkg_runner(exe)
    if runner == "pnpm":
        return _is_pnpm_dev_server(args)
    top_actions = DEV_ACTIONS | (NPM_RESTART_ACTIONS if runner == "npm" else set())
    value_flags = PKG_VALUE_FLAGS_BY_RUNNER.get(runner, set())
    bool_flags = PKG_BOOL_FLAGS_BY_RUNNER.get(runner, set())
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            index += 1
            break
        next_word = args[index + 1] if index + 1 < len(args) else None
        step, matched = step_pkg_option(runner, flag, next_word, value_flags, bool_flags)
        if matched:
            index += step
            continue
        # Unknown leading flag: check any exec/run subcommand or top-level dev action,
        # without short-circuiting on `tail[0]` when `tail[1]` could be a subcommand consumed after an unknown value flag.
        tail = args[index + 1 :]
        for pos, tok in enumerate(tail):
            if tok == "--":
                break
            if tok in PKG_EXEC_SUBCOMMANDS and _is_npx_dev_server(tail[pos + 1 :], runner, tok):
                return True
            if tok in PKG_RUN_SUBCOMMANDS and _is_pkg_run_dev_server(runner, tail[pos + 1 :]):
                return True
            if not tok.startswith("-"):
                if tok in top_actions:
                    return True
                if tok in PKG_INSTALL_SUBCOMMANDS:
                    if pos > 0:
                        return False
                    k = 1
                    while k < len(tail) and tail[k].startswith("-") and tail[k] != "--":
                        nxt_w = tail[k + 1] if k + 1 < len(tail) else None
                        step, matched = step_pkg_option(runner, tail[k], nxt_w, value_flags, bool_flags)
                        k += step if matched else 1
                    nxt = tail[k] if k < len(tail) and tail[k] != "--" else None
                    if nxt not in (PKG_RUN_SUBCOMMANDS | PKG_EXEC_SUBCOMMANDS | (top_actions - {"serve"})):
                        return False
        return False
    rest = args[index:]
    if not rest:
        return False
    if rest[0] in top_actions:
        return True
    if rest[0] in PKG_RUN_SUBCOMMANDS:
        return _is_pkg_run_dev_server(runner, rest[1:])
    if rest[0] in PKG_EXEC_SUBCOMMANDS:
        return _is_npx_dev_server(rest[1:], runner, rest[0])
    return False


def _is_dev_server(words):
    exe, args = Path(words[0]).name, words[1:]
    if exe in PKG_RUNNERS:
        return _is_pkg_dev_server(exe, args)
    if exe == "vite":
        if any(arg in HELP_FLAGS for arg in args):
            return False
        sub = _skip_flags(args, VITE_VALUE_FLAGS)
        return not sub or sub[0] not in {"build", "optimize"}
    if exe in {"uvicorn", "serve", "http-server"}:
        return not any(arg in HELP_FLAGS for arg in args)
    if exe in NPX_RUNNERS:
        return _is_npx_dev_server(args, exe)
    if exe == "next":
        if any(arg in HELP_FLAGS for arg in args):
            return False
        sub = _skip_flags(args, set())
        return not sub or sub[0] in {"dev", "start"}
    if exe in {"nuxt", "astro"}:
        return _skip_flags(args, set())[:1] in (["dev"], ["start"], ["preview"])
    if exe == "fastapi":
        return _skip_flags(args, set())[:1] in (["dev"], ["run"])
    return False


def check(payload):
    if os.environ.get("TMUX"):
        return {}
    for text in shell_texts(payload):
        if any(_is_dev_server(words) for words in commands(text)):
            return deny("dev server 必须在 tmux 中运行；使用 tmux new-session -d -s dev '<command>'，并继续其他任务。")
    return {}


if __name__ == "__main__":
    run(check)
