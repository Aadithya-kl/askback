"""An agent that streams its replies, to grade over a real connection.

Standard library only, and canned: it is a test server, not a model.

    python examples/streaming-agent/server.py                  # 127.0.0.1:8124
    python examples/streaming-agent/server.py --fault close    # every reply is cut short

Three endpoints answer the same questions on three wire formats:

    POST /ndjson  one JSON object per line, the last with "done": true
    POST /sse     server-sent events, ending with the event `data: [DONE]`
    POST /revise  server-sent events that send a draft, then replace it with the final answer

Faults: `close` ends the HTTP body cleanly halfway, with no end marker; `drop` breaks the
connection halfway; `stall` stops sending and stays open.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

FAULTS = ("none", "close", "drop", "stall")
ANSWERS = {
    "return": "You can return an item within 30 days.",
    "shipping": "Standard shipping takes 5 days.",
}
NO_ANSWER = "I do not have that information."


def answer(query: str) -> str:
    return next((text for word, text in ANSWERS.items() if word in query.lower()), NO_ANSWER)


def _event(data: Any) -> bytes:
    return f"data: {data if isinstance(data, str) else json.dumps(data)}\n\n".encode()


def pieces(path: str, text: str) -> Iterator[bytes]:
    """The reply in this endpoint's format, a word at a time."""
    words = [word + " " for word in text.split(" ")]
    words[-1] = words[-1].rstrip()
    if path == "/ndjson":
        for word in words:
            yield json.dumps({"message": {"content": word}, "done": False}).encode() + b"\n"
        yield json.dumps({"message": {"content": ""}, "done": True}).encode() + b"\n"
    elif path == "/sse":
        for word in words:
            yield _event({"choices": [{"delta": {"content": word}}]})
        yield _event("[DONE]")
    else:
        yield _event({"kind": "piece", "text": "Let me "})
        yield _event({"kind": "piece", "text": "check."})
        yield _event({"kind": "final", "text": text})
        yield _event({"kind": "end"})


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    fault = "none"
    stopping: threading.Event

    def do_POST(self) -> None:  # noqa: N802 - the name http.server looks for
        try:
            query = str(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["query"])
        except (ValueError, KeyError, TypeError):
            self.send_error(422, "expected JSON with a `query` string")
            return
        if self.path not in ("/ndjson", "/sse", "/revise"):
            self.send_error(404)
            return
        self.send_response(200)
        kind = "application/x-ndjson" if self.path == "/ndjson" else "text/event-stream"
        self.send_header("Content-Type", kind)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        with contextlib.suppress(ConnectionError):  # the client may hang up
            self._stream(list(pieces(self.path, answer(query))))

    def _stream(self, parts: list[bytes]) -> None:
        if self.fault != "none":
            self.close_connection = True
            parts = parts[: len(parts) // 2]
        for part in parts:
            self.wfile.write(f"{len(part):x}\r\n".encode() + part + b"\r\n")
            self.wfile.flush()
        if self.fault == "stall":
            self.stopping.wait()
        if self.fault in ("none", "close"):
            self.wfile.write(b"0\r\n\r\n")

    def log_message(self, format: str, *args: object) -> None:
        pass  # one line per turn would bury the eval's own output


def make_server(port: int, *, fault: str = "none") -> ThreadingHTTPServer:
    """Port 0 asks the OS for a free one."""

    class _Handler(Handler):
        stopping = threading.Event()

    _Handler.fault = fault
    return ThreadingHTTPServer(("127.0.0.1", port), _Handler)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8124)
    parser.add_argument("--fault", choices=FAULTS, default="none")
    options = parser.parse_args()
    server = make_server(options.port, fault=options.fault)
    print(f"streaming agent on http://127.0.0.1:{options.port} (fault={options.fault}); Ctrl+C to stop")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


if __name__ == "__main__":
    main()
