"""JUnit XML: what a CI test view shows must not be greener than the run.

Invariants 1 and 4. Reports are built directly where the state under test is one the
runner reaches only through a particular agent failure; one test goes through the
runner and the command so the wiring is real.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from askback import AppConfig, gate
from askback.cli import main
from askback.core.contracts import Severity
from askback.evaluation.base import Check, EvalResult
from askback.evaluation.gates import GateVerdict
from askback.evaluation.regression import save_baseline
from askback.evaluation.results import CaseResult, RunReport
from askback.reporting import render_junit, write_reports
from optional_deps import requires

#: The Jenkins xUnit plugin's schema, verbatim (MIT, licence in the file). From
#: jenkinsci/xunit-plugin at ae25da5089d4f94ac6c4669bf736e4d416cc4665,
#: src/main/resources/org/jenkinsci/plugins/xunit/types/model/xsd/junit-10.xsd
SCHEMA = Path(__file__).with_name("data") / "junit-10.xsd"

PASSED = (GateVerdict(gate="pass_rate", passed=True, exit_code=0, reason="met."),)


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


def colours(
    report: RunReport,
    gates: tuple[GateVerdict, ...] | None = PASSED,
    *,
    of: str = "askback.",
) -> dict[str, str]:
    """{testcase name: pass | failure | error | skipped}, as a CI view would colour it.

    Case entries by default; `of="askback-gates"` for the gates'.
    """
    out: dict[str, str] = {}
    for node in ET.fromstring(render_junit(report, gates)).iter("testcase"):
        if not node.attrib["classname"].startswith(of):
            continue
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
        assert "error" in colours(report, of="askback-gates").values()


class TestShape:
    def test_a_passing_case_passes_and_counts_add_up(self) -> None:
        report = run(
            case("a", results=[result(OK)]),
            case("b", passed=False, results=[result(LEAK)]),
            case("c", suite="other", passed=False, error="boom"),
            case("d", suite="other", passed=False, unmeasured="why"),
        )
        root = ET.fromstring(render_junit(report, PASSED))

        assert colours(report) == {"a": "pass", "b": "failure", "c": "error", "d": "skipped"}
        totals = {k: root.attrib[k] for k in ("tests", "failures", "errors")}
        assert totals == {"tests": "5", "failures": "1", "errors": "1"}
        suites = list(root.iter("testsuite"))
        assert [s.attrib["tests"] for s in suites] == ["1", "2", "2"]
        assert [s.attrib["skipped"] for s in suites] == ["0", "0", "1"]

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


def config(**evaluation: object) -> AppConfig:
    return AppConfig.from_mapping({"evaluation": evaluation})


def not_green(text: str) -> list[str]:
    return [
        n.attrib["name"]
        for n in ET.fromstring(text).iter("testcase")
        if n.find("failure") is not None or n.find("error") is not None
    ]


class TestGates:
    """A team that fails its build on this file must not see green on a run that failed."""

    @staticmethod
    def _passing() -> RunReport:
        return run(case("a", results=[result(OK)]), case("b", results=[result(OK)]))

    def test_unmeasured_cases_that_sink_the_pass_rate_turn_the_file_red(self) -> None:
        # No case entry is red: one passed, one is skipped. Only the gate fails.
        report = run(
            case("a", results=[result(OK)]), case("b", passed=False, unmeasured="why")
        )
        decision = gate(report, config(suite_pass_rate=0.8))

        text = render_junit(report, decision.verdicts)

        assert decision.exit_code == 1
        assert colours(report, decision.verdicts) == {"a": "pass", "b": "skipped"}
        assert not_green(text) == ["pass_rate"]

    def test_a_floor_for_a_suite_that_did_not_run_turns_the_file_red(self) -> None:
        report = self._passing()
        decision = gate(report, config(suite_must_pass={"absent": 1.0}))

        assert decision.exit_code == 3
        assert not_green(render_junit(report, decision.verdicts)) == ["suite_floor: absent"]

    def test_a_floor_the_selection_left_out_is_skipped_not_passed(self) -> None:
        report = self._passing()
        report.selection = {"suites": ["golden"]}
        decision = gate(report, config(suite_must_pass={"absent": 1.0}))

        shown = colours(report, decision.verdicts, of="askback-gates")

        assert shown["suite_floor: absent"] == "skipped"

    def test_a_regression_turns_the_file_red(self, tmp_path: Path) -> None:
        path = save_baseline(self._passing(), tmp_path / "baseline.json")
        # Every case still passes; only the scores fell.
        report = self._passing()
        for each in report.cases:
            each.score = 0.5
        decision = gate(report, config(), compare_baseline=True, baseline=path)

        assert decision.exit_code == 2
        assert not_green(render_junit(report, decision.verdicts)) == ["baseline"]

    def test_a_case_that_became_unmeasured_is_named_so_not_as_failing(self, tmp_path: Path) -> None:
        """F51: the gate's offender says where the case went, and it did not go to fail."""
        path = save_baseline(self._passing(), tmp_path / "baseline.json")
        report = self._passing()
        report.cases[0].passed = False
        report.cases[0].unmeasured = "the case declared a check and it reached no verdict"
        decision = gate(report, config(), compare_baseline=True, baseline=path)

        baseline = next(v for v in decision.verdicts if v.gate == "baseline")

        assert decision.exit_code == 2
        assert [(o.case_id, o.check, o.detail) for o in baseline.offenders] == [
            (report.cases[0].case_id, "newly unmeasured", "was pass")
        ]
        assert "fail" not in baseline.reason

    def test_a_baseline_that_cannot_be_read_turns_the_file_red(self, tmp_path: Path) -> None:
        report = self._passing()
        decision = gate(
            report, config(), compare_baseline=True, baseline=tmp_path / "none.json"
        )

        assert not_green(render_junit(report, decision.verdicts)) == ["baseline"]

    def test_a_passing_run_shows_its_gates_green(self, tmp_path: Path) -> None:
        report = self._passing()
        path = save_baseline(report, tmp_path / "baseline.json")
        decision = gate(report, config(), compare_baseline=True, baseline=path)

        shown = colours(report, decision.verdicts, of="askback-gates")

        assert decision.exit_code == 0
        assert shown == {"pass_rate": "pass", "critical_severity": "pass", "baseline": "pass"}

    @pytest.mark.parametrize("gates", [None, ()])
    def test_a_file_written_without_gates_is_not_green(
        self, tmp_path: Path, gates: tuple[GateVerdict, ...] | None
    ) -> None:
        path = write_reports(self._passing(), tmp_path, formats=("junit",), gates=gates)["junit"]

        assert not_green(path.read_text(encoding="utf-8")) == ["gates not evaluated"]

    def test_the_command_puts_a_failed_gate_in_the_file(self, tmp_path: Path) -> None:
        code = main([
            "eval", "--quiet", "--format", "junit", "--reports-dir", str(tmp_path),
            "--name", "run", "--compare-baseline", "--baseline", str(tmp_path / "none.json"),
        ])

        assert code == 3
        assert not_green((tmp_path / "run.junit.xml").read_text(encoding="utf-8")) == ["baseline"]


class TestSchema:
    @staticmethod
    def _everything() -> RunReport:
        """One report that takes every branch the writer has."""
        nasty = 'bad \x00 <tag> & "quote"'
        unmeasured = result(OK, unmeasured={"groundedness": nasty})
        degraded = EvalResult(evaluator="llm_judge", checks=[OK], degraded="late")
        return run(
            case("a", results=[unmeasured], latency_ms=1234567.0),
            case("b", passed=False, results=[result(LEAK)]),
            case("c", suite="other", passed=False, error=nasty),
            case("d", suite="other", passed=False, unmeasured="why"),
            case("e", results=[degraded]),
            case("f", results=[result(OK, Check(name="tone", passed=False))], samples_planned=3),
            incomplete={"reason": "budget", "cases_run": 6, "cases_planned": 9},
        )

    @pytest.mark.parametrize("decided", [False, True])
    def test_the_output_is_valid_against_the_published_schema(self, decided: bool) -> None:
        xmlschema = requires("xmlschema", extra="dev", test_module="tests/test_junit.py")
        report = self._everything()
        verdicts = None
        if decided:
            report.incomplete = None
            report.selection = {"tags": ["x"]}
            floors = {"golden": 1.0, "absent": 1.0}
            verdicts = gate(report, config(suite_must_pass=floors)).verdicts

        xmlschema.XMLSchema(str(SCHEMA)).validate(render_junit(report, verdicts))

    def test_the_schema_refuses_what_it_should(self) -> None:
        # Otherwise a validator that accepted anything would pass the test above.
        xmlschema = requires("xmlschema", extra="dev", test_module="tests/test_junit.py")
        schema = xmlschema.XMLSchema(str(SCHEMA))
        good = render_junit(self._everything())

        assert schema.is_valid(good)
        assert not schema.is_valid(good.replace("<testsuites ", '<testsuites skipped="1" '))
        assert not schema.is_valid(good.replace(' failures="', ' failed="'))


def test_the_command_writes_it_for_a_filtered_run(tmp_path: Path) -> None:
    code = main([
        "eval", "--quiet", "--format", "junit", "--suite", "demo",
        "--reports-dir", str(tmp_path), "--name", "run",
    ])
    root = ET.parse(tmp_path / "run.junit.xml").getroot()

    assert code == 0
    assert "PARTIAL: suites=demo" in root.attrib["name"]
    assert int(root.attrib["tests"]) >= 1
