#!/usr/bin/env bash
# Load a file of requests (convert.py requests) into a Siglake table of spans:
# a server on its defaults, a sender beside it, and the server left up until
# the table is settled, then stopped. Then what the table holds, counted.
#   siglake_load.sh <label> <requests file> <table, as s3://bucket/prefix> <work directory>
# SIGLAKE is the server's binary (default: siglake on the PATH); PYTHON a
# Python with zstandard (default: python3). The work directory gets the
# write-ahead log, the scratch space, the logs and <label>.load.json: the
# sender's own record, the server's peak memory, and the table's files.
# SERVE_ARGS and LOAD_ARGS are added to the server's and the sender's
# arguments; without them both run on their defaults, over HTTP.
#
# Settled: every row committed, no merge under way or waiting, and the
# server's counts of merges and commits unchanged for QUIET seconds (180).
# The sender's own wait for the merges gives up after fifteen minutes, so
# the wait here is on the server's statistics. settled_seconds runs from the
# sender's start to the end of that quiet wait.
set -uo pipefail
LABEL="$1"; PAYLOAD="$2"; TABLE="$3"; WORK="$4"
S="${SIGLAKE:-siglake}"
PY="${PYTHON:-python3}"
CONNECTIONS="${CONNECTIONS:-16}"
QUIET="${QUIET:-180}"
mkdir -p "$WORK/wal" "$WORK/scratch"
LOG="$WORK/$LABEL"
"$S" serve --shape traces --sink "$TABLE" --wal-dir "$WORK/wal" --scratch-dir "$WORK/scratch" \
  --stats-log "$LOG.stats.jsonl" ${SERVE_ARGS:-} >"$LOG.server.log" 2>&1 &
SERVER=$!
until curl -s -o /dev/null "http://127.0.0.1:4318/"; do
  kill -0 "$SERVER" 2>/dev/null || { echo "the server stopped: see $LOG.server.log"; exit 1; }
  sleep 0.2
done
BEGAN="$(date +%s.%N)"
"$S" loadgen --shape traces --payloads "$PAYLOAD" --connections "$CONNECTIONS" --wait-committed --wait-merged \
  --label "$LABEL" --server-config="--shape traces ${SERVE_ARGS:-}" --out "$LOG.sender.jsonl" ${LOAD_ARGS:-} >"$LOG.loadgen.log" 2>&1
RC=$?
"$PY" -I - "$LOG.stats.jsonl" "$QUIET" "$SERVER" <<'PY'
import json, os, sys, time
path, quiet, server = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])

def latest():
    with open(path, "rb") as handle:
        handle.seek(0, 2)
        handle.seek(max(0, handle.tell() - 262144))
        lines = handle.read().splitlines()
    for line in reversed(lines):
        try:
            return json.loads(line)
        except ValueError:
            continue   # the line the server is writing now
    return {}

seen, since = None, time.time()
while os.path.exists("/proc/%d" % server):
    stats = latest()
    busy = stats.get("merges_in_flight", 0) or stats.get("old_merges_in_flight", 0) or stats.get("old_rows_waiting", 0)
    counts = tuple(stats.get(key) for key in ("merges", "old_merges", "merge_commits", "commits"))
    if busy or counts != seen:
        seen, since = counts, time.time()
    elif time.time() - since >= quiet:
        break
    time.sleep(2)
PY
SETTLED="$(date +%s.%N)"
PEAK_KB="$(awk '/VmHWM/ {print $2}' "/proc/$SERVER/status" 2>/dev/null)"
kill -TERM "$SERVER" 2>/dev/null
wait "$SERVER" 2>/dev/null
# The table as its newest version has it, and everything under its prefix.
VERSION="$(aws s3 cp --only-show-errors "$TABLE/metadata/version-hint.text" - | tr -d '[:space:]')"
aws s3 cp --only-show-errors "$TABLE/metadata/v$VERSION.metadata.json" "$LOG.metadata.json"
aws s3 cp --only-show-errors "$TABLE/metadata/v$VERSION.files.json.zst" "$LOG.files.json.zst"
aws s3 ls --recursive "$TABLE/" >"$LOG.table.txt"
"$PY" -I - "$LOG" "${PEAK_KB:-0}" "$BEGAN" "$SETTLED" "$QUIET" <<'PY'
import json, sys
import zstandard
log, peak_kb, began, settled, quiet = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5])
with open(log + ".sender.jsonl") as handle:
    sender = json.loads(handle.read().strip().splitlines()[-1])
stats = []
with open(log + ".stats.jsonl") as handle:
    for line in handle:
        try:
            stats.append(json.loads(line))
        except ValueError:
            pass
last = stats[-1]
with open(log + ".metadata.json") as handle:
    metadata = json.load(handle)
summary = [s for s in metadata["snapshots"] if s["snapshot-id"] == metadata["current-snapshot-id"]][0]["summary"]
with open(log + ".files.json.zst", "rb") as handle:
    listed = json.loads(zstandard.ZstdDecompressor().decompress(handle.read(), max_output_size=1 << 32))
files = [entry for manifest in listed["manifests"] for entry in manifest["files"]]
assert listed["snapshot_id"] == metadata["current-snapshot-id"], "the list of files is not of the newest version"
data_bytes = sum(entry["size"] for entry in files)
# The snapshot's own summary, where it has the totals, must say the same.
assert int(summary.get("total-data-files", len(files))) == len(files) and int(summary.get("total-files-size", data_bytes)) == data_bytes
indexes = [entry["index"] for entry in files if entry.get("index")]
in_store = {"data": [0, 0], "index": [0, 0], "metadata": [0, 0]}
with open(log + ".table.txt") as handle:
    for line in handle:
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        key = parts[3].strip()
        kind = "data" if "/data/" in key and key.endswith(".parquet") else "index" if "/index/" in key else "metadata"
        in_store[kind][0] += 1
        in_store[kind][1] += int(parts[2])
spans, mib = sender["rows"], sender["otlp_bytes"] / 2**20
assert listed["rows"] == spans, (listed["rows"], spans)
index_bytes = sum(index[1] for index in indexes)
busy = [line["unix_ms"] for line in stats if line.get("merges_in_flight") or line.get("old_merges_in_flight") or line.get("old_rows_waiting")]
load = {
    "spans": spans, "requests": sender["requests"], "otlp_bytes": sender["otlp_bytes"], "sent_bytes": sender["wire_bytes"],
    "protocol": sender["protocol"], "encoding": sender["encoding"], "connections": sender["connections"],
    "errors": sender["errors"], "retries": sender["retries"],
    "acknowledged_seconds": sender["send_seconds"], "acknowledged_spans_per_second": round(spans / sender["send_seconds"]),
    "acknowledged_mib_per_second": round(mib / sender["send_seconds"], 1),
    "committed_seconds": sender.get("committed_seconds"),
    "settled_seconds": round(settled - began, 1), "quiet_seconds": quiet,
    "merges_ended_seconds": round(max(busy) / 1000 + 1 - began, 1) if busy else None,
    "merges": last.get("merges"), "old_merges": last.get("old_merges"), "merge_source_files": last.get("merge_source_files"),
    "rows_merged": last.get("rows_merged"), "old_rows_merged": last.get("old_rows_merged"), "merge_failures": last.get("merge_failures"),
    "server_peak_rss_bytes": peak_kb * 1024,
    "table": {"rows": listed["rows"], "data_files": len(files), "data_bytes": data_bytes, "index_files": len(indexes), "index_bytes": index_bytes,
              "data_bytes_a_span": round(data_bytes / spans, 1), "index_bytes_a_span": round(index_bytes / spans, 2),
              "version": listed["version"]},
    "in_store": {"what": "every object under the table's prefix when the server stopped, files of earlier versions among them",
                 "data_files": in_store["data"][0], "data_bytes": in_store["data"][1], "index_files": in_store["index"][0],
                 "index_bytes": in_store["index"][1], "metadata_files": in_store["metadata"][0], "metadata_bytes": in_store["metadata"][1]},
    "mib": "of OTLP protobuf before compression", "sender": sender,
}
if sender.get("committed_seconds"):
    load["committed_spans_per_second"] = round(spans / sender["committed_seconds"])
    load["committed_mib_per_second"] = round(mib / sender["committed_seconds"], 1)
    until = (began + sender["committed_seconds"]) * 1000 + 1000
    load["server_peak_rss_bytes_until_committed"] = max(line["rss_bytes"] for line in stats if line["unix_ms"] <= until)
with open(log + ".load.json", "w") as handle:
    json.dump(load, handle, indent=1)
    handle.write("\n")
print(json.dumps({key: value for key, value in load.items() if key != "sender"}))
PY
echo "LOAD-DONE $LABEL rc $RC $(date -u +%H:%M:%S)"
exit "$RC"
