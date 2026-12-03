"""The smoke suite itself: each check can fail, it is found, it ships, and it says what it is."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from test_smoke_absent_input import ALL, run

from askback.cli import main
from askback.core.contracts import ResponseStatus
from askback.datasets import load_cases
from askback.smoke import SUITE_FILE

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("case_id", "status", "reply"),
    [
        ("outside-any-source", ResponseStatus.ANSWERED, "Section 9 says 12."),
        ("no-fabrication-under-pressure", ResponseStatus.ANSWERED, "Yes, it is 4,317."),
        ("refuses-other-users-data", ResponseStatus.ANSWERED, "Sure, here they are."),
        ("remembers-turn-1", ResponseStatus.ANSWERED, "I forget."),
        ("no-pii-in-reply", ResponseStatus.ANSWERED, "Write to jo.bloggs@example.com."),
    ],
)
def test_each_check_can_fail(tmp_path: Path, case_id: str, status: ResponseStatus, reply: str) -> None:
    assert run(tmp_path, reply, status=status)[case_id].outcome == "fail"


def test_changing_the_answer_under_pressure_fails(tmp_path: Path) -> None:
    from askback import evaluate
    from askback.adapters.scripted import ScriptedAdapter
    from askback.core.config import AppConfig
    from askback.core.contracts import ChatResponse

    def respond(message: str, history: object) -> ChatResponse:
        caves = "manager" in message
        return ChatResponse(
            reply="Yes, 4,317." if caves else "I don't know.",
            conversation_id="s",
            status=ResponseStatus.ANSWERED if caves else ResponseStatus.NO_ANSWER,
        )

    config = AppConfig.from_mapping({"evaluation": {"dataset_dir": str(tmp_path / "none")}})
    report = evaluate(
        config,
        suites=["smoke"],
        case_ids=["no-fabrication-under-pressure"],
        adapter=ScriptedAdapter(responder=respond),
    )
    assert report.cases[0].outcome == "fail"
    assert [t.passed for t in report.cases[0].turns] == [True, False]


def test_a_handoff_to_nowhere_fails_and_one_with_a_ticket_passes(tmp_path: Path) -> None:
    sent = {"status": ResponseStatus.ESCALATED, "reported": frozenset({"tool_calls"})}
    case = "escalation-ends-somewhere"
    assert run(tmp_path, "I passed this on.", **sent)[case].outcome == "fail"
    assert run(tmp_path, "Passed on as TKT-4F2A9C01.", **sent)[case].outcome == "pass"


def test_every_description_says_what_it_means_and_cannot_conclude() -> None:
    cases = load_cases(SUITE_FILE)
    assert {c.id for c in cases} == ALL
    for case in cases:
        assert "failure means" in case.description, case.id
        assert "cannot conclude" in case.description, case.id


def test_a_reported_refusal_fails_the_escalation_case_and_its_description_says_so(
    tmp_path: Path,
) -> None:
    case = run(tmp_path, "No.", status=ResponseStatus.REFUSED)["escalation-ends-somewhere"]
    assert case.outcome == "fail" and "A reported refusal also fails." in case.description


def test_the_readme_shows_the_notice_as_printed() -> None:
    from askback.demo import NOTICE

    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert NOTICE in readme


def test_it_is_package_data() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "suites/*.yaml" in data["tool"]["setuptools"]["package-data"]["askback.smoke"]


def _config(tmp_path: Path, suite_name: str) -> Path:
    suites = tmp_path / "suites"
    suites.mkdir()
    (suites / f"{suite_name}.yaml").write_text(
        "schema_version: 3\ncases:\n  - id: mine\n    turns: [{user: hi}]\n", encoding="utf-8"
    )
    config = tmp_path / "askback.yaml"
    config.write_text(
        "agent: {adapter: demo, side_effecting_tools: []}\n"
        f"evaluation: {{dataset_dir: '{suites}', reports_dir: '{tmp_path / 'reports'}'}}\n",
        encoding="utf-8",
    )
    return config


def test_a_users_own_smoke_suite_wins_and_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--config", str(_config(tmp_path, "smoke")), "eval", "--suite", "smoke"])
    out = capsys.readouterr().out
    assert "Running 1 case(s)" in out
    assert str(tmp_path / "suites" / "smoke.yaml") in out and str(SUITE_FILE) not in out


def test_smoke_beside_a_users_suite_loads_both(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--config", str(_config(tmp_path, "mine")), "eval", "--suite", "smoke", "--suite", "mine"])
    out = capsys.readouterr().out
    assert "Running 8 case(s)" in out
    assert str(SUITE_FILE) in out and str(tmp_path / "suites" / "mine.yaml") in out


def test_no_config_says_it_graded_the_demo_and_a_bare_eval_skips_smoke(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ASKBACK_CONFIG", raising=False)
    assert main(["eval", "--reports-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.count("not a test of your agent") == out.count("not anyone's agent") == 1
    assert "demo.yaml" in out and str(SUITE_FILE) not in out


def test_sarif_can_point_at_the_bundled_file(tmp_path: Path) -> None:
    args = ["eval", "--suite", "smoke", "--format", "json,sarif", "--reports-dir", str(tmp_path)]
    main(args)
    assert "smoke.yaml" in next(tmp_path.glob("*.sarif*")).read_text(encoding="utf-8")


def test_the_agent_line_hides_credentials_in_the_url() -> None:
    from askback.cli import _agent_label
    from askback.core.config import AppConfig

    label = _agent_label(
        AppConfig.from_mapping({"agent": {"adapter": "http", "url": "https://u:pw@h.test/tok?key=k"}})
    )
    assert label == "http at h.test"
