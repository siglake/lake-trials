#!/usr/bin/env python3
"""Collect the questions of the agent-trace test and of the metrics test.

Each test writes its own questions: `trials/agent-traces/questions.py` holds
them as SQL with a name in braces where a value is picked from the corpus,
and `trials/hard-metrics/sample/questions.json` holds them with the values
picked for the sample corpus. This script keeps what each says in
`web/sources/<test>-questions.json`, which `build_data.py` reads, with the
SHA-256 of the file it came from.

    python3 web/scripts/collect_questions.py --agent-traces trials/agent-traces --hard-metrics trials/hard-metrics
    python3 web/scripts/collect_questions.py --agent-traces trials/agent-traces --hard-metrics trials/hard-metrics --check
"""
import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(HERE, "..", "sources")

# What a questions.py holds, printed by a process of its own that imports nothing else of ours: `questions()`, which
# has Siglake's SQL and the truth's, the SQL of each other engine it has a function for, and the questions it names
# as keeping the first rows by a measure (FIRST_ROWS: how many rows each keeps). An engine that is asked in no SQL has
# a function that writes its own form of every question: its calls and how it is said, or why it cannot be said or was not asked.
PRINTED = ("import importlib.util, json, sys\n"
           "spec = importlib.util.spec_from_file_location('test_questions', sys.argv[1])\n"
           "module = importlib.util.module_from_spec(spec)\n"
           "spec.loader.exec_module(module)\n"
           "others = {engine: getattr(module, engine + '_questions')() for engine in ('clickhouse', 'duckdb') if hasattr(module, engine + '_questions')}\n"
           "forms = {engine: getattr(module, engine + '_forms')() for engine in ('tempo',) if hasattr(module, engine + '_forms')}\n"
           "first = {name: keep for name, (_, keep) in getattr(module, 'FIRST_ROWS', {}).items()}\n"
           "print(json.dumps({'questions': module.questions(), 'others': others, 'forms': forms, 'first_rows': first}))\n")


def sha256_of(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def agent_traces(directory):
    import subprocess
    path = os.path.join(directory, "questions.py")
    done = subprocess.run([sys.executable, "-I", "-B", "-c", PRINTED, path], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("could not read the questions of %s\n%s" % (path, done.stderr[-2000:]))
    held = json.loads(done.stdout)
    questions = []
    for at, (name, family, about, siglake, truth) in enumerate(held["questions"], 1):
        # A question's id is its place in the list, as questions.py numbers the requests it times: A01 for the first.
        forms = {"siglake": {"text": siglake}, "duckdb": {"text": truth}}
        for engine, mine in sorted(held["others"].items()):
            if name not in mine:
                raise SystemExit("%s has no SQL for %s of %s" % (path, engine, name))
            # DuckDB makes the truth and is asked as a store too: its form as a store is kept apart from the truth's.
            forms["duckdb-store" if engine == "duckdb" else engine] = {"text": mine[name]}
        for engine, mine in sorted(held["forms"].items()):
            if not isinstance(mine.get(name), dict) or not (mine[name].get("text") or mine[name].get("cannot_be_said") or mine[name].get("not_asked")):
                raise SystemExit("%s says neither how %s is said to %s nor why it cannot be" % (path, name, engine))
            forms[engine] = mine[name]
        questions.append({"id": "A%02d" % at, "name": name, "family": family, "description": about, "forms": forms})
        if name in held["first_rows"]:
            # The question keeps the first rows by a measure, this many: rows tied in the measure are judged by the test's rule of first rows.
            questions[-1]["first_rows"] = held["first_rows"][name]
    unknown = sorted(set(held["first_rows"]) - {question["name"] for question in questions})
    if unknown:
        raise SystemExit("%s names questions of first rows that it does not have: %s" % (path, unknown))
    return {"what": "The agent-trace test's questions as its questions.py holds them. A name in braces stands for a value picked from the corpus.",
            "test": "agent-traces", "files_sha256": {"trials/agent-traces/questions.py": sha256_of(path)}, "questions": questions}


def hard_metrics(directory):
    path = os.path.join(directory, "sample", "questions.json")
    with open(path, encoding="utf-8") as handle:
        source = json.load(handle)
    questions = [{"id": entry["id"], "family": entry["family"], "description": entry["asks"], "forms": {engine: {"text": text} for engine, text in sorted(entry["sql"].items(), key=lambda pair: pair[0] != "siglake")}}
                 for entry in source["questions"]]
    return {"what": "The metrics test's questions as its sample corpus's questions.json holds them, with the values picked for that sample.",
            "test": "hard-metrics", "files_sha256": {"trials/hard-metrics/sample/questions.json": sha256_of(path)}, "questions": questions}


KEPT_OF_A_MANIFEST = ("version", "preset", "span_seconds", "points", "requests", "uncompressed_otlp_bytes", "by_metric", "by_kind",
                      "series_ever_seen", "series_alive_in_an_hour", "generator_sha256")


def hard_metrics_corpus(directory):
    """What the sample's manifest counts of the corpus: the page's corpus facts are read from this, none typed."""
    path = os.path.join(directory, "sample", "manifest.json")
    with open(path, encoding="utf-8") as handle:
        manifest = json.load(handle)
    return {"what": "What the manifest of the metrics test's sample corpus counts, as gen.py wrote it.",
            "test": "hard-metrics", "files_sha256": {"trials/hard-metrics/sample/manifest.json": sha256_of(path)},
            "manifest": {key: manifest[key] for key in KEPT_OF_A_MANIFEST}}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--agent-traces", help="the agent-trace test's directory")
    parser.add_argument("--hard-metrics", help="the metrics test's directory")
    parser.add_argument("--check", action="store_true", help="compare with the tracked files and write nothing")
    args = parser.parse_args()
    stale = []
    for directory, collect, kind in ((args.agent_traces, agent_traces, "questions"), (args.hard_metrics, hard_metrics, "questions"), (args.hard_metrics, hard_metrics_corpus, "corpus")):
        if not directory:
            continue
        collected = collect(directory)
        out = os.path.join(SOURCES, "%s-%s.json" % (collected["test"], kind))
        text = json.dumps(collected, indent=1, ensure_ascii=False) + "\n"
        if args.check:
            if not os.path.exists(out) or open(out, encoding="utf-8").read() != text:
                stale.append(os.path.basename(out))
            continue
        with open(out, "w", encoding="utf-8") as handle:
            handle.write(text)
        print("%s: %s" % (os.path.basename(out), "%d questions" % len(collected["questions"]) if kind == "questions" else "the manifest's counts"))
    if stale:
        print("not what the tests hold now: %s" % ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
