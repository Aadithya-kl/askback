"""Finding F38: the lists' items are read through declared per-item keys.

`retrieved`, `citations` and `tools` items had to be in askback's own shape (`doc_id`, `text`,
`name`). PrivateGPT names a passage's document `document.artifact`, Onyx `document_id`, and
mapping any of the lists errored every case. A list may now be declared as `{path, items}`,
with `items` naming where each field sits in the agent's item. Only declared fields are read.
An item that lacks a required one is an error naming the path, and a list whose path finds
nothing is not sent, never empty.

The replies here are the recorded wires of PrivateGPT run 1 and Onyx run 1, read through the
committed configs' declarations, so a config that stops reading them fails here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from optional_deps import requires

requires("httpx", extra="http", test_module="tests/test_item_keys.py")

import httpx  # noqa: E402

from askback.adapters.http import HTTPAdapter  # noqa: E402
from askback.core.contracts import ChatResponse  # noqa: E402
from askback.core.errors import AgentCallError, ConfigError  # noqa: E402
from askback.datasets.schema import Expectations, TestCase, Turn  # noqa: E402
from askback.evaluation.engine import EvaluationEngine  # noqa: E402
from askback.evaluation.rag_eval import RagEvaluator  # noqa: E402
from askback.runner import TestRunner  # noqa: E402

VALIDATION = Path(__file__).resolve().parents[1] / "examples" / "validation"
URL = "http://agent.test/chat"


def _wire(agent: str) -> list[dict[str, Any]]:
    path = VALIDATION / agent / "probe" / "run1-wire.jsonl"
    return [json.loads(line)["response"] for line in path.read_text(encoding="utf-8").splitlines()]


def _mapping(agent: str) -> dict[str, Any]:
    config = yaml.safe_load((VALIDATION / agent / "config.yaml").read_text(encoding="utf-8"))
    return dict(config["agent"]["response_mapping"])


PGPT = _wire("privategpt")
SEARCHED = next(r for r in PGPT if [b["type"] for b in r["content"]] == ["tool_use", "tool_result", "text"])
DIRECT = next(r for r in PGPT if [b["type"] for b in r["content"]] == ["text"])
ONYX = next(r for r in _wire("onyx") if isinstance(r, dict) and r.get("top_documents"))


def _adapter(payload: Any, mapping: dict[str, Any]) -> HTTPAdapter:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    return HTTPAdapter(
        URL,
        principal_headers={"default": {}, "test_user": {}},
        response_mapping=mapping,
        max_attempts=1,
        transport=transport,
    )


def _send(payload: Any, mapping: dict[str, Any]) -> ChatResponse:
    with _adapter(payload, mapping) as adapter:
        return adapter.send("hello", session_id="s")


class TestTheRecordedShapes:
    def test_privategpt_passages_and_citations_read_by_artifact(self) -> None:
        response = _send(SEARCHED, _mapping("privategpt"))
        sources = SEARCHED["content"][1]["content"][0]["sources"]

        assert [c.doc_id for c in response.retrieved] == [s["document"]["artifact"] for s in sources]
        assert [c.text for c in response.retrieved] == [s["text"] for s in sources]
        assert [c.chunk_id for c in response.retrieved] == [s["id"] for s in sources]
        cited = SEARCHED["content"][2]["citations"]
        assert [c.doc_id for c in response.citations] == [c["artifact_id"] for c in cited]
        # One id space: every citation names a document among the passages.
        assert {c.doc_id for c in response.citations} <= {c.doc_id for c in response.retrieved}
        assert {"retrieved", "citations"} <= response.reported

    def test_onyx_passages_and_tools_read_through_their_own_names(self) -> None:
        response = _send(ONYX, _mapping("onyx"))

        assert [c.doc_id for c in response.retrieved] == [
            d["semantic_identifier"] for d in ONYX["top_documents"]
        ]
        assert [c.text for c in response.retrieved] == [d["blurb"] for d in ONYX["top_documents"]]
        assert [t.name for t in response.tool_calls] == [t["tool_name"] for t in ONYX["tool_calls"]]
        # Undeclared, so not read, though `citation_info` is on the wire.
        assert "citations" not in response.reported and response.citations == []

    def test_a_field_left_out_of_items_is_not_read_under_its_own_name(self) -> None:
        # The item also carries askback's own names; only the declared paths are read.
        item = {"doc_id": "decoy", "title": "decoy", "id": "real", "body": "passage"}
        response = _send(
            {"answer": "a", "docs": [item]},
            {"text": "answer", "retrieved": {"path": "docs", "items": {"doc_id": "id", "text": "body"}}},
        )
        assert response.retrieved[0].doc_id == "real"
        assert response.retrieved[0].title == ""


class TestAnUnsentListIsNeverAVerdict:
    def test_a_reply_with_no_search_reports_no_list_at_all(self) -> None:
        # The paths name the searched reply's positions; a direct reply has none of them.
        response = _send(DIRECT, _mapping("privategpt"))
        assert not response.has("retrieved") and not response.has("citations")

    def test_a_declared_expectation_on_it_errors_and_does_not_pass(self) -> None:
        adapter = _adapter(DIRECT, _mapping("privategpt"))
        case = TestCase(
            id="c",
            turns=[Turn(user="hi", expect=Expectations(expected_docs=["kestrel-k2-manual"]))],
        )
        report = TestRunner(adapter, EvaluationEngine([RagEvaluator()])).run([case])
        assert report.cases[0].outcome == "error"

    def test_an_item_without_a_required_field_is_an_error_naming_its_path(self) -> None:
        broken = json.loads(json.dumps(SEARCHED))
        del broken["content"][1]["content"][0]["sources"][1]["document"]["artifact"]
        with pytest.raises(AgentCallError) as raised:
            _send(broken, _mapping("privategpt"))
        message = str(raised.value)
        assert "retrieved[1]: response_mapping.retrieved.items.doc_id is 'document.artifact'" in message
        assert "document has no key 'artifact'" in message

    def test_an_id_that_is_an_object_is_refused_not_stringified(self) -> None:
        mapping = {**_mapping("privategpt")}
        mapping["retrieved"] = {**mapping["retrieved"], "items": {"doc_id": "document", "text": "text"}}
        with pytest.raises(AgentCallError, match=r"holds a dict, not a string or a number"):
            _send(SEARCHED, mapping)


class TestEveryRequiredFieldIsDeclared:
    @pytest.mark.parametrize(
        ("key", "items", "missing"),
        [
            ("retrieved", {"doc_id": "id"}, "text"),
            ("citations", {"chunk_id": "id"}, "doc_id"),
            ("tools", {"arguments": "args"}, "name"),
        ],
    )
    def test_items_missing_a_required_field_are_refused(
        self, key: str, items: dict[str, str], missing: str
    ) -> None:
        with pytest.raises(ConfigError, match=rf"Missing \['{missing}'\]"):
            _adapter({}, {"text": "a", key: {"path": "x", "items": items}})

    def test_an_unknown_field_and_a_missing_items_are_refused(self) -> None:
        with pytest.raises(ConfigError, match=r"unknown \['owner'\]"):
            _adapter({}, {"text": "a", "citations": {"path": "x", "items": {"doc_id": "d", "owner": "o"}}})
        with pytest.raises(ConfigError, match=r"needs exactly \['path', 'items'\]"):
            _adapter({}, {"text": "a", "tools": {"path": "x"}})
