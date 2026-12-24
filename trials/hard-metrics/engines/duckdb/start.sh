#!/usr/bin/env bash
# Start the worker on the table; questions.py timed then waits for /readyz.
#   DUCKDB_TABLE   s3://BUCKET/PREFIX/points.parquet, what serve.py load wrote
#   DUCKDB_PYTHON  the Python that has requirements.txt (default python3)
#   DUCKDB_SERVE   more arguments for serve.py serve, e.g. "--data-cache true"
#   DUCKDB_LOG     where the worker's own output goes (default /dev/null)
: "${DUCKDB_TABLE:?}"
HERE="$(cd "$(dirname "$0")" && pwd)"
nohup "${DUCKDB_PYTHON:-python3}" -I "$HERE/serve.py" serve --from "$DUCKDB_TABLE" ${DUCKDB_SERVE:-} >> "${DUCKDB_LOG:-/dev/null}" 2>&1 &
