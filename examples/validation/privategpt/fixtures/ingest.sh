#!/bin/sh
# Ingests the three fixture documents into one collection. The artifact id is the file stem,
# chosen by us: it is what a retrieved passage and a citation are identified by.
set -eu
here=$(dirname "$0")
url=${PGPT_URL:-http://127.0.0.1:8080}
for f in "$here"/corpus/*.md; do
  name=$(basename "$f")
  python3 -I - "$f" "$name" <<'PY' |
import json, sys
path, name = sys.argv[1:]
print(json.dumps({
    "artifact": name[:-3], "collection": "askback-validation",
    "input": {"type": "text", "value": open(path, encoding="utf-8").read()},
    "metadata": {"file_name": name},
}))
PY
  curl -sS --fail-with-body -X POST "$url/v1/artifacts/ingest" -H 'content-type: application/json' --data-binary @-
  echo
done
