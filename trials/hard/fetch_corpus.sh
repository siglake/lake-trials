#!/usr/bin/env bash
# Copy a corpus corpus.sh made from one place to another, and give the copy
# the names the adapters read.
#
#   fetch_corpus.sh <from: directory or s3://bucket/prefix> <to: directory or s3://bucket/prefix>
#
# Copies data/, receipts/, oracle.json and manifest.json. When the destination
# is a directory, <to>/parts/part_NNN.parquet are made as hard links.
set -euo pipefail
FROM=${1:?from}; TO=${2:?to}
aws s3 cp --recursive --only-show-errors "${FROM%/}/" "${TO%/}/" --exclude 'scratch/*' --exclude 'parts/*'
if [[ "$TO" != s3://* ]]; then
    mkdir -p "$TO/parts"; n=0
    for f in "$TO"/data/part-*.parquet; do
        ln -f "$f" "$TO/parts/$(printf 'part_%03d.parquet' "$n")"; n=$((n + 1))
    done
    echo "FETCH-DONE files=$n bytes=$(du -sb "$TO/data" | cut -f1)"
else
    echo "COPY-DONE"
fi
