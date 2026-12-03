"""F66: a case line names its outcome. Unmeasured and error are not findings about the agent."""

from __future__ import annotations

import pytest

from askback.cli import _progress
from askback.evaluation.results import CaseResult


@pytest.mark.parametrize("sampled", [False, True], ids=["single", "sampled"])
@pytest.mark.parametrize(
    ("fields", "label"),
    [
        ({"passed": True, "score": 1.0}, "PASS"),
        ({"score": 0.2}, "FAIL"),
        ({"unmeasured": "no history"}, "UNMEASURED"),
        ({"error": "HTTP 404"}, "ERROR"),
    ],
)
def test_the_case_line_is_labelled_with_its_outcome(
    fields: dict[str, object], label: str, sampled: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    case = CaseResult(
        case_id="c", suite="s", message="q", samples_planned=3 if sampled else 1, **fields  # type: ignore[arg-type]
    )
    assert case.sampled is sampled
    _progress(case)
    first = capsys.readouterr().out.splitlines()[0]
    assert first.startswith(f"  [{label}] c ")
