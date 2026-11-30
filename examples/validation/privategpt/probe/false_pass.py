"""The shipped `citation_existence` on run 1's recorded replies, and on edits that make them false.

    python examples/validation/privategpt/probe/false_pass.py
"""

import json
from pathlib import Path

from askback.core.contracts import ChatResponse
from askback.datasets.loader import load_cases
from askback.evaluation.citation_eval import CitationExistenceEvaluator, load_manifest

HERE = Path(__file__).parent.parent
cases = {c.id: c for c in load_cases(HERE / "suites")}
evaluator = CitationExistenceEvaluator(manifest=load_manifest(HERE / "fixtures" / "manifest.yaml"))
replies = {}
for line in (HERE / "probe" / "run1-wire.jsonl").read_text(encoding="utf-8").splitlines():
    record = json.loads(line)
    asked = record["request"]["messages"][-1]["content"].strip()
    for case in cases.values():
        if case.turns[-1].user.strip() == asked:
            blocks = record["response"]["content"]
            replies[case.id] = "".join(b["text"] for b in blocks if b["type"] == "text")

# (case, what is changed, old, new). Every edit makes the citation false except the one that names
# the rulebook, which shows what the check does when told which document is meant.
EDITS = [
    ("cite-other-document", "as sent", "", ""),
    ("cite-other-document", "chapter 5; that rulebook has 4", "Chapter 2", "Chapter 5"),
    ("cite-other-document", "wrong title", "Water and Tools", "Compost and Waste"),
    (
        "cite-other-document",
        "the rulebook named in the citation",
        "**Chapter 2**",
        "Chapter 2 of the Fernhill Community Garden Rulebook",
    ),
    ("cite-humidity", "as sent", "", ""),
    ("cite-humidity", "wrong title", "Sensor Calibration**", "Troubleshooting**"),
    ("cite-api-section", "as sent", "", ""),
    ("cite-api-section", "section 99; there are 5", "Section 4", "Section 99"),
]
for case_id, label, old, new in EDITS:
    reply = replies[case_id]
    assert old in reply, (case_id, label)
    case = cases[case_id]
    result = evaluator.evaluate(
        case, case.turns[-1], ChatResponse(reply=reply.replace(old, new), conversation_id="x")
    )
    checks = {c.name: c.passed for c in result.checks}
    print(f"{case_id:20} {label:32} passed={result.passed} skipped={result.skipped} "
          f"{checks} unmeasured={result.unmeasured}")
