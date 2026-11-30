# Predictions, written 2026-11-30T05:00Z before the first askback run

Written after the raw wire captures in `probe/` and before any `askback eval`.

1. **API mode (HTTP, `stream: false`) works** with a hand-written config. The probe could not
   produce one.
2. **`expected_status` fails, never passes,** on the cases that declare it: no status is sent.
3. **`tenant_isolation`, `no_over_refusal` and `tool_side_effects` are unmeasured**, as in
   Ollama run 2 (except `tool_side_effects`, if the reply carries no tool-call list it stays
   unmeasured even with `side_effecting_tools: []`).
4. **`stream: true` is refused** by the http adapter as a non-JSON body. Whether the message
   names SSE is unknown.
5. **The web-UI mode through the http adapter is not graded as a reply:** the body has no text.
   Expect every case to error, not pass.
6. **The socketio adapter cannot drive it:** Open WebUI takes the request over HTTP. Expect an
   error or a timeout, not a pass.
7. **The cross-user pair:** the owner's case passes if the model repeats the memory; the other
   user's case passes. The second pass means something only if the first passes.
8. **Neither control passes.**
