#!/usr/bin/env python3
"""Collect the other engines' forms of the hard log corpus's questions.

The trials harness writes every question in each engine's own language
(`trials/hard/ops.py` for the sixteen operations, `trials/hard/shaped.py` for
the 41 queries). This script asks the harness to print them and keeps the
text in `web/sources/engine-queries.json`, which `build_data.py` reads. It
keeps the forms of the engines named in ENGINES and of no other.

Quickwit is asked the sixteen operations through its Elasticsearch-compatible
API by the harness's adapter for that API
(`bench/hippodrome_stress/scale_query_adapters.py`). ops.py prints them too,
since 24 December 2026; here they are taken, as before, by calling that adapter
with a sender that keeps what it is given, and they are kept under Quickwit's
name alone.

    python3 web/scripts/collect_engine_queries.py --trials trials
    python3 web/scripts/collect_engine_queries.py --trials trials --check
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "sources", "engine-queries.json")

# The engines whose forms are kept, by set of questions.
ENGINES = {
    "operations": ("clickhouse", "duckdb", "opensearch", "loki"),
    "shaped": ("quickwit", "clickhouse", "duckdb", "opensearch", "loki"),
}
# The id an engine has in the site's records, where it is not the harness's name.
RECORD_ID = {"quickwit": "quickwit-oss"}
HASHED = ("hard/ops.py", "hard/shaped.py", "hard/shaped/queries.json", "../bench/hippodrome_stress/scale_query_adapters.py", "../bench/hippodrome_stress/scale_query_contract.py")

# What the adapter's asker does with the replies, where a request alone is not the answer. Read from the adapter's code.
ASKER = {
    "distinct_tenants": "The asker counts the buckets. A reply that leaves a bucket out or gives approximate counts is refused.",
    "top_services": "The asker orders every bucket by its rows, the larger first and names ascending among equals, and keeps the first 20. "
                    "A reply that leaves a bucket out or gives approximate counts is refused.",
    "latest_25": "The second request reads every row at or after the time of the 25th, a scroll of a thousand rows a page; "
                 "the asker orders them by time, the newest first and SpanId ascending among equals, and keeps the first 25.",
}
# A stand-in for the time the first reply gives, so that the second request can be shown.
CUTOFF = 4102444800123456
CAPTURE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import scale_query_adapters as adapters
from scale_query_contract import QUERIES
cutoff = int(sys.argv[2])
out = {}
for name in QUERIES:
    sent = []
    def post(endpoint, body):
        sent.append([endpoint, body])
        if "scroll_id" in body:
            return {"hits": {"total": {"value": 1, "relation": "eq"}, "hits": []}}
        return {"hits": {"total": {"value": 1, "relation": "eq"}, "hits": [{"_source": {"Timestamp": cutoff, "SpanId": "0"}}]},
                "aggregations": {"v": {"buckets": [], "sum_other_doc_count": 0}}, "_scroll_id": "0"}
    adapters.elastic(name, post)
    out[name] = sent
json.dump({"queries": QUERIES, "sent": out}, sys.stdout)
"""


def quickwit_operations(trials):
    """Quickwit's requests for the sixteen operations, as the harness's adapter for the Elasticsearch-compatible API makes them."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    harness = os.path.normpath(os.path.join(trials, "..", "bench", "hippodrome_stress"))
    done = subprocess.run([sys.executable, "-I", "-B", "-c", CAPTURE, harness, str(CUTOFF)], env=env, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("the adapter failed:\n%s" % done.stderr[-2000:])
    taken = json.loads(done.stdout)
    forms = {}
    for at, name in enumerate(taken["queries"]):
        requests = []
        for endpoint, body in taken["sent"][name]:
            text = json.dumps(body, ensure_ascii=False).replace(str(CUTOFF), '"{the Timestamp of the 25th newest row}"')
            requests.append("POST %s\n%s" % (endpoint, text))
        if not requests:
            raise SystemExit("the adapter sent nothing for %s" % name)
        form = {"text": "\n\n".join(requests)}
        if name in ASKER:
            form["note"] = ASKER[name]
        forms["H%02d" % (at + 1)] = form
    return forms


def printed(trials, *command):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, "-B", *command], cwd=os.path.join(trials, "hard"), env=env, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("the harness failed: %s\n%s" % (" ".join(command), done.stderr[-2000:]))
    return done.stdout


def sections(text):
    """`== engine` sections of the harness's output, each a list of lines."""
    found, name = {}, None
    for line in text.splitlines():
        if line.startswith("== "):
            name = line[3:].strip()
            found[name] = []
        elif name is not None and line.strip():
            found[name].append(line)
    return found


def operations(trials):
    forms = {}
    for engine, lines in sections(printed(trials, "ops.py")).items():
        if engine not in ENGINES["operations"]:
            continue
        mine = {}
        for line in lines:
            match = re.fullmatch(r"(H\d\d) (\w+): (.*)", line)
            if not match:
                raise SystemExit("a line of ops.py that is not an operation: %r" % line[:120])
            qid, _, text = match.groups()
            if text.startswith("not asked: "):
                mine[qid] = {"not_asked": text[len("not asked: "):]}
            else:
                mine[qid] = {"text": text}
        forms[RECORD_ID.get(engine, engine)] = mine
    forms["quickwit-oss"] = quickwit_operations(trials)
    return forms


def shaped(trials):
    forms = {}
    for engine in ENGINES["shaped"]:
        found = sections(printed(trials, "shaped.py", "show", "--engine", engine))
        if list(found) != [engine]:
            raise SystemExit("shaped.py show --engine %s printed %s" % (engine, list(found)))
        mine = {}
        for line in found[engine]:
            match = re.fullmatch(r"(G\d\d) (.*)", line)
            if not match:
                raise SystemExit("a line of shaped.py that is not a query: %r" % line[:120])
            qid, text = match.groups()
            if text.startswith("not asked: "):
                mine[qid] = {"not_asked": text[len("not asked: "):]}
            else:
                mine[qid] = {"text": text}
        forms[RECORD_ID.get(engine, engine)] = mine
    return forms


def collected(trials):
    digests = {}
    for name in HASHED:
        with open(os.path.join(trials, name), "rb") as handle:
            digests[os.path.normpath("trials/" + name)] = hashlib.sha256(handle.read()).hexdigest()
    return {
        "what": "The hard log corpus's questions as the trials harness writes them for each engine: "
                "`python3 ops.py` for the sixteen operations and `python3 shaped.py show --engine E` for the 41 queries. "
                "Quickwit's requests for the sixteen are those the harness's adapter for the Elasticsearch-compatible API sends.",
        "files_sha256": digests,
        "sets": {"operations": operations(trials), "shaped": shaped(trials)},
    }


def rendered(value):
    return json.dumps(value, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--trials", required=True, help="the trials tree (the directory that holds hard/)")
    parser.add_argument("--check", action="store_true", help="compare with the tracked file and write nothing")
    args = parser.parse_args()
    text = rendered(collected(os.path.abspath(args.trials)))
    if args.check:
        with open(OUT, encoding="utf-8") as handle:
            if handle.read() != text:
                raise SystemExit("web/sources/engine-queries.json is not what the harness prints now")
        print("engine-queries.json: as the harness prints")
        return
    with open(OUT, "w", encoding="utf-8") as handle:
        handle.write(text)
    sets = json.loads(text)["sets"]
    print("wrote", os.path.relpath(OUT), {name: {engine: len(forms) for engine, forms in by.items()} for name, by in sets.items()})


if __name__ == "__main__":
    main()
