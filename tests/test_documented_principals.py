"""The minimum `principal_headers` we tell people to write runs a case with no `user_id` (F39).

The adapters' messages and the config template said `default: {}`. A case with no `user_id` runs
as `test_user`, and no label is a fallback for another, so that minimum errored every case. Each
test here takes the minimum from where a reader finds it, builds the adapter through the factory a
run uses, and grades a case that names no user. The other half of the promise is that a label
nobody declared is still an error naming it, never a request with no identity (invariant 8).

The agent is a stdlib server on a real socket. It counts requests, so "nothing was sent" is read
from the agent and not from the adapter's account of itself.
"""

from __future__ import annotations

import json
import re
import textwrap
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml

from optional_deps import requires

requires("httpx", extra="http", test_module="tests/test_documented_principals.py")

from askback.adapters.factory import build_adapter  # noqa: E402
from askback.core.config import AppConfig  # noqa: E402
from askback.core.errors import ConfigError  # noqa: E402
from askback.datasets.loader import load_cases  # noqa: E402
from askback.evaluation.engine import EvaluationEngine  # noqa: E402
from askback.evaluation.results import RunReport  # noqa: E402
from askback.evaluation.rule_based import RuleBasedEvaluator  # noqa: E402
from askback.runner import TestRunner  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ["config/askback.example.yaml", "examples/validation/TEMPLATE/config.yaml"]


class _Agent:
    def __init__(self) -> None:
        self.requests = 0
        self.authorization: list[str | None] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the name http.server looks for
                outer.requests += 1
                outer.authorization.append(self.headers["Authorization"])
                self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps({"reply": "hello there", "answer": "hello there"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/chat"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def agent() -> Iterator[_Agent]:
    server = _Agent()
    yield server
    server.stop()


@pytest.fixture(autouse=True)
def _own_tool_declarations(monkeypatch: pytest.MonkeyPatch) -> None:
    # Building an adapter registers the config's tool declarations process-wide.
    monkeypatch.setattr("askback.evaluation.safety_eval._SIDE_EFFECT_SOURCES", [])


def _run(config: Path, tmp_path: Path, user_id: str | None = None) -> RunReport:
    case: dict[str, Any] = {
        "id": "hello",
        "turns": [{"user": "hi", "expect": {"required_facts": ["hello there"]}}],
    }
    if user_id is not None:
        case["user_id"] = user_id
    suite = tmp_path / "suite.yaml"
    suite.write_text(yaml.safe_dump({"schema_version": 3, "cases": [case]}), encoding="utf-8")
    adapter = build_adapter(AppConfig.load(config))
    runner = TestRunner(adapter, EvaluationEngine([RuleBasedEvaluator()]), workers=1)
    return runner.run(load_cases(suite))


def _suggested(adapter: str) -> dict[str, Any]:
    """The minimum the adapter's own message offers, as a reader would copy it."""
    agent: dict[str, Any] = {"adapter": adapter, "url": "http://127.0.0.1:9"}
    agent["response_mapping"] = {"text": "reply"}
    if adapter == "socketio":
        agent["events"] = {"send": "ask", "content": ["reply"], "terminator": "done"}
    with pytest.raises(ConfigError, match="principal_headers is required") as caught:
        build_adapter(AppConfig(raw={"agent": agent}))
    offered = re.search(r"Use `([^`]+)`", str(caught.value))
    assert offered, f"the message offers no minimum: {caught.value}"
    found = yaml.safe_load(offered.group(1))
    assert isinstance(found, dict)
    return found


def _with(headers: dict[str, Any], url: str, tmp_path: Path) -> Path:
    path = tmp_path / "askback.yaml"
    section = {
        "adapter": "http", "url": url, "max_attempts": 1,
        "response_mapping": {"text": "reply"}, "principal_headers": headers,
    }  # fmt: skip
    path.write_text(yaml.safe_dump({"agent": section}), encoding="utf-8")
    return path


def test_the_minimum_the_message_offers_runs_a_case_with_no_user_id(
    agent: _Agent, tmp_path: Path
) -> None:
    report = _run(_with(_suggested("http"), agent.url, tmp_path), tmp_path)

    assert report.cases[0].passed, report.cases[0]
    assert agent.requests == 1


def test_the_socketio_message_offers_the_same_minimum() -> None:
    pytest.importorskip("socketio")
    assert _suggested("socketio") == _suggested("http")


@pytest.mark.parametrize("template", TEMPLATES)
def test_a_template_runs_a_case_with_no_user_id(
    template: str, agent: _Agent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_URL", agent.url)
    report = _run(ROOT / template, tmp_path)

    assert report.cases[0].passed, report.cases[0]
    assert agent.requests == 1


def test_the_readme_example_runs_a_case_with_no_user_id(
    agent: _Agent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The example as printed; only its URL is changed, to point at the local server."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    blocks = re.findall(r"^( *)```ya?ml\n(.*?)^\1```", readme, re.S | re.M)
    found = [textwrap.dedent(body) for _, body in blocks if re.search(r"adapter: http\b", body)]
    assert len(found) == 1, f"expected one http config in the README, found {len(found)}"
    body, changed = re.subn(r"^( +url: ).*$", rf"\g<1>{agent.url}", found[0], flags=re.M)
    assert changed == 1
    monkeypatch.setenv("AGENT_TOKEN", "set-for-the-test")
    path = tmp_path / "readme.yaml"
    path.write_text(body, encoding="utf-8")

    case = _run(path, tmp_path).cases[0]

    assert not case.error, case.error
    assert case.passed, case
    assert agent.authorization == ["Bearer set-for-the-test"]


@pytest.mark.parametrize("declared", ["test_user", "default"])
def test_an_undeclared_principal_is_an_error_that_names_it(
    declared: str, agent: _Agent, tmp_path: Path
) -> None:
    """`default` is in the list on purpose: it is a label like any other, not a fallback."""
    report = _run(_with({declared: {}}, agent.url, tmp_path), tmp_path, user_id="stranger")

    case = report.cases[0]
    assert case.error and "unknown principal 'stranger'" in case.error
    assert not case.passed
    assert agent.requests == 0, "a turn with no declared identity was sent"
