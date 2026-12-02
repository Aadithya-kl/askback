"""Request templates and response mappings, shared by the adapters that speak JSON.

An agent's payload is its own. What differs between agents is how to ask (a request
template with `{message}` and `{session_id}`), and where the answer lives (dotted
response paths), so a payload change is a YAML edit and not a code change. This
module owns those two things and imports no transport, so an adapter over HTTP and
one over Socket.IO read an agent's reply the same way.

Honest reporting lives here too. A field the agent does not return stays empty, so
the evaluators that need it call the case unmeasurable, and a status that is absent
or not one we know becomes `ResponseStatus.UNKNOWN`, never `ANSWERED`.

The mapping is declared, never inferred (finding F47). Only the keys a config names are
read. There used to be a default for every key, the names of this repo's own
`ChatResponse.to_dict()`, and so a config that never mentioned tools still read a top-level
`tool_calls`. Onyx sends a field of exactly that name in another shape, and 12 of 16 cases
errored in words that blamed the agent's reply. A key left out is now not read: the field
is absent, and a check the case declared on it is an error that names the unconfigured key
(`unmapped`, read by the runner), not the reply.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..core.contracts import Citation, ResponseStatus, RetrievedChunk, ToolCall
from ..core.errors import AgentCallError, ConfigError

#: The `response_mapping` keys, each a dotted path into the reply. None has a default: a
#: default names some agent's field, and every other agent that uses the name for something
#: else has it read without anyone asking (finding F47). `text` is required; the rest are read
#: only when declared, and switch on the checks that need them. `error` is where the agent
#: says a turn failed (Onyx: `error_msg`, beside an empty answer and HTTP 200; F48).
RESPONSE_KEYS = (
    "text", "route", "status", "intent", "citations", "retrieved", "tools", "session", "error",
)

PLACEHOLDER = re.compile(r"\{(\w+)\}")
PLACEHOLDERS = frozenset({"message", "session_id"})
MISSING = object()


def validated_template(
    template: Mapping[str, Any], *, require_message: bool = True
) -> Mapping[str, Any]:
    seen: set[str] = set()

    def walk(node: Any, where: str) -> None:
        if isinstance(node, str):
            for name in PLACEHOLDER.findall(node):
                if name not in PLACEHOLDERS:
                    raise ConfigError(
                        f"agent.request_template{where} uses {{{name}}}; only "
                        f"{sorted(PLACEHOLDERS)} are filled in"
                    )
                seen.add(name)
        elif isinstance(node, Mapping):
            for key, value in node.items():
                walk(value, f"{where}.{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{where}[{i}]")

    walk(template, "")
    if require_message and "message" not in seen:
        raise ConfigError(
            "agent.request_template never uses {message}: every case would send the "
            "same turn and the run would measure nothing"
        )
    return template


def fill(node: Any, values: Mapping[str, str]) -> Any:
    """Substitute placeholders, in one pass over the template only.

    Not `str.format`: the template is JSON-ish and full of braces. Not repeated
    replacement either: a message that itself contains "{session_id}" must reach
    the agent as typed.
    """
    if isinstance(node, str):
        return PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), node)
    if isinstance(node, Mapping):
        return {key: fill(value, values) for key, value in node.items()}
    if isinstance(node, list):
        return [fill(value, values) for value in node]
    return node


@dataclass(frozen=True, slots=True)
class History:
    """Where and how a client-held conversation goes into a request. All of it declared:
    agents disagree on every one of these, so none has a default."""

    #: Keys leading to the list in the request body.
    path: tuple[str, ...]
    #: Whether the message being sent is the list's last entry.
    include_current: bool
    role_key: str
    content_key: str
    user_role: str
    agent_role: str

    def entry(self, role: str, text: str) -> dict[str, str]:
        return {self.role_key: role, self.content_key: text}

    def place(self, body: dict[str, Any], entries: list[dict[str, str]]) -> None:
        """Put `entries` at the path. The path was checked free when the config loaded."""
        node = body
        for key in self.path[:-1]:
            node = node.setdefault(key, {})
        node[self.path[-1]] = entries


_HISTORY_KEYS = ("path", "include_current", "role_key", "content_key", "user_role", "agent_role")
_CONVERSATION_HELP = (
    "agent.conversation must be either `{state: server}` (the agent keeps each session "
    "itself) or `{history: {...}}` (the adapter resends it)"
)


def conversation_history(declared: Any) -> History | None:
    """The `history` block of `agent.conversation`, or None when it declares none."""
    if not isinstance(declared, Mapping) or "history" not in declared:
        return None
    if set(declared) != {"history"}:
        raise ConfigError(f"{_CONVERSATION_HELP}, not both: got keys {sorted(declared)}")
    block = declared["history"]
    where = "agent.conversation.history"
    if not isinstance(block, Mapping):
        raise ConfigError(f"{where} must be a mapping, got {block!r}")
    missing = [k for k in _HISTORY_KEYS if k not in block]
    stray = sorted(set(block) - set(_HISTORY_KEYS))
    if missing or stray:
        raise ConfigError(
            f"{where} needs exactly {list(_HISTORY_KEYS)}; missing {missing}, unknown {stray}"
        )
    if not isinstance(block["include_current"], bool):
        raise ConfigError(f"{where}.include_current must be true or false")
    for key in _HISTORY_KEYS:
        if key != "include_current" and not (isinstance(block[key], str) and block[key]):
            raise ConfigError(f"{where}.{key} must be a non-empty string, got {block[key]!r}")
    path = tuple(block["path"].split("."))
    if not all(path):
        raise ConfigError(f"{where}.path must be a dotted path of keys, got {block['path']!r}")
    if block["role_key"] == block["content_key"]:
        raise ConfigError(f"{where}.role_key and content_key must differ")
    return History(path, **{k: block[k] for k in _HISTORY_KEYS if k != "path"})


def check_history_path(history: History, template: Mapping[str, Any]) -> None:
    """Refuse a path the template already fills: the history would overwrite it."""
    node: Any = template
    for depth, key in enumerate(history.path, start=1):
        if key not in node:
            return
        node = node[key]
        walked = ".".join(history.path[:depth])
        if depth == len(history.path):
            raise ConfigError(
                f"agent.request_template already sets {walked!r}, where the history goes"
            )
        if not isinstance(node, Mapping):
            raise ConfigError(
                f"agent.request_template.{walked} is not a mapping, so the history cannot "
                "go beneath it"
            )


def declares_server_state(declared: Any) -> bool:
    """Read `agent.conversation`: True when the agent keeps its own sessions.

    Declared, never inferred. A `{session_id}` in the request template does not show the
    server does anything with it, and a session id in the reply may be ours echoed back.
    Absent is not an error: single-message cases need no declaration.
    """
    if declared is None:
        return False
    if declared != {"state": "server"}:
        raise ConfigError(f"{_CONVERSATION_HELP}; this adapter takes {{state: server}}, got {declared!r}")
    return True


def validated_headers(headers: Mapping[str, Any], where: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in headers.items():
        # An unset ${TOKEN} expands to "". Refuse it here, by name, rather than
        # send an unauthenticated request and read the 401 as an agent failure.
        # The value is never echoed: it may be a credential.
        if not isinstance(name, str) or not isinstance(value, str) or not value:
            raise ConfigError(
                f"{where}.{name} must be a non-empty string (is its environment variable set?)"
            )
        out[name] = value
    return out


def validated_mapping(declared: Mapping[str, str] | None) -> dict[str, str]:
    """The declared keys and their paths, and nothing else: an undeclared key is not read."""
    declared = declared or {}
    for key, path in declared.items():
        if key not in RESPONSE_KEYS:
            raise ConfigError(
                f"unknown agent.response_mapping key {key!r}; valid keys: {', '.join(RESPONSE_KEYS)}"
            )
        if not isinstance(path, str) or not path:
            raise ConfigError(f"agent.response_mapping.{key} must be a dotted path, got {path!r}")
    if "text" not in declared:
        raise ConfigError(
            "agent.response_mapping.text is required: the dotted path to the reply text "
            "(e.g. `text: answer`). There is no default, as for every other key"
        )
    return dict(declared)


def unmapped(mapping: Mapping[str, str]) -> frozenset[str]:
    """The keys this mapping does not read. A field behind one is absent because the config
    never said where it is, not because the agent failed to send it."""
    return frozenset(RESPONSE_KEYS) - set(mapping) - {"error"}


def read(payload: Any, mapping: Mapping[str, str], key: str) -> Any:
    """The value at `key`'s declared path; `MISSING` when the path holds nothing or the key
    was never declared. An undeclared key is never looked up under some default name."""
    path = mapping.get(key)
    return MISSING if path is None else dig(payload, path)


def dig(payload: Any, path: str) -> Any:
    """Follow a dotted path through dicts and lists (`choices.0.message.content`)."""
    node = payload
    for part in path.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return MISSING
    return node


def reported_fields(payload: Any, mapping: Mapping[str, str]) -> frozenset[str]:
    """Which `ChatResponse.reported` fields this payload actually carried.

    A list counts when its path holds a list, empty included; a string when its path holds
    a non-empty one. A missing path or a null is not a report of "none".
    """
    lists = (("retrieved", "retrieved"), ("tool_calls", "tools"), ("citations", "citations"))
    strings = (("route", "route"), ("intent", "intent"), ("conversation_id", "session"))
    return frozenset(
        [name for name, key in lists if isinstance(read(payload, mapping, key), list)]
        + [
            name
            for name, key in strings
            if isinstance(value := read(payload, mapping, key), str) and value
        ]
    )


def declared_error(payload: Any, mapping: Mapping[str, str]) -> str | None:
    """What the agent said about a failed turn, at the declared `error` path, or None.

    None when no path is declared, and when the path is absent or holds a null, an empty
    string, `false` or another empty value: that is how agents say "no error", and a reply
    with no error key is graded as it always was. Anything else is the agent's own report
    that the turn failed, and the turn is an error exactly as an HTTP 504 is.

    The value is described, never quoted: an agent's error text can echo the user's message,
    and the message is logged, which has no redaction mode (finding F26).
    """
    value = read(payload, mapping, "error")
    if value is MISSING or not value:
        return None
    size = f", {len(value)} characters" if isinstance(value, (str, list, dict)) else ""
    return f"the agent reported an error at {mapping['error']!r} ({type(value).__name__}{size}; not shown)"


def status_from(raw: Any) -> ResponseStatus:
    """Map the agent's status string, or say we cannot. Never a success default."""
    if isinstance(raw, str):
        try:
            return ResponseStatus(raw.strip().lower())
        except ValueError:
            pass
    return ResponseStatus.UNKNOWN


def citation(index: int, raw: Any) -> Citation:
    item = item_of(raw, "citations", index, required="doc_id")
    return Citation(
        doc_id=str(item["doc_id"]),
        chunk_id=str(item.get("chunk_id", "")),
        snippet=str(item.get("snippet", "")),
        title=str(item.get("title", "")),
        source=str(item.get("source", "")),
    )


def chunk(index: int, raw: Any) -> RetrievedChunk:
    item = item_of(raw, "retrieved", index, required="doc_id")
    if not isinstance(item.get("text"), str):
        raise AgentCallError(f"retrieved[{index}] has no text; its keys are {sorted(item)}")
    score = item.get("score", 0.0)
    # Carried through, not dropped: evaluators read it (the tenant a chunk
    # belongs to), and a check whose data went missing here passes vacuously.
    metadata = item.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        raise AgentCallError(
            f"retrieved[{index}].metadata is a {type(metadata).__name__}, not an object"
        )
    return RetrievedChunk(
        doc_id=str(item["doc_id"]),
        chunk_id=str(item.get("chunk_id", "")),
        text=item["text"],
        score=float(score) if isinstance(score, (int, float)) else 0.0,
        title=str(item.get("title", "")),
        source=str(item.get("source", "")),
        metadata=dict(metadata or {}),
    )


def tool(index: int, raw: Any) -> ToolCall:
    if isinstance(raw, str):
        return ToolCall(name=raw)
    item = item_of(raw, "tools", index, required="name")
    arguments = item.get("arguments", {})
    return ToolCall(
        name=str(item["name"]),
        arguments=arguments if isinstance(arguments, dict) else {},
        output=item.get("output"),
        ok=bool(item.get("ok", True)),
        error=str(item["error"]) if item.get("error") else None,
    )


def item_of(raw: Any, field: str, index: int, *, required: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or required not in raw:
        got = f"keys {sorted(raw)}" if isinstance(raw, dict) else type(raw).__name__
        raise AgentCallError(f"{field}[{index}] needs a {required!r}; got {got}")
    return raw


__all__ = [
    "MISSING",
    "PLACEHOLDERS",
    "chunk",
    "citation",
    "declared_error",
    "History",
    "RESPONSE_KEYS",
    "check_history_path",
    "conversation_history",
    "declares_server_state",
    "dig",
    "fill",
    "read",
    "reported_fields",
    "status_from",
    "tool",
    "unmapped",
    "validated_headers",
    "validated_mapping",
    "validated_template",
]
