#!/usr/bin/env bash
# Load a file of requests (convert.py requests) into ClickHouse through the OpenTelemetry Collector:
# a ClickHouse server with its tables on S3, a collector with the ClickHouse exporter before it, a
# sender beside them, all on one machine; left up until the table is settled. Then what was stored.
#   clickhouse_load.sh <label> <requests file> <S3 endpoint, as https://BUCKET.s3.REGION.amazonaws.com/PREFIX/> <work directory>
#
# CH_IMAGE   the server's image (default: the release this was run with, by digest)
# OTELCOL    the collector's binary, otelcol-contrib of the release (default: otelcol-contrib on the PATH)
# SIGLAKE    the sender: `siglake loadgen`, the sender of the Siglake record of this test (default: siglake)
# PYTHON     a Python 3 (default: python3);  AWS_REGION (default us-west-2);  QUIET (180);  CONNECTIONS (16)
# COLLECTOR_CONFIG  another collector.yaml than the one beside this script: collector-long-spans.yaml is the record's
#
# The tables are the ones the exporter makes. It is started once with create_schema on, its three
# statements are read back from the server (SHOW CREATE TABLE) and kept in the work directory, and the
# tables are made again by those statements with one setting added, storage_policy = 's3_main': that
# puts them in the object store, where Siglake's table is. Nothing else of them is changed.
#
# Writes <work>/<label>.load.json. Its times count from the sender's start:
#   acknowledged  the collector answered the last request (it has the spans in its memory, no more)
#   committed     the table counts every span
#   settled       no merge or mutation under way and the active parts unchanged for QUIET seconds
set -uo pipefail
LABEL="$1"; PAYLOAD="$2"; ENDPOINT="$3"; WORK="$4"
HERE="$(cd "$(dirname "$0")" && pwd)"
IMAGE="${CH_IMAGE:-clickhouse/clickhouse-server:26.11.24.18@sha256:ed6637bcf984284c9f19dd9ca90e4414934eac7fa7ff0549f324603bcb2d1e19}"
OTELCOL="${OTELCOL:-otelcol-contrib}"; S="${SIGLAKE:-siglake}"; PY="${PYTHON:-python3}"
REGION="${AWS_REGION:-us-west-2}"; QUIET="${QUIET:-180}"; CONNECTIONS="${CONNECTIONS:-16}"
CONFIG="${COLLECTOR_CONFIG:-$HERE/collector.yaml}"
NAME="tc-ch-$LABEL"; LOG="$WORK/$LABEL"
[[ ! -e "$LOG.load.json" ]] || { echo "$LOG.load.json exists: a load takes a new label" >&2; exit 1; }
mkdir -p "$WORK/clickhouse"
ch() { curl -sS --fail-with-body "http://127.0.0.1:8123/" --data-binary "$1"; }

docker run -d --name "$NAME" --network host --user "$(id -u):$(id -g)" -e CLICKHOUSE_SKIP_USER_SETUP=1 \
  --ulimit nofile=262144:262144 -v "$WORK/clickhouse:/var/lib/clickhouse" \
  -v "$HERE/storage_s3.xml:/etc/clickhouse-server/config.d/storage_s3.xml:ro" \
  -e "CH_S3_ENDPOINT=$ENDPOINT" -e "CH_S3_REGION=$REGION" "$IMAGE" >/dev/null || exit 1
for _ in $(seq 120); do curl -s -o /dev/null "http://127.0.0.1:8123/ping" && break; sleep 0.5; done
ch "select version()" || { echo "the server did not come up: docker logs $NAME"; exit 1; }

# The exporter makes its tables; they are read back and made again on the S3 disk.
CREATE_SCHEMA=true "$OTELCOL" --config "$CONFIG" >"$LOG.collector-schema.log" 2>&1 &
FIRST=$!
for _ in $(seq 120); do
  [[ "$(ch "select count() from system.tables where database = 'otel' and name in ('otel_traces', 'otel_traces_trace_id_ts', 'otel_traces_trace_id_ts_mv')" 2>/dev/null)" == 3 ]] && break
  sleep 0.5
done
kill -TERM "$FIRST"; wait "$FIRST" 2>/dev/null
for table in otel_traces otel_traces_trace_id_ts otel_traces_trace_id_ts_mv; do
  ch "show create table otel.$table format TSVRaw" >"$LOG.$table.as-made.sql" || exit 1
done
ch "drop view otel.otel_traces_trace_id_ts_mv sync"; ch "drop table otel.otel_traces sync"; ch "drop table otel.otel_traces_trace_id_ts sync"
for table in otel_traces otel_traces_trace_id_ts; do
  "$PY" -I - "$LOG.$table.as-made.sql" "$LOG.$table.sql" <<'PY' || exit 1
import sys
text = open(sys.argv[1]).read().rstrip()
head, mark, settings = text.rpartition("\nSETTINGS ")
assert mark and "storage_policy" not in settings, "the statement has no SETTINGS line to add to"
open(sys.argv[2], "w").write(head + mark + settings + ", storage_policy = 's3_main'\n")
PY
  ch "$(cat "$LOG.$table.sql")" || exit 1
done
ch "$(cat "$LOG.otel_traces_trace_id_ts_mv.as-made.sql")" || exit 1
ch "select name, storage_policy from system.tables where database = 'otel' order by name format TSV"

CREATE_SCHEMA=false "$OTELCOL" --config "$CONFIG" >"$LOG.collector.log" 2>&1 &
COLLECTOR=$!
until curl -s -o /dev/null "http://127.0.0.1:4318/"; do
  kill -0 "$COLLECTOR" 2>/dev/null || { echo "the collector stopped: see $LOG.collector.log"; exit 1; }
  sleep 0.2
done
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
"$PY" -I "$HERE/clickhouse_watch.py" --out "$LOG.watch.jsonl" --sender "$LOG.sender.jsonl" --collector-pid "$COLLECTOR" --container "$NAME" --quiet "$QUIET" \
  >"$LOG.watch.log" 2>&1 &
WATCH=$!
BEGAN="$(date +%s.%N)"
"$S" loadgen --target 127.0.0.1:4318 --shape traces --payloads "$PAYLOAD" --connections "$CONNECTIONS" \
  --label "$LABEL" --out "$LOG.sender.jsonl" ${LOAD_ARGS:-} >"$LOG.loadgen.log" 2>&1
RC=$?
wait "$WATCH"
SETTLED="$(date +%s.%N)"
kill -TERM "$COLLECTOR"; wait "$COLLECTOR" 2>/dev/null
ch "system flush logs"
ch "select table, count() as parts, sum(rows) as rows, sum(bytes_on_disk) as bytes_on_disk, sum(data_compressed_bytes) as data_compressed_bytes, sum(data_uncompressed_bytes) as data_uncompressed_bytes, sum(secondary_indices_compressed_bytes) as secondary_indices_compressed_bytes, sum(secondary_indices_uncompressed_bytes) as secondary_indices_uncompressed_bytes, sum(marks_bytes) as marks_bytes, sum(primary_key_bytes_in_memory) as primary_key_bytes_in_memory from system.parts where active and database = 'otel' group by table order by table format JSON" >"$LOG.parts.json"
ch "select event_type, count() as events, sum(rows) as rows, sum(size_in_bytes) as bytes, sum(duration_ms) as duration_ms from system.part_log where database = 'otel' and table = 'otel_traces' group by event_type order by event_type format JSON" >"$LOG.part-log.json"
ch "select name, type, data_compressed_bytes, data_uncompressed_bytes, marks_bytes from system.data_skipping_indices where database = 'otel' order by table, name format JSON" >"$LOG.indices.json"
ch "select name, sum(data_compressed_bytes) as compressed, sum(data_uncompressed_bytes) as uncompressed from system.columns where database = 'otel' and table = 'otel_traces' group by name order by compressed desc format JSON" >"$LOG.columns.json"
URL="${ENDPOINT#https://}"; BUCKET="${URL%%.s3.*}"; PREFIX="${URL#*/}"
aws s3 ls --recursive --summarize "s3://$BUCKET/$PREFIX" | tail -n 2 >"$LOG.s3.txt"
"$PY" -I - "$LOG" "$BEGAN" "$SETTLED" "$QUIET" <<'PY'
import json, re, sys
log, began, settled, quiet = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
with open(log + ".sender.jsonl") as handle:
    sender = json.loads(handle.read().strip().splitlines()[-1])
spans = sender["rows"]
watch = [json.loads(line) for line in open(log + ".watch.jsonl")]
good = [line for line in watch if "error" not in line]
committed = next((line["unix"] for line in good if line["rows"] >= spans), None)
busy = [line["unix"] for line in good if line["merges"] or line["mutations"]]
parts = {row["table"]: row for row in json.load(open(log + ".parts.json"))["data"]}
part_log = {row["event_type"]: row for row in json.load(open(log + ".part-log.json"))["data"]}
s3 = open(log + ".s3.txt").read()
objects, size = re.search(r"Total Objects:\s*(\d+)", s3), re.search(r"Total Size:\s*(\d+)", s3)
mib = sender["otlp_bytes"] / 2**20
table = parts.get("otel_traces", {})
last = good[-1]
load = {
    "spans": sender["rows"], "requests": sender["requests"], "otlp_bytes": sender["otlp_bytes"], "sent_bytes": sender["wire_bytes"],
    "protocol": sender["protocol"], "encoding": sender["encoding"], "connections": sender["connections"],
    "errors": sender["errors"], "retries": sender["retries"],
    "acknowledged_seconds": sender["send_seconds"], "acknowledged_spans_per_second": round(sender["rows"] / sender["send_seconds"]),
    "acknowledged_mib_per_second": round(mib / sender["send_seconds"], 1),
    "acknowledged_is": "the collector answered the request: the spans are in the collector's memory, not yet in ClickHouse",
    "committed_seconds": round(committed - began, 1) if committed else None,
    "committed_is": "the table counts every span, looked at once a second",
    "settled_seconds": round(settled - began, 1), "quiet_seconds": quiet,
    "settled_is": "no merge or mutation under way and the active parts unchanged for quiet_seconds, that wait included",
    "merges_ended_seconds": round(max(busy) + 1 - began, 1) if busy else None,
    "rows_in_table": int(table.get("rows", 0)), "rows_equal_spans_sent": int(table.get("rows", 0)) == sender["rows"],
    "collector": last.get("collector"),
    "collector_peak_rss_bytes": max(line["collector_peak_rss"] for line in watch),
    "clickhouse_peak_rss_bytes": max(line["clickhouse_peak_rss"] for line in watch),
    "peak_rss_bytes_of_both_at_one_look": max(line["collector_rss"] + line["clickhouse_rss"] for line in watch),
    "table": {"rows": int(table.get("rows", 0)), "parts": int(table.get("parts", 0)), "bytes": int(table.get("bytes_on_disk", 0)),
              "data_bytes": int(table.get("data_compressed_bytes", 0)), "index_bytes": int(table.get("secondary_indices_compressed_bytes", 0)),
              "marks_bytes": int(table.get("marks_bytes", 0)), "bytes_a_span": round(int(table.get("bytes_on_disk", 0)) / max(1, sender["rows"]), 1),
              "what": "the active parts of otel_traces, as system.parts counts them: columns, the exporter's skipping indexes, marks"},
    "lookup_table": {key: int(value) for key, value in parts.get("otel_traces_trace_id_ts", {}).items() if key != "table"},
    "part_log": part_log,
    "in_store": {"what": "every object under the S3 disk's prefix when the collector stopped", "objects": int(objects.group(1)) if objects else None,
                 "bytes": int(size.group(1)) if size else None},
    "mib": "of OTLP protobuf before compression",
    "sender": {key: value for key, value in sender.items() if value is not None},   # its record has a key for every figure of a Siglake server
}
if committed:
    load["committed_spans_per_second"] = round(sender["rows"] / (committed - began))
    load["committed_mib_per_second"] = round(mib / (committed - began), 1)
with open(log + ".load.json", "w") as handle:
    json.dump(load, handle, indent=1)
    handle.write("\n")
print(json.dumps({key: value for key, value in load.items() if key not in ("sender", "part_log")}))
PY
echo "LOAD-DONE $LABEL rc $RC $(date -u +%H:%M:%S)"
exit "$RC"
