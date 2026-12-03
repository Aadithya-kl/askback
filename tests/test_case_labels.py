"""F66: a case is labelled with its outcome. Unmeasured and error are not findings about the agent."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from askback.cli import _progress
from askback.evaluation.base import Check, EvalResult
from askback.evaluation.results import CaseResult, RunReport, SampleResult, TurnResult
from askback.pytest_plugin import outcome
from askback.reporting import render_junit, write_reports
from askback.reporting.html_report import render_html
from optional_deps import requires

LABELS = [
    ({"passed": True, "score": 1.0}, "PASS"),
    ({"score": 0.2}, "FAIL"),
    ({"unmeasured": "no history"}, "UNMEASURED"),
    ({"error": "HTTP 404"}, "ERROR"),
]
MISS = Check(name="required_facts", passed=False, score=0.0)


def _case(**fields: object) -> CaseResult:
    return CaseResult(case_id="c", suite="s", message="q", **fields)  # type: ignore[arg-type]  # shorthand


def _run(*cases: CaseResult) -> RunReport:
    return RunReport(run_id="r1", cases=list(cases), selection={})


def _pills(html: str) -> list[tuple[str, str]]:
    return re.findall(r'<span class="pill (\w+)">([A-Z]+)\b', html)


@pytest.mark.parametrize("sampled", [False, True], ids=["single", "sampled"])
@pytest.mark.parametrize(("fields", "label"), LABELS)
def test_the_case_line_is_labelled_with_its_outcome(
    fields: dict[str, object], label: str, sampled: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    case = _case(samples_planned=3 if sampled else 1, **fields)
    assert case.sampled is sampled
    _progress(case)
    first = capsys.readouterr().out.splitlines()[0]
    assert first.startswith(f"  [{label}] c ")


@pytest.mark.parametrize("mode", ["full", "ci", "metrics_only"])
@pytest.mark.parametrize(("fields", "label"), LABELS)
def test_the_html_case_label_is_its_outcome_in_every_redaction(
    fields: dict[str, object], label: str, mode: str, tmp_path: Path
) -> None:
    path = write_reports(_run(_case(**fields)), tmp_path, formats=("html",), redaction=mode)["html"]
    assert _pills(Path(path).read_text(encoding="utf-8")) == [(label.lower(), label)]


@pytest.mark.parametrize(("fields", "label"), LABELS)
def test_an_html_sample_is_labelled_the_same_way(fields: dict[str, object], label: str) -> None:
    sample = SampleResult(1, "s1", "q", **fields)  # type: ignore[arg-type]  # shorthand
    html = render_html(_run(_case(samples=[sample], samples_planned=2, **fields)))
    assert _pills(html) == [(label.lower(), label)] * 2


def test_an_html_turn_that_measured_nothing_is_not_a_failure_or_a_setup_turn() -> None:
    absent = EvalResult("rag", checks=[], skipped=True, unmeasured={"expected_docs": "never sent"}, declared_absent=["expected_docs"])
    turns = [
        TurnResult(1, "a", True, passed=False, unmeasured="no history"),
        TurnResult(2, "b", True, passed=False, results=[absent]),
        TurnResult(3, "c", True, passed=False, score=0.1, results=[EvalResult("r", checks=[MISS])]),
    ]
    sample = SampleResult(1, "s1", "q", score=0.1, failed=True, turns=turns)
    html = render_html(_run(_case(score=0.1, samples=[sample])))
    assert [label for _, label in _pills(html)] == ["FAIL", "UNMEASURED", "ERROR", "FAIL"]
    assert "not graded" not in html


def test_a_measured_failure_in_a_sample_outranks_what_it_could_not_measure() -> None:
    """`failed` is not serialised, so a redacted copy must still read FAIL."""
    sample = SampleResult(1, "s1", "q", score=0.2, unmeasured="no history", failed=True)
    html = render_html(_run(_case(score=0.2, samples=[sample], samples_planned=2)))
    assert [label for _, label in _pills(html)] == ["FAIL", "FAIL"]


@pytest.mark.parametrize(("fields", "label"), LABELS)
def test_the_workbook_names_the_outcome_and_reddens_only_a_failure(
    fields: dict[str, object], label: str, tmp_path: Path
) -> None:
    openpyxl = requires("openpyxl", extra="excel", test_module="tests/test_case_labels.py")
    paths = write_reports(_run(_case(**fields)), tmp_path, formats=("xlsx",))
    sheet = openpyxl.load_workbook(paths["xlsx"])["Cases"]
    row = dict(zip([c.value for c in sheet[1]], sheet[2], strict=True))
    assert row["outcome"].value == label.lower()
    assert (row["outcome"].fill.fgColor.rgb == "00FDE0E0") is (label == "FAIL")


def test_a_pass_held_unmeasured_is_not_a_junit_or_pytest_failure() -> None:
    """2 of 3 draws passed, then its control did not: the lost draw's failed check stays behind."""
    held = _case(unmeasured="its control did not pass", results=[EvalResult("rule_based", checks=[MISS])])
    entry = next(e for e in ET.fromstring(render_junit(_run(held))).iter("testcase") if e.get("name") == "c")
    assert [child.tag for child in entry if child.tag in ("failure", "error", "skipped")] == ["skipped"]
    assert outcome(held).kind == "skipped"
