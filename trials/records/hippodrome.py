#!/usr/bin/env python3
"""Print what the Hippodrome rounds beside this script hold.

    python3 hippodrome.py clickhouse duckdb opensearch quickwit

Reads hippodrome-1b-<engine>-round-N.json: SearchBench's own result files, one
a round, as `hippodrome/run.sh` left them. A query's three tries are its cold
try and two hot ones, in seconds; a try with no answer in 60 seconds is null.
"""
import glob
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    print("| Engine | Load (s) | Bytes on S3 | Units | Round | Cold tries answered | All three tries answered | Median cold (s) | Median of the faster hot try (s) |")
    print("| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |")
    for engine in sys.argv[1:]:
        names = sorted(glob.glob(os.path.join(HERE, f"hippodrome-1b-{engine}-round-*.json")))
        if not names:
            print(f"| {engine} | no round here | | | | | | | |")
            continue
        for name in names:
            with open(name) as f:
                d = json.load(f)
            tries = d["result"]
            cold = [t[0] for t in tries if t[0] is not None]
            whole = [t for t in tries if all(v is not None for v in t)]
            units = d.get("storage_units") or {}
            print(f"| {d['system'].split(' (')[0]} {d['version'].lstrip('v').split(' (')[0]} | {d['load_time']:,.1f} | {d['data_size']:,} | "
                  f"{units.get('count', '')} {units.get('unit', '')} | {name.rsplit('-', 1)[1].split('.')[0]} | "
                  f"{len(cold)} of {len(tries)} | {len(whole)} of {len(tries)} | "
                  f"{statistics.median(cold):.3f} | {statistics.median(min(t[1:]) for t in whole):.3f} |")


if __name__ == "__main__":
    main()
