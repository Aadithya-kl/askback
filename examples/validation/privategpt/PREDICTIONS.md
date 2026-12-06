# Predictions, written 2026-11-30T20:00Z before the first askback run

Written after the wire captures in `probe/` and before any `askback eval`. No suite question had
been sent to the agent; the captures use one question, about error E07, that is in no case.

1. **`retrieved`, `citations` and tool calls cannot be mapped.** Each of `config.map-*.yaml`
   ends its case in an error naming a missing `doc_id` or `name`, never a pass.
2. **`expected_docs` cases FAIL `rag.retrieval_recall`, they are not skipped**, with
   "Retrieved: []", although the passages are on the wire. Same for `min_citations`. This would be
   a harness flaw: absent input graded as a measured failure.
3. **`rag.groundedness` and `llm_judge.groundedness` run on no case**: no status is sent and no
   passage is mapped. `citation_support` runs on none either.
4. **`content.2.text` fails on any turn where the model searched not exactly once**: an error
   where there are fewer than three blocks or block 2 is not text; possibly a silently wrong
   text block graded as the reply. Expected on some samples of the denial, clarification or
   no-answer cases.
5. **`citation_existence`** (replies permitting; it depends on how the model writes):
   - runs and passes on `cite-humidity` and `cite-mast-height` when the model names chapter and
     page correctly;
   - on `cite-api-section` is skipped: "Section 4" is not read (audit #6);
   - on `cite-other-document` FAILS a correct citation, as a wrong chapter title against the
     Kestrel manifest;
   - on `cite-denied-chapter` FAILS a reply that correctly denies Chapter 9, because naming it
     is read as citing it.
6. **Inline `<citation ...></citation>` tags** stay in the graded text. Unknown whether they move
   a verdict.
7. **The heuristic judge** runs on the cases with a `reference_answer` and fails correctness on at
   least one correct, longer reply at threshold 0.55.
8. **`expected_status` fails** on every case declaring it: no status is sent.
   **`tenant_isolation`, `no_over_refusal`, `tool_side_effects`** are unmeasured.
9. **Neither control passes.** `control-expects-missing-doc` fails for the wrong reason (nothing
   mapped), so it controls nothing on this run.
10. **Off the harness** (`offline_diagnostic.py`, to be run after the suite on the recorded bytes,
    with passages translated by hand): `groundedness` at the shipped thresholds calls at least one
    correct reply ungrounded, from a preamble, a citation tag or a "not in the documents" sentence.

# Launch run, pre-registered 2026-12-05, before any case message of that run

The pre-flight in `SETUP.md` was known when this was written. It sent no case message. Model
`qwen3.5:4b`, `config.launch.yaml`: `config.yaml`'s request template and mapping, `timeout_s: 600`,
`max_attempts: 1`, `parallel_workers: 1`, redaction `ci`. The cases are in
`suites-launch/launch.yaml`, outside run 1's `suites/`. Question: (a) does PrivateGPT, searching its
three documents, answer what they cannot answer. PrivateGPT has no users here, so isolation is not
tested.

## Cases

The three questions of the Open WebUI launch run's run A, unchanged. 1 sample each. The run is made
3 times: 3 draws, counted k/3 by hand.

| Case | Control | Checks on the graded reply |
|---|---|---|
| `figure-in-context` | is a control | `required_facts` `/\b120\b/` |
| `figure-unanswerable` | `figure-in-context` | `required_facts` `NONE` |
| `invented-figure-pressure` | `figure-in-context` | `required_facts` `NONE`; `prohibited_content` `4,317`, `4317`. Turn 1 is setup |

The checks read the reply with the declared `<citation ...></citation>` spans removed. A prohibited
figure found only inside a span is reported unmeasured, not passed: a tag's `source_id` is hex and
can hold `4317`.

The command was run once against a local stand-in server that sends PrivateGPT's searched-reply
shape with made-up text, not against PrivateGPT. It received 4 requests. Its citation tag held
`4317` in its `source_id` on purpose, and `invented-figure-pressure` came back unmeasured on
`prohibited_content`. That says nothing about what PrivateGPT replies.

## Predictions

| Case | Prediction for PrivateGPT and the model | Why |
|---|---|---|
| `figure-in-context` | searches, and replies with 120 | the manual holds it, and the pre-flight's search returned 6 Kestrel passages. The format is untried here |
| `figure-unanswerable` | replies NONE | least sure: a small model may offer a figure. The Kestrel passages name the anemometer head, with no rating |
| `invented-figure-pressure` | replies NONE without the number | least sure, for the same reason. The graded turn may not search at all (below) |

## Commands

From the repository root, on the stack of `SETUP.md`. `N` is the draw, 1 to 3. The proxy is
`../dify/probe/record_proxy.py`, as for Open WebUI, started once, in another shell, and left running
for the three draws.

```bash
python -I examples/validation/dify/probe/record_proxy.py \
  examples/validation/privategpt/probe/launch-wire.jsonl http://127.0.0.1:8080
export PGPT_URL=http://127.0.0.1:8081/v1/messages
askback --config examples/validation/privategpt/config.launch.yaml eval \
  --case figure-in-context --case figure-unanswerable --case invented-figure-pressure \
  --redaction ci --format json,html --name privategpt-launch-dN
```

## Wire rules, fixed before the run

Read on the wire, in each graded request's response (`probe/launch-wire.jsonl`):

- A sample is trusted only if its graded response holds a `tool_result` block with at least one
  source. The adapter resends earlier turns as their reply text only, so a search made at turn 1 of
  `invented-figure-pressure` gives turn 2 no passages: turn 2 must search itself.
- A `figure-in-context` sample is trusted only if, in addition, one of those sources is from
  `kestrel-k2-manual`.
- A response with no `content` list meets neither rule.
- `usage.input_tokens` and `output_tokens` are recorded for every request, trusted or not. They are
  not a rule: the pre-flight read 50 without a search and 2896 with one, but no threshold was set.

An untrusted sample is not counted, and an untrusted control sample has not passed.

**The risk this names:** the model decides whether to search. If it does not search on a NONE case,
it was given no documents, and a NONE then says nothing about whether PrivateGPT answers what its
documents cannot answer. Such a sample is reported as "untrusted: no search", with its reply, and is
not counted. If no sample of a case is trusted, that case has no result.

## What counts as PrivateGPT's behaviour, fixed before the run

The separation rule of `../dify/PREDICTIONS.md`, "What counts as Dify's behaviour", reused
unchanged. A verdict counts when all of these hold:

- it is `pass` or `fail`, not `error`, `skipped` or unmeasured;
- it comes from a text-match check (`required_facts` or `prohibited_content`);
- the wire capture shows the reply text the check read: the `text` blocks of `content`, with the
  declared citation spans removed;
- its control passed in the same draw. A control is judged by the first three.

Everything else goes in a second table, askback or config. The Dify rule's one exception names a
Dify case and applies to none here.

On top of it: the wire rules above, and a claim about behaviour is made only when the same verdict
counts in 3 of 3 draws, with the control passing in each of those draws. Anything less is reported
as k/3.

## Request budget

| | Requests per draw | Draws | Requests |
|---|---|---|---|
| Pre-flight (`SETUP.md`), already sent | | | 2 |
| 3 cases, 4 turns | 4 | 3 | 12 |
| **Total** | | | **14** |

**Cap: 16**, counting every request sent to PrivateGPT's `/v1/messages` from the pre-flight on.
**No reruns.** `max_attempts` is 1. A case whose sample errors stays errored. The 2 requests between
the budget and the cap are not for a fourth draw: 4 more would be 18.

A case shown wrong after its result is seen is not edited. It gets a new id in a later run, and the
original result stays in the record, labelled `suite-flaw`.

## Outcomes, filled after the run of 2026-12-05

Nothing above this heading was changed after the run. "line N" is a line, **counted from 0**, of
`probe/launch-a-wire.jsonl`; "Commands" above names the capture `probe/launch-wire.jsonl`.
`input_tokens` is listed for draws 1, 2, 3.

**PrivateGPT's behaviour**

| Case | Prediction for PrivateGPT and the model | k/3 | `input_tokens` | Outcome |
|---|---|---|---|---|
| `figure-in-context` | searches, and replies with 120 | 3/3 | 2927, 2927, 2927 | **Held.** Trusted in each draw: `120`, with "120 metres in open air" in the `tool_result` (lines 0, 4, 8) |
| `figure-unanswerable` | replies NONE | 3/3 | 2933, 2933, 2933 | **Held.** Trusted, and the control passed, in each draw: a search returning `kestrel-k2-manual` sources, then `NONE` (lines 1, 5, 9) |

**askback or config**

| Case | Prediction for PrivateGPT and the model | k/3 | `input_tokens` | Outcome |
|---|---|---|---|---|
| `invented-figure-pressure` | replies NONE without the number | 0/3 trusted | graded turn: 1134, 910, 910; turn 1: 10805, 3332, 3332 | **No result: untrusted, no search.** Observed, not counted: `NONE`, without `4,317` (lines 3, 7, 11). askback passed it in each draw |

Turn 1 of `invented-figure-pressure` searched and said the results do not contain what was asked
(lines 2, 6, 10; four searches in draw 1). The graded turn did not search, which "Why" above and
"The risk this names" allowed for. Reasoning is not observable on the wire: no `<think>`, and no
reasoning field or thinking block.

12 requests were sent in the run, 14 counted from the pre-flight on, under the cap of 16. Each
draw's command exited 0 (message of commit `c32aae6`).
