"""Tests of web/scripts/build_data.py.

    python -m unittest discover -s web/tests -v
"""
import contextlib
import copy
import csv
import io
import gzip
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

WEB = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(WEB, "scripts"))
import build_data  # noqa: E402

DEFINITIONS = build_data.read_json(os.path.join(WEB, "definitions.json"))
TRACKED = os.path.join(WEB, "site", "data")
LAKE_TRIALS = os.path.join(build_data.PAGE, "site", "data")
TRIAL_RECORDS = os.path.join(WEB, "..", "trials", "records")
TRACES = os.path.join(WEB, "..", "trials", "agent-traces")


def test_named(test_id, definitions=DEFINITIONS):
    return next(test for test in definitions["tests"] if test["id"] == test_id)


def arranged(*arrangements):
    """The definitions with the metrics test's arrangements of its engines replaced by the given ones."""
    definitions = copy.deepcopy(DEFINITIONS)
    test_named("hard-metrics", definitions)["arrangements"] = list(arrangements)
    return definitions


# The fixtures below are records of engines set up in one way: they are read by definitions that list no arrangement.
PLAIN = arranged()


def a_record(**changes):
    """A record of the metrics test as the hard log test's records are written."""
    record = {
        "engine": "Siglake 1.0.0",
        "collected": "2026-12-19",
        "machine": "one m9gd.4xlarge",
        "region": "us-west-2",
        "points": 1000000,
        "otlp_bytes": 322000000,
        "protocol": "The reader started afresh, one cold asking and two warm.",
        "rounds": 3,
        "load": {"rows_per_second": 500000.0, "acknowledged_rows_per_second": 800000.0, "settled_seconds": 2.0, "live_bytes": 24000000, "data_bytes": 21600000, "index_bytes": 2400000,
                 "live_splits": 8, "live_unit": "files"},
        "queries": [
            {"id": "m00", "requests": 9, "answers_equal_to_oracle": 9, "status": "passed", "cold_ms": 100.0, "warm_ms": 10.0, "cold_gets": 4, "cold_bytes": 4000, "warm_gets": 1, "warm_bytes": 1000},
            {"id": "m01", "requests": 9, "answers_equal_to_oracle": 9, "status": "passed", "cold_ms": 400.0, "warm_ms": 40.0, "cold_gets": 6, "cold_bytes": 6000, "warm_gets": 1, "warm_bytes": 1000},
            {"id": "m10", "requests": 3, "answers_equal_to_oracle": 0, "status": "timeout", "cold_ms": 300000.0, "reason": "no answer within 300 s"},
        ],
        "notes": ["A note of the run."],
    }
    record.update(changes)
    return record


def a_metrics_tree(root, records):
    """A directory shaped as trials/hard-metrics, with the given records by file name, and its questions as they are collected."""
    questions = [{"id": qid, "family": family, "description": "What is asked of " + qid, "forms": {"siglake": {"text": "select 1 -- " + qid}, "duckdb": {"text": "select 1"}}}
                 for qid, family in (("m00", "everything that was sent"), ("m01", "newest value of a gauge"), ("m10", "how many series were alive"))]
    with open(os.path.join(root, "questions.json"), "w", encoding="utf-8") as handle:
        json.dump({"files_sha256": {"trials/hard-metrics/sample/questions.json": "0" * 64}, "questions": questions}, handle)
    for name, record in records.items():
        path = os.path.join(root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
    return root


def read_tree(tree, directory=None, definitions=PLAIN):
    return build_data.trial_records(definitions, test_named("hard-metrics", definitions), directory or tree, os.path.join(tree, "questions.json"))


class Arithmetic(unittest.TestCase):
    def test_a_geometric_mean_is_of_the_figures_that_are_there(self):
        self.assertAlmostEqual(build_data.geomean([100.0, 400.0]), 200.0)
        self.assertAlmostEqual(build_data.geomean([100.0, None, 400.0, float("nan")]), 200.0)
        self.assertIsNone(build_data.geomean([None]))

    def test_a_family_has_a_mean_only_over_the_questions_with_a_figure(self):
        questions = [{"id": "a", "family": "count"}, {"id": "b", "family": "count"}, {"id": "c", "family": "recent"}]
        answers = {"a": {"cold_ms": 100.0, "warm_ms": 1.0}, "b": {"cold_ms": 400.0, "warm_ms": 4.0}, "c": {"status": "not asked"}}
        means = build_data.family_means(questions, answers, keys=("cold_ms", "warm_ms"))
        self.assertEqual((means["count"]["asked"], means["count"]["of"]), (2, 2))
        self.assertAlmostEqual(means["count"]["cold_ms"], 200.0)
        self.assertEqual(means["recent"], {"asked": 0, "of": 1})


class WhatIsRefused(unittest.TestCase):
    def test_a_record_has_the_day_of_its_release_that_its_own_words_name(self):
        of = lambda dates, measured: build_data.release_date({"engines": [{"id": "made-up"}, {"id": "siglake", "ours": True, "releases": {"9.9": dates}}]}, "9.9", measured)
        self.assertEqual(of("2026-01-03", "3 January, release 9.9"), "2026-01-03")
        two = ["2025-12-31", "2026-01-01"]
        self.assertEqual([of(two, "31 December, release 9.9"), of(two, "1 January, release 9.9")], two)
        for dates, measured in (("2026-01-03", "30 January, release 9.9"), (two, "2 January, release 9.9"), (two, "11 January, release 9.9")):
            with self.assertRaisesRegex(build_data.Refused, "the record says .* and the release's date is"):
                of(dates, measured)

    def test_a_record_under_held_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            tree = a_metrics_tree(root, {"records/held/1b-siglake.json": a_record()})
            test = test_named("hard-metrics")
            with self.assertRaisesRegex(build_data.Refused, "held"):
                build_data.own_record(os.path.join(tree, "records", "held", "1b-siglake.json"), test, test["sizes"], DEFINITIONS["engines"], "questions", [])
            with self.assertRaisesRegex(build_data.Refused, "held"):
                read_tree(tree, os.path.join(tree, "records", "held"))

    def test_nothing_beneath_the_records_directory_is_read(self):
        with tempfile.TemporaryDirectory() as root:
            tree = a_metrics_tree(root, {"records/held/1b-siglake.json": a_record(), "records/1b-siglake.json": a_record()})
            _, sizes, digests, _, _ = read_tree(tree)
            self.assertEqual([len(size["records"]) for size in sizes], [1, 0])
            self.assertFalse(any("held" in name for name in digests))

    def test_the_figures_of_datadog_byoc_are_its_publishers(self):
        other = {"engine": "quickwit-oss", "name": "CloudPrem", "version": "0.0.0", "origin": {"kind": "trial"}}
        with self.assertRaisesRegex(build_data.Refused, "Datadog BYOC are its publisher's"):
            build_data.shown_engine(other, "a record")
        with self.assertRaisesRegex(build_data.Refused, "Datadog BYOC are its publisher's"):
            build_data.shown_engine(dict(other, name="Quickwit", full_name="x", engine="cloud prem"), "a record")
        published = dict(other, origin={"kind": "published"})
        self.assertIs(build_data.shown_engine(published, "a record"), published)

    def test_a_private_identifier_is_refused_wherever_it_stands(self):
        for text in ("/home/someone/run", "arn:aws:iam::1", "the account 123456789012", "ip-10-0-0-1"):
            with self.assertRaises(build_data.Refused, msg=text):
                build_data.screened({"notes": [text]}, "a file")
        with self.assertRaises(build_data.Refused):
            build_data.screened({"forms": {"siglake": {"text": "select * from read_parquet('s3://bucket/x')"}}}, "a file")

    def test_a_sha256_in_a_sentence_is_not_an_account_number(self):
        digest = "61f81e0332b921124d132eecb4ef025118897522c61694b8ff32c81a4325c7ff"
        fine = {"notes": ["The corpus was made by gen.py as it stood one commit earlier (SHA-256 %s), and so were its questions." % digest]}
        self.assertIs(build_data.screened(fine, "a file"), fine)
        # Twelve digits that stand alone beside it are still an account's, and a private path is still one.
        for text in ("%s was made in the account 123456789012" % digest, "%s lies in /home/someone" % digest, digest[:-1] + " 123456789012"):
            with self.assertRaises(build_data.Refused, msg=text):
                build_data.screened({"notes": [text]}, "a file")

    def test_times_in_a_questions_text_are_not_account_numbers(self):
        fine = {"forms": {"siglake": {"text": "where t >= 1793512800000000000 and t / 300000000000 > 1"}}, "sha": "a" * 64, "bytes": 106014749010}
        self.assertIs(build_data.screened(fine, "a file"), fine)

    def test_a_corpus_manifest_and_truth_beside_the_records_are_not_records(self):
        with tempfile.TemporaryDirectory() as root:
            tree = a_metrics_tree(root, {"records/hard-metrics-1b-siglake.json": a_record(), "records/hard-metrics-1b.manifest.json": {"points": 1},
                                         "records/hard-metrics-1b.truth.json": [], "records/10b.manifest.json": {"points": 1}})
            _, sizes, digests, _, _ = read_tree(tree)
            self.assertEqual([len(size["records"]) for size in sizes], [1, 0])
            self.assertEqual(sorted(name for name in digests if "/records/" in name), ["trials/hard-metrics/records/hard-metrics-1b-siglake.json"])
        # Any other file of the directory must be a record of a size and an engine.
        for name in ("records/hard-metrics-1b.notes.json", "records/hard-metrics-100b.manifest.json"):
            with tempfile.TemporaryDirectory() as root:
                tree = a_metrics_tree(root, {name: {"points": 1}})
                with self.assertRaisesRegex(build_data.Refused, "not named", msg=name):
                    read_tree(tree)

    def test_an_engine_the_definitions_do_not_name_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            tree = a_metrics_tree(root, {"records/1b-somethingelse.json": a_record()})
            with self.assertRaisesRegex(build_data.Refused, "does not name the engine"):
                read_tree(tree)


def a_records_tree(root, **changes):
    """A copy of the trials tree's records of the hard log test, without their samples, with some of them changed or added by name."""
    tree = os.path.join(root, "records")
    os.makedirs(tree)
    for name in os.listdir(TRIAL_RECORDS):
        if name.startswith(("hard-", "shaped-", "attempt-")) and name.endswith((".json", ".environment.txt")):
            shutil.copy(os.path.join(TRIAL_RECORDS, name), os.path.join(tree, name))
    for name, change in changes.items():
        path = os.path.join(tree, name.replace("__", "-") + ".json")
        record = build_data.read_json(path) if os.path.exists(path) else {}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(change(record) or record, handle)
    return tree


def hard_logs(records):
    with tempfile.TemporaryDirectory() as empty:
        return json.loads(build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "trial-records": records, "agent-traces": empty, "hard-metrics": empty})["hard-logs.json"])


class LinksIntoTheRepository(unittest.TestCase):
    """No link of the site leads to a path that is not in the tree."""

    def test_a_recipes_path_in_the_tree_is_a_link(self):
        corpus = build_data.recipe_of({"facts": [], "recipe": [{"label": "How", "path": "web/README.md", "until": "later"}, {"label": "Where", "href": "https://example.org/"}]}, "a test")
        self.assertEqual(corpus, {"facts": [], "recipe": [{"label": "How", "path": "web/README.md"}, {"label": "Where", "href": "https://example.org/"}]})

    def test_a_recipes_path_that_is_not_there_yet_is_its_words_and_no_link(self):
        corpus = build_data.recipe_of({"recipe": [{"label": "How", "path": "no/such/file.md", "until": "published later"}]}, "a test")
        self.assertEqual(corpus["recipe"], [{"label": "How", "note": "published later"}])

    def test_a_recipes_path_that_is_not_there_and_has_no_words_is_refused(self):
        with self.assertRaisesRegex(build_data.Refused, "no/such/file.md, which is not in the tree"):
            build_data.recipe_of({"recipe": [{"label": "How", "path": "no/such/file.md"}]}, "a test")

    def test_the_trace_tests_recipe_is_a_link_only_once_its_path_is_in_the_tree(self):
        declared = next(entry for entry in test_named("agent-traces")["corpus"]["recipe"] if "path" in entry)
        tracked = build_data.read_json(os.path.join(TRACKED, "agent-traces.json"))["corpus"]["recipe"]
        shown = next(entry for entry in tracked if entry["label"] == declared["label"])
        if os.path.exists(os.path.join(WEB, "..", declared["path"])):
            self.assertEqual(shown, {"label": declared["label"], "path": declared["path"]})
        else:
            self.assertEqual(shown, {"label": declared["label"], "note": declared["until"]})

    def test_every_link_the_site_makes_into_the_repository_names_a_path_in_the_tree(self):
        repository = DEFINITIONS["site"]["repository"]
        found = []
        # The links the page makes itself: a recipe's path, in a test's data file.
        for name in os.listdir(TRACKED):
            if name.endswith(".json"):
                shown = build_data.read_json(os.path.join(TRACKED, name))
                found += [entry["path"] for entry in (shown.get("corpus") or {}).get("recipe", []) if "path" in entry]
                # The file of the earlier attempt that a record's mark names.
                found += [mark["earlier_attempt"]["path"] for size in shown.get("sizes", []) for record in (size["records"] if isinstance(size.get("records"), list) else [])
                          for mark in record.get("marked", []) if "earlier_attempt" in mark]
        self.assertIn("trials/hard/CORPUS.md", found)
        # The addresses written out in what is served: pages, scripts, styles and data files.
        written = re.compile(re.escape(repository) + r"/(?:blob|tree|raw)/[^/\s\"'<>)]+/([^\s\"'<>)#?]+)")
        for directory, _, names in os.walk(os.path.join(WEB, "site")):
            for name in names:
                if name.endswith((".html", ".js", ".json", ".css", ".csv", ".svg", ".txt")) or name.startswith("_"):
                    with open(os.path.join(directory, name), encoding="utf-8") as handle:
                        found += written.findall(handle.read())
        self.assertEqual(sorted({path for path in found if not os.path.exists(os.path.join(WEB, "..", path))}), [])
        # The page builds an address into the repository in one place only, from a recipe's path or a mark's.
        with open(os.path.join(WEB, "site", "assets", "app.js"), encoding="utf-8") as handle:
            page = handle.read()
        self.assertEqual((page.count('"/blob/main/"'), page.count("/blob/"), page.count("/tree/")), (1, 1, 0))

    def test_the_board_of_0_x_links_the_records_it_was_made_from(self):
        board = os.path.join(WEB, "site", "0.x", "index.html")
        if not os.path.exists(board):
            self.skipTest("the board of siglake 0.x is not in this tree")
        with open(board, encoding="utf-8") as handle:
            found = re.findall(r"github\.com/siglake/[\w-]+/(?:blob|tree|raw)/[^/\s\"'<>)]+/([^\s\"'<>)#?]+)", handle.read())
        self.assertIn("results/public/records.jsonl", found)
        self.assertEqual([path for path in found if not os.path.exists(os.path.join(WEB, "..", path))], [])


class TheOtherEnginesOfTheHardLogTest(unittest.TestCase):
    """They are read from the trials tree's records, not from the copies the Lake Trials page's files hold of them."""

    def test_a_figure_is_the_records_and_not_the_copys(self):
        def slower(record):
            record["queries"][0]["cold_ms"] = 123456.5
        with tempfile.TemporaryDirectory() as root:
            hard = hard_logs(a_records_tree(root, hard__1b__duckdb=slower))
        duckdb = next(record for record in hard["sizes"][0]["records"] if record["engine"] == "duckdb")
        first = hard["sets"][0]["questions"][0]["id"]
        self.assertEqual(duckdb["sets"]["operations"]["questions"][first]["cold_ms"], 123456.5)
        tracked = build_data.read_json(os.path.join(TRACKED, "hard-logs.json"))
        there = next(record for record in tracked["sizes"][0]["records"] if record["engine"] == "duckdb")
        self.assertNotEqual(there["sets"]["operations"]["questions"][first]["cold_ms"], 123456.5)
        self.assertNotEqual(hard["sources_sha256"]["trials/records/hard-1b-duckdb.json"], tracked["sources_sha256"]["trials/records/hard-1b-duckdb.json"])

    def test_every_record_that_was_read_is_named_with_its_sha256(self):
        tracked = build_data.read_json(os.path.join(TRACKED, "hard-logs.json"))
        read = {name: digest for name, digest in tracked["sources_sha256"].items() if name.startswith("trials/records/")}
        self.assertEqual(len(read), 33)
        for name, digest in read.items():
            self.assertEqual(digest, build_data.sha256_of(os.path.join(WEB, "..", name)), name)
        engines = {"clickhouse", "duckdb", "opensearch", "quickwit", "loki"}
        self.assertEqual({name for name in read if name.endswith(".json")},
                         {"trials/records/%s-1b-%s.json" % (kind, engine) for kind in ("hard", "shaped") for engine in engines}
                         | {"trials/records/%s-10b-%s.json" % (kind, engine) for kind in ("hard", "shaped") for engine in engines}
                         # The earlier attempts that DuckDB's mark and Loki's name.
                         | {"trials/records/attempt-10b-duckdb-test-machine.json", "trials/records/attempt-10b-loki-time-sharding.json"})

    def test_loki_at_ten_billion_rows_is_one_record_with_its_two_marks_and_the_questions_that_ended_it(self):
        size = next(size for size in build_data.read_json(os.path.join(TRACKED, "hard-logs.json"))["sizes"] if size["id"] == "10b")
        [record] = [record for record in size["records"] if record["engine"] == "loki"]
        self.assertEqual([(mark["kind"], mark["load_ranked"]) for mark in record["marked"]], [("settings_changed", True), ("own_configuration", True), ("count_not_equal", True)])
        self.assertEqual(record["marked"][0]["earlier_attempt"]["path"], "trials/records/attempt-10b-loki-time-sharding.json")
        self.assertIn("9,999,999,927", record["marked"][2]["text"])
        # The count is explained in part, and the words say which part: one row shown, three seen, sixty-nine inferred, in that order.
        self.assertTrue(record["marked"][2]["line"].endswith("73 short of the 10,000,000,000 it was sent, which is explained in part"))
        self.assertRegex(record["marked"][2]["why"], r"^Explained in part\. Shown, for one of the 73 rows: .* Seen, for the other three .* Inferred, for the hot service's 69: ")
        self.assertNotIn("not explained", record["marked"][2]["text"].lower())
        self.assertEqual((round(record["load"]["per_s"]), record["stored"]["bytes"]), (143032, 1070481786839))
        # None of the sixteen has a figure, and six of the forty-one have.
        self.assertEqual([record["sets"][kind]["latency"]["asked"] for kind in ("operations", "shaped")], [0, 6])
        ended = lambda kind: [ident for ident, answer in record["sets"][kind]["questions"].items() if answer.get("status") == "ended the engine"]
        self.assertEqual((ended("operations"), ended("shaped")), (["H06", "H08"], ["G21"]))

    def test_duckdb_at_ten_billion_rows_is_one_record_whose_load_is_not_ranked(self):
        size = next(size for size in build_data.read_json(os.path.join(TRACKED, "hard-logs.json"))["sizes"] if size["id"] == "10b")
        [record] = [record for record in size["records"] if record["engine"] == "duckdb"]
        [mark] = record["marked"]
        self.assertEqual((mark["kind"], mark["load_ranked"], mark["earlier_attempt"]["path"]), ("load_machine_changed", False, "trials/records/attempt-10b-duckdb-test-machine.json"))
        self.assertEqual((record["load"]["ranked"], record["load"]["machine"]["instance"], record["machine"]["instance"]), (False, "r8gd.8xlarge", "m8gd.4xlarge"))
        self.assertEqual((round(record["load"]["per_s"]), record["stored"]["bytes"]), (468880, 508178929036))
        asked = record["sets"]["operations"]
        self.assertEqual((asked["latency"]["asked"], asked["latency"]["of"], asked["checked"]["requests"], asked["checked"]["equal"]), (4, 16, 118, 84))
        self.assertEqual(asked["place"], {"cold": None, "warm": None})

    def test_an_engine_whose_record_is_not_there_is_not_shown(self):
        with tempfile.TemporaryDirectory() as root:
            tree = a_records_tree(root)
            for name in ("hard-1b-opensearch.json", "shaped-1b-opensearch.json"):
                os.remove(os.path.join(tree, name))
            hard = hard_logs(tree)
        self.assertEqual([[record["engine"] for record in size["records"]] for size in hard["sizes"]],
                         [["siglake", "quickwit-oss", "clickhouse", "duckdb", "loki"], ["siglake", "quickwit-oss", "clickhouse", "opensearch", "duckdb", "loki"]])

    def test_an_engine_whose_load_did_not_complete_is_listed_with_how_it_ended_and_no_figure(self):
        # DuckDB at ten billion rows as it stood before its table was made on another machine: the attempts alone, as its record.
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as empty:
            tree = a_records_tree(root, hard__10b__duckdb=an_attempt("duckdb", 10000000000))
            if os.path.exists(os.path.join(tree, "shaped-10b-duckdb.json")):
                os.remove(os.path.join(tree, "shaped-10b-duckdb.json"))
            files = build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "trial-records": tree, "agent-traces": empty, "hard-metrics": empty})
        size = next(size for size in json.loads(files["hard-logs.json"])["sizes"] if size["id"] == "10b")
        record = next(record for record in size["records"] if record["engine"] == "duckdb")
        self.assertTrue(build_data.did_not_load(record))
        self.assertEqual((record["sets"], record["load"]["per_s"], record["load"]["seconds"], record["stored"]["bytes"]), ({}, None, None, None))
        self.assertEqual(record["marks"], {"who": "Load did not complete: no table, so nothing was asked. Not ranked", "load": "Did not complete, in 2 attempts", "stored": "No table"})
        for attempt in record["load"]["attempts"]:
            self.assertIn(attempt["ended_in_its_own_words"], record["said"][0]["text"])
        row = next(row for row in parsed(files["hard-logs-10b-records.csv"])[1] if row["engine"] == record["engine"])
        self.assertEqual((row["standing"], row["load_ended_when"], row["load_cost_not_made_because"], row["stored_cost_not_made_because"], row["load_rows_per_s"], row["stored_bytes"]),
                         ("load did not complete", "it did not complete, in 2 attempts", "its load did not complete", "its load did not complete, so it has no table", "", ""))

    def test_no_other_record_of_datadog_byoc_is_read(self):
        with tempfile.TemporaryDirectory() as root:
            tree = a_records_tree(root, hard__1b__cloudprem=lambda record: {"engine": "x"})
            with self.assertRaisesRegex(build_data.Refused, "Datadog BYOC are its publisher's"):
                hard_logs(tree)
        with tempfile.TemporaryDirectory() as root:
            tree = a_records_tree(root, hard__1b__other=lambda record: {"engine": "CloudPrem 1.0"})
            with self.assertRaisesRegex(build_data.Refused, "Datadog BYOC are its publisher's"):
                hard_logs(tree)

    def test_a_record_that_does_not_hold_together_is_refused_with_the_readers_words(self):
        def fewer(record):
            record["rows"] = 5
        with tempfile.TemporaryDirectory() as root:
            tree = a_records_tree(root, hard__1b__clickhouse=fewer)
            with self.assertRaisesRegex(build_data.Refused, "clickhouse: its run is of a different number of rows"):
                hard_logs(tree)

    def test_records_under_held_or_nowhere_are_refused(self):
        with tempfile.TemporaryDirectory() as root:
            tree = a_records_tree(os.path.join(root, "held"))
            with self.assertRaisesRegex(build_data.Refused, "held"):
                hard_logs(tree)
            with self.assertRaisesRegex(build_data.Refused, "absent"):
                hard_logs(os.path.join(root, "nowhere"))


SETTINGS_CHANGED = {
    "settings": {"LOKI_TIME_SHARDING": {"earlier": "true", "now": "false"}, "LOKI_MAX_CHUNK_AGE": {"earlier": "336h", "now": "2400h"}},
    "means": "a made-up sentence on what they do", "why": "a made-up reason", "earlier_attempt": "attempt-10b-loki-made-up.json",
    "earlier_records": {"hard-1b-loki.json": "2026-01-01"}}
ADAPTER_WAIT_NOT_KEPT = {"wait_seconds": 3600, "wait_ended_utc": "2026-01-02T03:04:05Z", "merge_seconds": 5400, "steps_by_hand": ["refresh the index", "take the snapshot"],
                         "means": "a made-up sentence on what it does", "why": "a made-up reason"}
LOAD_MACHINE_CHANGED = {"rule_not_kept": "the table was made on a machine with more memory, a made-up one", "load_machine": "r8gd.8xlarge", "load_machine_memory_gib": 256,
                        "load_settings_changed": ["memory_limit 192GB (published: 48GB)"], "asked_on": "m8gd.4xlarge", "earlier_attempt": "attempt-1b-duckdb-made-up.json"}


def an_attempt(engine, rows):
    """The record of an attempt that did not complete, made from the tree's own of that engine at ten billion rows."""
    def make(_):
        found = [name for name in os.listdir(TRIAL_RECORDS) if re.fullmatch(r"(?:hard|attempt)-10b-%s[a-z0-9-]*\.json" % engine, name)]
        attempt = next(record for record in (build_data.read_json(os.path.join(TRIAL_RECORDS, name)) for name in sorted(found)) if record["load"].get("completed") is False)
        return {**attempt, "rows": rows}
    return make


class WhatIsSaidBesideSiglakesFigures(unittest.TestCase):
    def test_a_note_of_the_load_is_the_records_and_one_of_a_mean_is_its_sets(self):
        name = "hard-10b"
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as empty:
            tests = build_data.read_json(os.path.join(LAKE_TRIALS, "runs.json"))["tests"]
            for file in ["runs.json", "published-field.json", *(os.path.basename(test["data"]) for test in tests)]:
                shutil.copy(os.path.join(LAKE_TRIALS, file), root)
            path = os.path.join(root, os.path.basename(next(test["data"] for test in tests if test["id"] == name)))
            held = build_data.read_json(path)
            said = lambda what: {"line": what, "text": "Of its %s." % what}
            held["siglake"]["notes"] = {"load": said("load"), "warm": said("warm mean")}
            held["sets"][1]["siglake"]["notes"] = {"cold": said("cold mean")}
            # A mark of Siglake's own record is one as another engine's is.
            held["siglake"]["marks"] = next(engine["marks"] for engine in held["engines"] if engine["id"] == "quickwit-oss")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(held, handle)
            files = build_data.built(DEFINITIONS, {"lake-trials": root, "agent-traces": empty, "hard-metrics": empty})
        hard = json.loads(files["hard-logs.json"])
        record = next(record for record in next(size for size in hard["sizes"] if size["id"] == "10b")["records"] if record["engine"] == "siglake")
        self.assertEqual((record["notes"], record["sets"]["operations"]["notes"]), (["Of its load."], ["Of its warm mean."]))
        self.assertEqual([mark["kind"] for mark in record["marked"]], ["settings_apart"])
        self.assertEqual(next(row["mark"] for row in csv.DictReader(io.StringIO(files["hard-logs-10b-records.csv"], newline="")) if row["engine"] == "siglake"), record["marked"][0]["text"])
        self.assertEqual(record["sets"]["shaped"]["notes"], ["Of its cold mean.", "This set was asked in rounds of its own, apart from the other set of the same table."])


class RecordsWithAMark(unittest.TestCase):
    """The billion's records of three engines, each given a made-up mark of one kind."""

    @classmethod
    def setUpClass(cls):
        def give(mark, held):
            return lambda record: record.update({mark: held})
        changes = {"attempt__10b__loki__made__up": an_attempt("loki", 10000000000), "attempt__1b__duckdb__made__up": an_attempt("duckdb", 1000000000)}
        for engine, mark, held in (("loki", "settings_changed", SETTINGS_CHANGED), ("opensearch", "adapter_wait_not_kept", ADAPTER_WAIT_NOT_KEPT), ("duckdb", "load_machine_changed", LOAD_MACHINE_CHANGED)):
            for kind in ("hard", "shaped"):
                changes["%s__1b__%s" % (kind, engine)] = give(mark, held)
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as empty:
            tree = a_records_tree(root, **changes)
            cls.files = build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "trial-records": tree, "agent-traces": empty, "hard-metrics": empty})
        cls.hard = json.loads(cls.files["hard-logs.json"])
        cls.records = {record["engine"]: record for record in cls.hard["sizes"][0]["records"]}
        cls.tracked = {record["engine"]: record for record in build_data.read_json(os.path.join(TRACKED, "hard-logs.json"))["sizes"][0]["records"]}

    def test_each_is_its_engines_one_record_with_its_mark(self):
        self.assertEqual(list(self.records), list(self.tracked))
        self.assertEqual({engine: [mark["kind"] for mark in record.get("marked", [])] for engine, record in self.records.items() if "marked" in record},
                         {"quickwit-oss": ["settings_apart"], "duckdb": ["load_machine_changed"], "opensearch": ["adapter_wait_not_kept"], "loki": ["settings_changed", "own_configuration"]})
        self.assertEqual({engine: record["name"] for engine, record in self.records.items()}, {engine: record["name"] for engine, record in self.tracked.items()})
        self.assertEqual(self.records["loki"]["marked"][0]["line"], "two settings differ from its first configuration")
        self.assertNotIn("marked", self.records["clickhouse"])

    def test_a_load_with_a_disk_added_is_not_ranked_and_has_no_price(self):
        disk = {"rule_not_kept": "a made-up rule", "added_disk": "an added volume of 4 TB", "while_asked": "a made-up sentence", "means": "a made-up one", "why": "a made-up reason"}
        give = lambda record: record.update(adapter_wait_not_kept=ADAPTER_WAIT_NOT_KEPT, load_disk_added=disk)
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as empty:
            files = build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "trial-records": a_records_tree(root, hard__1b__opensearch=give, shaped__1b__opensearch=give), "agent-traces": empty, "hard-metrics": empty})
        record = next(record for record in json.loads(files["hard-logs.json"])["sizes"][0]["records"] if record["engine"] == "opensearch")
        self.assertEqual((record["load"]["ranked"], record["load"]["added_disk"], record["marks"]["load"]), (False, "an added volume of 4 TB", "Not ranked: made with an added volume of 4 TB"))
        self.assertEqual((record["cost"]["load"]["usd_per_billion"], record["cost"]["load"]["why_not"]), (None, "its load used an added volume of 4 TB, whose price is not in the machine's"))
        self.assertIsNotNone(record["cost"]["stored"]["usd_per_month_per_billion"])
        self.assertEqual([mark["load_ranked"] for mark in record["marked"]], [False, False])
        self.assertEqual(record["machine"], self.records["opensearch"]["machine"])

    def test_the_earlier_attempt_is_a_path_of_the_tree_with_how_it_ended(self):
        for engine, path, units, words in (("loki", "trials/records/attempt-10b-loki-made-up.json", 10000000000, "context deadline exceeded"),
                                           ("duckdb", "trials/records/attempt-1b-duckdb-made-up.json", 1000000000, "Its temporary files were on an EBS gp3 volume")):
            earlier = self.records[engine]["marked"][0]["earlier_attempt"]
            self.assertEqual((earlier["path"], earlier["units"]), (path, units))
            self.assertIn(words, earlier["ended"])
            self.assertIn(path, self.hard["sources_sha256"])
        self.assertNotIn("earlier_attempt", self.records["opensearch"]["marked"][0])

    def test_the_places_and_figures_are_what_they_are_without_a_mark(self):
        for engine, record in self.records.items():
            self.assertEqual(record["sets"], self.tracked[engine]["sets"], engine)
            for figure in ("per_s", "mib_per_s", "seconds"):
                self.assertEqual(record["load"][figure], self.tracked[engine]["load"][figure], engine)
            self.assertEqual(record["stored"], self.tracked[engine]["stored"], engine)

    def test_a_load_on_another_machine_is_said_to_be_unranked_beside_its_figures_and_is_priced_as_that_machine(self):
        duckdb = self.records["duckdb"]
        self.assertEqual((duckdb["machine"]["instance"], duckdb["load"]["machine"], duckdb["load"]["ranked"]), ("m8gd.4xlarge", {"instance": "r8gd.8xlarge", "memory_gib": 256}, False))
        self.assertEqual(duckdb["marks"], {"load": "Not ranked: made on r8gd.8xlarge"})
        price = next(entry for entry in DEFINITIONS["prices"]["machines"] if (entry["instance"], entry["region"]) == ("r8gd.8xlarge", duckdb["machine"]["region"]))
        cost = duckdb["cost"]["load"]
        self.assertEqual(cost["usd_per_hour"], price["usd_per_hour"])
        self.assertAlmostEqual(cost["usd_per_billion"], duckdb["load"]["seconds"] / 3600 * price["usd_per_hour"])
        self.assertGreater(cost["usd_per_hour"], self.tracked["duckdb"]["cost"]["load"]["usd_per_hour"])
        # Where no price was read for that machine there is none, and not the price of the machine it was asked on.
        fewer = {**DEFINITIONS["prices"], "machines": [entry for entry in DEFINITIONS["prices"]["machines"] if entry["instance"] != "r8gd.8xlarge"]}
        self.assertEqual(build_data.cost_of(duckdb, 1000000000, fewer)["load"], {"usd_per_billion": None, "usd_per_hour": None, "price": None, "why_not": "no list price was read for r8gd.8xlarge in us-west-2"})
        for engine in ("loki", "opensearch"):
            self.assertNotIn("ranked", self.records[engine]["load"])
            self.assertNotIn("marks", self.records[engine])
            self.assertEqual(self.records[engine]["cost"], self.tracked[engine]["cost"])

    def test_the_csv_files_say_the_mark_in_their_last_columns(self):
        mine = {name: parsed(text) for name, text in self.files.items() if name.startswith("hard-logs-1b") and name.endswith(".csv")}
        self.assertEqual({name.rsplit("-", 1)[-1] for name in mine}, {"records.csv", "standings.csv", "families.csv", "questions.csv"})
        for name, (header, rows) in mine.items():
            self.assertEqual(header[-1], "mark", name)
            for row in rows:
                self.assertEqual(row["mark"], " ".join(mark["text"] for mark in self.records[row["engine"]].get("marked", [])), name)
            # A file with a figure of the load or of what is stored says of each whether it is ranked.
            self.assertEqual("load_ranked" in header, name.endswith(("records.csv", "standings.csv")), name)
            if "load_ranked" in header:
                self.assertEqual(header[-2], "load_ranked", name)
                self.assertEqual({row["engine"]: row["load_ranked"] for row in rows}, {engine: "false" if engine == "duckdb" else "true" for engine in self.records}, name)
        # On Hippodrome our run of Quickwit has a mark, and Siglake's own record, which is of its defaults, and the publisher's have none. A size without a marked record has no such column.
        for name, (header, rows) in {name: parsed(text) for name, text in self.files.items() if name.startswith("hippodrome-1b") and name.endswith(".csv")}.items():
            self.assertEqual({row["engine"] for row in rows if row["mark"]}, {"quickwit-oss"}, name)
        unmarked = []
        for name in sorted(os.listdir(TRACKED)):
            if name.startswith(("agent-traces", "hard-metrics")) and name.endswith(".csv"):
                with open(os.path.join(TRACKED, name), encoding="utf-8") as handle:
                    unmarked.append(parsed(handle.read())[0])
        self.assertTrue(unmarked)
        self.assertFalse(any({"mark", "load_ranked"} & set(header) for header in unmarked))

    def test_a_mark_the_records_reader_refuses_is_refused_with_its_words(self):
        for engine, change, said in (("loki", {"settings_changed": {**SETTINGS_CHANGED, "earlier_attempt": "attempt-10b-loki-nowhere.json"}}, "which is not beside the record"),
                                     ("loki", {"changed_settings": SETTINGS_CHANGED}, "changed_settings, which this program does not know"),
                                     ("loki", {"count_not_equal": {"rows_sent": 1000000000, "rows_counted": 999999999, "counted_how": "a made-up way", "explained": "partly", "why": "a made-up reason"}},
                                      "does not say whether the difference is explained: true, false or \"in part\", and it has 'partly'")):
            with tempfile.TemporaryDirectory() as root:
                tree = a_records_tree(root, **{"hard__1b__" + engine: lambda record: record.update(change)})
                with self.assertRaisesRegex(build_data.Refused, said):
                    hard_logs(tree)


class ARecordOfATestsOwn(unittest.TestCase):
    def read(self, records):
        with tempfile.TemporaryDirectory() as root:
            return read_tree(a_metrics_tree(root, records))

    def test_rates_are_also_in_mib_of_otlp_and_stored_bytes_are_by_the_point(self):
        _, sizes, _, _, _ = self.read({"records/1b-siglake.json": a_record()})
        record = sizes[0]["records"][0]
        self.assertEqual((record["engine"], record["version"], record["date"], record["origin"]["kind"]), ("siglake", "1.0.0", "2026-12-19", "own"))
        self.assertEqual(record["machine"], {"instance": "m9gd.4xlarge", "region": "us-west-2"})
        self.assertAlmostEqual(record["load"]["mib_per_s"], 500000.0 * 322 / (1 << 20))
        self.assertAlmostEqual(record["load"]["ack_mib_per_s"], 800000.0 * 322 / (1 << 20))
        self.assertEqual((record["stored"]["per_unit"], record["stored"]["data_per_unit"], record["stored"]["index_per_unit"]), (24.0, 21.6, 2.4))
        self.assertEqual((sizes[0]["units"], sizes[0]["otlp_bytes_per_unit"], sizes[0]["estimated"]), (1000000, 322.0, False))
        self.assertTrue(sizes[1]["estimated"])

    def test_a_mean_is_over_the_right_answers_and_a_question_without_an_answer_has_no_time(self):
        _, sizes, _, _, _ = self.read({"records/1b-siglake.json": a_record()})
        asked = sizes[0]["records"][0]["sets"]["questions"]
        self.assertEqual(asked["latency"]["asked"], 2)
        self.assertEqual(asked["latency"]["of"], 3)
        self.assertAlmostEqual(asked["latency"]["cold_ms"], 200.0)
        self.assertAlmostEqual(asked["latency"]["warm_ms"], 20.0)
        self.assertEqual(asked["checked"], {"right": 2, "of": 3, "requests": 21, "equal": 18})
        # The sums are over the two questions answered right, and say so.
        self.assertEqual(asked["reads"], {"cold_gets": 10, "cold_bytes": 10000, "warm_gets": 2, "warm_bytes": 2000, "questions": 2})
        self.assertEqual(asked["questions"]["m10"], {"status": "no answer", "requests": 3, "answers_equal": 0, "reason": "no answer within 300 s"})

    def test_a_question_that_ran_out_of_time_says_the_deadline_its_record_names(self):
        late = a_record(deadline_seconds=60.0)
        del late["queries"][2]["reason"]
        _, sizes, _, _, _ = self.read({"records/1b-siglake.json": late})
        self.assertEqual(sizes[0]["records"][0]["sets"]["questions"]["questions"]["m10"], {"status": "no answer", "requests": 3, "answers_equal": 0, "reason": "no answer within 60 s"})
        late["queries"][2]["deadline_seconds"] = 300.0
        _, sizes, _, _, _ = self.read({"records/1b-siglake.json": late})
        self.assertEqual(sizes[0]["records"][0]["sets"]["questions"]["questions"]["m10"]["reason"], "no answer within 300 s")
        # Without a deadline in the record nothing is said.
        del late["deadline_seconds"], late["queries"][2]["deadline_seconds"]
        _, sizes, _, _, _ = self.read({"records/1b-siglake.json": late})
        self.assertNotIn("reason", sizes[0]["records"][0]["sets"]["questions"]["questions"]["m10"])

    def test_an_answer_called_right_must_be_the_truths_every_time(self):
        wrong = a_record()
        wrong["queries"][0]["answers_equal_to_oracle"] = 8
        with self.assertRaisesRegex(build_data.Refused, "called right"):
            self.read({"records/1b-siglake.json": wrong})

    def test_records_of_two_dates_are_both_kept_the_newest_first(self):
        earlier = a_record(collected="2026-12-19")
        later = a_record(engine="Siglake 1.0.1", collected="2027-01-15")
        with tempfile.TemporaryDirectory() as root:
            tree = a_metrics_tree(root, {"records/1b-siglake.json": earlier})
            # A second record of the same engine and size has a name of its own and a date of its own.
            with open(os.path.join(tree, "records", "1b-siglake.2027-01-15.json"), "w", encoding="utf-8") as handle:
                json.dump(later, handle)
            _, sizes, _, _, _ = read_tree(tree)
        self.assertEqual([(record["engine"], record["version"], record["date"]) for record in sizes[0]["records"]],
                         [("siglake", "1.0.1", "2027-01-15"), ("siglake", "1.0.0", "2026-12-19")])

    def test_two_records_of_one_engine_size_and_date_are_refused(self):
        with tempfile.TemporaryDirectory() as root:
            tree = a_metrics_tree(root, {"records/1b-siglake.json": a_record(), "records/1b-siglake.again.json": a_record()})
            with self.assertRaisesRegex(build_data.Refused, "two records"):
                read_tree(tree)

    def test_a_record_must_say_when_it_was_taken(self):
        with self.assertRaisesRegex(build_data.Refused, "no date"):
            self.read({"records/1b-siglake.json": a_record(collected=None)})

    def test_records_of_one_size_must_hold_the_same_points(self):
        other = a_record(engine="ClickHouse 26.10", points=999999)
        with self.assertRaisesRegex(build_data.Refused, "do not hold the same"):
            self.read({"records/1b-siglake.json": a_record(), "records/1b-clickhouse.json": other})


def as_the_run_wrote_it(**changes):
    """A record in the shape the metrics test's run writes: no date of its own, the corpus as its manifest counts it, rates until committed."""
    record = {
        "source": "trials/hard-metrics (run hm-1b, 2026-12-18): the 1b corpus sent as OTLP",
        "protocol": "One cold request and 5 warm ones; 3 rounds.",
        "engine": "Siglake 1.0.0",
        "machine": "m9gd.4xlarge",
        "rows": 1000000,
        "corpus": {"points": 1000000, "requests": 2000, "uncompressed_otlp_bytes": 322000000, "span_seconds": 604800, "series_ever_seen": 1600,
                   "series_alive_in_an_hour": {"least": 70, "median": 80, "most": 90}},
        "load": {"rows_per_second_acknowledged": 800000, "rows_per_second_committed": 500000, "otlp_mib_per_second_committed": 153.5, "committed_seconds": 2.0,
                 "live_files": 3, "live_rows": 1000000, "live_data_bytes": 21600000, "live_index_bytes": 2400000, "live_bytes": 24000000},
        "setup": {"server": "siglake serve: its own defaults"},
        "queries": [
            {"id": "m00", "asks": "Every point of this corpus.", "requests": 18, "answers_equal_to_truth": 18, "status": "passed", "cold_ms": 100.0, "warm_ms": 10.0},
            {"id": "m01", "asks": "The newest value of a pod of this corpus.", "requests": 18, "answers_equal_to_truth": 0, "status": "error", "statuses": {"error": 18},
             "details": ['{"error":"Resources exhausted: no room\\ncaused by more","kind":"memory"}'] * 2},
            {"id": "m10", "asks": "The series ever seen.", "requests": 18, "answers_equal_to_truth": 0, "status": "error", "statuses": {"error": 18}, "details": ["502 Bad Gateway"]},
        ],
    }
    record.update(changes)
    return record


class ARecordAsTheMetricsRunWroteIt(unittest.TestCase):
    def read(self, records):
        with tempfile.TemporaryDirectory() as root:
            return read_tree(a_metrics_tree(root, records))

    def test_it_is_read_under_the_name_the_run_gave_it(self):
        _, sizes, digests, _, _ = self.read({"records/hard-metrics-1b-siglake.json": as_the_run_wrote_it()})
        record, = sizes[0]["records"]
        self.assertEqual((record["engine"], record["date"], record["machine"]["instance"], record["counted"]), ("siglake", "2026-12-18", "m9gd.4xlarge", 1000000))
        self.assertEqual((record["load"]["per_s"], record["load"]["ack_per_s"], record["load"]["seconds"]), (500000, 800000, 2.0))
        self.assertIn("committed", record["load"]["until"])
        self.assertAlmostEqual(record["load"]["mib_per_s"], 500000 * 322 / 2 ** 20)
        self.assertEqual((record["stored"]["per_unit"], record["stored"]["data_per_unit"], record["stored"]["index_per_unit"], record["stored"]["objects"]),
                         (24.0, 21.6, 2.4, {"kind": "files", "count": 3}))
        self.assertIn("Server: siglake serve: its own defaults", record["notes"])
        self.assertIn("trials/hard-metrics/records/hard-metrics-1b-siglake.json", digests)

    def test_a_question_given_up_for_a_reason_the_engine_names_is_refused(self):
        _, sizes, _, _, _ = self.read({"records/hard-metrics-1b-siglake.json": as_the_run_wrote_it()})
        asked = sizes[0]["records"][0]["sets"]["questions"]
        self.assertEqual({qid: answer["status"] for qid, answer in asked["questions"].items()}, {"m00": "right", "m01": "refused", "m10": "no answer"})
        self.assertEqual(asked["questions"]["m01"]["reason"], "every request of it was answered with an error of the kind memory, which began: Resources exhausted: no room")
        self.assertEqual(asked["checked"], {"right": 1, "of": 3, "requests": 54, "equal": 18})
        self.assertEqual((asked["latency"]["asked"], asked["latency"]["of"]), (1, 3))
        self.assertAlmostEqual(asked["latency"]["cold_ms"], 100.0)

    def test_a_question_the_record_itself_calls_refused_keeps_the_engines_words(self):
        record = as_the_run_wrote_it()
        given_up = next(query for query in record["queries"] if query["id"] == "m01")
        # As the run writes it now: the status is the record's, and its reason is the kind of the error alone.
        given_up.update(status="refused", reason="memory")
        _, sizes, _, _, _ = self.read({"records/hard-metrics-1b-siglake.json": record})
        answer = sizes[0]["records"][0]["sets"]["questions"]["questions"]["m01"]
        self.assertEqual((answer["status"], answer["reason"]), ("refused", "every request of it was answered with an error of the kind memory, which began: Resources exhausted: no room"))
        # Without the engine's replies, the record's own reason is all there is.
        del given_up["details"]
        _, sizes, _, _, _ = self.read({"records/hard-metrics-1b-siglake.json": record})
        self.assertEqual(sizes[0]["records"][0]["sets"]["questions"]["questions"]["m01"]["reason"], "memory")

    def test_the_size_is_described_by_what_its_manifest_counted_and_asked_in_its_own_words(self):
        _, sizes, _, _, _ = self.read({"records/hard-metrics-1b-siglake.json": as_the_run_wrote_it()})
        self.assertEqual(sizes[0]["facts"], [{"label": "Series alive in an hour", "value": "70 to 90"}, {"label": "Series ever seen", "value": "1,600"},
                                             {"label": "Span", "value": "7 days"}, {"label": "OTLP requests", "value": "2,000"}])
        self.assertEqual((sizes[0]["units"], sizes[0]["estimated"], sizes[0]["asks"]["m00"]), (1000000, False, "Every point of this corpus."))
        self.assertTrue(sizes[1]["estimated"] and sizes[1]["pending"])

    def test_a_rate_that_is_not_its_bytes_is_refused(self):
        wrong = as_the_run_wrote_it()
        wrong["load"]["otlp_mib_per_second_committed"] = 200.0
        with self.assertRaisesRegex(build_data.Refused, "MiB a second"):
            self.read({"records/hard-metrics-1b-siglake.json": wrong})

    def test_a_record_without_any_date_is_refused(self):
        with self.assertRaisesRegex(build_data.Refused, "no date"):
            self.read({"records/hard-metrics-1b-siglake.json": as_the_run_wrote_it(source="a run")})


def asked_in_its_own_language(**changes):
    """A record of an engine asked in a language of its own: one question said as it stands, one said with a difference and right, one the language cannot say."""
    record = as_the_run_wrote_it(engine="Mimir 3.2.7")
    record["load"] = {"rows_per_second_acknowledged": 800000, "rows_per_second_committed": 500000, "otlp_mib_per_second_committed": 153.5, "committed_seconds": 2.0,
                      "table": {"blocks": 5}, "live_data_bytes": 14000000, "live_index_bytes": 9000000, "live_bytes": 24000000, "s3_objects": 40}
    record["queries"] = [
        {"id": "m00", "asks": "Every point of this corpus.", "requests": 18, "answers_equal_to_truth": 18, "status": "passed", "cold_ms": 100.0, "warm_ms": 10.0,
         "said": "with a difference", "said_how": "Its series do not say a metric's kind, so the question names the metrics of each kind."},
        {"id": "m01", "asks": "The newest value of a pod of this corpus.", "requests": 18, "answers_equal_to_truth": 18, "status": "passed", "cold_ms": 400.0, "warm_ms": 40.0, "said": "exactly"},
        {"id": "m10", "asks": "The series ever seen.", "requests": 0, "status": "not_said", "why": "Its language has no function that gives a bucket's number.",
         "nearest": "A value inside the bucket."},
    ]
    record["verdicts"] = {"questions": 3, "every_answer_the_truths": 2, "language": "PromQL", "said_exactly": {"questions": ["m01"], "of_them_the_truths": ["m01"]},
                          "said_with_a_difference": {"questions": ["m00"], "of_them_the_truths": ["m00"]}, "cannot_be_said": ["m10"], "is": "The first count is the verdict."}
    record.update(changes)
    return record


class AQuestionSaidWithADifference(unittest.TestCase):
    """An engine asked in a language of its own: a question said with a difference keeps its verdict and carries the difference its record names."""

    def read(self, record):
        with tempfile.TemporaryDirectory() as root:
            return read_tree(a_metrics_tree(root, {"records/hard-metrics-1b-mimir.json": record}))

    def test_it_keeps_its_verdict_and_carries_the_difference(self):
        _, sizes, _, _, _ = self.read(asked_in_its_own_language())
        record, = sizes[0]["records"]
        asked = record["sets"]["questions"]
        self.assertEqual((record["engine"], record["name"], record["version"]), ("mimir", "Mimir", "3.2.7"))
        self.assertEqual((asked["questions"]["m00"]["status"], asked["questions"]["m00"]["cold_ms"]), ("right", 100.0))
        self.assertEqual(asked["questions"]["m00"]["note"], "Its series do not say a metric's kind, so the question names the metrics of each kind.")
        self.assertNotIn("note", asked["questions"]["m01"])
        self.assertEqual(asked["said"], {"language": "PromQL", "with_a_difference": ["m00"]})
        # The question its language cannot say is the state every such question has, with no note of this kind; the table's objects are its blocks.
        self.assertEqual(asked["questions"]["m10"], {"status": "cannot be said", "reason": "Its language has no function that gives a bucket's number. The nearest thing that can be said. A value inside the bucket."})
        self.assertEqual(asked["checked"], {"right": 2, "of": 3, "requests": 36, "equal": 36})
        self.assertEqual(record["stored"]["objects"], {"kind": "blocks", "count": 5})
        wrong = asked_in_its_own_language()
        wrong["queries"][0].update(status="wrong", answers_equal_to_truth=0, statuses={"wrong": 18}, details=["points: 9 where the truth has 10 in {}"])
        wrong["verdicts"].update(every_answer_the_truths=1)
        wrong["verdicts"]["said_with_a_difference"]["of_them_the_truths"] = []
        _, sizes, _, _, _ = self.read(wrong)
        answer = sizes[0]["records"][0]["sets"]["questions"]["questions"]["m00"]
        # Wrong by the test's rule, with no time; the difference it was said with stands beside the reason and in no one's place.
        self.assertEqual((answer["status"], answer["reason"], "cold_ms" in answer), ("wrong", "an answer was not the truth's: points: 9 where the truth has 10 in {}", False))
        self.assertEqual(answer["note"], "Its series do not say a metric's kind, so the question names the metrics of each kind.")
        said = {entry["kind"]: entry["text"] for entry in sizes[0]["records"][0]["said"]}
        self.assertEqual(said["said"], "Mimir was asked in PromQL. m00 was said with a difference from the question's own words, which each question names: none of the answers is the truth's. "
                                       "A difference in the saying changes no verdict: an answer is right where it is the truth's.")

    def test_what_is_said_under_the_table_is_made_from_the_records_marks(self):
        _, sizes, _, _, _ = self.read(asked_in_its_own_language())
        said = {entry["kind"]: entry["text"] for entry in sizes[0]["records"][0]["said"]}
        self.assertEqual(said["said"], "Mimir was asked in PromQL. m00 was said with a difference from the question's own words, which each question names: the answers are the truth's. "
                                       "A difference in the saying changes no verdict: an answer is right where it is the truth's.")
        self.assertIn("1 of the 3 questions cannot be said in its own language (m10)", said["cannot-be-said"])

    def test_the_records_list_must_be_the_questions_so_marked(self):
        unnamed = asked_in_its_own_language()
        unnamed["verdicts"]["said_with_a_difference"]["questions"] = []
        with self.assertRaisesRegex(build_data.Refused, "do not name the questions said with a difference"):
            self.read(unnamed)
        nameless = asked_in_its_own_language()
        del nameless["verdicts"]["language"]
        with self.assertRaisesRegex(build_data.Refused, "does not name the language"):
            self.read(nameless)
        blank = asked_in_its_own_language()
        del blank["queries"][0]["said_how"]
        with self.assertRaisesRegex(build_data.Refused, "does not name it"):
            self.read(blank)

    def test_the_csv_of_the_questions_has_the_difference_in_a_column_of_its_own(self):
        with tempfile.TemporaryDirectory() as root:
            tree = a_metrics_tree(root, {"records/hard-metrics-1b-mimir.json": asked_in_its_own_language()})
            sets, sizes, _, declared, _ = read_tree(tree)
        test = test_named("hard-metrics", PLAIN)
        for size in sizes:
            size["standing"] = build_data.standing(size["records"])
            build_data.places(size, ["questions"])
        files, _ = build_data.tables(test, sizes[0], [{"id": "questions", "families": [], "questions": sets["questions"]}])
        header, rows = parsed(files["hard-metrics-1b-questions-questions.csv"])
        self.assertEqual(header[-2:], ["reason", "said_with_a_difference"])
        by_question = {row["question"]: row for row in rows}
        self.assertEqual((by_question["m10"]["status"], by_question["m10"]["cold_ms"], by_question["m10"]["said_with_a_difference"]), ("cannot be said", "", ""))
        self.assertEqual(by_question["m00"]["said_with_a_difference"], "Its series do not say a metric's kind, so the question names the metrics of each kind.")


IN_BATCHES = [{"engine": "clickhouse", "id": "batch-100000", "stands": True, "label": "in batches of 100,000 points, its parts in S3"},
              {"engine": "clickhouse", "id": "", "label": "in batches of 10,000 points, its parts in S3"},
              {"engine": "clickhouse", "id": "local-disk", "object_storage": False, "label": "in batches of 100,000 points, its tables on the machine's own disk"}]
EVERY = [{"id": qid, "requests": 18, "answers_equal_to_truth": 18, "status": "passed", "cold_ms": 100.0, "warm_ms": 10.0} for qid in ("m00", "m01", "m10")]


def behind_a_collector(said, in_s3=True, queries=None, **load):
    """A record of a store that stands behind a collector, as the metrics run writes it: what it says after its version is how it was set up."""
    record = as_the_run_wrote_it(engine="ClickHouse 26.11.24.18 behind the OpenTelemetry Collector 0.167.0, " + said, region="us-west-2")
    # What a record says of itself beside its load: the rows its tables ended with, and its verdicts.
    record.update({key: load.pop(key) for key in ("rows", "verdicts") if key in load})
    record["load"] = dict(record["load"], **({"s3_objects": 40} if in_s3 else {}), **load)
    if queries is not None:
        record["queries"] = queries
    return record


class ArrangementsOfAnEngine(unittest.TestCase):
    """Where a test set an engine up in more than one way, its definition says which arrangement stands; the others are listed and have no place."""

    def read(self, records, arrangements=IN_BATCHES):
        with tempfile.TemporaryDirectory() as root:
            return read_tree(a_metrics_tree(root, records), definitions=arranged(*arrangements))

    def built(self, records, arrangements=IN_BATCHES):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as empty:
            tree = a_metrics_tree(root, records)
            return build_data.built(arranged(*arrangements), {"lake-trials": LAKE_TRIALS, "agent-traces": empty, "hard-metrics": tree, "questions": {"hard-metrics": os.path.join(tree, "questions.json")}})

    def test_a_files_name_is_its_engines_and_then_its_arrangements(self):
        _, sizes, _, _, _ = self.read({"records/hard-metrics-1b-clickhouse.json": behind_a_collector("batches of 10,000"),
                                       "records/hard-metrics-1b-clickhouse-batch-100000.json": behind_a_collector("batches of 100,000"),
                                       "records/hard-metrics-1b-siglake.json": as_the_run_wrote_it()})
        # Two records of one engine, size and date are kept, the one that stands first; the version is what follows the engine's name, not the record's last word.
        self.assertEqual([(record["engine"], record["version"], (record.get("arrangement") or {}).get("id"), build_data.stands(record)) for record in sizes[0]["records"]],
                         [("siglake", "1.0.0", None, True), ("clickhouse", "26.11.24.18", "batch-100000", True), ("clickhouse", "26.11.24.18", "", False)])
        self.assertEqual(sizes[0]["records"][1]["full_name"], "ClickHouse 26.11.24.18 behind the OpenTelemetry Collector 0.167.0, batches of 100,000")
        self.assertEqual(build_data.standing(sizes[0]["records"])["rows"], [{"engine": "siglake", "record": 0, "earlier": [], "elsewhere": []},
                                                                           {"engine": "clickhouse", "record": 1, "earlier": [], "elsewhere": [], "arranged": [2]}])

    def test_an_arrangement_the_definitions_do_not_list_is_refused(self):
        with self.assertRaisesRegex(build_data.Refused, "lists no arrangement 'on-tape' of clickhouse"):
            self.read({"records/1b-clickhouse-on-tape.json": behind_a_collector("batches of 100,000")})

    def test_one_arrangement_of_an_engine_stands_and_only_one(self):
        for standing in ((), (0, 1)):
            arrangements = [dict(entry, stands=at in standing) for at, entry in enumerate(IN_BATCHES)]
            with self.assertRaisesRegex(build_data.Refused, "one arrangement of clickhouse stands"):
                self.read({"records/1b-clickhouse.json": behind_a_collector("batches of 10,000")}, arrangements)

    def test_a_figure_in_an_arrangements_label_is_one_the_record_has(self):
        with self.assertRaisesRegex(build_data.Refused, "call this arrangement"):
            self.read({"records/1b-clickhouse-batch-100000.json": behind_a_collector("batches of 50,000")})

    def test_where_the_table_is_kept_is_what_the_record_counted(self):
        with self.assertRaisesRegex(build_data.Refused, "its table is in object storage and the record counts no objects"):
            self.read({"records/1b-clickhouse-batch-100000.json": behind_a_collector("batches of 100,000", in_s3=False)})
        with self.assertRaisesRegex(build_data.Refused, "its table is not in object storage and the record counts 40 objects"):
            self.read({"records/1b-clickhouse-local-disk.json": behind_a_collector("batches of 100,000")})

    def test_only_the_arrangement_that_stands_has_a_place_and_a_table_on_a_disk_has_no_month_in_a_store(self):
        fastest = [dict(query, cold_ms=1.0, warm_ms=1.0) for query in EVERY]
        slower = [dict(query, cold_ms=400.0, warm_ms=40.0) for query in EVERY]
        files = self.built({"records/1b-siglake.json": as_the_run_wrote_it(queries=EVERY),
                            "records/1b-clickhouse-batch-100000.json": behind_a_collector("batches of 100,000", queries=slower),
                            "records/1b-clickhouse-local-disk.json": behind_a_collector("batches of 100,000, tables on the machine's disk", in_s3=False, queries=fastest)})
        size = json.loads(files["hard-metrics.json"])["sizes"][0]
        siglake, in_s3, on_disk = size["records"]
        # The record on the machine's disk is the fastest of the three and is not ranked: the two tables in object storage are.
        self.assertEqual([record["sets"]["questions"]["place"] for record in size["records"]], [{"cold": 1, "warm": 1}, {"cold": 2, "warm": 2}, {"cold": None, "warm": None}])
        self.assertEqual(size["standing"]["rows"][1], {"engine": "clickhouse", "record": 1, "earlier": [], "elsewhere": [], "arranged": [2]})
        self.assertEqual((on_disk["stored"]["in_object_store"], on_disk["cost"]["stored"]["usd_per_month_per_billion"], on_disk["cost"]["stored"]["why_not"]),
                         (False, None, "its table is not in object storage"))
        self.assertNotIn("in_object_store", in_s3["stored"])
        self.assertEqual(on_disk["marks"], {"who": "In batches of 100,000 points, its tables on the machine's own disk. Not a table in object storage: not ranked, and not drawn beside the others",
                                            "load": "Onto the machine's own disk, not into object storage"})
        self.assertEqual((in_s3["marks"], siglake["marks"]), ({"who": "In batches of 100,000 points, its parts in S3"}, {}))
        # The CSVs say which arrangement a row is of, that the other has no place, and where each table is kept.
        _, rows = parsed(files["hard-metrics-1b-questions-standings.csv"])
        self.assertEqual([(row["engine"], row["standing"], row["place_by_cold"], row["arrangement"]) for row in rows],
                         [("siglake", "ranked", "1", ""), ("clickhouse", "ranked", "2", "in batches of 100,000 points, its parts in S3"),
                          ("clickhouse", "other arrangement", "", "in batches of 100,000 points, its tables on the machine's own disk")])
        _, rows = parsed(files["hard-metrics-1b-records.csv"])
        self.assertEqual([row["table_in_object_storage"] for row in rows], ["true", "true", "false"])

    def test_a_record_that_was_not_sent_the_requests_has_no_load_rate(self):
        given = as_the_run_wrote_it(engine="DuckDB 2.0.1")
        given["load"] = {"input": "the generator's Parquet of the points. Not the OTLP requests.", "what_the_figure_is": "How long one COPY took. It is not an OTLP ingest.",
                         "committed_seconds": 570.0, "rows_per_second_committed": 1754, "live_files": 1, "live_rows": 1000000, "live_bytes": 20000000, "s3_objects": 1}
        _, sizes, _, _, _ = self.read({"records/1b-duckdb.json": given}, [])
        record, = sizes[0]["records"]
        # The rate of the COPY is in the record and is not a load rate here: no rate, no MiB a second, no time of a load.
        self.assertEqual([record["load"][key] for key in ("per_s", "mib_per_s", "ack_per_s", "seconds", "until")], [None] * 5)
        self.assertEqual(record["load"]["given_instead"], {"seconds": 570.0, "is": "How long one COPY took. It is not an OTLP ingest."})
        self.assertEqual(record["marks"], {"load": "No load rate: it was not sent the OTLP requests", "stored": "Of what it was given, not of the OTLP requests"})
        self.assertEqual(record["said"], [{"kind": "not-sent", "text": "DuckDB has no load rate. It was given the generator's Parquet of the points. Not the OTLP requests."}])
        self.assertEqual(record["stored"]["per_unit"], 20.0)

    def test_a_load_whose_tables_did_not_end_with_the_corpus_has_no_rate(self):
        lost = {"rows_by_kind_equal_the_corpus": False, "rows_by_kind_less_the_corpus": {"gauge": 30, "sum": -10}, "live_rows": 1000020, "committed_seconds": None,
                "rows_per_second_committed": None, "otlp_mib_per_second_committed": None, "collector_counters": {"exporter_send_failed_metric_points": 7}}
        _, sizes, _, _, _ = self.read({"records/1b-clickhouse.json": behind_a_collector("batches of 10,000", rows=1000020, **lost)}, [])
        record, = sizes[0]["records"]
        self.assertEqual((record["load"]["per_s"], record["load"]["mib_per_s"], record["load"]["seconds"], record["load"]["ack_per_s"]), (None, None, None, 800000))
        self.assertEqual(record["load"]["not_held"], {"counted": 1000020, "sent": 1000000, "short": 10, "over": 30, "gave_up": 7})
        # The size is the corpus's points, whatever the tables ended with; what they ended with is the record's count.
        self.assertEqual((sizes[0]["units"], record["counted"]), (1000000, 1000020))
        self.assertEqual(record["marks"]["load"], "No load rate: its tables did not end with the corpus")
        self.assertEqual(record["said"], [{"kind": "not-held", "text": "ClickHouse: its tables did not end with the corpus. They held 1,000,020 points where 1,000,000 were sent: "
                                           "10 too few of some kinds and 30 too many of others, and the collector's exporter counted 7 it gave up on. It has no load rate, and its answers are of those tables."}])
        with self.assertRaisesRegex(build_data.Refused, "its kinds are not as far from the corpus as its rows are"):
            self.read({"records/1b-clickhouse.json": behind_a_collector("batches of 10,000", **dict(lost, live_rows=1000099))}, [])

    def test_a_load_that_was_sent_twice_gives_both_rates_and_does_not_call_either_settled(self):
        twice = {"the_first_load": {"rows_per_second_committed": 480000, "committed_seconds": 2.1, "live_bytes": 24000100, "s3_slow_down_answers_in_clickhouse_log": {"while_sending": 90}},
                 "s3_requests_throttled": {"write_requests": 3000, "of_them_throttled": 60}, "s3_slow_down_answers_in_clickhouse_log": {"while_sending": 40},
                 "against_the_first_load_percent": {"rows_per_second_committed": 4.2}}
        _, sizes, _, _, _ = self.read({"records/1b-clickhouse.json": behind_a_collector("batches of 100,000", **twice)}, [])
        record, = sizes[0]["records"]
        found = record["load"]["twice"]
        self.assertEqual((record["load"]["per_s"], found["first_per_s"], found["apart_percent"], found["write_requests_slowed"], found["write_requests"], found["slow_down_lines_while_sending"]),
                         (500000, 480000, 4.2, 60, 3000, {"first": 90, "second": 40}))
        self.assertAlmostEqual(found["first_mib_per_s"], 480000 * 322 / 2 ** 20)
        # 4.2% apart is not settled closer than 5%: the bound is the next whole percent above how far apart the two are.
        self.assertEqual(record["marks"]["load"], "Sent twice, 4.2% apart: not settled closer than 5%")
        self.assertEqual(record["said"], [{"kind": "twice", "text": "ClickHouse was sent its load twice, into new tables each time. The rate shown is the second's, 500,000 points/s (153.5 MiB/s); "
                                           "the first's was 480,000 points/s (147.4 MiB/s). They are 4.2% apart, so its rate is not settled closer than 5%. S3 throttled 60 of the second load's "
                                           "3,000 requests to write (2.00%), and its log has S3 answering SlowDown 90 times while the first was sent against 40 while the second was."}])
        with self.assertRaisesRegex(build_data.Refused, "its two loads are not as far apart as it says"):
            self.read({"records/1b-clickhouse.json": behind_a_collector("batches of 100,000", **dict(twice, against_the_first_load_percent={"rows_per_second_committed": 9.0}))}, [])

    def test_an_answer_that_is_the_truths_only_to_the_second_is_wrong_and_the_record_says_which(self):
        queries = [EVERY[0],
                   {"id": "m01", "requests": 18, "answers_equal_to_truth": 0, "status": "wrong", "statuses": {"wrong": 18}, "details": ["time_ns: 1000 where the truth has 1042 in {}"],
                    "to_the_second": {"the_truths_cut_to_the_second": True, "cold_ms": 5.0, "warm_ms": 1.0}},
                   {"id": "m10", "requests": 18, "answers_equal_to_truth": 0, "status": "wrong", "statuses": {"wrong": 18}, "details": ["points: 3 where the truth has 2 in {}"]}]
        verdicts = {"questions": 3, "every_answer_the_truths": 1, "not_the_truths_and_the_truths_to_the_second": ["m01"], "is": "The tables keep a time to the second and no more."}
        _, sizes, _, _, _ = self.read({"records/1b-clickhouse.json": behind_a_collector("batches of 100,000", queries=queries, verdicts=verdicts)}, [])
        asked = sizes[0]["records"][0]["sets"]["questions"]
        # The verdict stands: the answer is wrong, has no time and is in no mean. The second verdict is kept beside it.
        self.assertEqual(asked["questions"]["m01"], {"status": "wrong", "requests": 18, "answers_equal": 0, "to_the_second": True,
                                                     "reason": "an answer was not the truth's: time_ns: 1000 where the truth has 1042 in {}. With the truth's times cut down to the whole second the answer is the truth's"})
        self.assertEqual(asked["questions"]["m10"], {"status": "wrong", "requests": 18, "answers_equal": 0, "reason": "an answer was not the truth's: points: 3 where the truth has 2 in {}"})
        self.assertEqual((asked["checked"]["right"], asked["latency"]["asked"], asked["latency"]["cold_ms"]), (1, 1, 100.0))
        self.assertEqual(asked["to_the_second"], {"questions": ["m01"], "is": "The tables keep a time to the second and no more."})
        self.assertEqual(sizes[0]["records"][0]["marks"]["right"], "m01: the truth's only to the whole second. The verdict stands")
        self.assertEqual(sizes[0]["records"][0]["said"], [{"kind": "to-the-second", "text": "ClickHouse: 1 of its 3 answers are the truth's, and that is the verdict. m01 is not; with the truth's times cut down "
                                                           "to the whole second it is. Its record: \u201cThe tables keep a time to the second and no more.\u201d"}])
        with self.assertRaisesRegex(build_data.Refused, "its second verdict does not name the questions that have one"):
            self.read({"records/1b-clickhouse.json": behind_a_collector("batches of 100,000", queries=queries, verdicts=dict(verdicts, not_the_truths_and_the_truths_to_the_second=["m01", "m10"]))}, [])


class TheOtherStoresOfTheMetricsTest(unittest.TestCase):
    """The billion points as the tracked records give them: which record of each store stands, and what each says of its own figures."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as empty:
            cls.files = build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "agent-traces": empty, "hard-metrics": os.path.join(WEB, "..", "trials", "hard-metrics")})
        cls.billion = json.loads(cls.files["hard-metrics.json"])["sizes"][0]
        # A store's record of an earlier release is listed under the one that stands, and is not one of these.
        cls.earlier = [cls.billion["records"][at] for row in cls.billion["standing"]["rows"] for at in row["earlier"]]
        cls.records = {(record["engine"], (record.get("arrangement") or {}).get("id")): record for record in cls.billion["records"] if record not in cls.earlier}

    def test_one_record_of_each_store_stands_and_the_others_are_listed_under_it(self):
        self.assertEqual(list(self.records), [("siglake", None), ("clickhouse", "batch-100000"), ("clickhouse", "batch-10000"), ("clickhouse", "local-disk"), ("duckdb", ""), ("duckdb", "data-cache"),
                                              ("mimir", None)])
        # Siglake's newest release stands, and its record of the release before is kept as its earlier one.
        self.assertEqual((self.records[("siglake", None)]["version"], self.records[("siglake", None)]["date"]), ("1.0.1", "2026-12-20"))
        self.assertEqual([(record["engine"], record["version"], record["date"], record.get("arrangement")) for record in self.earlier], [("siglake", "1.0.0", "2026-12-18", None)])
        # No record of ClickHouse has the plain name: the arrangement whose tables did not hold the corpus is named for its batches, as the others are.
        self.assertFalse(os.path.exists(os.path.join(WEB, "..", "trials", "hard-metrics", "records", "hard-metrics-1b-clickhouse.json")))
        self.assertEqual(self.billion["standing"], {"machine": "m9gd.4xlarge", "machines": ["m9gd.4xlarge"], "rows": [
            {"engine": "siglake", "record": 0, "earlier": [1], "elsewhere": []}, {"engine": "clickhouse", "record": 2, "earlier": [], "elsewhere": [], "arranged": [3, 4]},
            {"engine": "duckdb", "record": 5, "earlier": [], "elsewhere": [], "arranged": [6]}, {"engine": "mimir", "record": 7, "earlier": [], "elsewhere": []}]})
        # Every record that stands keeps its table in object storage and was run on the one machine type.
        for row in self.billion["standing"]["rows"]:
            self.assertNotIn("in_object_store", self.billion["records"][row["record"]]["stored"])
        self.assertEqual({record["machine"]["instance"] for record in self.billion["records"]}, {"m9gd.4xlarge"})

    def test_a_place_is_only_of_a_record_that_stands_and_answered_every_question(self):
        places = {named: record["sets"]["questions"]["place"] for named, record in self.records.items()}
        right = {named: record["sets"]["questions"]["checked"]["right"] for named, record in self.records.items()}
        self.assertEqual(right, {("siglake", None): 17, ("clickhouse", "batch-100000"): 16, ("clickhouse", "batch-10000"): 14, ("clickhouse", "local-disk"): 16, ("duckdb", ""): 18, ("duckdb", "data-cache"): 18,
                                 ("mimir", None): 14})
        # DuckDB answered all eighteen and is the one ranked by the mean; its other arrangement answered them too and has no place.
        self.assertEqual({named for named, place in places.items() if place["cold"] or place["warm"]}, {("duckdb", "")})
        self.assertEqual(self.records[("siglake", None)]["sets"]["questions"]["questions"]["m10"]["status"], "refused")
        # The release before answered the same seventeen, and an earlier record has no place either.
        self.assertEqual([(record["sets"]["questions"]["checked"]["right"], record["sets"]["questions"]["place"]) for record in self.earlier], [(17, {"cold": None, "warm": None})])

    def test_clickhouse_is_the_arrangement_with_its_parts_in_s3_and_its_two_loads_are_both_given(self):
        record = self.records[("clickhouse", "batch-100000")]
        load, twice = record["load"], record["load"]["twice"]
        self.assertEqual((record["version"], record["arrangement"]["stands"], load["per_s"], load["ack_per_s"], load["seconds"]), ("26.11.24.18", True, 782585, 785647, 1284.2))
        self.assertAlmostEqual(load["mib_per_s"], 239.3, delta=0.05)
        self.assertEqual((twice["first_per_s"], twice["apart_percent"], twice["write_requests_slowed"], twice["write_requests"], twice["slow_down_lines_while_sending"]),
                         (761289, 2.8, 63348, 3080648, {"first": 93085, "second": 39421}))
        self.assertAlmostEqual(twice["first_mib_per_s"], 232.8, delta=0.05)
        self.assertEqual(record["marks"]["load"], "Sent twice, 2.8% apart: not settled closer than 3%")
        said = {entry["kind"]: entry["text"] for entry in record["said"]}
        self.assertIn("782,585 points/s (239.3 MiB/s); the first's was 761,289 points/s (232.8 MiB/s). They are 2.8% apart, so its rate is not settled closer than 3%.", said["twice"])
        self.assertIn("S3 throttled 63,348 of the second load's 3,080,648 requests to write (2.06%)", said["twice"])
        # Sixteen of eighteen is the verdict; the two that are the truth's to the second stay wrong and have no time.
        asked = record["sets"]["questions"]
        self.assertEqual((asked["checked"]["right"], asked["checked"]["of"], asked["to_the_second"]["questions"]), (16, 18, ["m01", "m15"]))
        for qid in ("m01", "m15"):
            self.assertEqual((asked["questions"][qid]["status"], asked["questions"][qid]["to_the_second"]), ("wrong", True))
            self.assertNotIn("cold_ms", asked["questions"][qid])
        self.assertIn("16 of its 18 answers are the truth's, and that is the verdict. m01 and m15 are not;", said["to-the-second"])
        self.assertIn("the exporter's tables keep a time to the second and no more", said["to-the-second"])

    def test_the_smaller_batches_did_not_hold_the_corpus_and_have_no_rate(self):
        record = self.records[("clickhouse", "batch-10000")]
        self.assertEqual((record["load"]["per_s"], record["load"]["mib_per_s"], record["load"]["seconds"], record["arrangement"]["stands"]), (None, None, None, False))
        self.assertEqual(record["load"]["not_held"], {"counted": 1007972158, "sent": 1004992911, "short": 424788, "over": 3404035, "gave_up": 652191})
        self.assertEqual((record["counted"], self.billion["units"]), (1007972158, 1004992911))
        # Its bytes for a point are over the points its tables held, as the test's own table of loads has them.
        self.assertAlmostEqual(record["stored"]["per_unit"], 23668238887 / 1007972158, places=12)
        self.assertEqual(round(record["stored"]["per_unit"], 2), 23.48)

    def test_the_table_on_the_machines_disk_is_marked_and_priced_as_no_table_in_a_store(self):
        record = self.records[("clickhouse", "local-disk")]
        self.assertEqual((record["stored"]["in_object_store"], record["arrangement"]["stands"], record["cost"]["stored"]["why_not"]), (False, False, "its table is not in object storage"))
        self.assertIn("Not a table in object storage: not ranked, and not drawn beside the others", record["marks"]["who"])
        self.assertEqual(record["sets"]["questions"]["place"], {"cold": None, "warm": None})

    def test_duckdb_was_given_parquet_and_has_no_load_rate(self):
        for named in (("duckdb", ""), ("duckdb", "data-cache")):
            load = self.records[named]["load"]
            self.assertEqual((load["per_s"], load["mib_per_s"], load["ack_per_s"], load["seconds"], load["given_instead"]["seconds"]), (None, None, None, None, 570.666))
            self.assertIn("Not the OTLP requests: DuckDB itself has no OTLP receiver. A community extension, otlp, adds one; it was not used or tried here.", load["input"])
        self.assertEqual(self.records[("duckdb", "")]["marks"]["load"], "No load rate: it was not sent the OTLP requests")
        # No record of the test has a load rate but those that were sent the requests and whose tables held them.
        self.assertEqual({named for named, record in self.records.items() if record["load"]["per_s"] is not None}, {("siglake", None), ("clickhouse", "batch-100000"), ("clickhouse", "local-disk"), ("mimir", None)})

    def test_mimir_was_asked_in_promql_and_its_row_says_what_was_said_with_a_difference(self):
        record = self.records[("mimir", None)]
        written = build_data.read_json(os.path.join(WEB, "..", "trials", "hard-metrics", "records", "hard-metrics-1b-mimir.json"))
        asked = record["sets"]["questions"]
        answers = asked["questions"]
        # One question cannot be said in PromQL: it was sent no request, has no time, and its cell says why with the nearest thing that can be said.
        self.assertEqual({qid for qid, answer in answers.items() if answer["status"] == "cannot be said"}, {"m08"})
        self.assertEqual((answers["m08"].get("requests"), answers["m08"].get("cold_ms"), answers["m08"].get("warm_ms")), (None, None, None))
        self.assertTrue(answers["m08"]["reason"].startswith("PromQL has no function that gives the bucket of a native histogram a rank falls in"))
        self.assertIn(" The nearest thing that can be said. ", answers["m08"]["reason"])
        # Seven were said with a difference, which each names; four of those are the truth's and three are not, for want of a start time.
        differently = ["m00", "m03", "m04", "m06", "m07", "m10", "m14"]
        self.assertEqual(sorted(qid for qid, answer in answers.items() if answer.get("note")), differently)
        self.assertEqual(asked["said"], {"language": "PromQL", "with_a_difference": differently})
        self.assertEqual({qid: answers[qid]["status"] for qid in differently},
                         {"m00": "right", "m03": "wrong", "m04": "right", "m06": "wrong", "m07": "wrong", "m10": "right", "m14": "right"})
        for qid in ("m03", "m06", "m07"):
            self.assertIn("Mimir keeps the sample and not the start time", answers[qid]["note"], qid)
            self.assertEqual((answers[qid]["requests"], answers[qid]["answers_equal"], answers[qid].get("cold_ms")), (18, 0, None), qid)
        self.assertEqual((asked["checked"]["right"], asked["checked"]["of"], asked["latency"]["asked"], asked["place"]), (14, 18, 14, {"cold": None, "warm": None}))
        # The row's mark names the one that cannot be said; the three that are not the truth's are named by the sentence on what was said with a difference.
        self.assertEqual(record["marks"]["right"], "m08: cannot be said in its own language")
        self.assertIn("the answers to m00, m04, m10 and m14 are the truth's and those to m03, m06 and m07 are not.", record["said"][3]["text"])
        # Both load rates: the page's is until every point was counted, with the wait named; the acknowledged one is beside it.
        load = record["load"]
        self.assertEqual((load["per_s"], load["ack_per_s"], load["seconds"], load["waited"]["seconds"]), (115859, 143159, 8674.3, written["load"]["committed_waited_for"]["seconds"]))
        self.assertAlmostEqual(load["mib_per_s"], 35.43, delta=0.005)
        self.assertEqual(record["marks"]["load"], "Until every point could be asked for: 1,637.3 of the 8,674.3 s were a wait")
        self.assertEqual(record["stored"]["objects"], {"kind": "blocks", "count": 7})
        self.assertEqual((record["stored"]["bytes"], round(record["stored"]["per_unit"], 2)), (18370980014, 18.28))
        # It was not run on its defaults, and the record says which settings and what was seen without them.
        self.assertEqual([entry["kind"] for entry in record["said"]], ["waited", "defaults", "cannot-be-said", "said"])
        self.assertEqual(record["marks"]["who"], "Its settings are not its defaults")
        self.assertEqual(record["said"][1]["text"], "Mimir's settings are not its defaults. Its record says: \u201c%s\u201d." % written["setup"]["defaults"].rstrip("."))
        experimental = {name: setting for name, setting in written["setup"]["experimental_settings"].items() if name != "is"}
        self.assertEqual(sorted(experimental), ["-distributor.otel-native-delta-ingestion", "-distributor.otel-promote-resource-attributes",
                                                "-query-frontend.enabled-promql-extended-range-selectors=anchored"])
        for setting in experimental.values():
            self.assertTrue(setting["without_it"].strip())
        # The image is the open-source project's public one, named by its digest, and the licence is named.
        self.assertIn("grafana/mimir@sha256:f040b3af6573f8f84403888ff121b45f0d981369622a5f93740d157367346fa6", json.dumps(written["setup"]))
        self.assertIn("AGPL-3.0", json.dumps(written["setup"]))

    def test_the_csvs_say_which_arrangement_a_row_is_of(self):
        _, rows = parsed(self.files["hard-metrics-1b-records.csv"])
        self.assertEqual([(row["engine"], row["standing"], row["table_in_object_storage"], row["load_points_per_s"]) for row in rows],
                         [("siglake", "ranked", "true", "6742565"), ("siglake", "earlier", "true", "6523647"), ("clickhouse", "ranked", "true", "782585"), ("clickhouse", "other arrangement", "true", ""),
                          ("clickhouse", "other arrangement", "false", "1048762"), ("duckdb", "ranked", "true", ""), ("duckdb", "other arrangement", "true", ""),
                          ("mimir", "ranked", "true", "115859")])
        self.assertEqual([(row["version"], row["date"]) for row in rows[:2]], [("1.0.1", "2026-12-20"), ("1.0.0", "2026-12-18")])
        self.assertEqual(rows[2]["first_load_points_per_s"], "761289")
        # Only a store asked in a language of its own has a question said with a difference, and its row says so.
        header, asked = parsed(self.files["hard-metrics-1b-questions-questions.csv"])
        self.assertEqual(header[-1], "said_with_a_difference")
        self.assertEqual({row["engine"] for row in asked if row["said_with_a_difference"]}, {"mimir"})
        # The other tests' files have no such column: they set no engine up in more than one way.
        self.assertNotIn("arrangement", parsed(self.files["hard-logs-1b-records.csv"])[0])


def taken(engine, date, machine):
    return {"engine": engine, "date": date, "machine": {"instance": machine}}


class OneMachineInAStanding(unittest.TestCase):
    """The records ranked together are of one machine type; a record on another is listed under its engine."""

    def rows(self, records):
        found = build_data.standing(records)
        return found["machine"], {row["engine"]: (row["record"], row["earlier"], row["elsewhere"]) for row in found["rows"]}

    def test_records_of_one_machine_are_all_ranked(self):
        machine, rows = self.rows([taken("siglake", "2026-12-18", "m8gd.4xlarge"), taken("clickhouse", "2026-12-17", "m8gd.4xlarge")])
        self.assertEqual((machine, rows), ("m8gd.4xlarge", {"siglake": (0, [], []), "clickhouse": (1, [], [])}))

    def test_a_newer_record_on_another_machine_is_also_run_until_the_others_are_there(self):
        records = [taken("siglake", "2027-01-15", "m9gd.4xlarge"), taken("siglake", "2026-12-18", "m8gd.4xlarge"),
                   taken("quickwit-oss", "2026-12-18", "m8gd.4xlarge"), taken("clickhouse", "2026-12-17", "m8gd.4xlarge")]
        machine, rows = self.rows(records)
        self.assertEqual(machine, "m8gd.4xlarge")
        self.assertEqual(rows["siglake"], (1, [], [0]))
        self.assertEqual((rows["quickwit-oss"], rows["clickhouse"]), ((2, [], []), (3, [], [])))

    def test_when_every_engine_has_moved_the_newer_machine_is_ranked_and_the_older_is_also_run(self):
        records = [taken("siglake", "2027-01-15", "m9gd.4xlarge"), taken("siglake", "2026-12-18", "m8gd.4xlarge"),
                   taken("clickhouse", "2027-01-16", "m9gd.4xlarge"), taken("clickhouse", "2026-12-17", "m8gd.4xlarge")]
        machine, rows = self.rows(records)
        self.assertEqual((machine, rows), ("m9gd.4xlarge", {"siglake": (0, [], [1]), "clickhouse": (2, [], [3])}))

    def test_an_engine_with_no_record_on_the_machine_is_listed_and_not_ranked(self):
        records = [taken("siglake", "2027-01-15", "m9gd.4xlarge"), taken("clickhouse", "2027-01-16", "m9gd.4xlarge"), taken("duckdb", "2026-12-18", "m8gd.4xlarge")]
        machine, rows = self.rows(records)
        self.assertEqual((machine, rows["duckdb"]), ("m9gd.4xlarge", (None, [], [2])))

    def test_older_records_are_earlier_ones_whatever_their_machine(self):
        records = [taken("siglake", "2027-02-01", "m9gd.4xlarge"), taken("siglake", "2027-01-15", "m9gd.4xlarge"),
                   taken("siglake", "2026-12-18", "m8gd.4xlarge"), taken("siglake", "2026-12-01", "m8gd.4xlarge")]
        self.assertEqual(self.rows(records), ("m9gd.4xlarge", {"siglake": (0, [1, 3], [2])}))

    def test_the_records_of_a_tests_own_are_ranked_by_the_same_rule(self):
        on_m8 = a_record(machine="one m8gd.4xlarge", collected="2026-12-19")
        on_m9 = a_record(engine="Siglake 1.0.1", collected="2027-01-15")
        other = a_record(engine="ClickHouse 26.10", machine="one m8gd.4xlarge", collected="2026-12-20")
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as empty:
            tree = a_metrics_tree(root, {"records/1b-siglake.json": on_m8, "records/1b-siglake.2027-01-15.json": on_m9, "records/1b-clickhouse.json": other})
            files = json.loads(build_data.built(PLAIN, {"lake-trials": LAKE_TRIALS, "agent-traces": empty, "hard-metrics": tree,
                                                        "questions": {"hard-metrics": os.path.join(tree, "questions.json")}})["hard-metrics.json"])
        size = files["sizes"][0]
        self.assertEqual([(record["engine"], record["version"], record["machine"]["instance"]) for record in size["records"]],
                         [("siglake", "1.0.1", "m9gd.4xlarge"), ("siglake", "1.0.0", "m8gd.4xlarge"), ("clickhouse", "26.10", "m8gd.4xlarge")])
        self.assertEqual(size["standing"], {"machine": "m8gd.4xlarge", "machines": ["m8gd.4xlarge", "m9gd.4xlarge"], "rows": [
            {"engine": "siglake", "record": 1, "earlier": [], "elsewhere": [0]}, {"engine": "clickhouse", "record": 2, "earlier": [], "elsewhere": []}]})


def a_traces_tree(root, change=None, rename=None, more=None):
    """A directory shaped as trials/agent-traces with the records the repository holds, one of them changed or named otherwise, or with others beside them."""
    os.makedirs(os.path.join(root, "records"))
    for name in sorted(os.listdir(os.path.join(TRACES, "records"))):
        if not name.endswith(".json"):
            continue
        record = build_data.read_json(os.path.join(TRACES, "records", name))
        if change:
            record = change(name, record)
        if record is None:
            continue
        with open(os.path.join(root, "records", (rename or {}).get(name, name)), "w", encoding="utf-8") as handle:
            json.dump(record, handle)
    for name, record in (more or {}).items():
        with open(os.path.join(root, "records", name), "w", encoding="utf-8") as handle:
            json.dump(record, handle)
    return root


def the_release(size="4-256"):
    """The name of the record the repository holds of Siglake's newest release for a size: whichever release that is."""
    held = {}
    for name in os.listdir(os.path.join(TRACES, "records")):
        if re.fullmatch(re.escape(size) + r"-siglake(\.[0-9][0-9.]*)?\.json", name):
            held[tuple(int(part) for part in build_data.read_json(os.path.join(TRACES, "records", name))["engine"].split()[-1].split("."))] = name
    return held[max(held)]


A_COMMIT = "0123456789abcdef0123456789abcdef01234567"


def a_build(size="4-256", commit=A_COMMIT):
    """A record of a build of Siglake that is no release, and the name it goes by: the record of the newest release for a size, saying of itself that it is the build at a commit.

    The repository holds no record of a build since the build that was to be 1.0.1 was taken again as that release.
    """
    record = build_data.read_json(os.path.join(TRACES, "records", the_release(size)))
    record["engine"] = "Siglake at %s (main; not a release)" % commit[:7]
    for key in ("release", "release_sha256"):
        record["setup"].pop(key, None)
    record["setup"]["build"] = "https://github.com/siglake/siglake at commit %s: main, built from source. Not a release." % commit
    return "%s-siglake-%s.json" % (size, commit[:7]), record


class TheAgentTraceRecords(unittest.TestCase):
    """The records of the agent-trace test: a release that stands, a build listed under it, and what each record says of itself."""

    @classmethod
    def setUpClass(cls):
        cls.test = test_named("agent-traces")
        cls.tracked = cls.built(TRACES)
        cls.sizes = cls.tracked["sizes"]
        cls.small, cls.large = cls.sizes

    @staticmethod
    def built(directory):
        with tempfile.TemporaryDirectory() as empty:
            return json.loads(build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "agent-traces": directory, "hard-metrics": empty})["agent-traces.json"])

    def read(self, change=None, rename=None, more=None):
        with tempfile.TemporaryDirectory() as root:
            return self.built(a_traces_tree(root, change, rename, more))["sizes"]

    def standing(self, size, engine):
        row = next(row for row in size["standing"]["rows"] if row["engine"] == engine)
        return size["records"][row["record"]], [size["records"][at] for at in row.get("arranged", [])]

    def earlier(self, size, engine):
        row = next(row for row in size["standing"]["rows"] if row["engine"] == engine)
        return [size["records"][at] for at in row["earlier"]]

    def test_the_release_stands_and_a_build_is_listed_under_it_with_no_place(self):
        for size in self.sizes:
            # The newest release's record stands and the one before it is listed as its earlier record. No record the repository holds is of a build.
            release, builds = self.standing(size, "siglake")
            self.assertEqual((release["version"], release["date"], release["origin"], release.get("build"), release.get("arrangement"), builds), ("1.0.1", "2026-12-20", {"kind": "own"}, None, None, []))
            row = next(row for row in size["standing"]["rows"] if row["engine"] == "siglake")
            self.assertEqual([(size["records"][at]["version"], size["records"][at]["date"], size["records"][at].get("arrangement")) for at in row["earlier"]], [("1.0.0", "2026-12-18", None)])
            self.assertEqual([record["engine"] for record in size["records"]].count("siglake"), 2)
            self.assertEqual(the_release(size["id"]), size["id"] + "-siglake.1.0.1.json")
        # A build beside them is listed under the release, with no place.
        for size in self.read(more=dict(a_build(size["id"]) for size in self.sizes)):
            release, (build,) = self.standing(size, "siglake")
            self.assertEqual((release["version"], release["origin"], release.get("build"), release.get("arrangement")), ("1.0.1", {"kind": "own"}, None, None))
            commit = A_COMMIT[:7]
            _, written = a_build(size["id"])
            self.assertEqual(build["arrangement"], {"id": commit, "label": written["engine"][len("Siglake "):], "stands": False, "build": True})
            self.assertEqual((build["build"], build["origin"], build["version"]), (written["setup"]["build"], {"kind": "own", "as": "build"}, written["engine"][len("Siglake "):]))
            self.assertIn("commit " + commit, build["build"])
            self.assertIn("A build, not a release: not ranked", build["marks"]["who"])
            self.assertEqual(build["sets"]["questions"]["place"], {"cold": None, "warm": None})
            self.assertEqual(build["said"][0]["kind"], "build")
            self.assertIn(written["setup"]["build"], build["said"][0]["text"])
            self.assertEqual([record["engine"] for record in size["records"]].count("siglake"), 3)

    def test_what_the_release_answered_is_counted_from_its_record(self):
        small, _ = self.standing(self.small, "siglake")
        large, _ = self.standing(self.large, "siglake")
        self.assertEqual([record["sets"]["questions"]["checked"]["right"] for record in (small, large)], [20, 17])
        self.assertEqual([record["sets"]["questions"]["latency"]["asked"] for record in (small, large)], [20, 17])
        self.assertNotIn("right", small["marks"])
        self.assertEqual(large["marks"]["right"], "A13 to A15: no answer inside 60 s")
        self.assertEqual([record["sets"]["questions"]["rounds"] for record in (small, large)], [5, 3])
        # The three with no answer were asked once more, the asker waiting longer than the reader's own limit: beside the outcome, not in its place.
        asked = large["sets"]["questions"]["questions"]
        self.assertEqual([entry["kind"] for entry in large["said"]], ["warm-kept", "answered", "asked-again"])
        for qid, seconds in (("A13", 102.8), ("A14", 102.5), ("A15", 101.3)):
            self.assertEqual((asked[qid]["status"], asked[qid].get("cold_ms"), asked[qid]["requests"], asked[qid]["without_answer"]), ("no answer", None, 3, 3), qid)
            self.assertEqual((asked[qid]["asked_again"]["right"], asked[qid]["asked_again"]["seconds"], asked[qid]["asked_again"]["waited_seconds"]), (True, seconds, 330), qid)
        # The release before it, listed under it, is counted from its own record.
        (small_before,), (large_before,) = self.earlier(self.small, "siglake"), self.earlier(self.large, "siglake")
        self.assertEqual([record["sets"]["questions"]["checked"]["right"] for record in (small_before, large_before)], [4, 7])
        self.assertEqual([record["sets"]["questions"]["latency"]["asked"] for record in (small_before, large_before)], [4, 7])
        self.assertEqual(small_before["marks"]["right"], "A05 to A20: no answer inside 60 s")
        self.assertEqual(large_before["marks"]["right"], "A06 to A15, A17, A18 and A20: no answer inside 60 s")
        self.assertEqual(small_before["sets"]["questions"]["rounds"], 5)

    def test_a_record_of_one_asking_says_so_and_is_not_ranked_beside_rounds(self):
        # The large tier's record of 1.0.0 is of one asking; it is listed under 1.0.1's, which is of the rounds.
        (large,) = self.earlier(self.large, "siglake")
        self.assertEqual(large["version"], "1.0.0")
        asked = large["sets"]["questions"]
        self.assertEqual((asked["asked"], asked["latency"]["warm_ms"], asked["place"]), ({"once": True}, None, {"cold": None, "warm": None}))
        self.assertIn("One asking: each question once, cold. Not the test's rounds; the other records here are of 3 rounds, cold and warm", large["marks"]["who"])
        kinds = [entry["kind"] for entry in large["said"]]
        self.assertEqual(kinds, ["one-asking", "answered", "asked-again"])
        # Asked once more, with the asker waiting longer than the reader's own limit: beside the outcome, not in its place.
        self.assertEqual(asked["questions"]["A06"]["status"], "no answer")
        self.assertEqual((asked["questions"]["A06"]["asked_again"]["right"], asked["questions"]["A06"]["asked_again"]["waited_seconds"]), (True, 330))
        self.assertIsNone(asked["questions"]["A06"].get("cold_ms"))
        for size in self.sizes:
            release, _ = self.standing(size, "siglake")
            self.assertNotIn("asked", release["sets"]["questions"])
            self.assertNotIn("who", release["marks"])
        (small,) = self.earlier(self.small, "siglake")
        self.assertNotIn("asked", small["sets"]["questions"])
        # A whole record of one asking has no place either.
        size = {"standing": {"rows": [{"record": 0}, {"record": 1}]}, "records": [
            {"sets": {"q": {"latency": {"asked": 2, "of": 2, "cold_ms": 5.0, "warm_ms": None}, "asked": {"once": True}}}},
            {"sets": {"q": {"latency": {"asked": 2, "of": 2, "cold_ms": 9.0, "warm_ms": 8.0}}}}]}
        build_data.places(size, ["q"])
        self.assertEqual([record["sets"]["q"]["place"] for record in size["records"]], [{"cold": None, "warm": None}, {"cold": 1, "warm": 1}])

    def test_a_question_not_answered_in_every_request_has_no_time_and_says_how_many_were(self):
        clickhouse, _ = self.standing(self.large, "clickhouse")
        answers = clickhouse["sets"]["questions"]["questions"]
        self.assertEqual({qid for qid, answer in answers.items() if answer["status"] != "right"}, {"A10", "A11", "A13", "A20"})
        for qid in ("A10", "A11", "A13", "A20"):
            self.assertIsNone(answers[qid].get("cold_ms"), qid)
            self.assertIsNone(answers[qid].get("warm_ms"), qid)
        self.assertEqual((answers["A13"]["requests"], answers["A13"]["answered"], answers["A13"]["without_answer"]), (13, 12, 1))
        self.assertEqual(answers["A13"]["reason"], "1 of its 13 requests had no answer inside 60 s; 12 were answered, with the truth's answer")
        # Its own error ended the last question: the words are the engine's, cut where its first clause ends.
        self.assertEqual((answers["A20"]["requests"], answers["A20"]["answered"], answers["A20"]["ended_with_error"], answers["A20"]["without_answer"]), (11, 0, 8, 3))
        self.assertEqual(answers["A20"]["error_began"], "500 Code: 241. DB::Exception: (total) memory limit exceeded")
        self.assertEqual(clickhouse["marks"]["right"], "A10, A11 and A13: no answer inside 60 s. A20: ended by the engine's own error: “500 Code: 241. DB::Exception: (total) memory limit exceeded”")
        self.assertEqual(clickhouse["sets"]["questions"]["checked"]["right"], 16)

    def test_a_store_behind_a_collector_says_whose_settings_and_how_it_was_asked(self):
        for size in self.sizes:
            clickhouse, _ = self.standing(size, "clickhouse")
            written = build_data.read_json(os.path.join(TRACES, "records", size["id"] + "-clickhouse.json"))
            self.assertEqual(clickhouse["marks"]["who"], "Behind the OpenTelemetry Collector 0.167.0. The exporter's settings are not its defaults. Its merges were stopped while it was asked")
            self.assertEqual(clickhouse["marks"]["load"], "Through the collector, which refused spans: %s requests were sent again" % format(written["load"]["retries"], ","))
            self.assertEqual(clickhouse["said"][0]["kind"], "collector")
            self.assertAlmostEqual(clickhouse["load"]["mib_per_s"], written["load"]["committed_mib_per_second"], delta=0.06)

    def test_a_store_given_parquet_has_no_load_rate_and_is_said_to_compute_the_truth(self):
        for size in self.sizes:
            duckdb, _ = self.standing(size, "duckdb")
            self.assertEqual((duckdb["load"]["per_s"], duckdb["load"]["mib_per_s"], duckdb["load"]["seconds"]), (None, None, None))
            self.assertEqual(duckdb["marks"]["who"], "Given the spans as Parquet, as stored (zstd inside), not the OTLP requests. It also computes the truth")
            self.assertEqual(duckdb["marks"]["load"], "No load rate: it was not sent the OTLP requests")
            self.assertEqual([entry["kind"] for entry in duckdb["said"]][:2], ["not-sent", "the-truth"])
            self.assertEqual(duckdb["said"][1]["text"], self.test["sets"][0]["reference"]["as_a_store"])

    def test_a_store_asked_in_another_language_says_what_could_not_be_said_and_what_was_not_the_truths(self):
        for size, requests, other_tied in ((self.small, 30, 30), (self.large, 18, None)):
            tempo, _ = self.standing(size, "tempo")
            written = build_data.read_json(os.path.join(TRACES, "records", size["id"] + "-tempo.json"))
            answers = tempo["sets"]["questions"]["questions"]
            self.assertEqual({qid for qid, answer in answers.items() if answer["status"] == "cannot be said"}, {"A04", "A16", "A18"})
            # Three that count the runs which hold a text: TraceQL appears to have a form for them, so nothing is said of the language.
            self.assertEqual({qid for qid, answer in answers.items() if answer["status"] == "not asked"}, {"A13", "A14", "A15"})
            for qid in ("A13", "A14", "A15"):
                self.assertTrue(answers[qid]["reason"].startswith("We did not find the form when the test was run, and TraceQL appears to have one."), qid)
            for qid in ("A04", "A13", "A14", "A15", "A16", "A18"):
                self.assertEqual((answers[qid].get("requests"), answers[qid].get("cold_ms"), answers[qid].get("warm_ms")), (None, None, None), qid)
                if qid not in ("A13", "A14", "A15"):
                    self.assertTrue(answers[qid]["reason"].startswith("Cannot be said in TraceQL: "), qid)
                    self.assertIn(" The nearest thing that can be said. ", answers[qid]["reason"], qid)
            # An answer that is not the truth's is no error of the engine's and no request without an answer.
            self.assertEqual({qid for qid, answer in answers.items() if answer["status"] == "wrong"}, {"A10"})
            self.assertEqual((answers["A10"]["requests"], answers["A10"]["answered"], answers["A10"].get("ended_with_error"), answers["A10"].get("without_answer")),
                             (requests, requests, None, None))
            self.assertTrue(answers["A10"]["reason"].startswith("%d of its %d requests had an answer that was not the truth's: row 1 of 6 differs in p95_ns: " % (requests, requests)))
            self.assertEqual(tempo["marks"]["right"], "A10: not the truth's answer. A04, A16 and A18: cannot be said in its own language. A13 to A15: not asked")
            self.assertEqual((tempo["sets"]["questions"]["checked"]["right"], tempo["sets"]["questions"]["latency"]["asked"], tempo["sets"]["questions"]["place"]),
                             (13, 13, {"cold": None, "warm": None}))
            # A17 is right by the rule of first rows: on the small tier with other rows of the tie than the truth keeps, on the large with the truth's own.
            asked = next(query for query in written["queries"] if query["id"] == "A17")
            self.assertEqual((answers["A17"]["status"], asked.get("requests_right_with_other_tied_rows")), ("right", other_tied))
            # Both load rates: the page's is until every span could be asked for, the acknowledged one is beside it.
            self.assertAlmostEqual(tempo["load"]["mib_per_s"], written["load"]["committed_mib_per_second"], delta=0.06)
            self.assertGreater(tempo["load"]["ack_mib_per_s"], tempo["load"]["mib_per_s"])
            self.assertEqual(tempo["load"]["waited"]["seconds"], written["load"]["committed_waited_for"]["seconds"])
            self.assertEqual([entry["kind"] for entry in tempo["said"]], ["waited", "defaults", "answered", "cannot-be-said", "not-asked"])
            # It was not run on its defaults: the row says so, and what was changed and what was seen of the defaults is the record's to say.
            self.assertEqual(tempo["marks"]["who"], "Its settings are not its defaults")
            self.assertEqual(tempo["said"][1]["text"], "Tempo's settings are not its defaults. Its record says: \u201c%s\u201d." % written["setup"]["defaults"].rstrip("."))
            self.assertIn("60.8 GiB", written["setup"]["defaults"])
            self.assertEqual(tempo["stored"]["objects"], {"kind": "blocks", "count": written["load"]["table"]["blocks"]})
        small, _ = self.standing(self.small, "tempo")
        self.assertEqual(small["marks"]["load"], "Until every span could be asked for: 264.3 of the 602.9 s were a wait")

    def test_no_place_where_a_store_did_not_answer_every_question(self):
        self.assertEqual([(row["engine"], self.small["records"][row["record"]]["sets"]["questions"]["place"]["cold"]) for row in self.small["standing"]["rows"]],
                         [("siglake", 1), ("clickhouse", 2), ("duckdb", 3), ("tempo", None)])
        self.assertEqual([self.large["records"][row["record"]]["sets"]["questions"]["place"] for row in self.large["standing"]["rows"]], [{"cold": None, "warm": None}] * 4)
        # Nor has the record of the release before, which answered four of the twenty on the small tier.
        self.assertEqual([record["sets"]["questions"]["place"] for size in self.sizes for record in self.earlier(size, "siglake")], [{"cold": None, "warm": None}] * 2)

    def test_a_record_that_keeps_what_it_read_has_no_warm_place_beside_one_that_reads_again(self):
        # Counted from the records' own reads: a warm request under a tenth of the cold one's bytes, on most questions.
        kept = {(record["engine"], record["version"] if record["engine"] == "siglake" else None): record["sets"]["questions"].get("warm_kept") for record in self.small["records"]}
        self.assertEqual(kept, {("siglake", "1.0.1"): {"questions": 14, "of": 20}, ("siglake", "1.0.0"): {"questions": 4, "of": 4}, ("clickhouse", None): None, ("duckdb", None): None, ("tempo", None): None})
        release, _ = self.standing(self.small, "siglake")
        self.assertIn("warm-kept", [entry["kind"] for entry in release["said"]])
        self.assertEqual(release["sets"]["questions"]["place"], {"cold": 1, "warm": None})
        size = {"standing": {"rows": [{"record": 0}, {"record": 1}, {"record": 2}]}, "records": [
            {"sets": {"q": {"latency": {"asked": 2, "of": 2, "cold_ms": 5.0, "warm_ms": 1.0}, "warm_kept": {"questions": 2, "of": 2}}}},
            {"sets": {"q": {"latency": {"asked": 2, "of": 2, "cold_ms": 9.0, "warm_ms": 8.0}}}},
            {"sets": {"q": {"latency": {"asked": 2, "of": 2, "cold_ms": 7.0, "warm_ms": 9.0}}}}]}
        build_data.places(size, ["q"])
        self.assertEqual([record["sets"]["q"]["place"] for record in size["records"]], [{"cold": 1, "warm": None}, {"cold": 3, "warm": 1}, {"cold": 2, "warm": 2}])
        # Among records that all keep what they read, the warm mean is one measure.
        for record in size["records"]:
            record["sets"]["q"]["warm_kept"] = {"questions": 2, "of": 2}
        build_data.places(size, ["q"])
        self.assertEqual([record["sets"]["q"]["place"]["warm"] for record in size["records"]], [1, 2, 3])

    def test_a_build_is_known_by_the_commit_in_its_name_and_in_its_own_words(self):
        name, record = a_build()
        other = "fedcba9876543210fedcba9876543210fedcba98"
        # Under the name of a commit its own words do not name, it is refused.
        with self.assertRaisesRegex(build_data.Refused, "build"):
            self.read(more={"4-256-siglake-%s.json" % other[:7]: record})
        # A record of another head, saying so itself, is listed in its place: nothing but the record changes.
        retaken = dict([a_build(commit=other)])
        self.assertEqual(list(retaken), ["4-256-siglake-%s.json" % other[:7]])
        small = self.read(more=retaken)[0]
        _, (build,) = self.standing(small, "siglake")
        self.assertEqual(build["arrangement"]["id"], other[:7])
        self.assertIn(other[:7], build["marks"]["who"])
        self.assertIn("commit " + other, build["build"])
        # A build under the release's plain name is refused, and so is a release under a commit's.
        for plain in ("4-256-siglake.json", the_release()):
            def unreleased(file_name, record):
                if file_name == plain:
                    record["setup"]["build"] = record["setup"].pop("release")
                return record
            with self.assertRaisesRegex(build_data.Refused, "release"):
                self.read(change=unreleased)
        released = json.loads(json.dumps(record))
        released["setup"]["release"] = "v1.0.1"
        with self.assertRaisesRegex(build_data.Refused, "build|release"):
            self.read(more={name: released})

    def test_a_record_of_a_table_before_its_merge_is_not_the_tiers(self):
        self.assertEqual([len(size["records"]) for size in self.sizes], [5, 5])
        self.assertIn("trials/agent-traces/records/4-256-siglake.json", self.tracked["sources_sha256"])
        self.assertNotIn("trials/agent-traces/records/4-256-siglake.before-merge.json", self.tracked["sources_sha256"])
        earlier = build_data.read_json(os.path.join(TRACES, "records", "4-256-siglake.before-merge.json"))
        self.assertIn("table_state", earlier)
        # Under the tier's own name it is refused: its figures are of a table the test does not ask.
        with self.assertRaisesRegex(build_data.Refused, "before the merge"):
            self.read(change=lambda name, record: earlier if name == "4-256-siglake.json" else record)

    def test_the_corpus_a_record_names_is_the_one_the_test_says(self):
        self.assertIn({"label": "Revision read", "value": "ff9795fd83e47a856aacbbe8c3775ba5ec3100c8"}, self.tracked["corpus"]["facts"])
        self.assertEqual(self.test["corpus"]["dataset"], {"name": "nvidia/Open-SWE-Traces", "license": "cc-by-4.0"})
        links = [entry.get("href") or entry.get("url") for entry in self.test["corpus"]["recipe"]]
        self.assertIn("https://creativecommons.org/licenses/by/4.0/", links)
        def another_licence(name, record):
            record["corpus"]["dataset"]["license"] = "mit"
            return record
        with self.assertRaisesRegex(build_data.Refused, "under 'mit', and the page says 'nvidia/Open-SWE-Traces' under 'cc-by-4.0'"):
            self.read(change=another_licence)
        # And the records of a size are of one corpus.
        def another_revision(name, record):
            if name == "4-256-clickhouse.json":
                record["corpus"]["dataset"]["revision"] = "0" * 40
            return record
        with self.assertRaisesRegex(build_data.Refused, "do not describe one corpus"):
            self.read(change=another_revision)

    def test_a_family_says_what_its_questions_read(self):
        tracked = self.tracked
        notes = {family["id"]: family.get("note") for family in tracked["sets"][0]["families"]}
        self.assertEqual([family for family, note in notes.items() if note], ["a-search-in-prompts-and-outputs"])
        self.assertIn("A13 to A16", notes["a-search-in-prompts-and-outputs"])
        self.assertEqual([question["id"] for question in tracked["sets"][0]["questions"] if question["family"] == "a-search-in-prompts-and-outputs"], ["A13", "A14", "A15", "A16"])
        self.assertEqual([size["short"] for size in tracked["sizes"]], ["4/256", "32/256"])

    def test_a_records_region_is_read_from_the_settings_file_beside_it(self):
        for size in self.sizes:
            for record in size["records"]:
                self.assertEqual(record["machine"], {"instance": "m9gd.4xlarge", "region": "us-west-2"})
                self.assertIsNone(record["cost"]["stored"].get("why_not"))
        self.assertIn("trials/agent-traces/records/4-256-siglake.environment.txt", self.tracked["sources_sha256"])
        self.assertNotIn("trials/agent-traces/records/4-256-siglake.before-merge.environment.txt", self.tracked["sources_sha256"])
        release, _ = self.standing(self.small, "siglake")
        self.assertGreater(release["cost"]["load"]["usd_per_billion"], 0)
        # Without that file a record names no region, and no cost is made of it.
        for size in self.read():
            for record in size["records"]:
                self.assertIsNone(record["machine"]["region"])
                self.assertEqual(record["cost"]["stored"]["why_not"], "the record does not name the region it ran in")


class TheTrackedFiles(unittest.TestCase):
    """The files in web/site/data are what the sources in this repository give."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as empty:
            cls.files = build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "agent-traces": TRACES, "hard-metrics": os.path.join(WEB, "..", "trials", "hard-metrics")})

    def test_the_tracked_files_are_the_sources_made_again(self):
        self.assertEqual(sorted(self.files), sorted(os.listdir(TRACKED)))
        for name, text in self.files.items():
            # As bytes: a CSV's lines end in CR LF.
            with open(os.path.join(TRACKED, name), "rb") as handle:
                self.assertTrue(handle.read() == text.encode("utf-8"), name + " is not what the sources give now: run web/scripts/build_data.py")

    def test_the_questions_of_a_test_keep_the_truths_form_under_its_own_name(self):
        traces = json.loads(self.files["agent-traces.json"])
        # DuckDB is asked twice there: as the truth, over the converter's rendering, and as a store, of the table it wrote.
        self.assertEqual([form["id"] for form in traces["sets"][0]["forms"]], ["siglake", "truth", "clickhouse", "duckdb", "tempo"])
        self.assertEqual(traces["sets"][0]["forms"][1]["label"], "Truth (DuckDB)")
        self.assertEqual(traces["sets"][0]["forms"][4]["label"], "Tempo")
        self.assertTrue(all(set(question["forms"]) == {"siglake", "truth", "clickhouse", "duckdb", "tempo"} for question in traces["sets"][0]["questions"]))
        # Tempo is asked in no SQL: its form of a question is its calls and how it is said, or why the question cannot be said to it and the nearest thing that can.
        tempo = {question["id"]: question["forms"]["tempo"] for question in traces["sets"][0]["questions"]}
        unsaid = sorted(qid for qid, form in tempo.items() if "cannot_be_said" in form)
        self.assertEqual(unsaid, ["A04", "A16", "A18"])
        unasked = sorted(qid for qid, form in tempo.items() if "not_asked" in form)
        self.assertEqual(unasked, ["A13", "A14", "A15"])
        self.assertTrue(all(tempo[qid]["cannot_be_said"].startswith("Cannot be said in TraceQL: ") and tempo[qid]["note"].startswith("The nearest thing that can be said. ") and "text" not in tempo[qid] for qid in unsaid))
        self.assertTrue(all(form["text"].startswith("GET /api/") and form["note"] for qid, form in tempo.items() if qid not in unsaid + unasked))
        with open(os.path.join(WEB, "site", "assets", "app.js"), encoding="utf-8") as handle:
            self.assertIn("written.cannot_be_said ||", handle.read())
        self.assertTrue(all(question["forms"]["truth"] != question["forms"]["duckdb"] for question in traces["sets"][0]["questions"]))
        self.assertEqual(sum(family["count"] for family in traces["sets"][0]["families"]), 20)

    def test_what_the_methods_say_of_siglakes_load_and_requests_is_what_the_files_hold(self):
        hippodrome, hard = (json.loads(self.files[name + ".json"]) for name in ("hippodrome", "hard-logs"))
        own = {size["id"]: next(record for record in size["records"] if record["engine"] == "siglake")["load"] for size in hard["sizes"]}
        method = " ".join(hard["method"])
        self.assertIn("%s and %s seconds in." % tuple(format(own[size]["seconds"], ",.1f") for size in ("1b", "10b")), method)
        with open(os.path.join(TRIAL_RECORDS, "siglake-notes.json"), encoding="utf-8") as handle:
            sent = json.load(handle)["otlp_bytes"]
        self.assertIn(" table was at rest at %s and %s seconds, which is %s and %s rows a second (%s and %s MiB/s)." % (
            *(format(own[size]["settled"]["seconds"], ",.1f") for size in ("1b", "10b")), *(format(own[size]["settled"]["per_s"], ",") for size in ("1b", "10b")),
            *(format(own[size]["settled"]["per_s"] * sent["hard-" + size] / rows / (1 << 20), ",.0f") for size, rows in (("1b", 10**9), ("10b", 10**10)))), method)
        # Every record of the hard test tells when its table was at rest, none before its load time ended; on Hippodrome that is the load time itself.
        for size in hard["sizes"]:
            for record in size["records"]:
                self.assertGreaterEqual(record["load"]["settled"]["seconds"], record["load"]["seconds"], record["name"])
        self.assertFalse([record["name"] for size in hippodrome["sizes"] for record in size["records"] if record["load"].get("settled")])
        # The longest request of each test, in the samples.
        longest = {}
        for stem in ("hippodrome-1b", "hard-1b", "shaped-1b", "hard-10b", "shaped-10b"):
            with gzip.open(os.path.join(os.path.dirname(WEB), "trials", "records", stem + "-siglake.samples.jsonl.gz"), "rt", encoding="utf-8") as lines:
                longest[stem] = max(line.get("ms", 0) for line in map(json.loads, lines)) / 1000
        self.assertIn("the longest took %.2f seconds" % longest["hippodrome-1b"], " ".join(hippodrome["method"]))
        self.assertIn("the longest of them took %.1f seconds" % max(longest.values()), method)

    def test_whether_repeats_read_a_local_disk_is_told_of_published_engines_too_and_left_out_where_unknown(self):
        records = json.loads(self.files["hippodrome.json"])["sizes"][0]["records"]
        told = {record["engine"]: record["sets"]["queries"]["warm_from_local_disk"] for record in records}
        self.assertEqual(told, {"siglake": False, "quickwit-oss": False, "datadog-byoc": False, "clickhouse": False, "opensearch": True, "duckdb": False})
        opensearch = next(record for record in records if record["engine"] == "opensearch")
        self.assertEqual(opensearch["sets"]["queries"]["reads"]["warm_gets"], 0)
        self.assertIn("only its cold try is comparable with the other columns.", opensearch["notes"][-1])
        self.assertEqual(opensearch["origin"]["files"][-1]["label"], "The run set's README")
        for name, column in (("hippodrome-1b-queries-standings.csv", {"true", "false"}), ("agent-traces-4-256-questions-standings.csv", {""}), ("hard-metrics-1b-questions-standings.csv", {""})):
            rows = list(csv.DictReader(io.StringIO(self.files[name])))
            self.assertEqual({row["warm_from_local_disk"] for row in rows}, column, name)

    def test_the_lines_of_siglakes_second_load_are_no_record(self):
        self.assertEqual(sorted(name for name in os.listdir(TRIAL_RECORDS) if ".second-load." in name), ["hard-10b-siglake.second-load.samples.jsonl.gz", "shaped-10b-siglake.second-load.samples.jsonl.gz"])
        with tempfile.TemporaryDirectory() as root:
            without = hard_logs(a_records_tree(root))
        self.assertEqual(without, hard_logs(TRIAL_RECORDS))
        self.assertEqual([[record["engine"] for record in size["records"]].count("siglake") for size in without["sizes"]], [1, 1])

    def test_the_rule_says_how_siglake_was_asked_at_each_size(self):
        asked, turned = {}, {}
        for stem in ("hard-1b", "shaped-1b", "hard-10b", "shaped-10b"):
            rounds, order = {}, {}
            with gzip.open(os.path.join(os.path.dirname(WEB), "trials", "records", stem + "-siglake.samples.jsonl.gz"), "rt", encoding="utf-8") as lines:
                for line in map(json.loads, lines):
                    if "ms" in line:
                        rounds.setdefault((line["round"], line["reader"], line["id"]), []).append(line["phase"])
                        order.setdefault((line["round"], line["reader"]), {})[line["id"]] = None
            # Each round takes the list from where it begins, round to its start again.
            listed = sorted(order[0, "keep-no-data"])
            for questions in map(list, order.values()):
                begins = listed.index(questions[0])
                self.assertEqual(questions, listed[begins:] + listed[:begins], stem)
            turned[stem] = [next(iter(order[number, "keep-no-data"])) for number in sorted({number for number, _ in order})]
            kept_nothing = {tuple(phases) for (_, reader, _), phases in rounds.items() if reader == "keep-no-data"}
            self.assertEqual(len(kept_nothing), 1, stem)
            asked[stem] = (len({number for number, _, _ in rounds}), kept_nothing.pop())
        self.assertEqual(asked, dict.fromkeys(asked, (3, ("cold",) + ("warm",) * 5)))
        # Five questions further on a round: at a billion rows in one list of the 41 and the sixteen after them, at ten billion in each set's own.
        self.assertEqual(turned, {"hard-1b": ["H01"] * 3, "shaped-1b": ["G01", "G06", "G11"], "hard-10b": ["H01", "H06", "H11"], "shaped-10b": ["G01", "G06", "G11"]})
        sets = json.loads(self.files["hard-logs.json"])["sets"]
        self.assertIn("Siglake had the same three rounds of one cold request and five warm ones at both sizes, each round beginning five questions further on in the list than the one before it; at a billion rows the list was of both sets together, the 41 first, so the sixteen were asked in one order in every round.", sets[0]["rule"])
        self.assertIn("Siglake was asked as it was asked the sixteen: three rounds of one cold request and five warm ones", sets[1]["rule"])

    def test_the_definitions_of_the_published_figures_are_not_called_the_publishers(self):
        with open(os.path.join(WEB, "site", "assets", "app.js"), encoding="utf-8") as handle:
            page = handle.read()
        self.assertNotIn("The publisher's definitions", page)
        self.assertIn("How this site worked them out, in this site's words:", page)
        # What they say of the load is what each record says of its own.
        said = json.loads(self.files["hippodrome.json"])
        waits = said["published"]["definitions"]["load_wall"]
        for words in ("Datadog BYOC and ClickHouse, the last merge had ended", "DuckDB, which has no merges, its one sorted Parquet file was on S3"):
            self.assertIn(words, waits)

    def test_every_engine_of_the_lake_trials_page_is_here_and_no_other(self):
        hard = json.loads(self.files["hard-logs.json"])
        self.assertEqual([[record["engine"] for record in size["records"]] for size in hard["sizes"]],
                         [["siglake", "quickwit-oss", "clickhouse", "opensearch", "duckdb", "loki"]] * 2)
        hippodrome = json.loads(self.files["hippodrome.json"])
        self.assertEqual([(record["engine"], record["origin"]["kind"]) for record in hippodrome["sizes"][0]["records"]],
                         [("siglake", "own"), ("quickwit-oss", "trial"), ("datadog-byoc", "published"), ("clickhouse", "published"), ("opensearch", "published"), ("duckdb", "published")])

    def test_a_question_that_ended_the_engine_is_told_apart_from_a_late_one(self):
        said = "each round's cold request took the engine past its memory limit"
        asked = build_data.trial_answers([
            {"id": "H06", "asked": True, "requests": 18, "answers_equal": 0, "failed": "ended_engine", "ended_engine": 3, "reason": said},
            {"id": "H13", "asked": True, "requests": 8, "answers_equal": 0, "failed": "timeout", "ended_engine": 1, "reason": "late twice; once it ended the engine"},
            {"id": "H14", "asked": True, "requests": 3, "answers_equal": 0, "failed": "timeout"}])
        self.assertEqual(asked["H06"], {"status": "ended the engine", "requests": 18, "answers_equal": 0, "ended_engine": 3, "reason": said})
        self.assertEqual(asked["H13"], {"status": "no answer", "requests": 8, "answers_equal": 0, "ended_engine": 1, "reason": "late twice; once it ended the engine"})
        self.assertEqual(asked["H14"], {"status": "no answer", "requests": 3, "answers_equal": 0, "reason": "a request was not answered within its deadline"})

    def test_a_mean_over_fewer_questions_says_so(self):
        hard = json.loads(self.files["hard-logs.json"])
        opensearch = next(record for record in hard["sizes"][0]["records"] if record["engine"] == "opensearch")
        self.assertEqual((opensearch["sets"]["operations"]["latency"]["asked"], opensearch["sets"]["operations"]["latency"]["of"]), (15, 16))
        self.assertEqual(opensearch["sets"]["operations"]["questions"]["H16"]["status"], "not asked")
        self.assertTrue(opensearch["sets"]["operations"]["warm_from_local_disk"])
        duckdb = next(record for record in hard["sizes"][0]["records"] if record["engine"] == "duckdb")
        self.assertEqual(duckdb["sets"]["shaped"]["questions"]["G25"]["status"], "no answer")
        self.assertNotIn("cold_ms", duckdb["sets"]["shaped"]["questions"]["G25"])

    def test_right_answers_are_counted_in_questions_for_every_engine(self):
        hard = json.loads(self.files["hard-logs.json"])
        counted = {record["engine"]: record["sets"]["operations"]["checked"] for record in hard["sizes"][0]["records"]}
        self.assertEqual({engine: (checked["right"], checked["of"]) for engine, checked in counted.items()},
                         {"siglake": (16, 16), "quickwit-oss": (16, 16), "clickhouse": (16, 16), "opensearch": (15, 16), "duckdb": (16, 16), "loki": (4, 16)})
        self.assertEqual((counted["quickwit-oss"]["requests"], counted["quickwit-oss"]["equal"]), (288, 288))
        shaped = {record["engine"]: record["sets"]["shaped"]["checked"] for record in hard["sizes"][0]["records"]}
        self.assertEqual((shaped["duckdb"]["right"], shaped["duckdb"]["of"]), (39, 41))
        hippodrome = json.loads(self.files["hippodrome.json"])
        # Of the published field no answer is held here. Quickwit's row beside it is a run of ours, with one answer of each query a round compared.
        ran, *published = hippodrome["sizes"][0]["records"][1:]
        self.assertEqual((ran["engine"], ran["sets"]["queries"]["checked"]), ("quickwit-oss", {"right": 50, "of": 57, "requests": 171, "equal": 155}))
        self.assertEqual([record["sets"]["queries"]["checked"] for record in published], [None] * 4)

    def test_the_sums_of_what_was_read_say_how_many_questions_they_are_over(self):
        partial = {}
        for name in ("hippodrome.json", "hard-logs.json", "hard-metrics.json"):
            for size in json.loads(self.files[name])["sizes"]:
                earlier = {at for row in size["standing"]["rows"] for at in row["earlier"]}
                for at, record in enumerate(size["records"]):
                    for set_id, asked in record["sets"].items():
                        if not asked["reads"]:
                            continue
                        # A record of another arrangement of its engine than the one that stands is named with it, and a record of an earlier release with its version.
                        apart = record.get("arrangement") or {"stands": True}
                        where = (name, size["id"], "%s, %s" % (record["engine"], record["version"]) if at in earlier else
                                 record["engine"] if apart["stands"] else "%s, %s" % (record["engine"], apart["id"] or "plain"), set_id)
                        over = asked["reads"]["questions"]
                        # The count is the one the mean is over, and never more than the set holds.
                        self.assertEqual(over, asked["latency"]["asked"], where)
                        self.assertLessEqual(over, asked["latency"]["of"], where)
                        if record["origin"]["kind"] == "trial" or name == "hard-metrics.json":
                            # A run of this repository: the questions answered right, and the sums are theirs and no other's.
                            right = [answer for answer in asked["questions"].values() if answer["status"] == "right"]
                            self.assertEqual(over, len(right), where)
                            for key in ("cold_gets", "cold_bytes", "warm_gets", "warm_bytes"):
                                if all(key in answer for answer in right):
                                    self.assertEqual(asked["reads"][key], sum(answer[key] for answer in right), where + (key,))
                        if over < asked["latency"]["of"]:
                            partial[where[1:]] = (over, asked["latency"]["of"])
        # The records whose sums are over fewer questions than their set holds.
        self.assertEqual(partial, {("1b", "quickwit-oss", "queries"): (50, 57), ("1b", "opensearch", "operations"): (15, 16), ("1b", "opensearch", "shaped"): (34, 41), ("1b", "duckdb", "shaped"): (39, 41),
                                   ("1b", "loki", "operations"): (4, 16), ("1b", "loki", "shaped"): (14, 41),
                                   ("10b", "quickwit-oss", "operations"): (15, 16), ("10b", "duckdb", "operations"): (4, 16), ("10b", "duckdb", "shaped"): (8, 41), ("10b", "loki", "shaped"): (6, 41), ("10b", "opensearch", "operations"): (13, 16), ("10b", "opensearch", "shaped"): (27, 41), ("1b", "siglake", "questions"): (17, 18), ("10b", "siglake", "questions"): (17, 18),
                                   ("1b", "siglake, 1.0.0", "questions"): (17, 18), ("10b", "siglake, 1.0.0", "questions"): (16, 18),
                                   ("1b", "clickhouse", "questions"): (16, 18), ("1b", "clickhouse, batch-10000", "questions"): (14, 18), ("1b", "clickhouse, local-disk", "questions"): (16, 18)})
        # The page takes the count from the data: its heading is not the set's label alone.
        with open(os.path.join(WEB, "site", "assets", "app.js"), encoding="utf-8") as handle:
            page = handle.read()
        self.assertNotIn('"Read from the store, " + set.label', page)
        self.assertIn("reads.questions", page)

    def test_every_rate_has_its_mib_a_second(self):
        for name in ("hippodrome.json", "hard-logs.json"):
            for size in json.loads(self.files[name])["sizes"]:
                for record in size["records"]:
                    if record["load"].get("completed") is False:
                        self.assertEqual((record["load"]["per_s"], record["load"]["mib_per_s"]), (None, None), record["engine"])
                        continue
                    self.assertGreater(record["load"]["per_s"], 0, record["engine"])
                    self.assertAlmostEqual(record["load"]["mib_per_s"], record["load"]["per_s"] * size["otlp_bytes_per_unit"] / (1 << 20), delta=1.0, msg=record["engine"])

    def test_a_test_without_a_record_shows_no_figure(self):
        with tempfile.TemporaryDirectory() as empty:
            tracked = json.loads(build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "agent-traces": empty, "hard-metrics": empty})["agent-traces.json"])
        self.assertEqual([size["records"] for size in tracked["sizes"]], [[], []])
        self.assertEqual([size["standing"] for size in tracked["sizes"]], [None, None])
        self.assertGreater(tracked["sets"][0]["count"], 0)
        self.assertTrue(all(size["units"] is None for size in tracked["sizes"]))

    def test_the_billion_points_are_the_record_as_the_run_wrote_it(self):
        tracked = json.loads(self.files["hard-metrics.json"])
        billion, ten = tracked["sizes"]
        self.assertIsNone(tracked["pending"])
        self.assertEqual((billion["units"], billion["estimated"], billion["pending"]), (1004992911, False, None))
        self.assertIn({"label": "Series ever seen", "value": "1,636,986"}, billion["facts"])
        # The release taken last stands first, and the release before it is kept behind it: each as its own run wrote it.
        self.assertEqual(billion["standing"]["rows"][0], {"engine": "siglake", "record": 0, "earlier": [1], "elsewhere": []})
        for record, version, date, load, mib, mean in ((billion["records"][0], "1.0.1", "2026-12-20", (6742565, 7050701, 22673235652, {"kind": "files", "count": 30}), 2061.9, (494.91, 202.508)),
                                                       (billion["records"][1], "1.0.0", "2026-12-18", (6523647, 6992049, 22668806252, {"kind": "files", "count": 33}), 1994.9, (709.522, 293.127))):
            self.assertEqual((record["engine"], record["version"], record["date"], record["machine"], record["origin"]["kind"]),
                             ("siglake", version, date, {"instance": "m9gd.4xlarge", "region": "us-west-2"}, "own"))
            self.assertEqual((record["load"]["per_s"], record["load"]["ack_per_s"], record["stored"]["bytes"], record["stored"]["objects"]), load)
            self.assertAlmostEqual(record["load"]["mib_per_s"], mib, delta=0.1)
            self.assertAlmostEqual(record["stored"]["per_unit"], 22.56, places=2)
            asked = record["sets"]["questions"]
            # The question of the series ever seen was given up for memory: it is refused, has no time, and the mean is over the other seventeen.
            self.assertEqual(asked["questions"]["m10"]["status"], "refused")
            self.assertIn("memory", asked["questions"]["m10"]["reason"])
            self.assertNotIn("cold_ms", asked["questions"]["m10"])
            self.assertEqual((asked["latency"]["asked"], asked["latency"]["of"], asked["latency"]["cold_ms"], asked["latency"]["warm_ms"]), (17, 18) + mean)
            self.assertEqual(asked["checked"], {"right": 17, "of": 18, "requests": 324, "equal": 306})
        # The questions' words are this corpus's: its own pod, not the sample's.
        self.assertNotEqual(billion["asks"]["m01"], tracked["sets"][0]["questions"][1]["description"])

    def test_the_ten_billion_points_are_the_record_as_the_run_wrote_it(self):
        tracked = json.loads(self.files["hard-metrics.json"])
        ten = tracked["sizes"][1]
        self.assertEqual((ten["units"], ten["estimated"], ten["pending"]), (10086793150, False, None))
        self.assertIn({"label": "Series ever seen", "value": "14,163,659"}, ten["facts"])
        self.assertEqual(ten["standing"]["rows"], [{"engine": "siglake", "record": 0, "earlier": [1], "elsewhere": []}])
        record, earlier = ten["records"]
        # The release taken last: one question was given up for memory, and the mean is over the other seventeen.
        self.assertEqual((record["engine"], record["version"], record["date"], record["machine"], record["origin"]["kind"]),
                         ("siglake", "1.0.1", "2026-12-20", {"instance": "m9gd.4xlarge", "region": "us-west-2"}, "own"))
        self.assertEqual((record["load"]["per_s"], record["load"]["ack_per_s"], record["stored"]["bytes"], record["stored"]["objects"]),
                         (6294482, 6330140, 289237029424, {"kind": "files", "count": 207}))
        self.assertAlmostEqual(record["load"]["mib_per_s"], 1956.7, delta=0.1)
        self.assertAlmostEqual(record["stored"]["per_unit"], 28.67, places=2)
        asked = record["sets"]["questions"]
        self.assertEqual((asked["questions"]["m07"]["status"], asked["questions"]["m07"]["requests"], asked["questions"]["m07"]["answers_equal"], asked["questions"]["m07"]["cold_ms"]), ("right", 18, 18, 4511.1))
        self.assertEqual(asked["questions"]["m10"]["status"], "refused")
        self.assertRegex(asked["questions"]["m10"]["reason"], "^every request of it was answered with an error of the kind memory, which began: ")
        self.assertEqual((asked["latency"]["asked"], asked["latency"]["of"]), (17, 18))
        self.assertEqual(asked["checked"], {"right": 17, "of": 18, "requests": 324, "equal": 306})
        # The release before it, kept behind it as its run wrote it.
        self.assertEqual((earlier["engine"], earlier["version"], earlier["date"], earlier["machine"], earlier["origin"]["kind"]),
                         ("siglake", "1.0.0", "2026-12-18", {"instance": "m9gd.4xlarge", "region": "us-west-2"}, "own"))
        self.assertEqual((earlier["load"]["per_s"], earlier["load"]["ack_per_s"], earlier["stored"]["bytes"], earlier["stored"]["objects"]),
                         (6313598, 6347443, 289235741290, {"kind": "files", "count": 211}))
        self.assertAlmostEqual(earlier["load"]["mib_per_s"], 1962.6, delta=0.1)
        self.assertAlmostEqual(earlier["stored"]["per_unit"], 28.67, places=2)
        asked = earlier["sets"]["questions"]
        # One question had no answer within the minute a request is given, and one was given up for memory: the mean is over the other sixteen.
        self.assertEqual(asked["questions"]["m07"], {"status": "no answer", "requests": 3, "answers_equal": 0, "reason": "no answer within 60 s"})
        self.assertEqual(asked["questions"]["m10"]["status"], "refused")
        self.assertRegex(asked["questions"]["m10"]["reason"], "^every request of it was answered with an error of the kind memory, which began: ")
        self.assertEqual((asked["latency"]["asked"], asked["latency"]["of"]), (16, 18))
        self.assertEqual(asked["checked"], {"right": 16, "of": 18, "requests": 309, "equal": 288})
        # Neither the corpus's manifest nor its truth, which lie beside the records, is read as one. A second release's record has the release in its name.
        self.assertEqual(sorted(name for name in tracked["sources_sha256"] if "/records/" in name),
                         sorted("trials/hard-metrics/records/hard-metrics-%s.json" % name for name in (
                             "10b-siglake", "10b-siglake.1.0.1", "1b-clickhouse-batch-10000", "1b-clickhouse-batch-100000", "1b-clickhouse-local-disk", "1b-duckdb", "1b-duckdb-data-cache", "1b-mimir",
                             "1b-siglake", "1b-siglake.1.0.1")))

    def test_the_metrics_corpus_is_described_by_its_manifest(self):
        tracked = json.loads(self.files["hard-metrics.json"])
        self.assertEqual(tracked["corpus"]["facts"][0], {"label": "Metrics", "value": "20, of 4 kinds: gauge, sum, histogram, exponential histogram"})
        self.assertIn("trials/hard-metrics/sample/manifest.json", tracked["sources_sha256"])

    def test_the_index_lists_what_the_files_hold(self):
        with open(os.path.join(TRACKED, "index.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        self.assertEqual([test["id"] for test in index["tests"]], ["hippodrome", "hard-logs", "agent-traces", "hard-metrics"])
        for test in index["tests"]:
            with open(os.path.join(TRACKED, os.path.basename(test["file"])), encoding="utf-8") as handle:
                held = json.load(handle)
            self.assertEqual([size["records"] for size in test["sizes"]], [len(size["records"]) for size in held["sizes"]])
            self.assertEqual([entry["count"] for entry in test["sets"]], [len(entry["questions"]) for entry in held["sets"]])

    def test_the_publishers_name_for_its_product_is_only_in_the_addresses_of_its_files(self):
        for name in os.listdir(TRACKED):
            with open(os.path.join(TRACKED, name), encoding="utf-8", newline="") as handle:
                if name.endswith(".csv"):
                    # A CSV holds no address of a file, so it does not hold the name at all.
                    self.assertNotIn("cloudprem", handle.read().lower().replace(" ", ""), name)
                    continue
                tracked = json.load(handle)
            for size in tracked.get("sizes", []):
                for record in size.get("records", []):
                    if record["origin"]["kind"] == "published":
                        self.assertTrue(all(entry["url"].startswith("https://raw.githubusercontent.com/quickwit-oss/searchbench/") for entry in record["origin"]["files"]), record["engine"])
                        record["origin"]["files"] = []
            self.assertNotIn("cloudprem", json.dumps(tracked).lower().replace(" ", ""), name)


class CostAsArithmetic(unittest.TestCase):
    """A cost is arithmetic on a list price that was read, for a billion of the unit, and is empty where a price or a fact is missing."""

    PRICES = DEFINITIONS["prices"]

    def a(self, **changes):
        record = {"machine": {"instance": "m8gd.4xlarge", "region": "us-west-2"}, "load": {"seconds": 7200.0}, "stored": {"bytes": 50 * 2 ** 30}}
        for key, value in changes.items():
            record[key] = value
        return record

    def test_a_load_is_its_seconds_at_the_machines_price_and_a_month_is_the_bytes_at_the_stores(self):
        cost = build_data.cost_of(self.a(), 2000000000, self.PRICES)
        # Two hours of one machine for two billion rows: one hour's price a billion. Fifty GB for two billion: twenty-five GB a billion.
        self.assertAlmostEqual(cost["load"]["usd_per_billion"], 0.92256)
        self.assertAlmostEqual(cost["stored"]["usd_per_month_per_billion"], 25 * 0.023)
        self.assertEqual((cost["load"]["price"], cost["stored"]["price"], cost["stored"]["store"]),
                         ("$0.92256 per On Demand Linux m8gd.4xlarge Instance Hour", "$0.023 per GB - first 50 TB / month of storage used", "Amazon S3 Standard"))
        self.assertIsNone(cost["load"]["why_not"] or cost["stored"]["why_not"])

    def test_a_machine_without_a_price_read_has_no_load_cost_and_none_is_estimated(self):
        cost = build_data.cost_of(self.a(machine={"instance": "c8gd.4xlarge", "region": "us-west-2"}), 1000000000, self.PRICES)
        self.assertEqual((cost["load"]["usd_per_billion"], cost["load"]["why_not"]), (None, "no list price was read for c8gd.4xlarge in us-west-2"))
        self.assertAlmostEqual(cost["stored"]["usd_per_month_per_billion"], 50 * 0.023)

    def test_a_record_without_its_region_or_its_time_has_the_reason_in_place_of_the_figure(self):
        cost = build_data.cost_of(self.a(machine={"instance": "m9gd.4xlarge", "region": None}), 1000000000, self.PRICES)
        self.assertEqual((cost["load"]["usd_per_billion"], cost["stored"]["usd_per_month_per_billion"]), (None, None))
        self.assertEqual(cost["load"]["why_not"], "the record does not name the region it ran in")
        cost = build_data.cost_of(self.a(load={"seconds": None}, stored={"bytes": None}), 1000000000, self.PRICES)
        self.assertEqual((cost["load"]["why_not"], cost["stored"]["why_not"]), ("the record has no time for its load", "the record does not say what it stored"))
        cost = build_data.cost_of(self.a(machine={"instance": "m8gd.4xlarge", "region": "eu-west-1"}), 1000000000, self.PRICES)
        self.assertEqual(cost["stored"]["why_not"], "no list price was read for object storage in eu-west-1")

    def test_every_price_says_when_it_was_read_and_carries_the_lists_own_words(self):
        self.assertRegex(self.PRICES["read"], r"^\d{4}-\d{2}-\d{2}$")
        for entry in self.PRICES["machines"]:
            self.assertEqual(entry["description"], "$%s per On Demand Linux %s Instance Hour" % (entry["usd_per_hour"], entry["instance"]))
            self.assertTrue(entry["sku"] and entry["list_version"])
        for entry in self.PRICES["storage"]:
            self.assertEqual(entry["description"], "$%s per GB - first 50 TB / month of storage used" % entry["usd_per_gb_month"])
            self.assertEqual(entry["tier_gb"], [0, 51200])
        self.assertEqual(self.PRICES["gb_bytes"], 2 ** 30)

    def test_the_tracked_records_hold_the_arithmetic(self):
        with open(os.path.join(TRACKED, "hard-logs.json"), encoding="utf-8") as handle:
            hard = json.load(handle)
        by_engine = {record["engine"]: record for record in hard["sizes"][0]["records"]}
        siglake = by_engine["siglake"]
        self.assertAlmostEqual(siglake["cost"]["load"]["usd_per_billion"], siglake["load"]["seconds"] / 3600 * 0.92256, places=12)
        self.assertAlmostEqual(siglake["cost"]["stored"]["usd_per_month_per_billion"], siglake["stored"]["bytes"] / 2 ** 30 * 0.023, places=12)
        # Ten billion rows: the same arithmetic, for a billion of them.
        ten = hard["sizes"][1]["records"][0]
        self.assertAlmostEqual(ten["cost"]["load"]["usd_per_billion"], ten["load"]["seconds"] / 3600 * 0.92256 / 10, places=12)
        # OpenSearch's settings file does not hold its region and its record says it, so it is priced as the others are.
        opensearch = by_engine["opensearch"]
        self.assertEqual((opensearch["machine"]["region"], opensearch["cost"]["load"]["why_not"], opensearch["cost"]["stored"]["why_not"]), ("us-west-2", None, None))
        self.assertAlmostEqual(opensearch["cost"]["load"]["usd_per_billion"], opensearch["load"]["seconds"] / 3600 * 0.92256, places=12)
        # The metrics records name theirs: each size is priced for a billion of its own points, on the machine it ran on.
        with open(os.path.join(TRACKED, "hard-metrics.json"), encoding="utf-8") as handle:
            sizes = json.load(handle)["sizes"]
        priced = 0
        for size in sizes:
            billions = size["units"] / 1e9
            for metrics in size["records"]:
                if metrics["load"]["seconds"] is None:
                    # A record with no load of the requests, or whose load did not hold, has no time to price.
                    self.assertEqual((metrics["cost"]["load"]["usd_per_billion"], metrics["cost"]["load"]["why_not"]), (None, "the record has no time for its load"))
                else:
                    priced += 1
                    self.assertEqual(metrics["cost"]["load"]["price"], "$1.0056 per On Demand Linux m9gd.4xlarge Instance Hour")
                    self.assertAlmostEqual(metrics["cost"]["load"]["usd_per_billion"], metrics["load"]["seconds"] / 3600 * 1.0056 / billions, places=12)
                if metrics["stored"].get("in_object_store") is False:
                    # A table on the machine's own disk is not priced as a month in object storage.
                    self.assertEqual((metrics["cost"]["stored"]["usd_per_month_per_billion"], metrics["cost"]["stored"]["why_not"]), (None, "its table is not in object storage"))
                else:
                    self.assertAlmostEqual(metrics["cost"]["stored"]["usd_per_month_per_billion"], metrics["stored"]["bytes"] / 2 ** 30 * 0.023 / billions, places=12)
        # Siglake's two releases on each size, ClickHouse's two loads that held, and Mimir.
        self.assertEqual(priced, 7)
        # A publisher's record is priced where it says it ran.
        with open(os.path.join(TRACKED, "hippodrome.json"), encoding="utf-8") as handle:
            published = next(record for record in json.load(handle)["sizes"][0]["records"] if record["engine"] == "clickhouse")
        self.assertEqual((published["origin"]["kind"], published["machine"]["region"]), ("published", "us-east-1"))
        self.assertAlmostEqual(published["cost"]["load"]["usd_per_billion"], published["load"]["seconds"] / 3600 * 0.92256, places=12)


def parsed(text):
    """A CSV as RFC 4180 has it, read back: its header and its rows as dictionaries."""
    rows = list(csv.reader(io.StringIO(text, newline="")))
    return rows[0], [dict(zip(rows[0], row)) for row in rows[1:]]


def same(text, value):
    """Whether a CSV's cell is the JSON file's value: nothing for null, and a number equal as a number."""
    if value is None:
        return text == ""
    if isinstance(value, bool):
        return text == ("true" if value else "false")
    if isinstance(value, (int, float)):
        return text != "" and float(text) == value and (isinstance(value, float) or text == str(value))
    return text == value


class TheCsvFiles(unittest.TestCase):
    """Each table of the page is a CSV beside the JSON file, with the JSON file's figures."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as empty:
            cls.files = build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "agent-traces": TRACES, "hard-metrics": os.path.join(WEB, "..", "trials", "hard-metrics")})
        cls.tests = {name[: -len(".json")]: json.loads(text) for name, text in cls.files.items() if name.endswith(".json") and name != "index.json"}
        cls.csvs = {name: text for name, text in cls.files.items() if name.endswith(".csv")}

    def sizes(self):
        for test in self.tests.values():
            for size in test["sizes"]:
                yield test, size

    def of(self, entry):
        """A listed file, parsed, after the list's own claims about it are checked."""
        name = entry["file"][len("data/"):]
        self.assertEqual(entry["bytes"], len(self.csvs[name].encode("utf-8")), name)
        self.seen.add(name)
        return parsed(self.csvs[name])

    def row_of(self, rows, record, **more):
        """The one row of a record, which a CSV names by engine, date and machine."""
        found = [row for row in rows if (row["engine"], row["date"], row["machine"]) == (record["engine"], record["date"], record["machine"]["instance"] or "")
                 and row.get("arrangement", row.get("build", "")) == ((record.get("arrangement") or {}).get("label") or "")
                 and all(row[key] == value for key, value in more.items())]
        self.assertEqual(len(found), 1, (record["engine"], record["date"], more))
        return found[0]

    def expect(self, row, expected, where):
        for column, value in expected.items():
            self.assertTrue(same(row[column], value), "%s: %s is %r in the CSV and %r in the JSON" % (where, column, row[column], value))

    def test_every_file_is_rfc_4180_with_one_header_row(self):
        self.assertEqual(len(self.csvs), 34)
        for name, text in self.csvs.items():
            self.assertFalse(text.startswith("\ufeff"), name)
            self.assertTrue(text.endswith("\r\n"), name)
            self.assertNotRegex(text.replace("\r\n", ""), r"\r", name)
            header, rows = parsed(text)
            self.assertEqual(len(set(header)), len(header), name)
            self.assertTrue(rows, name)
            self.assertTrue(all(len(row) == len(header) for row in rows), name)
            # Written again from what was read, it is the same bytes: nothing is quoted more or less than the RFC asks.
            again = io.StringIO()
            writer = csv.writer(again, lineterminator="\r\n")
            writer.writerow(header)
            writer.writerows([[row[column] for column in header] for row in rows])
            self.assertEqual(again.getvalue(), text, name)

    def test_every_csv_read_back_is_the_json_file(self):
        self.seen = set()
        for test, size in self.sizes():
            if not size["records"]:
                self.assertIsNone(size["downloads"])
                continue
            many, one = test["unit"]["many"], test["unit"]["one"]
            where = "%s %s" % (test["id"], size["id"])
            standing = size["standing"]
            stands = {}
            for entry in standing["rows"]:
                stands.update({at: "also run" for at in entry["elsewhere"]})
                stands.update({at: "earlier" for at in entry["earlier"]})
                stands.update({at: "build, not a release" if size["records"][at].get("build") else "other arrangement" for at in entry.get("arranged", [])})
                if entry["record"] is not None:
                    stands[entry["record"]] = "ranked"
            header, rows = self.of(size["downloads"]["records"])
            self.assertEqual(len(rows), len(size["records"]), where)
            stands.update({at: "load did not complete" for at, record in enumerate(size["records"]) if record["load"].get("completed") is False})
            for at, record in enumerate(size["records"]):
                load, stored = record["load"], record["stored"]
                self.expect(self.row_of(rows, record), {
                    "name": record["name"], "version": record["version"], "source": record["origin"]["kind"], "region": record["machine"].get("region"), "standing": stands[at],
                    "load_%s_per_s" % many: load["per_s"], "load_mib_per_s": load["mib_per_s"], "acknowledged_%s_per_s" % many: load.get("ack_per_s"),
                    "acknowledged_mib_per_s": load.get("ack_mib_per_s"), "load_seconds": load.get("seconds"), "engine_cpu_seconds": load.get("engine_cpu_seconds"),
                    "peak_memory_bytes": load.get("peak_memory_bytes"), "load_ended_when": load.get("until"), "stored_bytes": stored["bytes"],
                    "stored_bytes_per_%s" % one: stored["per_unit"], "data_bytes_per_%s" % one: stored.get("data_per_unit"), "index_bytes_per_%s" % one: stored.get("index_per_unit"),
                    "stored_objects": (stored.get("objects") or {}).get("count"), "%s_counted" % many: record.get("counted"),
                    "machine_usd_per_hour": record["cost"]["load"]["usd_per_hour"], "load_machine_usd_per_billion_%s" % many: record["cost"]["load"]["usd_per_billion"],
                    "load_cost_not_made_because": record["cost"]["load"]["why_not"], "storage_usd_per_gb_month": record["cost"]["stored"]["usd_per_gb_month"],
                    "stored_usd_per_month_per_billion_%s" % many: record["cost"]["stored"]["usd_per_month_per_billion"],
                    "stored_cost_not_made_because": record["cost"]["stored"]["why_not"]}, where)
            for declared in test["sets"]:
                files = size["downloads"]["sets"].get(declared["id"])
                asked_of = [(at, record) for at, record in enumerate(size["records"]) if declared["id"] in record["sets"]]
                if not asked_of:
                    self.assertIsNone(files)
                    continue
                header, rows = self.of(files["standings"])
                self.assertEqual(len(rows), len(asked_of), where)
                for at, record in asked_of:
                    asked = record["sets"][declared["id"]]
                    checked, reads = asked["checked"] or {}, asked["reads"] or {}
                    self.expect(self.row_of(rows, record), {
                        "standing": stands[at], "place_by_cold": asked["place"]["cold"], "place_by_warm": asked["place"]["warm"],
                        "questions_in_mean": asked["latency"]["asked"], "questions": asked["latency"]["of"],
                        "cold_mean_ms": asked["latency"]["cold_ms"], "warm_mean_ms": asked["latency"]["warm_ms"], "cached_mean_ms": asked["latency"].get("cached_ms"),
                        "right": checked.get("right"), "right_of": checked.get("of"), "requests_checked": checked.get("requests"), "requests_equal": checked.get("equal"),
                        "cold_gets": reads.get("cold_gets"), "cold_read_bytes": reads.get("cold_bytes"), "warm_gets": reads.get("warm_gets"), "warm_read_bytes": reads.get("warm_bytes"),
                        "load_%s_per_s" % many: record["load"]["per_s"], "stored_bytes_per_%s" % one: record["stored"]["per_unit"]}, where)
                if declared["families"]:
                    header, rows = self.of(files["families"])
                    self.assertEqual(len(rows), len(asked_of) * len(declared["families"]), where)
                    for at, record in asked_of:
                        for family in declared["families"]:
                            figures = record["sets"][declared["id"]]["families"].get(family["id"]) or {}
                            self.expect(self.row_of(rows, record, family=family["id"]), {
                                "family_name": family["label"], "questions_in_mean": figures.get("asked"), "questions": figures.get("of"),
                                "cold_mean_ms": figures.get("cold_ms"), "warm_mean_ms": figures.get("warm_ms"), "cached_mean_ms": figures.get("cached_ms")}, where)
                else:
                    self.assertNotIn("families", files)
                header, rows = self.of(files["questions"])
                self.assertEqual(len(rows), sum(len(record["sets"][declared["id"]]["questions"]) for _, record in asked_of), where)
                for question in declared["questions"]:
                    for at, record in asked_of:
                        answer = record["sets"][declared["id"]]["questions"].get(question["id"])
                        if answer is None:
                            continue
                        self.expect(self.row_of(rows, record, question=question["id"]), {
                            "family": question.get("family"), "asked": (size.get("asks") or {}).get(question["id"]) or question.get("description"),
                            "status": answer["status"], "cold_ms": answer.get("cold_ms"), "warm_ms": answer.get("warm_ms"), "cached_ms": answer.get("cached_ms"),
                            "cold_p95_ms": answer.get("cold_p95_ms"), "warm_p95_ms": answer.get("warm_p95_ms"), "cold_gets": answer.get("cold_gets"),
                            "cold_read_bytes": answer.get("cold_bytes"), "warm_gets": answer.get("warm_gets"), "warm_read_bytes": answer.get("warm_bytes"),
                            "requests": answer.get("requests"), "requests_equal": answer.get("answers_equal"), "reason": answer.get("reason")}, "%s %s" % (where, question["id"]))
        # Every CSV that is made is one a size lists, so the page links each of them.
        self.assertEqual(self.seen, set(self.csvs))

    def test_a_place_is_of_the_ranked_records_with_every_question(self):
        hard = self.tests["hard-logs"]["sizes"][0]
        places = {record["engine"]: record["sets"]["operations"]["place"] for record in hard["records"]}
        self.assertEqual(places["siglake"], {"cold": 1, "warm": 1})
        self.assertEqual(places["opensearch"], {"cold": None, "warm": None})
        self.assertEqual(sorted(place["cold"] for place in places.values() if place["cold"]), [1, 2, 3, 4])
        metrics = self.tests["hard-metrics"]["sizes"][0]["records"][0]["sets"]["questions"]
        self.assertEqual(metrics["place"], {"cold": None, "warm": None})

    def test_a_record_on_another_machine_has_no_place_and_is_marked_also_run(self):
        every = [{"id": "m%02d" % at, "requests": 9, "answers_equal_to_oracle": 9, "status": "passed", "cold_ms": 100.0 + at, "warm_ms": 10.0 + at} for at in range(18)]
        slower = [dict(query, cold_ms=query["cold_ms"] * 2, warm_ms=query["warm_ms"] / 2) for query in every]
        records = {"records/1b-siglake.json": a_record(machine="one m8gd.4xlarge", collected="2026-12-19", queries=every),
                   "records/1b-siglake.2027-01-15.json": a_record(engine="Siglake 1.0.1", collected="2027-01-15", queries=every),
                   "records/1b-clickhouse.json": a_record(engine="ClickHouse 26.10", machine="one m8gd.4xlarge", collected="2026-12-20", queries=slower)}
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as empty:
            tree = a_metrics_tree(root, records)
            # The fixture's questions are the test's own eighteen, by name.
            questions = {"files_sha256": {}, "questions": [{"id": query["id"], "family": "a family", "description": "what is asked", "forms": {}} for query in every]}
            with open(os.path.join(tree, "questions.json"), "w", encoding="utf-8") as handle:
                json.dump(questions, handle)
            files = build_data.built(PLAIN, {"lake-trials": LAKE_TRIALS, "agent-traces": empty, "hard-metrics": tree, "questions": {"hard-metrics": os.path.join(tree, "questions.json")}})
        _, rows = parsed(files["hard-metrics-1b-questions-standings.csv"])
        self.assertEqual([(row["name"], row["version"], row["machine"], row["standing"], row["place_by_cold"], row["place_by_warm"]) for row in rows],
                         [("Siglake", "1.0.1", "m9gd.4xlarge", "also run", "", ""), ("Siglake", "1.0.0", "m8gd.4xlarge", "ranked", "1", "2"),
                          ("ClickHouse", "26.10", "m8gd.4xlarge", "ranked", "2", "1")])

    def test_a_cell_with_a_comma_a_quote_or_a_line_break_is_read_back_whole(self):
        said = 'it said "no", then\nstopped'
        record = a_record()
        record["queries"][2]["reason"] = said
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as empty:
            tree = a_metrics_tree(root, {"records/1b-siglake.json": record})
            files = build_data.built(DEFINITIONS, {"lake-trials": LAKE_TRIALS, "agent-traces": empty, "hard-metrics": tree, "questions": {"hard-metrics": os.path.join(tree, "questions.json")}})
        text = files["hard-metrics-1b-questions-questions.csv"]
        self.assertIn('"it said ""no"", then\nstopped"', text)
        _, rows = parsed(text)
        self.assertEqual([row["reason"] for row in rows if row["question"] == "m10"], [said])

    def test_the_check_reads_the_files_as_bytes(self):
        with tempfile.TemporaryDirectory() as out:
            arguments = ["--out", out, "--hard-metrics", os.path.join(WEB, "..", "trials", "hard-metrics")]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(build_data.main(arguments), 0)
                self.assertEqual(build_data.main(arguments + ["--check"]), 0)
                name = os.path.join(out, "hard-metrics-1b-records.csv")
                with open(name, "rb") as handle:
                    as_written = handle.read()
                self.assertIn(b"\r\n", as_written)
                # A file whose line ends were changed on the way is not what the sources give.
                with open(name, "wb") as handle:
                    handle.write(as_written.replace(b"\r\n", b"\n"))
                self.assertEqual(build_data.main(arguments + ["--check"]), 1)
                with open(name, "wb") as handle:
                    handle.write(as_written)
                # A CSV that is no longer made is stale too.
                with open(os.path.join(out, "left-behind.csv"), "wb") as handle:
                    handle.write(b"a\r\n")
                self.assertEqual(build_data.main(arguments + ["--check"]), 1)


class TheQuestionsThatKeepFirstRows(unittest.TestCase):
    """A test's definition says which questions keep the first rows by a measure, beside the words of the rule; the test's own questions name them too."""

    def tree(self, root, first):
        a_metrics_tree(root, {"hard-metrics-1b-siglake.json": a_record()})
        path = os.path.join(root, "questions.json")
        kept = build_data.read_json(path)
        for question in kept["questions"]:
            if question["id"] in first:
                question["first_rows"] = 20
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(kept, handle)
        return root

    def saying(self, *ids):
        definitions = arranged()
        test_named("hard-metrics", definitions)["sets"][0]["first_rows"] = list(ids)
        return definitions

    def test_the_two_name_the_same_questions(self):
        with tempfile.TemporaryDirectory() as root:
            (questions,) = read_tree(self.tree(root, {"m01"}), definitions=self.saying("m01"))[0].values()
            self.assertEqual([question["id"] for question in questions if question.get("first_rows")], ["m01"])
        with tempfile.TemporaryDirectory() as root:
            (questions,) = read_tree(self.tree(root, set()))[0].values()
            self.assertFalse(any(question.get("first_rows") for question in questions))

    def test_a_definition_that_names_others_than_the_questions_do_is_refused(self):
        for first, said in (({"m01"}, ()), (set(), ("m01",)), ({"m00"}, ("m01",))):
            with tempfile.TemporaryDirectory() as root:
                with self.assertRaisesRegex(build_data.Refused, "first rows"):
                    read_tree(self.tree(root, first), definitions=self.saying(*said))

    def test_the_agent_trace_test_names_seven(self):
        declared = test_named("agent-traces")["sets"][0]
        captured = build_data.read_json(os.path.join(WEB, "sources", "agent-traces-questions.json"))
        named = {question["id"]: question["first_rows"] for question in captured["questions"] if question.get("first_rows")}
        self.assertEqual(named, {"A04": 1, "A05": 20, "A06": 20, "A16": 20, "A17": 50, "A19": 20, "A20": 20})
        self.assertEqual(sorted(named), declared["first_rows"])
        self.assertIn("(A04 to A06, A16, A17, A19 and A20)", declared["compared"])


class AQuestionThatCannotBeSaid(unittest.TestCase):
    """A question an engine's own language cannot say is a state of its own: no wrong answer, no failure, and no request."""
    WHY = "Cannot be said in its language: it counts spans, and has no count of the runs they belong to."
    NEAREST = "The count of the spans. It lacks the count of the runs."

    def read(self, **query):
        record = a_record()
        record["queries"][2] = {"id": "m10", "status": "not_said", "requests": 0, "why": self.WHY, "nearest": self.NEAREST, **query}
        for key, value in list(record["queries"][2].items()):
            if value is None:
                del record["queries"][2][key]
        with tempfile.TemporaryDirectory() as root:
            return read_tree(a_metrics_tree(root, {"records/1b-siglake.json": record}))[1][0]["records"][0]

    def test_it_says_why_and_the_nearest_thing_and_has_no_requests(self):
        record = self.read()
        asked = record["sets"]["questions"]
        self.assertEqual(asked["questions"]["m10"], {"status": "cannot be said", "reason": self.WHY + " The nearest thing that can be said. " + self.NEAREST})
        self.assertEqual(self.read(nearest=None)["sets"]["questions"]["questions"]["m10"], {"status": "cannot be said", "reason": self.WHY})
        # It is not right, so the mean is over the others and the record has no place by it; it is not counted among the requests either.
        self.assertEqual((asked["latency"]["asked"], asked["latency"]["of"]), (2, 3))
        self.assertEqual(asked["checked"], {"right": 2, "of": 3, "requests": 18, "equal": 18})

    def test_the_record_says_so_in_words_apart_from_what_was_wrong_or_unanswered(self):
        record = self.read()
        self.assertEqual(record["marks"]["right"], "m10: cannot be said in its own language")
        said = {entry["kind"]: entry["text"] for entry in record["said"]}
        self.assertNotIn("answered", said)
        self.assertEqual(said["cannot-be-said"], "Siglake: 1 of the 3 questions cannot be said in its own language (m10). It was sent no request, and is no wrong answer: "
                                                 "under each question is why, with the nearest thing that can be said where there is one. Its mean and its sums are over the questions it answered right.")

    def test_a_wrong_answer_is_not_called_an_error_of_the_engines(self):
        record = a_record()
        record["queries"][2] = {"id": "m10", "status": "failed", "requests": 9, "answers_equal_to_oracle": 0, "requests_wrong": 9,
                                "outcomes": ["wrong: row 2 of 6 differs in p95_ns: 5 where the truth has 4"]}
        with tempfile.TemporaryDirectory() as root:
            read = read_tree(a_metrics_tree(root, {"records/1b-siglake.json": record}))[1][0]["records"][0]
        self.assertEqual(read["sets"]["questions"]["questions"]["m10"], {
            "status": "wrong", "requests": 9, "answers_equal": 0, "answered": 9, "wrong_answers": 9,
            "reason": "9 of its 9 requests had an answer that was not the truth's: row 2 of 6 differs in p95_ns: 5 where the truth has 4; 9 were answered, 0 of them with the truth's answer"})
        self.assertEqual(read["marks"]["right"], "m10: not the truth's answer")
        self.assertEqual({entry["kind"]: entry["text"] for entry in read["said"]}["answered"],
                         "Siglake answered 2 of the 3 questions with the truth's answer in every request. m10 had an answer that was not the truth's, and has no time: under the question is where it first differs.")

    def test_one_without_its_reason_or_with_requests_is_refused(self):
        with self.assertRaisesRegex(build_data.Refused, "does not say why"):
            self.read(why=None)
        with self.assertRaisesRegex(build_data.Refused, "was sent requests"):
            self.read(requests=3)


class ARecordThatSaysItsEngineWasNotOnItsDefaults(unittest.TestCase):
    """What a record says of its engine's defaults is the record's to say: the row marks it and its words are quoted, whichever the engine."""

    def read(self, words):
        record = a_record()
        record["setup"] = {**(record.get("setup") or {}), "defaults": words}
        with tempfile.TemporaryDirectory() as root:
            return read_tree(a_metrics_tree(root, {"records/1b-siglake.json": record}))[1][0]["records"][0]

    def test_the_row_says_so_and_the_records_words_are_under_the_table(self):
        read = self.read("It was not run on its defaults: one limit is off, and on the default the load was not held.")
        self.assertEqual(read["marks"]["who"], "Its settings are not its defaults")
        self.assertEqual({entry["kind"]: entry["text"] for entry in read["said"]}["defaults"],
                         "Siglake's settings are not its defaults. Its record says: \u201cIt was not run on its defaults: one limit is off, and on the default the load was not held\u201d.")

    def test_a_record_that_ran_on_them_is_not_marked(self):
        plain, read = self.read(None), self.read("Every program ran on its defaults.")
        self.assertEqual(read["marks"].get("who"), plain["marks"].get("who"))
        self.assertNotIn("defaults", [entry["kind"] for entry in read["said"]])


class ALoadThatWaitedToBeAsked(unittest.TestCase):
    """A load whose last unit was in the store before it could be asked for: the rate shown is until it could, and the row says how long the wait was."""

    def read(self, **load):
        record = a_record()
        del record["load"]["rows_per_second"]
        record["load"].update(rows_per_second_committed=500000.0, committed_seconds=2.0, committed_is="every point was counted when asked for",
                              acknowledged_seconds=1.25, acknowledged_is="the points were in its log",
                              **{"committed_waited_for": {"seconds": 0.5, "what": "its next reading of the list of its files"}, **load})
        with tempfile.TemporaryDirectory() as root:
            return read_tree(a_metrics_tree(root, {"records/1b-siglake.json": record}))[1][0]["records"][0]

    def test_the_row_and_the_words_under_the_table_say_the_wait(self):
        record = self.read()
        self.assertEqual(record["load"]["waited"], {"seconds": 0.5, "what": "its next reading of the list of its files", "acknowledged_seconds": 1.25})
        self.assertEqual(record["marks"]["load"], "Until every point could be asked for: 0.5 of the 2.0 s were a wait")
        self.assertEqual({entry["kind"]: entry["text"] for entry in record["said"]}["waited"],
                         "Siglake: the load rate shown is until its last point was committed, 500,000 points/s (153.5 MiB/s) after 2.0 s, which its record says is when "
                         "\u201cevery point was counted when asked for\u201d. 0.5 s of those were the wait for its next reading of the list of its files. "
                         "Its last request was acknowledged after 1.2 s, 800,000 points/s (245.7 MiB/s): \u201cthe points were in its log\u201d.")

    def test_a_record_that_names_no_wait_says_none(self):
        record = self.read(committed_waited_for=None)
        self.assertNotIn("waited", record["load"])
        self.assertNotIn("waited", [entry["kind"] for entry in record["said"]])
        self.assertNotIn("load", record["marks"])


if __name__ == "__main__":
    unittest.main()
