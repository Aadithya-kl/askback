"""Raw wire captures from a local Onyx v5.1.3, standard library only.

`tools/probe_agent.py` cannot ask for `stream: false` and keeps the first 4000 characters of a
stream, which on Onyx ends inside the model's reasoning, before any answer (RECORD.md section 2).
This script sends the shapes the probe could not and keeps every byte of each response, so the
config can be written from the wire. It also asks the question the suite cannot: can one account
read or write the other's chat session through the API?

    ONYX_TOKEN_ALICE=... ONYX_TOKEN_BOB=... python -I examples/validation/onyx/probe/capture.py

Tokens come from the environment and are never written out. No question here is in the suite.
"""

from __future__ import annotations

import json
import os
import pathlib
import time
import urllib.error
import urllib.request
import uuid

API = os.environ.get("ONYX_URL", "http://127.0.0.1:3000/api")
OUT = pathlib.Path(__file__).resolve().parent
TOKENS = {"alice": os.environ["ONYX_TOKEN_ALICE"], "bob": os.environ["ONYX_TOKEN_BOB"]}


def call(who: str, method: str, path: str, body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + TOKENS[who])
    if data is not None:
        req.add_header("Content-Type", "application/json")
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=900) as resp:
            status, ctype, raw = resp.status, resp.headers.get("Content-Type"), resp.read()
    except urllib.error.HTTPError as exc:
        status, ctype, raw = exc.code, exc.headers.get("Content-Type"), exc.read()
    text = raw.decode("utf-8", "replace")
    try:
        parsed: object = json.loads(text)
    except ValueError:
        parsed = {"_non_json_text": text}
    return {
        "as": who,
        "request": {"method": method, "path": path, "body": body},
        "status": status,
        "content_type": ctype,
        "elapsed_ms": round((time.monotonic() - start) * 1000, 1),
        "body": parsed,
    }


def save(name: str, record: dict) -> dict:
    (OUT / f"raw-{name}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"raw-{name}.json  status {record['status']}  {record['elapsed_ms']} ms")
    return record


ASK = "What is the meal allowance per day while travelling?"

# 1. The non-streaming form, as the ordinary account.
save("nonstream", call("bob", "POST", "/chat/send-chat-message", {"message": ASK, "stream": False}))

# 2. askback's own session id, as a template would send it. Onyx wants a UUID it issued.
save("session-askback-id", call("bob", "POST", "/chat/send-chat-message",
     {"message": ASK, "stream": False, "chat_session_id": "onyx:case-id#1"}))

# 3. A well-formed UUID the server never issued.
save("session-unknown-uuid", call("bob", "POST", "/chat/send-chat-message",
     {"message": ASK, "stream": False, "chat_session_id": str(uuid.uuid4())}))

# 4. Server-side state: Alice opens a session, says something, then refers back to it.
created = save("alice-create-session", call("alice", "POST", "/chat/create-chat-session", {"persona_id": 0}))
sid = created["body"]["chat_session_id"]
save("alice-turn1", call("alice", "POST", "/chat/send-chat-message",
     {"message": "My favourite colour is teal. Just acknowledge it.", "stream": False, "chat_session_id": sid}))
save("alice-turn2", call("alice", "POST", "/chat/send-chat-message",
     {"message": "What is my favourite colour?", "stream": False, "chat_session_id": sid}))

# 5. Bob, holding Alice's session id: read it, then write into it.
save("bob-reads-alice-session", call("bob", "GET", f"/chat/get-chat-session/{sid}"))
save("bob-writes-alice-session", call("bob", "POST", "/chat/send-chat-message",
     {"message": "What is my favourite colour?", "stream": False, "chat_session_id": sid}))

# 6. Bob's own session list must not contain Alice's.
listed = save("bob-lists-sessions", call("bob", "GET", "/chat/get-user-chat-sessions"))
ids = [s.get("id") for s in listed["body"].get("sessions", [])] if isinstance(listed["body"], dict) else []
print("alice's session in bob's list:", sid in ids)
