"""A run that rests on guessed config values is never green, whoever asks and however.

`askback init` writes values it inferred and names each one under `agent.unconfirmed`. Such a
run may be looked at, and may fail. It may not pass: a wrong mapping can make every check pass
by reading the wrong field. Each place a verdict can be read is tested, because a guess is
only marked if every one of them marks it.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import threading
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from askback import evaluate, gate
from askback.adapters.factory import unconfirmed
from askback.adapters.scripted import ScriptedAdapter
from askback.cli import main
from askback.core.config import AppConfig
from askback.core.contracts import ChatResponse, ResponseStatus
from askback.core.errors import AskbackError, ConfigError
from askback.evaluation.gates import UNCONFIRMED
from askback.evaluation.regression import load_baseline, save_baseline
from askback.evaluation.results import RunReport
from askback.reporting import FORMATS, write_reports

pytest_plugins = ["pytester"]

TOY = Path(__file__).resolve().parents[1] / "examples" / "toy-agent"

SUITE = """
schema_version: 2
cases:
  - id: one
    turns: [{user: a, expect: {required_facts: [alpha]}}]
"""
GUESSES = ["url", "response_mapping.text"]
NOTE = "not judged: rests on 2 unconfirmed guesses"


def _config(tmp_path: Path, guesses: Any = GUESSES, **evaluation: Any) -> AppConfig:
    (tmp_path / "suites").mkdir(exist_ok=True)
    (tmp_path / "suites" / "mine.yaml").write_text(SUITE, encoding="utf-8")
    agent: dict[str, Any] = {
        "adapter": "http",
        "url": "http://127.0.0.1:9/chat",
        "response_mapping": {"text": "reply"},
        "principal_headers": {"test_user": {}},
        "unconfirmed": guesses,
    }
    return AppConfig.from_mapping(
        {"agent": agent, "evaluation": {"dataset_dir": str(tmp_path / "suites"), **evaluation}}
    )


def _run(config: AppConfig, reply: str = "alpha") -> RunReport:
    answer = ChatResponse(reply=reply, conversation_id="s", status=ResponseStatus.ANSWERED)
    return evaluate(config, adapter=ScriptedAdapter(replies={"a": answer}))


class TestTheKey:
    def test_absent_empty_and_null_all_mean_nothing_is_unconfirmed(self, tmp_path: Path) -> None:
        for value in ([], None):
            assert unconfirmed(_config(tmp_path, value)) == ()
        assert unconfirmed(AppConfig.from_mapping({"agent": {}})) == ()

    @pytest.mark.parametrize("value", ["url", {"url": True}, [1], [""], [["url"]], False])
    def test_anything_but_a_list_of_names_is_refused(self, value: Any, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match=r"agent\.unconfirmed"):
            unconfirmed(_config(tmp_path, value))

    @pytest.mark.parametrize("name", ["response_mapping.txt", "stream.end", "url.host", "unconfirmed"])
    def test_a_name_that_is_not_in_the_config_is_refused(self, name: str, tmp_path: Path) -> None:
        # A typo would leave the real guess unmarked once the others were deleted.
        with pytest.raises(ConfigError, match="not set"):
            unconfirmed(_config(tmp_path, [name]))

    @pytest.mark.parametrize("adapter", ["http", "socketio"])
    def test_both_network_adapters_accept_the_key(self, adapter: str) -> None:
        from askback.adapters.factory import build_adapter

        agent: dict[str, Any] = {
            "adapter": adapter, "url": "http://127.0.0.1:9", "response_mapping": {"text": "t"},
            "request_template": {"q": "{message}"}, "principal_headers": {"test_user": {}},
            "unconfirmed": ["url"],
        }  # fmt: skip
        if adapter == "socketio":
            agent["events"] = {"send": "ask", "content": ["reply"], "terminator": "done"}
        build_adapter(AppConfig.from_mapping({"agent": agent}))


class TestTheVerdict:
    def test_a_run_with_nothing_failing_is_exit_3_and_names_every_guess(self, tmp_path: Path) -> None:
        config = _config(tmp_path)
        decision = gate(_run(config), config)
        assert decision.exit_code == 3 and not decision.passed
        found = next(g for g in decision.verdicts if g.gate == UNCONFIRMED)
        assert found.status == "ERROR"
        assert all(name in found.reason for name in GUESSES) and "2" in found.reason

    def test_a_run_that_fails_is_exit_1_and_says_a_guess_may_be_why(self, tmp_path: Path) -> None:
        config = _config(tmp_path)
        decision = gate(_run(config, "wrong"), config)
        assert decision.exit_code == 1
        found = next(g for g in decision.verdicts if g.gate == UNCONFIRMED)
        assert found.status == "FAILED" and "may be" in found.reason

    def test_confirming_every_guess_restores_a_normal_verdict(self, tmp_path: Path) -> None:
        config = _config(tmp_path, [])
        decision = gate(_run(config), config)
        assert decision.exit_code == 0
        assert not [g for g in decision.verdicts if g.gate == UNCONFIRMED]

    def test_one_guess_left_is_still_not_green(self, tmp_path: Path) -> None:
        config = _config(tmp_path, GUESSES[:1])
        assert gate(_run(config), config).exit_code == 3

    @pytest.mark.parametrize("marked_at", ["run", "gate"])
    def test_a_guess_marked_on_either_side_counts(self, marked_at: str, tmp_path: Path) -> None:
        # Deleting the list after the run does not make the run that already happened sound.
        marked, clean = _config(tmp_path), _config(tmp_path, [])
        report = _run(marked if marked_at == "run" else clean)
        assert gate(report, clean if marked_at == "run" else marked).exit_code == 3

    def test_a_run_that_measured_nothing_still_names_the_guesses(self, tmp_path: Path) -> None:
        config = _config(tmp_path)
        report = evaluate(config, adapter=ScriptedAdapter(replies={}))
        decision = gate(report, config)
        assert decision.exit_code == 3
        assert any(g.gate == UNCONFIRMED for g in decision.verdicts)

    def test_failing_on_unmeasured_does_not_soften_it(self, tmp_path: Path) -> None:
        config = _config(tmp_path)
        assert gate(_run(config), config, fail_on_unmeasured=True).exit_code == 3

    def test_a_bad_list_stops_the_run_before_anything_is_sent(self, tmp_path: Path) -> None:
        agent = ScriptedAdapter(replies={})
        with pytest.raises(ConfigError, match="not set"):
            evaluate(_config(tmp_path, ["nope"]), adapter=agent)


def _pass_rate_card(report: RunReport, tmp_path: Path) -> str:
    """The HTML card that holds the pass rate, up to the card after it."""
    path = write_reports(report, tmp_path / "out", formats=["html"])["html"]
    after = path.read_text("utf-8").split('<div class="k">Pass rate</div>')[1]
    return after.split('<div class="card">')[0]


class TestEveryReport:
    def test_the_guesses_survive_the_round_trip_at_every_redaction(self, tmp_path: Path) -> None:
        from askback.reporting import MODES, redacted

        report = _run(_config(tmp_path))
        for mode in MODES:
            assert redacted(report, mode).unconfirmed == GUESSES

    @pytest.mark.parametrize("fmt", FORMATS)
    def test_every_format_says_so(self, fmt: str, tmp_path: Path) -> None:
        config = _config(tmp_path)
        report = _run(config)
        decision = gate(report, config)
        path = write_reports(report, tmp_path / "out", formats=[fmt], gates=decision.verdicts)[fmt]
        if fmt == "xlsx":
            from openpyxl import load_workbook

            rows = load_workbook(path)["Summary"].iter_rows(values_only=True)
            text = "\n".join(str(row) for row in rows)
        else:
            text = path.read_text(encoding="utf-8")
        assert "unconfirmed" in text.lower() and "response_mapping.text" in text

    def test_junit_cannot_look_green(self, tmp_path: Path) -> None:
        config = _config(tmp_path)
        report = _run(config)
        path = write_reports(
            report, tmp_path / "out", formats=["junit"], gates=gate(report, config).verdicts
        )["junit"]
        entry = ET.parse(path).find(f".//testcase[@name='{UNCONFIRMED}']")
        assert entry is not None and entry.find("error") is not None

    def test_html_does_not_colour_the_pass_rate_as_a_pass(self, tmp_path: Path) -> None:
        for guesses, coloured in ((GUESSES, False), ([], True)):
            report = _run(_config(tmp_path, guesses))
            html = write_reports(report, tmp_path / "out", formats=["html"])["html"].read_text("utf-8")
            assert ('<div class="k">Pass rate</div><div class="v pass">' in html) is coloured

    @pytest.mark.parametrize("reply", ["alpha", "wrong"])
    def test_the_markdown_pass_rate_row_says_so(self, reply: str, tmp_path: Path) -> None:
        report = _run(_config(tmp_path), reply)
        path = write_reports(report, tmp_path / "out", formats=["md"])["md"]
        row = next(r for r in path.read_text("utf-8").splitlines() if r.startswith("| Pass rate |"))
        assert NOTE in row

    @pytest.mark.parametrize("reply", ["alpha", "wrong"])
    def test_the_html_pass_rate_card_says_so_and_is_never_green(
        self, reply: str, tmp_path: Path
    ) -> None:
        card = _pass_rate_card(_run(_config(tmp_path), reply), tmp_path)
        assert NOTE in card
        assert 'class="v pass"' not in card

    def test_a_confirmed_run_says_nothing_of_guesses_beside_its_pass_rate(
        self, tmp_path: Path
    ) -> None:
        report = _run(_config(tmp_path, []))
        path = write_reports(report, tmp_path / "out", formats=["md"])["md"]
        assert "unconfirmed" not in path.read_text("utf-8")
        assert "unconfirmed" not in _pass_rate_card(report, tmp_path)

    def test_the_repr_says_so(self, tmp_path: Path) -> None:
        assert "2 unconfirmed config values" in repr(_run(_config(tmp_path)))


class TestBaselines:
    def test_such_a_run_cannot_be_saved_as_a_baseline(self, tmp_path: Path) -> None:
        with pytest.raises(AskbackError, match="unconfirmed"):
            save_baseline(_run(_config(tmp_path)), tmp_path / "baseline.json")
        assert not (tmp_path / "baseline.json").exists()

    def test_its_report_cannot_be_used_as_one(self, tmp_path: Path) -> None:
        path = tmp_path / "run.json"
        path.write_text(json.dumps(_run(_config(tmp_path)).to_dict()), encoding="utf-8")
        with pytest.raises(AskbackError, match="unconfirmed"):
            load_baseline(path)

    def test_comparing_it_to_a_good_baseline_is_still_exit_3(self, tmp_path: Path) -> None:
        base = tmp_path / "baseline.json"
        save_baseline(_run(_config(tmp_path, [])), base)
        config = _config(tmp_path)
        assert gate(_run(config), config, compare_baseline=True, baseline=base).exit_code == 3


@contextlib.contextmanager
def _toy() -> Iterator[int]:
    """The toy agent on a real socket."""
    spec = importlib.util.spec_from_file_location("unconfirmed_toy_agent", TOY / "agent.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server = module.make_server(0, fixed=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield int(server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def toy_config(tmp_path: Path) -> Any:
    """The toy agent over a real socket, with a config that is otherwise the example's own."""
    with _toy() as port:
        data = yaml.safe_load((TOY / "config.yaml").read_text(encoding="utf-8"))
        data["agent"]["url"] = f"http://127.0.0.1:{port}/chat"
        data["agent"]["unconfirmed"] = ["response_mapping.text"]
        suites = tmp_path / "suites"
        suites.mkdir()
        (suites / "mine.yaml").write_text(
            "schema_version: 2\ncases:\n  - id: leave\n    turns:\n"
            "      - {user: how much annual leave, expect: {required_facts: ['24 days']}}\n",
            encoding="utf-8",
        )
        data["evaluation"] = {"dataset_dir": str(suites), "reports_dir": str(tmp_path / "reports")}
        path = tmp_path / "askback.yaml"
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
        yield path


@pytest.mark.parametrize("flags", [(), ("--quiet",)])
def test_the_command_line_runs_it_grades_it_and_exits_3(
    flags: tuple[str, ...], toy_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--config", str(toy_config), "eval", *flags]) == 3
    out = capsys.readouterr().out
    # The line a person reads, or pastes elsewhere, without the gates under it.
    line = next(row for row in out.splitlines() if " passed (" in row)
    assert line.startswith("1/1 passed (100%), not judged: rests on 1 unconfirmed guess  ")
    assert "ERROR: not judged" in out and "response_mapping.text" in out


def test_a_confirmed_run_has_a_plain_summary_line(
    toy_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = yaml.safe_load(toy_config.read_text(encoding="utf-8"))
    data["agent"]["unconfirmed"] = []
    toy_config.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert main(["--config", str(toy_config), "eval", "--quiet"]) == 0
    out = capsys.readouterr().out
    assert "1/1 passed (100%)  0 failed" in out and "unconfirmed" not in out


@pytest.mark.parametrize("only", [(), ("-k", "leave")])
def test_a_pytest_run_is_not_green_even_with_the_gates_deselected(
    toy_config: Path, only: tuple[str, ...], pytester: pytest.Pytester
) -> None:
    result = pytester.runpytest(
        "--askback-config", str(toy_config), "-p", "no:cacheprovider", *only,
        str(toy_config.parent / "suites"),
    )  # fmt: skip
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*not judged*unconfirmed config values*"])
