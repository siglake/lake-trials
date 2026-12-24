#!/usr/bin/env python3
"""What a Tempo load of the agent-trace test did and left: <label>.load.json, from the files tempo_load.sh kept.

    tempo_loaded.py <work>/<label> <sender began, unix s> <at rest, unix s> <quiet s> <parameters.json>

tempo_load.sh runs it at the end of a load and keeps its two times in <work>/<label>.times, so it can
be run again on the same files.
"""
import json, re, sys
log, began, settled, quiet = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
parameters = json.load(open(sys.argv[5]))
try:
    runs = int(json.load(open(log + ".runs-counted.json"))["series"][0]["value"])
except (ValueError, KeyError, IndexError, TypeError):
    runs = None
store = {}
for line in open(log + ".metrics-at-rest.txt"):
    found = re.match(r'tempodb_backend_request_duration_seconds_count\{operation="(\w+)",status_code="(\w+)"\} (\S+)', line)
    if found:
        store["%s %s" % found.group(1, 2)] = int(float(found.group(3)))
with open(log + ".sender.jsonl") as handle:
    sender = json.loads(handle.read().strip().splitlines()[-1])
spans = sender["rows"]
watch = [json.loads(line) for line in open(log + ".watch.jsonl")]
good = [line for line in watch if "error" not in line]
when = lambda key: next((line["unix"] for line in watch if line.get(key)), None)
committed = when("answerable")
# In the store: the first look at which the live-store had flushed as many blocks as it had at rest.
# (The spans of the last requests wait in the head of its write-ahead log until that block is cut,
# so "every block completed is flushed" is true for a while before the last block exists.)
flushed = [line for line in good if "blocks_flushed" in line]
blocks_made = flushed[-1]["blocks_flushed"] if flushed else 0
in_store = next((line["unix"] for line in flushed if blocks_made and line["blocks_flushed"] >= blocks_made and not line.get("live_traces")), None)
busy = [line["unix"] for line in good if line.get("busy")]
last = good[-1]
objects = [line.split(None, 3) for line in open(log + ".s3-objects.txt") if line.strip()]
blocks = {}
for _, _, size, key in objects:
    parts = key.strip().split("/")
    if len(parts) >= 2 and re.fullmatch(r"[0-9a-f-]{36}", parts[-2]):
        block = blocks.setdefault(parts[-2], {"bytes": 0, "compacted": False})
        block["bytes"] += int(size)
        block["compacted"] = block["compacted"] or parts[-1] == "meta.compacted.json"
live = [block for block in blocks.values() if not block["compacted"]]
mib = sender["otlp_bytes"] / 2**20
counts = [line["count"] for line in watch if "count" in line]
load = {
    "spans": sender["rows"], "requests": sender["requests"], "otlp_bytes": sender["otlp_bytes"], "sent_bytes": sender["wire_bytes"],
    "protocol": sender["protocol"], "encoding": sender["encoding"], "connections": sender["connections"],
    "errors": sender["errors"], "retries": sender["retries"], "resent": sender.get("resent"), "timed_out": sender.get("timed_out"),
    "reconnects": sender.get("reconnects"),
    "acknowledged_seconds": sender["send_seconds"], "acknowledged_spans_per_second": round(sender["rows"] / sender["send_seconds"]),
    "acknowledged_mib_per_second": round(mib / sender["send_seconds"], 1),
    "acknowledged_is": "Tempo answered the request: the spans are in its memory or its local write-ahead log, not yet in a block in the object store",
    "in_store_seconds": round(in_store - began, 1) if in_store else None,
    "in_store_is": "the live-store's last block of the load is in the object store: the first look, every two seconds, at which it had flushed as many "
                   "blocks as it had at rest and held no trace in memory",
    "committed_seconds": round(committed - began, 1) if committed else None,
    "committed_is": "Tempo counts every span when asked as a question is asked, looked at every five seconds: the blocks are in the object store "
                    "and in the list of blocks Tempo reads every five minutes (storage.trace.blocklist_poll)",
    "settled_seconds": round(settled - began, 1), "quiet_seconds": quiet,
    "settled_is": "no compaction job under way, no block outstanding for compaction and no job made for quiet_seconds, that wait included",
    "compaction_ended_seconds": round(max(busy) + 2 - began, 1) if busy else None,
    "in_store_to_committed_seconds": round(committed - in_store, 1) if committed and in_store else None,
    "in_store_to_committed_is": "the wait for Tempo's next reading of the list of blocks. \"After the block is written, queriers won't discover it until "
                                "their next polling cycle completes\"; storage.trace.blocklist_poll is at its default, five minutes",
    # The part of committed_seconds that is that wait, for a page that sets this load beside others: what was waited for, in a few words.
    "committed_waited_for": {"seconds": round(committed - in_store, 1), "what": "Tempo's next reading of the list of blocks, which its queriers make every five minutes by default"} if committed and in_store else None,
    "spans_counted": counts[-1] if counts else None, "spans_counted_equal_spans_sent": bool(counts) and counts[-1] == spans,
    "spans_in_manifest": parameters.get("spans"), "runs_counted": runs, "runs_in_manifest": parameters.get("runs"),
    "counts_equal_manifest": bool(counts) and counts[-1] == parameters.get("spans") and runs is not None and runs == parameters.get("runs"),
    "store_requests": store,
    "store_requests_is": "tempodb_backend_request_duration_seconds_count at rest: Tempo's requests of the object store since it started, by operation and "
                         "the status the store answered; a 503 is the store slowing it down",
    "spans_received": int(last.get("spans_received", 0)), "spans_discarded": int(last.get("spans_discarded", 0)),
    "attributes_cut": int(last.get("attributes_cut", 0)),
    "held_back_seconds": last.get("held_back_seconds"),
    "held_back_is": "tempo_live_store_back_pressure_seconds_total: the seconds requests waited in Tempo for room, all requests together",
    "tempo_peak_rss_bytes": max(line["peak_rss"] for line in watch),
    "live_store": {key: int(last.get(key, 0)) for key in ("blocks_cut", "blocks_completed", "blocks_flushed", "flushes_failed", "completions_failed")},
    "compaction": {key: int(last.get(key, 0)) for key in ("jobs_created", "jobs_completed", "blocks_compacted", "compaction_errors", "compaction_bytes_written")},
    "table": {"blocks": len(live), "bytes": sum(block["bytes"] for block in live),
              "bytes_a_span": round(sum(block["bytes"] for block in live) / max(1, spans), 1),
              "what": "the blocks under the prefix that are not marked compacted: each one's data.parquet, bloom filters, index and meta.json"},
    "in_store": {"what": "every object under the prefix when Tempo was at rest: the blocks, those already compacted into others and not yet deleted "
                         "(compacted_block_retention, an hour), and the scheduler's work file",
                 "objects": len(objects), "bytes": sum(int(size) for _, _, size, _ in objects), "blocks_marked_compacted": len(blocks) - len(live)},
    "tempo_says": {key: last.get(key) for key in ("blocks_in_list", "store_bytes_live", "store_bytes_compacted", "store_traces_live", "store_traces_compacted")},
    "mib": "of OTLP protobuf before compression",
    "sender": {key: value for key, value in sender.items() if value is not None},   # its record has a key for every figure of a Siglake server
}
if committed:
    load["committed_spans_per_second"] = round(sender["rows"] / (committed - began))
    load["committed_mib_per_second"] = round(mib / (committed - began), 1)
if in_store:
    load["in_store_spans_per_second"] = round(sender["rows"] / (in_store - began))
    load["in_store_mib_per_second"] = round(mib / (in_store - began), 1)
with open(log + ".load.json", "w") as handle:
    json.dump(load, handle, indent=1)
    handle.write("\n")
print(json.dumps({key: value for key, value in load.items() if key != "sender"}))
