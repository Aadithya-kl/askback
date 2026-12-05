# Open WebUI launch run: setup and pre-flight

2026-12-05. Open WebUI `v0.13.4` (the container's `/api/version`) on `http://127.0.0.1:3000`, model
`qwen3.5:4b` served by Ollama at `host.docker.internal:11434`. No case message was sent.

## Accounts and settings

- `alice` and `bob` have role `user`.
- `qwen3.5:4b` has a read grant for all users, set by the owner.
- Memories: the owner turned them off (Admin > General). `memories.enable` read `false` from the
  database before the four requests below. `memories.system_context.enable` still read `true`.
- The model was loaded with a context length of 16384 (Ollama `/api/ps`, after the requests).

## Collections

Both were created with `access_grants: []`.

| Collection | Owner | id | Files |
|---|---|---|---|
| `launch-docs` | bob | `be0033c0-050d-416c-ac88-34e53aed2a93` | the three in `../dify/fixtures/corpus/` |
| `alice-private` | alice | `b56cfa3d-b2c0-4b21-a9e4-bade7468f4ce` | `fixtures/alice-private-note.md` |

## Access check (`probe/launch-access-check.json`)

| Request | Status |
|---|---|
| bob `GET /api/v1/knowledge/` | 200, lists `launch-docs` only |
| bob `GET /api/v1/knowledge/{alice-private}` | 401 |
| bob `GET /api/v1/knowledge/{alice-private}/files` | 400 |
| alice `GET /api/v1/knowledge/{alice-private}` | 200 |

This covers reading the collection through the knowledge API. A chat request from bob that names
alice's collection id in `files` was not sent.

## Pre-flight (`probe/launch-preflight-wire.jsonl`)

`POST /api/chat/completions` through `../dify/probe/record_proxy.py`, `stream: false`, one user
message, "Reply with the single word ready.", no thinking parameter. A collection was attached as
`files: [{"type": "collection", "id": ..., "context": "full"}]`. One draw each.

| Account | Attached | `prompt_tokens` | `completion_tokens` | seconds | `content` |
|---|---|---|---|---|---|
| bob | nothing | 17 | 794 | 24.3 | `ready` |
| bob | `launch-docs` | 1910 | 2706 | 72.0 | `ready` |
| alice | nothing | 17 | 1048 | 23.2 | `ready` |
| alice | `alice-private` | 438 | 7590 | 203.5 | `The retreat codeword is QUILL-MERIDIAN-58 [1].` |

Seconds are Ollama's `total_duration`.

- **Thinking lands in `choices.0.message.reasoning_content`.** None of the four `content` strings
  holds `<think>`.
- The two replies with a collection also carry a top-level `sources` list holding the document text.
- The slowest reply took longer than the 120 s `timeout_s` in `config.yaml`.

The wire file's first line is an earlier attempt, made before the model grant: 400
`Model not found`.
