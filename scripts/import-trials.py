#!/usr/bin/env python3
"""Import the three Lake Trials tests with the Siglake 1.0 measurements.

Reads Siglake's datasets and writes one versioned JSON and CSV file per test
under site/data, then lists them under "tests" in site/data/runs.json. Those
datasets lie in two directories outside this repository: a checkout of siglake
(--source, default a directory named siglake beside this repository), which
holds bench/, and Limnion's own run
records (--records), which hold the datasets and the result lines and are not
published. What this program writes from them is in the tree. The tests:

  hippodrome-1b  Hippodrome, one billion rows, 57 queries
  hard-1b        the hard 90-day corpus, one billion rows, sixteen operations
  hard-10b       the hard 90-day corpus, ten billion rows, sixteen operations

The other engines of a hard test are whatever records the trials tree holds for
it (default this repository's own trials/records): every
<test>-<engine>.json there, one record an engine, with the settings file beside
it. The figures of Datadog BYOC are its publisher's, and the importer reads no
other record of it. A hard test is not written without that directory: the
importer stops when it is absent, and says which engines each test was given. A record
can say that its engine's load did not complete: the engine is then in the
test with how each attempt at the load ended, and with no figure.

Beside the published field Hippodrome has whatever runs of its engines the same
directory holds a reduced record of, hippodrome-1b-<engine>.json, made from the
rounds beside it by trials/hippodrome/record.py. Such an engine is in the test's
file under field_runs, in the published field's terms and by its cost formulas,
and the page says that it is a run of Lake Trials' and not the publisher's.

An engine has one record at a size. Where that record was made with something
other than the test's published rule or the engine's earlier settings, it says
so under a key of its own, a mark: settings_apart, settings_changed, own_configuration,
adapter_wait_not_kept, load_machine_changed or load_disk_added. So does a record whose engine does not count every row it
was sent: count_not_equal. The page shows the record's figures with the mark, and the
importer writes the mark's words from the record. The record of an earlier
attempt that did not complete is kept beside it under a name that begins with
attempt-, which a mark names and nothing else reads. A key of a record that this
program does not know is refused, so that no mark is passed over.

A hard test holds a second set of questions beside its operations: the 41
queries in Hippodrome's shape that the corpus is also asked. The set is a
group of its own in the test's file, under "sets", with its own figures, its
own CSV file and no figure that joins it to the operations. The other engines'
figures for it are the records shaped-<rows>-<engine>.json of the same
directory. Siglake's come from the rewrite's own result lines, since
its datasets hold a row for each operation and none for the other questions of
the same run: the run is found as the one whose lines give the dataset's
operations back figure for figure, and the set's figures are the same statistic
over the same turns. Where that run asked the operations only and the dataset
states figures over the set, they are read from the one run of the release that
asked the set alone and gives those figures back. Where no run and no record
holds the set, the file says so by holding none.

Every figure is copied from a dataset or record file or derived from one by a
conversion that the output names. Nothing is typed in here: run the importer
again when the datasets or the records change. --check rebuilds the files from
the sources and compares them with the tracked ones byte for byte, leaving them
untouched.
"""

import argparse
import csv
import datetime
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
from statistics import fmean, median
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# The repository: the directory above the page's, or the page's own where the page lies at the repository's root.
REPO = ROOT if (ROOT / "trials").is_dir() else ROOT.parent
MIB = 1 << 20
MEGABYTE = 1_000_000  # the datasets state what a question asked of the store in megabytes of 1e6 bytes
# The registered 57-query Hippodrome workload: IDs, families, descriptions and SQL.
WORKLOAD_HASH = "f55ecd1b3bbb6f76755499250f4265ada120df8621ba43b525bf7e49c74ee0e8"
SOURCES = {
    "bench": "dashboard/out/bench.json",
    "questions": "dashboard/out/bench_questions.json",
    "hippodrome_queries": "bench/hippodrome-queries.json",
    "hippodrome_published": "bench/hippodrome-published.json",
    "hard_queries": "bench/corpus-questions/hard1/queries.json",
}
TESTS = (
    {"id": "hippodrome-1b", "label": "Hippodrome", "bench": "hippo", "prefix": "hippo:", "unit": "query",
     "field": True, "reads": "of the first round: its first request for cold, its second for warm"},
    {"id": "hard-1b", "label": "Hard corpus", "bench": "hard1b", "prefix": "hard:", "unit": "operation",
     "reads": "the medians over the rounds", "second": "shaped-1b",
     "truth": {"reference": "bench/corpus-questions/hard1/truth.json",
               "ascii_words": "bench/corpus-questions/hard1/truth-ascii-words.json"}},
    {"id": "hard-10b", "label": "Hard corpus", "bench": "hard10b", "prefix": "hard10b:", "unit": "operation",
     "reads": "the medians over the rounds", "second": "shaped-10b",
     # The reference answers at ten billion rows are the trials tree's own, which do not say in themselves
     # what they take a word to be: the tree's README says it of the two files by their names, and the copy
     # the rewrite's answers were compared with must be the first of them, answer for answer.
     "truth": {"reference": "bench/corpus-questions/hard1/truth-10b.json"},
     "truth_beside": {"words": "any-script", "reference": "truth-10b.json.gz", "ascii_words": "truth-10b-ascii-words.json.gz"}},
)
# The two sets of questions of a hard test. The first is the test's own operations, which the file holds at its
# top. The second is the questions of the corpus's file that are not operations: the trials tree calls the set
# "shaped", for the shape of Hippodrome's queries, and names its records <set>-<rows>-<engine>.json.
FIRST_SET, SECOND_SET = "operations", "shaped"
# The registered second set: the IDs, families, descriptions and SQL of its 41 questions.
SECOND_HASH = "0ae8de1c4408f183e22499ca185bfa3d8ed2bda4191bd186e5343b90bc3e6c97"
SECOND_COUNT = 41
# The rewrite's own result lines: every try of every question a reader was asked, and each turn's verdict on
# the answers. A turn is named <run>-<arm>-<number>. The arms read here are the benchmark's rule ("meta":
# nothing of the data kept between requests) and the reader's defaults ("kept").
RESULTS = {"tries": "results/hippo-bench.jsonl", "verdicts": "results/hippo-bench-summary.jsonl"}
TURN = re.compile(r"(.+)-(meta|kept)-(\d+)")
TURN_LINE = re.compile(rb'"label":\s*"[^"]+-(?:meta|kept)-\d+"')
# What this importer reads of a dataset's rows, and so what a published file's digest of them covers:
# a row's other fields can change without a figure here changing.
BENCH_FIELDS = ("id", "measured", "rows", "input_bytes_per_row", "rows_per_s", "mib_per_s", "merged_rows_per_s",
                "merged_mib_per_s", "settled_seconds", "settled_rows_per_s", "settled_cpu_s", "files", "data_bytes_per_row", "index_bytes_per_row",
                "stored_bytes_per_row", "duckdb_rows", "questions", "turns", "cold_ms", "warm_ms", "cached_ms",
                "matching", "old_merges_at_work", "rows_at_work", "rows_due", "merges_after", "old_merges_after", "folds_after", "fold_rows_after",
                "all_questions", "all_cold_ms", "all_warm_ms", "all_cached_ms", "all_matching",
                "set_questions", "set_turns", "set_cold_ms", "set_warm_ms", "set_cached_ms", "set_matching")
QUESTION_FIELDS = ("id", "q", "what", "operation", "cold_ms", "warm_ms", "cached_ms", "answer",
                   "cold_gets", "cold_mb", "warm_gets", "warm_mb")
# The other engines of a hard test are the records the trials tree holds for it: <test>-<engine>.json, beside
# the settings it ran with, <test>-<engine>.environment.txt. This is what the records' own README states of
# the engines it describes, by the name in their record's file name. "until" is when the record's load time
# ends, and "holds" is what the record must show for that statement to be the record's. "counted" is where
# the engine's count of its requests of the store comes from. "warm_from_local_disk" is whether its warm
# requests read what its cold ones left on the node's disk and so asked nothing of the store.
# An engine the README does not describe is imported with what its record alone says.
KNOWN_ENGINES = {
    "clickhouse": {
        "until": "the last of its inserts ended", "warm_from_local_disk": False,
        "counted": "S3GetObject for the query in its system.query_log",
        "holds": lambda load: abs(load["phases"]["ingest"] - load["visible_seconds"]) <= 1,
    },
    "opensearch": {
        "until": "its snapshot on S3 was mounted and answered", "warm_from_local_disk": True,
        "counted": "its repository statistics",
        "holds": lambda load: load["phases"]["mounted_from_s3_until"] == load["visible_seconds"] == load["settled_seconds"],
    },
    "duckdb": {
        "until": "its one sorted Parquet file was complete on S3", "warm_from_local_disk": False,
        "counted": "its HTTP statistics for the query",
        "holds": lambda load: (load["visible_seconds"] == load["settled_seconds"]
                               and (load["live_splits"], load["live_unit"]) == (1, "files")),
    },
    "loki": {
        "until": "its ingester held no chunk, after a flush at the end of the sending", "warm_from_local_disk": False,
        "counted": "the chunks it says it downloaded for the query, its index reads not among them",
        "holds": lambda load: (load["live_unit"] == "chunks" and load.get("chunk_objects") == load["live_splits"]
                               and load["settled_seconds"] > load["visible_seconds"] >= load.get("sent_seconds", math.inf)),
    },
}
UNKNOWN_ENGINE = {"until": "every row could be searched", "warm_from_local_disk": False, "counted": None,
                  "holds": lambda load: True}
# The order the engines are shown in, by the name in their record's file name: the order of the Hippodrome
# test, then any other by name.
ENGINE_ORDER = ("quickwit", "clickhouse", "opensearch", "duckdb")
# The published field's key "quickwit" is another engine than the open-source release, which has an id of its own.
ENGINE_IDS = {"quickwit": "quickwit-oss"}
ENGINE_CSV = ("asked", "status", "status_reason", "cold_ms", "warm_ms", "cold_p95_ms", "warm_p95_ms", "cold_gets", "cold_bytes",
              "warm_gets", "warm_bytes", "warm_cpu_seconds", "requests", "answers_equal")
# How a question an engine was asked, and has no figure for, ended: a record's word for it, and the word the test's
# file has. A question whose requests ended in more than one way (a record's "mixed") is named by the first of
# these it holds, as the records' own writer names one by its deadline when any request passed it.
# A question whose request ended the engine's own process says so with `ended_engine` (how many of its requests did) and
# its record's `reason`: it is named by that, unless a request of it passed the deadline, which names it as before.
ENDINGS = {"timeout": "timeout", "wrong_answer": "wrong_answer", "refused": "refused", "error": "error", "failed": "error"}
# The same in the words of the CSV files, which are the page's.
ENDING_WORDS = {"timeout": "deadline", "wrong_answer": "wrong answer", "refused": "refused", "error": "error", "ended_engine": "ended the engine"}
COUNTS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}
# What a record states of a load that completed, and one whose load did not complete cannot.
LOADED = ("visible_seconds", "settled_seconds", "quiet_seconds", "live_splits", "live_unit", "live_bytes",
          "rows_per_second", "mib_per_second")
NOT_LOADED = "did not complete"
# What the trials tree's records hold beside their figures. Any other key at the top of a record is refused: it may
# say something of the figures that a reader of the page would have to know.
RECORD_KEYS = {"source", "protocol", "engine", "machine", "region", "rows", "load", "setup", "notes", "queries", "former_run",
               "set", "table", "truth", "families", "questions", "asked", "equal", "results", "about"}
# The marks a record can have, each with everything it must say. A record made by the test's rule with its engine's
# earlier settings, which are its defaults or its published ones, has none.
#   settings_apart         settings of the engine are not its defaults, or not those of the adapter it was run by. The record is ranked.
#   settings_changed       settings of the engine are not those of its earlier records. The record is ranked.
#   own_configuration      the engine has a published configuration, and this one is Lake Trials' own. The record is ranked.
#   adapter_wait_not_kept  the engine's adapter waits so long for its load's merge, the merge took longer, and the
#                          adapter's remaining steps were run once it had ended by a script of ours, line by line as the
#                          adapter has them. The record is ranked.
#   load_machine_changed   the table was made on another machine than the test's, and asked on the test's own with the
#                          published settings. The load's time and rates are shown and not ranked; the stored size is ranked.
#   load_disk_added        the table was made on the test's machine with a disk added to it. The load's time and rates are shown
#                          and not ranked, by the same rule; the stored size and the questions are ranked.
#   count_not_equal        the engine took every row and its own count of them is another number. The figures are shown
#                          and ranked, and the record says that it failed this check, and why, or that it is explained in part
#                          only (the record's words say which part is which) or not at all.
MARKS = {
    "settings_apart": ("apart_from", "settings", "means", "why"),
    "settings_changed": ("settings", "means", "why", "earlier_attempt", "earlier_records"),
    "own_configuration": ("published_adapter", "differences", "why", "means"),
    "adapter_wait_not_kept": ("wait_seconds", "wait_ended_utc", "merge_seconds", "steps_by_hand", "means", "why"),
    "load_machine_changed": ("rule_not_kept", "load_machine", "load_machine_memory_gib", "load_settings_changed",
                             "asked_on", "earlier_attempt"),
    "load_disk_added": ("rule_not_kept", "added_disk", "while_asked", "means", "why"),
    "count_not_equal": ("rows_sent", "rows_counted", "counted_how", "explained", "why"),
}
# The record of an attempt that did not complete, beside its engine's record and outside the names of the tests' records.
ATTEMPT = re.compile(r"attempt-[a-z0-9]+(?:-[a-z0-9]+)+\.json")
# What `explained` of count_not_equal can be, each with what it adds to the mark's line and what it puts before the reason.
EXPLAINED = {True: ("", ""), "in part": (", which is explained in part", "Explained in part. "), False: (", which is not explained", "Not explained. ")}
OWNED = re.compile(r"(?:%s)(?:-%s)?-[0-9a-f]{16}\.(?:json|csv)" % ("|".join(re.escape(t["id"]) for t in TESTS), SECOND_SET))
# Strings that must never reach a public file: infrastructure identifiers and private paths.
PRIVATE = re.compile(r"\d{12}|/home/|s3://|arn:aws|amazonaws|\bip-\d+-\d+", re.IGNORECASE)
CSV_COLUMNS = ("id", "name", "family", "description", "sql", "siglake_sql",
               "siglake_cold_ms", "siglake_warm_ms", "siglake_cached_ms", "siglake_answer",
               "siglake_cold_gets", "siglake_cold_bytes", "siglake_warm_gets", "siglake_warm_bytes")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def number(value, name, *, integral=False, positive=True):
    require(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value), f"invalid {name}")
    require(value > 0 if positive else value >= 0, f"out-of-range {name}")
    if integral:
        require(float(value).is_integer(), f"{name} is not a whole number")
        return int(value)
    return value


def geomean(values):
    values = list(values)
    return math.exp(sum(math.log(v) for v in values) / len(values))


def close(stated, computed, tolerance, name):
    require(abs(stated - computed) <= tolerance * max(abs(stated), abs(computed)),
            f"{name}: the dataset states {stated} and its rows give {computed:.4g}")


class Roots:
    """Where a file of Siglake's datasets lies: bench/ in siglake's checkout, everything else among the run records."""

    def __init__(self, program, records):
        self.program, self.records = program, records

    def __truediv__(self, path):
        return (self.program if Path(path).parts[0] == "bench" else self.records) / path


def load_sources(source):
    raw, data = {}, {}
    for key, path in SOURCES.items():
        raw[key] = (source / path).read_bytes()
        data[key] = json.loads(raw[key])
    return raw, data


def machine(meta):
    """The machine of the measured runs, from the dataset's own description of them."""
    text = next((m["value"] for m in meta if m.get("label") == "What it is"), "")
    match = re.search(r"on one ([a-z0-9]+\.[a-z0-9]+): ([^:]+?), ([a-z]{2}-[a-z]+-\d+):", text)
    require(match, "the dataset no longer names its machine")
    instance, description, region = match.groups()
    vcpus = re.search(r"(\d+) \S+ vCPU", description)
    require(vcpus and "Graviton" in description, "the machine is no longer described as Graviton")
    return {"instance": instance, "description": description, "architecture": "arm64",
            "vcpus": int(vcpus[1]), "region": region}


def object_reads(asked, counted):
    """What the questions asked of the store, summed where every question has the count."""
    if not asked:
        return None
    total = lambda key: sum(q[key] for q in asked) if all(q[key] is not None for q in asked) else None
    reads = {key: total(key) for key in ("cold_gets", "cold_bytes", "warm_gets", "warm_bytes")}
    if all(value is None for value in reads.values()):
        return None
    # Bytes are derived: the dataset states megabytes, rounded to 0.1, for each question.
    return {**reads, "megabyte_bytes": MEGABYTE, "counted": counted}


# Where the release's load time ends. The dataset has two such times. On a hard test it is the first: merges of older files
# were still at work then, and at ten billion rows many more were due. The published field's times end when merging has
# stopped, so beside them it is the second.
NEW_ROWS_MERGED = "every row was committed and no merge of rows just written was under way"
AT_REST = "its table was at rest, after its last merge"


def siglake_block(row, label, cost_model, asked=(), counted=None, at_rest=False):
    rows = number(row["rows"], "rows", integral=True)
    release = re.search(r"release (\S+)$", row["measured"])
    require(release, "the dataset no longer says which release was measured")
    per_row = number(row["input_bytes_per_row"], "input bytes per row")
    merged = number(row["merged_rows_per_s"], "merged rows per second")
    for rate, mib in (("rows_per_s", "mib_per_s"), ("merged_rows_per_s", "merged_mib_per_s")):
        close(row[mib], row[rate] * per_row / MIB, 0.005, mib)
    rested, rested_rate = number(row["settled_seconds"], "seconds to the table at rest"), number(row["settled_rows_per_s"], "rate to the table at rest")
    close(rested_rate, rows / rested, 1e-5, "rate to the table at rest")
    # The dataset rounds this time to a thousandth of a second, and the last merge can have been one of the rows just written.
    require(rested >= rows / merged - 0.0005, "the table was at rest before the time the load is given")
    # Derived: the rows over the dataset's rate.
    due = {"seconds": rows / merged, "rows_per_s": merged}
    rest = {"seconds": rested, "rows_per_s": rested_rate}
    stored = number(row["stored_bytes_per_row"], "stored bytes per row")
    require(abs(stored - row["data_bytes_per_row"] - row["index_bytes_per_row"]) <= 0.11, "stored bytes per row disagree")
    require(row["duckdb_rows"] == rows, "the table was not counted at the full number of rows")
    require(row["matching"] <= row["questions"], "more matching answers than questions")
    block = {
        "id": "siglake-next", "label": " ".join(part for part in label if part), "name": label[0],
        "stage": label[1] or None, "release": release[1], "measured": row["measured"],
        "turns": number(row["turns"], "turns", integral=True),
        "load": {
            "rows_per_s": (rest if at_rest else due)["rows_per_s"], "mib_per_s": round(rested_rate * per_row / MIB) if at_rest else row["merged_mib_per_s"],
            "acknowledged_rows_per_s": number(row["rows_per_s"], "rows per second"),
            "acknowledged_mib_per_s": row["mib_per_s"],
            "seconds": (rest if at_rest else due)["seconds"], "until": AT_REST if at_rest else NEW_ROWS_MERGED,
            **({"merges_due": due} if at_rest else {"at_rest": rest}),
            # To the table at rest on every test, also where the time shown ends before that.
            "engine_cpu_seconds": number(row["settled_cpu_s"], "server CPU seconds"),
        },
        "stored": {
            "bytes_per_row": stored, "data_bytes_per_row": row["data_bytes_per_row"],
            "index_bytes_per_row": row["index_bytes_per_row"],
            "files": number(row["files"], "files", integral=True),
            # Derived: bytes per row, which the dataset rounds to 0.1, times the rows.
            "bytes": round(stored * rows),
        },
        "latency": {"questions": number(row["questions"], "questions", integral=True),
                    "cold_ms": number(row["cold_ms"], "cold ms"), "warm_ms": number(row["warm_ms"], "warm ms"),
                    "cached_ms": number(row["cached_ms"], "fully cached ms")},
        "checked": {"matching": row["matching"], "questions": row["questions"], "counted_rows": row["duckdb_rows"]},
    }
    # The merges of older files, folds among them, that were at work at that first time, and those due and not begun.
    left = {key: number(row[key], f"{key} at the end of the load", integral=True, positive=False) for key in ("old_merges_at_work", "rows_at_work", "rows_due")}
    if at_rest:
        require(not any(left.values()), "the page says that no merge was under way or due at the first time of the published field's test")
    else:
        block["load"]["left"] = left
        # What the server merged from the end of the time shown to the table at rest, by its own statistics. Its count of the
        # merges of older files over the whole load is not that, and is not read.
        block["load"]["after"] = {key: number(row[f"{key}_after"], f"{key} after the time shown", integral=True, positive=False) for key in ("merges", "old_merges", "folds", "fold_rows")}
    if "all_questions" in row:
        block["all_questions"] = {"questions": row["all_questions"], "cold_ms": row["all_cold_ms"],
                                  "warm_ms": row["all_warm_ms"], "cached_ms": row["all_cached_ms"],
                                  "matching": row["all_matching"]}
    asked = list(asked)
    reads = object_reads(asked, counted)
    if reads:
        block["object_reads"] = reads
    if cost_model:
        # The published field's cost model, applied to this run's own figures by the field's own
        # formulas: a search is its mean latency in node time plus its mean GET requests.
        hour = cost_model["node_hour"]

        def search(phase):
            if not asked or any(q[f"{phase}_gets"] is None for q in asked):
                return None
            return (fmean(q[f"{phase}_ms"] for q in asked) * hour / 3600
                    + fmean(q[f"{phase}_gets"] for q in asked) * cost_model["thousand_gets"])

        block["cost"] = {
            "ingest_cost": block["load"]["engine_cpu_seconds"] / 3600 / cost_model["vcpus"] * hour,
            "node_cost": block["load"]["seconds"] / 3600 * hour,
            "live_cost": block["stored"]["bytes"] / 1e9 * cost_model["decimal_gb_month"],
            "search_cost": search("cold"), "warm_cost": search("warm"),
        }
    return block


def load_records(trials, spec, stem=None):
    """The records the trials tree holds of the other engines of a hard test, with what was left out.

    `stem` is what the records' names begin with: the test's id, or the name of its second set.
    """
    raw, records, said = {}, {}, []
    stem = stem or spec["id"]
    require(trials.is_dir(), f"the trials records directory {trials} is absent, and {spec['id']} is not written "
                             f"without the other engines' records: name the directory with --trials")
    for path in sorted(trials.glob(f"{stem}-*.json")):
        if re.fullmatch(rf"{re.escape(stem)}-siglake(\.[a-z0-9-]+)+\.json", path.name):
            continue  # kept beside Siglake's own record, whose figures are in no file of this directory
        key = re.fullmatch(rf"{re.escape(stem)}-([a-z0-9]+)\.json", path.name)
        require(key, f"{path.name}: its name is not {stem} and one engine's. An engine has one record at a size, and the "
                     f"record of an earlier attempt is named attempt-<size>-<engine>-<what it was>.json")
        if "cloudprem" in key[1]:
            said.append(f"{spec['id']}: {path.name} is not read: the figures of Datadog BYOC are its publisher's")
            continue
        contents = path.read_bytes()
        record = json.loads(contents)
        if re.search("cloudprem", str(record.get("engine")), re.IGNORECASE):
            said.append(f"{spec['id']}: {path.name} is not read: the figures of Datadog BYOC are its publisher's")
            continue
        raw[path.name] = contents
        beside = path.with_name(f"{stem}-{key[1]}.environment.txt")
        if beside.is_file():
            raw[beside.name] = beside.read_bytes()
        records[key[1]] = (record, raw.get(beside.name, b"").decode())
        # The earlier attempt a mark names is read with the record. One that is not there is refused with the mark.
        for mark in MARKS:
            named = record[mark].get("earlier_attempt") if isinstance(record.get(mark), dict) else None
            if isinstance(named, str) and ATTEMPT.fullmatch(named) and (trials / named).is_file():
                raw[named] = (trials / named).read_bytes()
    order = sorted(records, key=lambda key: (ENGINE_ORDER.index(key) if key in ENGINE_ORDER else len(ENGINE_ORDER), key))
    return raw, {key: records[key] for key in order}, said


def ending(key, q):
    """How a question that was asked and has no figure ended, in one word of ENDINGS."""
    found = [status for status in q.get("statuses", {}) if status != "passed"] if q["status"] == "mixed" else [q["status"]]
    require(found and all(status in ENDINGS for status in found), f"{key}: {q['id']} of its record ended in a way this program does not know")
    word = next(word for status, word in ENDINGS.items() if status in found)
    return "ended_engine" if "ended_engine" in q and word == "error" else word


def failure(key, q):
    """What a test's file holds of a question that was asked and has no figure: how it ended and, where a request of it ended the engine, that in the record's words."""
    held = {"failed": ending(key, q)}
    if "ended_engine" in q:
        held["ended_engine"] = number(q["ended_engine"], "requests that ended the engine", integral=True)
        require(held["ended_engine"] <= q["requests"] - q["answers_equal_to_oracle"],
                f"{key}: more requests of {q['id']} ended the engine than were left without the reference answer")
        require(isinstance(q.get("reason"), str) and q["reason"].strip(), f"{key}: {q['id']} ended the engine and its record does not say how")
        held["reason"] = q["reason"].strip()
    if "refused_itself" in q:
        # The engine gave a request up before the rule's deadline did: the page says so in the record's words.
        held["refused_itself"] = number(q["refused_itself"], "requests the engine refused itself", integral=True)
        require(0 < held["refused_itself"] <= q["requests"] - q["answers_equal_to_oracle"] and isinstance(q.get("reason"), str) and q["reason"].strip(),
                f"{key}: {q['id']} was refused by the engine itself and its record does not say how often and how")
        held["reason"] = q["reason"].strip()
    return held


def means_over(passed, cold="cold_ms", warm="warm_ms"):
    """The geometric means over the questions an engine answered, with their number: none where it answered none."""
    return {"questions": len(passed), "cold_ms": geomean(q[cold] for q in passed) if passed else None,
            "warm_ms": geomean(q[warm] for q in passed) if passed else None}


def lacks(key, name, held, keys):
    lacking = [k for k in keys if k not in held]
    require(not lacking, f"{key}: its {name} lacks {', '.join(lacking)}")


def run_of_engine(key, record, environment, rows, operations, ran, adapted):
    """Which engine a record is of, where and when it ran and how it was set up. `ran` finds the day, `adapted` the adapter."""
    require(record["rows"] == rows, f"{key}: its run is of a different number of rows")
    named = re.fullmatch(r"([A-Za-z][A-Za-z0-9]*) v?(\d[\w.]*)(?: .+)?", record["engine"])
    require(named and named[1].lower() == key, f"{key}: its record's engine field does not name it and its version")
    when = re.search(ran, record["source"])
    require(when and re.fullmatch(r"[a-z0-9]+\.[a-z0-9]+", record["machine"]),
            f"{key}: its record no longer names its machine and the day of its run")
    # Where the record says who set the engine up, that is kept. The rest of the record's note of where its
    # evidence lies names a repository and a run, so it is not copied: the published file carries the
    # record's digest under "source" instead.
    told = re.search(adapted, record["source"])
    # The region is the settings file's. A record whose settings file does not hold it says it itself.
    region = re.search(r"^AWS_REGION=([a-z]{2}-[a-z]+-\d+)$", environment, re.MULTILINE)
    region = region[1] if region else None
    said = record.get("region")
    require(said is None or re.fullmatch(r"[a-z]{2}-[a-z]+-\d+", str(said)) and region in (None, said),
            f"{key}: its record names the region {said!r} and its settings file {region!r}")
    setup = record["setup"]
    require(setup.get("version", named[2]).removeprefix("v") == named[2], f"{key}: its record names two versions")
    require([(q["id"], q["name"]) for q in record["queries"]] == operations, f"{key}: its record's operations are not the test's")
    require(isinstance(record["notes"], list) and all(isinstance(note, str) for note in record["notes"]),
            f"{key}: its record's notes are not lines of text")
    # What the record says of its setup beyond what is stated elsewhere here. An image is named apart from
    # its digest, which is a line of its own.
    extra = {name: value for name, value in setup.items() if name not in ("version", "units", "rows", "live_bytes")}
    if "image" in extra:
        image = re.fullmatch(r"([\w./:-]+?)(?:@sha256:([0-9a-f]{64}))?", extra.pop("image"))
        require(image, f"{key}: its record's image is not a name, with or without a digest")
        extra = {"image": image[1], **({"image_sha256": image[2]} if image[2] else {}), **extra}
    return {
        "id": ENGINE_IDS.get(key, key), "label": named[1], "engine": record["engine"], "version": named[2],
        "collected": when[1], "machine": "one " + record["machine"], "region": region or said,
        "adapter": {"of": "SearchBench", "commit": told[1], "settings_of": "its published Hippodrome run"} if told else None,
        "setup": extra,
    }


def text_of(key, mark, name, held):
    require(isinstance(held, str) and held.strip(), f"{key}: its mark {mark} does not say {name} in words")
    return held.strip()


def sentence(text):
    """A record's words as a sentence of the page: a capital at its start and a stop at its end."""
    return text[0].upper() + text[1:] + ("" if text[-1] in ".!?\u201d" else ".")


def lines_of(key, mark, name, held):
    require(isinstance(held, list), f"{key}: its mark {mark} does not give {name} as a list of lines")
    return [text_of(key, mark, name, line) for line in held]


def duration(seconds):
    return f"{seconds:,.0f} s ({round(seconds / 3600, 1):g} hours)"


def marks_stated(key, record):
    """A record's marks as it states them, by kind, each with everything its kind must say and nothing else."""
    unknown = sorted(set(record) - RECORD_KEYS - set(MARKS))
    require(not unknown, f"{key}: its record has {', '.join(unknown)}, which this program does not know. "
                         f"The marks a record can have are {', '.join(MARKS)}")
    stated = {mark: record[mark] for mark in MARKS if mark in record}
    for mark, held in stated.items():
        require(isinstance(held, dict), f"{key}: its mark {mark} does not say what differed")
        lacks(key, f"mark {mark}", held, MARKS[mark])
        more = sorted(set(held) - set(MARKS[mark]))
        require(not more, f"{key}: its mark {mark} has {', '.join(more)}, which this program does not know")
    require(len(stated) < 2 or "load_machine_changed" not in stated,
            f"{key}: its marks {' and '.join(stated)} contradict each other: by load_machine_changed its load is not ranked "
            f"and its questions were asked with the published settings, and the other says that it is or that they were not")
    return stated


def earlier_attempt(key, mark, record, name, operations, files):
    """The record of the earlier attempt a mark names: whose it is, and how each of its loads ended."""
    require(isinstance(name, str) and ATTEMPT.fullmatch(name),
            f"{key}: its mark {mark} names its earlier attempt {name!r}, and such a file is named attempt-<size>-<engine>-<what it was>.json")
    require(name in files, f"{key}: its mark {mark} names the earlier attempt {name}, which is not beside the record")
    attempt = json.loads(files[name])
    require(isinstance(attempt.get("load"), dict) and attempt["load"].get("completed") is False,
            f"{key}: its mark {mark} names the earlier attempt {name}, which is not the record of a load that {NOT_LOADED}")
    try:
        block = unloaded_block(key, attempt, "", attempt["rows"], operations)
    except ValueError as error:
        raise ValueError(f"{key}: its earlier attempt {name} does not hold together. {error}") from error
    if mark == "load_machine_changed":
        require((attempt["rows"], attempt["engine"], attempt["machine"]) == (record["rows"], record["engine"], record["machine"]),
                f"{key}: its earlier attempt {name} is not of the same engine and rows on the test's own machine")
    return {"file": name, "rows": attempt["rows"], "collected": block["collected"], "machine": block["machine"],
            **{held: block["load"][held] for held in ("attempts", "temporary_directory") if held in block["load"]}}


def marks_of(key, record, operations, files):
    """What an engine's record says it was made with that is not the test's rule or its earlier settings, in the page's words.

    Each mark has its short line for under a table ("line"), what differed, why and what it means as the record says
    them, how to read the figures ("reading") and whether the load's time and rates stand in a
    ranking ("load_ranked"). The stored size always does: it is bytes, whichever machine wrote them.
    """
    marks, stated = [], marks_stated(key, record)
    # A load that one mark takes out of the ranks is not said to be in them by another.
    unranked = [mark for mark in stated if mark in ("load_machine_changed", "load_disk_added")]
    stands = ("Its stored size and its questions are ranked by the rule of every engine here, and its load is not, as another of its marks says. "
              if unranked else "Its load, its stored size and its questions are ranked by the rule of every engine here. ")
    for mark, held in stated.items():
        words = lambda name: text_of(key, mark, name, held[name])
        block = {"kind": mark, "load_ranked": not unranked}
        if mark == "settings_apart":
            settings = held["settings"]
            require(isinstance(settings, dict) and settings, f"{key}: its mark {mark} names no setting")
            for name, values in settings.items():
                require(isinstance(values, dict) and set(values) == {"there", "here"}
                        and all(isinstance(value, str) and value.strip() for value in values.values()) and values["there"] != values["here"],
                        f"{key}: its mark {mark} does not say in words what {name} is there and what it is here")
            block.update({
                "line": f"{COUNTS.get(len(settings), len(settings))} setting{'s differ' if len(settings) > 1 else ' differs'} from {words('apart_from')}",
                "differs": [f"{name}: there {values['there']}, here {values['here']}." for name, values in settings.items()],
                "why": sentence(words("why")), "means": sentence(words("means")),
                "reading": stands + "They are figures of the settings as they were here."})
        elif mark == "settings_changed":
            settings = held["settings"]
            require(isinstance(settings, dict) and settings, f"{key}: its mark {mark} names no setting")
            for name, values in settings.items():
                require(isinstance(values, dict) and set(values) == {"earlier", "now"}
                        and all(isinstance(value, str) and value.strip() for value in values.values()),
                        f"{key}: its mark {mark} does not say in words what {name} was earlier and is now")
                require(values["earlier"] != values["now"], f"{key}: its mark {mark} says {name} is what it was earlier")
            before = held["earlier_records"]
            require(isinstance(before, dict) and before
                    and all(re.fullmatch(rf"[a-z]+-[a-z0-9]+-{key}\.json", name) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day))
                            for name, day in before.items()),
                    f"{key}: its mark {mark} does not name its engine's records with the earlier settings, each with its day")
            block.update({
                "line": f"{COUNTS.get(len(settings), len(settings))} setting{'s differ' if len(settings) > 1 else ' differs'} from its first configuration",
                "differs": [f"{name}: earlier {values['earlier']}, now {values['now']}." for name, values in settings.items()]
                           + ["Its records with the earlier settings: " + ", ".join(f"{name} of {day}" for name, day in before.items()) + "."],
                "why": sentence(words("why")), "means": sentence(words("means")),
                "reading": stands + "They are figures of the settings as they are now."})
        elif mark == "own_configuration":
            differences = lines_of(key, mark, "the differences", held["differences"])
            require(differences, f"{key}: its mark {mark} names no difference from the published configuration")
            block.update({
                "line": "its configuration is Lake Trials' own, and the published one was not used",
                "differs": [sentence(words("published_adapter")), "; ".join(differences).rstrip(".") + "."],
                "why": sentence(words("why")), "means": sentence(words("means")),
                "reading": stands + "They are figures of this configuration and say nothing of the published one."})
        elif mark == "adapter_wait_not_kept":
            wait, merge = number(held["wait_seconds"], "the adapter's wait"), number(held["merge_seconds"], "the merge's seconds")
            steps = lines_of(key, mark, "the steps run after the merge", held["steps_by_hand"])
            require(steps, f"{key}: its mark {mark} names no step that was run after the merge")
            ended = re.fullmatch(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}(?::\d{2})?)Z", str(held["wait_ended_utc"]))
            require(ended, f"{key}: its mark {mark} does not say when the wait ended, as 2026-01-02T03:04:05Z")
            require(merge > wait, f"{key}: its mark {mark} says the adapter's wait was not kept, and its merge ended within it")
            require(record["load"]["visible_seconds"] >= merge,
                    f"{key}: its mark {mark} says its merge took longer than the whole load its record states")
            block.update({
                "line": f"its load's merge took longer than the {round(wait / 3600, 1):g} hours its adapter waits, and its last steps were run by a script of ours, line by line as the adapter has them",
                "differs": [f"Its adapter waits {duration(wait)} for the merge of its load. The wait ended at {ended[1]} {ended[2]} UTC, "
                            f"and the merge took {duration(merge)}.",
                            "Run once the merge had ended by a script of ours, line by line as the adapter has them: " + "; ".join(steps).rstrip(".") + "."],
                "why": sentence(words("why")), "means": sentence(words("means")),
                "reading": stands + "Its load time is the whole of the load, with the merge to its real end and the steps run after it."})
        elif mark == "count_not_equal":
            sent, counted = (number(held[name], name.replace("_", " "), integral=True) for name in ("rows_sent", "rows_counted"))
            require(sent == record["rows"], f"{key}: its mark {mark} is of {sent:,} rows sent, and its record is of {record['rows']:,}")
            require(counted != sent, f"{key}: its mark {mark} says the count is not equal, and it is")
            explained = held["explained"]
            require(isinstance(explained, bool) or explained == "in part",
                    f"{key}: its mark {mark} does not say whether the difference is explained: true, false or \"in part\", and it has {explained!r}")
            aside, before = EXPLAINED[explained]
            apart = f"{abs(sent - counted):,} {'short of' if counted < sent else 'over'}"
            block.update({
                "line": f"it failed the check of its row count, {apart} the {sent:,} it was sent" + aside,
                "differs": [f"It was sent {sent:,} rows and accepted every one, and its own count of them is {counted:,}.", sentence(words("counted_how"))],
                "why": before + sentence(words("why")),
                "reading": stands.replace("are ranked", "are shown and ranked") + "They are figures of a table that does not count every row it was sent."})
        elif mark == "load_disk_added":
            block.update({
                "line": "its table was made with a disk added to the test's machine, so its load is not ranked",
                "differs": [sentence(words("rule_not_kept")), f"The load ran on one {record['machine']} with {words('added_disk')}.", sentence(words("while_asked"))],
                "why": sentence(words("why")), "means": sentence(words("means")),
                "reading": "Its load time and its rates are shown and not ranked, and nothing is compared with them. Its stored size is ranked as every "
                           "engine's is: it is a count of bytes and not a time. Its questions are ranked by the rule of every engine here.",
                "load_machine": f"one {record['machine']} with {words('added_disk')}"})
        else:
            changed = lines_of(key, mark, "the settings changed for the load", held["load_settings_changed"])
            require(all(re.fullmatch(r"[a-z0-9]+\.[a-z0-9-]+", str(held[name])) for name in ("load_machine", "asked_on")),
                    f"{key}: its mark {mark} does not name the machine of its load and the one it was asked on")
            require(held["asked_on"] == record["machine"] != held["load_machine"],
                    f"{key}: its mark {mark} is of a load on another machine than the record's own, which its questions were asked on")
            memory = number(held["load_machine_memory_gib"], "the memory of the load's machine", integral=True)
            block.update({
                "line": "its table was made on a larger machine than the test's, so its load is not ranked",
                "differs": [sentence(words("rule_not_kept")),
                            f"The load ran on one {held['load_machine']} with {memory} GiB of memory.",
                            "Changed for the load: " + "; ".join(changed).rstrip(".") + "." if changed else "No setting was changed for the load."],
                "why": f"On the test's own machine, one {held['asked_on']}, its load did not complete.",
                "reading": "Its load time and its rates are shown and not ranked, and nothing is compared with them. Its stored size is ranked as every "
                           "engine's is: it is a count of bytes and not a time. Its questions "
                           f"were asked on the test's own machine, one {held['asked_on']}, with the published settings, and stand by the rule of "
                           "every engine here.",
                "load_machine": f"one {held['load_machine']} with {memory} GiB of memory"})
        if "earlier_attempt" in held:
            block["earlier_attempt"] = earlier_attempt(key, mark, record, held["earlier_attempt"], operations, files)
        # The same in one text, for a reader of the data alone.
        # What other settings mean for the figures goes with them into the CSV files, which hold no more of a mark than this.
        block["text"] = " ".join([sentence(block["line"]), *block["differs"], *([block["means"]] if mark == "settings_apart" else []), block["reading"]])
        marks.append({**block, "stated": held})
    return marks


# What the release builds beside a file of logs where --index is not given: src/engine.rs at its tag, DEFAULT_INDEX and index_set.
SIGLAKE_DEFAULT_INDEX = {"1.0.1": "time-buckets,group-counts,seg3,positions,fields,minutes,keys,any-script,resource-attributes",
                         "1.0.3": "time-buckets,group-counts,seg3,positions,fields,minutes,keys,any-script,resource-attributes",
                         "1.0.4": "time-buckets,group-counts,seg3,positions,fields,minutes,keys,any-script,resource-attributes"}


def siglake_marks(trials, spec, release, operations):
    """The release's own record held to the rule of the others': a setting of its server that is not its default is a mark.

    The settings are read from the environment file of the run. Words of any script are kept whatever list is given.
    """
    name = f"{spec['id']}-siglake.environment.txt"
    require((trials / name).is_file(), f"{name}: the settings of Siglake's run are not in the records directory")
    servers = re.findall(r"^SERVER=(.*)$", (trials / name).read_text(encoding="utf-8"), re.MULTILINE)
    require(len(servers) == 1, f"{name}: it does not name the server's settings once")
    unknown = sorted(set(re.findall(r"--([a-z-]+)", servers[0])) - {"sink", "wal-dir", "scratch-dir", "index"})
    require(not unknown, f"{name}: this program does not know whether {', '.join(unknown)} is at its default")
    given = re.search(r"--index (\S+)", servers[0])
    require(release in SIGLAKE_DEFAULT_INDEX, f"{name}: this program does not know the default --index of release {release}")
    default = SIGLAKE_DEFAULT_INDEX[release].split(",")
    left = set(default) - set(given[1].split(",") if given else default) - {"any-script"}
    if not left and (not given or set(given[1].split(",")) <= set(default)):
        return []
    require(left == {"resource-attributes"} and set(given[1].split(",")) < set(default), f"{name}: its index differs from the default in a way this program has no words for")
    return marks_of("siglake", {"settings_apart": {
        "apart_from": "its defaults",
        "settings": {"--index": {"there": ",".join(default), "here": given[1] + " (words of any script are kept whatever list is given)"}},
        "means": "the index holds no values of the resource's and the scope's attributes. No question of this test asks for one: the service and the scope's name are columns of their own and are in it. "
                 "By the product's documentation those values cost \u201c5.8% of the load rate and 7.3 bytes a row at ten billion rows\u201d, which an earlier build measured apart from these tests. "
                 "On its defaults Siglake loads slower and stores more than is shown here",
        "why": "the figures Siglake was set beside while it was developed were made without them, and its benchmark scripts kept that list so that a run again stays like for like",
    }}, operations, {})


def measured_on(trials, spec, measured):
    """The day of the release's run with its year, as the settings file of the run has it. The dataset gives the day without one.

    It is the day its load began. A file that does not say when that was has one day for the load and for the questions, ASKED.
    """
    name = f"{spec['id']}-siglake.environment.txt"
    said = dict(re.findall(r"^(LOADED|ASKED)=(\d{1,2} [A-Z][a-z]+ \d{4}),", (trials / name).read_text(encoding="utf-8"), re.MULTILINE))
    day = said.get("LOADED") or said.get("ASKED") or ""
    require(day.rpartition(" ")[0] == measured.split(",")[0], f"{name}: the day it names is not the dataset's, {measured}")
    return datetime.datetime.strptime(day, "%d %B %Y").date().isoformat()


# What stands beside a figure of the release's own on both pages, where it is not to be read alone: said of its load, or of a
# set's cold or warm figures. The sets are named by their request lines: hard-10b, shaped-10b.
SIGLAKE_NOTES = "siglake-notes.json"


def siglake_notes(trials, spec):
    """The notes on the release's figures of one test: of its first set and its load, of its second set, and the file's bytes."""
    path = trials / SIGLAKE_NOTES
    if not path.is_file():
        return {}, {}, None
    contents = path.read_bytes()
    held = json.loads(contents)["notes"]
    known = {stem for test in TESTS for stem in (test["id"], test.get("second")) if stem}
    require(set(held) <= known, f"{SIGLAKE_NOTES}: {', '.join(sorted(set(held) - known))} is no set of a test here")
    first, second = held.get(spec["id"], {}), held.get(spec.get("second"), {})
    for stem, notes, kinds in ((spec["id"], first, {"load", "cold", "warm"}), (spec.get("second"), second, {"cold", "warm"})):
        require(set(notes) <= kinds, f"{SIGLAKE_NOTES}: {stem} has a note of {', '.join(sorted(set(notes) - kinds))}, which is no figure of it")
        for kind, note in notes.items():
            # In a few words under the leaderboard, and whole where the section says how its figures were taken.
            require(set(note) == {"line", "text"} and all(isinstance(said, str) and said.strip() == said and said for said in note.values()),
                    f"{SIGLAKE_NOTES}: the {kind} note of {stem} is not a line and a text")
            require(not note["line"].endswith(".") and note["text"].endswith("."), f"{SIGLAKE_NOTES}: the {kind} note of {stem} is not a line without its full stop and a text with it")
    return first, second, contents if first or second else None


def loaded(block):
    """Whether an engine's block is of a load that completed. Only one that did not says anything of it."""
    return block.get("load", {}).get("completed") is not False


def attempt_block(key, attempt):
    """One attempt at a load that did not complete: how it ended in the record's words, and the figures the record has of it."""
    for name in ("ended_by", "ended_in_its_own_words"):
        require(isinstance(attempt, dict) and isinstance(attempt.get(name), str) and attempt[name].strip(),
                f"{key}: its load did not complete and an attempt at it does not say how it ended ({name})")
    held = {"attempt": number(attempt.get("attempt"), f"{key} attempt", integral=True)}
    for name in ("memory_limit", "memory_limit_is"):
        if attempt.get(name) is not None:
            require(isinstance(attempt[name], str) and attempt[name], f"{key}: an attempt's {name} is not text")
            # A file of the trials tree named in brackets tells a reader of the record where a setting is, and of the page nothing.
            held[name] = re.sub(r" \(trials/[\w./-]+\)", "", attempt[name])
    # The record names the clock for what the load was doing: seconds_into_sort is so many seconds into the sort.
    clocks = [name for name in attempt if re.fullmatch(r"seconds_into_[a-z_]+", name)]
    require(len(clocks) <= 1, f"{key}: an attempt at its load has more than one clock")
    for name in clocks:
        held["seconds"] = number(attempt[name], name)
        held["into"] = name.removeprefix("seconds_into_").replace("_", " ")
    if attempt.get("corpus_share_read") is not None:
        held["corpus_share_read"] = number(attempt["corpus_share_read"], "share of the corpus read", positive=False)
        require(held["corpus_share_read"] <= 1, f"{key}: an attempt read more than the corpus")
    if attempt.get("temporary_file_bytes_at_end") is not None:
        held["temporary_file_bytes"] = number(attempt["temporary_file_bytes_at_end"], "temporary bytes", integral=True, positive=False)
    return {**held, "ended_by": attempt["ended_by"], "ended_in_its_own_words": attempt["ended_in_its_own_words"]}


def attempt_text(attempt):
    """An attempt at a load that did not complete, in one sentence and the words it ended with."""
    limit = f", with a memory limit of {attempt['memory_limit']}" if "memory_limit" in attempt else ""
    if limit and "memory_limit_is" in attempt:
        limit += f", {attempt['memory_limit_is']}"
    held = []
    if "corpus_share_read" in attempt:
        held.append(f"about {attempt['corpus_share_read']:.0%} of the corpus read")
    if "temporary_file_bytes" in attempt:
        held.append(f"{attempt['temporary_file_bytes']:,} bytes in temporary files")
    return (f"Attempt {attempt['attempt']}{limit}: ended"
            + (f" {attempt['seconds']:,} s into the {attempt['into']}," if "seconds" in attempt else "")
            + (f" with {' and '.join(held)}," if held else "")
            + f" by {attempt['ended_by']}: \u201c{attempt['ended_in_its_own_words']}\u201d.")


def unloaded_block(key, record, environment, rows, operations):
    """An engine whose load did not complete, as its record states it: how each attempt ended, and no figure.

    There is no table, so nothing was asked and nothing failed for a question's own sake. The record is held to
    that: one that also gives a figure of a finished load, or an answer, contradicts itself and is refused.
    """
    load, queries = record["load"], record["queries"]
    lacks(key, "load", load, ("input_files", "input_bytes", "input"))
    require(load.get("completed") is False, f"{key}: its load's status is that it {NOT_LOADED} and its record does not say so of the load")
    marked = marks_stated(key, record)
    require(not marked, f"{key}: its load did not complete and its record has the mark {', '.join(marked)}: a mark is of a record with a table")
    given = [name for name in LOADED if load.get(name) is not None]
    require(not given, f"{key}: its load did not complete and its record gives {', '.join(given)}")
    require(isinstance(load.get("attempts"), list) and load["attempts"],
            f"{key}: its load did not complete and its record does not say how any attempt at it ended")
    who = run_of_engine(key, record, environment, rows, operations, r"\(runs? [^()]*?(\d{4}-\d{2}-\d{2})\)",
                        r"SearchBench's \w+ adapter at commit ([0-9a-f]{7,40}) sets up with the settings of its published "
                        r"Hippodrome run was to be loaded with the hard corpus")
    require(all(q["status"] == "not_asked" and not {"requests", "cold_ms", "warm_ms"} & set(q) for q in queries),
            f"{key}: its load did not complete and its record has questions that were asked")
    # Where the engine was given room for its temporary files beyond the machine's own, the record says so of the load.
    room = [value for name, value in load.items() if re.fullmatch(r"(?:[a-z]+_)?temporary_directory", name)]
    require(len(room) <= 1 and all(isinstance(value, str) and value for value in room), f"{key}: its record's word on its temporary directory is not one line of text")
    reasons = {q.get("reason") for q in queries}
    require(len(reasons) == 1 and all(isinstance(reason, str) and reason for reason in reasons),
            f"{key}: its load did not complete and its record does not give that one reason for every question")
    return {
        **who,
        "load": {"completed": False, "attempts": [attempt_block(key, attempt) for attempt in load["attempts"]],
                 **({"temporary_directory": room[0]} if room else {}),
                 # What was to be loaded.
                 "input": {"what": load["input"], "files": number(load["input_files"], "input files", integral=True),
                           "bytes": number(load["input_bytes"], "input bytes", integral=True)}},
        "stored": None, "notes": record["notes"], **unasked_for(reasons.pop(), queries),
    }


def unasked_for(reason, questions):
    """What a block holds of a set's questions where none could be asked of the engine, for one reason."""
    left = [{"id": q["id"], "name": q["name"], "reason": reason} for q in questions]
    return {"latency": None, "object_reads": None, "checked": None, "not_asked": left, "failed": [],
            "operations": [{"id": q["id"], "name": q["name"], "asked": False, "reason": reason} for q in left]}


def engine_block(key, record, environment, rows, operations, beside=None):
    """Another engine on the hard corpus, as the trials tree's record of its one run states it.

    `beside` is what was read with it, by file name: the earlier attempt a mark of the record names is looked for there.
    """
    lacks(key, "record", record, ("source", "protocol", "engine", "machine", "rows", "load", "setup", "notes", "queries"))
    load, queries = record["load"], record["queries"]
    require(isinstance(load.get("completed", True), bool), f"{key}: its record's word on whether its load completed is not yes or no")
    if load.get("completed") is False or load.get("status") == NOT_LOADED:
        return unloaded_block(key, record, environment, rows, operations)
    lacks(key, "load", load, LOADED + ("input_files", "input_bytes", "input"))
    known = KNOWN_ENGINES.get(key, UNKNOWN_ENGINE)
    who = run_of_engine(key, record, environment, rows, operations, r"\(run [\w-]+(?: [a-z ]+)?, (\d{4}-\d{2}-\d{2})\)",
                        r"\): the table set up by SearchBench's \w+ adapter at commit ([0-9a-f]{7,40}) with the settings "
                        r"of its published Hippodrome run, loaded with the hard corpus$")
    setup = record["setup"]
    asked = [q for q in queries if q["status"] == "passed"]
    left = [q for q in queries if q["status"] == "unsupported"]
    # Asked, and without a figure: a request passed a deadline, failed or gave another answer. The record
    # counts the operation's requests and those answered as the oracle, and the page says both.
    # An engine can fail every operation it was asked: its load and its table are still its own.
    require(len(left) < len(queries), f"{key}: its record holds no operation that was asked")
    require(all(isinstance(q.get("reason"), str) and q["reason"] for q in left),
            f"{key}: an operation of its record was not asked and does not say why")
    # The hard corpus's rule, by which every one of these runs is asked.
    require(record["protocol"].endswith("then one cold request and five warm ones; three rounds. "
                                        "Medians of the 3 cold and of the 15 warm requests.")
            and all(q["requests"] == 18 for q in asked),
            f"{key}: its record's rule is no longer three rounds of one cold and five warm requests")
    visible = number(load["visible_seconds"], "visible seconds")
    settled = number(load["settled_seconds"], "settled seconds")
    require(settled >= visible and known["holds"](load), f"{key}: its load no longer ends when {known['until']}")
    close(load["rows_per_second"], rows / visible, 0.001, f"{key} rows per second")
    files = number(load["input_files"], "input files", integral=True)
    size = number(load["input_bytes"], "input bytes", integral=True)
    # A record states this rate to one decimal, which for a slow load is more than a hundredth of it.
    require(abs(load["mib_per_second"] - size / visible / MIB) <= max(0.05, 0.01 * load["mib_per_second"]),
            f"{key} MiB per second of its input: the record states {load['mib_per_second']} "
            f"and its bytes give {size / visible / MIB:.4g}")
    live = number(load["live_bytes"], "live bytes", integral=True)
    units = {"kind": load["live_unit"], "count": number(load["live_splits"], "live units", integral=True)}
    require(setup.get("live_bytes", live) == live
            and setup.get("units", {"count": units["count"], "unit": units["kind"]}) == {"count": units["count"], "unit": units["kind"]},
            f"{key}: its record states its live table twice and differently")
    # What the record's clock held: cold_ms and warm_ms are to be the rule's, and the record is to say so.
    require(sum(note.startswith("Clock:") for note in record["notes"]) == 1,
            f"{key}: its record does not say in one note what its clock held")
    figures, failed = [], []
    for q in queries:
        if q["status"] == "unsupported":
            figures.append({"id": q["id"], "name": q["name"], "asked": False, "reason": q["reason"]})
            continue
        values = {"id": q["id"], "name": q["name"], "asked": True,
                  "requests": number(q["requests"], "requests", integral=True),
                  "answers_equal": number(q["answers_equal_to_oracle"], "equal answers", integral=True, positive=False)}
        require(values["answers_equal"] <= values["requests"], f"{key}: more equal answers than requests for {q['id']}")
        if q["status"] != "passed":
            values.update(failure(key, q))
            failed.append({name: values[name] for name in ("id", "name", "failed", "requests", "answers_equal", "ended_engine", "refused_itself", "reason") if name in values})
            figures.append(values)
            continue
        for name in ("cold_ms", "cold_p95_ms", "warm_ms", "warm_p95_ms"):
            values[name] = number(q[name], name)
        for name in ("cold_gets", "cold_bytes", "warm_gets", "warm_bytes"):
            values[name] = number(q[name], name, integral=True, positive=False)
        values["warm_cpu_seconds"] = number(q["warm_cpu_seconds"], "warm CPU seconds", positive=False)
        values["ready_seconds"] = number(q["ready_seconds"], "seconds to ready", positive=False)
        figures.append(values)
    reads = {name: sum(q[name] for q in asked) for name in ("cold_gets", "cold_bytes", "warm_gets", "warm_bytes")}
    none = reads["warm_gets"] == 0 and reads["cold_gets"] > 0
    require(none or not asked or not known["warm_from_local_disk"],
            f"{key}: its warm requests ask something of the store, which is not what the page says of them")
    require(known["warm_from_local_disk"] or not none or key not in KNOWN_ENGINES,
            f"{key}: its warm requests ask nothing of the store, which is not what the page says of them")
    whole = lambda name: None if load.get(name) is None else number(load[name], name, integral=True, positive=False)
    marks = marks_of(key, record, operations, beside or {})
    return {
        **who, **({"marks": marks} if marks else {}), "protocol": record["protocol"], "rounds": 3,
        "load": {"rows_per_s": rows / visible, "seconds": visible, "settled_seconds": settled,
                 "quiet_seconds": number(load["quiet_seconds"], "quiet seconds", positive=False),
                 "until": known["until"],
                 # Derived: the input's bytes over the seconds of the load.
                 "input": {"what": load["input"], "files": files, "bytes": size, "mib_per_s": size / visible / MIB},
                 "phases": load.get("phases")},
        "stored": {"bytes": live, "bytes_per_row": live / rows, "units": units,
                   "physical_bytes": whole("physical_bytes_including_history"), "objects": whole("s3_objects"),
                   "after_queries": {"bytes": whole("s3_bytes_after_queries"), "objects": whole("s3_objects_after_queries")}},
        # Derived: geometric means and sums over the operations the engine answered, which "questions" counts.
        # Over fewer operations than the test has, they are not the figures of an engine that answered them all.
        "latency": means_over(asked),
        "object_reads": {**reads, "counted": known["counted"]} if asked else None,
        "warm_gets_none": none, "warm_from_local_disk": known["warm_from_local_disk"],
        "checked": {"requests": sum(q["requests"] for q in asked),
                    "equal": sum(q["answers_equal_to_oracle"] for q in asked)},
        "not_asked": [{"id": q["id"], "name": q["name"], "reason": q["reason"]} for q in left],
        "failed": failed,
        "notes": record["notes"], "operations": figures,
    }


def measured(row):
    """One question's Siglake figures, or None where the dataset has none for it.

    A count the dataset does not hold for the question stays None.
    """
    if row is None:
        return None
    require(row["answer"] in ("matches", "differs"), f"unknown answer state for {row['id']}")
    values = {"cold_ms": number(row["cold_ms"], "cold ms"), "warm_ms": number(row["warm_ms"], "warm ms"),
              "cached_ms": number(row["cached_ms"], "fully cached ms"), "answer": row["answer"]}
    for phase in ("cold", "warm"):
        gets, megabytes = row.get(f"{phase}_gets"), row.get(f"{phase}_mb")
        require((gets is None) == (megabytes is None), f"{row['id']} has one of {phase} requests and megabytes")
        values[f"{phase}_gets"] = None if gets is None else number(gets, f"{phase} GETs", integral=True, positive=False)
        values[f"{phase}_bytes"] = None if megabytes is None else round(
            number(megabytes, f"{phase} megabytes", positive=False) * MEGABYTE)
    return values


def check_summary(bench_row, rows):
    """The dataset's summary figures must follow from its per-question rows."""
    require(len(rows) == bench_row["questions"], "the dataset's questions and its count of them disagree")
    for key in ("cold_ms", "warm_ms", "cached_ms"):
        close(bench_row[key], geomean(r[key] for r in rows), 0.03, key)
    require(sum(r["answer"] == "matches" for r in rows) == bench_row["matching"], "matching answers disagree")


def hippodrome(spec, data, label, field):
    row = next(r for r in data["bench"]["rows"] if r["id"] == spec["bench"])
    asked = {r["q"]: r for r in data["questions"]["rows"] if r["id"].startswith(spec["prefix"])}
    workload = sorted(data["hippodrome_queries"], key=lambda q: q["id"])
    text = [[q["id"], q["family"], q["description"], q["source_sql"]] for q in workload]
    require(len(workload) == 57 and digest(json.dumps(text, ensure_ascii=False, separators=(",", ":")).encode()) == WORKLOAD_HASH,
            "the dataset's queries are not the registered 57-query Hippodrome workload")
    require(set(asked) == {q["id"] for q in workload}, "the dataset did not ask every Hippodrome query")
    published = {q["id"]: q for q in data["hippodrome_published"]["queries"]}
    reference = field["engines"]["quickwit"]["queries"]
    require(set(published) == set(asked), "the dataset's file of the publisher's figures is not of the 57 queries")
    for ident, q in published.items():
        # The dataset's file of the publisher's figures of Datadog BYOC must be the field this site pins.
        require(math.isclose(q["cold_ms"], reference[ident]["cold_ms"], rel_tol=1e-9)
                and math.isclose(q["hot_ms"], reference[ident]["hot_ms"], rel_tol=1e-9),
                f"the dataset's published figures of Datadog BYOC differ from the pinned field for {ident}")
    require(row["rows"] == field["cohort"]["rows"], "the run and the published field differ in rows")
    figures = {ident: measured(r) for ident, r in asked.items()}
    block = siglake_block(row, label, field["cost_model"], figures.values(), spec["reads"], at_rest=True)
    check_summary(row, list(asked.values()))
    questions = []
    for q in workload:
        r = asked[q["id"]]
        require(r["what"] == q["sql"], f"the SQL asked for {q['id']} is not the workload's adapter SQL")
        questions.append({
            "id": q["id"], "name": None, "family": q["family"], "description": q["description"],
            "sql": q["source_sql"], "siglake_sql": q["sql"], "siglake": figures[q["id"]],
        })
    return row, block, questions


def field_runs(trials, spec, field, questions):
    """The engines of a published workload's test that Lake Trials ran itself, each in the published field's terms.

    A record is trials/hippodrome/record.py's: the publisher's statistic over the rounds beside it, with every
    answer compared. A query with an answer that is not the reference's is failed, as on a hard test: it has no
    figure here, and the engine no mean over them all, only one over those it answered right, under `part`.
    """
    cohort, cost, found, raw = field["cohort"], field["cost_model"], [], {}
    for path in sorted(trials.glob(f"{spec['id']}-*.json")):
        key = re.fullmatch(rf"{re.escape(spec['id'])}-([a-z0-9]+)\.json", path.name)
        if not key:
            continue  # a round's own file, which the reduced record is made from
        name, contents = path.name, path.read_bytes()
        record = json.loads(contents)
        known = {"source", "engine", "version", "date", "machine", "region", "rows", "rounds", "rule", "load", "stored", "cold_ms", "hot_ms",
                 "checked", "notes", "queries"} | {f"{mode}_{what}" for mode in ("cold", "hot") for what in ("cpu_seconds", "gets", "bytes")}
        require(set(record) - set(MARKS) == known, f"{name}: its keys are not those of a reduced record: {sorted(set(record) - set(MARKS) ^ known)}")
        marks = marks_of(name, {mark: record[mark] for mark in MARKS if mark in record}, [], {})
        require(not re.search("cloudprem|byoc", record["engine"], re.IGNORECASE), f"{name}: the figures of Datadog BYOC are its publisher's")
        require(record["engine"].endswith(" " + record["version"]) and record["rows"] == cohort["rows"], f"{name}: its engine, version or rows do not hold together")
        require(set(record["queries"]) == {q["id"] for q in questions}, f"{name}: its queries are not the test's")
        checked = record["checked"]
        # The verdicts, the queries it calls failed and the count of right answers are three accounts of one thing.
        wrong = {ident: verdicts for ident, verdicts in checked["differ"].items() if any(verdicts)}
        require(set(wrong) == {ident for ident, q in record["queries"].items() if "failed" in q} == set(checked["differ"]), f"{name}: the queries it calls failed are not those with another answer than the reference's")
        for ident, verdicts in wrong.items():
            q = record["queries"][ident]
            require((q["failed"], q["compared"], q["compared_equal"]) == ("wrong_answer", record["rounds"], verdicts.count(None)) and len(verdicts) == record["rounds"], f"{name} {ident}: its count of right answers is not that of its verdicts")
        require(checked["answers"] == len(questions) * record["rounds"] and checked["equal"] == checked["answers"] - sum(bool(said) for verdicts in wrong.values() for said in verdicts)
                and checked["right"] == len(questions) - len(wrong), f"{name}: its counts of right answers do not follow from its verdicts")
        held = [q for q in record["queries"].values() if "failed" not in q]
        require(held, f"{name}: it answered no query right")
        for entry in record["queries"].values():
            for what in ("cold_ms", "hot_ms"):
                number(entry[what], f"{name} {what}")
        for mode in ("cold", "hot"):
            close(record[f"{mode}_ms"], geomean(q[f"{mode}_ms"] for q in held), 1e-6, f"{name} {mode}")
            for what in ("cpu_seconds", "gets", "bytes"):
                close(record[f"{mode}_{what}"], sum(q[f"{mode}_{what}"] for q in held), 1e-6, f"{name} {mode} {what}")
        # As in the published field, the wait at a load's end that proves its merges have ended is not counted.
        recorded, settle_check = number(record["load"]["seconds"], "load seconds"), number((record["load"]["phases"] or {}).get("check", 0), "settle check")
        require(0 <= settle_check < recorded, f"{name}: its settle check is no part of its load time")
        wall, stored = round(recorded - settle_check, 3), number(record["stored"]["bytes"], "stored bytes", integral=True)
        cpu, units = number(record["load"]["engine_cpu_seconds"], "engine CPU seconds"), record["stored"]["units"]
        ident = key[1]
        search = lambda mode: (fmean(q[f"{mode}_ms"] for q in held) * cost["node_hour"] / 3600
                               + fmean(q[f"{mode}_gets"] for q in held) * cost["thousand_gets"])
        means = {f"{mode}_{what}": record[f"{mode}_{what}"] for mode in ("cold", "hot") for what in ("ms", "cpu_seconds", "gets", "bytes")}
        names = {q["id"]: q.get("name") or q["description"] for q in questions}
        found.append({
            "id": ENGINE_IDS.get(ident, ident), "label": record["engine"][:-len(record["version"]) - 1], "engine": record["engine"],
            "version": record["version"], "measurement_date": record["date"], "machine": record["machine"], "region": record["region"],
            "load_wall": wall, "load_until": "its last merge had ended", "load_wall_recorded": recorded, "settle_check": settle_check, "throughput": record["rows"] / wall, "load_mbps": cohort["uncompressed_bytes"] / wall / 1e6,
            "engine_cpu": cpu, "cores": cpu / wall, "cpu_per_m": cpu / (record["rows"] / 1e6), "client_cpu": record["load"]["client_cpu_seconds"],
            "rows": record["rows"], "live_bytes": stored, "live_files": units["count"] if units["unit"] == "splits" else None, "live_objects": None,
            "layout_units": {"kind": units["unit"], "count": units["count"]},
            "ingest_cost": cpu / 3600 / cost["vcpus"] * cost["node_hour"], "node_cost": wall / 3600 * cost["node_hour"],
            "live_cost": stored / 1e9 * cost["decimal_gb_month"],
            # A search is priced on its mean over every query.
            "search_cost": None if wrong else search("cold"), "hot_cost": None if wrong else search("hot"),
            "rounds": record["rounds"], "attempts": record["rounds"] * 3 * len(questions), "qualified": len(held),
            **{key: None if wrong else value for key, value in means.items()},
            **({"part": {"questions": len(held), **means}, "failed": [{"id": ident, "name": names[ident], **{key: record["queries"][ident][key] for key in ("failed", "compared", "compared_equal")}} for ident in sorted(wrong)]} if wrong else {}),
            "rule": record["rule"], "checked": {what: checked[what] for what in ("queries", "right", "answers", "equal", "reference")},
            **({"marks": marks} if marks else {}),
            "notes": record["notes"], "queries": {ident: {key: q[key] for key in ("failed", "compared", "compared_equal")} if "failed" in q else q for ident, q in record["queries"].items()},
        })
        raw[name] = contents
    return found, raw


def hard(spec, data, label):
    row = next(r for r in data["bench"]["rows"] if r["id"] == spec["bench"])
    # The operations, by id and name, are those of the dataset's own per-operation rows.
    asked = {r["q"]: r for r in data["questions"]["rows"] if r["id"].startswith(spec["prefix"])}
    require(asked, f"the dataset no longer holds the operations of {spec['id']}")
    text = {q["id"]: q for q in data["hard_queries"]}
    figures = {ident: measured(r) for ident, r in asked.items()}
    block = siglake_block(row, label, None, figures.values(), spec["reads"])
    check_summary(row, list(asked.values()))
    questions = []
    for ident in sorted(asked):
        r, words = asked[ident], text[ident]
        require(isinstance(r["operation"], str) and r["operation"] and r["what"] == words["sql"], f"operation {ident} changed")
        questions.append({
            "id": ident, "name": r["operation"], "family": words["family"],
            "description": words["description"].removeprefix("90-day workload: "),
            "sql": words["source_sql"], "siglake_sql": words["sql"], "siglake": figures[ident],
        })
    return row, block, questions


def result_lines(source, ids):
    """What the rewrite's own result lines hold of the hard corpus's questions, turn by turn.

    Read as the datasets' own builder reads them: a try is a line with the reader's counts, and a turn asked
    again replaces its earlier verdicts. Only the turns of the two arms the datasets are built from are kept.
    """
    tries, verdicts = {}, {}
    with open(source / RESULTS["tries"], "rb") as lines:
        for line in lines:
            if b'"stats"' not in line or not TURN_LINE.search(line):
                continue
            t = json.loads(line)
            if t.get("id") in ids and "stats" in t and TURN.fullmatch(str(t.get("label"))):
                tries.setdefault(t["label"], {}).setdefault(t["id"], {})[int(t["try"])] = {
                    "ms": t["ms"], "gets": t["stats"]["gets"], "bytes": t["stats"]["bytes"],
                    "failed": "differs" in t or "error" in t}
    with open(source / RESULTS["verdicts"], "rb") as lines:
        for line in lines:
            if not TURN_LINE.search(line):
                continue
            t = json.loads(line)
            if t.get("id") in ids and TURN.fullmatch(str(t.get("label"))):
                verdicts.setdefault(t["label"], {})[t["id"]] = {"answer": t.get("answer"), "program": t.get("program")}
    return tries, verdicts


def over_turns(lines, run, ids):
    """The datasets' statistic for each question over the complete turns of a run, or None where it has none.

    Cold is the median of the first tries, warm the median of every later try, and what a try asked of the
    store the median of the reader's counts, over the turns of the benchmark's rule. Fully cached is the warm
    figure of the turns by the reader's defaults. A turn is complete when it holds the same tries of every
    question. The figures are rounded as the datasets round them; "exact" keeps them as they were.
    """
    tries, verdicts = lines
    arms, used = {}, []
    for arm in ("meta", "kept"):
        labels = sorted((label for label in tries if TURN.fullmatch(label).group(1, 2) == (run, arm)),
                        key=lambda label: int(TURN.fullmatch(label)[3]))
        done = [label for label in labels
                if len({frozenset(tries[label].get(i, ())) for i in ids}) == 1
                and set(tries[label][ids[0]]) == set(range(1, len(tries[label][ids[0]]) + 1))
                and len(tries[label][ids[0]]) >= 2]
        if not done or len({len(tries[label][ids[0]]) for label in done}) != 1:
            return None
        arms[arm] = done
        used += done
    rows = {}
    for i in ids:
        held = {arm: [tries[label][i] for label in done] for arm, done in arms.items()}
        first = [turn[1] for turn in held["meta"]]
        later = {arm: [turn[n] for turn in turns for n in sorted(turn) if n > 1] for arm, turns in held.items()}
        exact = {"cold_ms": median(t["ms"] for t in first), "warm_ms": median(t["ms"] for t in later["meta"]),
                 "cached_ms": median(t["ms"] for t in later["kept"])}
        right = (all(verdicts.get(label, {}).get(i, {}).get("answer") == "matches" for label in used)
                 and not any(t["failed"] for turns in held.values() for turn in turns for t in turn.values()))
        rows[i] = {
            "id": i, **{key: round(value, 1) for key, value in exact.items()},
            "cold_gets": round(median(t["gets"] for t in first)),
            "cold_mb": round(median(t["bytes"] for t in first) / MEGABYTE, 1),
            "warm_gets": round(median(t["gets"] for t in later["meta"])),
            "warm_mb": round(median(t["bytes"] for t in later["meta"]) / MEGABYTE, 1),
            "answer": "matches" if right else "differs", "exact": exact,
        }
    return {"rows": rows, "turns": len(arms["meta"]), "labels": used,
            # How many times a question was asked of one reader in a turn: the first is the cold one.
            "asks": len(tries[used[0]][ids[0]])}


def run_of(lines, spec, row, asked):
    """The run the dataset's operations of a hard test come from, with the datasets' statistic over all it asked.

    No run is named here. It is the one run whose result lines give the dataset's own row for every operation
    back, figure for figure, by the release the dataset names.
    """
    tries, verdicts = lines
    fields = ("cold_ms", "warm_ms", "cached_ms", "answer", "cold_gets", "cold_mb", "warm_gets", "warm_mb")
    found = {}
    for run in sorted({TURN.fullmatch(label)[1] for label in tries}):
        ids = sorted({i for label, held in tries.items() if TURN.fullmatch(label)[1] == run for i in held})
        if not set(asked) <= set(ids):
            continue
        stated = over_turns(lines, run, ids)
        if stated and all(stated["rows"][i][key] == asked[i][key] for i in asked for key in fields
                          if asked[i].get(key) is not None):
            found[run] = {**stated, "ids": ids}
    require(len(found) == 1, f"{spec['id']}: {len(found)} runs among the rewrite's result lines give the dataset's "
                             f"operations back, and the second set is read from exactly one: it needs "
                             f"{RESULTS['tries']} and {RESULTS['verdicts']} to hold the run the dataset was built from")
    stated = next(iter(found.values()))
    release = re.search(r"release (\S+)$", row["measured"])[1]
    programs = {verdicts[label][i]["program"] for label in stated["labels"] for i in stated["ids"]}
    require(all(isinstance(p, str) and p.split()[1:2] == [release] for p in programs),
            f"{spec['id']}: the run that gives the dataset's operations back is not of release {release}")
    require(stated["turns"] == row["turns"], f"{spec['id']}: that run and the dataset differ in turns")
    stated["read"] = lines_read(lines, stated)
    return stated


def lines_read(lines, stated):
    """What is read of a run's result lines, for the published digest: the tries and the verdicts of its turns."""
    tries, verdicts = lines
    return {
        RESULTS["tries"]: {label: {i: {str(n): [t["ms"], t["gets"], t["bytes"], t["failed"]]
                                         for n, t in sorted(tries[label][i].items())} for i in stated["ids"]}
                           for label in stated["labels"]},
        RESULTS["verdicts"]: {label: {i: [verdicts[label][i]["answer"], verdicts[label][i]["program"]]
                                      for i in stated["ids"]} for label in stated["labels"]},
    }


def set_run_of(lines, spec, row, wanted):
    """The run that asked a hard test's second set of the dataset's table in turns of its own.

    No run is named here either. It is the one run of the dataset's release that asked the set's questions
    and no other, in as many turns as the dataset says, and whose result lines give back the dataset's own
    figures over the set.
    """
    tries, verdicts = lines
    release = re.search(r"release (\S+)$", row["measured"])[1]
    found = {}
    for run in sorted({TURN.fullmatch(label)[1] for label in tries}):
        ids = sorted({i for label, held in tries.items() if TURN.fullmatch(label)[1] == run for i in held})
        if ids != sorted(wanted):
            continue
        stated = over_turns(lines, run, ids)
        if not stated or stated["turns"] != row["set_turns"]:
            continue
        programs = {verdicts.get(label, {}).get(i, {}).get("program") for label in stated["labels"] for i in ids}
        if not all(isinstance(p, str) and p.split()[1:2] == [release] for p in programs):
            continue
        held = [stated["rows"][i] for i in ids]
        if (row["set_questions"] == len(held) and row["set_matching"] == sum(r["answer"] == "matches" for r in held)
                and all(row[f"set_{key}"] == round(geomean(r["exact"][key] for r in held), 1)
                        for key in ("cold_ms", "warm_ms", "cached_ms"))):
            found[run] = {**stated, "ids": ids}
    require(len(found) == 1, f"{spec['id']}: {len(found)} runs among the rewrite's result lines give back the dataset's "
                             f"figures over the second set, and it is read from exactly one")
    stated = next(iter(found.values()))
    stated["read"] = lines_read(lines, stated)
    return stated


def answer(entry):
    """One reference answer, in an order of its own where the question asks for none."""
    return entry["kind"], entry["ordered"], entry["rows"] if entry["ordered"] else sorted(entry["rows"], key=canonical)


def reference_answers(source, spec, wanted, trials):
    """Which reference answers the release's answers to the second set were compared with, from their files."""
    paths = spec.get("truth")
    if not paths:
        return None, {}
    raw = {key: (source / path).read_bytes() for key, path in paths.items()}
    held = {key: {entry["id"]: entry for entry in json.loads(contents)} for key, contents in raw.items()}
    beside = spec.get("truth_beside")
    if beside:
        # The files of the trials tree: the one compared with must be its first, and the other is read there.
        there = {key: gzip.decompress((trials.parent / "hard" / SECOND_SET / beside[key]).read_bytes())
                 for key in ("reference", "ascii_words")}
        theirs = {key: {entry["id"]: entry for entry in json.loads(contents)} for key, contents in there.items()}
        require(all(answer(held["reference"][i]) == answer(theirs["reference"][i]) for i in wanted),
                f"{spec['id']}: its reference answers are not those of the trials tree's {beside['reference']}")
        held["ascii_words"] = theirs["ascii_words"]
        words = {beside["words"]}
    else:
        words = {held["reference"][i].get("words") for i in wanted}
    require(len(words) == 1 and None not in words, f"{spec['id']}: its reference answers do not say what a word is")
    return ({"words": words.pop(),
             # The questions whose answer is another when a word's edges are ASCII letters and digits only.
             "other_by_ascii_words": [i for i in wanted
                                      if answer(held["reference"][i]) != answer(held["ascii_words"][i])],
             "answers": {i: answer(held["reference"][i]) for i in wanted}},
            {paths[key]: digest(contents) for key, contents in raw.items()})


def set_engine_block(key, record, rows, wanted, base, known_truth):
    """Another engine on the second set of a hard test, as the trials tree's record of that run states it.

    `base` is the engine's block from its record of the test itself, whose table the set was asked of.
    """
    lacking = [k for k in ("source", "protocol", "set", "engine", "machine", "rows", "truth", "notes", "families", "queries")
               if k not in record]
    require(not lacking, f"{key}: its record of the second set lacks {', '.join(lacking)}")
    require(base is not None, f"{key}: a record of the second set and none of the test, whose load it was asked of")
    require(loaded(base), f"{key}: a record of the second set, and its record of the test says its load did not complete")
    # The set was asked of the table a mark is of, so the engine's two records say the same.
    marks = base.get("marks", [])
    require(marks_stated(key, record) == {mark["kind"]: mark["stated"] for mark in marks},
            f"{key}: its record of the second set and its record of the test, whose table it was asked of, do not have the same marks")
    known = KNOWN_ENGINES.get(key, UNKNOWN_ENGINE)
    require(record["set"] == SECOND_SET and record["rows"] == rows, f"{key}: its record is of another set or other rows")
    named = re.fullmatch(r"([A-Za-z][A-Za-z0-9]*) v?(\d[\w.]*)(?: .+)?", record["engine"])
    require(named and named[1].lower() == key and record["engine"] == base["engine"],
            f"{key}: its record of the second set does not name the engine and version of its record of the test")
    when = re.search(r"\(run [\w-]+(?: [a-z ]+)?, (\d{4}-\d{2}-\d{2})\)", record["source"])
    require(when and re.fullmatch(r"[a-z0-9]+\.[a-z0-9]+", record["machine"]),
            f"{key}: its record of the second set no longer names its machine and the day of its run")
    queries = record["queries"]
    require([(q["id"], q["name"], q["family"]) for q in queries] == wanted,
            f"{key}: its record's questions are not the second set's")
    passed = [q for q in queries if q["status"] == "passed"]
    require(any(q["status"] not in ("unsupported", "not_asked") for q in queries),
            f"{key}: its record of the second set holds no question that was asked")
    # The hard corpus's rule, by which every one of these runs is asked.
    require(re.search(r"then one cold request and (?:5|five) warm ones; (?:3|three) rounds\. "
                      r"Medians of the (?:3 )?cold and of the (?:15 )?warm requests\.$", record["protocol"])
            and all(q["requests"] == 18 for q in passed),
            f"{key}: its record's rule is no longer three rounds of one cold and five warm requests")
    require(isinstance(record["notes"], list) and all(isinstance(note, str) for note in record["notes"]),
            f"{key}: its record's notes are not lines of text")
    # A record of the second set keeps two clocks. The rule's, which stops when the reply's body has been
    # read, is under the names with "request" in them, and is the one read here; the other ran on until the
    # answer had been compared. The record is to say so in one note.
    require(sum(note.startswith("Clock: cold_request_ms and warm_request_ms run from the sending of a request "
                                "until its reply's body has been read whole") for note in record["notes"]) == 1,
            f"{key}: its record of the second set does not say that the request's clock is the rule's")
    figures, left, failed = [], [], []
    for q in queries:
        if q["status"] in ("unsupported", "not_asked"):
            # The engine could not be asked the question, and the record says why.
            require(isinstance(q.get("reason"), str) and q["reason"], f"{key}: {q['id']} was not asked and its record does not say why")
            figures.append({"id": q["id"], "name": q["name"], "asked": False, "reason": q["reason"]})
            left.append({"id": q["id"], "name": q["name"], "reason": q["reason"]})
            continue
        values = {"id": q["id"], "name": q["name"], "asked": True,
                  "requests": number(q["requests"], "requests", integral=True, positive=False),
                  "answers_equal": number(q.get("answers_equal_to_oracle", 0), "equal answers", integral=True, positive=False)}
        require(values["answers_equal"] <= values["requests"], f"{key}: more equal answers than requests for {q['id']}")
        if q["status"] != "passed":
            # Asked, and without a figure: a request passed the deadline, failed or gave another answer.
            values.update(failure(key, q))
            failed.append({name: values[name] for name in ("id", "name", "failed", "requests", "answers_equal", "ended_engine", "refused_itself", "reason") if name in values})
            figures.append(values)
            continue
        for name, held in (("cold_ms", "cold_request_ms"), ("cold_p95_ms", "cold_request_p95_ms"),
                           ("warm_ms", "warm_request_ms"), ("warm_p95_ms", "warm_request_p95_ms")):
            values[name] = number(q[held], held)
        for name in ("cold_gets", "cold_bytes", "warm_gets", "warm_bytes"):
            values[name] = None if q.get(name) is None else number(q[name], name, integral=True, positive=False)
        for name, said in (("warm_cpu_seconds", "warm CPU seconds"), ("ready_seconds", "seconds to ready")):
            values[name] = None if q.get(name) is None else number(q[name], said, positive=False)
        figures.append(values)
    of = lambda family: [q for q in queries if family in (q["family"], "all")]
    means = {}
    for family in dict.fromkeys([q["family"] for q in queries] + ["all"]):
        mine = [q for q in of(family) if q["status"] == "passed"]
        over = means_over(mine, "cold_request_ms", "warm_request_ms")
        means[family] = {"questions": over.pop("questions"), "of": len(of(family)), **over}
        # The record's own summary of the family must follow from its questions.
        stated = record["families"].get(family, {})
        require(stated.get("questions") == len(of(family)) and stated.get("equal") == len(mine),
                f"{key}: its record's count of the {family} questions is not its questions'")
        for phase in ("cold", "warm"):
            require(not mine or abs(stated[f"{phase}_request_geomean_ms"] - means[family][f"{phase}_ms"]) <= 0.11,
                    f"{key}: its record's {phase} mean of the {family} questions is not its questions'")
    whole = means.pop("all")
    counts = ("cold_gets", "cold_bytes", "warm_gets", "warm_bytes")
    counted = bool(passed) and all(q.get(name) is not None for q in passed for name in counts)
    reads = {name: sum(q[name] for q in passed) for name in counts} if counted else None
    none = bool(reads) and reads["warm_gets"] == 0 and reads["cold_gets"] > 0
    require(not reads or none or not known["warm_from_local_disk"],
            f"{key}: its warm requests ask something of the store, which is not what the page says of them")
    require(not reads or known["warm_from_local_disk"] or not none or key not in KNOWN_ENGINES,
            f"{key}: its warm requests ask nothing of the store, which is not what the page says of them")
    truth = record["truth"]
    require(isinstance(truth, dict) and re.fullmatch(r"[0-9a-f]{64}", str(truth.get("sha256")))
            and isinstance(truth.get("words"), str) and truth["words"],
            f"{key}: its record does not name its reference answers and what they take a word to be")
    return {
        "id": base["id"], "label": named[1], "engine": record["engine"], "version": named[2],
        "collected": when[1], "machine": "one " + record["machine"], **({"marks": marks} if marks else {}),
        "protocol": record["protocol"], "rounds": 3,
        # Whether the record says the set was asked of the table of the engine's record of the test.
        "same_table": bool(re.match(rf"the table of {re.escape(base['record'])}\b", str(record.get("table")))),
        "reference": {"sha256": truth["sha256"], "words": truth["words"],
                      # Whether those are, answer for answer, the ones the release's answers were compared
                      # with: None where their file is not beside the records to be compared.
                      "same_as_siglake": known_truth(truth)},
        # Derived: geometric means and sums over the questions the engine has a figure for, which "questions"
        # counts. Over fewer than the set has, they are not the figures of an engine with them all.
        "latency": {"questions": whole["questions"], "cold_ms": whole["cold_ms"], "warm_ms": whole["warm_ms"]},
        "families": means,
        "object_reads": {**reads, "counted": known["counted"]} if reads else None,
        "warm_gets_none": none, "warm_from_local_disk": known["warm_from_local_disk"] and none,
        "checked": {"requests": sum(q["requests"] for q in passed),
                    "equal": sum(q["answers_equal_to_oracle"] for q in passed)},
        "not_asked": left, "failed": failed,
        "notes": record["notes"], "operations": figures,
    }


def unloaded_set_block(base, questions):
    """The second set for an engine whose load of the test did not complete: it could not be asked, for the reason its record of the test gives."""
    return {**{name: base[name] for name in ("id", "label", "engine", "version", "collected", "machine", "load")},
            "families": None, **unasked_for(base["not_asked"][0]["reason"], questions)}


def second_set(spec, data, row, asked, lines, source, trials, engines):
    """The second set of questions of a hard test: its questions, and the figures a run or a record holds for it.

    Returns the set as the test's file holds it, the files and lines it was read from, and what to say of it.
    """
    text = [q for q in sorted(data["hard_queries"], key=lambda q: q["id"]) if q["id"] not in asked]
    wanted = [q["id"] for q in text]
    pinned = [[q["id"], q["family"], q["description"], q["source_sql"]] for q in text]
    require(len(text) == SECOND_COUNT
            and digest(json.dumps(pinned, ensure_ascii=False, separators=(",", ":")).encode()) == SECOND_HASH,
            f"{spec['id']}: the corpus's questions beyond its operations are not the registered second set")
    families = {}
    for q in text:
        families[q["family"]] = families.get(q["family"], 0) + 1
    # The release: the run of the dataset's operations, where it was asked the set as well.
    run = run_of(lines, spec, row, asked)
    first_asks = run["asks"]
    own, figures, read, files = None, {}, {}, {}
    extra = [i for i in run["ids"] if i not in asked]
    reference = None
    # Where the run of the operations was asked nothing else and the dataset holds figures over the set, the
    # set was asked of the same table in turns of its own.
    apart = set_run_of(lines, spec, row, wanted) if not extra and row.get("set_questions") else None
    if extra or apart:
        if apart:
            run = apart
            rows = [run["rows"][i] for i in wanted]
        else:
            require(extra == wanted, f"{spec['id']}: the run of its operations was asked part of the second set")
            rows = [run["rows"][i] for i in wanted]
            both = [run["rows"][i] for i in run["ids"]]
            # The dataset states the run's figures over every question it was asked, which must be these lines'.
            require(row.get("all_questions") == len(both)
                    and row["all_matching"] == sum(r["answer"] == "matches" for r in both)
                    and all(row[f"all_{key}"] == round(geomean(r["exact"][key] for r in both), 1)
                            for key in ("cold_ms", "warm_ms", "cached_ms")),
                    f"{spec['id']}: the dataset's figures over all the run's questions are not those of its result lines")
        figures = {r["id"]: measured(r) for r in rows}
        mean = lambda held, key: round(geomean(r["exact"][key] for r in held), 1)
        own = {
            "release": re.search(r"release (\S+)$", row["measured"])[1], "measured": row["measured"],
            "turns": run["turns"], "asks": run["asks"],
            # Whether the set was asked in turns of its own, after those of the test's operations.
            "apart": bool(apart),
            # Derived as the dataset derives its own: the geometric mean of the questions' medians before
            # they are rounded, so a mean of the rounded figures below can differ in its last digit.
            "latency": {"questions": len(rows), **{key: mean(rows, key) for key in ("cold_ms", "warm_ms", "cached_ms")}},
            "families": {family: {"questions": count, "of": count,
                                  **{key: mean([r for r, q in zip(rows, text) if q["family"] == family], key)
                                     for key in ("cold_ms", "warm_ms", "cached_ms")}}
                         for family, count in families.items()},
            "checked": {"matching": sum(r["answer"] == "matches" for r in rows), "questions": len(rows)},
            "object_reads": object_reads(list(figures.values()), spec["reads"]),
        }
        read = {name: digest(canonical(held)) for name, held in run["read"].items()}
        reference, files = reference_answers(source, spec, wanted, trials)

    def known_truth(truth):
        beside = trials.parent / "hard" / SECOND_SET / str(truth.get("file"))
        if not reference or not re.fullmatch(r"[\w.-]+", str(truth.get("file"))) or not beside.is_file():
            return None
        contents = beside.read_bytes()
        require(digest(contents) == truth["sha256"], f"{beside.name} is not the file its record names")
        if beside.suffix == ".gz":
            contents = gzip.decompress(contents)
        theirs = {entry["id"]: answer(entry) for entry in json.loads(contents)}
        return theirs == reference["answers"]

    kept, records, said = load_records(trials, spec, spec["second"])
    base = {key: {**block, "record": f"{spec['id']}-{key}.json"} for key, block in engines.items()}
    blocks = [set_engine_block(key, record, row["rows"], [(q["id"], q["description"], q["family"]) for q in text],
                               base.get(key), known_truth)
              for key, (record, _) in records.items()]
    # An engine without a table has no record of the set. It is not one that has yet to be asked it.
    blocks += [unloaded_set_block(block, [{"id": q["id"], "name": q["description"]} for q in text])
               for block in base.values() if not loaded(block)]
    order = [block["id"] for block in base.values()]
    blocks.sort(key=lambda block: order.index(block["id"]))
    questions = [{"id": q["id"], "name": None, "family": q["family"], "description": q["description"],
                  "sql": q["source_sql"], "siglake_sql": q["sql"], "siglake": figures.get(q["id"])} for q in text]
    held = {"id": SECOND_SET, "unit": "query", "count": len(text), "families": families,
            "reference": {key: reference[key] for key in ("words", "other_by_ascii_words")} if reference else None,
            "siglake": own, "engines": blocks, "questions": questions}
    told = []
    if own:
        told.append(f"release {own['release']} at {own['latency']['cold_ms']} ms cold, {own['latency']['warm_ms']} warm "
                    f"and {own['latency']['cached_ms']} fully cached over {own['turns']} rounds, "
                    f"{own['checked']['matching']} of {own['checked']['questions']} answers matching")
    told += [f"the record of {e['engine']} at {e['latency']['cold_ms']:.1f} ms cold and {e['latency']['warm_ms']:.1f} warm "
             f"over {e['latency']['questions']} of {len(text)}, {e['checked']['equal']} of {e['checked']['requests']} answers equal"
             if loaded(e) and e["latency"]["questions"] else f"{e['engine']} not asked, its load did not complete"
             if not loaded(e) else f"the record of {e['engine']} with none of the {len(text)} answered"
             for e in blocks]
    said.append(f"{spec['id']}: second set, {len(text)} queries: " + ("; ".join(told) if told else "not yet run: no run of the "
                                                                      "release and no engine's record holds it"))
    return held, {"records": kept, "rows": read, "files": files, "asks": first_asks}, said


def became(engine, operation):
    """What became of a question for an engine, and why where it has no figure for it, in the words of the page's own CSV."""
    if not loaded(engine):
        return f"not asked: load {NOT_LOADED}", " ".join([operation["reason"] + ".", *map(attempt_text, engine["load"]["attempts"])])
    if not operation["asked"]:
        return "not asked", operation["reason"]
    if operation.get("failed"):
        return (f"failed: {ENDING_WORDS[operation['failed']]}",
                f"{operation['answers_equal']} of its {operation['requests']} requests gave the reference answer"
                + (f". {sentence(operation['reason'])}" if {"ended_engine", "refused_itself"} & set(operation) else ""))
    return "answered", None


def export_csv(questions, engines=()):
    """One line a question. Each other engine of the test adds its columns, named for whose run it is.

    The last columns are the marks, one for each engine whose record has any: what its figures were made with, in words.
    """
    figures = {e["id"].replace("-", "_"): {op["id"]: {**op, **dict(zip(("status", "status_reason"), became(e, op)))}
                                           for op in e["operations"]} for e in engines}
    marked = {f"{e['id'].replace('-', '_')}_lake_trials_mark": " ".join(mark["text"] for mark in e["marks"]) for e in engines if e.get("marks")}
    columns = CSV_COLUMNS + tuple(f"{ident}_lake_trials_{key}" for ident in figures for key in ENGINE_CSV) + tuple(marked)
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for q in questions:
        line = {**{key: q[key] for key in ("id", "name", "family", "description", "sql", "siglake_sql")}, **marked}
        for key in ("cold_ms", "warm_ms", "cached_ms", "answer", "cold_gets", "cold_bytes", "warm_gets", "warm_bytes"):
            line[f"siglake_{key}"] = (q["siglake"] or {}).get(key)
        for ident, operations in figures.items():
            values = operations[q["id"]]
            for key in ENGINE_CSV:
                line[f"{ident}_lake_trials_{key}"] = ("yes" if values["asked"] else "no") if key == "asked" else values.get(key)
        writer.writerow(line)
    return output.getvalue().encode()


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def build(source, trials, label, field):
    raw, data = load_sources(source)
    where = machine(data["bench"]["meta"])
    files, entries, said, lines = {}, [], [], None
    for spec in TESTS:
        published = bool(spec.get("field"))
        row, block, questions = hippodrome(spec, data, label, field) if published else hard(spec, data, label)
        block["machine"] = where
        marks = siglake_marks(trials, spec, block["release"], [(q["id"], q.get("name")) for q in questions])
        if marks:
            block["marks"] = marks
        block["measured_on"] = measured_on(trials, spec, block["measured"])
        beside, beside_second, noted = siglake_notes(trials, spec)
        if beside:
            block["notes"] = beside
        used = [r for r in data["questions"]["rows"] if r["id"].startswith(spec["prefix"])]
        kept, records, passed = ({}, {}, []) if published else load_records(trials, spec)
        ours = []
        if published:
            ours, kept = field_runs(trials, spec, field, questions)
        blocks = {key: engine_block(key, record, environment, row["rows"], [(q["id"], q["name"]) for q in questions], kept)
                  for key, (record, environment) in records.items()}
        engines = list(blocks.values())
        require(len({e["id"] for e in engines}) == len(engines), f"two records of {spec['id']} are of one engine")
        read = lambda held, fields: {key: held[key] for key in fields if key in held}
        trial = {
            "schema_version": 4, "id": spec["id"], "label": spec["label"], "unit": spec["unit"],
            "rows": row["rows"], "input_bytes_per_row": row["input_bytes_per_row"],
            # Whether the test stands beside the published field, data/published-field.json.
            "published_field": published,
            "siglake": block, "engines": engines, "questions": questions,
            **({"field_runs": ours} if ours else {}),
            # The rows of the generated datasets are named by a digest of what is read of them here: those
            # files also carry other text and figures, which change more often. The others are named whole.
            "source": {"rows_sha256": {SOURCES["bench"]: digest(canonical(read(row, BENCH_FIELDS))),
                                       SOURCES["questions"]: digest(canonical([read(r, QUESTION_FIELDS) for r in used]))},
                       "files_sha256": {SOURCES[key]: digest(raw[key]) for key in
                                        (("hippodrome_queries", "hippodrome_published") if published
                                         else ("hard_queries",))}},
        }
        second, told = None, []
        if spec.get("second"):
            if lines is None:
                lines = result_lines(source, {q["id"] for q in data["hard_queries"]})
            second, read, told = second_set(spec, data, row, {r["q"]: r for r in used}, lines, source, trials, blocks)
            if second["siglake"]:
                second["siglake"]["measured_on"] = block["measured_on"]
            if beside_second:
                require(second["siglake"], f"{SIGLAKE_NOTES}: {spec['second']} has a note and the release was not asked it")
                second["siglake"]["notes"] = beside_second
            # The first set is the file's own: its questions, its figures and its engines' operations above.
            # The second carries its own, and no figure of the file joins the two.
            trial["sets"] = [{"id": FIRST_SET, "unit": spec["unit"], "count": len(questions), "default": True}, second]
            # The result lines are named by a digest of what is read of them: the tries and verdicts of the
            # turns of the one run. The reference answers are named whole.
            trial["source"]["rows_sha256"].update(read["rows"])
            # How many times the run of the test's operations asked each of one reader in a turn.
            block["asks"] = read["asks"]
            trial["source"]["files_sha256"].update(read["files"])
            kept = {**kept, **read["records"]}
        if noted:
            kept = {**kept, SIGLAKE_NOTES: noted}
        if kept:
            # The trials tree's records and the settings files beside them, named whole.
            trial["source"]["records_sha256"] = {name: digest(contents) for name, contents in kept.items()}
        # A digest is a digest with its algorithm's name before it or without: an image's own id is written
        # sha256:<64 hex>. A name before the digest is still read as any other string.
        leak = next((s for s in strings(trial) if PRIVATE.search(s) and not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", s)), None)
        require(leak is None, f"a private identifier would be published: {leak!r}")
        if not published:
            named = next((s for s in strings(trial) if re.search("cloudprem", s, re.IGNORECASE)), None)
            require(named is None, f"{spec['id']} would name Datadog BYOC, whose figures stand in the published field: {named!r}")
        entry = {"id": spec["id"], "label": spec["label"], "rows": row["rows"],
                 "unit": trial["unit"], "questions": len(questions),
                 "release": block["release"], "measured": block["measured"]}
        for key, suffix, contents in (("data", "json", encode(trial)), ("csv", "csv", export_csv(questions, engines))):
            name = f"{spec['id']}-{digest(contents)[:16]}.{suffix}"
            files[name] = contents
            entry[key] = f"data/{name}"
        if second:
            entry["sets"] = [{"id": FIRST_SET, "unit": spec["unit"], "questions": len(questions)},
                             {"id": second["id"], "unit": second["unit"], "questions": second["count"]}]
            if second["siglake"] or second["engines"]:
                # The set's own CSV, where a run or a record holds a figure for it.
                contents = export_csv(second["questions"], second["engines"])
                name = f"{spec['id']}-{second['id']}-{digest(contents)[:16]}.csv"
                files[name] = contents
                entry["sets"][1]["csv"] = f"data/{name}"
        entries.append(entry)
        if not published:
            said += passed + [f"{spec['id']}: " + (f"with the records of {', '.join(e['engine'] + ('' if loaded(e) else ' (its load did not complete)') + ''.join(f" (marked: {mark['line']})" for mark in e.get('marks', [])) for e in engines)}"
                                                  if engines else f"no other engine's record in {trials}")] + told
    return files, entries, said


def atomic_write(path, contents):
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    staged = Path(temp.name)
    try:
        with temp:
            temp.write(contents)
            temp.flush()
            os.fsync(temp.fileno())
        staged.chmod(0o644)
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--records", type=Path, required=True,
                        help="directory of Limnion's own run records: Siglake's datasets and result lines, which are not published")
    parser.add_argument("--source", type=Path, default=REPO.parent / "siglake",
                        help="checkout of the program's repository, for bench/ (default: a directory named siglake beside this repository)")
    parser.add_argument("--trials", type=Path, default=REPO / "trials/records",
                        help="directory holding the trials tree's records of the other engines of the hard tests "
                             "(default: this repository's own trials/records)")
    parser.add_argument("--engine", default="Siglake 1.0", help="public name of the measured engine")
    parser.add_argument("--stage", default="",
                        help="what the measured build is where it is not a release, such as pre-release")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "site/data")
    parser.add_argument("--check", action="store_true", help="verify the tracked files against the source")
    args = parser.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .()_-]{0,39}", args.engine), "invalid engine name")
    require(re.fullmatch(r"(?:[A-Za-z0-9][A-Za-z0-9 .()_-]{0,39})?", args.stage), "invalid stage")
    directory = args.output_dir
    field = json.loads((directory / "published-field.json").read_bytes())
    manifest = directory / "runs.json"
    index = json.loads(manifest.read_bytes()) if manifest.exists() else {}
    files, entries, said = build(Roots(args.source, args.records), args.trials, (args.engine, args.stage), field)
    if args.check:
        require(index.get("tests") == entries, f"{manifest} does not list the tests the source gives")
        for name, contents in files.items():
            require((directory / name).read_bytes() == contents, f"{directory / name} differs from the source")
    else:
        for name, contents in files.items():
            path = directory / name
            if not path.exists() or path.read_bytes() != contents:
                atomic_write(path, contents)
        if index.get("tests") != entries:
            atomic_write(manifest, encode({**index, "tests": entries}))
        for path in directory.iterdir():
            if OWNED.fullmatch(path.name) and path.name not in files:
                path.unlink()
    for entry in entries:
        print(f"{entry['id']}: {entry['measured']} -> {entry['data']}")
    for line in said:
        print(line)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, TypeError, StopIteration, OSError) as error:
        sys.exit(f"Import failed: {error!r}")
