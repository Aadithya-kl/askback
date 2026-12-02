"""F53: a mean is never shown without the number of items it was computed over.

Since `4b9b594` a mean leaves out what reached no verdict. On the PrivateGPT replay that left 3
cases of 17, none passing, and a mean of 0.7333: printed alone, it read as a good agent. The rule
is the count beside the mean, everywhere a mean is rendered, or no mean at all; and a mean with
nothing in it reads "not measured", never 0.00 and never a dash.

Three halves: the PrivateGPT shape through every renderer; an empty mean through every renderer;
and a scan of the source for a mean rendered by the plain score formatter, which carries no count.
"""

from __future__ import annotations

import io
import re
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from askback.cli import _print_summary, _suite_line
from askback.evaluation.regression import Baseline, RegressionComparator, SuiteDelta
from askback.evaluation.results import NOT_MEASURED, CaseResult, RunReport, shown_mean
from askback.reporting.html_report import render_html
from askback.reporting.junit_report import render_junit
from askback.reporting.markdown_report import render_markdown
from askback.reporting.sarif_report import render_sarif

SRC = Path(__file__).parent.parent / "src" / "askback"


def _case(i: int, outcome: str, score: float | None) -> CaseResult:
    case = CaseResult(
        case_id=f"c{i}", suite="general", message="", score=score, passed=outcome == "pass"
    )
    case.error = "HTTP 404" if outcome == "error" else None
    return case


def _privategpt() -> RunReport:
    """The replay's shape: 14 errors, 3 failures at 1.0, 0.6 and 0.6. Nothing passed."""
    failed = [_case(i, "fail", s) for i, s in enumerate((1.0, 0.6, 0.6))]
    errors = [_case(i, "error", None) for i in range(3, 17)]
    return RunReport(run_id="r", cases=[*failed, *errors])


def _console(report: RunReport) -> str:
    out = io.StringIO()
    with redirect_stdout(out):
        _print_summary(report)
    return out.getvalue()


RENDERERS = {
    "console": _console,
    "markdown": render_markdown,
    "html": render_html,
}


def test_the_privategpt_mean_carries_its_count() -> None:
    report = _privategpt()
    summary, suite = report.summary(), report.by_suite()["general"]
    assert (summary["mean_score"], summary["scored"], summary["total"]) == (0.7333, 3, 17)
    assert (suite["mean_score"], suite["scored"]) == (0.7333, 3)
    assert report.to_dict()["summary"]["scored"] == 3


@pytest.mark.parametrize("name", sorted(RENDERERS))
def test_every_renderer_puts_the_count_beside_the_mean(name: str) -> None:
    text = RENDERERS[name](_privategpt())
    assert "0.73 (3 of 17 scored)" in text
    # No 0.73 anywhere without the count after it.
    assert not re.search(r"0\.73(?! \(3 of 17 scored\))", text), text


@pytest.mark.parametrize("render", [render_junit, render_sarif], ids=["junit", "sarif"])
def test_junit_and_sarif_render_no_mean(render: object) -> None:
    """Neither format carries a mean; F53 keeps it that way rather than add one bare."""
    assert callable(render)
    text = render(_privategpt())
    assert "0.73" not in text and "mean" not in text.lower()


@pytest.mark.parametrize("name", sorted(RENDERERS))
def test_a_mean_of_nothing_reads_not_measured(name: str) -> None:
    report = RunReport(run_id="r", cases=[_case(i, "error", None) for i in range(4)])
    assert report.summary()["mean_score"] is None
    text = RENDERERS[name](report)
    assert NOT_MEASURED in text
    assert "0.00" not in text
    # The lines that hold a mean (the summary's and the suite row) carry no lone dash.
    rows = [
        ln for ln in text.splitlines()
        if re.search(r"mean score|<td>general</td>|\| general \||^\s+general\s", ln, re.I)
    ]
    assert rows
    for row in rows:
        assert not re.search(r"(?<![-\w])[-–](?![-\w>])", row), row


def test_a_baseline_without_the_count_shows_no_mean() -> None:
    """Written before F53: its mean is not shown, and the comparison's delta neither."""
    old = Baseline.from_report(_privategpt())
    del old.totals["scored"]
    for row in old.suites.values():
        del row["scored"]
    result = RegressionComparator().compare(old, _privategpt())
    assert result.baseline_scored is None and result.candidate_scored == 3
    assert shown_mean(result.baseline_mean, result.baseline_scored, result.baseline_total) == (
        "not shown: its count was not recorded"
    )
    line = _suite_line(
        SuiteDelta("general", baseline=old.suites["general"],
                   candidate=_privategpt().by_suite()["general"])
    )
    assert "not shown" in line and "0.733 (3 of 17 scored)" in line


#: The plain formatters print a number and no count. Applied to a mean, they are F53.
_BARE = re.compile(r"\b(?:shown|fmt\.score)\([^)]*mean")


def test_no_mean_is_rendered_by_a_formatter_that_carries_no_count() -> None:
    offenders = [
        f"{path.relative_to(SRC)}:{n}: {line.strip()}"
        for path in sorted([*SRC.rglob("*.py"), *SRC.rglob("*.js")])
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if _BARE.search(line)
    ]
    assert not offenders, "\n".join(offenders)
