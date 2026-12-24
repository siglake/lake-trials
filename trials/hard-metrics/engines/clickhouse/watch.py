#!/usr/bin/env python3
"""watch.py: what ClickHouse holds while it is loaded through the collector, until its tables are at rest.

    watch.py --expected POINTS --sender-done FILE --out load.json [--quiet 180] [--url http://127.0.0.1:8123]
             [--collector http://127.0.0.1:8888/metrics] [--timeline FILE]

Started just before the sender. Once a second it asks ClickHouse for the rows
and bytes of the active parts of the exporter's tables and for the merges
under way, and writes a line of the timeline. It writes into load.json, in
seconds since it started:

  visible_seconds   the first look at which the tables held every point sent
                    (their active parts' rows; an asynchronous insert is in a
                    part when it has been flushed). The points are then where
                    the timed requests read them: on the S3 disk.
  settled_seconds   when no merge had been under way and the set of active
                    parts had not changed for --quiet seconds, that wait
                    included.

FILE of --sender-done is made by load.sh when the sender has returned. If the
tables have stopped growing for five minutes after that, short of the points
sent or past them, the watch says so (`rows_short_or_over`) and goes on to
wait for rest: the record then shows what was lost or doubled.
"""
import argparse
import json
import os
import time
import urllib.request

PARTS = ("SELECT table, count() AS parts, sum(rows) AS rows, sum(bytes_on_disk) AS bytes, sum(data_compressed_bytes) AS compressed, "
         "sum(data_uncompressed_bytes) AS uncompressed, sum(cityHash64(name)) AS signature "
         "FROM system.parts WHERE active AND database = 'default' AND table LIKE 'otel_metrics_%' GROUP BY table ORDER BY table")


def ask(url, sql):
    req = urllib.request.Request(url + "/?default_format=JSON&output_format_json_quote_64bit_integers=0", data=sql.encode(), method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=60).read())["data"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--expected", type=int, required=True)
    ap.add_argument("--sender-done", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--quiet", type=float, default=180.0)
    ap.add_argument("--url", default="http://127.0.0.1:8123")
    ap.add_argument("--collector", default="http://127.0.0.1:8888/metrics")
    ap.add_argument("--timeline")
    args = ap.parse_args()
    began, started = time.time(), time.perf_counter()
    visible = sender = stalled = None
    last_rows, rows_since = -1, started
    rest, rest_since = None, None
    timeline = open(args.timeline, "w") if args.timeline else None
    while True:
        now = time.perf_counter()
        try:
            parts = ask(args.url, PARTS)
            merges = ask(args.url, "SELECT count() AS n FROM system.merges")[0]["n"]
        except Exception as e:   # the server is busy or away for a moment: no rest is counted
            rest = None
            time.sleep(1)
            continue
        rows = sum(p["rows"] for p in parts)
        at = now - started
        if sender is None and os.path.exists(args.sender_done):
            sender = at
        if rows != last_rows:
            last_rows, rows_since = rows, now
        if visible is None and rows == args.expected:
            visible = at
        if sender is not None and visible is None and stalled is None and now - rows_since >= 300:
            stalled = at
        signature = (merges, tuple((p["table"], p["parts"], p["signature"]) for p in parts))
        if merges == 0 and (visible is not None or stalled is not None):
            if rest != signature:
                rest, rest_since = signature, now
        else:
            rest = None
        if timeline:
            timeline.write(json.dumps(dict(t=round(at, 1), rows=rows, parts=sum(p["parts"] for p in parts), merges=merges)) + "\n")
            timeline.flush()
        if rest is not None and now - rest_since >= args.quiet and sender is not None:
            break
        time.sleep(max(0.0, 1.0 - (time.perf_counter() - now)))
    settled = time.perf_counter() - started
    try:
        said = urllib.request.urlopen(args.collector, timeout=10).read().decode()
        collector = {}
        for line in said.splitlines():
            if line.startswith("otelcol_") and any(k in line for k in ("metric_points", "queue_size", "queue_capacity", "process_memory_rss", "process_cpu_seconds",
                                                                         "process_runtime_total_sys_memory")):
                name, value = line.rsplit(" ", 1)
                collector[name.split("{")[0]] = collector.get(name.split("{")[0], 0.0) + float(value)
    except Exception as e:
        collector = {"not_read": repr(e)[:200]}
    out = dict(engine="clickhouse", started_unix=began, sender_seconds=sender, visible_seconds=visible, settled_seconds=settled, quiet_seconds=args.quiet,
               expected_rows=args.expected, rows=last_rows, rows_short_or_over=None if last_rows == args.expected else last_rows - args.expected,
               stopped_growing_at_seconds=stalled, tables=parts, collector=collector)
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1)
    print("WATCH-DONE", json.dumps({k: v for k, v in out.items() if k not in ("tables", "collector")}))


if __name__ == "__main__":
    main()
