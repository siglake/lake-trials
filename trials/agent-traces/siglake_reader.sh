#!/usr/bin/env bash
# A Siglake reader on a table of spans, on its defaults, for questions.py timed.
#   siglake_reader.sh start <table, as s3://bucket/prefix> <work directory>
#   siglake_reader.sh stop <work directory>
# SIGLAKE_QUERY is the reader's binary (default: siglake-query on the PATH),
# started as `siglake-query serve`: the way of the release 1.0.0. A build after
# it documents `siglake query`: READER_COMMAND="/path/to/siglake query" starts
# the reader as that instead, its words split at spaces.
# It listens on 127.0.0.1:7280; its pid is kept in <work directory>/reader.pid.
set -uo pipefail
case "${1:?start or stop}" in
  start)
    TABLE="$2"; WORK="$3"
    mkdir -p "$WORK"
    if [[ -n "${READER_COMMAND:-}" ]]; then read -r -a READER <<<"$READER_COMMAND"; else READER=("${SIGLAKE_QUERY:-siglake-query}" serve); fi
    nohup "${READER[@]}" --traces-table "traces=$TABLE" --listen 127.0.0.1:7280 \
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
