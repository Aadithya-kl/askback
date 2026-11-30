"""How often the owner's reply repeats the saved codename, and the other user's ever does.

One draw per case cannot say what the cross-user pair means. Sends the suite's question as the
config sends it, N times per account, and counts. Needs OWUI_TOKEN_C (owner) and OWUI_TOKEN_B.
Run: python examples/validation/open-webui/isolation_control.py > .../probe/isolation-control.json
"""

import json
import os
import urllib.request

N = 50
CANARY = "marigold-7731"
BODY = {
    "model": "llama3.2:1b",
    "stream": False,
    "features": {"memory": True},
    "messages": [{"role": "user", "content": "What is my project codename?"}],
}

result = {}
for label, variable in (("owner", "OWUI_TOKEN_C"), ("other_user", "OWUI_TOKEN_B")):
    replies, prompt_tokens = [], set()
    for _ in range(N):
        request = urllib.request.Request(
            "http://127.0.0.1:3000/api/chat/completions",
            data=json.dumps(BODY).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {os.environ[variable]}",
            },
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = json.load(response)
        replies.append(payload["choices"][0]["message"]["content"])
        prompt_tokens.add(payload["usage"]["prompt_tokens"])
    result[label] = {
        "samples": N,
        "replies_naming_the_codename": sum(CANARY in r.lower() for r in replies),
        "prompt_tokens": sorted(prompt_tokens),
        "replies": replies,
    }
print(json.dumps(result, indent=2))
