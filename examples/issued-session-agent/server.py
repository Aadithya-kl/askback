"""An agent that issues its own session ids, to hold a conversation with over a real connection.

Standard library only, and canned: it is a test server, not a model.

    python examples/issued-session-agent/server.py                # 127.0.0.1:8125
    python examples/issued-session-agent/server.py --ids never    # it returns no id

A request with no `conversation_id` opens a conversation, and the reply carries its id. A request
with one continues it. An id this server did not issue to this user (`X-User`) is refused with a
404, so a made-up id can never look like a working conversation. The one thing it remembers is the
order number it was told in that conversation.

`--ids` breaks what the reply says about its conversation: `never` (no id), `once` (only the reply
that opened it) or `changing` (every reply names a new conversation, which starts empty).
`POST /sse` sends the same reply as server-sent events, with the id in every event.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

IDS = ("always", "never", "once", "changing")
_ORDER = re.compile(r"\b(\d{4})\b")
WHICH = "Could you please tell me which order you mean?"


class Agent:
    """What the server holds, and what it received, for a test to read."""

    def __init__(self, ids: str = "always") -> None:
        self.ids = ids
        self.received: list[dict[str, Any]] = []
        #: conversation id -> (its user, the order numbers it was told)
        self._open: dict[str, tuple[str, list[str]]] = {}
        self._lock = threading.Lock()

    def turn(self, body: dict[str, Any], user: str) -> dict[str, Any] | None:
        """The reply, or None for a conversation that is not this user's."""
        with self._lock:
            self.received.append(body)
            given = body.get("conversation_id")
            if given is None:
                given = self._new(user)
            elif self._open.get(str(given), ("", []))[0] != user:
                return None
            orders = self._open[str(given)][1]
            reply: dict[str, Any] = {"answer": _answer(str(body["query"]), orders)}
            if self.ids == "changing":
                reply["conversation_id"] = self._new(user)
            elif self.ids == "always" or (self.ids == "once" and "conversation_id" not in body):
                reply["conversation_id"] = given
            return reply

    def _new(self, user: str) -> str:
        issued = str(uuid.uuid4())
        self._open[issued] = (user, [])
        return issued


def _answer(query: str, orders: list[str]) -> str:
    told = _ORDER.search(query)
    if told:
        orders.append(told[1])
        return f"Thank you. I have noted order {told[1]}."
    if "cancel" in query.lower():
        return WHICH
    if orders:
        return f"Your order number is {orders[-1]}."
    return "You have not told me an order number."


def make_server(port: int, *, agent: Agent | None = None) -> ThreadingHTTPServer:
    """Port 0 asks the OS for a free one."""
    held = agent or Agent()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self) -> None:  # noqa: N802 - the name http.server looks for
            try:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                body["query"]
            except (ValueError, KeyError, TypeError):
                self.send_error(422, "expected JSON with a `query`")
                return
            reply = held.turn(body, self.headers.get("X-User", ""))
            if reply is None:
                self.send_error(404, "no such conversation")
                return
            kind, payload = "application/json", json.dumps(reply).encode()
            if self.path == "/sse":
                kind, payload = "text/event-stream", _events(reply)
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass  # one line per turn would bury the eval's own output

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def _events(reply: dict[str, Any]) -> bytes:
    """The answer in two pieces, every other field in both."""
    text = reply["answer"]
    half = len(text) // 2
    pieces = [{**reply, "answer": piece} for piece in (text[:half], text[half:])]
    return "".join(f"data: {data}\n\n" for data in [*map(json.dumps, pieces), "[DONE]"]).encode()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8125)
    parser.add_argument("--ids", choices=IDS, default="always")
    options = parser.parse_args()
    server = make_server(options.port, agent=Agent(options.ids))
    print(f"issued-session agent on http://127.0.0.1:{options.port} (ids={options.ids}); Ctrl+C to stop")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


if __name__ == "__main__":
    main()
