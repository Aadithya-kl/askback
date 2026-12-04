"""Count the verdicts that move between two commits, over the 9 runs docs/VALIDATION.md uses.

    python scripts/verdict_moves.py BASE HEAD          # any two git refs
    python scripts/verdict_moves.py --runs demo,hr BASE HEAD   # only these of the 9

Each ref is checked out in a git worktree of its own and the runs are made there (all 9 unless
`--runs` names fewer; a named run whose files a ref lacks is exit 3, never skipped), each in its own
process with that tree's `src` first on the path. The output is markdown for a commit body. It
needs the `[all,dev]` extras, and ports 8123 and 9100 free: the example servers own them.

Committed state only: uncommitted changes are not in any ref, so they are not measured. The suites,
configs and recorded wires are each ref's own too, so a move can come from any of them. The replay
server is this checkout's `examples/validation/replay.py`, pointed at each tree, because older refs
do not have one.

An editable install can put this checkout's code in front of the tree's. So every run reports the
`askback` it really imported, and one outside its tree stops the script.

What is counted: one check on one graded turn of one sample. A report repeats a turn's results at
three levels; only the turns are read. `absent` is a declared check whose input was never sent.
`not run` means one side has no such check, as when a case errors or stops after fewer samples.

Exit 0: measured, whatever moved. Exit 3: could not measure. It never prints 0 moves for a run
that did not happen.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNS = (
    "demo", "hr", "toy", "socketio", "python-adapter", "custom-evaluator", "onyx", "privategpt", "dify",
)  # fmt: skip
NOT_RUN = "not run"
_REPLAY_FILES = ("config.yaml", "probe/run1-wire.jsonl")
#: What a run needs from its own ref. `demo` needs only the package.
FILES: dict[str, tuple[str, ...]] = {
    "demo": (),
    "hr": ("examples/hr/config.yaml",),
    "toy": ("examples/toy-agent/agent.py", "examples/toy-agent/config.yaml"),
    "socketio": (
        "examples/socketio-agent/server.py",
        "examples/socketio-agent/config.yaml",
        "examples/toy-agent/suites",
    ),
    "python-adapter": ("examples/python-adapter/run.py",),
    "custom-evaluator": ("examples/custom-evaluator/run.py",),
    **{
        agent: tuple(f"examples/validation/{agent}/{name}" for name in _REPLAY_FILES)
        for agent in ("onyx", "privategpt", "dify")
    },
}

# Runs at start-up of every child. Only a process that loaded askback writes, so the replay
# wrapper, which does not, leaves the answer to the process that grades.
_RECORD_IMPORT = """
import atexit, os, sys
def _record():
    module = sys.modules.get("askback")
    if module is not None:
        with open(os.environ["VERDICT_MOVES_IMPORT"], "a") as f:
            f.write(str(module.__file__) + "\\n")
atexit.register(_record)
"""
_CLI = "import sys; from askback.cli import main; sys.exit(main())"
# The two examples that are scripts write no report, so it is taken from the runner.
_SCRIPT = """
import json, runpy, sys
from askback.runner import TestRunner
out, script = sys.argv[1:]
run = TestRunner.run
def recorded(self, *args, **kwargs):
    report = run(self, *args, **kwargs)
    with open(out, "w") as f:
        json.dump(report.to_dict(), f, default=str)
    return report
TestRunner.run = recorded
sys.argv = [script]
runpy.run_path(script, run_name="__main__")
"""
_REPLAY = """
import sys
from pathlib import Path
validation, tree, agent, reports = sys.argv[1:]
sys.path.insert(0, validation)
import replay
replay.ROOT, replay.HERE = Path(tree), Path(tree) / "examples" / "validation"
sys.argv = ["replay.py", agent, "--reports-dir", reports]
sys.exit(replay.main())
"""


class CannotMeasure(Exception):
    """A run that did not happen, or did not run the code it was meant to."""


@dataclass
class Run:
    report: dict[str, Any]
    exit_code: int
    imported: str = ""


@dataclass
class Moves:
    cases: list[tuple[str, str, str]] = field(default_factory=list)
    #: (evaluator.check, from, to) -> how many
    checks: Counter[tuple[str, str, str]] = field(default_factory=Counter)


# --- the diff ---------------------------------------------------------------------------------


def outcome(case: dict[str, Any]) -> str:
    """`CaseResult.outcome`, read from the raw report: a ref's own class may not have it."""
    if case.get("error"):
        return "error"
    if case.get("unmeasured"):
        return "unmeasured"
    return "pass" if case["passed"] else "fail"


def _cases(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    cases = {f"{c.get('suite', '')}/{c['case_id']}": c for c in report["cases"]}
    if len(cases) != len(report["cases"]):
        raise CannotMeasure("two cases share a suite and an id, so they cannot be told apart")
    return cases


def _checks(report: dict[str, Any]) -> dict[tuple[Any, ...], str]:
    found: dict[tuple[Any, ...], str] = {}
    for case_id, case in _cases(report).items():
        for sample in case.get("samples") or [case]:
            for turn in sample.get("turns", []):
                where = (case_id, sample.get("index", 1), turn["index"])
                seen: Counter[str] = Counter()
                for result in turn.get("results", []):
                    for name, state in _states(result):
                        label = f"{result['evaluator']}.{name}"
                        found[(*where, label, seen[label])] = state
                        seen[label] += 1
    return found


def _states(result: dict[str, Any]) -> Iterator[tuple[str, str]]:
    unmeasured = [item["name"] for item in result.get("unmeasured_checks") or []]
    absent = result.get("declared_absent") or []
    rows = [c["name"] for c in result.get("checks", [])]
    for check in result.get("checks", []):
        name = check["name"]
        if name in absent:
            yield name, "absent"
        elif result.get("skipped") or name in unmeasured:
            yield name, "unmeasured"
        else:
            yield name, "pass" if check["passed"] else "fail"
    for name in unmeasured:
        if name not in rows:
            yield name, "absent" if name in absent else "unmeasured"


def diff(before: dict[str, Any], after: dict[str, Any]) -> Moves:
    moves = Moves()
    old_cases, new_cases = _cases(before), _cases(after)
    for case_id in sorted({*old_cases, *new_cases}):
        old = outcome(old_cases[case_id]) if case_id in old_cases else NOT_RUN
        new = outcome(new_cases[case_id]) if case_id in new_cases else NOT_RUN
        if old != new:
            moves.cases.append((case_id, old, new))
    old_checks, new_checks = _checks(before), _checks(after)
    for key in {*old_checks, *new_checks}:
        a, b = old_checks.get(key, NOT_RUN), new_checks.get(key, NOT_RUN)
        if a != b:
            moves.checks[(key[3], a, b)] += 1
    return moves


# --- the 9 runs -------------------------------------------------------------------------------


def _listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


@contextmanager
def _server(script: Path, port: int, env: dict[str, str]) -> Iterator[None]:
    if _listening(port):
        # It may be another tree's agent, and grading that would measure the wrong code.
        raise CannotMeasure(f"port {port} is already in use; stop what is listening on it")
    process = subprocess.Popen(
        [sys.executable, str(script)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20
        while not _listening(port):
            if process.poll() is not None or time.monotonic() > deadline:
                raise CannotMeasure(f"{script} did not start listening on port {port}")
            time.sleep(0.1)
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


def measure(name: str, tree: Path, work: Path) -> Run:
    out = work / name
    out.mkdir(parents=True)
    hook = work / "hook"
    hook.mkdir(exist_ok=True)
    (hook / "sitecustomize.py").write_text(_RECORD_IMPORT, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("ASKBACK_")}
    env["PYTHONPATH"] = os.pathsep.join([str(tree / "src"), str(hook)])
    env["VERDICT_MOVES_IMPORT"] = str(out / "imported.txt")
    reports = out / "reports"
    examples = tree / "examples"
    cwd = tree

    def cli(*config: str) -> list[str]:
        tail = ["eval", "--redaction", "ci", "--reports-dir", str(reports)]
        return ["-c", _CLI, *config, *tail]

    def call(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, *args], cwd=cwd, env=env, capture_output=True, text=True
        )

    if name == "demo":
        cwd = out  # no config anywhere near: the built-in demo
        done = call(cli())
    elif name == "hr":
        done = call(cli("--config", str(examples / "hr" / "config.yaml")))
    elif name == "toy":
        with _server(examples / "toy-agent" / "agent.py", 8123, env):
            done = call(cli("--config", str(examples / "toy-agent" / "config.yaml")))
    elif name == "socketio":
        # That config names no suite; the toy agent's is the one the record uses.
        # Absolute: F69 stage 2 will read a config's relative paths from the config's own folder,
        # and this copy is not in the tree.
        config = out / "config.yaml"
        suites = json.dumps(str(examples / "toy-agent" / "suites"))
        config.write_text(
            (examples / "socketio-agent" / "config.yaml").read_text(encoding="utf-8")
            + f"\nevaluation:\n  dataset_dir: {suites}\n  default_suites: [faq]\n",
            encoding="utf-8",
        )
        with _server(examples / "socketio-agent" / "server.py", 9100, env):
            done = call(cli("--config", str(config)))
    elif name in ("onyx", "privategpt", "dify"):
        validation = ROOT / "examples" / "validation"
        done = call(["-c", _REPLAY, str(validation), str(tree), name, str(reports)])
    else:
        reports.mkdir()
        done = call(["-c", _SCRIPT, str(reports / "run.json"), str(examples / name / "run.py")])

    written = list(reports.glob("*.json"))
    if len(written) != 1:
        raise CannotMeasure(
            f"{name}: {len(written)} reports written, expected 1 (exit {done.returncode})\n"
            f"{done.stdout[-1500:]}\n{done.stderr[-1500:]}"
        )
    record = out / "imported.txt"
    paths = set(record.read_text(encoding="utf-8").split("\n")) - {""} if record.exists() else set()
    expected = (tree / "src" / "askback" / "__init__.py").resolve()
    if {Path(p).resolve() for p in paths} != {expected}:
        raise CannotMeasure(f"{name}: imported askback from {sorted(paths)}, expected {expected}")
    report = json.loads(written[0].read_text(encoding="utf-8"))
    if not report["cases"]:
        raise CannotMeasure(f"{name}: the report has no cases")
    return Run(report, done.returncode, str(expected))


# --- output -----------------------------------------------------------------------------------


def _totals(run: Run) -> list[str]:
    s = run.report["summary"]
    return [
        f"{s['passed']}/{s['total']}",
        str(s["errors"]),
        str(sum(outcome(c) == "unmeasured" for c in run.report["cases"])),
        str(s["critical_failures"]),
        str(run.exit_code),
    ]


def render(base: str, head: str, before: dict[str, Run], after: dict[str, Run]) -> str:
    moves = {name: diff(before[name].report, after[name].report) for name in before}
    cases = sum(len(m.cases) for m in moves.values())
    checks = sum(sum(m.checks.values()) for m in moves.values())
    lines = [
        f"Verdicts moved, {base} -> {head}, {len(moves)} runs: {cases} case, {checks} check.",
        "",
        "| Run | passed/of | errors | unmeasured | critical | exit | case moves | check moves |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, m in moves.items():
        cells = [
            f"{a} -> {b}"
            for a, b in zip(_totals(before[name]), _totals(after[name]), strict=True)
        ]
        counts = [str(len(m.cases)), str(sum(m.checks.values()))]
        lines.append(f"| {' | '.join([name, *cells, *counts])} |")
    for name, m in moves.items():
        if m.cases or m.checks:
            lines += ["", f"**{name}**", ""]
            lines += [f"- case `{c}`: {a} -> {b}" for c, a, b in m.cases]
            lines += [f"- check `{k}`: {a} -> {b}, {n}" for (k, a, b), n in sorted(m.checks.items())]
    lines += ["", "Imported `askback`:", ""]
    for name in moves:
        lines.append(f"- {name}: `{before[name].imported}` -> `{after[name].imported}`")
    return "\n".join(lines)


def _git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        raise CannotMeasure(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()


def require_files(ref: str, sha: str, names: tuple[str, ...]) -> None:
    for name in names:
        for path in FILES[name]:
            done = subprocess.run(
                ["git", "cat-file", "-e", f"{sha}:{path}"], cwd=ROOT, capture_output=True
            )
            if done.returncode:
                raise CannotMeasure(f"run {name} at {ref}: {path} does not exist there")


def measure_ref(sha: str, tree: Path, work: Path, names: tuple[str, ...] = RUNS) -> dict[str, Run]:
    _git("worktree", "add", "--detach", str(tree), sha)
    try:
        runs = {}
        for name in names:
            print(f"{sha[:7]} {name}", file=sys.stderr, flush=True)
            runs[name] = measure(name, tree, work)
        return runs
    finally:
        _git("worktree", "remove", "--force", str(tree))


def main(argv: list[str]) -> int:
    names = RUNS
    chosen = argv[:1] == ["--runs"]
    if chosen:
        names, argv = tuple(argv[1].split(",")) if len(argv) > 1 else (), argv[2:]
        if not names or len(set(names)) != len(names) or not set(names) <= set(RUNS):
            print(f"--runs takes names from {','.join(RUNS)}, each once", file=sys.stderr)
            return 3
    if len(argv) != 2 or any(a.startswith("-") for a in argv):
        print(__doc__)
        return 3
    try:
        shas = [_git("rev-parse", "--verify", f"{ref}^{{commit}}") for ref in argv]
        if chosen:
            for ref, sha in zip(argv, shas, strict=True):
                require_files(ref, sha, names)
        with tempfile.TemporaryDirectory(prefix="verdict-moves-") as tmp:
            top = Path(tmp).resolve()
            before, after = (
                measure_ref(sha, top / side, top / f"{side}-out", names)
                for side, sha in zip(("base", "head"), shas, strict=True)
            )
        print(render(shas[0][:7], shas[1][:7], before, after))
    except CannotMeasure as exc:
        print(f"not measured: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
