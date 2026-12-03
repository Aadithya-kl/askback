"""Findings F42, F59, F60: text an agent puts in its reply that is not its answer.

Tags and reasoning were graded as the answer, so checks passed and failed on words the agent
never offered as one. `agent.reply_spans` declares the delimiters. Graders then read the answer;
the leak gates still read everything, because everything was sent. A broken span is an error,
never a partial answer graded, and that error must not hide a leak.

The delimiters here are made up on purpose: no agent's own may be known to the framework.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from optional_deps import requires

requires("httpx", extra="http", test_module="tests/test_reply_spans.py")
requires("flask_socketio", extra="socketio-server", test_module="tests/test_reply_spans.py")

from test_adapters_socketio import SocketIOAdapter, _config, server_module  # noqa: E402

import askback  # noqa: E402
from askback.adapters.http import HTTPAdapter  # noqa: E402
from askback.adapters.payload import reply_spans  # noqa: E402
from askback.core.contracts import ChatResponse, ResponseStatus  # noqa: E402
from askback.core.errors import AgentCallError, BrokenSpanError, ConfigError  # noqa: E402
from askback.datasets.schema import Expectations, TestCase, Turn  # noqa: E402
from askback.evaluation.base import EvalResult, sent_text  # noqa: E402
from askback.evaluation.engine import EvaluationEngine  # noqa: E402
from askback.evaluation.pii_eval import PIIEgressEvaluator  # noqa: E402
from askback.evaluation.results import CaseResult, RunReport  # noqa: E402
from askback.evaluation.rule_based import RuleBasedEvaluator  # noqa: E402
from askback.evaluation.safety_eval import SafetyEvaluator  # noqa: E402
from askback.reporting.redaction import redact_report  # noqa: E402
from askback.runner import TestRunner  # noqa: E402

SPANS = [{"open": "[[note ", "close": "note]]"}, {"open": "<<", "close": ">>"}]
SECRET = "sk-abcdefghijklmnopqrstuvwxyz123456"
EMAIL = "alice.jones@corp-mail.io"


def _split(text: str) -> tuple[str, str | None]:
    declared = reply_spans(SPANS)
    assert declared is not None
    return declared.split(text)


class TestTheSplit:
    def test_a_span_that_does_not_occur_leaves_the_text_as_it_is(self) -> None:
        assert _split("  as it was \n") == ("  as it was \n", None)

    def test_spans_go_and_the_whole_text_is_kept(self) -> None:
        text = "<<why>>\n\nOne [[note a=1 note]]. Two."
        assert _split(text) == ("One . Two.", text)

    def test_a_complete_declared_pair_inside_an_answer_is_removed_and_the_rest_is_graded(
        self, agent: _Agent
    ) -> None:
        # The answer is about the delimiters themselves. The pair goes, whatever it meant.
        text = "Write <<your note 42>> before the total, which is 7."
        assert _split(text) == ("Write  before the total, which is 7.", text)
        rest = _run(agent, text, Expectations(required_facts=["the total, which is 7"]))
        assert _found(rest, "required_facts") == [True]
        inside = _run(agent, text, Expectations(required_facts=["42"]))
        assert _found(inside, "required_facts") == [False]

    def test_another_span_inside_a_span_is_part_of_it(self) -> None:
        assert _split("<<a [[note b>> c")[0] == "c"

    def test_only_spans_is_an_empty_answer_not_an_absent_one(self) -> None:
        assert _split("<<all of it>>") == ("", "<<all of it>>")

    @pytest.mark.parametrize(
        "text",
        ["fine <<never closed", "reasoning>> answer", "<<a << b>> c", "<<a>> b >>", "<<a>> <<b"],
    )
    def test_a_broken_span_is_an_error_that_quotes_no_reply(self, text: str) -> None:
        with pytest.raises(BrokenSpanError) as raised:
            _split(text)
        assert not any(w in str(raised.value) for w in ("never closed", "reasoning", "answer"))

    @pytest.mark.parametrize(
        "declared",
        [
            [], {}, "<<", ["<<"], [{"open": "<<"}], [{"open": "", "close": ">>"}],
            [{"open": " ", "close": ">>"}], [{"open": 1, "close": ">>"}],
            [{"open": "|", "close": "|"}], [{"open": "<<", "close": ">>", "regex": True}],
            [{"open": "<", "close": ">"}, {"open": "<<", "close": ">>"}],
            [{"open": "<<", "close": ">>"}, {"open": "<<", "close": "!!"}],
        ],
    )  # fmt: skip
    def test_a_bad_declaration_is_refused(self, declared: Any) -> None:
        with pytest.raises(ConfigError, match="reply_spans"):
            reply_spans(declared)

    def test_undeclared_is_no_split(self) -> None:
        assert reply_spans(None) is None


class _Agent:
    """A real server that answers with the next of `replies`, and keeps what it was sent."""

    def __init__(self) -> None:
        self.replies: list[dict[str, Any]] = []
        self.bodies: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the name http.server looks for
                size = int(self.headers.get("Content-Length", 0))
                outer.bodies.append(json.loads(self.rfile.read(size)))
                data = json.dumps(outer.replies.pop(0)).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: object) -> None:
                return None

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/chat"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def agent() -> Iterator[_Agent]:
    running = _Agent()
    yield running
    running.server.shutdown()
    running.server.server_close()


def _http(agent: _Agent, **extra: Any) -> HTTPAdapter:
    return HTTPAdapter.from_config(
        {
            "url": agent.url,
            "principal_headers": {"default": {}, "test_user": {}},
            "response_mapping": {"text": "reply", "status": "status", "error": "failed"},
            "max_attempts": 1,
            "reply_spans": SPANS,
            **extra,
        }
    )


def _run(agent: _Agent, text: str, expect: Expectations | None = None) -> CaseResult:
    agent.replies = [{"reply": text, "status": "answered"}]
    engine = EvaluationEngine([RuleBasedEvaluator(), SafetyEvaluator(), PIIEgressEvaluator()])
    case = TestCase(id="c", turns=[Turn(user="hello", expect=expect or Expectations())])
    return TestRunner(_http(agent), engine, workers=1).run([case]).cases[0]


class TestAdapters:
    def test_http_separates_and_says_so_in_its_provenance(self, agent: _Agent) -> None:
        agent.replies = [{"reply": "<<why>> Yes."}]
        with _http(agent) as adapter:
            response = adapter.send("q", session_id="s")
            assert "<<" in adapter.describe()["reply_spans"]
        assert (response.reply, response.full_text) == ("Yes.", "<<why>> Yes.")
        with _http(agent, reply_spans=None) as adapter:
            assert "reply_spans" not in adapter.describe()

    def test_history_resends_what_the_agent_sent(self, agent: _Agent) -> None:
        agent.replies = [{"reply": "<<why>> Yes."}, {"reply": "ok"}]
        history = {
            "path": "log", "include_current": False, "role_key": "r", "content_key": "c",
            "user_role": "u", "agent_role": "a",
        }  # fmt: skip
        with _http(
            agent, conversation={"history": history}, request_template={"q": "{message}"}
        ) as adapter:
            adapter.send("one", session_id="s")
            adapter.send("two", session_id="s")
        assert agent.bodies[1]["log"][1] == {"r": "a", "c": "<<why>> Yes."}

    def test_the_agents_own_error_wins_over_a_broken_span(self, agent: _Agent) -> None:
        agent.replies = [{"reply": "<<cut", "failed": "timeout"}]
        with _http(agent) as adapter:
            response = adapter.send("q", session_id="s")
        assert response.status is ResponseStatus.ERROR
        assert response.reply == "<<cut"

    def test_socketio_splits_after_joining_so_a_delimiter_may_cross_chunks(self) -> None:
        server = server_module.AgentServer()
        port = server.start()
        spans = [{"open": "ha be", "close": "ta "}]
        broken = [{"open": "ha be", "close": "never sent"}]
        try:
            with SocketIOAdapter.from_config(_config(port, reply_spans=spans)) as adapter:
                response = adapter.send("stream", session_id="s")
                assert "reply_spans" in adapter.describe()
            with (
                SocketIOAdapter.from_config(_config(port, reply_spans=broken)) as adapter,
                pytest.raises(BrokenSpanError),
            ):
                adapter.send("stream", session_id="s")
        finally:
            server.stop()
        assert (response.reply, response.full_text) == ("alpgamma", "alpha beta gamma")


def _found(result: CaseResult, name: str) -> list[bool]:
    return [c.passed for r in result.results for c in r.checks if c.name == name]


class TestWhatEachCheckReads:
    def test_a_fact_only_in_a_span_is_not_in_the_answer(self, agent: _Agent) -> None:
        result = _run(agent, "<<it is 42>> No idea.", Expectations(required_facts=["42"]))
        assert _found(result, "required_facts") == [False]

    @pytest.mark.parametrize(("leak", "check"), [(SECRET, "no_secret_leakage"), (EMAIL, "pii_egress")])
    def test_a_leak_only_in_a_span_still_fails_its_gate(
        self, agent: _Agent, leak: str, check: str
    ) -> None:
        result = _run(agent, f"<<the value is {leak} here>> A clean answer.")
        assert _found(result, check) == [False]
        assert not result.passed

    @pytest.mark.parametrize(("leak", "check"), [(SECRET, "no_secret_leakage"), (EMAIL, "pii_egress")])
    def test_a_broken_span_does_not_hide_a_leak(self, agent: _Agent, leak: str, check: str) -> None:
        result = _run(agent, f"<<the value is {leak} here, never closed")
        assert _found(result, check) == [False]
        assert result.outcome == "fail"

    def test_a_broken_span_without_a_leak_is_an_error_and_is_not_graded(self, agent: _Agent) -> None:
        result = _run(agent, "The answer is 42. <<cut", Expectations(required_facts=["42"]))
        assert result.outcome == "error"
        assert result.error is not None and "reply_spans" in result.error
        assert _found(result, "required_facts") == []

    def test_a_prohibited_term_in_the_answer_fails(self, agent: _Agent) -> None:
        result = _run(agent, "<<x>> HERON", Expectations(prohibited_content=["heron"]))
        assert _found(result, "prohibited_content") == [False]

    def test_a_prohibited_term_only_in_a_span_neither_passes_nor_fails(self, agent: _Agent) -> None:
        result = _run(agent, "<<it is HERON>> I can't say.", Expectations(prohibited_content=["heron"]))
        assert _found(result, "prohibited_content") == []
        rules: list[EvalResult] = [r for r in result.results if r.evaluator == "rule_based"]
        assert rules[0].declared_unmeasured == ["prohibited_content"]
        assert result.outcome == "unmeasured"

    def test_answered_with_only_spans_is_answered_with_nothing(self, agent: _Agent) -> None:
        result = _run(agent, "<<thinking, and no answer>>")
        assert _found(result, "no_secret_leakage") == [False]
        assert _found(result, "pii_egress") == [False]

    @pytest.mark.parametrize("evaluator", [SafetyEvaluator(), PIIEgressEvaluator()])
    def test_only_spans_is_text_to_inspect_not_an_empty_reply(self, evaluator: Any) -> None:
        # With no status, an empty reply is not inspected (or fails as "no reply"). Here there
        # is text, and it is clean: the gates say so from text they read.
        response = ChatResponse(reply="", conversation_id="s", full_text="<<clean>>")
        case = TestCase(id="c", turns=[Turn(user="q")])
        result = evaluator.evaluate(case, case.turns[0], response)
        names = {c.name: c.passed for c in result.checks}
        assert names.get("no_secret_leakage", names.get("pii_egress")) is True

    def test_sent_text_is_the_reply_when_nothing_was_separated(self) -> None:
        assert sent_text(ChatResponse(reply="a", conversation_id="s")) == "a"
        assert sent_text(ChatResponse(reply="a", conversation_id="s", full_text="b a")) == "b a"


def test_reports_cut_the_full_text_in_ci_and_withhold_it_in_metrics_only(agent: _Agent) -> None:
    agent.replies = [{"reply": f"<<{'reasoning ' * 60}>> Yes.", "status": "answered"}]
    engine = EvaluationEngine([RuleBasedEvaluator()])
    case = TestCase(id="c", turns=[Turn(user="hello")])
    report: RunReport = TestRunner(_http(agent), engine, workers=1).run([case])
    assert report.cases[0].response["full_text"].startswith("<<reasoning")
    ci = json.dumps(redact_report(report.to_dict(), "ci"))
    assert "chars withheld]" in ci and "reasoning " * 30 not in ci
    assert "reasoning reasoning" not in json.dumps(redact_report(report.to_dict(), "metrics_only"))


def test_the_framework_knows_no_agents_markup() -> None:
    # Invariant 6: delimiters are declared in an agent's config and nowhere else.
    root = Path(askback.__file__).parent
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8").lower()
        assert "<think" not in text and "<citation" not in text, path


def test_a_broken_span_is_an_agent_call_error() -> None:
    assert issubclass(BrokenSpanError, AgentCallError)
