#!/usr/bin/env bash
# Fetch SearchBench, the harness the Hippodrome figures were published with, at
# the commit our runs used, and apply the few changes this tree needs.
#
#   fetch.sh <directory to create> [patch ...]
#
# With no patch named, the three that only make a run possible outside the
# publisher's own bucket and region are applied (0001 to 0003). The fourth,
# the Quickwit adapter's timestamps kept to the microsecond, changes what is
# stored and is applied only when named (see ../README.md), and so is the fifth,
# which takes out of the adapter a setting that Quickwit 0.9.3 does not have.
#
# SearchBench is Apache-2.0 (LICENSE and NOTICE in the checkout). Nothing of it
# is copied into this repository: it is fetched, and our changes are patches.
set -euo pipefail
DEST=${1:?directory to create}; shift || true
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO=${SEARCHBENCH_REPO:-https://github.com/quickwit-oss/searchbench.git}
COMMIT=1c980fe76da93132c3010d974e5746df7d276b10
[[ ! -e "$DEST" ]] || { echo "$DEST exists: fetch into a new directory" >&2; exit 1; }
git clone --quiet "$REPO" "$DEST"
git -C "$DEST" -c advice.detachedHead=false checkout --quiet "$COMMIT"
[[ "$(git -C "$DEST" rev-parse HEAD)" == "$COMMIT" ]]
if (( $# == 0 )); then
    set -- 0001-clickhouse-s3-region-and-prefix-guard.patch 0002-opensearch-s3-prefix-guard.patch \
           0003-quickwit-adapter-s3-prefix-guard.patch
fi
for patch in "$@"; do
    git -C "$DEST" apply "$HERE/patches/$patch"
    echo "applied $patch"
done
echo "SearchBench $COMMIT in $DEST"
