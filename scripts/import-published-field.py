#!/usr/bin/env python3
"""Rebuild the published four-engine S3 comparison from immutable measurement files.

Run without arguments to fetch the pinned JSON data. With --source-dir PATH,
read the same files from a locally archived checkout. --check compares a rebuild
with the tracked snapshot and leaves the file untouched.
"""

import argparse
import hashlib
import json
import math
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import fmean, geometric_mean, median
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "site/data/published-field.json"
REVISION = "1c980fe76da93132c3010d974e5746df7d276b10"
DIRECTORY = "runs/hippo-20261105"
BASE_URL = f"https://raw.githubusercontent.com/quickwit-oss/searchbench/{REVISION}/{DIRECTORY}/"
ROWS = 1_000_000_000
INPUT_BYTES = 285_039_519_270
NODE_HOUR = 0.92256
CORES = 16
GB_MONTH = 0.023
THOUSAND_GETS = 0.0004
QUERY_IDS = tuple(f"Q{i:02}" for i in range(1, 84)
                  if i not in (13, 22, 23, 24, 59) and not 33 <= i <= 53)
FAMILIES = {"count": 28, "group_by": 13, "recent": 16}

# Object counts and timing-round assignments are from the publisher's engine
# cards. Logical ClickHouse parts and OpenSearch shards can span multiple objects.
ENGINES = {
    "quickwit": {
        "label": "Datadog BYOC", "folder": "datadog-byoc", "objects": 64, "unit": "splits", "units": 64,
        "load_until": "its last merge had ended",
        "round_path": "extra/datadog-byoc-c30/rounds/r{r}-qwapi/quickwit_s3-qwapi-r{r}_otel_logs_1b.json",
        "io_note": "Search metric deltas from round one.",
        "load_note": "The engine ingested through the HTTP bulk API. Client CPU covers Parquet-to-JSON conversion and upload.",
    },
    "clickhouse": {
        "label": "ClickHouse", "folder": "clickhouse-pr17", "objects": None, "unit": "parts", "units": 61,
        "load_until": "its last merge had ended",
        "round_path": "extra/clickhouse-1p7g/rounds/r{r}-ch17/clickhouse_s3-ch17-threads32-r{r}_otel_logs_1b.json",
        "io_note": "GETs and read bytes from the engine query log in round one.",
        "load_note": "Load time includes building the indexed table and its merges. The publisher reports 61 parts. The S3 file count is unavailable.",
    },
    "duckdb": {
        "label": "DuckDB", "folder": "duckdb-parquet", "objects": 1, "unit": "Parquet file", "units": 1,
        "load_until": "its one sorted Parquet file was on S3",
        "round_path": None,
        "io_note": "HTTP log from the single round, including Parquet metadata reads.",
        "load_note": "Ingestion wrote a sorted Parquet copy. The engine ran in the loader process, whose CPU is counted as engine CPU.",
    },
    "opensearch": {
        "label": "OpenSearch", "folder": "opensearch", "objects": None, "unit": "shards", "units": 16,
        "load_until": "its shards were merged and their snapshot on S3 was mounted and counted",
        "warm_from_local_disk": "OpenSearch's hot tries read its local file cache (0 S3 GETs), not S3: only its cold try is comparable with the other columns.",
        "round_path": "extra/opensearch-s3-1b/rounds/opensearch_s3-16x1-leandesc-r{r}_otel_logs_1b.json",
        "io_note": "Median of three rounds. The snapshot repository counts GETs. Reported bytes measure file-cache growth in whole 8 MiB blocks.",
        "load_note": "The engine built a local index and exported a searchable snapshot to S3. The publisher reports 16 shards. The S3 file count is unavailable.",
    },
}

# What the publisher says of an engine's repeated requests is quoted from the run set's README, which must hold the sentence.
RUN_SET = ("README.md", "7e680aa55b0fd1b5dabb9db1e340b95b56cfd794413fa3741fb7cce9f7f62863")

# SHA-256 checks apply to network downloads and offline replays alike.
DATA_DIGESTS = {
    "s3_requests.json":
        "4d8aa75db5352c720cb17a42448193240aa86944020bbe25b92da9c22133b0c3",
    "datadog-byoc/results/datadog-byoc_s3-cloudprem0136-ingestapi-c30-64s-public_otel_logs_1b.json":
        "d83c6823763ee57a6d438b8878e6c7954edb652884e295ac21973b4a5d51ee8f",
    "datadog-byoc/results/load/otel_logs_1b.ingestapi-cloudprem0136-rust16-shards48-stl20mb-commit30-split10m-stablelog-m8gd4x-64g-s3-1b-20261106T-cloudprem-0136-ingestapi-1b-c30-v2.json":
        "30b40d53a45ccfa995cc5385f5974cee00054c1fe683162cb82a27410489a3f5",
    "clickhouse-pr17/results/clickhouse_s3-cap1p7g-61p-public_otel_logs_1b.json":
        "88ad683dec7cf01b2436e5e59640b78944d874ffe3d4336a6f12a42635e7fe13",
    "clickhouse-pr17/results/load/otel_logs_1b.26.10.2.103-m8gd.4xlarge-s3-sorted-ch17-1b-20261105T-ch-cap-1p7g-s3.json":
        "3ade3ecec23c9988729aaa7eb5e54959d48478cf520f295e1882d6fd548780b7",
    "duckdb-parquet/results/duckdb-parquet_d1b-s3-sorted_otel_logs_1b.json":
        "2d6667d5c3342a74aa59e83ea43b46ed0c3570cb01d8bf6c93c3eb17b978e63d",
    "duckdb-parquet/results/load/otel_logs_1b.d1b-s3-sorted.json":
        "494c80f810c3600821c483c7b992a8c0359695d1db7c9e8174f2f106cf31beed",
    "opensearch/results/opensearch_s3-16x1-leandesc-median3_otel_logs_1b.json":
        "540c9362adc56d62731cf8b268cc62c9239f9d76a34a7d810b8d8731d23c59c9",
    "opensearch/results/load/otel_logs_1b.s3-16x1-leandesc-r1.json":
        "5a810bb9430e87372fabc613ae9ea823ca3dc17181294884a867343be547a5bd",
    "extra/datadog-byoc-c30/rounds/r1-qwapi/quickwit_s3-qwapi-r1_otel_logs_1b.json":
        "fa87d40c427f3c3ec85094a47be1cf77e4ca94e25e09137b00cd40c8bdd432ad",
    "extra/datadog-byoc-c30/rounds/r2-qwapi/quickwit_s3-qwapi-r2_otel_logs_1b.json":
        "3dd6cc25a85c76abfa892782598cd79474626b707779975919015ba47cc67f38",
    "extra/datadog-byoc-c30/rounds/r3-qwapi/quickwit_s3-qwapi-r3_otel_logs_1b.json":
        "927d282a9cae83b761221e21fcb86b8e1e074f71dc98a9fe80eec009a4852929",
    "extra/clickhouse-1p7g/rounds/r1-ch17/clickhouse_s3-ch17-threads32-r1_otel_logs_1b.json":
        "125a0d6ab41c9e4378f523c0408882183f13f0125b26585183c3773e66854aef",
    "extra/clickhouse-1p7g/rounds/r2-ch17/clickhouse_s3-ch17-threads32-r2_otel_logs_1b.json":
        "5d3c5a8fd8f9303207426a45a21b017ef19176b7f27dfc941c85ab62b2d60250",
    "extra/clickhouse-1p7g/rounds/r3-ch17/clickhouse_s3-ch17-threads32-r3_otel_logs_1b.json":
        "a4dc0d681050441c60ff53da47e0d5cfc5c25daa6dfb40a44223508d4004b372",
    "extra/opensearch-s3-1b/rounds/opensearch_s3-16x1-leandesc-r1_otel_logs_1b.json":
        "76d5b56947b39b15dc09fa7ec110d536db16ccfc7fda00e383dacc4e199fd2e0",
    "extra/opensearch-s3-1b/rounds/opensearch_s3-16x1-leandesc-r2_otel_logs_1b.json":
        "9a51f9482cd31b1f29dcb9d17e38de11ea219d46246db5893a60c6f609f7330f",
    "extra/opensearch-s3-1b/rounds/opensearch_s3-16x1-leandesc-r3_otel_logs_1b.json":
        "813bd3b7cf907eb983db11b3022a7b5727423ea8b1bfb0d38866caf4a154ad61",
}

def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_bytes(path, source_dir, digest):
    if source_dir:
        contents = (source_dir / DIRECTORY / path).read_bytes()
    else:
        request = Request(BASE_URL + path, headers={"User-Agent": "Siglake-benchmark-import"})
        with urlopen(request, timeout=30) as response:
            contents = response.read()
    require(hashlib.sha256(contents).hexdigest() == digest, f"Digest mismatch for {path}")
    return contents


def read_data(path, source_dir):
    return json.loads(read_bytes(path, source_dir, DATA_DIGESTS[path]))


def check_quotations(source_dir):
    """The sentences given as the publisher's are its run set's own, but for where its lines end."""
    path, digest = RUN_SET
    held = " ".join(read_bytes(path, source_dir, digest).decode().split())
    for spec in ENGINES.values():
        require(spec.get("warm_from_local_disk", "") in held, f"The run set's README does not say this of {spec['label']}")


def provenance(path):
    return {"url": BASE_URL + path, "sha256": DATA_DIGESTS[path]}


def query_positions(record):
    tags = record["query_tags"]
    require(len(tags) == len(record["result"]) == len(record["cpu"]), "Misaligned timing, CPU or query IDs")
    by_id = {q["id"]: i for i, q in enumerate(tags)}
    require(len(tags) == len(by_id) and set(QUERY_IDS) <= by_id.keys(), "Duplicate or missing query IDs")
    require(Counter(tags[by_id[q]]["task"] for q in QUERY_IDS) == FAMILIES, "Query families differ")
    return by_id


def measurements(record, rounds, io):
    positions = query_positions(record)
    round_positions = [query_positions(r) for r in rounds]
    queries = {}
    for qid in QUERY_IDS:
        i = positions[qid]
        timing, cpu = record["result"][i], record["cpu"][i]
        for column, final in (("result", timing), ("cpu", cpu)):
            values = [r[column][idx[qid]] for r, idx in zip(rounds, round_positions)]
            require(all(len(v) == 3 and all(isinstance(n, (int, float)) and math.isfinite(n) and n >= 0
                                            for n in v) for v in values), f"Missing or invalid {qid} {column} trial")
            require(all(math.isclose(x, median(v[trial] for v in values), rel_tol=1e-11, abs_tol=1e-12)
                        for trial, x in enumerate(final)), f"Inconsistent published {qid} {column} reduction")
        require(len(timing) == len(cpu) == 3 and min(timing) > 0, f"Invalid timing or CPU for {qid}")
        counters = io["queries"].get(qid, [])
        def counter(attempt, field):
            if len(counters) <= attempt or counters[attempt] is None:
                return None
            item = counters[attempt][field]
            require(item is None or (type(item) is int and item >= 0), f"Invalid object counter for {qid}")
            return item
        queries[qid] = {
            "cold_ms": round(timing[0] * 1000, 9), "hot_ms": round(min(timing[1:]) * 1000, 9),
            "cold_cpu_seconds": cpu[0], "hot_cpu_seconds": cpu[1],
            "cold_gets": counter(0, 0), "hot_gets": counter(1, 0),
            "cold_bytes": counter(0, 1), "hot_bytes": counter(1, 1),
        }
    return queries


def complete_summary(rows, key, reducer):
    values = [q[key] for q in rows]
    return reducer(values) if all(v is not None for v in values) else None


def search_cost(queries, mode):
    # mean_ms * 1,000 searches / (1,000 ms/s * 3,600 s/hr)
    elapsed = fmean(q[f"{mode}_ms"] for q in queries)
    gets = complete_summary(queries, f"{mode}_gets", fmean)
    return elapsed * NODE_HOUR / 3600 + gets * THOUSAND_GETS if gets is not None else None


def engine_result(spec, data):
    directory = spec["folder"] + "/results/"
    result_path, = [p for p in DATA_DIGESTS if p.startswith(directory) and "/load/" not in p]
    load_path, = [p for p in DATA_DIGESTS if p.startswith(directory + "load/")]
    record, load = data[result_path], data[load_path]
    require(record["dataset"] == load["dataset"] == "otel_logs_1b", "Unexpected input dataset")
    require(record["build"] == load["build"] and record["version"] == load["engine_version"],
            "Load and search versions differ")
    require(record["load_time"] == load["load_time"] and record["data_size"] == load["data_size"],
            "Load and result disagree on storage or wall time")
    io = data["s3_requests.json"][f"{record['dataset']}/{record['system']}"]
    require(not io["partial"], "Incomplete S3 query population")
    round_paths = [spec["round_path"].format(r=i) for i in (1, 2, 3)] if spec["round_path"] else [result_path]
    queries = measurements(record, [data[path] for path in round_paths], io)
    samples = list(queries.values())
    # The load files of two engines record a settle check inside the load time: the wait in which the adapter makes
    # sure that no merge is running any more. It is taken out, so that the time ends at the last merge.
    recorded, settle_check = load["load_time"], (load.get("phases") or {}).get("check", 0)
    require(0 <= settle_check < recorded, "The settle check is no part of the load time")
    wall, stored, engine_cpu = round(recorded - settle_check, 3), load["data_size"], load["load_cpu"]
    require(min(wall, stored, engine_cpu) > 0, "Nonpositive load measurement")

    engine = {
        "label": spec["label"], "version": record["version"], "measurement_date": record["date"],
        "load_wall": wall, "load_wall_recorded": recorded, "settle_check": settle_check, "load_until": spec["load_until"],
        "throughput": ROWS / wall, "load_mbps": INPUT_BYTES / wall / 1e6,
        "engine_cpu": engine_cpu, "cores": engine_cpu / wall, "cpu_per_m": engine_cpu / (ROWS / 1e6),
        "client_cpu": load.get("load_cpu_client"), "rows": ROWS,
        "live_bytes": stored, "live_files": spec["objects"], "live_objects": spec["objects"],
        "layout_units": {"kind": spec["unit"], "count": spec["units"]},
        "ingest_cost": engine_cpu / (3600 * CORES) * NODE_HOUR, "node_cost": wall / 3600 * NODE_HOUR,
        "live_cost": stored / 1e9 * GB_MONTH, "search_cost": search_cost(samples, "cold"),
        "hot_cost": search_cost(samples, "hot"), "rounds": len(round_paths),
        "attempts": len(round_paths) * 3 * len(queries),
    }
    for mode in ("cold", "hot"):
        engine[mode + "_ms"] = complete_summary(samples, mode + "_ms", geometric_mean)
        for suffix in ("cpu_seconds", "gets", "bytes"):
            key = f"{mode}_{suffix}"
            engine[key] = complete_summary(samples, key, sum)
    # The publisher says which engine's repeated requests read its own disk; it is the one that asked S3 for nothing in them.
    said = spec.get("warm_from_local_disk")
    require(bool(said) == (engine["hot_gets"] == 0), "What is said of the repeated requests is not what they asked of S3")
    engine["warm_from_local_disk"] = bool(said)
    if said:
        engine["warm_is"] = {"quotation": said, "url": BASE_URL + RUN_SET[0], "sha256": RUN_SET[1]}
    for missing in ("client_wall", "first_commit", "peak_memory", "client_peak", "physical_bytes",
                    "physical_objects", "physical_cost", "qualified", "passed", "timeouts", "errors",
                    "wrong", "oom_observed", "oom_assessed"):
        engine[missing] = None
    return dict(engine, storage_telemetry=spec["io_note"], ingestion=spec["load_note"],
                result_data=provenance(result_path), load_data=provenance(load_path),
                round_data=[provenance(p) for p in round_paths], queries=queries)


def snapshot(data):
    return {
        "schema_version": 2,
        "cohort": {"label": "Original published 57-query S3 field", "publisher": "Datadog Hippodrome",
                   "benchmark_url": "https://hippodrome.datadoghq.com/", "site_version": "35.158036338",
                   "data_revision": REVISION, "dataset": "otel_logs_1b", "rows": ROWS,
                   "source_parquet_sha256": "7489ed3eb8b2a012ade92d11f7bd785f5cc322393c4e0414dce843fec9fa06fc",
                   "uncompressed_bytes": INPUT_BYTES, "hardware": "m8gd.4xlarge", "region": "us-east-1",
                   "storage": "S3 Standard", "queries": len(QUERY_IDS), "families": FAMILIES},
        # What each figure is and how it was made from the publisher's files, in this repository's words: none is a quotation.
        "definitions": {
            "cold_ms": "Geometric mean of 57 cold client round-trip latencies in milliseconds. Each engine was restarted and the OS page cache dropped before the first try.",
            "hot_ms": "Geometric mean of 57 hot latencies. For each query take the faster of tries two and three after independently taking each try's median across rounds. DuckDB has one round.",
            "cold_cpu_seconds": "Sum of the 57 first-try engine CPU times in seconds, using each try's published median across rounds.",
            "hot_cpu_seconds": "Sum of the 57 second-try engine CPU times. Hot CPU and object counters always use try two, even if try three was faster.",
            "cold_gets": "Sum of object GETs for the 57 cold queries.",
            "cold_bytes": "Sum of reported object read bytes for the 57 cold queries.",
            "object_counters": "Totals sum one measurement for each of the 57 queries. Cold takes try one, hot takes try two. Per-engine counter sources and round selection are recorded with each entry.",
            "load_wall": "The load time: seconds from the start of the published load until, for Datadog BYOC and ClickHouse, the last merge had ended; for OpenSearch, the snapshot of its merged shards on S3 was mounted and counted; for DuckDB, which has no merges, its one sorted Parquet file was on S3. The load files of Datadog BYOC and ClickHouse record 180 s of settle check inside their load time (phases.check). It is taken out here, and load_wall_recorded is the time with it.",
            "engine_cpu": "Engine CPU-seconds over the whole recorded load. For Datadog BYOC and ClickHouse that includes the settle check, during which no merge ran. cores is this over load_wall. A separate pushing client's CPU is reported in client_cpu when measured.",
            "throughput": "Input rows per second of the load time above, so to a different end for each engine: the last merge, the mounted snapshot or the sorted file. load_mbps is decimal MB of uncompressed input over the same seconds.",
            "live_bytes": "Stored index and data bytes reported by the engine after loading. live_objects and live_files count published stored files. layout_units records each engine's native layout unit.",
            "attempts": "Count of recorded client timings in the verified raw rounds, across all three tries. The result files hold no verification of answers and no attribution of failures.",
            "queries": "Per-query client times in milliseconds, engine CPU in seconds, object GET counts, and reported object read bytes.",
            "missing": "Null indicates a metric unavailable for this cohort.",
        },
        "cost_model": {
            "currency": "USD", "node_hour": NODE_HOUR, "vcpus": CORES, "decimal_gb_month": GB_MONTH,
            "thousand_gets": THOUSAND_GETS,
            "ingest_cost": "Engine CPU-seconds / 3600 / 16 × node-hour rate.",
            "node_cost": "Load wall seconds / 3600 × node-hour rate.",
            "live_cost": "Stored bytes / 1,000,000,000 × GB-month rate.",
            "search_cost": "For 1,000 cold searches, arithmetic mean client latency in ms / 3600 × node-hour rate plus arithmetic mean cold GETs × the 1,000-GET rate. hot_cost substitutes hot latency and second-try GETs.",
            "scope": "Marginal compute, storage and object GETs at the benchmark rates. Licensing, operational overhead, data transfer and idle capacity are excluded.",
        },
        "object_store_data": provenance("s3_requests.json"),
        "engines": {key: engine_result(config, data) for key, config in ENGINES.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="local copy containing the published runs/ directory")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="verify the existing output byte for byte")
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=6) as pool:
        data = dict(zip(DATA_DIGESTS, pool.map(lambda p: read_data(p, args.source_dir), DATA_DIGESTS)))
    check_quotations(args.source_dir)
    rendered = (json.dumps(snapshot(data), indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    if args.check:
        require(args.output.read_bytes() == rendered, f"{args.output} differs from the verified source data")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=args.output.parent, delete=False) as out:
            out.write(rendered)
        tmp = Path(out.name)
        tmp.chmod(0o644)
        tmp.replace(args.output)
    print(f"{args.output}: 4 engines, {len(QUERY_IDS)} queries, SHA-256 {hashlib.sha256(rendered).hexdigest()}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        sys.exit(str(error))
