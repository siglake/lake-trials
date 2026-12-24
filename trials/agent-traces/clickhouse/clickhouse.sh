#!/usr/bin/env bash
# The ClickHouse server of a load, for questions.py timed --engine clickhouse.
#   clickhouse.sh start <label>      clickhouse.sh stop <label>
#
# The container is the one clickhouse_load.sh made: tc-ch-<label>.
#
# start leaves the server with its merges stopped: SYSTEM STOP MERGES, which a restart forgets and
# which is therefore said again after every start. The table is then asked as clickhouse_load.sh and
# clickhouse_old_parts.sh left it, the same in every round. Left alone the server merges parts again
# from time to time, long after a load, and a restart in the middle of such a merge begins it anew.
# (The adapter the hard log test loads ClickHouse with has the same switch and leaves it off: there
# the parts are capped in size and stay as they settle.)
set -uo pipefail
VERB="$1"; NAME="tc-ch-$2"
case "$VERB" in
  start)
    docker start "$NAME" >/dev/null || exit 1
    for _ in $(seq 240); do curl -s -o /dev/null "http://127.0.0.1:8123/ping" && break; sleep 0.25; done
    for table in otel_traces otel_traces_trace_id_ts; do
      curl -sS --fail-with-body "http://127.0.0.1:8123/" --data-binary "system stop merges otel.$table" || exit 1
    done ;;
  stop) docker stop --time 30 "$NAME" >/dev/null ;;
  *) echo "start or stop" >&2; exit 1 ;;
esac
