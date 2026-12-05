# PrivateGPT launch run: setup and pre-flight

2026-12-05. PrivateGPT `v1.0.1` on `http://127.0.0.1:8080`, model `qwen3.5:4b` served by Ollama
`0.40.17` at `host.docker.internal:11434`. No case message was sent.

## What changed since run 1 (`RECORD.md` section 1)

Run 1 had its own Ollama, `pgpt-ollama`, on the network `pgpt-val`. This run uses `onyx-ollama`, an
Ollama container from the same image digest, already running and published on `127.0.0.1:11434`.
`pgpt-ollama` was stopped (it had already exited) and `private-gpt` was recreated to reach Ollama
through the host. The data volume `pgpt-data` is the one run 1 ingested into, kept as it was: nothing
was re-ingested.

## Pins, checked before the container was recreated

| What | Digest | Read from |
|---|---|---|
| `onyx-ollama` image | `ollama/ollama@sha256:ccc42bcd3d5fcf7ab0d532b300382154e1a4da56fc666bdb313b78ebdd912754` | `docker inspect` |
| `qwen3.5:4b` | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` | `127.0.0.1:11434/api/tags` |
| `mxbai-embed-large:latest` | `468836162de7f81e041c43663fedbbba921dcea9b9fefea135685a39b2d83dd8` | `127.0.0.1:11434/api/tags` |
| `private-gpt` image | `zylonai/private-gpt@sha256:d4ae47c82f87be03beb400d351d60e40890e3bcce131083d0f26b7604c3cacf7` | the command below |

All three model and image digests are the ones `RECORD.md` section 1 records for run 1.
`onyx-ollama` runs with `OLLAMA_CONTEXT_LENGTH=16384`, as `pgpt-ollama` did.

## Commands

```bash
docker stop pgpt-ollama
docker rm private-gpt
docker run -d --name private-gpt -p 127.0.0.1:8080:8080 \
  -e OPENAI_API_BASE=http://host.docker.internal:11434/v1 \
  -e OPENAI_EMBEDDING_API_BASE=http://host.docker.internal:11434/v1 \
  -v pgpt-data:/home/worker/app/local_data \
  zylonai/private-gpt@sha256:d4ae47c82f87be03beb400d351d60e40890e3bcce131083d0f26b7604c3cacf7
```

`/health` answered `{"status":"ok"}`. The container is on Docker's default network, not `pgpt-val`.
Its start-up log reads `Migrations up completed: applied=2` and auto-selected `qwen3.5:4b` and
`mxbai-embed-large:latest` as the defaults.

## Pre-flight (`probe/launch-preflight-wire.jsonl`)

`POST /v1/messages` through `../dify/probe/record_proxy.py` (upstream `http://127.0.0.1:8080`,
port 8081), one user message, no `stream`. One draw each.

| Request | Body beyond the message | `input_tokens` | `output_tokens` | seconds | Blocks | Sources |
|---|---|---|---|---|---|---|
| "Reply with the single word ready." | `model` only | 50 | 2 | 4.7 | `text` | none |
| the E07 question of `probe/capture.py` | `request_template` of `config.yaml` | 2896 | 121 | 17.8 | `tool_use`, `tool_result`, `text` | 6, all `kestrel-k2-manual` |

Seconds are the proxy's, from request to reply.

- The first reply's text is `Ready`. The second names E07's meaning and "Chapter 5: Troubleshooting
  on page 20", with one inline `<citation ... artifact_id='kestrel-k2-manual' ...></citation>` tag
  and one structured citation to `kestrel-k2-manual`.
- No reply text holds `<think>`, and no block is of a thinking type.
- Ollama's `/api/ps`, after the two requests: `qwen3.5:4b` loaded with `context_length` 16384,
  `size_vram` 0.
- The collection `askback-validation` is still searchable on `pgpt-data`: the search returned
  passages without a new ingest.
