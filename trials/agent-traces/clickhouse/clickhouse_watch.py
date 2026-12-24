#!/usr/bin/env python3
"""Watch a ClickHouse load of the agent-trace test and say when it is committed and when settled.

    clickhouse_watch.py --out FILE --sender FILE --collector-pid PID --container NAME [--quiet 180] [--url http://127.0.0.1:8123]

Once a second, a line of FILE: the rows of otel.otel_traces, its active parts and their bytes, the merges
and mutations under way, the resident memory of the collector and of the server's processes, and the
collector's own counters. It ends when the table has every span the sender says it sent (the `rows` of
the record the sender writes at its end, --sender), nothing is under way, and the active parts have not
changed for --quiet seconds; the last line says so.

Committed: the first look at which the table counts every span (a count of a MergeTree table is of the
parts it has committed). Settled: the end of that quiet wait.
"""
import argparse
import json
import subprocess
import time
import urllib.parse
import urllib.request


def ask(url, sql):
    request = urllib.request.Request(url + "/?" + urllib.parse.urlencode({"default_format": "JSONCompact", "output_format_json_quote_64bit_integers": 0}),
                                     data=sql.encode(), method="POST")
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.loads(reply.read())["data"]


def resident(pids):
    total, peak = 0, 0
    for pid in pids:
        try:
            with open("/proc/%s/status" % pid) as handle:
                fields = dict(line.split(":", 1) for line in handle if ":" in line)
            total += int(fields["VmRSS"].split()[0]) * 1024
            peak += int(fields["VmHWM"].split()[0]) * 1024
        except (OSError, KeyError, ValueError):
            pass
    return total, peak


def container_pids(name):
    try:
        out = subprocess.run(["docker", "top", name, "-o", "pid"], capture_output=True, text=True, timeout=10).stdout.split()
        return [pid for pid in out if pid.isdigit()]
    except (OSError, subprocess.SubprocessError):
        return []


def collector_counters(url="http://127.0.0.1:8888/metrics"):
    wanted = ("otelcol_receiver_accepted_spans", "otelcol_receiver_refused_spans", "otelcol_exporter_sent_spans", "otelcol_exporter_send_failed_spans",
              "otelcol_exporter_enqueue_failed_spans", "otelcol_exporter_queue_size")
    found = {}
    try:
        with urllib.request.urlopen(url, timeout=5) as reply:
            for line in reply.read().decode().splitlines():
                if line.startswith("#"):
                    continue
                for name in wanted:
                    if line.startswith(name):
                        found[name[len("otelcol_"):]] = found.get(name[len("otelcol_"):], 0) + float(line.rsplit(" ", 1)[1])
    except Exception:
        pass
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--sender", required=True)
    parser.add_argument("--collector-pid", required=True)
    parser.add_argument("--container", required=True)
    parser.add_argument("--quiet", type=float, default=180)
    parser.add_argument("--url", default="http://127.0.0.1:8123")
    args = parser.parse_args()
    committed = seen = spans = None
    since = time.time()
    with open(args.out, "a") as out:
        while True:
            line = {"unix": time.time()}
            if spans is None:
                try:
                    with open(args.sender) as handle:
                        spans = json.loads(handle.read().strip().splitlines()[-1])["rows"]
                except (OSError, IndexError, ValueError, KeyError):
                    pass     # the sender is still sending
            try:
                line["rows"] = int(ask(args.url, "select count() from otel.otel_traces")[0][0])
                parts = ask(args.url, "select table, count(), sum(rows), sum(bytes_on_disk) from system.parts where active and database = 'otel' group by table order by table")
                line["parts"] = {row[0]: {"parts": int(row[1]), "rows": int(row[2]), "bytes": int(row[3])} for row in parts}
                line["merges"] = int(ask(args.url, "select count() from system.merges where database = 'otel'")[0][0])
                line["mutations"] = int(ask(args.url, "select count() from system.mutations where database = 'otel' and not is_done")[0][0])
            except Exception as error:
                line["error"] = "%s: %s" % (type(error).__name__, error)
            line["collector_rss"], line["collector_peak_rss"] = resident([args.collector_pid])
            line["clickhouse_rss"], line["clickhouse_peak_rss"] = resident(container_pids(args.container))
            line["collector"] = collector_counters()
            if "error" not in line:
                if committed is None and spans is not None and line["rows"] >= spans:
                    committed = line["unix"]
                    line["committed"] = True
                state = (line["rows"], json.dumps(line["parts"], sort_keys=True))
                busy = line["merges"] or line["mutations"] or spans is None or line["rows"] < spans
                if busy or state != seen:
                    seen, since = state, time.time()
                elif time.time() - since >= args.quiet:
                    line["settled"] = True
            out.write(json.dumps(line) + "\n")
            out.flush()
            if line.get("settled"):
                break
            time.sleep(1)
    print("WATCH-DONE rows %s" % line.get("rows"), flush=True)


if __name__ == "__main__":
    main()
