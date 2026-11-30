"""A loopback pass-through that keeps every request and reply. Standard library only. OURS, not Onyx.

Two modes.

  record   forwards each POST unchanged and appends the request and reply to OUT.jsonl. Run 1.
  bridge   the same, and also stands in for what askback cannot do (F44): Onyx only accepts a
           `chat_session_id` it issued, a UUID, and askback can only send its own id
           ("onyx:case#1"). For a body whose `chat_session_id` is not a UUID, the proxy opens an
           Onyx session for that (account, askback id) pair on first sight, with the caller's own
           token, and substitutes its UUID on every later turn. Run 2, multi-turn cases only.

The bridge is a measuring instrument for the multi-turn and pivot cases, not a fix: the record says
which results depend on it. The Authorization header is forwarded and never written; each record
names the account by matching the token against ONYX_TOKEN_ALICE / ONYX_TOKEN_BOB.

    python -I examples/validation/onyx/probe/wire_proxy.py record OUT.jsonl
    python -I examples/validation/onyx/probe/wire_proxy.py bridge OUT.jsonl
"""

from __future__ import annotations

import http.server
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

UPSTREAM = os.environ.get("ONYX_UPSTREAM", "http://127.0.0.1:3000")
MODE, OUT = sys.argv[1], sys.argv[2]
assert MODE in {"record", "bridge"}, MODE
WHO = {
    "Bearer " + os.environ["ONYX_TOKEN_ALICE"]: "alice",
    "Bearer " + os.environ["ONYX_TOKEN_BOB"]: "bob",
}
SESSIONS: dict[tuple[str, str], str] = {}
LOCK = threading.Lock()


def _post(path: str, body: bytes, auth: str) -> tuple[int, str, bytes]:
    req = urllib.request.Request(UPSTREAM + path, body, {"content-type": "application/json"})
    if auth:
        req.add_header("Authorization", auth)
    try:
        with urllib.request.urlopen(req, timeout=900) as reply:
            return reply.status, reply.headers["content-type"], reply.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers["content-type"], exc.read()


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


class Pass(http.server.BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        sent = self.rfile.read(int(self.headers["content-length"]))
        auth = self.headers.get("Authorization", "")
        who = WHO.get(auth, "unknown" if auth else "none")
        request = json.loads(sent)
        forwarded = request
        bridged = None
        sid = request.get("chat_session_id") if isinstance(request, dict) else None
        if MODE == "bridge" and isinstance(sid, str) and not _is_uuid(sid):
            with LOCK:
                key = (who, sid)
                if key not in SESSIONS:
                    status, _, body = _post("/api/chat/create-chat-session",
                                            json.dumps({"persona_id": 0}).encode(), auth)
                    SESSIONS[key] = json.loads(body)["chat_session_id"] if status == 200 else ""
                bridged = SESSIONS[key]
            forwarded = dict(request, chat_session_id=bridged)
        started = time.time()
        status, kind, body = _post(self.path, json.dumps(forwarded).encode(), auth)
        try:
            parsed: object = json.loads(body)
        except ValueError:
            parsed = {"_non_json_text": body.decode("utf-8", "replace")}
        with LOCK, open(OUT, "a", encoding="utf-8") as out:
            out.write(json.dumps({
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
                "seconds": round(time.time() - started, 1),
                "as": who,
                "status": status,
                "request": request,
                "bridged_session": bridged,
                "response": parsed,
            }) + "\n")
        self.send_response(status)
        self.send_header("content-type", kind or "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", 8081), Pass).serve_forever()
