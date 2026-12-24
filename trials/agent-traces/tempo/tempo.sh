#!/usr/bin/env bash
# The Tempo of a load: one container, one process, for tempo_load.sh and for questions.py timed --engine tempo.
#   tempo.sh run <label> <S3 prefix, as s3://BUCKET/PREFIX> <work directory>    make the container and start it
#   tempo.sh start <label> [pid file]      tempo.sh stop <label>                the same container again
#
# TEMPO_IMAGE  the image (default: the release this was run with, by digest)
# TEMPO_CONFIG another tempo.yaml than the one beside this script
# AWS_REGION   (default us-west-2)
#
# The container is on the host's network, runs as the calling user and keeps /var/tempo (the
# live-store's write-ahead log and blocks, the scheduler's work file) in <work directory>/tempo.
# run copies the configuration to <work directory>/tempo.yaml and the container reads that copy, at
# every start. It finds the machine's role for S3 by itself. run and start wait until /ready answers
# 200 and write the process's pid (run to <work directory>/tempo.pid, start to the file named).
set -uo pipefail
VERB="$1"; NAME="tp-tempo-$2"
HERE="$(cd "$(dirname "$0")" && pwd)"
IMAGE="${TEMPO_IMAGE:-grafana/tempo:3.1.2@sha256:9864b014568ad47fb5e8aab0a7b177c93fd4c0de73d80b2d7375a17cf0b0a731}"
ready() {
  for _ in $(seq 480); do
    [[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3200/ready)" == 200 ]] && return 0
    sleep 0.25
  done
  echo "Tempo was not ready in 120 s: docker logs $NAME" >&2; return 1
}
case "$VERB" in
  run)
    STORE="${3#s3://}"; WORK="$4"
    mkdir -p "$WORK/tempo"
    cp "${TEMPO_CONFIG:-$HERE/tempo.yaml}" "$WORK/tempo.yaml" || exit 1
    docker run -d --name "$NAME" --network host --user "$(id -u):$(id -g)" --ulimit nofile=262144:262144 \
      -v "$WORK/tempo:/var/tempo" -v "$WORK/tempo.yaml:/etc/tempo.yaml:ro" \
      -e "TEMPO_S3_BUCKET=${STORE%%/*}" -e "TEMPO_S3_PREFIX=${STORE#*/}" -e "TEMPO_S3_REGION=${AWS_REGION:-us-west-2}" \
      "$IMAGE" -target=all -config.file=/etc/tempo.yaml -config.expand-env=true >/dev/null || exit 1
    ready && docker inspect -f '{{.State.Pid}}' "$NAME" >"$WORK/tempo.pid" ;;
  start)
    docker start "$NAME" >/dev/null || exit 1
    ready || exit 1
    [[ -z "${3:-}" ]] || docker inspect -f '{{.State.Pid}}' "$NAME" >"$3" ;;
  stop) docker stop --time 120 "$NAME" >/dev/null ;;
  *) echo "run, start or stop" >&2; exit 1 ;;
esac
