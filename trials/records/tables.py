#!/usr/bin/env python3
"""Print the tables of README.md from the record files beside this script.

    python3 tables.py hard-1b-clickhouse.json hard-1b-duckdb.json hard-1b-opensearch.json
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def num(value, digits=1):
    return "" if value is None else f"{value:,.{digits}f}"


def main():
    records = []
    for name in sys.argv[1:]:
        with open(os.path.join(HERE, name)) as f:
            records.append(json.load(f))
    print("| | " + " | ".join(r["engine"] for r in records) + " |")
    print("| --- | " + " | ".join("---:" for _ in records) + " |")
    rows = [
        ("Every row searchable from S3 (s)", lambda l: num(l["visible_seconds"])),
        ("Rows a second until then", lambda l: f"{l['rows_per_second']:,}"),
        ("MiB a second of input Parquet until then", lambda l: num(l["mib_per_second"])),
        ("Settled, the quiet wait included (s)", lambda l: num(l["settled_seconds"])),
        ("The quiet wait (s)", lambda l: num(l["quiet_seconds"], 0)),
        ("Live table", lambda l: f"{l['live_splits']:,} {l['live_unit'] if l['live_splits'] != 1 else l['live_unit'].rstrip('s')}"),
        ("Live bytes, the engine's count", lambda l: f"{l['live_bytes']:,}"),
        ("Bytes under the prefix after the load", lambda l: "not listed" if l.get("physical_listed") else f"{l['physical_bytes_including_history']:,}"),
        ("Bytes under the prefix after the timed run", lambda l: f"{l['s3_bytes_after_queries']:,}" if "s3_bytes_after_queries" in l else "not listed"),
    ]
    for label, cell in rows:
        print(f"| {label} | " + " | ".join(cell(r["load"]) for r in records) + " |")
    print()
    head = ["", "Operation"]
    for r in records:
        short = r["engine"].split()[0]
        head += [f"{short} cold ms", f"{short} warm ms", f"{short} cold GETs"]
    print("| " + " | ".join(head) + " |")
    print("| --- | --- | " + " | ".join("---:" for _ in head[2:]) + " |")
    for i, first in enumerate(records[0]["queries"]):
        cells = [first["id"], f"`{first['name']}`"]
        for r in records:
            q = r["queries"][i]
            if q["status"] == "passed":
                cells += [num(q["cold_ms"]), num(q["warm_ms"]), f"{q['cold_gets']:,}" if "cold_gets" in q else ""]
            elif q["status"] == "unsupported":
                cells += ["not asked", "", ""]
            else:
                detail = ", ".join(f"{n} {s}" for s, n in sorted(q.get("statuses", {}).items()))
                cells += [f"no figure ({detail})", "", ""]
        print("| " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
