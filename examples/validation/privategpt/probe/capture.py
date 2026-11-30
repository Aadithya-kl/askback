"""Raw wire captures: each request body and the whole response, as sent. Standard library only.

    python -I examples/validation/privategpt/probe/capture.py
"""

import json
import pathlib
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8080/v1/messages"
HERE = pathlib.Path(__file__).parent
CONTEXT = [{"type": "ingested_artifact", "context_filter": {"collection": "askback-validation"}}]
SEARCH = [{"name": "semantic_search", "type": "semantic_search_v1", "context": CONTEXT}]
QUESTION = (
    "What does error code E07 mean on the Kestrel K2, and which chapter and page covers it?"
)
CITED = {"citations": {"enabled": True}, "prompt": {"tools": True, "citations": True}}
CASES = {
    "raw-no-retrieval": {},
    "raw-tool-context-only": {"tool_context": CONTEXT},
    "raw-search-tool": {"tools": SEARCH},
    "raw-search-tool-cited": {"tools": SEARCH, "system": CITED},
    "raw-search-tool-extension": {"tools": SEARCH, "system": {**CITED, "extensions": ["zylon"]}},
}

for name, extra in CASES.items():
    body = {"messages": [{"role": "user", "content": QUESTION}], **extra}
    request = urllib.request.Request(
        URL, json.dumps(body).encode(), {"content-type": "application/json"}
    )
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=900) as reply:
            status, text = reply.status, reply.read().decode()
    except urllib.error.HTTPError as exc:
        status, text = exc.code, exc.read().decode()
    seconds = round(time.time() - started, 1)
    record = {"request": body, "status": status, "seconds": seconds, "response": json.loads(text)}
    (HERE / f"{name}.json").write_text(json.dumps(record, indent=1) + "\n")
    blocks = record["response"].get("content")
    print(name, status, seconds, [b.get("type") for b in blocks] if isinstance(blocks, list) else text[:600])
