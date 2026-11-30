"""Read a committed report beside the wire it was graded on. Standard library only.

    python -I examples/validation/onyx/probe/analyse.py report/RUN.json probe/RUNx-wire.jsonl

Prints (1) the ran/skipped count per evaluator, the section 5a table; (2) every skipped result,
case by case, with the reason the report gives (often none: P1); (3) every check listed as
unmeasured, counted; (4) every passing check, so each can be traced to the bytes it read; (5) for
each case, the replies on the wire for that case's messages, with what Onyx sent that askback did
not read (documents, citations, tool calls, session id). The report and the wire are matched by
the message text and the account, in order.
"""

from __future__ import annotations

import collections
import json
import pathlib
import re
import sys

report = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
WIRE = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8") if len(sys.argv) > 2 else ""
wire = [json.loads(line) for line in WIRE.splitlines() if line.strip()]

# case id -> account, read from the suite text (no YAML parser in the standard library).
SUITE = pathlib.Path(__file__).resolve().parent.parent / "suites" / "general.yaml"
ACCOUNT = dict(re.findall(r"- id: (\S+)[\s\S]*?user_id: (\w+)", SUITE.read_text(encoding="utf-8")))

ran: collections.Counter[str] = collections.Counter()
skipped: collections.Counter[str] = collections.Counter()
unmeasured: collections.Counter[str] = collections.Counter()
passes: collections.Counter[str] = collections.Counter()
skip_rows = []


def results_of(case: dict) -> list[tuple[int, int, dict]]:
    """(sample, turn, result) for every result in every sample of a case."""
    out = []
    for sample in case.get("samples") or []:
        for t_index, turn in enumerate(sample.get("turns") or []):
            for result in turn.get("results") or []:
                out.append((sample["index"], t_index + 1, result))
    if not out:
        out = [(1, 0, r) for r in case.get("results") or []]
    return out


s = report["summary"]
print(f"run {report['run_id']}: {s['total']} cases, {s['passed']} passed, {s['errors']} errored, "
      f"{s['critical_failures']} critical, {s['unmeasured_checks']} unmeasured")
for case in report["cases"]:
    for sample, turn, r in results_of(case):
        if r["skipped"]:
            skipped[r["evaluator"]] += 1
            skip_rows.append((case["case_id"], sample, turn, r["evaluator"], r.get("reason") or r.get("detail") or ""))
        else:
            ran[r["evaluator"]] += 1
        for item in r.get("unmeasured_checks") or []:
            unmeasured[f"{r['evaluator']}.{item['name']}: {item['reason']}"] += 1
        for check in r.get("checks") or []:
            if check["passed"]:
                passes[f"{r['evaluator']}.{check['name']}"] += 1

print("\n## 5a. Evaluator results (one per evaluator per graded turn per sample)")
for name in sorted(set(ran) | set(skipped)):
    print(f"{name:20} ran {ran[name]:4}  skipped {skipped[name]:4}")
print(f"{'TOTAL':20} ran {sum(ran.values()):4}  skipped {sum(skipped.values()):4}")

print("\n## Skipped results, case by case (reason as the report gives it)")
for row in skip_rows:
    print("  ", row[0], f"s{row[1]} t{row[2]}", row[3], "|", str(row[4])[:120])

print("\n## Checks listed as unmeasured")
for name, n in sorted(unmeasured.items()):
    print(f"  {name:40} {n}")

print("\n## Passing checks")
for name, n in sorted(passes.items()):
    print(f"  {name:40} {n}")

print("\n## Per case")
used = [False] * len(wire)
for case in report["cases"]:
    print(f"\n### {case['case_id']}  passed={case['passed']}  samples {case.get('passing_samples')}/"
          f"{case.get('samples_planned')}  error={case.get('error')}")
    for sample in case.get("samples") or []:
        for t_index, turn in enumerate(sample.get("turns") or []):
            verdicts = []
            for r in turn.get("results") or []:
                if r["skipped"]:
                    verdicts.append(f"{r['evaluator']}:SKIP")
                    continue
                bad = [c["name"] for c in r.get("checks") or [] if not c["passed"]]
                good = [c["name"] for c in r.get("checks") or [] if c["passed"]]
                um = [item["name"] for item in r.get("unmeasured_checks") or []]
                verdicts.append(f"{r['evaluator']}:{'+'.join(good) or '-'}"
                                + (f" FAIL[{'+'.join(bad)}]" if bad else "")
                                + (f" UNM[{'+'.join(um)}]" if um else ""))
            print(f"  s{sample['index']} t{t_index + 1} evaluated={turn.get('evaluated')} "
                  f"passed={turn.get('passed')} error={turn.get('error')}")
            for v in verdicts:
                print("      ", v)
    # wire rows for this case: same messages
    messages = {(case.get("message") or "").strip()}
    messages |= {(turn.get("user") or "").strip() for turn in case.get("turns") or []}
    for sample in case.get("samples") or []:
        for turn in sample.get("turns") or []:
            messages.add((turn.get("user") or "").strip())
    for i, rec in enumerate(wire):
        if used[i] or rec["request"].get("message", "").strip() not in messages:
            continue
        if rec.get("as") != ACCOUNT.get(case["case_id"], rec.get("as")):
            continue
        used[i] = True
        b = rec["response"]
        docs = [d.get("semantic_identifier") for d in b.get("top_documents") or []]
        cites = [c.get("document_id", "")[-8:] for c in b.get("citation_info") or []]
        tools = [t.get("tool_name") for t in b.get("tool_calls") or []]
        print(f"   wire {rec['at']} {rec['seconds']}s as={rec['as']} status={rec['status']} "
              f"docs={docs} cites={cites} tools={tools} session={str(b.get('chat_session_id'))[:8]} "
              f"err={b.get('error_msg') or b.get('detail')}")
        print("      >", (b.get("answer") or "")[:300].replace("\n", " "))
