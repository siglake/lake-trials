#!/usr/bin/env bash
# run.sh: ClickHouse's official image in Docker, on the host's network, its data
# directory on the machine and its tables' parts on S3 (storage_s3.xml), then
# the exporter's metric tables (tables.py).
#
#   CH_S3_ENDPOINT  https://BUCKET.s3.REGION.amazonaws.com/PREFIX/   where the parts go
#   CH_S3_REGION    the bucket's region
#   CH_IMAGE        the image, by digest
#   CH_DIR          the data directory on the machine (new)
#   CH_NAME         the container's name (default hm-clickhouse)
#   CH_POLICY       the tables' storage policy (default s3_main; `default` is the machine's own disk)
set -euo pipefail
: "${CH_S3_ENDPOINT:?}" "${CH_S3_REGION:?}" "${CH_IMAGE:?}" "${CH_DIR:?}"
HERE="$(cd "$(dirname "$0")" && pwd)"
NAME="${CH_NAME:-hm-clickhouse}"
[[ ! -e "$CH_DIR" ]] || { echo "$CH_DIR exists: a table takes a new directory" >&2; exit 1; }
mkdir -p "$CH_DIR/data" "$CH_DIR/logs"
docker run -d --name "$NAME" --network host --user "$(id -u):$(id -g)" \
    -e CLICKHOUSE_RUN_AS_ROOT=0 -e CLICKHOUSE_SKIP_USER_SETUP=1 --ulimit nofile=262144:262144 \
    -v "$CH_DIR/data:/var/lib/clickhouse" -v "$CH_DIR/logs:/var/log/clickhouse-server" \
    -v "$HERE/storage_s3.xml:/etc/clickhouse-server/config.d/storage_s3.xml:ro" \
    -e "CH_S3_ENDPOINT=$CH_S3_ENDPOINT" -e "CH_S3_REGION=$CH_S3_REGION" "$CH_IMAGE" > /dev/null
for _ in $(seq 1 120); do
    curl -sf -o /dev/null http://127.0.0.1:8123/ping && curl -sf --data-binary 'SELECT 1' http://127.0.0.1:8123/ > /dev/null && break
    sleep 0.5
done
curl -sf --data-binary 'SELECT version()' http://127.0.0.1:8123/
python3 "$HERE/tables.py" --policy "${CH_POLICY:-s3_main}" --keep "$CH_DIR/tables.json"
