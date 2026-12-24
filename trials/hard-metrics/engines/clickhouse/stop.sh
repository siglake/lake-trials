#!/usr/bin/env bash
# Stop ClickHouse and drop the host's page cache: what questions.py timed runs before each question.
docker stop -t 120 "${CH_NAME:-hm-clickhouse}" > /dev/null
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
