#!/usr/bin/env bash
# One engine on one hard-corpus table, start to finish.
#
#   trial.sh <engine> <label> <corpus dir> answers     # load, then compare the sixteen answers (the smoke)
#   trial.sh <engine> <label> <corpus dir> timed       # load, compare, then time by the rule and write a record
#
#   engine      clickhouse | duckdb | opensearch | quickwit
#   label       names the run (local state, S3 prefix, record file)
#   corpus dir  what corpus.sh made: parts/ and oracle.json
#
# Needs in the environment: BUCKET, SEARCHBENCH_DIR; see env.sh for the rest.
# A label is loaded once: run again with the same label and the load is kept.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export ENGINE=${1:?engine} LABEL=${2:?label}
CORPUS_DIR=${3:?corpus dir}; MODE=${4:?answers or timed}
export CORPUS="$CORPUS_DIR/parts"
source "$HERE/env.sh"
PY=${ENGINE_PYTHON:-python3}
ROWS=$($PY -c 'import json,sys; print(json.load(open(sys.argv[1]))["rows"])' "$CORPUS_DIR/oracle.json")
[[ -e "$TRIAL_DIR/load.json" ]] || bash "$HERE/load.sh"
$PY "$HERE/run.py" answers --engine "$ENGINE" --truth "$CORPUS_DIR/oracle.json" --out "$TRIAL_DIR/answers"
[[ "$MODE" == timed ]] || exit 0
$PY "$HERE/run.py" timed --engine "$ENGINE" --truth "$CORPUS_DIR/oracle.json" --out "$TRIAL_DIR/timed"
version=$($PY -c 'import json,sys; print(json.load(open(sys.argv[1]))["about"]["version"].lstrip("v"))' "$TRIAL_DIR/timed/about.json")
setup="the table set up by SearchBench's $ENGINE adapter at commit 1c980fe with the settings of its published Hippodrome run, loaded with the hard corpus"
more=()
case "$ENGINE" in
    clickhouse) shown="ClickHouse $version" ;;
    duckdb)     shown="DuckDB $version over Parquet" ;;
    opensearch) shown="OpenSearch $version" ;;
    quickwit)
        shown="Quickwit $version"
        setup="the official release image of open-source Quickwit $version, set up by trials/hard/quickwit.py from the files of SearchBench's Quickwit adapter (its datadog-byoc directory) at commit 1c980fe, loaded with the hard corpus"
        more=(--input "the corpus's Parquet files as stored (ZSTD inside), sent in arrival order through the ingest API"
              --note "What differs from the adapter's published run, which was of Datadog BYOC, a fork of Quickwit: no clustering of documents (the node configuration's docs_clustering section is a key Quickwit $version does not know and refuses to start with), splits built on disk and not in memory (it has no setting for that), timestamps to the microsecond, a memory limit of $QW_MEMORY on the container, a restarted node taken for ready without asking it a search, and the corpus's files sent one after another, each by a loader of its own."
              --note "The load ran in a node with every service; the questions were answered by a fresh one with the searcher and the metastore alone. latest_25 takes two requests, and both are inside its time.")
        ;;
esac
# What lies under the run's prefix once the engine has dropped what it replaced.
aws s3 ls --recursive --summarize "$TRIAL_S3" | tail -n 2 > "$TRIAL_DIR/s3-after-timed.txt"
$PY "$HERE/record.py" --s3-after "$TRIAL_DIR/s3-after-timed.txt" --run "$TRIAL_DIR/timed" --load "$TRIAL_DIR/load.json" --engine-name "$shown" \
    --rows "$ROWS" --machine "${MACHINE:-$(cat /sys/devices/virtual/dmi/id/product_name 2>/dev/null || echo unknown)}" \
    --source "siglake-benchmarks trials/hard (run $LABEL, $(date -u +%Y-%m-%d)): $setup" "${more[@]}" \
    -o "$TRIAL_DIR/record.json"
echo "TRIAL-DONE $ENGINE $LABEL"
