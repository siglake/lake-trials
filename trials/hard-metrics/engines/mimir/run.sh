#!/usr/bin/env bash
# run.sh: Grafana Mimir's official image in Docker, one process, on the host's
# network, its own directory on the machine and its blocks where MM_BACKEND says.
#
#   MM_IMAGE       the image, by digest
#   MM_DIR         Mimir's directory on the machine (new): the ingester's TSDB and its log, the store-gateway's and the compactor's files
#   MM_BACKEND     s3, or filesystem for a trial with the blocks under MM_DIR
#   MM_S3_BUCKET   the bucket, MM_S3_REGION its region, MM_PREFIX the prefix under which the blocks go
#                  (letters and digits only: Mimir refuses any other)
#   MM_CONFIG      another configuration file than mimir.yaml, for a trial that says so
#   MM_FLAGS       flags after the configuration file's, which they overrule, for a trial that says so
#   MM_NAME        the container's name (default hm-mimir)
#
# S3 is reached with whatever credentials the machine itself has (an instance
# role here): the configuration names none. The container runs as the user
# who starts it, with MM_DIR as its working directory: the files Mimir keeps
# at paths relative to that (its activity log, the ruler's) are there too.
set -euo pipefail
: "${MM_IMAGE:?}" "${MM_DIR:?}" "${MM_BACKEND:?}"
HERE="$(cd "$(dirname "$0")" && pwd)"
NAME="${MM_NAME:-hm-mimir}"
[[ ! -e "$MM_DIR" ]] || { echo "$MM_DIR exists: a load takes a new directory" >&2; exit 1; }
mkdir -p "$MM_DIR"
docker run -d --name "$NAME" --network host --user "$(id -u):$(id -g)" --ulimit nofile=65536:65536 -w /mimir \
    -v "$MM_DIR:/mimir" -v "${MM_CONFIG:-$HERE/mimir.yaml}:/etc/mimir/mimir.yaml:ro" \
    -e "MM_BACKEND=$MM_BACKEND" -e "MM_S3_BUCKET=${MM_S3_BUCKET:-}" -e "MM_S3_REGION=${MM_S3_REGION:-}" -e "MM_PREFIX=${MM_PREFIX:-}" \
    "$MM_IMAGE" -config.file=/etc/mimir/mimir.yaml -config.expand-env=true ${MM_FLAGS:-} > /dev/null
for _ in $(seq 1 600); do
    [[ "$(curl -s -o /dev/null -w '%{http_code}' -m 2 http://127.0.0.1:9009/ready)" == 200 ]] && break
    [[ "$(docker inspect --format '{{.State.Running}}' "$NAME")" == true ]] || { docker logs --tail 20 "$NAME" >&2; exit 1; }
    sleep 0.5
done
curl -s -m 5 http://127.0.0.1:9009/ready; echo
curl -s -m 5 http://127.0.0.1:9009/api/v1/status/buildinfo; echo
