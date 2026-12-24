#!/usr/bin/env python3
"""serve.py: DuckDB as a store under the hard metrics test.

    serve.py load  --points 'DIR/points-*.parquet' --to s3://BUCKET/PREFIX/points.parquet --out load.json
    serve.py serve --from s3://BUCKET/PREFIX/points.parquet [--listen 127.0.0.1:7281] [--data-cache false]

DuckDB itself has no OTLP receiver (a community extension, otlp, adds one; it
was not used or tried), so it is not sent the requests. It is given the
generator's Parquet of the same points, as the hard log test gives it that
corpus's Parquet, without the three columns that are no part of what a store
is sent: `series`, the generator's own number for a series, and `arrival` and
`sent_ns`, which say how a point was sent. That Parquet is narrower than the
requests: the attributes that are the same for every point of a metric or
follow from the others are not in it (the test's README, "The files").

load   one COPY of those files, sorted by metric and time, into one Parquet
       file (Zstandard, row groups of 122,880 rows, DuckDB's own size), which
       is the table. The hard log test's DuckDB was loaded so, sorted by
       service and time; no publisher's adapter says how to sort metrics, and
       metric and time is what ClickHouse's exporter orders its tables by.
       The time written is from the COPY's start until it has returned and
       the file's rows have been counted from where it lies.
serve  a worker that holds one connection, binds the file as the view `points`
       and answers the asker of questions.py in the form of a Siglake reader:
       POST /api/v1/sql {"query": ...} gives {"rows": [...], "row_count": n},
       GET /readyz says the view is bound, and GET /account gives the GETs and
       the bytes of the last request, counted from DuckDB's HTTP log after the
       answer has gone.

The worker's settings are those the hard log test's DuckDB ran with: every
processor, 48 GB, the cache of data read from remote files off (DuckDB has it
on unless told), the caches of Parquet footers and of object metadata on.
--data-cache true leaves DuckDB's cache of data on, for a run that says so.
S3 credentials are the machine's own, by DuckDB's credential chain.
"""
import argparse
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import duckdb

NOT_SENT = "series, arrival, sent_ns"


def connect(args, logging):
    con = duckdb.connect(config={"threads": args.threads, "memory_limit": args.memory_limit, "temp_directory": args.spill})
    con.execute("SET TimeZone = 'UTC'")
    con.execute(f"SET enable_external_file_cache = {args.data_cache}")
    con.execute("SET parquet_metadata_cache = true")
    con.execute("SET enable_http_metadata_cache = true")
    con.execute("INSTALL httpfs")
    con.execute("INSTALL aws")
    con.execute("LOAD httpfs")
    con.execute("LOAD aws")
    con.execute(f"CREATE SECRET (TYPE s3, REGION '{args.region}', PROVIDER credential_chain)")
    if logging:
        con.execute("CALL enable_logging('HTTP')")
    return con


def about(con, args):
    return dict(duckdb=duckdb.__version__, threads=args.threads, memory_limit=args.memory_limit, data_cache=args.data_cache,
                parquet_metadata_cache="true", http_metadata_cache="true",
                extensions={name: version for name, version in con.execute(
                    "SELECT extension_name, extension_version FROM duckdb_extensions() WHERE loaded AND extension_name IN ('httpfs', 'aws', 'parquet')").fetchall()})


def load(args):
    con = connect(args, False)
    began = time.time()
    started = time.perf_counter()
    con.execute(f"COPY (SELECT * EXCLUDE ({NOT_SENT}) FROM read_parquet('{args.points}') ORDER BY metric, time_ns) "
                f"TO '{args.to}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)")
    copied = time.perf_counter() - started
    rows = con.execute(f"SELECT count(*) FROM read_parquet('{args.to}')").fetchone()[0]
    counted = time.perf_counter() - started
    groups, size = con.execute(f"SELECT count(DISTINCT row_group_id), sum(DISTINCT row_group_bytes) FROM parquet_metadata('{args.to}')").fetchone()
    out = dict(engine="duckdb", started_unix=began, copy_seconds=copied, visible_seconds=counted, settled_seconds=counted, quiet_seconds=0, rows=rows,
               row_groups=groups, sorted_by="metric, time_ns", columns_not_given=NOT_SENT.split(", "), about=about(con, args))
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1)
    print("LOAD-DONE", json.dumps(out))


class Worker:
    def __init__(self, args):
        self.args, self.lock, self.last = args, threading.Lock(), None
        self.con = connect(args, True)
        self.con.execute(f"CREATE VIEW {args.view} AS SELECT * FROM read_parquet('{args.source}')")
        self.con.execute(f"DESCRIBE {args.view}").fetchall()   # binds the file: its footer is read here, before the worker says it is ready

    def ask(self, sql):
        with self.lock:
            started = time.perf_counter()
            cur = self.con.execute(sql)
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            self.last = (time.perf_counter() - started) * 1000
            return rows

    def account(self):
        """GETs and the bytes they brought since the last account: the request just answered, and before the first one
        the binding of the view."""
        with self.lock:
            gets, size = self.con.execute(
                "SELECT count(*) FILTER (WHERE request.type = 'GET'), "
                "coalesce(sum(TRY_CAST(response.headers['Content-Length'] AS BIGINT)) FILTER (WHERE request.type = 'GET'), 0) "
                "FROM duckdb_logs_parsed('HTTP')").fetchone()
            self.con.execute("CALL truncate_duckdb_logs()")
            return dict(gets=gets, bytes=size, elapsed_ms=self.last)


def serve(args):
    worker = Worker(args)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def reply(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/readyz":
                self.reply(200, {"ready": True})
            elif self.path == "/account":
                self.reply(200, worker.account())
            elif self.path == "/about":
                self.reply(200, dict(about(worker.con, args), source="one Parquet file", view=args.view))
            else:
                self.reply(404, {"error": "no such address"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
            try:
                rows = worker.ask(body["query"])
            except Exception as e:   # DuckDB's own words, as an engine's refusal
                self.reply(500, {"error": str(e)[:1500]})
                return
            self.reply(200, {"rows": rows, "row_count": len(rows)})

        def log_message(self, *_):
            pass

    host, port = args.listen.rsplit(":", 1)
    with ThreadingHTTPServer((host, int(port)), Handler) as httpd:
        httpd.serve_forever()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["load", "serve"])
    ap.add_argument("--points")
    ap.add_argument("--to")
    ap.add_argument("--out")
    ap.add_argument("--from", dest="source")
    ap.add_argument("--view", default="points")
    ap.add_argument("--listen", default="127.0.0.1:7281")
    ap.add_argument("--threads", type=int, default=os.cpu_count())
    ap.add_argument("--memory-limit", default="48GB")
    ap.add_argument("--data-cache", default="false", choices=["true", "false"])
    ap.add_argument("--spill", default="/data/hm/duckdb-spill")
    ap.add_argument("--region", default=os.environ.get("AWS_REGION", "us-west-2"))
    args = ap.parse_args()
    load(args) if args.command == "load" else serve(args)


if __name__ == "__main__":
    main()
