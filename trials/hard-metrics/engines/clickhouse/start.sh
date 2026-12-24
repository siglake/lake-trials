#!/usr/bin/env bash
# Start ClickHouse again; questions.py timed then waits until it answers SELECT 1.
docker start "${CH_NAME:-hm-clickhouse}" > /dev/null
