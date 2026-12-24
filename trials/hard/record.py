#!/usr/bin/env python3
"""Turn a timed run into a record in the shape of the hard corpus's other records.

    record.py --run DIR --load load.json --engine-name "ClickHouse 26.10.2.103" \
              --rows 1000000000 --machine m8gd.4xlarge --source "..." -o hard-1b-clickhouse.json

DIR holds samples.jsonl and about.json as run.py wrote them. Every record of
the hard corpus has the same keys (source, protocol, engine, rows, load,
queries with cold_ms, cold_p95_ms, warm_ms, warm_p95_ms, cold_gets, cold_bytes,
warm_gets, warm_bytes, warm_cpu_seconds), so what reads one reads another.

Every figure is counted from the samples. A key the engine gave nothing for is
left out. An operation that was not asked, or whose answers were not all the
oracle's, carries its status and no latency.

cold_ms and warm_ms are of the request's time (run.py: from its sending until
the reply's body had been read whole); cold_whole_ms and warm_whole_ms, where
the samples have them, of the whole call that asked. --former names an earlier
record of the same engine and corpus whose latencies are kept beside the new
ones, under keys that end in --former-suffix and say what they held.
"""
import argparse
import json
import math
import os
import statistics

PROTOCOL = ("Each query: the engine's process stopped, the host page cache dropped, the engine started "
            "and ready, then one cold request and five warm ones; three rounds. Medians of the 3 cold and "
            "of the 15 warm requests.")


def p95(values):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--run", required=True)
    cli.add_argument("--load", required=True)
    cli.add_argument("--engine-name", required=True)
    cli.add_argument("--rows", type=int, required=True)
    cli.add_argument("--machine", required=True)
    cli.add_argument("--source", required=True)
    cli.add_argument("--s3-after", help="aws s3 ls --summarize of the run's prefix after the timed run")
    cli.add_argument("--note", action="append", default=[])
    cli.add_argument("--input", default="the corpus's Parquet files as stored (ZSTD inside), read from local disk",
                     help="what the load was given, for an engine that was not given the Parquet files")
    cli.add_argument("--former", help="an earlier record whose latencies are kept beside the new ones")
    cli.add_argument("--former-suffix", help="what the earlier latencies held: the end of their keys (cold_ms_<suffix>)")
    cli.add_argument("-o", "--output", required=True)
    args = cli.parse_args()

    import ops
    with open(os.path.join(args.run, "samples.jsonl")) as f:
        samples = [json.loads(line) for line in f]
    with open(os.path.join(args.run, "about.json")) as f:
        about = json.load(f)
    with open(args.load) as f:
        load = json.load(f)
    engine = about["engine"]

    queries = []
    for name in ops.QUERIES:
        entry = {"id": ops.IDS[name], "name": name}
        if name in ops.UNSUPPORTED.get(engine, {}):
            entry.update(status="unsupported", reason=ops.UNSUPPORTED[engine][name])
            queries.append(entry)
            continue
        mine = [s for s in samples if s["name"] == name]
        cold = [s for s in mine if s["phase"] == "cold"]
        warm = [s for s in mine if s["phase"] == "warm"]
        expected = about["rounds"] * (1 + about["warm"])
        statuses = sorted({s["status"] for s in mine})
        entry["requests"] = len(mine)
        entry["answers_equal_to_oracle"] = sum(s["status"] == "passed" for s in mine)
        if statuses != ["passed"] or len(mine) != expected:
            entry["status"] = "timeout" if "timeout" in statuses else (statuses[0] if len(statuses) == 1 else "mixed")
            entry["statuses"] = {st: sum(s["status"] == st for s in mine) for st in statuses}
            queries.append(entry)
            continue
        entry["status"] = "passed"
        entry["cold_ms"] = round(statistics.median(s["ms"] for s in cold), 1)
        entry["cold_p95_ms"] = round(p95([s["ms"] for s in cold]), 1)
        entry["warm_ms"] = round(statistics.median(s["ms"] for s in warm), 1)
        entry["warm_p95_ms"] = round(p95([s["ms"] for s in warm]), 1)
        if all("whole_ms" in s for s in mine):
            entry["cold_whole_ms"] = round(statistics.median(s["whole_ms"] for s in cold), 1)
            entry["warm_whole_ms"] = round(statistics.median(s["whole_ms"] for s in warm), 1)
        for phase, group in (("cold", cold), ("warm", warm)):
            for key in ("gets", "bytes"):
                if all(key in s for s in group):
                    entry[f"{phase}_{key}"] = int(statistics.median(s[key] for s in group))
        if all("cpu_seconds" in s for s in warm):
            entry["warm_cpu_seconds"] = round(statistics.median(s["cpu_seconds"] for s in warm), 3)
        entry["ready_seconds"] = round(statistics.median(s["ready_seconds"] for s in cold), 1)
        queries.append(entry)

    visible = load["visible_seconds"]
    record = {
        "source": args.source,
        "protocol": PROTOCOL,
        "engine": args.engine_name,
        "machine": args.machine,
        "rows": args.rows,
        "load": {
            "visible_seconds": visible,
            "settled_seconds": load["settled_seconds"],
            "quiet_seconds": load["quiet_seconds"],
            "wall_seconds": load["wall_seconds"],
            "live_splits": about["about"]["units"]["count"],
            "live_unit": about["about"]["units"]["unit"],
            "live_bytes": about["about"]["live_bytes"],
            "physical_bytes_including_history": load["s3"]["bytes"],
            "s3_objects": load["s3"]["objects"],
            "input_files": load["files"],
            "input_bytes": load["input_bytes"],
            "input": args.input,
            "rows_per_second": round(args.rows / visible),
            "mib_per_second": round(load["input_bytes"] / 2**20 / visible, 1),
        },
        "setup": about["about"],
        "notes": args.note,
        "queries": queries,
    }
    if args.s3_after:
        import re
        with open(args.s3_after) as f:
            listed = f.read()
        size = re.search(r"Total Size:\s*(\d+)", listed)
        count = re.search(r"Total Objects:\s*(\d+)", listed)
        if size and count:
            record["load"]["s3_bytes_after_queries"] = int(size.group(1))
            record["load"]["s3_objects_after_queries"] = int(count.group(1))
    if "phases" in load:
        record["load"]["phases"] = load["phases"]
    if "otlp_bytes" in load:
        # A load sent as OTLP requests (hard/loki.sh): what was sent and how fast, beside the corpus's Parquet bytes.
        record["load"].update(
            sent_seconds=load["sent_seconds"], otlp_requests=load["otlp_requests"], otlp_bytes=load["otlp_bytes"],
            otlp_bytes_sent_zstd=load["sent_bytes_zstd"], connections=load["connections"],
            otlp_mib_per_second=round(load["otlp_bytes"] / 2**20 / visible, 1),
            rows_per_second_while_sending=round(args.rows / load["sent_seconds"]),
            otlp_mib_per_second_while_sending=round(load["otlp_bytes"] / 2**20 / load["sent_seconds"], 1),
            chunk_objects=load["s3"]["chunk_objects"], chunk_bytes=load["s3"]["chunk_bytes"],
            index_objects=load["s3"]["index_objects"], index_bytes=load["s3"]["index_bytes"])
    if args.former:
        if not args.former_suffix:
            raise SystemExit("--former needs --former-suffix")
        with open(args.former) as f:
            former = json.load(f)
        was = {q["id"]: q for q in former["queries"]}
        for entry in queries:
            for key in ("cold_ms", "cold_p95_ms", "warm_ms", "warm_p95_ms"):
                if key in was.get(entry["id"], {}):
                    entry[f"{key}_{args.former_suffix}"] = was[entry["id"]][key]
        record["former_run"] = {"source": former["source"], "load": former["load"]}
    with open(args.output, "w") as f:
        json.dump(record, f, indent=1)
        f.write("\n")
    passed = sum(q["status"] == "passed" for q in queries)
    print(f"{args.output}: {passed} of {len(queries)} operations with every answer the oracle's")


if __name__ == "__main__":
    main()
