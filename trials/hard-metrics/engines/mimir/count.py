#!/usr/bin/env python3
"""count.py: what Mimir holds, counted against the corpus's manifest.

    count.py MANIFEST [--url http://127.0.0.1:9009] [--buckets] [--only METRIC] [--out FILE]

For each of the corpus's metrics Mimir is asked how many samples it holds of
the series that stand for the metric's points one for one (the metric's own
name with underscores; for a histogram its `_count` series), and that is set
beside the points the manifest counts. A histogram's `_sum` series is counted
too, and with --buckets its `_bucket` series bound by bound, each of which
should hold a sample for every point of the histogram.

Mimir does the counting: sum(count_over_time(...)) through its query API. The
span is asked a day at a time (an hour at a time for a corpus of under two
days) so that no one query is the whole corpus, and the days' counts are added
up here; the last of them takes in the span's last instant.

What cannot be counted this way: that a sample has the value and the time it
was sent with (the questions' answers speak to that), the buckets inside an
exponential histogram's sample, and the start times, which Mimir does not
keep. A point sent twice with one value would not show either: Mimir keeps
one sample for a series and a time.

Exit status 0 when every count is the corpus's.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from mimir_promql import KINDS, le, name, sel  # noqa: E402

BOUNDS = [0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 7.5, 10]   # http.server.request.duration's, as gen.py has them


def ask(url, query, at):
    req = urllib.request.Request(url + "/prometheus/api/v1/query", data=urllib.parse.urlencode(dict(query=query, time=at)).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            result = json.loads(r.read())["data"]["result"]
        return (int(float(result[0]["value"][1])) if result else 0), None
    except urllib.error.HTTPError as e:
        return None, e.read()[:400].decode("utf-8", "replace")
    except Exception as e:
        return None, repr(e)[:400]


def over_the_span(url, selector, m):
    """The samples of a selector over the corpus's span, a day (or an hour) at a time."""
    s0, s1 = m["span_start"], m["span_start"] + m["span_seconds"]
    chunk = 86400 if m["span_seconds"] >= 2 * 86400 else 3600
    total, began = 0, time.perf_counter()
    for a in range(s0, s1, chunk):
        b = min(a + chunk, s1)
        last = b == s1
        got, error = ask(url, f"sum(count_over_time({selector}[{(b - a) * 1000 + (1 if last else 0)}ms]))", b if last else b - 0.001)
        if error:
            return None, round(time.perf_counter() - began, 2), error
        total += got
    return total, round(time.perf_counter() - began, 2), None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("manifest")
    ap.add_argument("--url", default="http://127.0.0.1:9009")
    ap.add_argument("--buckets", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--out")
    args = ap.parse_args()
    m = json.load(open(args.manifest))
    rows, total, equal = [], 0, True
    for kind, metrics in KINDS.items():
        for metric in metrics:
            if args.only and metric != args.only:
                continue
            series = [name(metric, kind)]
            if kind == "histogram":
                series.append(name(metric) + "_sum")
                if args.buckets:
                    series += [sel(name(metric) + "_bucket", le=le(b)) for b in BOUNDS + [None]]
            for i, s in enumerate(series):
                want = m["by_metric"][metric]
                got, seconds, error = over_the_span(args.url, s, m)
                row = dict(metric=metric, kind=kind, series=s, samples=got, corpus_points=want, equal=got == want, seconds=seconds)
                if error:
                    row["error"] = error
                rows.append(row)
                equal = equal and got == want
                if i == 0 and got is not None:
                    total += got
                print(f"{metric:36s} {s:52s} {str(got):>12s} corpus {want:>12d} {'=' if got == want else 'NOT EQUAL'} {seconds:8.2f} s {error or ''}", flush=True)
    whole = equal and total == m["points"] if not args.only else equal
    print(f"samples of the series that stand for a point: {total}; the corpus's points: {m['points']}; every count equal: {whole}")
    if args.out:
        with open(args.out, "w") as f:
            json.dump(dict(points_counted=total, corpus_points=m["points"], every_count_equal=whole, rows=rows), f, indent=1)
    return 0 if whole else 1


if __name__ == "__main__":
    sys.exit(main())
