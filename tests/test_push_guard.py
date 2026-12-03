"""`.claude/hooks/push_guard.py`: no push without a gate that passed on this exact commit.

The real script runs as a subprocess against real temporary repositories, because what matters is
its exit code: Claude Code blocks a tool call on exit 2 and on no other code. The absent-input
tests come first: a guard that allows a push because it received nothing is not a guard.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / ".claude" / "hooks" / "push_guard.py"
SETTINGS = ROOT / ".claude" / "settings.json"

ALLOW, BLOCK = 0, 2


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo, check=True, capture_output=True, text=True,
    )
    return done.stdout.strip()


def _commit(repo: Path, message: str = "a commit") -> str:
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _marker(repo: Path) -> Path:
    return repo / _git(repo, "rev-parse", "--git-path", "askback-gate-passed")


def _mark(repo: Path, content: str | None = None) -> None:
    _marker(repo).write_text(content or _git(repo, "rev-parse", "HEAD") + "\n", "utf-8")


def _run(stdin: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GUARD)], input=stdin, cwd=cwd, capture_output=True, text=True
    )


def _guard(repo: Path, command: str) -> int:
    payload = {"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": command}}
    return _run(json.dumps(payload), repo).returncode


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """On `main`, one commit, no marker."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _commit(path)
    return path


# --- absent input: nothing received is never permission ---------------------------------------


def test_no_marker_blocks(repo: Path) -> None:
    assert _guard(repo, "git push origin main") == BLOCK


def test_an_empty_marker_blocks(repo: Path) -> None:
    _mark(repo, "\n")
    assert _guard(repo, "git push origin main") == BLOCK


@pytest.mark.parametrize(
    "stdin",
    ["", "not json", "[]", "{}", '{"tool_input": {}}', '{"tool_input": {"command": 3}}'],
)
def test_input_it_cannot_read_blocks(repo: Path, stdin: str) -> None:
    _mark(repo)
    assert _run(stdin, repo).returncode == BLOCK


def test_no_cwd_in_the_payload_blocks(repo: Path) -> None:
    _mark(repo)
    payload = {"tool_input": {"command": "git push origin main"}}
    assert _run(json.dumps(payload), repo).returncode == BLOCK


def test_outside_a_repository_blocks(tmp_path: Path) -> None:
    assert _guard(tmp_path, "git push origin main") == BLOCK


# --- the marker must be for this commit -------------------------------------------------------


def test_a_marker_for_head_allows(repo: Path) -> None:
    _mark(repo)
    assert _guard(repo, "git push origin main") == ALLOW


def test_a_commit_after_the_gate_blocks(repo: Path) -> None:
    _mark(repo)
    _commit(repo, "not gated")
    assert _guard(repo, "git push origin main") == BLOCK


def test_a_prefix_of_the_sha_is_not_the_sha(repo: Path) -> None:
    _mark(repo, _git(repo, "rev-parse", "--short", "HEAD"))
    assert _guard(repo, "git push origin main") == BLOCK


def test_another_worktrees_marker_does_not_count(repo: Path, tmp_path: Path) -> None:
    other = tmp_path / "b"
    _git(repo, "worktree", "add", "-q", "-b", "work", str(other))
    _mark(repo)  # same commit, but gated in the first worktree only
    assert _guard(other, "git push -u origin work") == BLOCK
    _mark(other)
    assert _guard(other, "git push -u origin work") == ALLOW


# --- only the four forms ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    ["git push origin HEAD:main", "git push -u origin work", "git push origin --delete old"],
)
def test_the_forms_the_commands_use_are_allowed(repo: Path, command: str) -> None:
    _git(repo, "switch", "-q", "-c", "work")
    _mark(repo)
    assert _guard(repo, command) == ALLOW


@pytest.mark.parametrize(
    "command",
    [
        "git push --force origin main",
        "git push -f origin main",
        "git push -uf origin main",
        "git push origin main --force",
        "git push --force-with-lease origin main",
        "git push --force-with-lease=main origin main",
        "git push --force-if-includes origin main",
        "git push --mirror origin",
        "git push origin +main",
        "git push origin +HEAD:main",
        "git push",
        "git push origin",
        "git push --all origin",
        "git push --tags",
        "git push origin :main",
        "git push origin --delete main",
        "git push origin --delete refs/heads/main",
        "git push origin other:main",
        "git push elsewhere main",
        "git -C /somewhere push origin main",
        "git -c push.default=current push origin main",
        "GIT_DIR=/somewhere/.git git push origin main",
        "/usr/bin/git push origin main",
    ],
)
def test_every_other_form_is_blocked_even_with_the_marker(repo: Path, command: str) -> None:
    _mark(repo)
    assert _guard(repo, command) == BLOCK


def test_pushing_main_from_another_branch_blocks(repo: Path) -> None:
    # `main` would push a commit the gate did not see.
    _git(repo, "switch", "-q", "-c", "work")
    _mark(repo)
    assert _guard(repo, "git push origin main") == BLOCK
    assert _guard(repo, "git push -u origin other") == BLOCK


def test_pushing_a_branch_from_a_detached_head_blocks(repo: Path) -> None:
    _git(repo, "switch", "-q", "--detach")
    _mark(repo)
    assert _guard(repo, "git push origin main") == BLOCK
    assert _guard(repo, "git push -u origin HEAD") == BLOCK
    assert _guard(repo, "git push origin --delete work") == ALLOW  # /merge-b, step 7


# --- alone in its command ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "git commit --amend --no-edit && git push origin main",
        "scripts/gate.sh && git push origin main",
        "cd /elsewhere; git push origin main",
        "git push origin main | cat",
        "git push origin main\ngit push --force origin main",
        "(git push origin main)",
        "echo $(git push origin main)",
        "echo `git push origin main`",
        'bash -c "git push --force origin main"',
        "eval 'git push --force origin main'",
        "echo origin main | xargs git push",
        "git push origin main && echo 'unclosed",
        "git push origin main > out.txt",
    ],
)
def test_a_push_that_is_not_alone_is_blocked(repo: Path, command: str) -> None:
    _mark(repo)
    assert _guard(repo, command) == BLOCK


def test_naming_the_marker_is_blocked(repo: Path) -> None:
    sha = _git(repo, "rev-parse", "HEAD")
    assert _guard(repo, f"echo {sha} > .git/askback-gate-passed") == BLOCK


# --- things that are not a push ---------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "git stash push -m wip",
        "git log --grep push",
        "git commit -m 'docs: say when git push is refused'",
        "grep -rn 'git push' .claude",
        "pytest tests/test_push_guard.py && git status",
        "ls",
    ],
)
def test_a_command_that_is_not_a_push_is_allowed_without_a_marker(
    repo: Path, command: str
) -> None:
    assert _guard(repo, command) == ALLOW


# --- how settings.json calls it ---------------------------------------------------------------


def _wired_command() -> str:
    settings: dict[str, Any] = json.loads(SETTINGS.read_text("utf-8"))
    [entry] = settings["hooks"]["PreToolUse"]
    assert entry["matcher"] == "Bash"
    [hook] = entry["hooks"]
    command: str = hook["command"]
    return command


def _wired(project: Path, command: str, path: str | None = None) -> int:
    payload = {"cwd": str(project), "tool_input": {"command": command}}
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    if path is not None:
        env["PATH"] = path
    return subprocess.run(
        ["/bin/sh", "-c", _wired_command()], input=json.dumps(payload), cwd=project, env=env,
        capture_output=True, text=True,
    ).returncode


def _install(repo: Path) -> Path:
    hooks = repo / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    return Path(shutil.copy(GUARD, hooks / GUARD.name))


def test_the_wired_hook_blocks_and_allows(repo: Path) -> None:
    _install(repo)
    assert _wired(repo, "git push origin main") == BLOCK
    assert _wired(repo, "ls") == ALLOW
    _mark(repo)
    assert _wired(repo, "git push origin main") == ALLOW


def test_a_missing_guard_script_blocks(repo: Path) -> None:
    _mark(repo)
    assert _wired(repo, "git push origin main") == BLOCK


def test_a_guard_that_crashes_blocks(repo: Path) -> None:
    _install(repo).write_text("raise RuntimeError('broken')\n", "utf-8")
    _mark(repo)
    assert _wired(repo, "git push origin main") == BLOCK


def test_a_guard_that_hangs_blocks_before_the_hook_times_out(repo: Path) -> None:
    # Claude Code lets a call through when its hook times out: seen live, 2026-12-03.
    _install(repo).write_text("import time\ntime.sleep(60)\n", "utf-8")
    _mark(repo)
    started = time.monotonic()
    assert _wired(repo, "git push origin main") == BLOCK
    [entry] = json.loads(SETTINGS.read_text("utf-8"))["hooks"]["PreToolUse"]
    assert time.monotonic() - started < entry["hooks"][0]["timeout"] / 2


def test_no_python_blocks(repo: Path, tmp_path: Path) -> None:
    _install(repo)
    _mark(repo)
    only_cat = tmp_path / "bin"
    only_cat.mkdir()
    for tool in ("cat", "perl"):
        (only_cat / tool).symlink_to(str(shutil.which(tool)))
    assert _wired(repo, "git push origin main", path=str(only_cat)) == BLOCK


def test_force_pushes_are_also_denied_by_permission_rule() -> None:
    denied = json.loads(SETTINGS.read_text("utf-8"))["permissions"]["deny"]
    for rule in ("Bash(git push --force*)", "Bash(git push -f*)", "Bash(git push * --force*)"):
        assert rule in denied
