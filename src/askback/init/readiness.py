"""Which checks can run, given what the probe saw.

Asked of the evaluation engine rather than written down as a table, so it cannot drift from what
a run would do: each check is declared on a recorded reply, and what is kept is only whether it
reached a verdict. Whether it passed is thrown away, because a probe question has no right answer.

The model judge is listed and never called: it costs money, and nobody asked for that yet.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from ..core.config import PROJECT_ROOT
from ..core.errors import AskbackError
from ..datasets.schema import Expectations, TestCase, Turn
from ..evaluation import safety_eval
from ..evaluation.engine import ABSENT_INPUT_KEY, EvaluationEngine
from ..evaluation.unlock import CONVERSATION, HANDOFF, missing_field
from .infer import Inference, Reply
from .write import read_back

CAN_RUN = "can run"
IF_UNCOMMENTED = "can run if you uncomment a line"
CANNOT = "cannot run"
NOT_TRIED = "not tried"

_EVALUATORS = ["rule_based", "rag", "safety", "pii_egress", "escalation"]
#: Checks that run unasked, and the mapped fields each one reads.
_READS: Mapping[str, tuple[str, ...]] = {
    "groundedness": ("status", "retrieved"),
    "tenant_isolation": ("retrieved",),
    "tool_side_effects": ("tools",),
    "schema_valid": ("route", "session", "citations"),
}
_ASKED: dict[str, Any] = {
    "expected_route": "x", "expected_intent": "x", "expected_tools": ["x"], "forbidden_tools": ["y"],
    "expected_docs": ["x"], "required_facts": ["x"], "prohibited_content": ["x"],
    "min_citations": 1, "verify_citations": True, "verify_pii": True,
}  # fmt: skip
#: Together these declare every check. `must_refuse` true and false are two different ones.
_EXPECTATIONS = (
    Expectations(**_ASKED, expected_status="answered", must_refuse=True),
    Expectations(**_ASKED, expected_status="answered", must_refuse=False),
    Expectations(**_ASKED, expected_status="escalated"),
)


@dataclass(frozen=True, slots=True)
class Row:
    evaluator: str
    check: str
    group: str
    #: What to do about it; empty for a check that can run.
    detail: str = ""


def readiness(agent: Mapping[str, Any], found: Inference, replies: Sequence[Reply]) -> list[Row]:
    """One row per check, for the `agent` section as written and the replies recorded."""
    proposed = {
        g.setting.removeprefix("response_mapping."): g.value
        for g in found.guesses
        if not g.live and g.setting.startswith("response_mapping.")
    }
    now = _measured(agent, replies)
    if now is None:
        return nothing_runs()
    with_all = copy.deepcopy(dict(agent))
    with_all["response_mapping"] = {**proposed, **with_all["response_mapping"]}
    later = _measured(with_all, replies) or {}

    n = len(replies)
    rows: list[Row] = []
    for (evaluator, check), why in now.items():
        if why is None:
            rows.append(Row(evaluator, check, CAN_RUN))
            continue
        mapped = set(agent["response_mapping"])
        key = ABSENT_INPUT_KEY.get(check)
        reads = _READS.get(check, (key,) if key else ())
        lines = [f"response_mapping.{k}" for k in reads if k in proposed and k not in mapped]
        if later.get((evaluator, check), "") is None and lines:
            rows.append(Row(evaluator, check, IF_UNCOMMENTED, f"Uncomment {' and '.join(lines)}."))
            continue
        if check == "handoff_evidence":
            rows.append(Row(evaluator, check, CANNOT, HANDOFF))
            continue
        unseen = [k for k in reads if k not in mapped and k not in proposed]
        said = [missing_field(k) for k in unseen]
        if check == "tool_side_effects" and unseen:
            said.append("Also declare agent.side_effecting_tools (`[]` if none does).")
        if unseen:
            said.append(f"Not seen in {n} replies, which does not mean the agent cannot send it.")
        elif not lines:
            said.append(why)
        else:
            said.append(f"Uncomment {' and '.join(lines)}. Then: {later.get((evaluator, check)) or why}")
        rows.append(Row(evaluator, check, CANNOT, " ".join(said)))
    rows.append(
        Row("llm_judge", "llm_judge", NOT_TRIED,
            "The judge was not called. With no model it uses the free heuristic; set "
            "evaluation.judge for a model, which costs money per call.")
    )  # fmt: skip
    rows.append(_conversation(agent, found))
    return rows


def nothing_runs() -> list[Row]:
    """The rows for a config that cannot read a reply yet, such as every Socket.IO one."""
    unread = "The config does not read the recorded replies yet. Fill in what could not be inferred."
    names = [*_EVALUATORS, "llm_judge", "citation_existence", "conversation"]
    return [Row(name, name, CANNOT, unread) for name in names]


def _conversation(agent: Mapping[str, Any], found: Inference) -> Row:
    if agent.get("conversation"):
        return Row("conversation", "multi_turn", CAN_RUN)
    if any(g.setting == "conversation" for g in found.guesses):
        detail = "Uncomment agent.conversation, response_mapping.session and the session line in request_template."
        return Row("conversation", "multi_turn", IF_UNCOMMENTED, detail)
    return Row("conversation", "multi_turn", CANNOT, CONVERSATION)


def _measured(
    agent: Mapping[str, Any], replies: Sequence[Reply]
) -> dict[tuple[str, str], str | None] | None:
    """Each check, with None when it reached a verdict on every reply, else why it did not.

    None overall when the config cannot read a reply at all.
    """
    with _only_this_agents_tools(agent):
        return _run_checks(agent, replies)


@contextmanager
def _only_this_agents_tools(agent: Mapping[str, Any]) -> Iterator[None]:
    """Hide every other tool declaration in the process: it says nothing about this agent."""
    sources = safety_eval._SIDE_EFFECT_SOURCES
    others = list(sources)
    tools = agent.get("side_effecting_tools")
    sources[:] = [] if tools is None else [lambda: tools]
    try:
        yield
    finally:
        sources[:] = others


def _run_checks(
    agent: Mapping[str, Any], replies: Sequence[Reply]
) -> dict[tuple[str, str], str | None] | None:
    engine = EvaluationEngine.from_config({"evaluators": _EVALUATORS}, base=PROJECT_ROOT)
    out: dict[tuple[str, str], str | None] = {}
    for reply in replies:
        try:
            response = read_back(agent, reply)
        except AskbackError:
            return None
        this: dict[tuple[str, str], str | None] = {}
        for expect in _EXPECTATIONS:
            turn = Turn(user=reply.question, expect=expect)
            case = TestCase(id="init", turns=[turn])
            for result in engine.evaluate(case, turn, response)[0]:
                for name, reason in result.unmeasured.items():
                    if ":" not in name and name != "handoff_reported":
                        this.setdefault((result.evaluator, name), reason)
                for check in result.checks:
                    this[result.evaluator, check.name] = None
        this.setdefault(("escalation", "handoff_evidence"), "no handoff was reported")
        for check_key, why in this.items():
            if check_key not in out or out[check_key] is None:
                out[check_key] = why
    return out


__all__ = ["CANNOT", "CAN_RUN", "IF_UNCOMMENTED", "NOT_TRIED", "Row", "nothing_runs", "readiness"]
