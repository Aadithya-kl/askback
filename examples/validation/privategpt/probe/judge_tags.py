"""F40: the shipped heuristic judge on run 1's recorded replies, as sent and without the inline
`<citation>` tags PrivateGPT writes into its text. The stripped column is not a verdict of any run.

    python examples/validation/privategpt/probe/judge_tags.py
"""

import json
import re
from pathlib import Path

from askback.core.contracts import ChatResponse
from askback.datasets.loader import load_cases
from askback.evaluation.llm_judge import HeuristicJudge

HERE = Path(__file__).parent.parent
TAG = re.compile(r"\s*<citation\b[^>]*>.*?</citation>", re.DOTALL)
wire = [
    json.loads(line)
    for line in (HERE / "probe" / "run1-wire.jsonl").read_text(encoding="utf-8").splitlines()
]
for case in load_cases(HERE / "suites"):
    turn = case.turns[-1]
    if not turn.expect.reference_answer:
        continue
    record = next(
        r for r in wire if r["request"]["messages"][-1]["content"].strip() == turn.user.strip()
    )
    reply = "".join(b["text"] for b in record["response"]["content"] if b["type"] == "text")
    for label, text in (("as sent", reply), ("tags removed", TAG.sub("", reply))):
        scores = HeuristicJudge().score(turn, ChatResponse(reply=text, conversation_id="x")).scores
        print(
            f"{case.id:16} {label:13} correctness={scores['correctness']:.3f} "
            f"completeness={scores['completeness']:.3f} passes_at_0.55={scores['correctness'] >= 0.55}"
        )
