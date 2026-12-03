"""PreToolUse guard: `git push` only of a commit that `scripts/gate.sh` passed, and never forced.

Claude Code blocks a tool call on exit 2 and on no other code, so every failure here is exit 2.
`.claude/settings.json` adds `|| exit 2` for what this file cannot catch: a missing script, a
missing interpreter. A hook that times out does not block, so it also kills this file after 10
seconds, well inside the hook's own limit.

It is an allowlist because the ways to spell a dangerous push cannot be listed. The push must also
be the whole command: in `git commit --amend && git push`, HEAD is read before the amend moves it.

It catches mistakes, not a determined bypass: an alias, or a script that pushes, gets past it.
Standard library only, Python 3.9 syntax: it runs on whatever `python3` the machine has.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

MARKER = "askback-gate-passed"
BLOCK = 2
SHELLS = {"sh", "bash", "zsh", "dash", "eval"}
OPTIONS_WITH_A_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
PLAIN_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
PUSH_IN_TEXT = re.compile(r"\bgit\b.*\bpush\b", re.DOTALL)
PUSH_IN_SUBSTITUTION = re.compile(r"(\$\(|`).*\bgit\b.*\bpush\b", re.DOTALL)

FORMS = """Allowed, each as the whole command, after scripts/gate.sh passed on this commit:
  git push origin main              (on main)
  git push origin HEAD:main
  git push -u origin <this branch>
  git push origin --delete <branch> (not main)
A human overrides this by pushing from their own terminal."""


class Refused(Exception):
    pass


def segments(command: str) -> list[list[str]]:
    """The simple commands in a command line. Raises ValueError if the quoting does not parse."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    found: list[list[str]] = [[]]
    for token in lexer:
        if token and not token.strip("();<>|&\n"):
            found.append([])
        else:
            found[-1].append(token)
    return [s for s in found if s]


def subcommand(after_git: list[str]) -> str | None:
    skip = False
    for token in after_git:
        if skip:
            skip = False
        elif token in OPTIONS_WITH_A_VALUE:
            skip = True
        elif not token.startswith("-"):
            return token.strip("`")
    return None


def contains_push(command: str) -> bool:
    try:
        parts = segments(command)
    except ValueError:
        return bool(PUSH_IN_TEXT.search(command))
    for part in parts:
        names = [token.strip("`$").rsplit("/", 1)[-1] for token in part]
        for i, name in enumerate(names):
            if name == "git" and subcommand(part[i + 1 :]) == "push":
                return True
        if SHELLS & set(names) and any(PUSH_IN_TEXT.search(t) for t in part):
            return True
        if any(PUSH_IN_SUBSTITUTION.search(t) for t in part):
            return True
    return False


def git(cwd: str, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def check_form(command: str, cwd: str) -> None:
    try:
        words = shlex.split(command) if "\n" not in command.strip() else []
    except ValueError:
        words = []
    branch = git(cwd, "branch", "--show-current")  # empty on a detached HEAD
    if words == ["git", "push", "origin", "HEAD:main"]:
        return
    if words == ["git", "push", "origin", "main"] and branch == "main":
        return
    plain = len(words) == 5 and PLAIN_BRANCH.fullmatch(words[4]) is not None
    if plain and words[:4] == ["git", "push", "-u", "origin"] and words[4] == branch:
        return
    deletes = plain and words[:4] == ["git", "push", "origin", "--delete"]
    if deletes and words[4].rsplit("/", 1)[-1] != "main":
        return
    raise Refused("this is not one of the allowed forms of git push.")


def check_marker(cwd: str) -> None:
    head = git(cwd, "rev-parse", "HEAD")
    marker = Path(cwd) / git(cwd, "rev-parse", "--git-path", MARKER)
    passed = marker.read_text("utf-8").strip() if marker.is_file() else ""
    if not passed:
        raise Refused("scripts/gate.sh has not passed in this worktree.")
    if passed != head:
        raise Refused(f"the gate passed on {passed[:12]}, and HEAD is {head[:12]}.")


def check(raw: str) -> None:
    payload = json.loads(raw)
    command, cwd = payload["tool_input"]["command"], payload.get("cwd")
    if not isinstance(command, str):
        raise Refused("the hook received no command.")
    if MARKER in command:
        raise Refused("only scripts/gate.sh writes the gate marker.")
    if not contains_push(command):
        return
    if not isinstance(cwd, str) or not cwd:
        raise Refused("the hook received no working directory.")
    check_form(command, cwd)
    check_marker(cwd)


def main() -> int:
    try:
        check(sys.stdin.read())
    except Refused as why:
        print(f"push guard: {why}\n{FORMS}", file=sys.stderr)
        return BLOCK
    except Exception as error:  # the boundary: an unexpected failure must block, not allow
        print(f"push guard: could not check this command ({error!r}).\n{FORMS}", file=sys.stderr)
        return BLOCK
    return 0


if __name__ == "__main__":
    sys.exit(main())
