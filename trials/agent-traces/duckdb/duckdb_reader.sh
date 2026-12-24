#!/usr/bin/env bash
# The DuckDB worker on a tier's Parquet files, for questions.py timed --engine duckdb.
#   duckdb_reader.sh start <table, as s3://bucket/prefix/traces> <work directory>
#   duckdb_reader.sh stop <work directory>
# PYTHON is a Python with the duckdb of requirements.txt (default: python3).
# It listens on 127.0.0.1:7281; its pid is kept in <work directory>/reader.pid.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
case "${1:?start or stop}" in
  start)
    TABLE="$2"; WORK="$3"
    mkdir -p "$WORK"
    nohup "${PYTHON:-python3}" "$HERE/duckdb_worker.py" --table "$TABLE" --work "$WORK" --listen 127.0.0.1:7281 \
      >>"$WORK/reader.log" 2>&1 < /dev/null &
    echo $! >"$WORK/reader.pid"
    ;;
  stop)
    WORK="$2"
    [[ -s "$WORK/reader.pid" ]] || exit 0
    PID="$(cat "$WORK/reader.pid")"
    kill -TERM "$PID" 2>/dev/null
    for _ in $(seq 100); do kill -0 "$PID" 2>/dev/null || break; sleep 0.05; done
    kill -KILL "$PID" 2>/dev/null
    while kill -0 "$PID" 2>/dev/null; do sleep 0.05; done
    : >"$WORK/reader.pid"
    ;;
  *) echo "start or stop" >&2; exit 2 ;;
esac
