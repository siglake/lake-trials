# Source this: the environment of one engine, as its published Hippodrome run set it.
#
#   ENGINE=clickhouse LABEL=cmpc1b CORPUS=/data/corpus/hard1b/parts source env.sh
#
# ENGINE   clickhouse | duckdb | opensearch | quickwit
# LABEL    names the run: local state under $RUNS/$LABEL, objects under
#          s3://$BUCKET/$S3_ROOT/$LABEL/
# CORPUS   the directory of part_NNN.parquet files to load
# BUCKET, AWS_REGION, S3_ROOT (default runs), RUNS (default /data/runs),
# SEARCHBENCH_DIR (the checkout fetch.sh made), DATASET (default otel_logs_1b:
# it only picks the adapters' settle times; otel_logs_10m for the smoke table)
#
# The settings are those of the run set hippo-20261105 (SearchBench
# runs/hippo-20261105: m8gd.4xlarge, the table on S3), read from its recorded
# environments. Only the bucket, the region and the paths are ours. The run set
# has no column for Quickwit itself: its settings here are those of the published
# run of Datadog BYOC, a fork of Quickwit, by the same adapter
# (extra/datadog-byoc-c30/run.sh there), with a memory limit; quickwit.py says
# what else differs.
: "${ENGINE:?}" "${LABEL:?}" "${CORPUS:?}" "${BUCKET:?}" "${SEARCHBENCH_DIR:?}"
export AWS_REGION="${AWS_REGION:-us-west-2}" AWS_DEFAULT_REGION="${AWS_REGION:-us-west-2}"
S3_ROOT="${S3_ROOT:-runs}"; RUNS="${RUNS:-/data/runs}"
export SEARCHBENCH_DIR SEARCHBENCH_DATA_DIR="$CORPUS" SEARCHBENCH_DATASET="${DATASET:-otel_logs_1b}"
export SEARCHBENCH_S3_GUARD="$S3_ROOT/$LABEL/"
export TRIAL_DIR="$RUNS/$LABEL" TRIAL_S3="s3://$BUCKET/$S3_ROOT/$LABEL/$ENGINE/"
mkdir -p "$TRIAL_DIR"
case "$ENGINE" in
  clickhouse)
    export CH_BACKEND=docker CH_STORAGE=s3 CH_PHRASE_INDEX=on
    export CH_IMAGE="clickhouse/clickhouse-server:26.10.2.103@sha256:ec7bc702d862b9f7af6c604f0fa8f9688d62d10db44f0cd340bcdceaa25db2a8"
    export CH_ORDER_BY="(ServiceName, Timestamp)" CH_MAX_PART_BYTES=1825361101
    export CH_CONTAINER="trials-ch-$LABEL" CH_DATA_DIR="$TRIAL_DIR/clickhouse"
    export CH_S3_ENDPOINT="https://$BUCKET.s3.$AWS_REGION.amazonaws.com/$S3_ROOT/$LABEL/clickhouse/"
    export CH_QUERY_SETTINGS="--max_threads=32" CLICKHOUSE_BIN="$SEARCHBENCH_DIR/clickhouse/ch-exec"
    export SEARCHBENCH_LOAD_PHASES_FILE="$TRIAL_DIR/load-phases.json"
    ;;
  duckdb)
    export DUCKDB_THREADS=16 DUCKDB_MEMORY_LIMIT=48GB
    export DUCKDB_SORT_FROM="$CORPUS/part_*.parquet" DUCKDB_SORT_BY="ServiceName, Timestamp" DUCKDB_SORT_ROW_GROUP_SIZE=122880
    export DUCKDB_PARQUET_PATH="s3://$BUCKET/$S3_ROOT/$LABEL/duckdb/otel_logs/part_000.parquet"
    export DUCKDB_STATE_DIR="$TRIAL_DIR/dk" DUCKDB_HTTP_STATS_LOG="$TRIAL_DIR/duckdb-http-stats.jsonl"
    export SEARCHBENCH_PYTHON="${DUCKDB_BASE_PYTHON:-python3.12}"
    ;;
  opensearch)
    export OS_IMAGE="opensearchproject/opensearch:3.8.0"
    export OS_STORAGE=s3 OS_S3_BUCKET="$BUCKET" OS_S3_BASE_PATH="$S3_ROOT/$LABEL/opensearch"
    export OS_MAPPING=lean OS_SHARDS=16 OS_FORCE_MERGE_SEGMENTS=1
    export OS_CONTAINER="trials-os-$LABEL" OS_DATA_DIR="$TRIAL_DIR/os-data"
    export SEARCHBENCH_PYTHON="${OS_PYTHON:-python3}"
    ;;
  quickwit)
    # The official release image of 0.9.3 by its index's digest, set up by quickwit.py and not by the adapter's own scripts.
    export QW_IMAGE="quickwit/quickwit@sha256:7c3f5061ea7c00921205c295833f152871d057ec1a9e4c9b1d36131dacc420bd"
    export QW_CONTAINER="trials-qw-$LABEL" QW_DATA_DIR="$TRIAL_DIR/qwdata" QW_S3_ROOT="${TRIAL_S3%/}" QW_MEMORY=56g
    export QW_SHARD_THROUGHPUT_LIMIT=20mb QW_INGEST_QUEUE_DISK=80GiB
    export QW_MIN_SHARDS=48 QW_SPLIT_NUM_DOCS=10000000 QW_MERGE_POLICY=stable_log QW_COMMIT_TIMEOUT_SECS=30 QW_QUIET_SECONDS=180
    # A checkout of its own, which quickwit.py makes with the patch for microseconds; the loader is built in it, by the
    # adapter's build.sh, in the official image of Rust 1.98.0 on Debian 11, whose C library is older than the node's.
    export SEARCHBENCH_DIR="$TRIAL_DIR/searchbench"
    export QW_CLIENT_BUILD=docker QW_RUST_IMAGE="rust@sha256:4730e387a220a08a365c77da3096544dde214f9d796c16284d4be45438cad4a9"
    # The asker reads times with any number of decimals, which Python takes from 3.11 on.
    export ENGINE_PYTHON="${ENGINE_PYTHON:-python3.12}"
    ;;
  *) echo "ENGINE must be clickhouse, duckdb, opensearch or quickwit" >&2; return 1 ;;
esac
