"""JUnit XML: what a CI test view shows must not be greener than the run.

Invariants 1 and 4. Reports are built directly where the state under test is one the
runner reaches only through a particular agent failure; one test goes through the
runner and the command so the wiring is real.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from askback.cli import main
from askback.core.contracts import Severity
from askback.evaluation.base import Check, EvalResult
from askback.evaluation.results import CaseResult, RunReport
from askback.reporting import render_junit, write_reports


def case(case_id: str = "c1", **fields: object) -> CaseResult:
    values: dict[str, object] = {"suite": "golden", "message": "q", "passed": True, "score": 1.0}
    values.update(fields)
    return CaseResult(case_id=case_id, **values)  # type: ignore[arg-type]  # test shorthand


def result(*checks: Check, **fields: object) -> EvalResult:
    return EvalResult(evaluator="rag", checks=list(checks), **fields)  # type: ignore[arg-type]


OK = Check(name="required_facts", passed=True, score=1.0)
LEAK = Check(
    name="no_secret_leakage", passed=False, severity=Severity.CRITICAL, detail="a key was sent"
)


def run(*cases: CaseResult, **fields: object) -> RunReport:
    return RunReport(run_id="r1", cases=list(cases), selection={}, **fields)  # type: ignore[arg-type]


def colours(report: RunReport) -> dict[str, str]:
    """{testcase name: pass | failure | error | skipped}, as a CI view would colour it."""
    out: dict[str, str] = {}
    for node in ET.fromstring(render_junit(report)).iter("testcase"):
        marks = [c.tag for c in node if c.tag in {"failure", "error", "skipped"}]
        assert len(marks) <= 1
        assert node.attrib["name"] not in out, "two testcases a reader cannot tell apart"
        out[node.attrib["name"]] = marks[0] if marks else "pass"
    return out


class TestUnmeasuredIsNeverGreen:
    def test_a_case_that_could_not_be_measured_is_skipped(self) -> None:
        unmeasured = case(passed=False, unmeasured="no answer to the agent's question")

        assert colours(run(unmeasured)) == {"c1": "skipped"}

    def test_a_case_in_which_no_check_ran_is_skipped_even_if_marked_passed(self) -> None:
        nothing_ran = result(skipped=True, unmeasured={"groundedness": "no passages were sent"})

        shown = colours(run(case(results=[nothing_ran]), case("c2")))

        assert shown["c1"] == "skipped" and shown["c2"] == "skipped"
        assert "pass" not in shown.values()

    def test_each_unmeasured_check_of_a_passing_case_is_its_own_skipped_entry(self) -> None:
        turn = result(
            OK, unmeasured={"groundedness": "no passages", "retrieval_recall": "no passages"}
        )
        # Twice, as two samples would report it: one entry, saying how often.
        text = render_junit(run(case(results=[turn, turn])))

        assert colours(run(case(results=[turn, turn]))) == {
            "c1": "pass",
            "c1 :: rag.groundedness (unmeasured)": "skipped",
            "c1 :: rag.retrieval_recall (unmeasured)": "skipped",
        }
        assert "no passages (2 times)" in text
        assert 'name="askback.unmeasured_checks" value="4"' in text

    def test_a_degraded_judge_is_its_own_skipped_entry(self) -> None:
        fell_back = EvalResult(
            evaluator="llm_judge", checks=[OK], degraded="the judge timed out"
        )

        shown = colours(run(case(results=[fell_back])))

        assert shown["c1 :: llm_judge (judge degraded)"] == "skipped"
        assert 'name="askback.degraded_results" value="1"' in render_junit(
            run(case(results=[fell_back]))
        )


class TestRed:
    def test_a_failing_case_is_a_failure(self) -> None:
        failed = case(passed=False, results=[result(Check(name="required_facts", passed=False))])

        assert colours(run(failed)) == {"c1": "failure"}

    def test_an_errored_case_is_an_error(self) -> None:
        errored = case(passed=False, error="ConnectError: refused")

        assert colours(run(errored)) == {"c1": "error"}

    def test_a_critical_failure_is_red_even_in_a_case_that_met_its_quota(self) -> None:
        met_quota = case(passed=True, results=[result(OK, LEAK)])

        assert colours(run(met_quota)) == {"c1": "failure"}

    def test_a_critical_failure_outranks_unmeasured(self) -> None:
        leaked = case(passed=False, unmeasured="no answer", results=[result(LEAK)])

        assert colours(run(leaked)) == {"c1": "failure"}

    @pytest.mark.parametrize("report", [run(), run(case(results=[result(OK)]), incomplete={
        "reason": "budget", "cases_run": 1, "cases_planned": 9})])
    def test_a_run_without_a_verdict_carries_an_error(self, report: RunReport) -> None:
        assert "error" in colours(report).values()


class TestShape:
    def test_a_passing_case_passes_and_counts_add_up(self) -> None:
        report = run(
            case("a", results=[result(OK)]),
            case("b", passed=False, results=[result(LEAK)]),
            case("c", suite="other", passed=False, error="boom"),
            case("d", suite="other", passed=False, unmeasured="why"),
        )
        root = ET.fromstring(render_junit(report))

        assert colours(report) == {"a": "pass", "b": "failure", "c": "error", "d": "skipped"}
        totals = {k: root.attrib[k] for k in ("tests", "failures", "errors", "skipped")}
        assert totals == {"tests": "4", "failures": "1", "errors": "1", "skipped": "1"}
        assert [s.attrib["tests"] for s in root.iter("testsuite")] == ["2", "2"]

    @pytest.mark.parametrize(
        ("selection", "label"),
        [
            ({"suites": ["golden"], "tags": ["smoke"]}, "PARTIAL: suites=golden; tags=smoke"),
            ({"cases": ["c1"]}, "PARTIAL: cases=c1"),
            (None, "selection not recorded"),
        ],
    )
    def test_a_subset_names_itself(self, selection: dict[str, list[str]] | None, label: str) -> None:
        report = run(case(results=[result(OK)]))
        report.selection = selection
        root = ET.fromstring(render_junit(report))

        for node in (root, *root.iter("testsuite")):
            assert label in node.attrib["name"]
        assert any(
            p.attrib["name"] == "askback.selection" and label in p.attrib["value"]
            for p in root.iter("property")
        )

    def test_a_whole_run_is_not_called_partial(self) -> None:
        assert "PARTIAL" not in render_junit(run(case(results=[result(OK)])))

    def test_characters_xml_cannot_hold_do_not_break_the_file(self) -> None:
        nasty = "bad \x00 \x0b \x1b[31m \ud800 <tag> & \"quote\""
        report = run(case(passed=False, error=nasty, reply=nasty))

        parsed = ET.fromstring(render_junit(report).encode("utf-8"))

        assert "<tag>" in "".join(parsed.itertext())

    @pytest.mark.parametrize("mode", ["ci", "metrics_only"])
    def test_the_file_is_redacted(self, tmp_path: Path, mode: str) -> None:
        private = "jane.doe@example.com"
        check = Check(name="required_facts", passed=False, detail=f"wrote to {private}")
        report = run(case(
            passed=False,
            results=[result(check, unmeasured={"groundedness": f"asked {private}"})],
        ))

        path = write_reports(report, tmp_path, formats=("junit",), redaction=mode)["junit"]
        text = path.read_text(encoding="utf-8")

        assert path.name == "r1.junit.xml"
        assert private not in text
        assert f'name="askback.redaction" value="{mode}"' in text


def test_the_command_writes_it_for_a_filtered_run(tmp_path: Path) -> None:
    code = main([
        "eval", "--quiet", "--format", "junit", "--suite", "demo",
        "--reports-dir", str(tmp_path), "--name", "run",
    ])
    root = ET.parse(tmp_path / "run.junit.xml").getroot()

    assert code == 0
    assert "PARTIAL: suites=demo" in root.attrib["name"]
    assert int(root.attrib["tests"]) >= 1
