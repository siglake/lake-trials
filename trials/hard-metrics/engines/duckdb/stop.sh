#!/usr/bin/env bash
# Stop the worker and drop the host's page cache: what questions.py timed runs before each question.
pkill -f '[s]erve.py serve' || true
while pgrep -f '[s]erve.py serve' > /dev/null; do sleep 0.05; done
sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'
