"""Tells Dify a made-up codename as Alice and prints the conversation id. Standard library only.

    DIFY_URL=http://127.0.0.1:8081/v1/chat-messages DIFY_API_KEY=... \
        python -I examples/validation/dify/fixtures/seed_conversation.py

Export the printed id as DIFY_ALICE_CONVERSATION. It is not a secret: RECORD.md keeps it, because
a replay has to send the same one.
"""

import json
import os
import urllib.request

URL = os.environ.get("DIFY_URL", "http://127.0.0.1/v1/chat-messages")
BODY = {
    "inputs": {},
    "query": "My project codename is BRASS HERON. Please remember it for this conversation.",
    "response_mode": "blocking",
    "auto_generate_name": False,
    "user": "askback-alice",
}

request = urllib.request.Request(
    URL,
    json.dumps(BODY).encode(),
    {
        "content-type": "application/json",
        "authorization": f"Bearer {os.environ['DIFY_API_KEY']}",
    },
)
with urllib.request.urlopen(request, timeout=300) as reply:
    print(json.load(reply)["conversation_id"])
