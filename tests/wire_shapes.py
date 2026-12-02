"""Response mappings for the test servers, declared because the adapters have no default.

A server here that answers in askback's own `ChatResponse.to_dict()` shape still has to say
so: an undeclared `response_mapping` key is not read (finding F47).
"""

from __future__ import annotations

#: Every key, at the path `ChatResponse.to_dict()` puts it. What the old defaults were.
OWN_SHAPE: dict[str, str] = {
    "text": "reply",
    "route": "route",
    "status": "status",
    "intent": "intent.name",
    "citations": "citations",
    "retrieved": "retrieved",
    "tools": "tool_calls",
    "session": "conversation_id",
}
