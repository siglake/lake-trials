#!/usr/bin/env python3
"""send.py: a corpus's requests posted to an OTLP/HTTP metrics endpoint, in the file's order.

    send.py --file REQUESTS --url http://127.0.0.1:9009/otlp/v1/metrics --out sender.json [--connections 16]

REQUESTS is one file of requests as gen.py writes it (`gen.py payload`): a
header of 16 bytes, then for each request three little-endian 32-bit numbers
(compressed length, data points, uncompressed length) and the zstd body. Each
body is posted as it is, `content-type: application/x-protobuf` and
`content-encoding: zstd`. The requests are taken from the file in its order by
--connections connections, each sending one at a time and waiting for its
answer however long it takes: what `siglake loadgen` does for the other
stores' records, which cannot be used here because it posts to /v1/metrics and
this endpoint is at another path.

What is counted, and written to --out when the last answer is in:

  acknowledged   requests answered 200, their points and their bytes of OTLP
                 before compression
  refused        requests answered with any other status that OTLP/HTTP says
                 is not to be sent again (400 and the like), by status, with
                 the points in them. The store may have kept part of such a
                 request: what it holds is counted from the store itself.
  sent_again     sendings that were answered 429, 502, 503 or 504, or not
                 answered at all, after which the same request was sent again
                 (after the answer's Retry-After if it has one, otherwise
                 after 1 s, doubling to 30 s), until it was answered otherwise.

--log keeps one line for each answer that was not 200 (the first 2,000), and
--progress a line every ten seconds.
"""
import argparse
import collections
import http.client
import json
import queue
import re
import struct
import threading
import time
import urllib.parse

HEADER = b"SIGLAKE2" + bytes([2]) + bytes(7)
AGAIN = (429, 502, 503, 504)


def frames(path, limit):
    with open(path, "rb") as f:
        assert f.read(16) == HEADER, "not a file of zstd requests"
        n = 0
        while True:
            head = f.read(12)
            if len(head) < 12 or (limit and n >= limit):
                return
            size, points, raw = struct.unpack("<III", head)
            yield f.read(size), points, raw
            n += 1


class Count:
    def __init__(self):
        self.lock = threading.Lock()
        self.n = collections.Counter()
        self.status = collections.Counter()
        self.said = collections.Counter()
        self.kept = []
        self.last_answer = None

    def answer(self, status, points, raw, body, waited):
        with self.lock:
            self.last_answer = time.time()
            if status == 200:
                self.n["acknowledged_requests"] += 1
                self.n["acknowledged_points"] += points
                self.n["acknowledged_otlp_bytes"] += raw
                return
            text = body[:600].decode("utf-8", "replace") if body else ""
            self.status[str(status)] += 1
            self.said[re.sub(r"\d+", "N", text)[:240]] += 1
            if status in AGAIN or status == 0:
                self.n["sent_again"] += 1
                self.n["seconds_waited_before_sending_again"] += waited
            else:
                self.n["refused_requests"] += 1
                self.n["refused_points"] += points
                self.n["refused_otlp_bytes"] += raw
            if len(self.kept) < 2000:
                self.kept.append(dict(t=round(self.last_answer, 3), status=status, points=points, said=text))


def worker(args, q, count):
    u = urllib.parse.urlsplit(args.url)
    headers = {"content-type": "application/x-protobuf", "content-encoding": "zstd"}
    conn = None
    while True:
        item = q.get()
        if item is None:
            return
        body, points, raw = item
        wait = 1.0
        while True:
            try:
                if conn is None:
                    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=None)
                conn.request("POST", u.path, body=body, headers=headers)
                r = conn.getresponse()
                said = r.read()
                status, after = r.status, r.getheader("retry-after")
            except (OSError, http.client.HTTPException) as e:
                status, said, after = 0, repr(e).encode(), None
                try:
                    conn.close()
                except Exception:
                    pass
                conn = None
            again = status in AGAIN or status == 0
            pause = min(float(after), 30.0) if again and after and after.replace(".", "", 1).isdigit() else wait
            count.answer(status, points, raw, said, pause if again else 0.0)
            if not again:
                break
            time.sleep(pause)
            wait = min(wait * 2, 30.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--connections", type=int, default=16)
    ap.add_argument("--requests", type=int, default=0, help="send only the first so many")
    ap.add_argument("--log")
    ap.add_argument("--progress")
    args = ap.parse_args()
    q, count = queue.Queue(maxsize=4 * args.connections), Count()
    threads = [threading.Thread(target=worker, args=(args, q, count), daemon=True) for _ in range(args.connections)]
    began, started = time.time(), time.perf_counter()
    for t in threads:
        t.start()
    sent = collections.Counter()
    progress = open(args.progress, "w") if args.progress else None
    shown = started
    for body, points, raw in frames(args.file, args.requests):
        q.put((body, points, raw))
        sent["requests"] += 1
        sent["points"] += points
        sent["otlp_bytes"] += raw
        sent["compressed_bytes"] += len(body)
        now = time.perf_counter()
        if progress and now - shown >= 10:
            shown = now
            with count.lock:
                progress.write(json.dumps(dict(t=round(now - started, 1), taken=dict(sent), **count.n, status=dict(count.status))) + "\n")
            progress.flush()
    for _ in threads:
        q.put(None)
    for t in threads:
        t.join()
    seconds = time.perf_counter() - started
    n = count.n
    out = dict(sender="send.py", url=args.url, connections=args.connections, started_unix=began, last_answer_unix=count.last_answer, seconds=seconds,
               requests=sent["requests"], points=sent["points"], otlp_bytes=sent["otlp_bytes"], compressed_bytes=sent["compressed_bytes"],
               acknowledged_requests=n["acknowledged_requests"], acknowledged_points=n["acknowledged_points"], acknowledged_otlp_bytes=n["acknowledged_otlp_bytes"],
               acknowledged_points_per_second=n["acknowledged_points"] / seconds, acknowledged_otlp_mib_per_second=n["acknowledged_otlp_bytes"] / seconds / 2 ** 20,
               refused_requests=n["refused_requests"], refused_points=n["refused_points"], refused_otlp_bytes=n["refused_otlp_bytes"],
               sent_again=n["sent_again"], seconds_waited_before_sending_again=n["seconds_waited_before_sending_again"],
               answers_not_200_by_status=dict(count.status), answers_not_200_by_what_was_said=dict(count.said.most_common(40)))
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1)
    if args.log:
        with open(args.log, "w") as f:
            for line in count.kept:
                f.write(json.dumps(line) + "\n")
    print("SENDER-DONE", json.dumps({k: v for k, v in out.items() if k != "answers_not_200_by_what_was_said"}))


if __name__ == "__main__":
    main()
