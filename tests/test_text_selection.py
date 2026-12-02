"""Finding F37: the reply text is selected from typed blocks, as declared.

PrivateGPT answers with a list of typed blocks. After one search the text is the third
(`tool_use`, `tool_result`, `text`); with no search it is the first, and `content.2.text`
errored both multi-turn cases on those turns. `response_mapping.text` may now be a selection,
every part declared. A reply with no matching block is text the agent did not send: an error,
never an empty reply graded.

The replies here are the recorded wire of PrivateGPT run 1, served back through the HTTP
adapter's own transport seam.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from optional_deps import requires

requires("httpx", extra="http", test_module="tests/test_text_selection.py")

import httpx  # noqa: E402

from askback.adapters.http import HTTPAdapter  # noqa: E402
from askback.adapters.payload import MISSING, text_source  # noqa: E402
from askback.core.errors import AgentCallError, ConfigError  # noqa: E402
from askback.datasets.schema import Expectations, TestCase, Turn  # noqa: E402
from askback.evaluation.engine import EvaluationEngine  # noqa: E402
from askback.evaluation.rule_based import RuleBasedEvaluator  # noqa: E402
from askback.runner import TestRunner  # noqa: E402

PGPT = Path(__file__).resolve().parents[1] / "examples" / "validation" / "privategpt"
URL = "http://agent.test/v1/messages"


def _recorded(types: tuple[str, ...]) -> dict[str, Any]:
    """The first recorded reply whose blocks are exactly `types`."""
    for line in (PGPT / "probe" / "run1-wire.jsonl").read_text(encoding="utf-8").splitlines():
        response = json.loads(line)["response"]
        if tuple(block["type"] for block in response["content"]) == types:
            return dict(response)
    raise AssertionError(f"the recorded wire has no reply shaped {types}")


SEARCHED = _recorded(("tool_use", "tool_result", "text"))
DIRECT = _recorded(("text",))
#: The committed config's declaration, so the test fails if the config stops reading these.
SELECTION = yaml.safe_load((PGPT / "config.yaml").read_text(encoding="utf-8"))["agent"][
    "response_mapping"
]["text"]


def _send(payload: dict[str, Any], text: Any = SELECTION) -> str:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    with HTTPAdapter(
        URL,
        principal_headers={"default": {}},
        response_mapping={"text": text},
        max_attempts=1,
        transport=transport,
    ) as adapter:
        return adapter.send("hello", session_id="s").reply


class TestTheRecordedShapes:
    def test_the_text_block_is_read_wherever_it_sits(self) -> None:
        assert _send(SEARCHED) == SEARCHED["content"][2]["text"]
        assert _send(DIRECT) == DIRECT["content"][0]["text"]

    def test_the_fixed_index_still_misses_the_direct_reply_and_says_where(self) -> None:
        # The bug as recorded, with the error now saying where the path stopped and which
        # transport it read (F29's wording), not only the top-level keys.
        with pytest.raises(AgentCallError) as raised:
            _send(DIRECT, "content.2.text")
        message = str(raised.value)
        assert "content is a list of 1 item(s), so it has no item 2" in message
        assert "JSON body of the HTTP response" in message

    def test_text_blocks_are_joined_in_order_with_the_declared_separator(self) -> None:
        reply = {"content": [{"type": "text", "text": "a"}, SEARCHED["content"][0],
                             {"type": "text", "text": "b"}]}  # fmt: skip
        assert _send(reply) == "a\n\nb"
        assert _send(reply, {**SELECTION, "join": ""}) == "ab"


class TestNoTextSentIsNeverAVerdict:
    def test_a_reply_with_no_text_block_is_an_error_naming_what_was_there(self) -> None:
        tools_only = {**SEARCHED, "content": SEARCHED["content"][:2]}
        with pytest.raises(AgentCallError) as raised:
            _send(tools_only)
        message = str(raised.value)
        assert "none of the 2 item(s) of content matches {'type': 'text'}" in message
        assert "type='tool_result'" in message and "type='tool_use'" in message

    def test_the_case_errors_and_does_not_pass(self) -> None:
        # A check that passes on an empty reply would pass here if "" stood in for no text.
        tools_only = {**SEARCHED, "content": SEARCHED["content"][:2]}
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=tools_only))
        adapter = HTTPAdapter(
            URL,
            principal_headers={"default": {}, "test_user": {}},
            response_mapping={"text": SELECTION},
            max_attempts=1,
            transport=transport,
        )
        case = TestCase(
            id="c",
            turns=[Turn(user="hi", expect=Expectations(prohibited_content=["warranty"]))],
        )
        report = TestRunner(adapter, EvaluationEngine([RuleBasedEvaluator()])).run([case])

        assert report.cases[0].outcome == "error"
        assert report.cases[0].error is not None and "no reply text" in report.cases[0].error

    def test_a_matching_block_without_its_field_is_a_contract_break(self) -> None:
        with pytest.raises(AgentCallError, match=r"content\.0 matches .* but has none"):
            _send({"content": [{"type": "text", "body": "x"}]})

    def test_matching_is_exact_and_typed(self) -> None:
        source = text_source({"path": "c", "select": {"n": 1}, "field": "t", "join": ""})
        assert source.read({"c": [{"n": True, "t": "no"}, {"n": "1", "t": "no"}]}) is MISSING
        assert source.read({"c": [{"n": 1, "t": "yes"}]}) == "yes"
        with pytest.raises(AgentCallError):
            _send({"c": [{"n": True, "t": "no"}]}, {"path": "c", "select": {"n": 1},
                                                   "field": "t", "join": ""})  # fmt: skip


class TestEveryPartIsDeclared:
    @pytest.mark.parametrize("part", ["path", "select", "field", "join"])
    def test_a_selection_missing_a_part_is_refused(self, part: str) -> None:
        declared = {k: v for k, v in SELECTION.items() if k != part}
        with pytest.raises(ConfigError, match=rf"none has a default\. Missing \['{part}'\]"):
            HTTPAdapter(URL, principal_headers={"default": {}}, response_mapping={"text": declared})

    def test_an_empty_select_is_refused(self) -> None:
        with pytest.raises(ConfigError, match=r"select must name at least one key"):
            text_source({**SELECTION, "select": {}})

    def test_only_text_takes_a_selection(self) -> None:
        with pytest.raises(ConfigError, match=r"response_mapping\.route must be a dotted path"):
            HTTPAdapter(
                URL,
                principal_headers={"default": {}},
                response_mapping={"text": "answer", "route": SELECTION},
            )
