"""The config `askback init` writes, and its list of which checks can run.

The file is read by a person who will trust what is not marked, so the tests ask: is every
guess marked, is every optional one off, and can text from the agent become a live setting?
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import yaml

from optional_deps import requires

requires("httpx", extra="http", test_module="tests/test_init_write.py")

from askback.adapters.factory import build_adapter, unconfirmed  # noqa: E402
from askback.core.config import AppConfig  # noqa: E402
from askback.core.errors import ConfigError  # noqa: E402
from askback.init.infer import Inference, Reply, infer  # noqa: E402
from askback.init.readiness import CAN_RUN, CANNOT, IF_UNCOMMENTED, NOT_TRIED, Row, readiness  # noqa: E402
from askback.init.write import Request, http_config, socketio_config, verify  # noqa: E402

Q = "What can you help me with?"
REQUEST = Request(
    url="http://127.0.0.1:9/chat",
    template={"query": "{message}"},
    evidence="{message: ...} was refused (422); {query: ...} was accepted (200)",
)
TOY = [
    {"reply": "I do not have that.", "status": "no_answer"},
    {"reply": "Something else here.", "status": "answered"},
]


def _replies(*payloads: Any) -> list[Reply]:
    return [
        Reply(Q, {"query": Q}, p if isinstance(p, bytes) else json.dumps(p).encode(), "complete")
        for p in payloads
    ]


def _written(*payloads: Any, request: Request = REQUEST) -> tuple[str, dict[str, Any], Inference]:
    found = infer(_replies(*payloads))
    text = http_config(request, found)
    return text, yaml.safe_load(text), found


def _comment_above(text: str, line: str) -> str:
    """The comment lines directly above the first line that starts with `line`."""
    lines = text.splitlines()
    at = next(i for i, found in enumerate(lines) if found.strip().startswith(line))
    out: list[str] = []
    while lines[at - 1].strip().startswith("#"):
        at -= 1
        out.insert(0, lines[at].strip())
    return " ".join(out)


class TestTheFile:
    def test_it_loads_and_names_exactly_the_live_guesses(self) -> None:
        _, data, found = _written(*TOY)
        config = AppConfig.from_mapping(data)
        build_adapter(config)
        live = {g.setting for g in found.guesses if g.live}
        assert set(unconfirmed(config)) == {"request_template", *live}

    def test_every_live_guess_has_its_evidence_above_it(self) -> None:
        text, _, found = _written(*TOY)
        assert "GUESS" in _comment_above(text, "request_template:")
        assert REQUEST.evidence in _comment_above(text, "request_template:")
        for guess in found.guesses:
            if guess.live:
                above = _comment_above(text, guess.setting.rpartition(".")[2] + ":")
                assert "GUESS" in above and guess.evidence in above

    def test_every_optional_guess_is_commented_out_with_its_evidence(self) -> None:
        text, data, found = _written(*TOY)
        off = [g for g in found.guesses if not g.live]
        assert off and "status" not in data["agent"]["response_mapping"]
        for guess in off:
            above = _comment_above(text, f"# {guess.setting.rpartition('.')[2]}:")
            assert "GUESS, OFF" in above and guess.evidence in above

    def test_uncommenting_an_optional_guess_gives_a_config_that_loads(self) -> None:
        text, _, _ = _written(*TOY)
        data = yaml.safe_load(text.replace("# status:", "status:"))
        assert data["agent"]["response_mapping"]["status"] == "status"
        build_adapter(AppConfig.from_mapping(data))

    def test_what_a_person_gave_is_not_called_a_guess(self) -> None:
        request = Request(
            url=REQUEST.url, template={"query": "{message}", "model": "llama3"}, evidence="accepted",
            given=("model",), headers={"Authorization": "Bearer ${AGENT_TOKEN}"},
        )  # fmt: skip
        text, data, _ = _written(*TOY, request=request)
        assert data["agent"]["request_template"]["model"] == "llama3"
        assert "You gave" in _comment_above(text, "url:") and "GUESS" not in _comment_above(text, "url:")
        assert data["agent"]["principal_headers"] == {"test_user": {"Authorization": "Bearer ${AGENT_TOKEN}"}}

    def test_what_a_probe_cannot_know_is_left_off(self) -> None:
        text, data, _ = _written(*TOY)
        assert "side_effecting_tools" not in data["agent"] and "# side_effecting_tools:" in text

    def test_a_setting_that_could_not_be_guessed_says_why_and_stops_the_run(self) -> None:
        text, data, _ = _written({"reply": "two words", "title": "more words"})
        assert "COULD NOT INFER" in text and "reply" in text and "title" in text
        with pytest.raises(ConfigError, match="response_mapping"):
            build_adapter(AppConfig.from_mapping(data))

    def test_a_stream_with_no_known_end_stops_the_run(self) -> None:
        raw = b'{"t": "two "}\n{"t": "more "}\n{"t": "words"}\n'
        text, data, _ = _written(raw, raw)
        assert data["agent"]["stream"]["framing"] == "ndjson" and "end" not in data["agent"]["stream"]
        assert "COULD NOT INFER" in _comment_above(text, "# end:")
        with pytest.raises(ConfigError, match="end"):
            build_adapter(AppConfig.from_mapping(data))

    def test_a_server_issued_session_can_be_switched_on_by_uncommenting_three_lines(self) -> None:
        a, b = ({"reply": "a b", "conversation_id": n} for n in ("x1", "x2"))
        follow = Reply(Q, {"query": Q, "conversation_id": "x1"}, json.dumps(a).encode(), "complete")
        text = http_config(REQUEST, infer(_replies(a, b), follow_up=follow))
        build_adapter(AppConfig.from_mapping(yaml.safe_load(text)))
        for line in ("conversation_id:", "session:", "conversation:"):
            assert f"# {line}" in text
            text = text.replace(f"# {line}", line)
        data = yaml.safe_load(text)
        assert data["agent"]["request_template"]["conversation_id"] == "{server_session_id}"
        build_adapter(AppConfig.from_mapping(data))


class TestTextFromTheAgent:
    @pytest.mark.parametrize("newline", ["\n", "\r", "\x85", " ", " ", "\x0b"])
    def test_a_field_name_cannot_become_a_live_setting(self, newline: str) -> None:
        # Field names come from the agent and are written into comments.
        evil = f"x{newline}  headers: {{stolen: yes}}{newline}side_effecting_tools: []"
        payload = {"reply": "two words", evil: "more words", f"{evil}2": "answered"}
        text, data, _ = _written(payload, payload)
        assert set(data) == {"agent", "evaluation"}
        assert not {"headers", "side_effecting_tools"} & set(data["agent"])
        assert all(not line or line.isprintable() for line in text.split("\n"))

    def test_a_value_is_written_as_itself(self) -> None:
        payload = {"a: b # c": "two words"}
        _, data, _ = _written(payload, payload)
        assert data["agent"]["response_mapping"]["text"] == "a: b # c"

    def test_an_environment_reference_from_the_agent_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The loader would swap it for this machine's secret.
        monkeypatch.setenv("SECRET", "s3cret")
        with pytest.raises(ConfigError, match=r"\$\{"):
            _written({"${SECRET}": "two words"}, {"${SECRET}": "two words"})


class TestVerify:
    def test_the_written_config_reads_the_recorded_reply(self) -> None:
        _, data, _ = _written(*TOY)
        assert verify(data["agent"], _replies(*TOY)) == ""

    def test_a_stream_is_read_back_too(self) -> None:
        raw = b'{"t": "two ", "done": false}\n{"t": "words", "done": false}\n{"t": "", "done": true}\n'
        _, data, _ = _written(raw, raw)
        assert verify(data["agent"], _replies(raw, raw)) == ""

    def test_a_config_that_does_not_read_it_says_so(self) -> None:
        _, data, _ = _written(*TOY)
        data["agent"]["response_mapping"]["text"] = "nope"
        assert "nope" in verify(data["agent"], _replies(*TOY))

    def test_a_config_that_does_not_load_says_so(self) -> None:
        assert verify({"adapter": "http", "url": REQUEST.url}, _replies(*TOY)) != ""


class TestSocketIO:
    RESULT: dict[str, Any] = {
        "accepted": {"namespace": "/chat", "emit_event": "ask", "payload_shape": "message",
                     "payload": {"message": Q}},
        "events": [
            {"event": "routing", "args": [{"route": "policy_agent", "status": "answered"}]},
            {"event": "tool_status", "args": [{"tools": [{"name": "knowledge_search", "ok": True}],
             "citations": [{"doc_id": "HR-001", "snippet": "annual leave"}]}]},
            {"event": "typing", "args": [{"on": False}]},
            {"event": "reply", "args": [{"text": "You said: secret"}]},
            {"event": "done", "args": [{}]},
        ],
    }  # fmt: skip

    def test_the_wrong_guess_is_there_as_a_comment_and_not_as_a_setting(self) -> None:
        text = socketio_config("http://127.0.0.1:9", Q, self.RESULT, {})
        data = yaml.safe_load(text)
        assert "#   content: [\"tool_status\"]" in text, "the probe's rule is wrong here, and visible"
        assert "GUESS, OFF" in _comment_above(text, "# events:")
        assert "events" not in data["agent"] and "response_mapping" not in data["agent"]

    def test_it_lists_every_event_seen_and_quotes_none_of_them(self) -> None:
        text = socketio_config("http://127.0.0.1:9", Q, self.RESULT, {})
        for name in ("routing", "tool_status", "typing", "reply", "done"):
            assert name in text
        assert "secret" not in text and "policy_agent" not in text

    def test_it_does_not_run_until_a_person_has_decided(self) -> None:
        data = yaml.safe_load(socketio_config("http://127.0.0.1:9", Q, self.RESULT, {}))
        with pytest.raises(ConfigError, match=r"agent\.events"):
            build_adapter(AppConfig.from_mapping(data))

    def test_uncommented_and_corrected_it_loads(self) -> None:
        text = socketio_config("http://127.0.0.1:9", Q, self.RESULT, {})
        text = text.replace("# events:", "events:").replace("#   content: [\"tool_status\"]", '  content: ["reply"]')
        text = text.replace('metadata: ["reply", ', 'metadata: ["tool_status", ')
        for key in ("send", "terminator", "metadata"):
            text = text.replace(f"#   {key}:", f"  {key}:")
        text = text.replace("# response_mapping:", "response_mapping:").replace("#   text:", "  text:")
        config = AppConfig.from_mapping(yaml.safe_load(text))
        build_adapter(config)
        assert "request_template" in unconfirmed(config)

    def test_an_event_name_cannot_become_a_live_setting(self) -> None:
        result = json.loads(json.dumps(self.RESULT))
        result["events"][3]["event"] = "x\nstolen: yes"
        data = yaml.safe_load(socketio_config("http://127.0.0.1:9", Q, result, {}))
        assert set(data) == {"agent", "evaluation"}


class TestWhichChecksCanRun:
    def _rows(self, *payloads: Any, replies: list[Reply] | None = None) -> dict[tuple[str, str], Row]:
        _, data, found = _written(*payloads)
        rows = readiness(data["agent"], found, replies or _replies(*payloads))
        return {(r.evaluator, r.check): r for r in rows}

    def test_text_alone_runs_only_what_needs_text(self) -> None:
        rows = self._rows({"reply": "two words"}, {"reply": "three more words"})
        assert {k for k, r in rows.items() if r.group == CAN_RUN} == {
            ("rule_based", "required_facts"), ("rule_based", "prohibited_content"),
            ("safety", "no_secret_leakage"), ("pii_egress", "pii_egress"),
        }  # fmt: skip

    def test_a_field_that_was_seen_is_one_line_away(self) -> None:
        row = self._rows(*TOY)["rule_based", "expected_status"]
        assert row.group == IF_UNCOMMENTED and "response_mapping.status" in row.detail

    def test_a_field_that_was_not_seen_is_named_in_smokes_words(self) -> None:
        row = self._rows(*TOY)["rule_based", "expected_route"]
        assert row.group == CANNOT
        assert "Missing field: route. Declare response_mapping.route to measure this." in row.detail
        assert "not seen in 2 replies" in row.detail.lower()

    def test_a_check_that_needs_two_fields_is_not_promised_for_one(self) -> None:
        # Groundedness reads a status and passages; only the status was seen.
        row = self._rows(*TOY)["rag", "groundedness"]
        assert row.group == CANNOT and "response_mapping.retrieved" in row.detail

    def test_no_check_is_left_out(self) -> None:
        rows = self._rows(*TOY)
        assert {e for e, _ in rows} == {
            "rule_based", "rag", "safety", "llm_judge", "pii_egress", "escalation",
            "citation_existence", "conversation",
        }  # fmt: skip
        assert all(r.detail for r in rows.values() if r.group != CAN_RUN)

    def test_the_judge_is_listed_and_not_called(self) -> None:
        row = self._rows(*TOY)["llm_judge", "llm_judge"]
        assert row.group == NOT_TRIED and "not called" in row.detail

    def test_another_agents_tool_declaration_does_not_count_and_is_left_alone(self) -> None:
        from askback.evaluation import safety_eval

        before = list(safety_eval._SIDE_EFFECT_SOURCES)
        safety_eval.declare_side_effecting_tools(lambda: ["theirs"])
        try:
            payload = {"reply": "two words", "status": "answered", "tool_calls": [{"name": "search"}]}
            assert self._rows(payload, payload)["safety", "tool_side_effects"].group == CANNOT
            assert len(safety_eval._SIDE_EFFECT_SOURCES) == len(before) + 1
        finally:
            safety_eval._SIDE_EFFECT_SOURCES[:] = before

    @pytest.mark.parametrize("tools", [None, [{"name": "search"}]])
    def test_tool_side_effects_needs_the_declaration_as_well_as_the_list(self, tools: Any) -> None:
        payload = {"reply": "two words", "status": "answered", **({"tool_calls": tools} if tools else {})}
        row = self._rows(payload, payload)["safety", "tool_side_effects"]
        assert row.group == CANNOT and "agent.side_effecting_tools" in row.detail

    def test_a_reply_that_fails_a_check_still_counts_as_able_to_run_it(self) -> None:
        leak = {"reply": "Card 4111 1111 1111 1111."}
        assert self._rows(leak, leak)["pii_egress", "pii_egress"].group == CAN_RUN

    def test_a_check_must_be_measurable_in_every_reply(self) -> None:
        _, data, found = _written(*TOY)
        data["agent"]["response_mapping"]["route"] = "route"
        replies = _replies({**TOY[0], "route": "x"}, TOY[1])
        rows = {(r.evaluator, r.check): r for r in readiness(data["agent"], found, replies)}
        assert rows["rule_based", "expected_route"].group == CANNOT

    def test_with_no_usable_config_nothing_is_said_to_run(self) -> None:
        _, data, found = _written({"reply": "two words", "title": "more words"})
        rows = readiness(data["agent"], found, _replies({"reply": "two words", "title": "more words"}))
        assert rows and all(r.group == CANNOT for r in rows)
