"""A loopback pass-through that keeps every request and reply, byte for byte. Standard library only.

The report is redacted and says nothing about the wire, so tracing a skip to its cause needs what
the agent sent for that very turn (RECORD.md 5b). This forwards both directions unchanged.

    python -I examples/validation/privategpt/probe/record_proxy.py OUT.jsonl
    PGPT_URL=http://127.0.0.1:8081/v1/messages askback --config ... eval
"""

import http.server
import json
import sys
import time
import urllib.error
import urllib.request

UPSTREAM = "http://127.0.0.1:8080"
OUT = sys.argv[1]


class Pass(http.server.BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        sent = self.rfile.read(int(self.headers["content-length"]))
        request = urllib.request.Request(
            UPSTREAM + self.path, sent, {"content-type": self.headers["content-type"]}
        )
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
                "request": json.loads(sent),
                "response": json.loads(body),
            }
            out.write(json.dumps(record) + "\n")
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", 8081), Pass).serve_forever()
