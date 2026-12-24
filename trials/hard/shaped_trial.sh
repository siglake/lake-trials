#!/usr/bin/env bash
# The shaped set on a table that load.sh loaded: ClickHouse, DuckDB, OpenSearch or
# Quickwit, set up as for the sixteen (env.sh).
#
#   BUCKET=... SEARCHBENCH_DIR=... shaped_trial.sh <engine> <label> <corpus dir> answers
#   BUCKET=... SEARCHBENCH_DIR=... shaped_trial.sh <engine> <label> <corpus dir> timed
#   BUCKET=... SEARCHBENCH_DIR=... shaped_trial.sh <engine> <label> <corpus dir> record --words "..." [--note "..."]...
#
# answers  every question once on the running engine, each answer set beside both
#          truths (words of any script, ASCII words). Nothing is timed.
#          $RUNS/<label>/shaped-answers/answers.json
# timed    the hard corpus's rule for every question `answers` could ask: the
#          engine stopped, the page cache dropped, started and ready, one cold
#          request and five warm, three rounds. The statuses are set by the truth
#          TRUTH names (any, the default, or ascii); the kept answers are then
#          compared with the other truth too.  $RUNS/<label>/shaped
# record   the record of the timed run, with the table's load.
#          $RUNS/<label>/shaped-record.json
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export ENGINE=${1:?engine} LABEL=${2:?label}
CORPUS_DIR=${3:?corpus dir}; MODE=${4:?answers, timed or record}
shift 4
export CORPUS="$CORPUS_DIR/parts"
source "$HERE/env.sh"
PY=${ENGINE_PYTHON:-${PYTHON:-python3}}
ROWS=$($PY -c 'import json,sys; print(json.load(open(sys.argv[1]))["rows"])' "$CORPUS_DIR/oracle.json")
case "$ROWS" in
    10000000) size=10m ;; 1000000000) size=1b ;; 10000000000) size=10b ;;
    *) echo "no truth for a corpus of $ROWS rows" >&2; exit 2 ;;
esac
ANY="$HERE/shaped/truth-$size.json.gz"; ASCII="$HERE/shaped/truth-$size-ascii-words.json.gz"
case "${TRUTH:-any}" in
    any)   first="$ANY";   other="$ASCII" ;;
    ascii) first="$ASCII"; other="$ANY" ;;
    *) echo "TRUTH is any or ascii" >&2; exit 2 ;;
esac
ANSWERS="$TRIAL_DIR/shaped-answers"; TIMED="$TRIAL_DIR/shaped"

case "$MODE" in
answers)
    $PY "$HERE/shaped.py" answers --engine "$ENGINE" --truth "$ANY" --truth-ascii "$ASCII" --out "$ANSWERS"
    ;;
timed)
    ids=$($PY -c 'import json,sys; print(",".join(r["id"] for r in json.load(open(sys.argv[1]))["results"] if r["status"] != "unsupported"))' "$ANSWERS/answers.json")
    $PY "$HERE/shaped.py" timed --engine "$ENGINE" --truth "$first" --ids "$ids" --out "$TIMED" ${QW_CONTAINER:+--container "$QW_CONTAINER"}
    $PY "$HERE/shaped.py" judge --timed "$TIMED" --truth "$other" --field equal_to_other_truth
    ;;
record)
    version=$($PY -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"].lstrip("v"))' "$TIMED/about.json")
    setup="the table set up by SearchBench's $ENGINE adapter at commit 1c980fe with the settings of its published Hippodrome run, loaded with the hard corpus"
    same="the same adapter, version, settings and machine type"
    case "$ENGINE" in
        clickhouse) shown="ClickHouse $version" ;;
        duckdb)     shown="DuckDB $version over Parquet" ;;
        opensearch) shown="OpenSearch $version" ;;
        quickwit)
            shown="Quickwit $version"
            setup="the official release image of open-source Quickwit $version, set up by trials/hard/quickwit.py from the files of SearchBench's Quickwit adapter (its datadog-byoc directory) at commit 1c980fe, loaded with the hard corpus"
            same="the same version, settings and machine type" ;;
    esac
    $PY "$HERE/shaped.py" record --timed "$TIMED" --answers "$ANSWERS/answers.json" --load "$TRIAL_DIR/load.json" \
        --engine-name "$shown" --rows "$ROWS" --machine "${MACHINE:-$(cat /sys/devices/virtual/dmi/id/product_name 2>/dev/null || echo unknown)}" \
        --source "siglake-benchmarks trials/hard/shaped.py timed (run $LABEL, $(date -u +%Y-%m-%d)): the hard corpus's second question set on $setup" \
        --table "loaded for this set as the table of hard-$size-$ENGINE.json was (run $LABEL): $same" \
        --other-truth equal_to_other_truth "$@" -o "$TRIAL_DIR/shaped-record.json"
    ;;
*) echo "answers, timed or record" >&2; exit 2 ;;
esac
echo "SHAPED-${MODE^^}-DONE $ENGINE $LABEL"
