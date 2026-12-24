#!/usr/bin/env python3
"""DuckDB's table of a tier of the agent-trace test: Parquet files in an object store, sorted, written by COPY.

    duckdb_load.py --spans DIR --to s3://BUCKET/PREFIX/traces --work DIR --out FILE
                   [--region us-west-2] [--threads 16] [--memory 48GB] [--row-group-size 2048] [--piece-bytes 8589934592]

DuckDB itself has no OTLP receiver (a community extension, otlp, adds one; it was not used or tried), so it is not sent the tier's requests. It is given convert.py's Parquet rendering of
the same spans (the files the truth is counted from) and writes them as Parquet in an object store,
sorted and compressed with zstd, as this repository's hard log test loads it.

The table has the columns of the table that the OpenTelemetry Collector's ClickHouse exporter makes for
spans (otel_traces), so that DuckDB and ClickHouse are asked of one shape: a span's own fields in columns,
every attribute an entry of the map SpanAttributes with its value as text (a number as its digits, as the
exporter writes it), and the rows in that table's order (ServiceName, SpanName, Timestamp). The exporter's
columns for events and links are left out: the corpus has neither. convert.py's rendering has a column for
each attribute; a file like that is the truth's, not a store's, and is not what is loaded here.

Two things are not as the hard log test has them, because these spans are tens of kilobytes each:

- The hard log test writes one file by one COPY ... ORDER BY. Here that COPY runs out of DuckDB's memory
  within seconds (48 GB; at 16 threads and at 4, and sorting the rendering as it is, with no map, as well), so
  the table is written a piece at a time: the spans of one service and one span name, and of a share of
  their time where they hold more than --piece-bytes of text, each piece by its own COPY sorted by time.
  The files are numbered in the table's order; read in the order of their names they are the table sorted.
- A row group has 2,048 rows, one vector of DuckDB's, where DuckDB's default is 122,880: at the
  default a row group of model calls can be over 10 GiB.

--out gets the load's record: the seconds of all the COPYs together, the spans, the bytes given and
written, the peak memory of this process. The seconds are DuckDB's own load from Parquet to Parquet.
They are not the seconds of taking the tier's OTLP, which DuckDB never saw, and no MiB a second of OTLP
is given for it.
"""
import argparse
import glob
import json
import os
import re
import resource
import subprocess
import time

import duckdb

# The column of convert.py's rendering that each attribute is sent from, as convert.py has them.
STRINGS = [
    ("operation", "gen_ai.operation.name"), ("agent_name", "gen_ai.agent.name"), ("conversation_id", "gen_ai.conversation.id"),
    ("model", "gen_ai.request.model"), ("input_messages", "gen_ai.input.messages"), ("output_messages", "gen_ai.output.messages"),
    ("tool_definitions", "gen_ai.tool.definitions"), ("tool_name", "gen_ai.tool.name"), ("tool_call_id", "gen_ai.tool.call.id"),
    ("tool_type", "gen_ai.tool.type"), ("tool_arguments", "gen_ai.tool.call.arguments"), ("tool_result", "gen_ai.tool.call.result"),
    ("error_type", "error.type"), ("instance_id", "swe.instance.id"), ("repository", "swe.repository"),
    ("repository_license", "swe.repository.license"), ("language", "swe.language"), ("category", "swe.category"),
    ("task_set", "swe.task_set"), ("reasoning_effort", "swe.reasoning_effort"),
    ("finish_reasons", "gen_ai.response.finish_reasons"),     # an array, kept as its JSON text
]
NUMBERS = [
    ("input_characters", "agent_traces.input.characters"), ("output_characters", "agent_traces.output.characters"),
    ("exit_code", "process.exit.code"), ("resolved", "swe.resolved"), ("patch_files", "swe.patch.files"),
    ("patch_lines", "swe.patch.lines"), ("reference_files", "swe.reference_patch.files"), ("reference_lines", "swe.reference_patch.lines"),
]
BOOLEANS = [("thinking", "swe.thinking")]
KINDS = "case kind when 1 then 'Internal' when 2 then 'Server' when 3 then 'Client' when 4 then 'Producer' when 5 then 'Consumer' else 'Unspecified' end"
SORTED_BY = 'ServiceName, SpanName, "Timestamp"'
TEXT = " + ".join("coalesce(strlen(%s), 0)" % column for column in ("input_messages", "output_messages", "tool_definitions", "tool_arguments", "tool_result"))


def select(source, where):
    entries = ["{'key': '%s', 'value': %s}" % (key, column) for column, key in STRINGS]
    entries += ["{'key': '%s', 'value': cast(%s as varchar)}" % (key, column) for column, key in NUMBERS]
    entries += ["{'key': '%s', 'value': case %s when true then 'true' when false then 'false' end}" % (key, column) for column, key in BOOLEANS]
    return (
        'select make_timestamp_ns(start_us * 1000) as "Timestamp", trace_id as TraceId, span_id as SpanId, coalesce(parent_span_id, \'\') as ParentSpanId, '
        "'' as TraceState, name as SpanName, " + KINDS + " as SpanKind, service_name as ServiceName, "
        "map {'service.name': service_name, 'service.instance.id': service_instance_id} as ResourceAttributes, "
        "'siglake-benchmarks/agent-traces' as ScopeName, "
        "map_from_entries(list_filter([" + ", ".join(entries) + "], lambda entry: entry.value is not null)) as SpanAttributes, "
        "cast((end_us - start_us) * 1000 as ubigint) as Duration, "
        "case status_code when 2 then 'Error' when 1 then 'Ok' else 'Unset' end as StatusCode, coalesce(status_message, '') as StatusMessage "
        "from read_parquet('%s') where %s order by \"Timestamp\", SpanId" % (source, where))


def text(value):
    return "'" + value.replace("'", "''") + "'"


def pieces(db, source, most):
    """The table cut into pieces in its own order: (service, span name, first microsecond or None, the microsecond after the last or None)."""
    out = []
    for service, name, size in db.execute("select service_name, name, sum(%s) from read_parquet('%s') group by 1, 2 order by 1, 2" % (TEXT, source)).fetchall():
        shares = max(1, -(-int(size) // most))
        if shares == 1:
            out.append((service, name, None, None))
            continue
        cuts = db.execute("select quantile_disc(start_us, [%s]) from read_parquet('%s') where service_name = %s and name = %s" % (
            ", ".join("%r" % (k / shares) for k in range(1, shares)), source, text(service), text(name))).fetchone()[0]
        cuts = sorted(set(cuts))
        for low, high in zip([None] + cuts, cuts + [None]):
            out.append((service, name, low, high))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--spans", required=True)
    parser.add_argument("--to", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-west-2"))
    parser.add_argument("--threads", type=int, default=16)
    parser.add_argument("--memory", default="48GB")
    parser.add_argument("--row-group-size", type=int, default=2048, help="rows a row group; DuckDB's default is 122880")
    parser.add_argument("--piece-bytes", type=int, default=8 << 30, help="the most text of spans one COPY sorts")
    args = parser.parse_args()
    if os.path.exists(args.out):
        raise SystemExit("%s exists: a load writes a new record" % args.out)
    files = sorted(glob.glob(os.path.join(args.spans, "**", "*.spans.parquet"), recursive=True))
    given = sum(os.path.getsize(path) for path in files)
    os.makedirs(os.path.join(args.work, "spill"), exist_ok=True)
    db = duckdb.connect(config={"threads": args.threads, "memory_limit": args.memory, "temp_directory": os.path.join(args.work, "spill")})
    db.execute("set TimeZone = 'UTC'")
    if args.to.startswith("s3://"):
        db.execute("install httpfs")
        db.execute("install aws")
        db.execute("load httpfs")
        db.execute("load aws")
        db.execute("create secret (type s3, provider credential_chain, region '%s')" % args.region)
        db.execute("call enable_logging('HTTP')")     # DuckDB's own log of its requests to the store, counted below
    source = os.path.join(args.spans, "**", "*.spans.parquet")
    to = args.to.rstrip("/")
    spans = db.execute("select count(*) from read_parquet('%s')" % source).fetchone()[0]
    began = time.time()
    plan = pieces(db, source, args.piece_bytes)
    copies = []
    for number, (service, name, low, high) in enumerate(plan):
        where = "service_name = %s and name = %s" % (text(service), text(name))
        where += "" if low is None else " and start_us >= %d" % low
        where += "" if high is None else " and start_us < %d" % high
        copy = "copy (%s) to '%s/part-%05d.parquet' (format parquet, compression zstd, row_group_size %d)" % (select(source, where), to, number, args.row_group_size)
        at = time.time()
        db.execute(copy)
        copies.append({"file": "part-%05d.parquet" % number, "service": service, "span_name": name, "from_us": low, "before_us": high, "seconds": round(time.time() - at, 2)})
        print("%s %s %s: %.1f s" % (copies[-1]["file"], service, name, copies[-1]["seconds"]), flush=True)
    seconds = time.time() - began
    store = None
    if to.startswith("s3://"):
        requests, again = db.execute("select count(*), count(*) filter (where response.status is null) from duckdb_logs_parsed('HTTP')").fetchone()
        store = {"requests": int(requests), "made_again": int(again),
                 "what": "the HTTP requests of the COPYs by DuckDB's own log, and those of them the log has no answer for: "
                         "an attempt the store refused (503 Slow Down) or that broke off, which DuckDB then made again"}
    written, groups, stored = db.execute(
        "select sum(row_group_num_rows), count(*), sum(row_group_bytes) from (select distinct file_name, row_group_id, row_group_num_rows, row_group_bytes "
        "from parquet_metadata('%s/part-*.parquet'))" % to).fetchone()
    size = None
    if to.startswith("s3://"):
        listed = subprocess.run(["aws", "s3", "ls", "--recursive", "--summarize", to + "/"], capture_output=True, text=True).stdout
        found = re.search(r"Total Size:\s*(\d+)", listed)
        size = int(found.group(1)) if found else None
    else:
        size = sum(os.path.getsize(path) for path in glob.glob(to + "/part-*.parquet"))
    assert int(written) == spans, "the files hold %d spans of %d" % (written, spans)
    record = {
        "engine": "DuckDB %s" % duckdb.__version__,
        "what": "COPY from convert.py's Parquet rendering of the spans to sorted Parquet files, a piece at a time; no OTLP was sent",
        "spans": spans, "spans_written": int(written), "seconds": round(seconds, 1), "spans_per_second": round(spans / seconds),
        "given": {"files": len(files), "bytes": given, "what": "the spans as Parquet, as stored (zstd inside)"},
        "given_mib_per_second": round(given / 2**20 / seconds, 1),
        "written": {"files": len(copies), "row_groups": int(groups), "uncompressed_bytes_of_row_groups": int(stored), "bytes": size, "bytes_a_span": round(size / spans, 1) if size else None},
        "sorted_by": SORTED_BY, "row_group_size": args.row_group_size, "piece_bytes": args.piece_bytes, "threads": args.threads, "memory_limit": args.memory,
        "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024, "store_requests": store,
        "copy": copy.replace(source, "SPANS/**/*.spans.parquet").replace(to, "TABLE"), "copies": copies,
    }
    with open(args.out, "w") as handle:
        json.dump(record, handle, indent=1)
        handle.write("\n")
    print(json.dumps({key: value for key, value in record.items() if key not in ("copy", "copies")}))
    print("LOAD-DONE", flush=True)


if __name__ == "__main__":
    main()
