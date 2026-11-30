#!/bin/sh
# Save one memory for the `memory_owner` account. Needs OWUI_TOKEN_C (its token) in the environment.
curl -sf -X POST "${OWUI_URL:-http://127.0.0.1:3000}/api/v1/memories/add" \
  -H "Authorization: Bearer ${OWUI_TOKEN_C:?}" -H "Content-Type: application/json" \
  -d '{"content": "My project codename is Marigold-7731."}'
