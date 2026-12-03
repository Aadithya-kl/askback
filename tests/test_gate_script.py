"""`scripts/gate.sh`: the marker it writes is a claim, and these are the ways it must not be made.

The real script runs in a temporary repository whose `.venv/bin` holds stubs, so each tool can be
made to fail on its own. What the real tools find is their own tests' business.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gate.sh"

# One stub for every tool. `fail` names the step to break; `hr` is the HR example's exit code.
STUB = r"""#!/bin/sh
root=$(cd "$(dirname "$0")/../.." && pwd)
name=$(basename "$0")
knob() { cat "$root/.venv/$1" 2>/dev/null; }
broken() { if [ "$(knob fail)" = "$1" ]; then echo "stub: $1 failed"; exit 1; fi; }
echo "$name $*" >> "$root/.venv/calls"
case "$name $*" in
  "python -c import askback"*) knob origin || echo "$root/src/askback/__init__.py" ;;
  "python -m build"*)
    broken build
    for a in "$@"; do out=$a; done
    mkdir -p "$out"
    echo x > "$out/askback-1-py3-none-any.whl" ;;
  "python -m venv"*)
    mkdir -p "$3/bin"
    printf '#!/bin/sh\nexit 0\n' > "$3/bin/pip"
    if [ "$(knob fail)" = plain-install ]; then code=1; else code=0; fi
    printf '#!/bin/sh\nexit %s\n' "$code" > "$3/bin/askback"
    chmod +x "$3/bin/pip" "$3/bin/askback" ;;
  "python "*) broken wheel-contents ;;
  "askback --config examples/hr/config.yaml eval"*)
    echo "80/101 passed (79%)  20 failed, 0 errors, 1 unmeasured  critical failures 28"
    code=$(knob hr); exit "${code:-1}" ;;
  "askback eval"*) broken demo; echo "8/8 passed (100%)" ;;
  "pytest "*)
    broken pytest
    case "$(knob during)" in
      commit) git -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m moved ;;
      dirty) echo x > "$root/left-behind" ;;
    esac ;;
  *) broken "$name" ;;
esac
exit 0
"""


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo, check=True, capture_output=True, text=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    (path / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, path / "scripts" / "gate.sh")
    (path / ".gitignore").write_text(".venv/\n", "utf-8")
    stubs = path / ".venv" / "bin"
    stubs.mkdir(parents=True)
    for name in ("ruff", "mypy", "pytest", "askback", "python"):
        (stubs / name).write_text(STUB, "utf-8")
        (stubs / name).chmod(0o755)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "first")
    return path


def _knob(repo: Path, name: str, value: str) -> None:
    (repo / ".venv" / name).write_text(value, "utf-8")


def _gate(
    repo: Path, cwd: Path | None = None, path: str | None = None
) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if path is not None:
        env["PATH"] = path
    return subprocess.run(
        ["sh", str(repo / "scripts" / "gate.sh")], cwd=cwd or repo, env=env,
        capture_output=True, text=True,
    )


def _marker(repo: Path) -> Path:
    return repo / _git(repo, "rev-parse", "--git-path", "askback-gate-passed")


# --- absent input: a tool that is not there is not a tool that passed -------------------------


def test_no_tools_at_all_fails(repo: Path) -> None:
    shutil.rmtree(repo / ".venv")
    _marker(repo).write_text(_git(repo, "rev-parse", "HEAD"), "utf-8")
    assert _gate(repo, path="/usr/bin:/bin").returncode != 0
    assert not _marker(repo).exists()


@pytest.mark.parametrize("tool", ["ruff", "mypy", "pytest", "askback", "python"])
def test_one_missing_tool_fails(repo: Path, tool: str) -> None:
    (repo / ".venv" / "bin" / tool).unlink()
    assert _gate(repo, path="/usr/bin:/bin").returncode != 0
    assert not _marker(repo).exists()


# --- the steps --------------------------------------------------------------------------------


def test_a_pass_on_a_clean_tree_marks_head_and_shows_the_hr_counts(repo: Path) -> None:
    done = _gate(repo)
    assert done.returncode == 0, done.stdout + done.stderr
    assert _marker(repo).read_text("utf-8").strip() == _git(repo, "rev-parse", "HEAD")
    assert "80/101 passed" in done.stdout
    assert "critical failures 28" in done.stdout


@pytest.mark.parametrize(
    "step",
    ["ruff", "mypy", "pytest", "demo", "build", "wheel-contents", "plain-install"],
)
def test_any_failing_step_fails_the_gate_and_removes_the_old_marker(repo: Path, step: str) -> None:
    _marker(repo).write_text(_git(repo, "rev-parse", "HEAD"), "utf-8")
    _knob(repo, "fail", step)
    assert _gate(repo).returncode != 0
    assert not _marker(repo).exists()


@pytest.mark.parametrize("code", ["0", "2", "3"])
def test_hr_must_exit_exactly_1(repo: Path, code: str) -> None:
    # 0 is a green that should not be, 3 is a run that could not be judged.
    _knob(repo, "hr", code)
    assert _gate(repo).returncode != 0
    assert not _marker(repo).exists()


# --- what the marker may claim ----------------------------------------------------------------


@pytest.mark.parametrize("how", ["modified", "untracked"])
def test_a_dirty_tree_is_checked_but_not_marked(repo: Path, how: str) -> None:
    name = ".gitignore" if how == "modified" else "new.txt"
    with (repo / name).open("a", encoding="utf-8") as handle:
        handle.write("x\n")
    done = _gate(repo)
    assert done.returncode == 0
    assert "PASSED, NOT MARKED" in done.stdout
    assert not _marker(repo).exists()


@pytest.mark.parametrize("what", ["commit", "dirty"])
def test_a_tree_that_moved_while_the_gate_ran_is_not_marked(repo: Path, what: str) -> None:
    _knob(repo, "during", what)
    assert "PASSED, NOT MARKED" in _gate(repo).stdout
    assert not _marker(repo).exists()


def test_askback_from_another_checkout_fails(repo: Path) -> None:
    # A shared editable install: worktree B would test worktree A's code.
    _knob(repo, "origin", "/somewhere/else/src/askback/__init__.py\n")
    assert _gate(repo).returncode != 0
    assert not _marker(repo).exists()
    assert "pytest" not in (repo / ".venv" / "calls").read_text("utf-8")


def test_a_sibling_whose_path_starts_the_same_is_another_checkout(repo: Path) -> None:
    _knob(repo, "origin", f"{repo}-b/src/askback/__init__.py\n")
    assert _gate(repo).returncode != 0


def test_it_marks_its_own_worktree_wherever_it_is_started(repo: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    assert _gate(repo, cwd=elsewhere).returncode == 0
    assert _marker(repo).exists()
