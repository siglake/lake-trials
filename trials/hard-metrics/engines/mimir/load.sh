#!/usr/bin/env bash
# load.sh: a corpus's requests sent to Mimir's own OTLP endpoint, timed, and then on until Mimir is at rest.
#
#   load.sh <one file of requests> <the corpus's manifest> <run directory>
#
# Needs Mimir running (run.sh). send.py replays the file's requests in its
# order over 16 connections, zstd bodies as the file has them, to
# /otlp/v1/metrics on the same machine, and waits for each answer however long
# it takes. usage.py and watch.py write what Mimir used and said of itself; they
# go on until they are killed. The host's page cache is dropped before the load.
#
# The moments a load is said by, each a file in the run directory that holds
# the machine's clock:
#   sender.started, sender.done   the first request sent, the last answer read. An answer of 200 is the
#                                 acknowledgement: the request's samples are then in the ingester's log on the
#                                 machine's disk (its WAL) and in its memory, and nowhere else.
#   flush.asked, flush.returned   Mimir's own POST /ingester/flush?wait=true: what the ingester still holds in
#                                 memory is cut into blocks and shipped now, where left alone it would wait
#                                 until it had been idle an hour (-blocks-storage.tsdb.head-compaction-idle-timeout).
#   shipped                       the ingester says no block of its own is left to upload: every sample is in a
#                                 block in the bucket.
#   last-minute-answered,         a query of the corpus's last minute has an answer, and then count.py has counted
#   answerable                    every one of the corpus's points from the blocks: a new block is asked for only
#                                 once the compactor has written it into the bucket's index and the store-gateway
#                                 has read that (15 minutes each, as they come).
#   rest.json (rest.py)           the compactor has gone a whole run without compacting anything. (REST_WAIT is for a
#                                 rehearsal that has cut the compactor's waits with MM_FLAGS, and for nothing else.)
set -uo pipefail
PAYLOAD=${1:?}; MANIFEST=${2:?}; RUN=${3:?}
HERE="$(cd "$(dirname "$0")" && pwd)"
URL=${MM_URL:-http://127.0.0.1:9009}
[[ ! -e "$RUN/sender.json" ]] || { echo "$RUN/sender.json exists: a load takes a new directory" >&2; exit 1; }
mkdir -p "$RUN"
curl -s "$URL/config?mode=diff" > "$RUN/config-diff.yaml"
nohup python3 "$HERE/../usage.py" --name mimir --out "$RUN/usage.jsonl" > /dev/null 2>&1 &
nohup python3 "$HERE/watch.py" --url "$URL" --out "$RUN/timeline.jsonl" > /dev/null 2>&1 &
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
date +%s.%N > "$RUN/sender.started"
python3 "$HERE/send.py" --file "$PAYLOAD" --url "$URL/otlp/v1/metrics" --out "$RUN/sender.json" --log "$RUN/not-200.jsonl" --progress "$RUN/progress.jsonl"
echo "sender rc $?"
date +%s.%N > "$RUN/sender.done"
curl -s "$URL/metrics" > "$RUN/metrics-after-send.txt"
date +%s.%N > "$RUN/flush.asked"
curl -s -X POST "$URL/ingester/flush?wait=true" -o /dev/null -w 'flush %{http_code}\n'
date +%s.%N > "$RUN/flush.returned"
until [[ "$(curl -s "$URL/metrics" | awk '/^cortex_ingester_oldest_unshipped_block_timestamp_seconds/ {print $2 + 0}')" == 0 ]]; do sleep 2; done
date +%s.%N > "$RUN/shipped"
echo "$(date -u +%FT%TZ) shipped"
curl -s "$URL/metrics" > "$RUN/metrics-after-ship.txt"
END=$(python3 -c "import json, sys; m = json.load(open(sys.argv[1])); print(m['span_start'] + m['span_seconds'])" "$MANIFEST")
until curl -s --data-urlencode 'query=count(k8s_node_uptime)' --data-urlencode "time=$((END - 1))" "$URL/prometheus/api/v1/query" | grep -q '"value"'; do sleep 5; done
date +%s.%N > "$RUN/last-minute-answered"
n=0
until python3 "$HERE/count.py" "$MANIFEST" --url "$URL" --out "$RUN/count-when-answerable.json" > "$RUN/count-when-answerable.txt" 2>&1; do
    n=$((n + 1)); sleep 30
done
date +%s.%N > "$RUN/answerable"
echo "$(date -u +%FT%TZ) answerable, after $n counts that were short"
python3 "$HERE/rest.py" "$RUN/timeline.jsonl" "$(cat "$RUN/shipped")" "${REST_WAIT:-1560}" > "$RUN/rest.json"
cat "$RUN/rest.json"
curl -s "$URL/metrics" > "$RUN/metrics-at-rest.txt"
echo "$(date -u +%FT%TZ) LOAD-DONE"
