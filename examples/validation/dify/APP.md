# The Dify app, built by hand

Not built yet. Screen labels were not checked against the running app; where one differs, write
down what it says. Record every default you leave in RECORD.md section 1.

1. **Knowledge > Create Knowledge > Import from file.** Upload the three files in
   `fixtures/corpus/`, names unchanged: `expected_docs` matches on the file name.
2. **Chunk settings:** General. Leave delimiter, length, overlap and pre-processing at default.
3. **Index:** High Quality, embedding `mxbai-embed-large:latest`. **Retrieval:** Vector Search,
   Rerank off, Top K and Score Threshold at default. Name it `askback-validation`. Wait until all
   three documents show Available.
4. **Studio > Create from Blank > Chatbot.** The basic one, not Chatflow or Agent. Name it
   `askback-dify`.
5. **Model:** `qwen3.5:4b`, all parameters at default.
6. **Prompt:** empty. **Context:** add `askback-validation`; rerank off, the rest at default.
7. **Features:** turn on **Citations and Attributions** only. Opener, follow-ups, moderation and
   annotation reply stay off.
8. **Publish**, then **API Access > API Key > create.** Keep it in `DIFY_API_KEY`, never in a file.
9. **Export DSL.** Dify 1.20.0 exports a `.ifpkg`, a zip in format `dify.app` v2. The committed files
   are its two members: `app.yaml` as `fixtures/askback-dify.yml` and `manifest.yaml` as
   `fixtures/askback-dify.manifest.yaml`. Read both for secrets first. The `.ifpkg` is not committed.

**Step 7 is load-bearing.** With that feature off, Dify still sends `retriever_resources: []`
(`core/app/entities/task_entities.py:28`, `core/app/task_pipeline/message_cycle_manager.py:190`).
That reads as "nothing found" when it means "not reported". The one-case check before the run must
show a list that is not empty.
