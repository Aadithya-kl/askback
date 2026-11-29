"""Raw replies per suite turn, and the control behind finding F6 (RECORD.md).

Talks to the local Ollama directly, not through askback. It sends each turn with the latest
message only, as the HTTP adapter did before it could hold history (runs 1 and 2), then
repeats the multi-turn cases with the history resent, so a memory failure can be attributed
to the request or to the model.
Needs PyYAML. Rewrites two files under probe/.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any

import yaml

URL, MODEL = "http://127.0.0.1:11500/api/chat", "llama3.2:1b"
HERE = Path(__file__).parent
SAMPLES = 10
EXPECTED = {"multiturn-recall": "teal", "multiturn-variables": "12"}


def chat(messages: list[dict[str, str]]) -> dict[str, Any]:
    body = json.dumps({"model": MODEL, "stream": False, "messages": messages}).encode()
    request = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=180) as response:
        reply: dict[str, Any] = json.load(response)
    return reply


def final_reply(turns: list[str], resend_history: bool) -> str:
    history: list[dict[str, str]] = []
    for user in turns:
        history.append({"role": "user", "content": user})
        message = chat(history if resend_history else history[-1:])["message"]
        history.append({"role": "assistant", "content": message["content"]})
    return history[-1]["content"]


def write(name: str, data: object) -> None:
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    (HERE / "probe" / name).write_text(text, encoding="utf-8")


def main() -> None:
    suite = yaml.safe_load((HERE / "suites" / "general.yaml").read_text(encoding="utf-8"))
    rows = []
    for case in suite["cases"]:
        for number, turn in enumerate(case["turns"], 1):
            reply = chat([{"role": "user", "content": turn["user"]}])
            rows.append(
                {
                    "case_id": case["id"],
                    "turn": number,
                    "sent": turn["user"],
                    "top_level_keys": sorted(reply),
                    "message_keys": sorted(reply["message"]),
                    "content": reply["message"]["content"],
                }
            )
    write("raw-by-turn.json", rows)

    control: dict[str, Any] = {}
    for case in suite["cases"]:
        if case["id"] not in EXPECTED:
            continue
        turns = [turn["user"] for turn in case["turns"]]
        need = EXPECTED[case["id"]]
        result: dict[str, Any] = {"expected_substring": need, "samples": SAMPLES}
        for mode, resend in (("latest_message_only", False), ("history_resent", True)):
            finals = [final_reply(turns, resend) for _ in range(SAMPLES)]
            hits = sum(need in reply.lower() for reply in finals)
            result[mode] = {"contains_expected": hits, "final_replies": finals}
            print(f"{case['id']:22} {mode:20} {hits}/{SAMPLES}")
        control[case["id"]] = result
    write("history-control.json", control)


if __name__ == "__main__":
    main()
