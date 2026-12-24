#!/usr/bin/env bash
# Hippodrome 1B for one engine, by the publisher's own harness and rule.
#
#   run.sh <engine> <label> [rounds]
#
#   engine  clickhouse | duckdb | opensearch | quickwit
#   label   names the run: results, local state, s3://$BUCKET/$S3_ROOT/<label>/
#   rounds  query rounds after the load (default 3, as the published run set;
#           its DuckDB column is one round)
#
# Needs: SEARCHBENCH_DIR (the checkout fetch.sh made), BUCKET, AWS_REGION,
# DATA_ROOT (a directory with room for the 41 GB corpus; SearchBench downloads
# otel_logs_1b/part_000.parquet into it unless it is there).
#
# The settings are those recorded with the run set hippo-20261105 of SearchBench
# (runs/hippo-20261105: one m8gd.4xlarge, the table on S3, one billion rows).
# The rule is SearchBench's: before every query the engine is stopped, the page
# cache dropped and the engine started; the query is then tried three times
# (cold, hot, hot) with 60 seconds each; three rounds. Results are SearchBench's
# own JSON under $SEARCHBENCH_DIR/<engine>/results/.
set -euo pipefail
ENGINE=${1:?engine}; LABEL=${2:?label}; ROUNDS=${3:-3}
: "${SEARCHBENCH_DIR:?}" "${BUCKET:?}" "${DATA_ROOT:?}"
export AWS_REGION="${AWS_REGION:-us-west-2}" AWS_DEFAULT_REGION="${AWS_REGION:-us-west-2}"
S3_ROOT="${S3_ROOT:-runs}"; RUNS="${RUNS:-/data/runs}"; STATE="$RUNS/$LABEL"; mkdir -p "$STATE"
# DATASET=otel_logs_10m tries these commands on SearchBench's ten-million-row slice: a check of the
# plumbing, not one of the three tests.
DATASET="${DATASET:-otel_logs_1b}"
export SEARCHBENCH_DATASET="$DATASET" SEARCHBENCH_DATA_DIR="$DATA_ROOT"
[[ "$DATASET" != otel_logs_1b ]] || export EXPECTED_ROWS=1000000000
export SEARCHBENCH_TRIES=3 SEARCHBENCH_QUERY_TIMEOUT=60 SEARCHBENCH_COLD_TIMEOUT=60 SEARCHBENCH_RESTART=yes
# The published runs also set SEARCHBENCH_CPU=on, which needs the cgroup slice SearchBench's README
# describes (searchbench.slice as Docker's cgroup-parent). Off here unless the caller sets it: without
# the slice the driver stops at the load. It records CPU seconds and changes no timing.
export SEARCHBENCH_CPU="${SEARCHBENCH_CPU:-off}" SEARCHBENCH_S3_GUARD="$S3_ROOT/$LABEL/"
case "$ENGINE" in
  clickhouse)
    dir=clickhouse
    export CH_BACKEND=docker CH_STORAGE=s3 CH_PHRASE_INDEX=on CH_ORDER_BY="(ServiceName, Timestamp)" CH_MAX_PART_BYTES=1825361101
    export CH_IMAGE="clickhouse/clickhouse-server:26.10.2.103@sha256:ec7bc702d862b9f7af6c604f0fa8f9688d62d10db44f0cd340bcdceaa25db2a8"
    export CH_CONTAINER="hippo-ch-$LABEL" CH_DATA_DIR="$STATE/clickhouse"
    export CH_S3_ENDPOINT="https://$BUCKET.s3.$AWS_REGION.amazonaws.com/$S3_ROOT/$LABEL/clickhouse/"
    export CH_QUERY_SETTINGS="--max_threads=32"
    # The published column asked the queries of serenedb/searchbench#17, which the adapter keeps
    # beside its default file.
    ROUND_QUERIES=queries-pr17.sql ;;
  duckdb)
    dir=duckdb-parquet
    export DUCKDB_THREADS=16 DUCKDB_MEMORY_LIMIT=48GB DUCKDB_SORT_BY="ServiceName, Timestamp" DUCKDB_SORT_ROW_GROUP_SIZE=122880
    export DUCKDB_SORT_FROM="$DATA_ROOT/$DATASET/part_000.parquet"
    export DUCKDB_PARQUET_PATH="s3://$BUCKET/$S3_ROOT/$LABEL/duckdb/$DATASET/part_000.parquet"
    export DUCKDB_STATE_DIR="$STATE/dk" DUCKDB_HTTP_STATS_LOG="$STATE/duckdb-http-stats.jsonl"
    # benchmark.sh skips the download when DUCKDB_PARQUET_PATH is set: fetch the file to sort first.
    [[ -f "$DUCKDB_SORT_FROM" ]] || SEARCHBENCH_DATA_DIR="$DATA_ROOT/$DATASET" bash "$SEARCHBENCH_DIR/lib/download-otel-logs"
    export SEARCHBENCH_PYTHON="${DUCKDB_BASE_PYTHON:-python3.12}" ;;   # ./install makes its venv from this (3.10 or later)
  opensearch)
    dir=opensearch
    export OS_IMAGE="opensearchproject/opensearch:3.8.0" OS_STORAGE=s3 OS_S3_BUCKET="$BUCKET" OS_S3_BASE_PATH="$S3_ROOT/$LABEL/opensearch"
    export OS_MAPPING=lean OS_SHARDS=16 OS_FORCE_MERGE_SEGMENTS=1 OS_CONTAINER="hippo-os-$LABEL" OS_DATA_DIR="$STATE/os-data"
    export SEARCHBENCH_PYTHON="${OS_PYTHON:-python3}" ;;
  quickwit)
    # Open-source Quickwit 0.9.3 in SearchBench's Quickwit adapter (its datadog-byoc directory, whose
    # own default is another image: QW_IMAGE below is not optional) with the settings of the published
    # Datadog BYOC column (runs/hippo-20261105/extra/datadog-byoc-c30/run.sh). The checkout needs patch
    # 0005: 0.9.3 does not know the adapter's docs_clustering setting. It does not read
    # QW_ENABLE_IN_MEMORY_INDEXING either: that one is set as published and changes nothing.
    dir=datadog-byoc
    ! grep -q '^docs_clustering:' "$SEARCHBENCH_DIR/$dir/config/quickwit_s3.yaml" || { echo "apply patch 0005 to $SEARCHBENCH_DIR first" >&2; exit 1; }
    export QW_IMAGE="quickwit/quickwit@sha256:7c3f5061ea7c00921205c295833f152871d057ec1a9e4c9b1d36131dacc420bd" QW_EXTRA_ENV= QW_ENGINE_NAME=Quickwit
    export QW_STORAGE=s3 QW_S3_ROOT="s3://$BUCKET/$S3_ROOT/$LABEL/quickwit" QW_CONTAINER="hippo-qw-$LABEL" QW_DATA_DIR="$STATE/qw-load"
    export QW_ENABLE_IN_MEMORY_INDEXING=true QW_INGEST=http SEARCHBENCH_LOAD_CLIENT=rust SEARCHBENCH_LOAD_PROCESSES=16
    export QW_MIN_SHARDS=48 QW_SHARD_THROUGHPUT_LIMIT=20mb QW_COMMIT_TIMEOUT_SECS=30 QW_SPLIT_NUM_DOCS=10000000 QW_MERGE_POLICY=stable_log
    export QW_VALIDATE_DOCS=off QW_INGEST_QUEUE_MEMORY=32GiB QW_INGEST_QUEUE_DISK=80GiB
    export SEARCHBENCH_PYTHON="${QW_PYTHON:-python3}" ;;   # needs pyarrow, orjson and requests
  *) echo "engine must be clickhouse, duckdb, opensearch or quickwit" >&2; exit 1 ;;
esac
cd "$SEARCHBENCH_DIR/$dir"
env | grep -E '^(SEARCHBENCH_|CH_|DUCKDB_|OS_|QW_|AWS_REGION|EXPECTED_ROWS)' | sort > "$STATE/environment.txt"
echo "ROUND_QUERIES=${ROUND_QUERIES:-adapter default}" >> "$STATE/environment.txt"
# The load, with no query asked of it: an empty query file. SKIP_LOAD=yes asks a table this label
# loaded before again (its load record and local state must still be there).
if [[ "${SKIP_LOAD:-no}" != yes ]]; then
    : > "$STATE/no-queries"
    SEARCHBENCH_QUERIES="$STATE/no-queries" bash ./benchmark.sh --index --version "$LABEL" > "$STATE/load.log" 2>&1
fi
[[ -z "${ROUND_QUERIES:-}" ]] || export SEARCHBENCH_QUERIES="$ROUND_QUERIES"
if [[ "$ENGINE" == quickwit ]]; then
    # As the published rounds: a searcher and a metastore on an empty local directory, the marker in it
    # being what makes the adapter start those two services only, and none of the load's node settings.
    "$SEARCHBENCH_DIR/$dir/stop"
    export QW_DATA_DIR="$STATE/qw-asked"; mkdir -p "$QW_DATA_DIR"; touch "$QW_DATA_DIR/.searchbench-loaded"
    unset QW_MIN_SHARDS QW_SHARD_THROUGHPUT_LIMIT QW_COMMIT_TIMEOUT_SECS QW_SPLIT_NUM_DOCS QW_MERGE_POLICY QW_VALIDATE_DOCS QW_INGEST_QUEUE_MEMORY QW_INGEST_QUEUE_DISK
fi
for round in $(seq 1 "$ROUNDS"); do
    [[ "$ENGINE" != quickwit ]] || export SEARCHBENCH_QW_METRICS_LOG="$STATE/round-$round-metrics.jsonl"
    SEARCHBENCH_BUILD="$LABEL" SEARCHBENCH_RESULTS="$STATE/round-$round.json" \
        bash ./benchmark.sh --version "$LABEL-r$round" > "$STATE/round-$round.log" 2>&1
done
echo "HIPPODROME-DONE $ENGINE $LABEL: $STATE/round-*.json"
