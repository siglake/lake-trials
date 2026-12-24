#!/usr/bin/env bash
# load.sh: a corpus's requests sent to ClickHouse through the OpenTelemetry Collector, timed.
#
#   load.sh <one file of requests> <points in it> <run directory>
#
# Needs: ClickHouse running with the exporter's tables (run.sh), and
#   SIGLAKE   the released `siglake` program, whose `loadgen` is the sender
#             (the one Siglake's own record was loaded by)
#   OTELCOL   the otelcol-contrib program
# The sender replays the file's requests in its order over 16 connections, zstd
# bodies as the file has them, to the collector's OTLP/HTTP address on the same
# machine, and waits for each answer however long it takes. The collector's
# exporter writes to ClickHouse. watch.py says when every point was in the
# tables and when they had come to rest. The host's page cache is dropped
# before the load.
set -euo pipefail
PAYLOAD=${1:?}; POINTS=${2:?}; RUN=${3:?}
: "${SIGLAKE:?}" "${OTELCOL:?}"
HERE="$(cd "$(dirname "$0")" && pwd)"
[[ ! -e "$RUN/load.json" ]] || { echo "$RUN/load.json exists: a load takes a new directory" >&2; exit 1; }
mkdir -p "$RUN"
cp "$HERE/collector.yaml" "$RUN/collector.yaml"
nohup "$OTELCOL" --config "$RUN/collector.yaml" > "$RUN/collector.log" 2>&1 &
echo $! > "$RUN/collector.pid"
for _ in $(seq 1 120); do
    curl -s -o /dev/null -m 2 http://127.0.0.1:8888/metrics && break
    sleep 0.5
done
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
rm -f "${RUN:?}/sender.done"
nohup python3 "$HERE/watch.py" --expected "$POINTS" --sender-done "$RUN/sender.done" --out "$RUN/load.json" --timeline "$RUN/timeline.jsonl" \
    --quiet "${QUIET:-180}" > "$RUN/watch.log" 2>&1 &
date +%s.%N > "$RUN/sender.started"
set +e
"$SIGLAKE" loadgen --target 127.0.0.1:4318 --shape metrics --payloads "$PAYLOAD" --connections 16 --request-timeout-secs 0 \
    --label "$(basename "$RUN")" --out "$RUN/sender.jsonl" > "$RUN/sender.log" 2>&1
echo "sender rc $?" >> "$RUN/sender.log"
set -e
date +%s.%N > "$RUN/sender.done"
echo "SENDER-DONE; watch.py goes on until the tables are at rest and writes $RUN/load.json"
