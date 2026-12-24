#!/usr/bin/env bash
# Make the hard corpus (the 90-day log workload) with the benchmark's own generator,
# together with the answers its oracle counts from the finished Parquet.
#
#   corpus.sh <out dir> <rows> <shard rows> [workers]
#
#   corpus.sh /data/corpus/hard10m     10000000  1000000  10    # the smoke table
#   corpus.sh /data/corpus/hard1b    1000000000 10000000  12    # hard 1B (100 files)
#   corpus.sh /data/corpus/hard10b  10000000000 10000000  12    # hard 10B (1,000 files)
#
# SOURCE  the public Hippodrome file (part_000.parquet of the TextBench bucket,
#         40,991,166,725 bytes; the generator refuses any other SHA-256)
# PYTHON  a Python with duckdb 1.5.5 and pyarrow 25.0.1: the generator's hashes
#         are those of that DuckDB, so another version makes another corpus
#
# Writes <out>/data/part-NNNNNN.parquet with a receipt each, <out>/oracle.json
# (the sixteen answers), <out>/manifest.json, and <out>/parts/part_NNN.parquet:
# the same files under the names the SearchBench adapters read (hard links).
set -euo pipefail
OUT=${1:?out dir}; ROWS=${2:?rows}; SHARD=${3:?shard rows}; WORKERS=${4:-8}
: "${SOURCE:?SOURCE=<path of the Hippodrome part_000.parquet>}"
: "${PYTHON:=python3}"
HERE="$(cd "$(dirname "$0")" && pwd)"
GEN="$HERE/../../bench/hippodrome_stress"
mkdir -p "$OUT/scratch" "$OUT/parts"
t0=$(date +%s)
"$PYTHON" "$GEN/scale_corpus.py" generate --source "$SOURCE" --dest "$OUT" --scratch "$OUT/scratch" \
    --rows "$ROWS" --shard-rows "$SHARD" --workers "$WORKERS"
"$PYTHON" "$GEN/scale_corpus.py" finish --dest "$OUT" --scratch "$OUT/scratch" --rows "$ROWS" --shard-rows "$SHARD"
n=0
for f in "$OUT"/data/part-*.parquet; do
    ln -f "$f" "$OUT/parts/$(printf 'part_%03d.parquet' "$n")"; n=$((n + 1))
done
bytes=$(du -sb "$OUT/data" | cut -f1)
echo "CORPUS-DONE rows=$ROWS files=$n bytes=$bytes seconds=$(( $(date +%s) - t0 ))"
