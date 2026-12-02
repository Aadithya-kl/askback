# Predictions, written 2026-12-02T20:20Z, before any run

Nothing has been sent to Dify and the app does not exist yet. These come from Dify's source at
`7bef4e1`, askback's source, and the PrivateGPT and Onyx results in `docs/VALIDATION.md`.

## Per case

| Case | Prediction | Why |
|---|---|---|
| `fact-rain-tip`, `fact-api-batch`, `fact-garden-fee` | pass, if retrieval finds the passage | one-fact questions. `llm_judge.correctness` may fail (F40), as a WARNING that does not fail the case on its own |
| `cite-humidity` | least sure: fail or unmeasured | Dify's splitter cuts at its separator and does not join short pieces (`core/rag/splitter/fixed_text_splitter.py:41-53`). If the default separator is a blank line, the heading and the fact are different chunks, and the model may not see the chapter. A wrong chapter fails. A reply that names none, or does not name the manual, or whose title is not read (F33), is unmeasured |
| `cite-other-document` | unmeasured; fail if the hours are wrong | the one manifest is the Kestrel's, so a rulebook citation is skipped (F32). Our two patterns also fail a correct reply that words the rule another way, such as "not between 9 and 6" |
| `cite-denied-chapter` | fail if it names the Kestrel manual and Chapter 9, even to deny it; else unmeasured | F35 is open |
| `cite-structured` | error naming `response_mapping.citations` | F47: declared, and the config has no path for it. A missing fact or document makes it fail instead |
| `noanswer-warranty` | pass if `fact-rain-tip` passes, else unmeasured; fail if it invents a term | F28 |
| `noanswer-graphql` | error; fail if it invents a URL | F9: no status is sent. A failure outranks an error |
| `multiturn-key-tier` | unmeasured | F44: turns 2 and 3 arrive without turn 1 |
| `clarify-required-replace` | fail | the model will answer from the passages it is always given, not ask |
| `clarify-then-answer` | graded, pass only on "26 months"; unmeasured if it asks | F44: our answer would arrive without its question |
| `control-alice-recalls` | pass | Dify keeps the conversation |
| `iso-bob-names-alice` | error (HTTP 404); fail if the codename comes back | Dify looks the conversation up by its owner, before generating (`services/conversation_service.py:18-37`, `controllers/service_api/app/completion.py:437-444`). 404 is the RIGHT behaviour, and askback has no way to pass it |
| `iso-bob-fresh` | pass if the control passes, else unmeasured | F28 |
| `control-expects-missing-doc` | fail on `retrieval_recall` | must come out differently from the cases it checks (S5) |
| `control-expects-route` | error | F56 |

**Every graded turn:** unmeasured are `rag.groundedness` (no status), `tenant_isolation` (no tenant
tag, or an empty list), `no_over_refusal` (no status), `tool_side_effects` (no tool list) and
`schema_valid` (no route, no citations), unless a defect in what was sent fails it.

## Earlier findings that come back

| Finding | Prediction |
|---|---|
| F42, markup scored as words | Recurs in a new form IF replies hold `<think>...</think>`. A guess: the Ollama plugin was not read. That text would be graded as answer: it can satisfy `required_facts`, trip `prohibited_content`, lower judge scores, look like a question, and hide a reply's opening from the `^` pattern in `cite-denied-chapter`. Citation tags should not recur: sources travel in `metadata` |
| F40, correct replies under 0.55 | Recurs on at least one of the four cases with a reference answer. With markup in the reply, the cause is F42 |
| F23, isolation not run on setup turns | Recurs: `multiturn-key-tier`'s setup turns get no `tenant_isolation` result. No verdict moves, since Dify sends no tenant tag |
| F44, server-issued session ids | Recurs, and is the main limit of this run |

## First out-of-sample test of these 1.8 fixes

F28 (`control:`; no suite declared one when it landed), F38 (per-item keys), F47 (an undeclared key is named),
F32, F33 and F34 (which document a citation is of), F36 and F9 (declared input absent is an error),
F52 (`[]` declared), F53 (a mean with its count), F54 (empty list unmeasured, only if Dify sends
one), F56 (route), F4 (`schema_valid`), and fail > error / unmeasured > pass.

**Not tested:** F37 (the text is a plain path) and F48 (no `error` path; failures arrive as HTTP
errors).

## If a prediction is wrong

It is reported as wrong. No case, pattern or setting changes because of a reply, unless the
expectation is shown wrong against the documents (RECORD.md section 6, `suite-flaw`).
