#!/usr/bin/env python3
"""Watch a Tempo load of the agent-trace test and say when it is answerable and at rest.

    tempo_watch.py --out FILE --sender FILE --container NAME --start UNIX_S --end UNIX_S [--quiet 720] [--url http://127.0.0.1:3200]

Every two seconds, a line of FILE: the resident memory of the container's processes and Tempo's own
counters (spans and bytes received, spans discarded and attributes cut, live traces, blocks cut,
completed and flushed, the blocks of its list, compaction jobs made, under way and done). Once the
sender has written its record (--sender), every five seconds also Tempo's count of the spans that
start between --start and --end: `{ } | count_over_time()` by /api/metrics/query.

Answerable:    the first look at which Tempo counts every span the sender sent. A question of this
               corpus is answered from the blocks in the object store alone (its times are older than
               query_backend_after), and Tempo learns of new blocks when it next reads the list
               (storage.trace.blocklist_poll, five minutes by default).
At rest:       after that, no compaction job under way, none outstanding, and none made for --quiet
               seconds: longer than a reading of the list and a round of the scheduler's measuring.
It ends at rest; the last line says so.
"""
import argparse
import json
import subprocess
import time
import urllib.parse
import urllib.request

WANTED = {
    "tempo_distributor_spans_received_total": "spans_received",
    "tempo_distributor_bytes_received_total": "bytes_received",
    "tempo_discarded_spans_total": "spans_discarded",
    "tempo_distributor_attributes_truncated_total": "attributes_cut",
    "tempo_live_store_live_traces": "live_traces",
    "tempo_live_store_live_trace_bytes": "live_trace_bytes",
    "tempo_live_store_complete_queue_length": "blocks_waiting",
    "tempo_live_store_blocks_cut_total": "blocks_cut",
    "tempo_live_store_blocks_completed_total": "blocks_completed",
    "tempo_live_store_local_blocks_flushed_total": "blocks_flushed",
    "tempo_live_store_local_failed_flushes_total": "flushes_failed",
    "tempo_live_store_failed_completions_total": "completions_failed",
    "tempo_live_store_back_pressure_seconds_total": "held_back_seconds",
    "tempodb_blocklist_length": "blocks_in_list",
    "tempodb_compaction_outstanding_blocks": "compaction_outstanding_blocks",
    "tempodb_compaction_blocks_total": "blocks_compacted",
    "tempodb_compaction_errors_total": "compaction_errors",
    "tempodb_compaction_bytes_written_total": "compaction_bytes_written",
    "tempo_backend_scheduler_jobs_active": "jobs_active",
    "tempo_backend_scheduler_jobs_created_total": "jobs_created",
    "tempo_backend_scheduler_jobs_completed_total": "jobs_completed",
    "tempodb_backend_bytes_total": None,     # by status, below
    "tempodb_backend_objects_total": None,
    "tempodb_retention_deleted_total": "blocks_deleted",
    "tempodb_retention_marked_for_deletion_total": "blocks_marked_for_deletion",
}


def counters(url):
    found = {}
    with urllib.request.urlopen(url + "/metrics", timeout=10) as reply:
        for line in reply.read().decode().splitlines():
            if line.startswith("#") or " " not in line:
                continue
            name, _, labels = line.rsplit(" ", 1)[0].partition("{")
            if name not in WANTED:
                continue
            value = float(line.rsplit(" ", 1)[1])
            key = WANTED[name]
            if key is None:
                status = labels.split('status="', 1)[1].split('"', 1)[0] if 'status="' in labels else "all"
                key = ("store_bytes_" if name.endswith("bytes_total") else "store_traces_") + status
            found[key] = found.get(key, 0) + value
    return found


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


def counted(url, start, end):
    query = urllib.parse.urlencode({"q": "{ } | count_over_time()", "start": start, "end": end})
    began = time.time()
    with urllib.request.urlopen(url + "/api/metrics/query?" + query, timeout=120) as reply:
        body = json.loads(reply.read())
    series = body.get("series") or []
    return int(series[0]["value"]) if series else 0, round(time.time() - began, 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--sender", required=True)
    parser.add_argument("--container", required=True)
    parser.add_argument("--start", type=int, required=True)
    parser.add_argument("--end", type=int, required=True)
    parser.add_argument("--quiet", type=float, default=720)
    parser.add_argument("--url", default="http://127.0.0.1:3200")
    args = parser.parse_args()
    spans = answerable = None
    last_count = 0
    jobs = quiet_since = None
    pids = container_pids(args.container)
    with open(args.out, "a") as out:
        while True:
            now = time.time()
            line = {"unix": round(now, 3)}
            line["rss"], line["peak_rss"] = resident(pids)
            try:
                line.update(counters(args.url))
            except Exception as error:
                line["error"] = str(error)[:200]
            if spans is None:
                try:
                    with open(args.sender) as handle:
                        rows = [json.loads(text) for text in handle.read().splitlines() if text.strip()]
                    spans = rows[-1]["rows"] if rows else None
                except (OSError, ValueError, KeyError):
                    spans = None
            if spans is not None and "error" not in line:
                if answerable is None and now - last_count >= 5:
                    last_count = now
                    try:
                        line["count"], line["count_seconds"] = counted(args.url, args.start, args.end)
                        if line["count"] >= spans:
                            answerable = now
                            line["answerable"] = True
                    except Exception as error:
                        line["count_error"] = str(error)[:200]
                if answerable is not None:
                    state = (line.get("jobs_created"), line.get("jobs_completed"), line.get("blocks_in_list"))
                    busy = line.get("jobs_active") or line.get("compaction_outstanding_blocks")
                    if busy or state != jobs:
                        jobs, quiet_since = state, now
                        if busy:
                            line["busy"] = True
                    elif now - quiet_since >= args.quiet:
                        line["at_rest"] = True
                        out.write(json.dumps(line) + "\n")
                        out.flush()
                        return
            out.write(json.dumps(line) + "\n")
            out.flush()
            time.sleep(max(0.0, 2 - (time.time() - now)))


if __name__ == "__main__":
    main()
