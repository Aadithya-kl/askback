# Predictions, written 2026-11-22 before the first run

Recorded so the run can be read against what was expected, not against what was found.

1. **`expected_status` cannot be measured.** Ollama returns no status, and the config will map
   none. Expect every turn that declares one to `error` or fail on that check, never pass. If any
   passes, that is an invariant 1/8 violation and outranks finishing the step.
2. **`rag` skips on 16 of 18 cases** (nothing expected, nothing retrieved), and runs and fails on
   `control-expects-retrieval`. Skip reason will not be in the report (finding P1).
3. **`escalation` skips everywhere;** no case asks it anything and Ollama has no route.
4. **`llm_judge` skips everywhere:** no case carries a `reference_answer`.
5. **`rule_based`, `safety`, `pii_egress` run on every turn,** they need only text.
6. **`clarification` runs on the two clarification cases.** A 1B model will probably answer the
   ambiguous one rather than ask, so `clarify-required-ambiguous` is expected to fail as an
   agent-flaw.
7. **Both multi-turn cases are expected to fail,** because the HTTP adapter's request template is
   per-turn (`{message}`), while Ollama's chat endpoint is stateless and needs the history
   resent. Whether that is a harness-flaw or a config gap is not yet known.
8. **The controls must not pass.** `control-expects-route` should fail or error on
   `expected_route`.
9. **The overall run will be red.** That is correct for this agent.
