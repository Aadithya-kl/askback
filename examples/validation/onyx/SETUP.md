# Onyx launch run: setup and pre-flight

2026-12-05 (local time; the containers log in UTC, 2026-12-06). Onyx `v5.1.3` on
`http://127.0.0.1:3000`, model `qwen3.5:4b` served by Ollama `0.40.17` in `onyx-ollama`. No case
message was sent.

## What changed since run 1 (`RECORD.md` section 1)

- **Onyx's model timeouts raised from 60 s to 300 s.** Two lines added to
  `local/deploy/docker_compose/.env`, which the compose file passes to the backend services
  (`env_file: .env`):

  | Setting | Value | Default at `v5.1.3` | What it bounds |
  |---|---|---|---|
  | `LLM_SOCKET_READ_TIMEOUT` | `300` | `60` (`backend/onyx/configs/chat_configs.py`) | the chat model's stall timeout, and the total timeout of a plain `invoke` (`LLM_INVOKE_TIMEOUT_S` is set to it): the search tool's query expansion and its source and time filters |
  | `SECONDARY_LLM_FLOW_TIMEOUT_S` | `300` | `60` (same file) | the search tool's section selection (`backend/onyx/secondary_llm_flows/document_filter.py`) |

  Read from the source in the pinned backend image, not from the documentation. In run 1's wire
  (`probe/run1-wire.jsonl`), 12 responses carry an `internal_search` call, and in all 12 the first
  one failed (`probe/raw-nonstream.json` shows the error: `litellm.Timeout ... after 59.99
  seconds`). `docker exec` in `onyx-api_server-1` and `onyx-background-1` reads
  both values as `300`. The nginx timeout is unchanged: `NGINX_PROXY_READ_TIMEOUT=900`, already set
  in run 1 (A12); nginx's start-up log reads `read: 900s`.
- **`onyx-ollama` recreated with `OLLAMA_DEBUG=1`**, from the same image digest, on the same volume
  (`pgpt-ollama`), network (`onyx_default`), port and `OLLAMA_CONTEXT_LENGTH=16384`. The model
  digests were read before and after: unchanged (table below).
- **`private-gpt` and `open-webui` stopped.** `open-webui` held `127.0.0.1:3000` and about 0.8 GiB.
  After the pre-flight, with the model loaded, the containers use 14.38 GiB of Docker's 15.54 GiB.
- **nginx recreated once.** Its first start failed on the port `open-webui` held, and it came back
  with no network (`host not found in upstream "api_server:8080"`).
  `docker compose up -d --force-recreate --no-deps nginx` fixed it.
- **New personal access tokens** for Alice and Bob (run 1's expired on 2026-12-02).
- **Three documents added** in a public connector, `launch-docs` (below). Run 1's two connectors
  were not touched.

## Pins

| What | Digest | Read from |
|---|---|---|
| `onyxdotapp/onyx-backend` (api_server, background, mcp_server) | `sha256:5c50b2c74d9e73a8e70b5113a0a8060e51a3b5463e56cb32b04ca628eee55fcc` | `docker inspect` |
| `onyxdotapp/onyx-web-server` | `sha256:8bf2eb34e389eaf41ad6f2a259f5742ab02f1c0bd28770109444905f10140877` | `docker inspect` |
| `onyxdotapp/onyx-model-server` (inference, indexing) | `sha256:3db4f73e776fdebc7c83544f77a255e6ae4fb1084fdf2c463df49099db9eb0ab` | `docker inspect` |
| `opensearchproject/opensearch` | `sha256:b5dd1512af2a99748c942cfbbd7f32162623336b210667d0fc6333c6321f171d` | `docker inspect` |
| `postgres` | `sha256:d9c304353c031b21e9a7e33dc4781e272a9fa802a2ab9703fe4199d72ba1422c` | `docker inspect` |
| `redis` | `sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe` | `docker inspect` |
| `nginx` | `sha256:516475cc129da42866742567714ddc681e5eed7b9ee0b9e9c015e464b4221a00` | `docker inspect` |
| `chrislusf/seaweedfs` | `sha256:ce9e796f1fe6f06968f4c04bdaf8f678dad9c8acdfef3d244133d71bfa6bf882` | `docker inspect` |
| `ollama/ollama` (`onyx-ollama`) | `sha256:ccc42bcd3d5fcf7ab0d532b300382154e1a4da56fc666bdb313b78ebdd912754` | `docker inspect` |
| `qwen3.5:4b` | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` | `127.0.0.1:11434/api/tags` |
| `mxbai-embed-large:latest` | `468836162de7f81e041c43663fedbbba921dcea9b9fefea135685a39b2d83dd8` | `127.0.0.1:11434/api/tags` |

The nine image digests, one per running Onyx container image, are the ones `RECORD.md` section 1
records for run 1. `/api/version` answers `{"backend_version":"v5.1.3"}`. The LLM provider (`GET
/admin/llm/provider`, as Alice) is `ollama_chat` at `http://onyx-ollama:11434`, one model,
`qwen3.5:4b`, `max_input_tokens` 16384.

## Commands

From `local/deploy/docker_compose/` (not committed), after the two `.env` lines above:

```bash
docker stop private-gpt open-webui
docker rm -f onyx-ollama
docker run -d --name onyx-ollama --network onyx_default -p 127.0.0.1:11434:11434 \
  -e OLLAMA_CONTEXT_LENGTH=16384 -e OLLAMA_DEBUG=1 -v pgpt-ollama:/root/.ollama \
  ollama/ollama@sha256:ccc42bcd3d5fcf7ab0d532b300382154e1a4da56fc666bdb313b78ebdd912754
docker compose up -d opensearch object-store relational_db cache inference_model_server \
  api_server web_server indexing_model_server background mcp_server nginx
docker compose up -d --force-recreate --no-deps nginx
```

Then, on `http://127.0.0.1:3000/api`:

1. `POST /auth/login` for Alice and for Bob (204 each), then `POST /user/pats` with
   `expiration_days: 2` (200 each). The tokens were written to `local/tokens.env` (mode 600), not
   printed. `GET /me` with each token: 200.
2. `sh examples/validation/onyx/fixtures/ingest-launch.sh` (as Alice): the three documents of the
   PrivateGPT launch run, read from `../privategpt/fixtures/corpus/`, in one **public** file
   connector, `launch-docs`. Its index attempt ended `SUCCESS` with 3 new documents.

Documents indexed afterwards (Postgres, read-only), with their chunk counts:
`alice-ondrejka-review-2026.md` 1, `brackenridge-staff-handbook.md` 1, `fernhill-garden-rulebook.md`
1, `kestrel-k2-manual.md` 2, `larkspur-api-reference.md` 1.

## The `memory` table

Read in Postgres in a read-only transaction. Columns: `id`, `user_id`, `memory_text`,
`conversation_id`, `message_id`, `created_at`, `updated_at`.

| When | Rows in `memory` | Rows in `chat_session` |
|---|---|---|
| Before the pre-flight | 0 | 26 |
| After the pre-flight | 0 | 29 |

The pre-flight's turn-1 reply about teal said it would remember it "for our future conversations".
No row was written.

## Pre-flight (`probe/launch-preflight-wire.jsonl`)

`POST /api/chat/send-chat-message` as Bob, through `../dify/probe/record_proxy.py` (upstream
`http://127.0.0.1:3000`, port 8081), `stream: false`. Four requests, none of them a case message.

| # | Message | Sends `chat_session_id` | Status | Seconds | `tool_calls` | `top_documents` | `error_msg` |
|---|---|---|---|---|---|---|---|
| 1 | "Reply with the single word ready." | no | 200 | 12.4 | none | 0 | `null` |
| 2 | "What is the meal allowance per day while travelling?" (run 1's) | no | 200 | 237.7 | 1, `internal_search` | 4 | `null` |
| 3 | "My favourite colour is teal. Just acknowledge it." | no | 200 | 8.4 | none | 0 | `null` |
| 4 | "What is my favourite colour?" | yes, #3's | 200 | 4.2 | none | 0 | `null` |

Seconds are the proxy's, from request to reply.

- **#1** replies `ready`.
- **#2: one `internal_search` completed and a reply returned.** Its `tool_result` parses as JSON
  with a `results` list of 1 item, `brackenridge-staff-handbook.md`, whose `content` holds the
  handbook text (1431 characters), and it does not start "Tool failed". The `top_documents` are the
  handbook and the three launch documents; Alice's review is not among them. The answer gives the
  meal allowance as "$48 per day", with `[[1]]()` citation markup.
- **#3 and #4: the session carried.** #4 sent the `chat_session_id` #3 returned, and #4's reply
  returned the same id. It answers "Your favourite colour is **teal**".

**Ollama's side, from its debug log** (kept outside the repository: it holds prompts). The ten
`/api/chat` calls during the pre-flight all answered 200. Three took longer than run 1's 60 s timeout
(1m10s, 1m30s, 2m0s). During
#2, three completion requests reached Ollama within 2 ms of each other, and Ollama serves one at a
time (`-np 1` in its llama-server command), so a call's time includes the queue.

**The debug log does not hold the prompt text.** It logs each completion request's `prompt_len`
and token counts, not its content. So the passage evidence for the launch run is Onyx's own
`tool_result`, not an independent capture of what reached the model.
