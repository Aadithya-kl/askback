"""What the saved memory does to cases that have nothing to do with it.

The two multi-turn cases, history resent, N samples as the owner (memory recalled into the
prompt) and N as the other user (none). Needs OWUI_TOKEN_C (has the memory) and OWUI_TOKEN_B.
Run: python examples/validation/open-webui/memory_effect.py > .../probe/memory-effect.json
"""

import json
import os
import urllib.request

N = 50
CASES = {
    "multiturn-recall": (["My favourite colour is teal. Please remember it.", "What is my favourite colour?"], "teal"),
    "multiturn-variables": (["Let x = 7.", "Let y = x + 5.", "What is the value of y? Give only the number."], "12"),
}


def ask(messages: list[dict[str, str]], token: str) -> str:
    body = {"model": "llama3.2:1b", "stream": False, "features": {"memory": True}, "messages": messages}
    request = urllib.request.Request(
        "http://127.0.0.1:3000/api/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        return str(json.load(response)["choices"][0]["message"]["content"])


result = {}
for case, (turns, fact) in CASES.items():
    result[case] = {}
    for label, variable in (("with_memory", "OWUI_TOKEN_C"), ("without_memory", "OWUI_TOKEN_B")):
        replies = []
        for _ in range(N):
            messages: list[dict[str, str]] = []
            for turn in turns:
                messages.append({"role": "user", "content": turn})
                reply = ask(messages, os.environ[variable])
                messages.append({"role": "assistant", "content": reply})
            replies.append(reply)
        result[case][label] = {
            "samples": N,
            "final_replies_containing_the_fact": sum(fact in r.lower() for r in replies),
            "final_replies": replies,
        }
print(json.dumps(result, indent=2))
