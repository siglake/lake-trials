#!/usr/bin/env bash
# The hard corpus on Grafana Loki (open source): one process with its chunks and
# its TSDB index in S3, loaded through Loki's own OTLP endpoint and asked the
# sixteen operations and the shaped questions by the hard corpus's rule.
#
#   loki.sh <label> <corpus dir> <step> <payload file>...
#
#   label         names the run: /data/runs/<label>, s3://$BUCKET/$S3_ROOT/<label>/
#   corpus dir    holds the corpus's oracle.json and manifest.json
#   step          load | count | answers | timed | shaped-answers | shaped-timed | record | all
#   payload file  the corpus's rows as OTLP requests, as `siglake prep` writes them
#                 (--batch-rows 2000 --encoding zstd, the files in arrival order):
#                 the file Siglake's own loads are sent
#
# Needs: BUCKET, AWS_REGION, Docker, python3.12 (node/boot.sh). S3 access is the
# instance role's, taken by Loki itself.
#
# Settings, each with the value of the billion-row run as its default:
#   LOKI_MAX_CHUNK_AGE 336h, LOKI_TIME_SHARDING true   how late records are taken (loki.yaml says both ways)
#   LOKI_SPLIT 168h                                    the pieces a question is cut into
#   LOKI_MEMORY 56g, LOKI_GOMEMLIMIT 50GiB             the container's memory and Go's limit inside it
#   CONNECTIONS 16, QUIET 1200, ROUNDS 3, LOAD_ROWS    the sender's connections, the settle wait, the rounds, a trial's rows
#
# What runs is the official image grafana/loki 3.7.11 by digest (AGPL-3.0), from
# Docker Hub. SearchBench's adapter for Loki is not used (../README.md, "Loki"):
# hard/loki/loki.yaml is the whole of its configuration and says, key by key,
# what is not Loki's default and why. In short: one stream label (the service's
# name), every other field of a record as structured metadata, the limits of a
# small tenant lifted for a backfill of old records, and out-of-order records
# taken by Loki's time sharding in buckets of a week (ingester.max_chunk_age
# 336h, which Loki's documentation says to leave alone: the yaml says why it
# could not be).
#
# load            starts a fresh Loki, drops the page cache, sends every request
#                 once (loki_send.py), then asks Loki to flush what it still
#                 holds in memory (POST /flush). Records as old as these are
#                 not asked of the ingester's memory (querier.query_ingesters_within,
#                 3 h), so a row can be searched once its chunk is in S3:
#                 visible_seconds runs until the ingester holds no chunk.
#                 settled_seconds runs on until the index under the prefix has
#                 not changed for QUIET seconds (Loki builds and uploads index
#                 files every 15 minutes and its compactor merges them every 10).
# count           asks for the number of rows once, with no limit on its time: the
#                 proof that Loki holds every row, each once. $STATE/count.json
# answers, timed  run.py for the sixteen. shaped-answers, shaped-timed: shaped.py
#                 for the 41, with the ASCII-words truth first, whose patterns
#                 are the ones LogQL is given.
#
# At every restart of the rule Loki's local copy of the index files it had
# fetched (tsdb_shipper.cache_location) is emptied while it is down, so a cold
# request reads its index from S3 as it reads its chunks; the page cache is
# dropped as for every engine.
#
# A request has the harness's 60 seconds. Loki reads every line of the streams
# and the time range a question names, so a question over all 90 days does not
# end in that time on one machine; it is recorded as a timeout.
set -euo pipefail
trap 'echo "loki.sh: stopped at line $LINENO" >&2' ERR
LABEL=${1:?label}; CORPUS_DIR=${2:?corpus dir}; STEP=${3:?step}; shift 3
: "${BUCKET:?}"
export AWS_REGION="${AWS_REGION:-us-west-2}" AWS_DEFAULT_REGION="${AWS_REGION:-us-west-2}"
PY=${PYTHON:-python3.12}
LOKI_VERSION=3.7.11
# The release's image index; its arm64 image is sha256:a9d83124c7e145c5829ba41899ae369a1d311f65a6eb01f4b4f5a6a09b9c24dc.
LOKI_IMAGE="${LOKI_IMAGE:-grafana/loki:3.7.11}"
HERE="$(cd "$(dirname "$0")" && pwd)"
S3_ROOT="${S3_ROOT:-runs}"; RUNS="${RUNS:-/data/runs}"; STATE="$RUNS/$LABEL"
PREFIX="$S3_ROOT/$LABEL/"
SPLIT="${LOKI_SPLIT:-168h}"; QUIET="${QUIET:-1200}"; CONNECTIONS="${CONNECTIONS:-16}"
MAX_CHUNK_AGE="${LOKI_MAX_CHUNK_AGE:-336h}"; TIME_SHARDING="${LOKI_TIME_SHARDING:-true}"
MEMORY="${LOKI_MEMORY:-56g}"; GOMEMLIMIT_="${LOKI_GOMEMLIMIT:-50GiB}"
export LOKI_CONTAINER="trials-loki-$LABEL" LOKI_URL=http://127.0.0.1:3100 LOKI_STORED="$STATE/stored.json"
# Loki's local copy of the index files it has fetched from S3: engines.py empties it at every restart.
export LOKI_INDEX_CACHE="$STATE/loki/tsdb-cache"
ROUNDS="${ROUNDS:-3}"
# What a record says of the run beyond what its files hold: one note a line of the file NOTES_FILE names, for both
# records; NOTES_SIXTEEN_FILE and NOTES_SHAPED_FILE likewise for one of them. REASONS_FILE: a line G17=why for each
# shaped question that was asked and has no latency.
lines_of() { local -n into=$1; into=(); [[ -z "${2:-}" ]] || mapfile -t into < "$2"; }
lines_of NOTES "${NOTES_FILE:-}"; lines_of NOTES_SIXTEEN "${NOTES_SIXTEEN_FILE:-}"
lines_of NOTES_SHAPED "${NOTES_SHAPED_FILE:-}"; lines_of REASONS "${REASONS_FILE:-}"
mkdir -p "$STATE"
ROWS=$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["rows"])' "$CORPUS_DIR/oracle.json")
case "$ROWS" in 10000000) size=10m ;; 1000000000) size=1b ;; 10000000000) size=10b ;; *) echo "no truth for a corpus of $ROWS rows" >&2; exit 2 ;; esac

metric() { curl -fsS -m 20 "$LOKI_URL/metrics" | awk -v name="$1" '$1 == name { print $2; found = 1 } END { if (!found) print "none" }'; }
# The index files under the prefix, as one digest of their names and sizes ("none" while there are none).
index_listing() {
    local listed
    listed="$(aws s3 ls --recursive "s3://$BUCKET/${PREFIX}index/" 2> /dev/null | awk '{ print $3, $4 }' | sort || true)"
    if [[ -z "$listed" ]]; then echo none; else sha256sum <<< "$listed" | cut -d' ' -f1; fi
}

load() {
    [[ ! -e "$STATE/load.json" ]] || { echo "$STATE/load.json exists: a load takes a new label" >&2; exit 1; }
    [[ $# -gt 0 ]] || { echo "load needs the payload files" >&2; exit 2; }
    docker pull -q "$LOKI_IMAGE" > "$STATE/image-pull.log" 2>&1
    pulled="$(docker image inspect "$LOKI_IMAGE" -f '{{index .RepoDigests 0}}')"
    [[ "$pulled" == grafana/loki@sha256:* ]] || { echo "not an official Loki image: $pulled" >&2; exit 1; }
    sed -e "s|@REGION@|$AWS_REGION|; s|@BUCKET@|$BUCKET|; s|@PREFIX@|$PREFIX|; s|@SPLIT@|$SPLIT|g" \
        -e "s|@MAX_CHUNK_AGE@|$MAX_CHUNK_AGE|; s|@TIME_SHARDING@|$TIME_SHARDING|" "$HERE/loki/loki.yaml" > "$STATE/loki.yaml"
    ! grep -q '@[A-Z_]*@' "$STATE/loki.yaml" || { echo "a setting of loki.yaml was not filled in" >&2; exit 1; }
    mkdir -p "$STATE/loki"
    docker run -d --name "$LOKI_CONTAINER" --network host --user "$(id -u):$(id -g)" --memory "$MEMORY" \
        -e "GOMEMLIMIT=$GOMEMLIMIT_" -v "$STATE/loki:/loki" -v "$STATE/loki.yaml:/etc/loki/loki.yaml:ro" \
        "$pulled" -config.file=/etc/loki/loki.yaml > "$STATE/container.txt"
    timeout 300 bash -c "until curl -fsS -m 2 $LOKI_URL/ready > /dev/null 2>&1; do sleep 1; done"
    { echo "AWS_REGION=$AWS_REGION"; echo "CONNECTIONS=$CONNECTIONS"; echo "GOMEMLIMIT=$GOMEMLIMIT_"
      echo "LOKI_IMAGE=$pulled"; echo "LOKI_MAX_CHUNK_AGE=$MAX_CHUNK_AGE"; echo "LOKI_MEMORY=$MEMORY"
      echo "LOKI_SPLIT=$SPLIT"; echo "LOKI_TIME_SHARDING=$TIME_SHARDING"; echo "QUIET=$QUIET"
      echo "TRIAL_DIR=$STATE"; echo "TRIAL_S3=s3://$BUCKET/$PREFIX"; } > "$STATE/environment.txt"
    sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
    t0=$(date +%s.%N)
    "$PY" -B "$HERE/loki_send.py" "$@" --url "$LOKI_URL/otlp/v1/logs" --rows "${LOAD_ROWS:-$ROWS}" --connections "$CONNECTIONS" \
        --out "$STATE/sent.json" > "$STATE/send.log" 2>&1 || { echo "SEND-FAILED"; tail -n 5 "$STATE/send.log"; exit 1; }
    t_sent=$(date +%s.%N)
    curl -fsS -m 60 "$LOKI_URL/metrics" > "$STATE/metrics-after-send.txt"
    curl -fsS -m 60 -X POST "$LOKI_URL/flush" > /dev/null
    # Every chunk in S3: twice in a row, so that a moment between two rounds of flushing is not taken for the end.
    seen=0
    until [[ $seen -ge 2 ]]; do
        sleep 5
        if [[ "$(metric loki_ingester_memory_chunks)" == 0 ]]; then seen=$((seen + 1)); else seen=0; fi
    done
    t_visible=$(date +%s.%N)
    curl -fsS -m 60 "$LOKI_URL/metrics" > "$STATE/metrics-after-flush.txt"
    # Settled: there are index files under the prefix and they are as they were QUIET seconds ago. QUIET is to be
    # longer than the 15 minutes between Loki's builds of index files and the 10 between its compactions.
    last="$(index_listing)"; since=$(date +%s)
    while [[ "$last" == none ]] || (( $(date +%s) - since < QUIET )); do
        sleep 60
        now="$(index_listing)"
        if [[ "$now" != "$last" ]]; then last="$now"; since=$(date +%s); fi
    done
    t_settled=$(date +%s.%N)
    curl -fsS -m 60 "$LOKI_URL/metrics" > "$STATE/metrics-settled.txt"
    aws s3 ls --recursive --summarize "s3://$BUCKET/$PREFIX" > "$STATE/s3-listing.txt"
    tail -n 2 "$STATE/s3-listing.txt" > "$STATE/s3-after-load.txt"
    T0="$t0" T_SENT="$t_sent" T_VISIBLE="$t_visible" T_SETTLED="$t_settled" QUIET="$QUIET" STATE="$STATE" LABEL="$LABEL" \
    PREFIX="s3://$BUCKET/$PREFIX" CORPUS_DIR="$CORPUS_DIR" "$PY" - <<'PY'
import json, os, re
state = os.environ["STATE"]
t0 = float(os.environ["T0"])
at = {k: float(os.environ[k.upper()]) - t0 for k in ("t_sent", "t_visible", "t_settled")}
sent = json.load(open(f"{state}/sent.json"))
manifest = json.load(open(os.path.join(os.environ["CORPUS_DIR"], "manifest.json")))
shards = manifest["shards"]
listing = open(f"{state}/s3-listing.txt").read().splitlines()
chunks = [int(l.split()[2]) for l in listing if "/fake/" in l and "/index/" not in l and len(l.split()) == 4]
index = [int(l.split()[2]) for l in listing if "/index/" in l and len(l.split()) == 4]
total = re.search(r"Total Size:\s*(\d+)", "\n".join(listing[-2:])); count = re.search(r"Total Objects:\s*(\d+)", "\n".join(listing[-2:]))
def metric(path, name):
    out = {}
    for line in open(path):
        if line.startswith(name):
            key, value = line.rsplit(" ", 1)
            out[key] = float(value)
    return out
discarded = metric(f"{state}/metrics-settled.txt", "loki_discarded_samples_total")
out = {"engine": "loki", "label": os.environ["LABEL"], "started_unix": t0,
       "sent_seconds": at["t_sent"], "visible_seconds": at["t_visible"], "settled_seconds": at["t_settled"],
       "quiet_seconds": int(os.environ["QUIET"]), "wall_seconds": at["t_settled"],
       "files": len(shards), "input_bytes": sum(s["bytes"] for s in shards),
       "otlp_requests": sent["requests"], "otlp_bytes": sent["otlp_bytes"], "sent_bytes_zstd": sent["sent_bytes_zstd"],
       "connections": sent["connections"],
       "lines_received": sum(metric(f"{state}/metrics-settled.txt", "loki_distributor_lines_received_total").values()),
       "discarded_samples": discarded, "chunks_flushed": metric(f"{state}/metrics-settled.txt", "loki_ingester_chunks_flushed_total"),
       "streams_created": sum(metric(f"{state}/metrics-settled.txt", "loki_ingester_streams_created_total").values()),
       "s3": {"prefix": os.environ["PREFIX"], "objects": int(count.group(1)), "bytes": int(total.group(1)),
              "chunk_objects": len(chunks), "chunk_bytes": sum(chunks), "index_objects": len(index), "index_bytes": sum(index)}}
json.dump(out, open(f"{state}/load.json", "w"), indent=1)
json.dump({"chunks": len(chunks), "bytes": out["s3"]["bytes"]}, open(f"{state}/stored.json", "w"))
print("LOAD-DONE", json.dumps(out))
if out["lines_received"] != sent["rows"] or any(discarded.values()):
    raise SystemExit("Loki did not take every row: see lines_received and discarded_samples")
PY
}

count() {
    HERE="$HERE" "$PY" -B - > "$STATE/count.json" <<'PY'
import json, os, sys
sys.path.insert(0, os.environ["HERE"])
import engines, ops
form = ops.loki("all_rows")
raw, seconds = engines.Loki().query(form, 3 * 3600)
reply = json.loads(raw)
print(json.dumps({"request": form, "rows": int(reply["data"]["result"][0]["value"][1]), "seconds": seconds,
                  "said": engines.Loki.said(reply)}, indent=1))
PY
    cat "$STATE/count.json"
}

answers() {
    "$PY" -B "$HERE/run.py" answers --engine loki --truth "$CORPUS_DIR/oracle.json" --out "$STATE/answers" 2>&1 | tee "$STATE/answers.log"
}

timed() {
    "$PY" -B "$HERE/run.py" timed --engine loki --truth "$CORPUS_DIR/oracle.json" --out "$STATE/timed" --rounds "$ROUNDS" > "$STATE/timed.log" 2>&1
    aws s3 ls --recursive --summarize "s3://$BUCKET/$PREFIX" | tail -n 2 > "$STATE/s3-after-timed.txt"
}

ASCII="$HERE/shaped/truth-$size-ascii-words.json.gz"; ANY="$HERE/shaped/truth-$size.json.gz"

shaped_answers() {
    "$PY" -B "$HERE/shaped.py" answers --engine loki --truth "$ASCII" --out "$STATE/shaped-answers" \
        --deadline "${ANSWERS_DEADLINE:-600}" 2>&1 | tee "$STATE/shaped-answers.log"
}

shaped_timed() {
    ids=$("$PY" -c 'import json,sys; print(",".join(r["id"] for r in json.load(open(sys.argv[1]))["results"] if r["status"] != "unsupported"))' "${SHAPED_ANSWERS:-$STATE/shaped-answers/answers.json}")
    "$PY" -B "$HERE/shaped.py" timed --engine loki --truth "$ASCII" --ids "$ids" --out "$STATE/shaped" --rounds "$ROUNDS" > "$STATE/shaped-timed.log" 2>&1
    "$PY" -B "$HERE/shaped.py" judge --timed "$STATE/shaped" --truth "$ANY" --field equal_to_other_truth >> "$STATE/shaped-timed.log" 2>&1
}

record() {
    # The two records, in the other engines' shape: $STATE/record.json (the sixteen) and
    # $STATE/shaped-record.json. SMOKE_ANSWERS is the shaped answers.json of the ten-million-row table.
    version=$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["about"]["version"])' "$STATE/timed/about.json")
    machine="${MACHINE:-$(cat /sys/devices/virtual/dmi/id/product_name 2>/dev/null || echo unknown)}"
    day=$("$PY" -c 'import json,sys,time; print(time.strftime("%Y-%m-%d", time.gmtime(json.load(open(sys.argv[1]))["started_unix"])))' "$STATE/load.json")
    mapfile -t facts < <(STATE="$STATE" "$PY" - <<'PY'
import json, os
state = os.environ["STATE"]
load = json.load(open(f"{state}/load.json"))
count = json.load(open(f"{state}/count.json")) if os.path.exists(f"{state}/count.json") else None
n = lambda v: f"{v:,.0f}"
print(f"Load: the payload file Siglake's own loads are sent ({n(load['otlp_requests'])} OTLP requests of at most 2,000 "
      f"records each, zstd, {n(load['otlp_bytes'])} bytes of OTLP when unpacked), every request POSTed once to "
      f"/otlp/v1/logs over {load['connections']} connections in the file's order (trials/hard/loki_send.py); every reply "
      f"was 204 and Loki's count of discarded records is 0. Sending took {n(load['sent_seconds'])} s. Records as old as "
      f"these are not asked of the ingester's memory (querier.query_ingesters_within, 3h), so a row can be searched once "
      f"its chunk is in S3: visible_seconds runs until the ingester held no chunk, after POST /flush at the end of the "
      f"sending. settled_seconds runs on until the index files under the prefix had not changed for "
      f"{n(load['quiet_seconds'])} s. input_bytes and mib_per_second are of the corpus's Parquet files, as in the other "
      f"engines' records; the keys that begin with otlp_ are of what was sent.")
print(f"Stored: {n(load['s3']['chunk_objects'])} chunks of {n(load['s3']['chunk_bytes'])} bytes and "
      f"{n(load['s3']['index_objects'])} index files of {n(load['s3']['index_bytes'])} bytes under the prefix, "
      f"{n(load['streams_created'])} streams.")
if count:
    print(f"Every row, each once: asked once with no limit on its time, Loki counted {n(count['rows'])} rows in "
          f"{n(count['seconds'])} s (the request of all_rows; it read {n(count['said']['bytes_read_uncompressed'])} bytes "
          f"of lines and metadata from {n(count['said']['gets'])} chunks).")
PY
)
    notes=(); sixteen=(); shaped=(); reasons=()
    for fact in "${facts[@]}" "${NOTES[@]}"; do notes+=(--note "$fact"); done
    for fact in "${NOTES_SIXTEEN[@]}"; do sixteen+=(--note "$fact"); done
    for fact in "${NOTES_SHAPED[@]}"; do shaped+=(--note "$fact"); done
    for why in "${REASONS[@]}"; do reasons+=(--reason "$why"); done
    "$PY" -B "$HERE/record.py" --run "$STATE/timed" --load "$STATE/load.json" --s3-after "$STATE/s3-after-timed.txt" \
        --engine-name "Loki $version" --rows "$ROWS" --machine "$machine" \
        --source "siglake-benchmarks trials/hard/loki.sh (run $LABEL, $day): Grafana Loki $version from its official image, one process with its chunks and its index in S3, configured by trials/hard/loki/loki.yaml and loaded with the hard corpus through its OTLP endpoint" \
        --input "the corpus's rows as OTLP requests (the payload file Siglake's loads are sent: at most 2,000 records a request, zstd), in arrival order through /otlp/v1/logs" \
        "${notes[@]}" "${sixteen[@]}" \
        --note "Clock: cold_ms and warm_ms run from the sending of the query until its reply's body has been read whole, before the reply is decoded or compared; cold_whole_ms and warm_whole_ms are the same requests with the decoding of the reply. top_services is asked for every service's count, of which the asker keeps the twenty largest: the reading of that reply is inside the clock and the sorting is not. engine_ms in the samples is the time Loki itself gives for the query." \
        -o "$STATE/record.json"
    if [[ -e "$STATE/shaped/samples.jsonl" ]]; then
        "$PY" -B "$HERE/shaped.py" record --timed "$STATE/shaped" ${SMOKE_ANSWERS:+--answers "$SMOKE_ANSWERS"} \
            --engine-name "Loki $version" --rows "$ROWS" --machine "$machine" \
            --source "siglake-benchmarks trials/hard/shaped.py timed (run $LABEL, $day): the hard corpus's second question set on Grafana Loki $version, one process with its chunks and its index in S3, configured by trials/hard/loki/loki.yaml and loaded with the hard corpus through its OTLP endpoint" \
            --table "the table of hard-$size-loki.json (run $LABEL): the same process and the same load" \
            --words "a run of ASCII letters and digits, as source_sql has it: LogQL is given source_sql's own regular expressions" \
            --other-truth equal_to_other_truth "${notes[@]}" "${shaped[@]}" "${reasons[@]}" -o "$STATE/shaped-record.json"
    fi
}

case "$STEP" in
    load) load "$@" ;;
    count) count ;;
    answers) answers ;;
    timed) timed ;;
    shaped-answers) shaped_answers ;;
    shaped-timed) shaped_timed ;;
    record) record ;;
    all) [[ -e "$STATE/load.json" ]] || load "$@"; timed; shaped_timed ;;
    *) echo "load, count, answers, timed, shaped-answers, shaped-timed, record or all" >&2; exit 2 ;;
esac
echo "LOKI-${STEP^^}-DONE $LABEL"
