#!/usr/bin/env bash
# Start Mimir again; questions.py timed then waits until it says it is ready and answers a query.
docker start "${MM_NAME:-hm-mimir}" > /dev/null
