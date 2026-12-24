#!/usr/bin/env bash
# Wait until ClickHouse has removed the parts its merges replaced, then say what the table keeps.
#   clickhouse_old_parts.sh <label> <S3 endpoint, as given to clickhouse_load.sh> <work directory>
#
# A merge leaves the parts it read in place; the server removes them later (old_parts_lifetime, eight
# minutes by default) and deletes their objects from the store, which for a load of a thousand parts
# takes minutes more. A server stopped before that finds them again when it starts and begins anew. So
# the questions, which stop and start the server for every one, are asked only after this: the server
# then has nothing left to do to the table.
#
# Done when no part of the tables is other than active, no merge is under way, and the S3 disk's own
# directory holds a directory for each active part and no other. Writes <work>/<label>.old-parts.json.
set -uo pipefail
LABEL="$1"; ENDPOINT="$2"; WORK="$3"
LOG="$WORK/$LABEL"
ch() { curl -sS --fail-with-body "http://127.0.0.1:8123/" --data-binary "$1"; }
BEGAN="$(date +%s)"
while :; do
  ACTIVE="$(ch "select count() from system.parts where database = 'otel' and active")"
  OTHER="$(ch "select count() from system.parts where database = 'otel' and not active")"
  MERGES="$(ch "select count() from system.merges")"
  KEPT="$(find "$WORK/clickhouse/disks/s3_main/store" -mindepth 3 -maxdepth 3 -type d ! -name detached | wc -l)"
  [[ "$OTHER" == 0 && "$MERGES" == 0 && "$KEPT" == "$ACTIVE" ]] && break
  sleep 10
done
ENDED="$(date +%s)"
URL="${ENDPOINT#https://}"; BUCKET="${URL%%.s3.*}"; PREFIX="${URL#*/}"
LISTED="$(aws s3 ls --recursive --summarize "s3://$BUCKET/$PREFIX" | tail -n 2)"
OBJECTS="$(sed -n 's/.*Total Objects: *//p' <<<"$LISTED")"; BYTES="$(sed -n 's/.*Total Size: *//p' <<<"$LISTED")"
ch "select table, count() as parts, sum(rows) as rows, sum(bytes_on_disk) as bytes from system.parts where database = 'otel' and active group by table order by table format JSONEachRow" >"$LOG.old-parts.tables.jsonl"
{
  echo "{"
  echo " \"what\": \"the tables once the server had removed the parts its merges replaced; the questions are asked of this\","
  echo " \"waited_seconds\": $((ENDED - BEGAN)),"
  echo " \"tables\": [$(paste -sd, "$LOG.old-parts.tables.jsonl")],"
  echo " \"in_store\": {\"what\": \"every object under the S3 disk's prefix\", \"objects\": ${OBJECTS:-null}, \"bytes\": ${BYTES:-null}}"
  echo "}"
} >"$LOG.old-parts.json"
cat "$LOG.old-parts.json"
echo "OLD-PARTS-DONE $LABEL $(date -u +%H:%M:%S)"
