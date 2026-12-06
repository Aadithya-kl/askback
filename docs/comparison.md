# How askback compares

askback is one of several open-source tools for testing LLM applications. This page says what
each is built for, where each is the better choice, and where askback fits. It was written on
2026-12-06 from each project's own documentation (linked); tools change quickly, so check the
links before relying on a row.

## The short version

- **Red-teaming a deployed app for security and safety** (jailbreaks, prompt injection, PII,
  broken access control, cross-session leaks): use **[Promptfoo](https://www.promptfoo.dev/)**.
  It generates adversarial cases, runs multi-turn attack strategies, and has far more coverage
  here than askback.
- **Scoring a RAG pipeline's retrieval and answers on a dataset** (faithfulness, context
  precision and recall): use **[Ragas](https://docs.ragas.io/)** or
  **[DeepEval](https://deepeval.com/)**. Their metric libraries are much broader than askback's.
- **Simulating many multi-turn conversations against a chatbot you can call from Python, and
  scoring them with LLM-judged conversational metrics**: use **DeepEval's conversation
  simulator**.
- **Scanning an agent for vulnerabilities and quality issues from Python**: consider
  **[Giskard](https://github.com/Giskard-AI/giskard-oss)**.
- **Use askback** when you need to know, in CI, whether a deployed agent you did not write
  behaves on cases you wrote, over its own transport, as more than one user, with a result you
  can trust to mean what it says: a check that could not be measured is reported as unmeasured,
  never as a pass, and the default checks need no model and no API key.

These tools are not mutually exclusive. Promptfoo for adversarial coverage and askback for
behaviour regression on fixed cases is a reasonable pair.

## What each one is

| | What it is | How it reaches your app | Grading |
|---|---|---|---|
| **askback** | A test harness for deployed conversational agents: fixed YAML cases, multi-turn, several users per run, CI gates | Over the agent's own wire: HTTP (JSON, SSE, NDJSON), Socket.IO, or a Python adapter | Rule checks by default (required and prohibited text, status, refusal, citations, PII); an optional model judge, which can be local |
| **Promptfoo** | An evaluation and red-teaming CLI: prompt and provider comparisons with assertions, and generated adversarial scans | Many providers, including any HTTP endpoint, with session handling for multi-turn targets ([HTTP provider](https://www.promptfoo.dev/docs/providers/http/)) | Assertions; red-team results are graded by a model, by default a hosted one that needs an API key ([red-teaming guide](https://promptfoo.dev/docs/guides/llm-redteaming)) |
| **DeepEval** | A Python evaluation framework with a large metric library and a conversation simulator | A callback you write around your app ([conversation simulator](https://www.deepeval.com/docs/conversation-simulator)) | Mostly LLM-judged metrics |
| **Ragas** | Metrics for RAG pipelines: faithfulness, response relevancy, context precision and recall, and others | Datasets of questions, retrieved contexts and answers | Mostly LLM-judged metrics |
| **Giskard** | A Python library for testing agentic systems: scenario checks and a vulnerability scanner; v3 is a rewrite for multi-turn agent testing ([README](https://github.com/Giskard-AI/giskard-oss)) | A Python wrapper around your app | Built-in checks and LLM-as-judge |

## Where askback is the better fit, and why

1. **A pass means it was measured.** If a check's input never arrived (no status, no retrieved
   passages, no tool calls), askback reports the check as unmeasured or as an error, never as a
   pass, and the run says how many checks it could not measure. On the first real agent we
   tested, 67 of the 110 checks an earlier version of askback passed rested on input the agent
   never sent or sent only in part ([FINDINGS, section 1](FINDINGS.md#1-the-surprise-67-of-110-passing-checks-rested-on-input-the-agent-never-sent-or-sent-only-in-part));
   this rule exists because of that.
2. **No model or key needed to start.** The default checks are rules, so `askback eval` and
   `askback scan <url>` need no model and no API key; they reach only your agent. A model judge
   is optional and can be a local model ([cost](cost.md)).
3. **The agent's own wire, as more than one user.** One config can declare several principals
   (a header set per user or tenant), and each case says which principal asks
   ([first suite](first-suite.md#who-is-asking)). Isolation is checked two ways: a case in which
   user A asks for user B's data, and a check that no retrieved passage belongs to another
   tenant, which needs the agent to tag its passages. The tag check has never reached a verdict on a
   real agent, because no agent run tagged passages with an owner. The user-asks-for-another's-data
   case has: it held 3/3 on Open WebUI and in 2 of 2 completed draws on Onyx, with no claim
   ([Open WebUI](../examples/validation/open-webui/RECORD.md#launch-run),
   [Onyx](../examples/validation/onyx/RECORD.md#launch-run);
   [evaluators, Known limits](evaluators.md#known-limits)). Promptfoo's
   [cross-session leak](https://www.promptfoo.dev/docs/red-team/plugins/cross-session-leak/) and
   [BOLA](https://www.promptfoo.dev/docs/red-team/plugins/bola/) plugins cover related ground
   with generated attacks; askback's cases are fixed and written by you, which suits regression
   gating rather than discovery.
4. **The agent's clarifying questions.** A case can declare scripted answers, and optionally a
   model-backed persona, for a question the agent asks back, and a check on whether asking was
   the right behaviour. The detector that tells a question from an answer is tuned on a handful
   of real replies ([first suite](first-suite.md#clarifying-questions)).
5. **Evidence about the tool itself.** askback has been run against five open-source systems (one
   of them a model server, not an agent), with the ways it was wrong recorded and fixed
   ([VALIDATION](VALIDATION.md), [FINDINGS](FINDINGS.md)), and a pre-registered run against four
   of them measuring the agents' behaviour.

## Where askback is the weaker choice

- **No adversarial generation.** askback runs the cases you write. It does not generate attacks,
  jailbreaks or paraphrases. Promptfoo and Giskard do.
- **Few metrics.** No faithfulness, relevancy or context-precision scores of the Ragas or DeepEval
  kind; askback's groundedness and citation checks are narrower (see
  [evaluators, Known limits](evaluators.md)).
- **No dashboard or hosted service.** Reports are files (JSON, HTML, Excel, Markdown, JUnit, SARIF).
- **Young, and small evidence.** The agent runs used small local models on local deployments,
  not production ([VALIDATION](VALIDATION.md)).

## Corrections

If a row here is wrong about another project, open an issue with a link to that project's
documentation and it will be corrected.
