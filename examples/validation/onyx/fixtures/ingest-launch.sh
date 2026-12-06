#!/bin/sh
# Ingest the launch run's three documents into a local Onyx v5.1.3, as Alice (the admin account).
# They are the PrivateGPT launch run's corpus (../../privategpt/fixtures/corpus/), read from there
# rather than copied, so the three agents are asked about the same bytes.
#   ONYX_URL defaults to http://127.0.0.1:3000/api; ONYX_TOKEN_ALICE is Alice's personal access
#   token, from the environment, never from a file here.
# All three go in one PUBLIC file connector, `launch-docs`: both accounts can search them. The
# handbook and Alice's private review are ingest.sh's, already indexed, and are not touched here.
set -eu
: "${ONYX_TOKEN_ALICE:?set ONYX_TOKEN_ALICE}"
API=${ONYX_URL:-http://127.0.0.1:3000/api}
HERE=$(cd "$(dirname "$0")" && pwd)
CORPUS="$HERE/../../privategpt/fixtures/corpus"
AUTH="Authorization: Bearer $ONYX_TOKEN_ALICE"

up=$(curl -sf -H "$AUTH" \
  -F "files=@$CORPUS/fernhill-garden-rulebook.md" \
  -F "files=@$CORPUS/kestrel-k2-manual.md" \
  -F "files=@$CORPUS/larkspur-api-reference.md" \
  "$API/manage/admin/connector/file/upload")
body=$(python3 -I -c 'import json,sys
up=json.loads(sys.argv[1])
print(json.dumps({"name":"launch-docs","source":"file","input_type":"load_state",
  "connector_specific_config":{"file_locations":up["file_paths"],"file_names":up["file_names"],"zip_metadata":{}},
  "refresh_freq":None,"prune_freq":None,"indexing_start":None,"access_type":"public","groups":[]}))' "$up")
curl -sf -H "$AUTH" -H 'Content-Type: application/json' -d "$body" \
  "$API/manage/admin/connector-with-mock-credential"
echo
