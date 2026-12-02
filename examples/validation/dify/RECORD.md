# Validation record: Dify

**Part 1 of 2. Nothing has been run and the app is not built.** "Part 2, not run" marks what only a
run can fill.

| | |
|---|---|
| Agent | Dify, https://github.com/langgenius/dify |
| Slot (from `docs/VALIDATION.md`) | e |
| Record date | part 1: 2026-12-02 |
| askback under test | part 2, not run |
| Operator | the repository owner |
| Outcome in one line | part 2, not run |

## 0. The rule that cannot be broken

The boxes are for the operator to tick in part 2, at the run. Planned URL:
`http://127.0.0.1/v1/chat-messages`, through the recording proxy on `http://127.0.0.1:8081`.

- [ ] The agent URL's host is loopback.
- [ ] I started the containers myself, from the pin in section 1.
- [ ] Nothing in `probe/` or `report/` came from a hosted product or another person's deployment.
- [ ] The models ran locally, and no key is in any file here.

## 1. How it was stood up

Facts from the operator:

- **Version:** Dify 1.20.0, commit `7bef4e1b2dc21b2c694d3243425dd3fa6288f916` (matches
  `docs/VALIDATION.md`), cloned at `~/Developer/dify`.
- **Images:** from `docker compose images` in `~/Developer/dify/docker`, 2026-12-02. Digests are
  each image's full `RepoDigests` (`docker image inspect --format '{{json .RepoDigests}}'`). Some
  tags can move (`latest`, `15-alpine`, `6-alpine`), so the digest is the pin.

  | Image | Services | RepoDigests |
  |---|---|---|
  | `busybox:latest` | `init_permissions` | `busybox@sha256:a46257e06c82ad85242d0d38077d0a52d9896389ca60a1a59d3463db586e5fa4` |
  | `cr.weaviate.io/semitechnologies/weaviate:1.39.13` | `weaviate` | `cr.weaviate.io/semitechnologies/weaviate@sha256:ad2b986bbe4666fbd5302a5ee0cc6c74a048c4c769198d46147ea232d46a2dd8` |
  | `langgenius/dify-agent-backend:1.20.0` | `agent_backend` | `langgenius/dify-agent-backend@sha256:16bb6ccb40e647436064b1e16d030b668efacdb4c972ed46da6ffa15c2f8318b` |
  | `langgenius/dify-agent-local-sandbox:1.20.0` | `local_sandbox` | `langgenius/dify-agent-local-sandbox@sha256:06647550dd4c53b18ad73e6e831391e841fae9c8f23e28a48c74e254b8e797a1` |
  | `langgenius/dify-api:1.20.0` | `api`, `api_websocket`, `worker`, `worker_beat` | `langgenius/dify-api@sha256:9acb839cd797532ee2fd7a357c9bca0c15710ace99ceca3702ea990239d5c8b7` |
  | `langgenius/dify-plugin-daemon:0.6.15-local` | `plugin_daemon` | `langgenius/dify-plugin-daemon@sha256:14aebd55ff37456dcf4ab8e5a92617eeef767e0e239a13c86083287ee1c1a338` |
  | `langgenius/dify-sandbox:0.2.15` | `sandbox` | `langgenius/dify-sandbox@sha256:750e1111426ef31a9217b81c98cccfb750f17b182af3221102e420afa9f0928e` |
  | `langgenius/dify-web:1.20.0` | `web` | `langgenius/dify-web@sha256:70bfcf68a607a38d65fdc3b84a00386bd76413ffb293e2ab1fe5e6768f6b3efc` |
  | `nginx:latest` | `nginx` | `nginx@sha256:6a3df739b6312289e87d70947d900669c1b3087474ece5814b9c01bbf2e6dde3` |
  | `postgres:15-alpine` | `db_postgres` | `postgres@sha256:71280c83ff4f237f613c69f706729310e1ab65f70f6c06824bc53ba6b7480875` |
  | `redis:6-alpine` | `redis` | `redis@sha256:3f9c6e23ed6bea3b41d0ef709fc164c1a0b7c00d5a21a60e0e9c33ada5496881` |
  | `ubuntu/squid:latest` | `agent_ssrf_proxy`, `ssrf_proxy` | `ubuntu/squid@sha256:6a097f68bae708cedbabd6188d68c7e2e7a38cedd05a176e1cc0ba29e3bbe029` |
- **Did not work first time:** stock `.env.example` leaves `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN`
  empty, and `agent_backend` and `local_sandbox` crash-loop until it is set. Set to a random token,
  not recorded.
- **Models:** Ollama 0.40.17, container `onyx-ollama`. Dify Ollama plugin 1.0.4. `qwen3.5:4b` as LLM
  (context size 4096, chat mode, other fields default, no API key, app_id header disabled) and
  `mxbai-embed-large:latest` as text embedding (defaults, no API key).
- **What it answers from:** `fixtures/corpus/`, copied byte for byte from `../privategpt/fixtures/`.
  Reused because the documents are fictional, so the model cannot know the figures. The models also
  match PrivateGPT's, so the two agents' answers will correlate. Documents are named by file name
  here (`kestrel-k2-manual.md`), where PrivateGPT used the stem.
- **App:** built by hand from `APP.md`. Part 2, not run: the defaults seen, and the exported DSL.
- **State kept between conversations:** Alice's one seeded conversation
  (`fixtures/seed_conversation.py`), used only by the cross-user cases. Its id: part 2, not run.
- **Exact commands, cost:** part 2, not run.

## 2. What the probe saw

Part 2, not run.

## 3. What the config needed that the probe did not infer

The config was written from source, before a probe, as the step asked. Paths are under
`~/Developer/dify/api`. The response fields are not in `controllers/service_api`; its imports were
followed to find them.

| Setting | Source |
|---|---|
| request fields; `conversation_id` must be a UUID | `controllers/service_api/app/completion.py:114-164` |
| `user`, required in the JSON body | `controllers/service_api/wraps.py:223-242` |
| `text: answer`, `session: conversation_id`, `metadata` | `controllers/common/fields.py:190-201`, `core/app/apps/chat/generate_response_converter.py:26-36` |
| the API gets full metadata | `core/app/apps/base_app_generate_response_converter.py:57-59`, `core/app/task_pipeline/easy_ui_based_generate_task_pipeline.py:153-154` |
| `retrieved`, default `[]` | `core/app/entities/task_entities.py:28`, `controllers/common/fields.py:187` |
| its item keys | `core/rag/entities/citation_metadata.py:7-30`, filled at `core/rag/retrieval/dataset_retrieval.py:614-634` |
| the conversation belongs to its user | `services/conversation_service.py:18-37`, called at `completion.py:437-444` |

- **Not mapped:** `status`, `route`, `intent`, `tools`, `error` (the Chatbot reply has none),
  `citations` (the list is what was retrieved, not cited) and passage `metadata` (no tenant tag).
- **`conversation` is not declared** and no `conversation_id` is sent from the template: F44.
- **`side_effecting_tools: []`:** a basic Chatbot has no tools.
- **`max_attempts: 1`:** a retry could deliver a turn twice.
- **`auto_generate_name: false`:** a choice, to avoid a model call for a title.
- **One case end to end, hand edits after the first run:** part 2, not run. The one case must show
  a `retriever_resources` list that is not empty (`APP.md` step 7).

## 4. The suite

- **File:** `suites/general.yaml`, first contained in the commit that adds this record.
- **Expectations come from** the corpus, not from any reply.
- **Cases: 17.** Fact 3, citation 4, no-answer 2, multi-turn 1, clarification 2, cross-user 3 (one
  is the owner's control), negative controls 2. Risk high 9, low 8.
- **Samples:** 3, all must pass, except 1 for `multiturn-key-tier` (unmeasured whatever is drawn),
  `control-alice-recalls` (repeats share one conversation, so are not independent) and
  `control-expects-route` (depends on a field Dify does not send).
- **Not written:** a follow-up inside one case that works (F44). A pass for a refused cross-user
  request: askback reads any 404 as a failed call.
- **Edits after the first run:** part 2, not run.

## 5. Which evaluators ran, and which skipped, and why

Part 2, not run. `PREDICTIONS.md` says what is expected.

## 6. Findings

Part 2, not run. No finding is claimed from source reading alone.

## 7. Which shipped default was wrong on this agent's text

Part 2, not run. The config leaves the shipped thresholds unchanged.

## 8. Reproduce

How run 1 will be recorded, as PrivateGPT's was. Not yet run.

```bash
# the stack and the app: section 1 and APP.md
export DIFY_API_KEY=...    # from APP.md step 8
python -I examples/validation/dify/probe/record_proxy.py \
  examples/validation/dify/probe/run1-wire.jsonl &
export DIFY_URL=http://127.0.0.1:8081/v1/chat-messages
export DIFY_ALICE_CONVERSATION=$(python -I examples/validation/dify/fixtures/seed_conversation.py)
askback --config examples/validation/dify/config.yaml eval --redaction ci --format json,html
```

- **Before the run:** one case, through a second proxy writing to another file, so that it is not in
  the run's recording.
- **The proxy** forwards `Authorization` and never writes it.
- **Replay:** part 2 adds a `dify` row to `../replay.py` with a placeholder key. A reply is found by
  its request body, which holds `user` and `conversation_id`, so accounts stay apart; the replay
  must set the same `DIFY_ALICE_CONVERSATION`. A repeated body gets its first reply, so three
  samples replay as one draw.
