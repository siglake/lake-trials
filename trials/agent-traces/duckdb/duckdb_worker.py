#!/usr/bin/env python3
"""DuckDB over the Parquet files duckdb_load.py wrote, answering SQL over HTTP for questions.py.

    duckdb_worker.py --table s3://BUCKET/PREFIX/traces --work DIR [--listen 127.0.0.1:7281]
                     [--region us-west-2] [--threads 16] [--memory 48GB]

One process, one connection, one request at a time. It lays the view `traces` over the files (which reads
their footers and no rows) and then listens:

    GET  /api/v1/tables     the view's name: the worker is ready
    POST /api/v1/sql        {"query": SQL} -> {"rows": [{column: value}], "row_count", "truncated": false, "stats": {"elapsed_ms"}}
    GET  /api/v1/account    {"gets", "bytes", "again"}: the GETs of the last answer and the bytes they brought,
                            counted from DuckDB's own log of its HTTP requests after that answer was sent; and
                            the requests that log has no answer for. It logs so an attempt the store refused
                            (a 503 Slow Down, tried against a server that gives one) or that broke off, which
                            DuckDB then made again: the log does not say which of the two it was.

The settings are those this repository's hard log test asks DuckDB with: DuckDB's cache of what it has
read from remote files off, so that every request reads its data from the object store; its caches of
Parquet footers and of object metadata on; 16 threads, 48 GB.
"""
import argparse
import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import duckdb


def connect(args):
    os.makedirs(os.path.join(args.work, "spill"), exist_ok=True)
    db = duckdb.connect(config={"threads": args.threads, "memory_limit": args.memory, "temp_directory": os.path.join(args.work, "spill")})
    db.execute("set TimeZone = 'UTC'")
    db.execute("set enable_external_file_cache = false")
    db.execute("set parquet_metadata_cache = true")
    db.execute("set enable_http_metadata_cache = true")
    if args.table.startswith("s3://"):
        db.execute("load httpfs")
        db.execute("load aws")
        db.execute("create secret (type s3, provider credential_chain, region '%s')" % args.region)
        db.execute("call enable_logging('HTTP')")
    db.execute("create view traces as select * from read_parquet('%s/part-*.parquet')" % args.table.rstrip("/"))
    return db


def reads(db):
    """GETs and the bytes they brought since the last call, from DuckDB's log of its HTTP requests."""
    try:
        gets, size, again = db.execute(
            "select count(*) filter (where request.type = 'GET'), "
            "coalesce(sum(try_cast(response.headers['Content-Length'] as bigint)) filter (where request.type = 'GET'), 0), "
            "count(*) filter (where response.status is null) "
            "from duckdb_logs_parsed('HTTP')").fetchone()
        db.execute("call truncate_duckdb_logs()")
        return {"gets": int(gets), "bytes": int(size), "again": int(again)}
    except duckdb.Error:
        return {"gets": None, "bytes": None, "again": None}


def plain(value):
    if isinstance(value, dict) and set(value) == {"key", "value"} and isinstance(value["key"], list):
        return dict(zip(value["key"], value["value"]))     # a map, as some versions hand it over
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--table", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--listen", default="127.0.0.1:7281")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-west-2"))
    parser.add_argument("--threads", type=int, default=16)
    parser.add_argument("--memory", default="48GB")
    args = parser.parse_args()
    db = connect(args)
    state = {"account": reads(db)}     # the footer's reads are not a request's

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def reply(self, code, body):
            data = json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()

        def do_GET(self):
            if self.path == "/api/v1/tables":
                self.reply(200, {"tables": ["traces"]})
            elif self.path == "/api/v1/account":
                self.reply(200, state["account"])
            else:
                self.reply(404, {"error": "no such path"})

        def do_POST(self):
            if self.path != "/api/v1/sql":
                return self.reply(404, {"error": "no such path"})
            try:
                query = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))["query"]
                began = time.perf_counter()
                cursor = db.execute(query)
                columns = [column[0] for column in cursor.description]
                rows = [{name: plain(value) for name, value in zip(columns, row)} for row in cursor.fetchall()]
                elapsed = (time.perf_counter() - began) * 1000
                self.reply(200, {"rows": rows, "row_count": len(rows), "truncated": False, "stats": {"elapsed_ms": round(elapsed, 3)}})
            except Exception as error:   # the asker records what was said
                try:
                    self.reply(500, {"error": "%s: %s" % (type(error).__name__, error)})
                except OSError:
                    pass
            state["account"] = reads(db)     # after the answer has gone: outside the asker's clock

        def log_message(self, *arguments):
            pass

    host, port = args.listen.rsplit(":", 1)
    HTTPServer((host, int(port)), Handler).serve_forever()


if __name__ == "__main__":
    main()
