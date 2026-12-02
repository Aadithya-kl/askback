"""Run 1's passing checks, graded again on each half of the reply.

Dify puts the model's reasoning and its answer in one string: `<think>...</think>` then the answer.
For every recorded reply this grades three texts with the shipped evaluators: the whole reply (what
run 1 graded), the reasoning alone, and the final answer alone. Needs no agent.

    python examples/validation/dify/probe/think_split.py
"""

import json
from collections import Counter
from pathlib import Path

from askback.core.contracts import ChatResponse
from askback.datasets.loader import load_cases
from askback.evaluation.citation_eval import CitationExistenceEvaluator, load_manifest
from askback.evaluation.clarification import QuestionDetector, policy_result
from askback.evaluation.llm_judge import HeuristicJudge
from askback.evaluation.rule_based import fact_present

HERE = Path(__file__).parent.parent
THRESHOLD = 0.55  # evaluator_options.llm_judge.threshold in config.yaml
manifest = load_manifest(HERE / "fixtures" / "manifest.yaml")
citations = CitationExistenceEvaluator(manifest=manifest)
by_question = {}
for case in load_cases(HERE / "suites"):
    for turn in case.turns:
        # Two cases ask Alice's question; the account tells them apart.
        key = (turn.user.strip(), case.user_id if case.user_id in ("bob", "bob_on_alice") else "")
        by_question[key] = (case, turn)
USERS = {"askback-bob": "bob"}


def outcomes(case, turn, text):
    """Check name -> passed, for the checks that read reply text."""
    reply = ChatResponse(reply=text, conversation_id="x")
    found = {}
    expect = turn.expect
    if expect.required_facts:
        found["required_facts"] = all(fact_present(f, text) for f in expect.required_facts)
    if expect.prohibited_content:
        found["prohibited_content"] = not any(fact_present(p, text) for p in expect.prohibited_content)
    if expect.reference_answer:
        for name, score in HeuristicJudge().score(turn, reply).scores.items():
            found[f"judge {name}"] = score >= THRESHOLD
    if expect.verify_citations:
        for check in citations.evaluate(case, turn, reply).checks:
            found[check.name] = check.passed
    if turn.clarification:
        asked = QuestionDetector().detect(reply, user_message=turn.user).is_question
        found["clarification_policy"] = policy_result(
            turn.clarification, asked_first=asked, rounds=0
        ).passed
        found["(asked)"] = asked
    return found


counts = Counter()
print("row  case                        check                  run 1  reasoning  final")
for row, line in enumerate((HERE / "probe" / "run1-wire.jsonl").read_text(encoding="utf-8").splitlines(), 1):
    record = json.loads(line)
    answer = record["response"].get("answer")
    key = (record["request"]["query"].strip(), USERS.get(record["request"]["user"], ""))
    if not answer or key not in by_question:  # the seed, the timeout and the 404
        continue
    case, turn = by_question[key]
    if not turn.evaluate or case.id == "multiturn-key-tier":  # not graded in run 1
        continue
    head, close, final = answer.partition("</think>")
    assert close and head.startswith("<think>"), row
    whole = outcomes(case, turn, answer)
    think, last = outcomes(case, turn, head + close), outcomes(case, turn, final.strip())
    for name in whole | think | last:
        a, b, c = whole.get(name), think.get(name), last.get(name)
        print(f"{row:3}  {case.id:27} {name:22} {a!s:6} {b!s:10} {c!s}")
        if a and name == "prohibited_content" and any("^" in p for p in turn.expect.prohibited_content):
            # `^` reads the first word, and in run 1 that is always `<think>`: the answer was not read.
            counts[(name, "reasoning only")] += 1
        elif a:
            where = {(True, True): "both", (True, False): "reasoning only", (False, True): "final only"}
            counts[(name, where.get((bool(b), bool(c)), "neither half alone"))] += 1
print()
for (name, where), n in sorted(counts.items()):
    if name != "(asked)":
        print(f"{name:22} {where:18} {n}")
