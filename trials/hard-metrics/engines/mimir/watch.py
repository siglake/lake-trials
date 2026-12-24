#!/usr/bin/env python3
"""watch.py: what Mimir says of itself while it is loaded and until it is at rest, a line every few seconds.

    watch.py --out timeline.jsonl [--url http://127.0.0.1:9009] [--every 5]

Each line is the time and the counters of Mimir's own /metrics that say where
the corpus is: what the distributor received and what was discarded (by
reason), the series and chunks in the ingester's head and the times it spans,
the blocks the ingester has cut and shipped, the blocks the store-gateway has
loaded, the compactor's runs and compactions and the blocks it has marked for
deletion, and the process's memory. A counter with several label sets is their
sum, but for what was discarded. A line with `down` is a look Mimir did not
answer. It runs until it is killed.
"""
import argparse
import json
import re
import time
import urllib.request

ONE = ("cortex_distributor_received_requests_total", "cortex_distributor_received_samples_total", "cortex_distributor_samples_in_total",
       "cortex_distributor_received_native_histogram_samples_total", "cortex_ingester_ingested_samples_total", "cortex_ingester_ingested_samples_failures_total",
       "cortex_ingester_tsdb_out_of_order_samples_appended_total", "cortex_ingester_memory_series", "cortex_ingester_memory_series_created_total",
       "cortex_ingester_memory_series_removed_total", "cortex_ingester_tsdb_head_chunks", "cortex_ingester_tsdb_head_min_timestamp_seconds",
       "cortex_ingester_tsdb_head_max_timestamp_seconds", "cortex_ingester_tsdb_compactions_total", "cortex_ingester_tsdb_compactions_failed_total",
       "cortex_ingester_tsdb_compaction_duration_seconds_sum", "cortex_ingester_shipper_uploads_total", "cortex_ingester_shipper_upload_failures_total",
       "cortex_ingester_oldest_unshipped_block_timestamp_seconds", "cortex_bucket_store_blocks_loaded", "cortex_bucket_index_loads_total",
       "cortex_compactor_runs_started_total", "cortex_compactor_runs_completed_total", "cortex_compactor_runs_failed_total",
       "cortex_compactor_group_compaction_runs_started_total", "cortex_compactor_group_compaction_runs_completed_total", "cortex_compactor_group_compactions_total",
       "cortex_compactor_group_compactions_failures_total", "cortex_compactor_blocks_marked_for_deletion_total", "cortex_compactor_blocks_cleaned_total",
       "cortex_compactor_block_cleanup_completed_total", "cortex_compactor_last_successful_run_timestamp_seconds",
       "cortex_distributor_inflight_push_requests", "process_resident_memory_bytes", "go_memstats_heap_inuse_bytes", "process_cpu_seconds_total",
       "thanos_objstore_bucket_operations_total", "thanos_objstore_bucket_operation_failures_total")
LINE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})? (\S+)$")


def look(url):
    said = urllib.request.urlopen(url + "/metrics", timeout=20).read().decode()
    out, discarded, s3 = {}, {}, {}
    for line in said.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        name, labels, value = m.group(1), m.group(2) or "", float(m.group(3))
        if name in ONE:
            out[name] = out.get(name, 0.0) + value
        if name == "cortex_discarded_samples_total":
            reason = re.search(r'reason="([^"]*)"', labels)
            discarded[reason.group(1) if reason else ""] = discarded.get(reason.group(1) if reason else "", 0.0) + value
        if name == "thanos_objstore_bucket_operations_total":
            op = re.search(r'operation="([^"]*)"', labels)
            s3[op.group(1) if op else ""] = s3.get(op.group(1) if op else "", 0.0) + value
    return dict(out, discarded=discarded, bucket_operations=s3)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:9009")
    ap.add_argument("--every", type=float, default=5.0)
    args = ap.parse_args()
    with open(args.out, "a") as out:
        while True:
            began = time.time()
            try:
                line = dict(t=round(began, 2), **look(args.url))
            except Exception as e:
                line = dict(t=round(began, 2), down=repr(e)[:160])
            out.write(json.dumps(line) + "\n")
            out.flush()
            time.sleep(max(0.0, args.every - (time.time() - began)))


if __name__ == "__main__":
    main()
