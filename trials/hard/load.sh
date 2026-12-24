#!/usr/bin/env bash
# Load the corpus into one engine exactly as its SearchBench adapter loads
# Hippodrome (./install, ./start, ./load), and write what the load took. For
# Quickwit the three steps are quickwit.py's, which says why.
#
#   ENGINE=... LABEL=... CORPUS=... BUCKET=... SEARCHBENCH_DIR=... load.sh
#
# Writes $RUNS/$LABEL/load.json:
#   wall_seconds     ./load from start to end, the adapter's settle wait included
#   visible_seconds  until every row could be searched where the timed requests
#                    search it (the table on S3)
#   settled_seconds  until the engine had nothing left to do to the table, the
#                    quiet wait that proves it included
#   quiet_seconds    that wait (ClickHouse, the adapter's; Quickwit, QW_QUIET_SECONDS)
#   input_bytes      the Parquet files given, as stored (ZSTD inside)
#   s3               what lies under the run's prefix afterwards, listed
# The page cache is dropped before the load, as the published loads did.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/env.sh"
[[ ! -e "$TRIAL_DIR/load.json" ]] || { echo "$TRIAL_DIR/load.json exists: a load takes a new LABEL" >&2; exit 1; }
# DUCKDB_LOAD_MEMORY_LIMIT: DuckDB's memory_limit for the load alone, in place of env.sh's. Not set,
# the load runs with the published limit and nothing here differs. Set, the worker is stopped when the
# load has ended, because it answers only requests that carry its own configuration: the questions
# then need a worker started with env.sh's limit (the adapter's ./start) before trial.sh's answers
# pass. It was set twice, both times to load ten billion rows: to 24GB for the second attempt on this
# machine, which did not complete either (../records/attempt-10b-duckdb-test-machine.json), and to
# 192GB for the load on a machine with more memory, which did (../records/hard-10b-duckdb.json).
if [[ "$ENGINE" == duckdb && -n "${DUCKDB_LOAD_MEMORY_LIMIT:-}" ]]; then
    export DUCKDB_MEMORY_LIMIT="$DUCKDB_LOAD_MEMORY_LIMIT"
fi
step() { "./$1"; }
case "$ENGINE" in
    clickhouse) cd "$SEARCHBENCH_DIR/clickhouse" ;;
    duckdb)     cd "$SEARCHBENCH_DIR/duckdb-parquet" ;;
    opensearch) cd "$SEARCHBENCH_DIR/opensearch" ;;
    quickwit)   step() { "$ENGINE_PYTHON" -B "$HERE/quickwit.py" "$1"; } ;;
esac
input_bytes=$(cat "$CORPUS"/part_*.parquet | wc -c)
files=$(ls "$CORPUS"/part_*.parquet | wc -l)
env | grep -E '^(SEARCHBENCH_|CH_|CLICKHOUSE_|DUCKDB_|OS_|QW_|AWS_REGION|TRIAL_)' | sort > "$TRIAL_DIR/environment.txt"
stamp() { while IFS= read -r line; do printf '%s %s\n' "$(date +%s.%N)" "$line"; done; }
step install 2>&1 | stamp > "$TRIAL_DIR/install.log"
step start 2>&1 | stamp > "$TRIAL_DIR/start.log"
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
t0=$(date +%s.%N)
set +e
step load 2>&1 | stamp > "$TRIAL_DIR/load.log"
rc=${PIPESTATUS[0]}
set -e
t1=$(date +%s.%N)
[[ $rc == 0 ]] || { echo "LOAD-FAILED rc=$rc"; tail -n 20 "$TRIAL_DIR/load.log"; exit "$rc"; }
if [[ "$ENGINE" == duckdb && -n "${DUCKDB_LOAD_MEMORY_LIMIT:-}" ]]; then ./stop; fi
aws s3 ls --recursive --summarize "$TRIAL_S3" | tail -n 2 > "$TRIAL_DIR/s3-after-load.txt"
T0="$t0" T1="$t1" INPUT_BYTES="$input_bytes" FILES="$files" python3 - <<'PY'
import json, os, re
d = os.environ["TRIAL_DIR"]; engine = os.environ["ENGINE"]
t0, t1 = float(os.environ["T0"]), float(os.environ["T1"])
wall = t1 - t0
lines = [l.rstrip("\n").split(" ", 1) for l in open(f"{d}/load.log") if " " in l]
def at(marker):
    for stamp, text in lines:
        if marker in text:
            return float(stamp) - t0
    return None
out = {"engine": engine, "label": os.environ["LABEL"], "started_unix": t0, "wall_seconds": wall,
       "files": int(os.environ["FILES"]), "input_bytes": int(os.environ["INPUT_BYTES"])}
if engine == "clickhouse":
    phases = json.load(open(os.environ["SEARCHBENCH_LOAD_PHASES_FILE"]))
    out["phases"] = phases
    out["visible_seconds"] = at("==> load done")          # the INSERT returned: every row is in the table
    out["quiet_seconds"] = phases["check"]
    out["settled_seconds"] = wall                          # merges ended and stayed ended for the quiet wait
elif engine == "duckdb":
    out["visible_seconds"] = out["settled_seconds"] = wall  # one sorted file written to S3, then bound
    out["quiet_seconds"] = 0
elif engine == "quickwit":
    out["visible_seconds"] = at("[load] searchable")       # a count of the index gave every row
    out["quiet_seconds"] = int(os.environ["QW_QUIET_SECONDS"])
    out["settled_seconds"] = at("[load] settled")          # no merge ran and no split changed for the quiet wait
else:
    out["phases"] = {"ingest_until": at("[load] force merge to") or at("[load] layout"),
                     "force_merge_until": at("[load] layout"), "snapshot_started": at("[load] snapshot ->"),
                     "mounted_from_s3_until": wall}
    out["visible_seconds"] = out["settled_seconds"] = wall  # searched from S3 only once the snapshot is mounted
    out["quiet_seconds"] = 0
s3 = open(f"{d}/s3-after-load.txt").read()
objects = re.search(r"Total Objects:\s*(\d+)", s3); size = re.search(r"Total Size:\s*(\d+)", s3)
out["s3"] = {"prefix": os.environ["TRIAL_S3"], "objects": int(objects.group(1)) if objects else None,
             "bytes": int(size.group(1)) if size else None}
json.dump(out, open(f"{d}/load.json", "w"), indent=1)
print("LOAD-DONE", json.dumps(out))
PY
