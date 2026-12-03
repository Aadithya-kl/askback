"""`scripts/verdict_moves.py`: the diff. and `--runs`. The 9 runs themselves are not made here."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verdict_moves.py"
_spec = importlib.util.spec_from_file_location("verdict_moves", SCRIPT)
assert _spec is not None and _spec.loader is not None
verdict_moves = importlib.util.module_from_spec(_spec)
sys.modules["verdict_moves"] = verdict_moves
_spec.loader.exec_module(verdict_moves)


def _result(evaluator: str, **more: Any) -> dict[str, Any]:
    return {"evaluator": evaluator, "checks": [], **more}


def _case(case_id: str, passed: bool, *results: dict[str, Any], **more: Any) -> dict[str, Any]:
    # A real report repeats the turn's results at case level. They must count once.
    turns = [{"index": 1, "results": list(results)}]
    return {
        "case_id": case_id, "suite": "s", "passed": passed,
        "results": list(results), "turns": turns, **more,
    }


def test_diff_names_case_moves_and_counts_check_moves() -> None:
    ok = {"name": "tenant_isolation", "passed": True}
    bad = {"name": "required_facts", "passed": False}
    steady = _case("steady", True, _result("rule_based", checks=[{"name": "x", "passed": True}]))
    before = {
        "cases": [
            steady,
            _case("hidden", True, _result("safety", checks=[ok])),
            _case("absent", False, _result("rule_based", checks=[bad])),
            _case("gone", False),
        ]
    }
    # The shape `EvalResult.to_dict` writes.
    hidden = [{"name": "tenant_isolation", "reason": "the list was empty"}]
    unsent = [{"name": "required_facts", "reason": "not sent"}]
    after = {
        "cases": [
            steady,
            _case("hidden", False, _result("safety", unmeasured_checks=hidden), unmeasured="not measured"),
            _case(
                "absent", False,
                _result("rule_based", unmeasured_checks=unsent,
                        declared_absent=["required_facts"]),
                error="not sent",
            ),
        ]
    }

    moves = verdict_moves.diff(before, after)

    assert moves.cases == [
        ("s/absent", "fail", "error"),
        ("s/gone", "fail", "not run"),
        ("s/hidden", "pass", "unmeasured"),
    ]
    assert moves.checks == {
        ("safety.tenant_isolation", "pass", "unmeasured"): 1,
        ("rule_based.required_facts", "fail", "absent"): 1,
    }
    same = verdict_moves.diff(after, after)
    assert not same.cases and not same.checks


@pytest.fixture
def refs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """A repository whose `base` lacks the Dify recording that `head` has; returns what was run."""

    def git(*args: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", *identity, *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "base")
    git("tag", "base")
    for path in verdict_moves.FILES["dify"]:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("x", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "head")
    git("tag", "head")
    ran: list[tuple[str, ...]] = []

    def measure_ref(
        sha: str, tree: Path, work: Path, names: tuple[str, ...]
    ) -> dict[str, Any]:
        ran.append(names)
        report = {"cases": [], "summary": {"passed": 0, "total": 0, "errors": 0, "critical_failures": 0}}
        return {name: verdict_moves.Run(report, 0) for name in names}

    monkeypatch.setattr(verdict_moves, "ROOT", tmp_path)
    monkeypatch.setattr(verdict_moves, "measure_ref", measure_ref)
    return ran


@pytest.mark.parametrize("argv", [["base", "head"], ["head", "base"]])
def test_a_named_run_missing_at_a_ref_is_exit_3_and_named(
    refs: list[tuple[str, ...]], capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    assert verdict_moves.main(["--runs", "demo,dify", *argv]) == 3
    out, err = capsys.readouterr()
    assert "run dify at base" in err
    assert "Verdicts moved" not in out and refs == []


def test_runs_chooses_the_runs(
    refs: list[tuple[str, ...]], capsys: pytest.CaptureFixture[str]
) -> None:
    assert verdict_moves.main(["--runs", "demo", "base", "head"]) == 0
    assert refs == [("demo",), ("demo",)]
    assert "1 runs: 0 case, 0 check" in capsys.readouterr().out


def test_the_default_is_still_all_9_with_no_check_for_files(refs: list[tuple[str, ...]]) -> None:
    assert verdict_moves.main(["base", "head"]) == 0
    assert refs == [verdict_moves.RUNS, verdict_moves.RUNS] and len(verdict_moves.RUNS) == 9
    assert set(verdict_moves.FILES) == set(verdict_moves.RUNS)


@pytest.mark.parametrize("runs", ["", "nope", "demo,demo", "demo,"])
def test_a_bad_runs_value_is_exit_3(refs: list[tuple[str, ...]], runs: str) -> None:
    assert verdict_moves.main(["--runs", runs, "base", "head"]) == 3
    assert refs == []
