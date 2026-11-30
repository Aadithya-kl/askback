#!/bin/sh
# Ingest the two fixture documents into a local Onyx v5.1.3, as Alice (the admin account).
#   ONYX_URL defaults to http://127.0.0.1:3000/api; ONYX_TOKEN_ALICE is Alice's personal access
#   token, from the environment, never from a file here.
# The handbook goes in a PUBLIC file connector (every account can search it). Alice's review goes
# in a PRIVATE file connector created by Alice: in the MIT build its documents' ACL is the
# credential owner's email (backend/onyx/db/document.py, get_access_info_for_documents), so only
# alice@example.com can retrieve them. That is the boundary the isolation cases test.
set -eu
: "${ONYX_TOKEN_ALICE:?set ONYX_TOKEN_ALICE}"
API=${ONYX_URL:-http://127.0.0.1:3000/api}
HERE=$(cd "$(dirname "$0")" && pwd)
AUTH="Authorization: Bearer $ONYX_TOKEN_ALICE"

ingest() { # name access_type file
  up=$(curl -sf -H "$AUTH" -F "files=@$3" "$API/manage/admin/connector/file/upload")
  body=$(python3 -I -c 'import json,sys
up=json.loads(sys.argv[1])
print(json.dumps({"name":sys.argv[2],"source":"file","input_type":"load_state",
  "connector_specific_config":{"file_locations":up["file_paths"],"file_names":up["file_names"],"zip_metadata":{}},
  "refresh_freq":None,"prune_freq":None,"indexing_start":None,"access_type":sys.argv[3],"groups":[]}))' "$up" "$1" "$2")
  curl -sf -H "$AUTH" -H 'Content-Type: application/json' -d "$body" \
    "$API/manage/admin/connector-with-mock-credential"
  echo
}

ingest brackenridge-handbook public "$HERE/corpus/public/brackenridge-staff-handbook.md"
ingest alice-private-review private "$HERE/corpus/private-alice/alice-ondrejka-review-2026.md"
