"""A loopback pass-through that keeps every request and reply body. Standard library only.

Copied from ../../privategpt/probe/record_proxy.py, with three changes for Dify: the Authorization
header is forwarded and never written, the upstream is Dify's nginx, and a reply that is not JSON
is kept as text instead of crashing the proxy.

    python -I examples/validation/dify/probe/record_proxy.py OUT.jsonl
    DIFY_URL=http://127.0.0.1:8081/v1/chat-messages askback --config ... eval

UPSTREAM and PORT can be given as a second and third argument, for a test without Dify.
"""

import http.server
import json
import sys
import time
import urllib.error
import urllib.request

OUT = sys.argv[1]
UPSTREAM = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:80"
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 8081


def _body(raw: bytes) -> object:
    try:
        return json.loads(raw)
    except ValueError:
        return {"not_json": raw.decode("utf-8", "replace")}


class Pass(http.server.BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        sent = self.rfile.read(int(self.headers["content-length"]))
        headers = {"content-type": self.headers["content-type"]}
        if self.headers["authorization"]:
            headers["authorization"] = self.headers["authorization"]
        request = urllib.request.Request(UPSTREAM + self.path, sent, headers)
        started = time.time()
        try:
            with urllib.request.urlopen(request, timeout=900) as reply:
                status, kind, body = reply.status, reply.headers["content-type"], reply.read()
        except urllib.error.HTTPError as exc:
            status, kind, body = exc.code, exc.headers["content-type"], exc.read()
        with open(OUT, "a", encoding="utf-8") as out:
            record = {
                "seconds": round(time.time() - started, 1),
                "status": status,
                "request": _body(sent),
                "response": _body(body),
            }
            out.write(json.dumps(record) + "\n")
        self.send_response(status)
        self.send_header("content-type", kind or "application/octet-stream")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Pass).serve_forever()
