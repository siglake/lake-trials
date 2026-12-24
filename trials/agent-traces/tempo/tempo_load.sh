#!/usr/bin/env bash
# Load a file of requests (convert.py requests) into Grafana Tempo over OTLP/HTTP: one Tempo process
# with its blocks in S3 and the sender beside it on one machine, left up until Tempo is at rest.
# Then what was stored.
#   tempo_load.sh <label> <requests file> <S3 prefix, as s3://BUCKET/PREFIX> <work directory> <parameters.json>
#
# TEMPO_IMAGE, TEMPO_CONFIG, AWS_REGION   as tempo.sh takes them
# SIGLAKE    the sender: `siglake loadgen`, the sender of every record of this test (default: siglake)
# PYTHON     a Python 3 (default: python3);  QUIET (720);  CONNECTIONS (16);  LOAD_ARGS (more of the sender's arguments)
#
# The requests go straight to Tempo's own OTLP receiver, nothing between.
#
# Writes <work>/<label>.load.json. Its times count from the sender's start:
#   acknowledged  Tempo answered the last request: the spans are in its memory or its local
#                 write-ahead log, and no block of them need be in the object store yet
#   in_store      the live-store's last block of the load is in the object store
#   committed     Tempo counts every span, asked as a question is asked: in a block in the object
#                 store and in the list of blocks Tempo reads every five minutes
#   settled       no compaction under way or outstanding and none begun for QUIET seconds, that wait included
set -uo pipefail
LABEL="$1"; PAYLOAD="$2"; STORE="$3"; WORK="$4"; PARAMETERS="$5"
HERE="$(cd "$(dirname "$0")" && pwd)"
S="${SIGLAKE:-siglake}"; PY="${PYTHON:-python3}"; QUIET="${QUIET:-720}"; CONNECTIONS="${CONNECTIONS:-16}"
NAME="tp-tempo-$LABEL"; LOG="$WORK/$LABEL"
[[ ! -e "$LOG.load.json" ]] || { echo "$LOG.load.json exists: a load takes a new label" >&2; exit 1; }
mkdir -p "$WORK"

bash "$HERE/tempo.sh" run "$LABEL" "$STORE" "$WORK" || { echo "Tempo did not come up: docker logs $NAME"; exit 1; }
curl -s http://127.0.0.1:3200/api/status/buildinfo >"$LOG.buildinfo.json"
# The configuration as Tempo read it, every default with it; the bucket's name is left out of the copy.
BUCKET="${STORE#s3://}"; BUCKET="${BUCKET%%/*}"
curl -s http://127.0.0.1:3200/status/config | sed "s|$BUCKET|<bucket>|g" >"$LOG.config-as-read.yaml"
# The span of time the questions are asked of: from the tier's first instant, a day past its last period.
read -r FROM TO < <("$PY" -I -c 'import json, sys; p = json.load(open(sys.argv[1])); print(p["base_ns"] // 10**9, p["base_ns"] // 10**9 + int(p["days"] * 86400) + 86400)' "$PARAMETERS")

sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
"$PY" -I "$HERE/tempo_watch.py" --out "$LOG.watch.jsonl" --sender "$LOG.sender.jsonl" --container "$NAME" --start "$FROM" --end "$TO" --quiet "$QUIET" \
  >"$LOG.watch.log" 2>&1 &
WATCH=$!
BEGAN="$(date +%s.%N)"
"$S" loadgen --target 127.0.0.1:4318 --shape traces --payloads "$PAYLOAD" --connections "$CONNECTIONS" \
  --label "$LABEL" --out "$LOG.sender.jsonl" ${LOAD_ARGS:-} >"$LOG.loadgen.log" 2>&1
RC=$?
echo "SENT $LABEL rc $RC $(date -u +%H:%M:%S)"
wait "$WATCH"
SETTLED="$(date +%s.%N)"
curl -s http://127.0.0.1:3200/metrics >"$LOG.metrics-at-rest.txt"
# The runs, counted as a question is asked: each run is one trace with one root span, its invoke_agent.
curl -s -G http://127.0.0.1:3200/api/metrics/query --data-urlencode 'q={ span.gen_ai.operation.name = "invoke_agent" } | count_over_time()' \
  --data-urlencode "start=$FROM" --data-urlencode "end=$TO" >"$LOG.runs-counted.json"
docker logs "$NAME" >"$LOG.tempo.log" 2>&1
aws s3 ls --recursive "s3://${STORE#s3://}/" >"$LOG.s3-objects.txt"
printf '%s %s\n' "$BEGAN" "$SETTLED" >"$LOG.times"
"$PY" -I "$HERE/tempo_loaded.py" "$LOG" "$BEGAN" "$SETTLED" "$QUIET" "$PARAMETERS"
echo "LOAD-DONE $LABEL rc $RC $(date -u +%H:%M:%S)"
exit "$RC"
