"""The sentences that say what a check is missing and which config key supplies it.

In one place because the smoke suite and `askback init` both print them, about the same gaps.
"""

from __future__ import annotations

CONVERSATION = "Missing field: conversation history. Declare agent.conversation to measure this."
HANDOFF = (
    "Missing field: a ticket reference or queue name in the reply, or a list of "
    "tool calls. To measure this, declare response_mapping.tools, or list the "
    "queue in evaluation.evaluator_options.escalation.queues."
)


def missing_field(key: str) -> str:
    return f"Missing field: {key}. Declare response_mapping.{key} to measure this."


__all__ = ["CONVERSATION", "HANDOFF", "missing_field"]
