"""Send a siglake payload file to Loki's OTLP endpoint, request by request.

    loki_send.py <payload file>... --url http://127.0.0.1:3100/otlp/v1/logs \
        [--rows N] [--connections 16] --out sent.json

The payload file is the one Siglake's own loads are sent (siglake prep: the
corpus's Parquet files in arrival order, 2,000 rows to a request at most, each
frame a whole ExportLogsServiceRequest compressed with zstd). Every frame is
POSTed as it lies in the file, `Content-Type: application/x-protobuf` and
`Content-Encoding: zstd`, over keep-alive connections, in the file's order (a
frame is handed to whichever connection is free, so requests overtake each
other by at most the number of connections).

Nothing is sent twice. A reply that is not 2xx, or a connection that breaks,
stops the run and is reported: Loki may have taken part of such a request, so
sending it again could store rows twice.

--rows stops after exactly that many rows; it must fall on a frame's end.
"""
import argparse
import http.client
import json
import queue
import struct
import sys
import threading
import time
import urllib.parse

MAGIC = b"SIGLAKE2"
ZSTD = 2


def frames(paths, limit):
    """(rows, raw length, payload) of each frame of the files in turn, until `limit` rows have been given."""
    given = 0
    for path in paths:
        with open(path, "rb") as f:
            head = f.read(16)
            if head[:8] != MAGIC or head[8] != ZSTD:
                raise SystemExit(f"{path}: not a zstd payload file (header {head[:9]!r})")
            while limit is None or given < limit:
                h = f.read(12)
                if not h:
                    break
                length, rows, raw = struct.unpack("<III", h)
                if limit is not None and given + rows > limit:
                    raise SystemExit(f"--rows {limit} is inside a frame (frames end at {given} and {given + rows})")
                payload = f.read(length)
                if len(payload) != length:
                    raise SystemExit(f"{path}: cut short")
                given += rows
                yield rows, raw, payload
    if limit is not None and given != limit:
        raise SystemExit(f"the payload holds {given} rows, fewer than --rows {limit}")


class Sender:
    def __init__(self, url, connections, timeout):
        u = urllib.parse.urlsplit(url)
        self.host, self.port, self.path = u.hostname, u.port or 80, u.path
        self.timeout = timeout
        self.todo = queue.Queue(maxsize=connections * 2)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.rows = self.raw = self.sent_bytes = self.requests = 0
        self.statuses = {}
        self.failures = []
        self.slowest = 0.0
        self.threads = [threading.Thread(target=self.work, daemon=True) for _ in range(connections)]
        for t in self.threads:
            t.start()

    def work(self):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        headers = {"Content-Type": "application/x-protobuf", "Content-Encoding": "zstd"}
        while True:
            item = self.todo.get()
            if item is None:
                return
            if self.stop.is_set():
                continue
            rows, raw, payload = item
            began = time.perf_counter()
            try:
                conn.request("POST", self.path, body=payload, headers=headers)
                reply = conn.getresponse()
                body = reply.read()
                status = reply.status
            except (OSError, http.client.HTTPException) as error:
                with self.lock:
                    self.failures.append({"error": repr(error), "rows": rows})
                self.stop.set()
                continue
            took = time.perf_counter() - began
            with self.lock:
                self.statuses[status] = self.statuses.get(status, 0) + 1
                self.slowest = max(self.slowest, took)
                if 200 <= status < 300:
                    self.rows += rows
                    self.raw += raw
                    self.sent_bytes += len(payload)
                    self.requests += 1
                else:
                    self.failures.append({"status": status, "body": body[:600].decode(errors="replace"), "rows": rows})
                    self.stop.set()

    def close(self):
        for _ in self.threads:
            self.todo.put(None)
        for t in self.threads:
            t.join()


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("payload", nargs="+")
    cli.add_argument("--url", default="http://127.0.0.1:3100/otlp/v1/logs")
    cli.add_argument("--rows", type=int)
    cli.add_argument("--connections", type=int, default=16)
    cli.add_argument("--timeout", type=float, default=900)
    cli.add_argument("--every", type=float, default=30, help="seconds between progress lines")
    cli.add_argument("--out", required=True)
    args = cli.parse_args()

    sender = Sender(args.url, args.connections, args.timeout)
    started_at, began = time.time(), time.perf_counter()
    shown = began
    for item in frames(args.payload, args.rows):
        if sender.stop.is_set():
            break
        sender.todo.put(item)
        now = time.perf_counter()
        if now - shown >= args.every:
            shown = now
            with sender.lock:
                rows, raw = sender.rows, sender.raw
            print(f"{now - began:9.1f} s  {rows:>13,} rows  {rows / (now - began):>9,.0f} rows/s  "
                  f"{raw / 2**20 / (now - began):7.1f} MiB/s of OTLP", flush=True)
    sender.close()
    seconds = time.perf_counter() - began
    out = {
        "url": args.url, "payload": args.payload, "connections": args.connections,
        "started_at": started_at, "seconds": seconds,
        "requests": sender.requests, "rows": sender.rows,
        "otlp_bytes": sender.raw, "sent_bytes_zstd": sender.sent_bytes,
        "rows_per_second": sender.rows / seconds, "otlp_mib_per_second": sender.raw / 2**20 / seconds,
        "statuses": {str(k): v for k, v in sorted(sender.statuses.items())},
        "slowest_request_seconds": sender.slowest, "failures": sender.failures[:20],
    }
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(json.dumps({k: out[k] for k in ("requests", "rows", "seconds", "rows_per_second", "otlp_mib_per_second", "statuses")}))
    if sender.failures or (args.rows is not None and sender.rows != args.rows):
        print("FAILED:", json.dumps(sender.failures[:3]), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
