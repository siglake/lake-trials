#!/usr/bin/env python3
"""The record of a Hippodrome run of ours, from what run.sh left: SearchBench's round files and the answers beside them.

    record.py --files <prefix> --load-record <SearchBench's results/load/*.json> --truth <hippodrome-truth.json>
              --engine-name "Quickwit 0.9.3" --source ... --note ... --machine m8gd.4xlarge --region us-west-2 -o hippodrome-1b-quickwit.json

<prefix> is what stands before round-N.json, round-N-metrics.jsonl and round-N.results.log (or .results.log.gz): run.sh's
state directory with its slash, or ../records/hippodrome-1b-quickwit- for the files kept here. --keep <prefix> writes the
answers there as they are kept: of a row its time, service and severity, which are what is compared, and not its text.

The statistics are the publisher's, over the 57 queries its four published engines answer: a query's cold time is the
median of the rounds' first tries; its warm time is the lower of the medians of the second and of the third tries; an
engine's is the geometric mean over the 57. GETs and bytes are medians of the rounds, of the first try and of the second.

The answers. SearchBench keeps one try's answer of each query a round (round-N.results.log) and compares it with nothing.
Here each is compared with DuckDB's answer over the same Parquet file (bench/hippodrome-truth.json of
https://github.com/siglake/siglake, the reference that Siglake's own answers are held to):
- a count, the number;
- a group-by, every group with its count (the adapter prints the outer groups of the one query with two keys, Q67, so
  that one is compared by its outer groups);
- the newest hundred rows (Q68 to Q75), the hundred times to the millisecond, newest first, and each row's service and
  severity. The adapter keeps a row's time to the millisecond, so rows of one millisecond stand in no order;
- any hundred rows (Q76 to Q83), that a hundred rows came back and that each is of the service the query names.

A query with a compared answer that is not the reference's is failed, as on the hard corpus: its times stay in its own entry,
which says so, and the means and the sums are over the others.
"""
import argparse
import collections
import datetime
import gzip
import hashlib
import json
import os
import re
from statistics import geometric_mean, median

FAMILIES = {"count": 28, "group_by": 13, "recent": 16}
SERVICE = {"Q68": "checkout", "Q72": "payment", "Q73": "cart", "Q76": "checkout", "Q80": "payment", "Q81": "cart"}


def answers(path):
    """What each query printed, by id: the adapter's lines, or None where it gave an error."""
    held = {}
    with (open(path, encoding="utf-8") if os.path.exists(path) else gzip.open(path + ".gz", "rt", encoding="utf-8")) as log:
        parts = re.split(r"(?m)^===== (?=Q\d+ \()", log.read())[1:]
    for part in parts:
        head, _, rest = part.partition("\n")
        number, rows = re.match(r"Q(\d+) \(rows: (\w+)\)", head).groups()
        body = rest.split("----- result -----\n", 1)[1].rstrip("\n") if "----- result -----\n" in rest else ""
        held[f"Q{int(number):02d}"] = None if rows == "err" else body.split("\n")
    return held


def keep(source, target):
    """The answers in the adapter's own layout, each row cut to the fields that are compared: no text of the corpus."""
    lines = []
    with open(source, encoding="utf-8") as log:
        for line in log:
            row = json.loads(line) if '"ServiceName": ' in line and line.startswith("{") and not line.startswith('{"query"') else None
            lines.append(line if row is None else json.dumps({key: row[key] for key in ("Timestamp", "ServiceName", "SeverityText") if key in row}) + "\n")
    with open(target, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as out:
        out.write("".join(lines).encode())


def milliseconds(value):
    """A time as the engine or the reference writes it, in whole milliseconds since 1970."""
    if isinstance(value, dict):
        return value["us"] // 1000
    if isinstance(value, (int, float)):
        return int(value)
    text = re.sub(r"(\.\d{1,6})\d*", r"\1", value.replace("Z", "+00:00"))
    moment = datetime.datetime.fromisoformat(text)
    moment = moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)
    return (moment - datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)) // datetime.timedelta(milliseconds=1)


def verdict(ident, truth, lines):
    """None where the answer is the reference's, else what differs, in words."""
    if lines is None:
        return "no answer"
    if truth["kind"] == "qualifying_rows":
        rows = [json.loads(line) for line in lines]
        if len(rows) != 100:
            return f"{len(rows)} rows, not 100"
        wrong = [r.get("ServiceName") for r in rows if ident in SERVICE and r.get("ServiceName") != SERVICE[ident]]
        return f"{len(wrong)} rows of another service" if wrong else None
    expected = truth["rows"]
    if len(expected) == 1 and len(expected[0]) == 1:
        return None if lines == [str(expected[0][0])] else f"{lines[0]} where the reference has {expected[0][0]}"
    rows = [json.loads(line) for line in lines]
    if len(expected) == 100 and "doc_count" not in rows[0]:
        mine = [milliseconds(r["Timestamp"]) for r in rows]
        theirs = [milliseconds(r[0]) for r in expected]
        if mine != theirs:
            return "the hundred times differ"
        # Of the oldest millisecond the reference holds some of the rows and the engine may give others.
        full = [(milliseconds(r["Timestamp"]), r.get("ServiceName") or "", r.get("SeverityText") or "") for r in rows if milliseconds(r["Timestamp"]) != theirs[-1]]
        held = [(milliseconds(r[0]), r[1], r[2]) for r in expected if milliseconds(r[0]) != theirs[-1]]
        return None if collections.Counter(full) == collections.Counter(held) else "a row's service or severity differs"
    outer = collections.Counter()
    for row in expected:
        outer[milliseconds(row[0]) if isinstance(row[0], dict) else row[0]] += row[-1]
    timed = isinstance(expected[0][0], dict)
    mine = collections.Counter()
    for row in rows:
        mine[milliseconds(row["key"]) if timed else row["key"]] += row["doc_count"]
    if mine == outer:
        return None
    apart = sorted(set(mine.items()) ^ set(outer.items()), key=str)
    return f"{len(apart)} groups differ: {apart[:4]}"


def main():
    cli = argparse.ArgumentParser()
    for name in ("files", "load-record", "truth", "engine-name", "source", "machine", "region"):
        cli.add_argument("--" + name, required=True)
    cli.add_argument("--rounds", type=int, default=3)
    cli.add_argument("--keep")
    cli.add_argument("--note", action="append", default=[])
    cli.add_argument("--settings-apart", help="a file with the mark of that name (lake-trials/README.md)")
    cli.add_argument("-o", "--output", required=True)
    args = cli.parse_args()
    raw = open(args.truth, "rb").read()
    truth = {t["id"]: t for t in json.loads(raw)}
    rounds = [json.load(open(f"{args.files}round-{n}.json")) for n in range(1, args.rounds + 1)]
    load = json.load(open(args.load_record))
    at = [{t["id"]: i for i, t in enumerate(r["query_tags"])} for r in rounds]
    assert collections.Counter(rounds[0]["query_tags"][at[0][q]]["task"] for q in truth) == FAMILIES
    for r in rounds:
        assert (r["load_time"], r["data_size"], r["version"]) == (load["load_time"], load["data_size"], load["engine_version"])
    for n in range(1, args.rounds + 1) if args.keep else ():
        keep(f"{args.files}round-{n}.results.log", f"{args.keep}round-{n}.results.log.gz")
    given = [answers(f"{args.files}round-{n}.results.log") for n in range(1, args.rounds + 1)]
    # The counters are one line a try, in the order asked; a query the adapter does not support writes none.
    reads = []
    for number, r in enumerate(rounds, 1):
        lines = [json.loads(line) for line in open(f"{args.files}round-{number}-metrics.jsonl")]
        ran = [t["id"] for t, tries in zip(r["query_tags"], r["result"]) if tries[0] is not None]
        assert len(lines) == 3 * len(ran), f"round {number}: {len(lines)} counter lines for {len(ran)} queries"
        reads.append({q: lines[3 * i:3 * i + 3] for i, q in enumerate(ran)})
    queries, differ = {}, {}
    for q in truth:
        tries = [r["result"][i[q]] for r, i in zip(rounds, at)]
        assert all(len(t) == 3 and all(v is not None for v in t) for t in tries), f"{q} has a try without an answer: {tries}"
        first, second, third = (median(t[k] for t in tries) for k in range(3))
        cpu = [r["cpu"][i[q]] for r, i in zip(rounds, at)] if "cpu" in rounds[0] else None
        entry = {"cold_ms": round(first * 1000, 6), "hot_ms": round(min(second, third) * 1000, 6),
                 "cold_cpu_seconds": median(c[0] for c in cpu) if cpu else None, "hot_cpu_seconds": median(c[1] for c in cpu) if cpu else None}
        for mode, k in (("cold", 0), ("hot", 1)):
            for key in ("gets", "bytes"):
                entry[f"{mode}_{key}"] = int(median(r[q][k][key] for r in reads))
        queries[q] = entry
        said = [verdict(q, truth[q], g.get(q)) for g in given]
        if any(said):
            differ[q] = said
            entry.update(failed="wrong_answer", compared=len(said), compared_equal=said.count(None))
    right = [entry for entry in queries.values() if "failed" not in entry]
    total = lambda key: None if any(e[key] is None for e in right) else sum(e[key] for e in right)
    record = {
        "source": args.source, "engine": args.engine_name, "version": load["engine_version"].lstrip("v"), "date": rounds[0]["date"],
        "machine": args.machine, "region": args.region, "rows": 1_000_000_000, "rounds": len(rounds),
        "rule": "before every query the engine is stopped, the page cache dropped and the engine started, and the query is then tried three times with 60 seconds each, which is SearchBench's rule",
        "load": {"seconds": load["load_time"], "engine_cpu_seconds": load.get("load_cpu_containers"), "client_cpu_seconds": load.get("load_cpu_procs"), "phases": load.get("phases")},
        "stored": {"bytes": load["data_size"], "units": load["storage_units"]},
        "cold_ms": geometric_mean(e["cold_ms"] for e in right), "hot_ms": geometric_mean(e["hot_ms"] for e in right),
        **{f"{mode}_{key}": total(f"{mode}_{key}") for mode in ("cold", "hot") for key in ("cpu_seconds", "gets", "bytes")},
        "checked": {"queries": len(queries), "right": len(right), "answers": len(queries) * len(rounds), "equal": sum(v is None for q in truth for v in differ.get(q, [None] * len(rounds))),
                    "reference": "DuckDB over the same Parquet file: bench/hippodrome-truth.json of https://github.com/siglake/siglake", "reference_sha256": hashlib.sha256(raw).hexdigest(),
                    "differ": differ},
        **({"settings_apart": json.load(open(args.settings_apart))} if args.settings_apart else {}),
        "notes": args.note, "queries": queries}
    with open(args.output, "w") as f:
        json.dump(record, f, indent=1)
        f.write("\n")
    print(f"{args.output}: {record['cold_ms']:.1f} ms cold, {record['hot_ms']:.1f} warm over the {len(right)} of {len(queries)} it answered right; {record['checked']['equal']} of {record['checked']['answers']} answers the reference's")
    for q, said in differ.items():
        print(" differs", q, said)


if __name__ == "__main__":
    main()
