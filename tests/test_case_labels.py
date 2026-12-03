"""F66, F67: a case is labelled and counted by its outcome. Unmeasured and error are not findings
about the agent."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from askback.adapters.scripted import ScriptedAdapter
from askback.cli import _print_summary, _progress
from askback.core.contracts import ChatResponse, Severity
from askback.datasets.schema import ClarificationSpec, Expectations, TestCase, Turn
from askback.evaluation.base import Check, EvalResult, Evaluator
from askback.evaluation.engine import EvaluationEngine
from askback.evaluation.gates import critical_severity_gate, pass_rate_gate, suite_floor_gates
from askback.evaluation.regression import Baseline
from askback.evaluation.results import (
    CaseResult,
    RunReport,
    SampleResult,
    TurnResult,
    graded_failures,
    is_split,
    merge_reports,
)
from askback.pytest_plugin import outcome
from askback.reporting import render_junit, write_reports
from askback.reporting.html_report import render_html
from askback.reporting.markdown_report import render_markdown
from askback.reporting.sarif_report import render_sarif
from askback.runner import TestRunner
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


# --- F67: the summary's counts ----------------------------------------------------------- #

COUNTS = ("total", "passed", "failed", "errors", "unmeasured")


def _each() -> RunReport:
    """One case of every outcome."""
    return _run(*(_case(**fields) for fields, _ in LABELS))


def _old(report: RunReport, unmeasured: int | None) -> dict[str, object]:
    """`report` as it was written before the split: `failed` is every case that did not pass."""
    data = report.to_dict()
    summary = data["summary"]
    summary["failed"] = summary["total"] - summary["passed"]
    del summary["unmeasured"]
    if unmeasured is not None:
        summary["unmeasured"] = unmeasured
    return data


def _cards(html: str) -> dict[str, tuple[str, str]]:
    found = re.findall(r'<div class="k">([^<]+)</div><div class="v (\w*)">([^<]*)</div>', html)
    return {label: (tone, value) for label, tone, value in found}


def _loaded() -> list[tuple[str, RunReport]]:
    """Reports written before the split: no `unmeasured`, some, and no summary at all."""
    plain = _run(_case(passed=True, score=1.0), _case(score=0.1))
    bare = _each().to_dict()
    del bare["summary"]
    return [
        ("unmeasured-not-written", RunReport.from_dict(_old(plain, None))),
        ("unmeasured-written", RunReport.from_dict(_old(_each(), 1))),
        ("no-summary", RunReport.from_dict(bare)),
    ]


@pytest.mark.parametrize(("name", "report"), _loaded(), ids=[n for n, _ in _loaded()])
def test_an_old_report_is_never_given_a_split(
    name: str, report: RunReport, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = report.summary()
    missed = summary["total"] - summary["passed"]
    assert not is_split(summary) and summary["failed"] == missed
    # Written again, and promoted to a baseline, it is still an old one.
    again = RunReport.from_dict(json.loads(json.dumps(report.to_dict())))
    assert again.summary() == summary
    assert not is_split(Baseline.from_report(report).totals)

    cards = _cards(render_html(report))
    assert cards["Failed"] == ("fail", f"{missed} (not split)")
    assert "Errors" not in cards and "Unmeasured" not in cards
    assert f"| Not passed | {missed} failed (not split) |" in render_markdown(report)
    _print_summary(report)
    assert f"{missed} failed (not split)" in capsys.readouterr().out
    openpyxl = requires("openpyxl", extra="excel", test_module="tests/test_case_labels.py")
    paths = write_reports(report, tmp_path, formats=("xlsx",))
    rows = dict(r[:2] for r in openpyxl.load_workbook(paths["xlsx"])["Summary"].iter_rows(values_only=True))
    assert rows["failed"] == f"{missed} (not split)"


def test_a_run_merged_with_an_old_one_is_not_split() -> None:
    old = RunReport.from_dict(_old(_each(), 1))
    assert is_split(merge_reports([_each(), _each()], "m").summary())
    assert not is_split(merge_reports([_each(), old], "m").summary())


@pytest.mark.parametrize("mode", ["full", "ci", "metrics_only"])
def test_every_case_is_counted_once_in_every_redaction(mode: str, tmp_path: Path) -> None:
    path = write_reports(_each(), tmp_path, formats=("json",), redaction=mode)["json"]
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for summary in (_each().summary(), data["summary"], RunReport.from_dict(data).summary()):
        assert [summary[k] for k in COUNTS] == [4, 1, 1, 1, 1]
        assert is_split(summary)


def test_a_case_with_an_error_and_a_gap_is_counted_once_as_an_error() -> None:
    summary = _run(_case(error="HTTP 500", unmeasured="no history")).summary()
    assert [summary[k] for k in COUNTS] == [1, 0, 0, 1, 0]


def test_every_format_shows_the_three_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cards = _cards(render_html(_each()))
    assert [cards[k] for k in ("Failed", "Errors", "Unmeasured")] == [("fail", "1"), ("warn", "1"), ("warn", "1")]
    shown = "1 failed, 1 error, 1 unmeasured"
    assert f"| Not passed | {shown} |" in render_markdown(_each())
    _print_summary(_each())
    assert shown in capsys.readouterr().out
    openpyxl = requires("openpyxl", extra="excel", test_module="tests/test_case_labels.py")
    paths = write_reports(_each(), tmp_path, formats=("xlsx",))
    rows = dict(r[:2] for r in openpyxl.load_workbook(paths["xlsx"])["Summary"].iter_rows(values_only=True))
    assert [rows[k] for k in COUNTS] == [4, 1, 1, 1, 1]


@pytest.mark.parametrize(
    ("cases", "tone"),
    [
        ([{"passed": True, "score": 1.0}], "pass"),
        ([{"passed": True, "score": 1.0}, {"unmeasured": "no history"}], "fail"),
        ([{"passed": True, "score": 1.0}, {"error": "HTTP 404"}], "fail"),
        ([], "fail"),
    ],
    ids=["all-passed", "unmeasured", "error", "empty"],
)
def test_the_html_pass_rate_is_green_only_when_every_case_passed(
    cases: list[dict[str, object]], tone: str
) -> None:
    assert _cards(render_html(_run(*(_case(**c) for c in cases))))["Pass rate"][0] == tone


def test_an_error_or_gap_still_lowers_the_pass_rate_the_gates_read() -> None:
    report = _each()
    assert report.summary()["pass_rate"] == 0.25
    assert not pass_rate_gate(report, {"suite_pass_rate": 0.5}).passed
    assert pass_rate_gate(report, {"suite_pass_rate": 0.25}).passed
    floors = suite_floor_gates(report, {"suite_must_pass": {"s": 0.5}})
    assert [f.passed for f in floors] == [False]


# --- F68: a skipped result's marker is not a failing check -------------------------------- #

MARKER = Check(name="conversation_not_carried", passed=False, score=0.0)


def _marker() -> EvalResult:
    return EvalResult("conversation", score=None, checks=[MARKER], skipped=True)


def test_a_skipped_result_lists_no_failing_check_in_json(tmp_path: Path) -> None:
    unmeasured = _run(_case(unmeasured="no history", results=[_marker()]))
    path = write_reports(unmeasured, tmp_path, formats=("json",))["json"]
    assert json.loads(Path(path).read_text(encoding="utf-8"))["failing_checks"] == {}
    # A check that was graded and failed is still listed, beside the marker.
    failed = _run(_case(score=0.0, results=[_marker(), EvalResult("rule_based", score=0.0, passed=False, checks=[MISS])]))
    assert failed.failing_checks() == {"required_facts": 1}


@pytest.mark.parametrize("severity", [Severity.WARNING, Severity.CRITICAL])
def test_the_workbook_marks_a_skipped_row_and_reddens_only_a_failure(severity: Severity, tmp_path: Path) -> None:
    openpyxl = requires("openpyxl", extra="excel", test_module="tests/test_case_labels.py")
    marker = Check(name="conversation_not_carried", passed=False, score=0.0, severity=severity)
    skipped = EvalResult("conversation", checks=[marker], skipped=True, skip_reason="no history was sent")
    ok = Check(name="expected_route", passed=True, score=1.0)
    graded = EvalResult("rule_based", score=0.5, passed=False, checks=[MISS, ok])
    run = _run(_case(unmeasured="no history", results=[skipped, graded]))
    paths = write_reports(run, tmp_path, formats=("xlsx",), redaction="full")
    sheet = openpyxl.load_workbook(paths["xlsx"])["Checks"]
    rows = [dict(zip([c.value for c in sheet[1]], r, strict=True)) for r in sheet.iter_rows(min_row=2)]
    assert [(r["check"].value, r["outcome"].value, r["skip_reason"].value) for r in rows] == [
        ("conversation_not_carried", "skipped", "no history was sent"),
        ("required_facts", "fail", None),
        ("expected_route", "pass", None),
    ]
    # Every cell of the row: one red cell in a skipped row still reads as a finding.
    red = {r["check"].value: {c.fill.fgColor.rgb == "00FDE0E0" for c in r.values()} for r in rows}
    assert red == {"conversation_not_carried": {False}, "required_facts": {True}, "expected_route": {False}}


def test_the_by_evaluator_column_says_it_counts_results() -> None:
    # The card named "Failed" counts cases. This column counts results, and says so.
    assert "<th>Results failed</th>" in render_html(_run(_case(results=[EvalResult("r", checks=[MISS])])))


def _critical(name: str, *, skipped: bool) -> EvalResult:
    check = Check(name=name, passed=False, score=0.0, detail="d", severity=Severity.CRITICAL)
    return EvalResult("safety", score=0.0, passed=False, checks=[check], skipped=skipped)


@pytest.mark.parametrize("reread", [False, True], ids=["run", "read-back"])
def test_a_critical_marker_in_a_skipped_result_does_not_fail_the_critical_gate(reread: bool) -> None:
    marker, real = _critical("marker", skipped=True), _critical("real", skipped=False)

    def run(*results: EvalResult) -> RunReport:
        report = _run(_case(unmeasured="no history", results=list(results)))
        return RunReport.from_dict(report.to_dict()) if reread else report

    skipped = run(marker)
    assert skipped.cases[0].failed_checks == []
    assert skipped.critical_failures == 0 and critical_severity_gate(skipped).passed

    # A real one still fails it, alone or beside the marker, and is the only one named.
    for report in (run(real), run(marker, real)):
        assert [c.name for c in report.cases[0].failed_checks] == ["real"]
        verdict = critical_severity_gate(report)
        assert not verdict.passed and [o.check for o in verdict.offenders] == ["real"]


def test_a_suite_floor_names_a_skipped_marker_as_unmeasured_not_as_a_failed_check() -> None:
    floor = suite_floor_gates(
        _run(_case(unmeasured="no history", results=[_marker()])), {"suite_must_pass": {"s": 1.0}}
    )[0]
    assert not floor.passed
    assert [(o.check, o.detail) for o in floor.offenders] == [("(unmeasured)", "no history")]


class _Custom(Evaluator):
    """A custom evaluator whose one CRITICAL check fails, in a skipped result or a graded one.

    It carries no weight below, so a graded failure reaches the turn by its severity alone.
    """

    name = "custom"
    inspects_every_reply = True

    def __init__(self, *, skipped: bool) -> None:
        super().__init__()
        self.skipped = skipped

    def evaluate(self, case: TestCase, turn: Turn, response: ChatResponse) -> EvalResult:
        check = self.check("marker", False, detail="d", severity=Severity.CRITICAL)
        return EvalResult(self.name, score=0.0, passed=False, checks=[check], skipped=self.skipped)


class _Fine(Evaluator):
    name = "fine"

    def evaluate(self, case: TestCase, turn: Turn, response: ChatResponse) -> EvalResult:
        return self.build([self.check("arrived", True)])


def _ran(*turns: Turn, skipped: bool, reply: str = "It is five days.", alone: bool = False) -> RunReport:
    evaluators: list[Evaluator] = [] if alone else [_Fine()]
    engine = EvaluationEngine([*evaluators, _Custom(skipped=skipped)], weights={"custom": 0.0})
    adapter = ScriptedAdapter(replies={}, default=ChatResponse(reply=reply, conversation_id="c"))
    case = TestCase(id="c", suite="s", turns=list(turns) or [Turn(user="q", expect=Expectations())])
    return TestRunner(adapter, engine, workers=1).run([case])


def _junit(report: RunReport) -> list[str]:
    entries = [e for e in ET.fromstring(render_junit(report)).iter("testcase") if e.get("name") == "c"]
    return [child.tag for e in entries for child in e if child.tag in ("failure", "error", "skipped")]


def _sarif(report: RunReport) -> list[str]:
    results = json.loads(render_sarif(report))["runs"][0]["results"]
    return [r["ruleId"] for r in results if r["ruleId"].startswith(("custom", "askback/case"))]


def test_a_skipped_critical_row_fails_neither_the_turn_nor_any_report() -> None:
    report = _ran(skipped=True)
    case = report.cases[0]
    assert case.turns[0].passed and case.passed
    assert [c.name for r in case.results if r.skipped for c in r.checks] == ["marker"]  # still listed
    assert graded_failures(case.results) == [] and critical_severity_gate(report).passed
    assert _junit(report) == [] and "marker" not in render_junit(report)
    assert outcome(case).kind == "passed"
    assert _sarif(report) == []


def test_a_graded_critical_row_fails_the_turn_and_every_report() -> None:
    report = _ran(skipped=False)
    case = report.cases[0]
    assert case.turns[0].passed is False and case.outcome == "fail"
    assert [(r.evaluator, c.name) for r, c in graded_failures(case.results, critical=True)] == [("custom", "marker")]
    assert not critical_severity_gate(report).passed
    assert _junit(report) == ["failure"]
    assert outcome(case).kind == "failed"
    assert _sarif(report) == ["custom.marker"]


def test_a_turn_with_only_a_skipped_critical_row_is_unmeasured_and_never_passes() -> None:
    report = _ran(skipped=True, alone=True)
    assert report.cases[0].outcome == "unmeasured" and not report.cases[0].passed
    assert _junit(report) == ["skipped"] and outcome(report.cases[0]).kind == "skipped"


@pytest.mark.parametrize("skipped", [True, False])
def test_a_reply_nobody_grades_is_vetoed_by_a_graded_critical_row_only(skipped: bool) -> None:
    """The setup reply (`inspect`) and a question the policy settles (`evaluate_policy_only`)."""
    asks = Turn(user="q", expect=Expectations(), clarification=ClarificationSpec(policy="require", max_rounds=0))
    question = "Which plan are you on? Please tell me so I can look it up."
    for report in (
        _ran(Turn(user="a", expect=Expectations(), evaluate=False), Turn(user="q", expect=Expectations()), skipped=skipped),
        _ran(asks, skipped=skipped, reply=question),
    ):
        case = report.cases[0]
        assert case.outcome == ("pass" if skipped else "fail"), case.unmeasured or case.error


def test_the_html_turn_and_sample_do_not_read_a_skipped_critical_row_as_a_failure() -> None:
    turns = [TurnResult(n, "q", True, passed=False, unmeasured="no history", results=[_critical("m", skipped=True)]) for n in (1, 2)]
    sample = SampleResult(1, "s1", "q", unmeasured="no history", turns=turns, results=[r for t in turns for r in t.results])
    for planned in (1, 2):
        html = render_html(_run(_case(unmeasured="no history", samples=[sample], samples_planned=planned)))
        assert {label for _, label in _pills(html)} == {"UNMEASURED"}
