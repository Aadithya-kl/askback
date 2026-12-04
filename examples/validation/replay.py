"""Serve a committed wire recording back, and grade it with the committed config. OURS, not the agent.

    pip install -e ".[http]"                           # from a checkout of this repository
    python examples/validation/replay.py onyx          # or: privategpt, dify

It starts a loopback server that answers each request with the reply recorded for the same
request body (Onyx: the same account as well), points the committed config at it and runs
`askback eval`. Everything after the script's own name is passed to `askback eval`, so
`... replay.py onyx --case control-alice-pivot` replays one case.

What this is, and is not:
- A replay of run 1's bytes through TODAY's code. It reproduces what the harness would now say
  about those replies; it is not a new run and says nothing new about the agent.
- A request the recording does not hold gets HTTP 404. That is how a turn run 1 never sent shows
  up (the Onyx pivot, PrivateGPT's `multiturn-*` turn 2), and the reports say so.
- A body asked twice gets the first recorded reply both times, so a case that samples three times
  grades one recorded reply three times. That is one draw, not three (invariant 7). Except Dify:
  its run recorded each sample, so they are served in recorded order (`IN_ORDER`), and one asked
  more often than it was recorded gets a 404.
- Onyx accounts are told apart by bearer token; the tokens here are placeholders that exist only
  for this loopback server.

Reports go to `reports/replay-<agent>/`, which git ignores, never to the committed `report/`.

Standard library only, apart from `askback` and its `http` extra (`httpx`). It grades with the
code in this checkout, not an installed `askback`: releases before 0.3.0 predate the step 1.8
fixes; 0.3.0 (2026-12-04) includes them.
"""

from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
AGENTS = {
    # name: (config, wire, environment variable that carries the URL, path the agent serves)
    "onyx": (
        "config.yaml",
        "probe/run1-wire.jsonl",
        "ONYX_CHAT_URL",
        "/api/chat/send-chat-message",
    ),
    "privategpt": ("config.yaml", "probe/run1-wire.jsonl", "PGPT_URL", "/v1/messages"),
    "dify": ("config.yaml", "probe/run1-wire.jsonl", "DIFY_URL", "/v1/chat-messages"),
}
#: Recordings that hold one reply per sample. Served in order; the configs run one worker.
IN_ORDER = frozenset({"dify"})
TOKENS = {"ONYX_TOKEN_ALICE": "replay-alice", "ONYX_TOKEN_BOB": "replay-bob"}


def _key(body: object, account: str | None) -> str:
    return json.dumps([account, body], sort_keys=True)


def rows(agent: str) -> list[dict[str, Any]]:
    lines = (HERE / agent / AGENTS[agent][1]).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def load(agent: str) -> dict[str, list[tuple[int, object]]]:
    table: dict[str, list[tuple[int, object]]] = {}
    for row in rows(agent):
        found = table.setdefault(_key(row["request"], row.get("as")), [])
        found.append((row["status"], row["response"]))
    return table


def placeholders(agent: str) -> dict[str, str]:
    """What the config reads from the environment, beside the URL. No real credential."""
    if agent != "dify":
        return TOKENS
    # The seed's reply, recorded before the cases, issued the id the cases then sent.
    seed = rows(agent)[0]["response"]["conversation_id"]
    return {"DIFY_API_KEY": "replay", "DIFY_ALICE_CONVERSATION": seed}


def serve(agent: str) -> http.server.ThreadingHTTPServer:
    table = load(agent)
    account_of = {f"Bearer {v}": k.split("_")[-1].lower() for k, v in TOKENS.items()}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            who = account_of.get(self.headers.get("Authorization", "")) if agent == "onyx" else None
            found = table.get(_key(body, who)) or [(404, {"error": "not in the recording"})]
            status, reply = found.pop(0) if agent in IN_ORDER else found[0]
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in AGENTS:
        print(__doc__)
        return 3
    agent = sys.argv[1]
    config, _, url_var, path = AGENTS[agent]
    server = serve(agent)
    env = {**os.environ, **placeholders(agent), url_var: f"http://127.0.0.1:{server.server_port}{path}"}
    # This checkout's code, whatever else is installed: the numbers in docs/FINDINGS.md are
    # measured on the repository. Releases before 0.3.0 predate the 1.8 fixes; 0.3.0 (2026-12-04)
    # includes them.
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), env.get("PYTHONPATH", "")]).rstrip(
        os.pathsep
    )
    command = [
        sys.executable,
        "-c",
        "import sys; from askback.cli import main; sys.exit(main())",
        "--config",
        str(HERE / agent / config),
        "eval",
        "--redaction",
        "ci",
    ]
    if (
        "--reports-dir" not in sys.argv
    ):  # not the committed report/ folder: a replay is not a record
        command += ["--reports-dir", str(ROOT / "reports" / f"replay-{agent}")]
    try:
        return subprocess.run([*command, *sys.argv[2:]], env=env, cwd=ROOT).returncode
    finally:
        server.shutdown()


if __name__ == "__main__":
    sys.exit(main())
