"""`scripts/verdict_moves.py`: the diff. The 8 runs themselves are not made here."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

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
