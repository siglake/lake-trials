#!/usr/bin/env bash
# Stop Mimir and drop the host's page cache: what questions.py timed runs before each question.
docker stop -t 600 "${MM_NAME:-hm-mimir}" > /dev/null
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
