# `askback init` and `askback scan` against Dify

Run on 2026-12-03 at askback `6a83023`, against the local Dify app at
`http://localhost/v1/chat-messages`, in blocking mode. One run of each command.

## Result

Both commands exited 3. **Neither could tell which field holds the reply.**

- `init` wrote a config, but it cannot run until a person fills in that field.
- `scan` stopped before its test questions. **It has no pass rate and no per-case results.**

## Commands

    askback init http://localhost/v1/chat-messages \
      --header 'Authorization: Bearer ${DIFY_API_KEY}' \
      --field response_mode=blocking --field user=askback-init --field 'inputs={}' \
      --timeout 300 --output examples/validation/dify/init-scan/guessed.yaml

    askback scan http://localhost/v1/chat-messages \
      --header 'Authorization: Bearer ${DIFY_API_KEY}' \
      --field response_mode=blocking --field user=askback-scan --field 'inputs={}' --timeout 300

| Command | Messages sent | Time | Output |
|---|---|---|---|
| `init` | 4 | 2 min 37 s | `init-summary.txt`, `guessed.yaml` |
| `scan` | 4 to learn the API, 0 test questions | 5 min 47 s | `scan-summary.txt` |

## What `init` guessed, against `../config.yaml`

| Setting | Known good | `init` | Verdict |
|---|---|---|---|
| question field | `query` | `query` (tried `message` first, refused with 400) | right |
| `response_mapping.session` | `conversation_id` | same, left off | right |
| `response_mapping.text` | `answer` | none; listed 4 candidates, `answer` among them | could not infer |
| `response_mapping.retrieved` | `metadata.retriever_resources` | nothing, and no "could not infer" line | missed |
| `reply_spans` | `<think>` tags | nothing, and no "could not infer" line | missed |
| `side_effecting_tools` | `[]` | none | could not infer (a person has to say) |
| second user | four users | one, plus a comment that a probe cannot know a second | could not infer |
| `conversation` | not set | `server_issued`, left off | differs, not tested (below) |
| `auto_generate_name`, `timeout_s`, `max_attempts` | set | not set | not guessed |
| adapter | `http` | `http` | right |

The URL, the auth header, `response_mode`, `user` and `inputs` were given on the command line, so they
are not guesses. Status, route, intent, tools, error and citations were left out, as in the known-good
config. **No setting that `init` turned on was wrong.** `--timeout 300` is not saved in `guessed.yaml`.

## Why it failed

`init` finds passage lists by name, and `retriever_resources` is not one of its names (`_LIST_NAMES` in
`src/askback/init/infer.py`). So the text of the three passages looked like three more possible replies.
Given four candidates, `init` chose none, as designed. It only looks for `<think>` tags once it knows
the reply field, so it missed those too.

**Checked on two saved replies** from `../probe/run1-wire.jsonl`, without sending anything. As shipped,
the result was the same four candidates. With `retriever_resources` added in memory only, it chose
`answer`, proposed the passage list, and proposed the `<think>` tags. It also proposed `<context>` tags,
which the known-good config does not have. No code was changed, and the fix has not been run live.

## Conversation ids

Dify issued a different `conversation_id` in each of two fresh conversations, and returned the first one
when it was sent back. The known-good config does not use this (F44). It shows that the id is accepted,
not that Dify remembers anything.

## What this does not show

- Nothing about the quality of Dify's answers: no reply was graded.
- Nothing about streaming, or about how `scan` behaves once the reply field is known.
- One run of each command. `init` asks general questions, so the app's documents may match them poorly.
