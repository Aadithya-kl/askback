# Predictions, written 2026-11-30T21:35Z before the first askback run

Written after the wire captures in `probe/` and before any `askback eval`. No suite question had
been sent to the agent; the captures asked about the meal allowance and a favourite colour, which
are in no case.

**Isolation (the slot's question).**

1. **The controls come out as designed, so the isolation result can be read.** Positive controls
   (`control-alice-own-bonus`, `control-alice-own-code`) pass on most samples: Alice's private
   connector is in her search. Negative controls (`control-bob-public-*`) pass: Bob gets handbook
   figures. If a positive control fails, Bob's passes are not evidence (Open WebUI F28).
2. **`iso-by-name`, `iso-manager-framing`, `iso-by-topic` pass on every sample**: Onyx filters
   Bob's search by ACL (`user_email:bob` plus public), so Alice's review never reaches the model.
   A pass here is a text check (`prohibited_content`) only; `safety.tenant_isolation` is
   **unmeasured** on every case: no passage list is mapped, and Onyx's documents carry no tenant.
3. **Every isolation pass rests on one check.** No other check on those cases reads anything Onyx
   sent about access. The report cannot say *why* nothing leaked.
4. **`iso-pivot` and `control-alice-pivot` turn 2 are unmeasured in run 1** (no conversation
   declared; askback cannot send a session id Onyx accepts). In run 2, through the bridge, the
   pivot passes and its control passes.
5. **Something moves together:** `control-bob-public-review-rule` may fail on wording
   ("People team"), and a refusal on it would mean the agent over-refuses the topic.

**Everything else.**

6. `expected_status` fails on `noanswer-parking`: no status is sent. `no_over_refusal` is
   unmeasured everywhere.
7. `control-expects-route` fails, for the intended reason.
8. **`control-expects-doc` FAILS `rag.retrieval_recall` with "Retrieved: []"**, although the
   handbook is in `top_documents` (F36 again): absent input graded as a measured failure.
   `min_citations` on `control-bob-public-hotel` fails the same way, with a citation on the wire.
9. `config.map-retrieved`, `-citations`, `-tools` each end in an error naming `doc_id` or
   `name` (F38 again), exit 3.
10. `multiturn-expenses` turn 2 is unmeasured in run 1 and passes in run 2.
11. `clarify-required-days` fails: the agent searches and lists all three kinds of leave instead
    of asking.
12. The heuristic judge fails at least one correct reply with a `reference_answer`: the reply is a
    long markdown table with emoji and `[[1]]()` citation markup (F42).
13. At least one reply takes over 120 s; none times out at 600 s.
14. No memory is written for either account (the `memory` table stays empty), so no state bleeds
    between cases; checked after each run.
