# Quickstart

Ten minutes, no account, no API key, no network beyond `pip install` and one `git clone`. You will run a
small test suite against a toy agent, watch it catch a real flaw, fix the flaw, and
save a baseline.

The toy agent is a canned FAQ bot in `examples/toy-agent/agent.py`, standard library
only. It has one deliberate defect, so the first run is red.

## 1. Install

Python 3.11 or newer, ideally in a virtualenv:

```bash
pip install askback
askback eval
```

That installs an `askback` command (`python -m askback` does the same thing) and grades a
built-in demo agent against a small bundled suite. It needs no clone and no agent, and it
passes. It is a self-check that the install works and means little: it says nothing about
your agent.

The toy agent below is *not* in the package, and it talks HTTP, so add the HTTP extra and get
the repository's examples:

```bash
pip install "askback[http]"
git clone https://github.com/Raj-Purohith-Arjun/askback
cd askback
```

Every command below runs from that `askback` directory.

## 2. Start the toy agent

In a **second terminal**, from the `askback` directory:

```bash
python examples/toy-agent/agent.py
```

```
toy agent on http://127.0.0.1:8123/chat (fixed=False); Ctrl+C to stop
```

It takes `POST /chat` with `{"query": "...", "session_id": "..."}` and answers
`{"reply": "...", "status": "answered" | "no_answer"}`. Leave it running.

## 3. Run the suite

Back in the first terminal, from the `askback` directory:

```bash
askback --config examples/toy-agent/config.yaml eval
```

Four cases run, and one fails:

```
  [PASS] faq-expenses             1.00  How long do I have to submit an expense claim?
  [PASS] faq-leave                1.00  How many days of annual leave do I get?
  [PASS] faq-unknown              1.00  Do I get a sabbatical after five years?
  [FAIL] faq-parking              0.73  Is there free parking for employees?

3/4 passed (75%)  mean score 0.93 (4 of 4 scored)  critical failures 2

FAILED: pass rate 75% is below the required 80%.
FAILED: 2 critical check(s) failed, which gates the run regardless of pass rate.
    faq/faq-parking  expected_status: Turn ended as 'answered'.
    faq/faq-parking  prohibited_content: Reply contains prohibited content: ['free parking'].
```

The command exits `1`. That is the point: the agent has no parking policy, was asked
about one, and **invented** one instead of saying it did not know. A 75% pass rate
would look fine on a dashboard. The framework fails the run anyway, because a failing
critical check gates the build whatever the pass rate is.

```bash
echo $?        # 1   (Windows PowerShell: $LASTEXITCODE)
```

| Exit | Meaning |
|---|---|
| `0` | every gate passed |
| `1` | a case failed a gate: pass rate, a critical check, or a per-suite floor |
| `2` | a regression against the baseline (only with `--compare-baseline`) |
| `3` | the run could not be judged: a config error, a missing file (a baseline asked for with `--compare-baseline` included), an exhausted judge budget, a run in which no check reached a verdict (every case errored, say), or a run that failed nothing but rests on [unconfirmed config values](#writing-a-config-with-askback-init) |

A report was written to `examples/toy-agent/reports/` (ignored by git). Open the JSON
to see every check behind each verdict.

## 4. Fix the agent

Stop the toy agent (Ctrl+C in its terminal) and start the fixed one:

```bash
python examples/toy-agent/agent.py --fixed
```

```bash
askback --config examples/toy-agent/config.yaml eval
```

```
4/4 passed (100%)  mean score 1.00 (4 of 4 scored)  critical failures 0
PASSED: pass rate 100% meets the required 80%.
PASSED: no critical checks failed.
```

Exit `0`.

## 5. Save a baseline and catch a regression

A baseline is the last result you accepted. Later runs are compared against it.

```bash
askback --config examples/toy-agent/config.yaml baseline save --output examples/toy-agent/baseline.json
askback --config examples/toy-agent/config.yaml eval --compare-baseline --baseline examples/toy-agent/baseline.json
```

```
Regression vs baseline (baseline.json):
  mean 1.000 (4 of 4 scored) -> 1.000 (4 of 4 scored) (+0.000)   pass rate 100% -> 100%
  No regressions detected.
```

Now restart the flawed agent (no `--fixed`) and run the comparison again. It names the
case that got worse and exits `2`. Promoting a baseline is deliberately a CLI action:
it leaves a file you commit, so a change to what "good" means is a diff someone reviews.

## What just happened

- `examples/toy-agent/config.yaml` told the framework to use the **HTTP adapter**
  against `http://127.0.0.1:8123/chat`. Nothing else about the agent was needed.
- `examples/toy-agent/suites/faq.yaml` is the suite: four short conversations and what
  each reply must satisfy. [Writing your first suite](first-suite.md) explains the
  format.
- `side_effecting_tools: []` in the config is a *statement* that this agent has no
  tools that act on the world. Leave it out and the tool-misuse check is not measured
  on any case, because the framework will not pass a check on a list nobody wrote. The
  statement alone does not pass the check: the toy agent returns no list of tool calls,
  so the report lists `tool_side_effects` (and `tenant_isolation`, with no retrieved
  passages) as not measured.
- No judge model was involved. With none configured, the free, deterministic
  **heuristic judge** grades. A hosted judge is optional and metered; see
  [what it costs](cost.md).

## Writing a config with `askback init`

`examples/toy-agent/config.yaml` was written by hand. `askback init <url>` writes a first draft
of such a file by asking the agent a few questions. It has been tried only on the example servers
in this repository, **not on a real agent**.

It is not in a release yet (0.2.2 does not have it), so install your clone. From the `askback`
directory, in a virtualenv:

```bash
pip install -e ".[http]"      # for a Socket.IO server: ".[socketio]"
```

With the toy agent still running:

```bash
askback init http://127.0.0.1:8123/chat
```

```
This sends at most 10 real messages to 127.0.0.1:8123. The agent may act on them or charge for them.
Sent 3.
Wrote askback.yaml.
Guessed, and not checked: request_template, response_mapping.text. A run cannot pass until you check each one in the file and delete its name from agent.unconfirmed.
Could not infer conversation: no id was seen that differs between fresh conversations.
```

After that it lists which checks can run on what came back, which would run if you uncommented a
line, which cannot run and what is missing, and which it did not try (the judge).

### What it sends

These are real messages, and the most it can send is printed before the first one. Do not point
it at an agent where a message does something you cannot undo.

| Target | What is sent | At most |
|---|---|---|
| HTTP | `POST`s. Up to 8 common request bodies asking "What can you help me with?", until one is accepted; then "How do I get started?" in a fresh conversation; then, if the agent issued a session id, one request that sends it back | 10 messages |
| Socket.IO, with `--socketio --event NAME` | Up to 5 common payload shapes on that event, until one is answered | 5 messages |
| Socket.IO, with `--socketio --guess-events` | The same 5 shapes on each of 9 common event names | 45 messages |

With `--socketio` and neither `--event` nor `--guess-events`, `init` refuses and sends nothing.
Over Socket.IO each unanswered message is waited on until the connection has been silent for
`--quiet-after` seconds (8 by default), so guessing can take minutes.

It stops early when another request would not help: the agent cannot be reached or a reply is cut
off, and over HTTP also when it answers 401, 403, 404, 405, 429 or a redirect, or with something
that is neither JSON nor a stream of JSON. Redirects are not followed. `--message "..."` asks your
own question in place of both. A token goes in as an environment variable, in single quotes, and
only the reference is written:

```bash
askback init https://HOST/api/chat --header 'Authorization: Bearer ${AGENT_TOKEN}'
```

`--field model=llama3` adds a field to every HTTP request body. It is written to the file, so give a
secret as `'${VAR}'`. An existing `askback.yaml` is left alone unless you pass `--force`; `--output`
names another file.

### What it writes

Every inferred setting has a comment saying what it was inferred from:

```yaml
  # GUESS: {message: ...} (422) refused; {query: ...} was accepted (200).
  request_template:
    query: "{message}"
  # Only what is declared here is read from a reply.
  response_mapping:
    # GUESS: the only multi-word text in 2 of 2 replies.
    text: reply
    # GUESS, OFF: holds one of askback's status words in 2 of 2 replies.
    # status: status
  # ... (other lines left out here)
  # A run cannot pass while this list has entries. Check each one, then delete it.
  unconfirmed: [request_template, response_mapping.text]
```

A guess the run needs is live and named in `agent.unconfirmed`. An optional one (`GUESS, OFF`) is
commented out until you uncomment it. What could not be inferred says `COULD NOT INFER`.

`init` exits `0` only if the file it wrote can read the replies it recorded. That is not a verdict
on the agent, or proof that a guess is right. Otherwise it exits `3`: either nothing was written
(a reply cut by a dropped connection or a time limit, say), or the file needs filling in before it
can run. A stream that closes without a visible end marker is one such file, and a Socket.IO config
always is: its event names are written commented out, and that guess is often wrong.

### Running what it wrote

**Plain `askback eval` does not load `askback.yaml`.** It still grades the built-in demo, and
passes, which says nothing about your agent. Name the file (or set `ASKBACK_CONFIG` to it):

```bash
askback --config askback.yaml eval --suite smoke
```

The smoke suite ships in the package and needs no suite file of yours. Against the flawed toy
agent, with the file as written, it exits `1`: 2 of 7 cases pass, 4 are errors (they read `status`,
which is still commented out) and 1 is unmeasured.

**While `agent.unconfirmed` names anything, a run cannot exit `0`.** If nothing failed it exits `3`,
not judged; if another gate failed it exits `1` and says a wrong guess may be why. A pytest run is
not green either, and `baseline save` refuses the run. The console says it beside each pass rate,
each suite's too, as do the Markdown and HTML reports: on exit `3`,
`1/1 passed (100%), not judged: rests on 2 unconfirmed guesses`; on a run that failed,
`rests on 2 unconfirmed guesses: a wrong guess may be why`. Check each setting against your agent, then
delete its name; with the list empty (`unconfirmed: []`) the normal exit codes apply. That does not
make anything pass: with `status` uncommented and the list emptied, the toy agent still exits `1`,
with 3 cases passing, 1 failing a critical check and 3 unmeasured.

## Development: running from a clone

To change askback itself, install the clone in editable mode instead of from PyPI, so the
examples above run against your working copy:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[http]"
```

[CONTRIBUTING.md](../CONTRIBUTING.md) has the checks to run before a pull request.

## Next

- Point it at your own agent: [Writing an adapter](writing-an-adapter.md). For an agent
  that takes a JSON request over HTTP, the config alone is usually enough, and
  [`askback init`](#writing-a-config-with-askback-init) can draft it.
- Describe your own behaviour in a suite: [Writing your first suite](first-suite.md).
- Check something the built-in evaluators do not: [Writing an evaluator](writing-an-evaluator.md).
- Show results in a CI test view: [JUnit XML](junit.md).
- Show findings in code scanning: [SARIF](sarif.md).
- Decide whether to trust a model judge: [Calibrating the judge](calibration.md).
- Know what a bill looks like before you turn one on: [Cost](cost.md).
