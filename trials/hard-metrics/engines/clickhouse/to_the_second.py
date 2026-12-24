#!/usr/bin/env python3
"""to_the_second.py MANIFEST TRUTH [URL]: are ClickHouse's answers to m01 and m15 the truth's but for the fraction of a second?

The tables that the OpenTelemetry Collector's exporter makes keep a point's
time to the second, so the answers to the two questions that answer with a
point's own time cannot be the truth's, and the test's verdict on them is that
they are not. This asks the two as questions.py asks them, cuts the truth's
times down to the whole second, and compares by the test's own rule. What it
prints is kept in a record beside the verdict, as `to_the_second`, and changes
nothing of the verdict.
"""
import json
import os
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import questions  # noqa: E402

TIME = {"m01": "time_ns", "m15": "last_time_ns"}   # the column each answers a point's own time in
SECOND = 1_000_000_000


def main():
    m, truth = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
    url = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8123"
    d = questions.ClickHouse("default")
    out = {}
    for q in questions.questions(m):
        column = TIME.get(q["id"])
        if not column:
            continue
        req = urllib.request.Request(url + "/?" + urllib.parse.urlencode(dict(default_format="JSON", output_format_json_quote_64bit_integers=0)),
                                     data=q["sql"](d).encode(), method="POST")
        got = json.loads(urllib.request.urlopen(req, timeout=300).read())["data"]
        want = truth["answers"][q["id"]]["rows"]
        as_it_is, _ = questions.compare(q, want, got)
        cut = [dict(r, **{column: r[column] // SECOND * SECOND}) for r in want]
        to_the_second, _ = questions.compare(q, cut, got)
        out[q["id"]] = dict(rows=len(got), truth_rows=len(want), difference=as_it_is, difference_with_the_truth_cut_to_the_second=to_the_second,
                            truth_times_on_a_whole_second=sum(r[column] % SECOND == 0 for r in want))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
