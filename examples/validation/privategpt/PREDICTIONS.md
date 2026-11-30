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
