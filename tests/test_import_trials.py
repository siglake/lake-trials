"""Tests of scripts/import-trials.py with made-up records of engines that fail some or all of a set, whose load did not complete, or whose record has a mark.

    python3 -m unittest discover -s tests -v
"""
import csv
import datetime
import gzip
import importlib.util
import io
import json
import math
from pathlib import Path
import re
import statistics
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
# The repository: the directory above the page's, or the page's own where the page lies at the repository's root.
REPO = ROOT if (ROOT / "trials").is_dir() else ROOT.parent
# The page's own README: docs/page.md where the page lies at the repository's root, whose README is the repository's.
README = ROOT / "docs/page.md" if REPO == ROOT else ROOT / "README.md"
SPEC = importlib.util.spec_from_file_location("import_trials", ROOT / "scripts" / "import-trials.py")
importer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(importer)
SAMPLES = importlib.util.spec_from_file_location("siglake_samples", ROOT / "scripts" / "siglake-samples.py")
samples = importlib.util.module_from_spec(SAMPLES)
SAMPLES.loader.exec_module(samples)

ROWS = 10_000_000_000
OPERATIONS = [(f"H{n:02d}", f"operation_{n}") for n in range(1, 5)]
QUESTIONS = [(f"G{n:02d}", f"question {n}", family) for n, family in enumerate(("count", "count", "group_by", "recent"), 1)]
RULE = "Each query: then one cold request and five warm ones; three rounds. Medians of the 3 cold and of the 15 warm requests."


def answer(ident, name, how, second=False):
    """One question of a made-up record: answered in `how` ms, or ended as `how` says."""
    entry = {"id": ident, "name": name}
    if how == "unsupported":
        return {**entry, "status": how, "reason": "its language has no form of it"}
    if isinstance(how, dict):
        return {**entry, "status": "mixed", "statuses": how, "requests": sum(how.values()), "answers_equal_to_oracle": how.get("passed", 0)}
    if isinstance(how, str):
        return {**entry, "status": how, "requests": 3, "answers_equal_to_oracle": 0}
    clock = "_request" if second else ""
    return {**entry, "status": "passed", "requests": 18, "answers_equal_to_oracle": 18,
            f"cold{clock}_ms": how, f"cold{clock}_p95_ms": how, f"warm{clock}_ms": how / 2, f"warm{clock}_p95_ms": how / 2,
            "cold_gets": 5, "cold_bytes": 500, "warm_gets": 0 if second == "disk" else 1, "warm_bytes": 100, "warm_cpu_seconds": 0.1, "ready_seconds": 1.0}


def record(*how, engine="Madeup 1.0"):
    return {
        "source": "a made-up run (run x-1, 2026-01-02)", "protocol": RULE, "engine": engine, "machine": "test.large", "rows": ROWS,
        "load": {"visible_seconds": 1000.0, "settled_seconds": 1000.0, "quiet_seconds": 0, "live_splits": 3, "live_unit": "files",
                 "live_bytes": 5_000, "input_files": 1, "input_bytes": 1 << 30, "input": "rows", "rows_per_second": ROWS / 1000,
                 "mib_per_second": 1.0, "phases": {"mounted_from_s3_until": 1000.0}},
        "setup": {}, "notes": ["Clock: the rule's."],
        "queries": [answer(ident, name, end) for (ident, name), end in zip(OPERATIONS, how)],
    }


def second_record(*how, engine="Madeup 1.0"):
    queries = [{**answer(ident, name, end, second=True), "family": family} for (ident, name, family), end in zip(QUESTIONS, how)]
    families = {}
    for family in ("count", "group_by", "recent", "all"):
        of = [q for q in queries if family in (q["family"], "all")]
        passed = [q for q in of if q["status"] == "passed"]
        families[family] = {"questions": len(of), "equal": len(passed)}
        for phase in ("cold", "warm"):
            if passed:
                families[family][f"{phase}_request_geomean_ms"] = math.exp(sum(math.log(q[f"{phase}_request_ms"]) for q in passed) / len(passed))
    return {
        "source": "a made-up run (run x-2b, 2026-01-02)", "protocol": RULE, "set": "shaped", "engine": engine, "machine": "test.large", "rows": ROWS,
        "truth": {"sha256": "0" * 64, "words": "any-script"}, "table": "the table of made-up.json", "families": families, "queries": queries,
        "notes": ["Clock: cold_request_ms and warm_request_ms run from the sending of a request until its reply's body has been read whole."],
    }


def unloaded_record(attempts=None, load=None, **changes):
    """A record of an engine whose load did not complete. `load` changes what it says of the load."""
    ended = {"ended_by": "the engine's own error", "ended_in_its_own_words": "Out of room: 5 of 5 used"}
    attempts = [{"attempt": 1, "memory_limit": "48GB", "memory_limit_is": "the published setting (trials/some/env.sh), as before",
                 "seconds_into_final_merge": 4093, "corpus_share_read": 0.66, "temporary_file_bytes_at_end": 3675848118272, **ended},
                {"attempt": 2, **ended}] if attempts is None else attempts
    return {
        **record(), "source": "a made-up load (runs x-1 and x-2, 2026-01-02): neither of two attempts completed",
        "load": {"completed": False, "status": "did not complete", "attempts": attempts, "input_files": 1, "input_bytes": 1 << 30, "input": "rows", **(load or {})},
        "queries": [{"id": ident, "name": name, "status": "not_asked", "reason": "no table: the load did not complete"} for ident, name in OPERATIONS],
        **changes,
    }


def unloaded_block(*args, **changes):
    return importer.engine_block("madeup", unloaded_record(*args, **changes), "", ROWS, OPERATIONS)


def block(*how, key="madeup", engine="Madeup 1.0"):
    return importer.engine_block(key, record(*how, engine=engine), "", ROWS, OPERATIONS)


def second_block(*how, key="madeup", engine="Madeup 1.0"):
    base = {**block(1.0, 1.0, 1.0, 1.0), "engine": engine, "record": "made-up.json"}
    return importer.set_engine_block(key, second_record(*how, engine=engine), ROWS, QUESTIONS, base, lambda truth: None)


class AnEngineThatFailsSome(unittest.TestCase):
    def test_its_means_and_sums_are_over_what_it_answered(self):
        made = block(100.0, 400.0, "timeout", "unsupported")
        self.assertEqual(made["latency"]["questions"], 2)
        self.assertAlmostEqual(made["latency"]["cold_ms"], 200.0)
        self.assertEqual(made["object_reads"]["cold_gets"], 10)
        self.assertEqual(made["checked"], {"requests": 36, "equal": 36})

    def test_failed_and_not_asked_are_two_lists(self):
        made = block(100.0, "wrong_answer", "timeout", "unsupported")
        self.assertEqual([(f["id"], f["failed"]) for f in made["failed"]], [("H02", "wrong_answer"), ("H03", "timeout")])
        self.assertEqual(made["not_asked"], [{"id": "H04", "name": "operation_4", "reason": "its language has no form of it"}])

    def test_every_way_the_runner_ends_a_request_has_a_word(self):
        made = block(100.0, "refused", "failed", "error")
        self.assertEqual([f["failed"] for f in made["failed"]], ["refused", "error", "error"])

    def test_a_question_that_ended_the_engine_is_named_so_and_a_late_one_by_its_deadline(self):
        killed = {"ended_engine": 3, "reason": "each round's cold request took the engine past its memory limit, and it was killed"}
        for maker, make in ((record, lambda made: importer.engine_block("madeup", made, "", ROWS, OPERATIONS)),
                            (second_record, lambda made: importer.set_engine_block("madeup", made, ROWS, QUESTIONS, {**block(1.0, 1.0, 1.0, 1.0), "record": "made-up.json"}, lambda truth: None))):
            made = maker(100.0, "error", {"timeout": 2, "error": 6}, "error")
            made["queries"][1].update(killed, requests=18)
            made["queries"][2].update(killed, ended_engine=1, status="timeout", reason="late in two rounds; in the third it ended the engine")
            engine = make(made)
            self.assertEqual([(f["failed"], f.get("ended_engine"), f.get("reason", "")[:4]) for f in engine["failed"]],
                             [("ended_engine", 3, "each"), ("timeout", 1, "late"), ("error", None, "")])
            self.assertEqual(importer.became(engine, engine["operations"][1]),
                             ("failed: ended the engine", "0 of its 18 requests gave the reference answer. Each round's cold request took the engine past its memory limit, and it was killed."))
            self.assertEqual(importer.became(engine, engine["operations"][3]), ("failed: error", "0 of its 3 requests gave the reference answer"))
            for wrong, said in (({"reason": " "}, "does not say how"), ({"ended_engine": 19}, "more requests of"), ({"ended_engine": 0}, "out-of-range")):
                made["queries"][1].update({**killed, **wrong})
                with self.assertRaisesRegex(ValueError, said):
                    make(made)

    def test_a_request_the_engine_gave_up_before_the_rules_deadline_is_told_in_the_records_words(self):
        made = record(100.0, {"passed": 12, "timeout": 1}, 1.0, 1.0)
        made["queries"][1].update(refused_itself=1, reason="one request was refused by the engine after 30.8 s, a limit of its own")
        engine = importer.engine_block("madeup", made, "", ROWS, OPERATIONS)
        self.assertEqual([(f["failed"], f["refused_itself"]) for f in engine["failed"]], [("timeout", 1)])
        self.assertTrue(importer.became(engine, engine["operations"][1])[1].endswith("One request was refused by the engine after 30.8 s, a limit of its own."))
        for wrong in ({"refused_itself": 2}, {"reason": ""}):
            held = {**made, "queries": [made["queries"][0], {**made["queries"][1], **wrong}, *made["queries"][2:]]}
            with self.assertRaisesRegex(ValueError, "does not say how often and how"):
                importer.engine_block("madeup", held, "", ROWS, OPERATIONS)

    def test_requests_that_ended_in_several_ways_are_named_by_one(self):
        made = block(100.0, {"passed": 17, "wrong_answer": 1}, {"passed": 9, "failed": 8, "wrong_answer": 1}, {"refused": 2, "passed": 16})
        self.assertEqual([(f["failed"], f["answers_equal"], f["requests"]) for f in made["failed"]],
                         [("wrong_answer", 17, 18), ("wrong_answer", 9, 18), ("refused", 16, 18)])
        self.assertEqual([f["failed"] for f in second_block(100.0, {"passed": 17, "wrong_answer": 1}, 1.0, 1.0)["failed"]], ["wrong_answer"])

    def test_an_ending_it_does_not_know_is_refused(self):
        for made in (block, second_block):
            with self.assertRaisesRegex(ValueError, "ended in a way"):
                made(100.0, "answered", 1.0, 1.0)
            with self.assertRaisesRegex(ValueError, "ended in a way"):
                made(100.0, {"passed": 18}, 1.0, 1.0)


class TheRegion(unittest.TestCase):
    def test_it_is_the_settings_files_or_the_records_own_where_that_file_lacks_it(self):
        made = lambda environment, **said: importer.engine_block("madeup", {**record(1.0, 1.0, 1.0, 1.0), **said}, environment, ROWS, OPERATIONS)["region"]
        self.assertIsNone(made(""))
        self.assertEqual(made("AWS_REGION=eu-west-9\n"), "eu-west-9")
        self.assertEqual(made("", region="eu-west-9"), "eu-west-9")
        for environment, said in (("AWS_REGION=eu-west-9\n", "us-east-9"), ("", "somewhere")):
            with self.assertRaisesRegex(ValueError, "names the region"):
                made(environment, region=said)


class AnEngineThatFailsAll(unittest.TestCase):
    def test_it_keeps_its_load_and_has_no_mean(self):
        made = block(*["timeout"] * 4)
        self.assertEqual(made["latency"], {"questions": 0, "cold_ms": None, "warm_ms": None})
        self.assertIsNone(made["object_reads"])
        self.assertEqual(len(made["failed"]), 4)
        self.assertEqual((made["load"]["seconds"], made["stored"]["bytes"]), (1000.0, 5000))

    def test_so_does_one_that_is_known_to_ask_nothing_of_the_store_when_warm(self):
        # What the page says of such an engine's warm requests cannot be checked where none was answered.
        made = block("timeout", "timeout", "timeout", "unsupported", key="opensearch", engine="OpenSearch 1.0")
        self.assertEqual(made["latency"]["questions"], 0)
        with self.assertRaisesRegex(ValueError, "warm requests ask something of the store"):
            block(1.0, "timeout", "timeout", "unsupported", key="opensearch", engine="OpenSearch 1.0")
        self.assertFalse(second_block(*["timeout"] * 4, key="opensearch", engine="OpenSearch 1.0")["warm_from_local_disk"])

    def test_the_second_set_too(self):
        made = second_block(*["timeout"] * 4)
        self.assertEqual(made["latency"], {"questions": 0, "cold_ms": None, "warm_ms": None})
        self.assertEqual(made["families"]["count"], {"questions": 0, "of": 2, "cold_ms": None, "warm_ms": None})
        self.assertIsNone(made["object_reads"])

    def test_a_record_that_asked_nothing_is_no_record_of_a_run(self):
        for made in (block, second_block):
            with self.assertRaisesRegex(ValueError, "no (operation|question) that was asked|holds no"):
                made(*["unsupported"] * 4)

    def test_a_question_not_asked_must_say_why(self):
        made = record(100.0, "timeout", "timeout", "unsupported")
        del made["queries"][3]["reason"]
        with self.assertRaisesRegex(ValueError, "does not say why"):
            importer.engine_block("madeup", made, "", ROWS, OPERATIONS)


class AnEngineWhoseLoadDidNotComplete(unittest.TestCase):
    def test_it_has_its_attempts_and_no_figure(self):
        made = unloaded_block()
        self.assertFalse(importer.loaded(made))
        self.assertEqual(set(made["load"]), {"completed", "attempts", "input"})
        self.assertEqual([made[name] for name in ("stored", "latency", "object_reads", "checked", "failed")], [None, None, None, None, []])
        self.assertEqual({(q["asked"], q["reason"]) for q in made["operations"]}, {(False, "no table: the load did not complete")})
        first, second = made["load"]["attempts"]
        self.assertEqual(first, {"attempt": 1, "memory_limit": "48GB", "memory_limit_is": "the published setting, as before", "seconds": 4093,
                                 "into": "final merge", "corpus_share_read": 0.66, "temporary_file_bytes": 3675848118272,
                                 "ended_by": "the engine's own error", "ended_in_its_own_words": "Out of room: 5 of 5 used"})
        self.assertEqual(unloaded_block(load={"merge_temporary_directory": "a disk added for the load"})["load"]["temporary_directory"], "a disk added for the load")
        # What the record does not hold of an attempt is left out, not written as nothing or nought.
        self.assertEqual(set(second), {"attempt", "ended_by", "ended_in_its_own_words"})

    def test_a_record_that_hides_how_it_ended_is_refused(self):
        for changes, said in (
                ({"attempts": []}, "does not say how any attempt"),
                ({"attempts": [{"attempt": 1, "ended_by": "an error"}]}, "does not say how it ended"),
                ({"attempts": [{"attempt": 1, "ended_by": " ", "ended_in_its_own_words": "x"}]}, "does not say how it ended"),
                ({"load": {"completed": True}}, "does not say so of the load"),
                ({"load": {"completed": "no"}}, "is not yes or no"),
                ({"load": {"rows_per_second": 5.0}}, "its record gives rows_per_second"),
                ({"load": {"live_bytes": 0}}, "its record gives live_bytes"),
                ({"queries": record(1.0, 1.0, 1.0, "timeout")["queries"]}, "questions that were asked"),
                ({"queries": [{**q, "status": "not_asked"} for q in record(1.0, 1.0, 1.0, 1.0)["queries"]]}, "questions that were asked")):
            with self.subTest(said=said, changes=changes), self.assertRaisesRegex(ValueError, said):
                unloaded_block(**changes)

    def test_one_that_claims_neither_is_held_to_a_completed_load(self):
        for left_out in ("visible_seconds", "live_bytes", "rows_per_second"):
            made = record(1.0, 1.0, 1.0, 1.0)
            del made["load"][left_out]
            with self.assertRaisesRegex(ValueError, "its load lacks " + left_out):
                importer.engine_block("madeup", made, "", ROWS, OPERATIONS)
        silent = unloaded_record()
        del silent["load"]["completed"], silent["load"]["status"]
        with self.assertRaisesRegex(ValueError, "its load lacks visible_seconds"):
            importer.engine_block("madeup", silent, "", ROWS, OPERATIONS)

    def test_it_is_in_the_second_set_as_one_that_could_not_be_asked(self):
        made = importer.unloaded_set_block(unloaded_block(), [{"id": ident, "name": name} for ident, name, _ in QUESTIONS])
        self.assertEqual([(q["id"], q["asked"], q["reason"]) for q in made["operations"]],
                         [(ident, False, "no table: the load did not complete") for ident, _, _ in QUESTIONS])
        self.assertIsNone(made["latency"])
        with self.assertRaisesRegex(ValueError, "its load did not complete"):
            importer.set_engine_block("madeup", second_record(1.0, 1.0, 1.0, 1.0), ROWS, QUESTIONS, {**unloaded_block(), "record": "x"}, lambda truth: None)

    def test_the_csv_says_what_became_of_each_question(self):
        engines = [{**unloaded_block(), "id": "never"}, {**block(100.0, "timeout", 1.0, "unsupported"), "id": "some"}]
        questions = [{"id": ident, "name": name, "family": None, "description": name, "sql": "x", "siglake_sql": "x", "siglake": {}} for ident, name in OPERATIONS]
        rows = list(csv.DictReader(io.StringIO(importer.export_csv(questions, engines).decode())))
        self.assertEqual([row["some_lake_trials_status"] for row in rows], ["answered", "failed: deadline", "answered", "not asked"])
        self.assertEqual({row["never_lake_trials_status"] for row in rows}, {"not asked: load did not complete"})
        self.assertEqual({row["never_lake_trials_cold_ms"] for row in rows}, {""})
        self.assertIn("ended 4,093 s into the final merge, with about 66% of the corpus read and 3,675,848,118,272 bytes in temporary files, "
                      "by the engine's own error: \u201cOut of room: 5 of 5 used\u201d. Attempt 2: ended by the engine's own error", rows[0]["never_lake_trials_status_reason"])


ATTEMPT = "attempt-2b-madeup-first-way.json"
SETTINGS = {
    "settings": {"MADEUP_SHARDING": {"earlier": "true", "now": "false"}, "MADEUP_AGE": {"earlier": "336h", "now": "2400h"}},
    "means": "one stream a service", "why": "with the earlier settings the load at this size did not complete",
    "earlier_attempt": ATTEMPT, "earlier_records": {"hard-1b-madeup.json": "2026-01-01", "shaped-1b-madeup.json": "2026-01-01"},
}
OWN = {
    "published_adapter": "the publisher has an adapter for Madeup 0.9, which was not used", "differences": ["Madeup: here 1.0, in the adapter 0.9", "Memory: here 5 GiB, in the adapter no limit."],
    "why": "the adapter does not take this corpus", "means": "the adapter's settings were not measured here",
}
WAIT = {
    "wait_seconds": 360, "wait_ended_utc": "2026-01-02T03:04:05Z", "merge_seconds": 900, "steps_by_hand": ["refresh the index", "take the snapshot."],
    "means": "the load is the adapter's own, step for step", "why": "a shard no longer fits the page cache",
}
MACHINE = {
    "rule_not_kept": "the table was made on a machine with more memory than the test's", "load_machine": "big.large", "load_machine_memory_gib": 256,
    "load_settings_changed": ["memory_limit 192GB (published: 48GB)", "upload limit 800GB"], "asked_on": "test.large", "earlier_attempt": ATTEMPT,
}
DISK = {
    "rule_not_kept": "the test's machine has its own disk and no other", "added_disk": "an added volume of 4 TB", "while_asked": "nothing of it was read while the questions were asked",
    "means": "the time is of a load that had the volume", "why": "the merge does not fit the machine's own disk",
}
COUNT = {"rows_sent": ROWS, "rows_counted": ROWS - 3, "counted_how": "asked for in 12 pieces that share no row", "explained": False, "why": "the three rows were not looked for."}
APART = {
    "apart_from": "its adapter's", "settings": {"Memory": {"there": "no limit", "here": "5 GiB"}, "MADEUP_WAIT": {"there": "360", "here": "900"}},
    "means": "the figures are of these settings", "why": "the adapter gives up after its wait",
}
MARKS = {"settings_apart": APART, "settings_changed": SETTINGS, "own_configuration": OWN, "adapter_wait_not_kept": WAIT, "load_machine_changed": MACHINE, "load_disk_added": DISK, "count_not_equal": COUNT}


def attempt_files(name=ATTEMPT, **changes):
    return {name: json.dumps(unloaded_record(**changes)).encode()}


def marked_block(files=None, how=(1.0, 1.0, 1.0, "timeout"), **marks):
    return importer.engine_block("madeup", {**record(*how), **marks}, "", ROWS, OPERATIONS, attempt_files() if files is None else files)


def without(held, name):
    return {key: value for key, value in held.items() if key != name}


class AMarkedRecord(unittest.TestCase):
    def test_a_record_without_a_mark_says_nothing_of_marks(self):
        self.assertNotIn("marks", block(1.0, 1.0, 1.0, 1.0))
        self.assertNotIn("marks", second_block(1.0, 1.0, 1.0, 1.0))

    def test_each_kind_is_imported_with_its_line_what_differed_and_how_to_read_it(self):
        for kind, held in MARKS.items():
            with self.subTest(kind=kind):
                made = marked_block(**{kind: held})
                mark, = made["marks"]
                self.assertEqual((mark["kind"], mark["stated"], mark["load_ranked"]), (kind, held, kind not in ("load_machine_changed", "load_disk_added")))
                # It is one record, of its engine's own name, with its figures.
                self.assertEqual((made["id"], made["label"], made["load"]["seconds"], made["latency"]["questions"]), ("madeup", "Madeup", 1000.0, 3))
                self.assertEqual(mark["text"], mark["line"][0].upper() + mark["line"][1:] + ". " + " ".join([*mark["differs"], *([mark["means"]] if kind == "settings_apart" else []), mark["reading"]]))

    def test_changed_settings_say_what_each_was_and_is_and_are_ranked(self):
        mark, = marked_block(settings_changed=SETTINGS)["marks"]
        self.assertEqual(mark["line"], "two settings differ from its first configuration")
        self.assertEqual(mark["differs"], ["MADEUP_SHARDING: earlier true, now false.", "MADEUP_AGE: earlier 336h, now 2400h.",
                                           "Its records with the earlier settings: hard-1b-madeup.json of 2026-01-01, shaped-1b-madeup.json of 2026-01-01."])
        self.assertEqual((mark["why"], mark["means"]), ("With the earlier settings the load at this size did not complete.", "One stream a service."))
        self.assertIn("are ranked by the rule of every engine here", mark["reading"])
        one, = marked_block(settings_changed={**SETTINGS, "settings": {"MADEUP_AGE": {"earlier": "336h", "now": "2400h"}}})["marks"]
        self.assertEqual(one["line"], "one setting differs from its first configuration")

    def test_a_configuration_of_our_own_names_the_published_one_and_every_difference(self):
        mark, = marked_block(own_configuration=OWN)["marks"]
        self.assertEqual(mark["line"], "its configuration is Lake Trials' own, and the published one was not used")
        self.assertEqual(mark["differs"], ["The publisher has an adapter for Madeup 0.9, which was not used.",
                                           "Madeup: here 1.0, in the adapter 0.9; Memory: here 5 GiB, in the adapter no limit."])
        self.assertIn("say nothing of the published one", mark["reading"])

    def test_a_wait_that_was_not_kept_says_how_long_it_was_and_what_was_run_after_it(self):
        mark, = marked_block(adapter_wait_not_kept=WAIT)["marks"]
        self.assertEqual(mark["line"], "its load's merge took longer than the 0.1 hours its adapter waits, and its last steps were run by a script of ours, line by line as the adapter has them")
        self.assertEqual(mark["differs"], ["Its adapter waits 360 s (0.1 hours) for the merge of its load. The wait ended at 2026-01-02 03:04:05 UTC, and the merge took 900 s (0.2 hours).",
                                           "Run once the merge had ended by a script of ours, line by line as the adapter has them: refresh the index; take the snapshot."])
        self.assertIn("Its load time is the whole of the load", mark["reading"])
        self.assertNotIn("earlier_attempt", mark)

    def test_a_load_on_another_machine_is_not_ranked_and_says_so(self):
        mark, = marked_block(load_machine_changed=MACHINE)["marks"]
        self.assertFalse(mark["load_ranked"])
        self.assertEqual(mark["load_machine"], "one big.large with 256 GiB of memory")
        self.assertEqual(mark["differs"], ["The table was made on a machine with more memory than the test's.", "The load ran on one big.large with 256 GiB of memory.",
                                           "Changed for the load: memory_limit 192GB (published: 48GB); upload limit 800GB."])
        self.assertEqual(mark["why"], "On the test's own machine, one test.large, its load did not complete.")
        # The load's time and rates and no more: what it stored is ranked, and no word of the mark says otherwise.
        self.assertEqual(mark["line"], "its table was made on a larger machine than the test's, so its load is not ranked")
        self.assertIn("Its load time and its rates are shown and not ranked, and nothing is compared with them. Its stored size is ranked as every engine's is", mark["reading"])

    def test_a_load_with_a_disk_added_is_not_ranked_and_no_other_mark_of_the_record_says_it_is(self):
        mark, = marked_block(load_disk_added=DISK)["marks"]
        self.assertEqual((mark["load_ranked"], mark["load_machine"]), (False, "one test.large with an added volume of 4 TB"))
        self.assertEqual(mark["line"], "its table was made with a disk added to the test's machine, so its load is not ranked")
        self.assertEqual(mark["differs"], ["The test's machine has its own disk and no other.", "The load ran on one test.large with an added volume of 4 TB.", "Nothing of it was read while the questions were asked."])
        self.assertIn("Its load time and its rates are shown and not ranked", mark["reading"])
        three = marked_block(settings_apart=APART, adapter_wait_not_kept=WAIT, load_disk_added=DISK, count_not_equal=COUNT)["marks"]
        self.assertEqual([(mark["kind"], mark["load_ranked"], "load_machine" in mark) for mark in three],
                         [("settings_apart", False, False), ("adapter_wait_not_kept", False, False), ("load_disk_added", False, True), ("count_not_equal", False, False)])
        for mark in three:
            self.assertNotIn("Its load, its stored size and its questions are ranked", mark["reading"])
            self.assertEqual("and its load is not, as another of its marks says" in mark["reading"], mark["kind"] != "load_disk_added")

    def test_a_count_that_is_not_equal_is_said_with_both_numbers_and_why_or_that_it_is_not_explained(self):
        mark, = marked_block(count_not_equal=COUNT)["marks"]
        self.assertEqual(mark["line"], f"it failed the check of its row count, 3 short of the {ROWS:,} it was sent, which is not explained")
        self.assertEqual(mark["differs"], [f"It was sent {ROWS:,} rows and accepted every one, and its own count of them is {ROWS - 3:,}.", "Asked for in 12 pieces that share no row."])
        self.assertEqual(mark["why"], "Not explained. The three rows were not looked for.")
        self.assertIn("does not count every row it was sent", mark["reading"])
        over, = marked_block(count_not_equal={**COUNT, "rows_counted": ROWS + 1200, "explained": True})["marks"]
        self.assertEqual((over["line"], over["why"]), (f"it failed the check of its row count, 1,200 over the {ROWS:,} it was sent", "The three rows were not looked for."))
        part, = marked_block(count_not_equal={**COUNT, "explained": "in part", "why": "one of the three was found."})["marks"]
        self.assertEqual((part["line"], part["why"]), (f"it failed the check of its row count, 3 short of the {ROWS:,} it was sent, which is explained in part",
                                                       "Explained in part. One of the three was found."))
        # It says another thing of a record than changed settings do, and stands beside them.
        self.assertEqual([mark["kind"] for mark in marked_block(settings_changed=SETTINGS, count_not_equal=COUNT)["marks"]], ["settings_changed", "count_not_equal"])

    def test_settings_that_are_not_the_defaults_or_the_adapters_are_named_there_and_here_and_the_load_is_ranked(self):
        apart, = marked_block(settings_apart=APART)["marks"]
        self.assertEqual((apart["line"], apart["load_ranked"], "earlier_attempt" in apart), ("two settings differ from its adapter's", True, False))
        self.assertEqual(apart["differs"], ["Memory: there no limit, here 5 GiB.", "MADEUP_WAIT: there 360, here 900."])

    def test_the_earlier_attempt_is_read_and_says_how_it_ended(self):
        for kind in ("settings_changed", "load_machine_changed"):
            earlier = marked_block(**{kind: MARKS[kind]})["marks"][0]["earlier_attempt"]
            self.assertEqual((earlier["file"], earlier["collected"], earlier["machine"], len(earlier["attempts"])), (ATTEMPT, "2026-01-02", "one test.large", 2))
            self.assertEqual(earlier["attempts"][0]["ended_in_its_own_words"], "Out of room: 5 of 5 used")
        # The settings of a smaller size were changed for what became of a larger one, whose attempt it then names.
        self.assertEqual(marked_block(attempt_files(rows=5), settings_changed=SETTINGS)["marks"][0]["earlier_attempt"]["rows"], 5)

    def test_a_mark_that_is_not_known_or_not_whole_is_refused(self):
        for kind, held in MARKS.items():
            for name in held:
                with self.subTest(kind=kind, left_out=name), self.assertRaisesRegex(ValueError, f"mark {kind} lacks {name}"):
                    marked_block(**{kind: without(held, name)})
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, f"its mark {kind} has more, which this program does not know"):
                marked_block(**{kind: {**held, "more": "x"}})
            with self.assertRaisesRegex(ValueError, f"its mark {kind} does not say what differed"):
                marked_block(**{kind: "it was changed"})
        for unknown in ("setings_changed", "exception"):
            for made in (lambda: marked_block(**{unknown: SETTINGS}),
                         lambda: importer.set_engine_block("madeup", {**second_record(1.0, 1.0, 1.0, 1.0), unknown: SETTINGS}, ROWS, QUESTIONS,
                                                           {**block(1.0, 1.0, 1.0, 1.0), "record": "made-up.json"}, lambda truth: None)):
                with self.assertRaisesRegex(ValueError, f"its record has {unknown}, which this program does not know. The marks a record can have are settings_apart, settings_changed"):
                    made()

    def test_a_field_that_says_nothing_or_something_else_is_refused(self):
        for kind, change, said in (
                ("settings_apart", {"settings": {}}, "names no setting"),
                ("settings_apart", {"settings": {"A": {"here": "x"}}}, "what A is there and what it is here"),
                ("settings_apart", {"settings": {"A": {"there": "x", "here": "x"}}}, "what A is there and what it is here"),
                ("settings_changed", {"settings": {}}, "names no setting"),
                ("settings_changed", {"settings": {"A": {"now": "x"}}}, "what A was earlier and is now"),
                ("settings_changed", {"settings": {"A": {"earlier": "", "now": "x"}}}, "what A was earlier and is now"),
                ("settings_changed", {"settings": {"A": {"earlier": "x", "now": "x"}}}, "A is what it was earlier"),
                ("settings_changed", {"means": " "}, "does not say means in words"),
                ("settings_changed", {"why": None}, "does not say why in words"),
                ("settings_changed", {"earlier_records": "the billion's"}, "records with the earlier settings"),
                ("settings_changed", {"earlier_records": {"hard-1b-other.json": "2026-01-01"}}, "records with the earlier settings"),
                ("own_configuration", {"differences": []}, "names no difference"),
                ("own_configuration", {"published_adapter": ""}, "does not say published_adapter in words"),
                ("adapter_wait_not_kept", {"wait_seconds": "a day"}, "the adapter's wait"),
                ("adapter_wait_not_kept", {"wait_ended_utc": "yesterday"}, "when the wait ended"),
                ("adapter_wait_not_kept", {"steps_by_hand": []}, "names no step"),
                ("adapter_wait_not_kept", {"steps_by_hand": "all of them"}, "as a list of lines"),
                ("load_machine_changed", {"rule_not_kept": ""}, "does not say rule_not_kept in words"),
                ("load_machine_changed", {"load_machine": "a big one"}, "does not name the machine"),
                ("load_machine_changed", {"load_machine_memory_gib": 0}, "memory of the load's machine"),
                ("load_machine_changed", {"load_settings_changed": "the limit"}, "as a list of lines"),
                ("count_not_equal", {"rows_counted": "most"}, "rows counted"),
                ("count_not_equal", {"counted_how": ""}, "does not say counted_how in words"),
                # A word that is none of the three is refused, and is read neither as explained nor as not.
                *(("count_not_equal", {"explained": other}, "does not say whether the difference is explained: true, false or \"in part\", and it has ")
                  for other in ("no", "yes", "partly", "In part", "", None, 0, 1, ["in part"]))):
            with self.subTest(kind=kind, change=change), self.assertRaisesRegex(ValueError, said):
                marked_block(**{kind: {**MARKS[kind], **change}})

    def test_marks_that_contradict_are_refused(self):
        for other in ("settings_changed", "adapter_wait_not_kept", "load_disk_added"):
            with self.assertRaisesRegex(ValueError, "contradict each other"):
                marked_block(load_machine_changed=MACHINE, **{other: MARKS[other]})
        # Changed settings and a wait that was not kept say different things of one record, and both are shown.
        self.assertEqual([mark["kind"] for mark in marked_block(settings_changed=SETTINGS, adapter_wait_not_kept=WAIT)["marks"]], ["settings_changed", "adapter_wait_not_kept"])
        # A mark can also contradict the record it is of.
        for kind, change, said in (("adapter_wait_not_kept", {"merge_seconds": 300}, "its merge ended within it"),
                                   ("adapter_wait_not_kept", {"merge_seconds": 5000}, "longer than the whole load its record states"),
                                   ("load_machine_changed", {"load_machine": "test.large"}, "on another machine than the record's own"),
                                   ("load_machine_changed", {"asked_on": "other.large"}, "on another machine than the record's own"),
                                   ("count_not_equal", {"rows_counted": ROWS}, "says the count is not equal, and it is"),
                                   ("count_not_equal", {"rows_sent": ROWS + 1}, "and its record is of")):
            with self.subTest(kind=kind, change=change), self.assertRaisesRegex(ValueError, said):
                marked_block(**{kind: {**MARKS[kind], **change}})
        with self.assertRaisesRegex(ValueError, "a mark is of a record with a table"):
            unloaded_block(settings_changed=SETTINGS)

    def test_an_earlier_attempt_that_is_not_there_or_is_not_one_is_refused(self):
        for kind in ("settings_changed", "load_machine_changed"):
            held = MARKS[kind]
            for files, change, said in (
                    ({}, {}, f"names the earlier attempt {ATTEMPT}, which is not beside the record"),
                    (None, {"earlier_attempt": "hard-2b-madeup.json"}, "such a file is named attempt-"),
                    (None, {"earlier_attempt": "../attempt-2b-madeup-x.json"}, "such a file is named attempt-"),
                    ({ATTEMPT: json.dumps(record(1.0, 1.0, 1.0, 1.0)).encode()}, {}, "not the record of a load that did not complete"),
                    (attempt_files(engine="Other 1.0"), {}, "does not hold together. madeup: its record's engine field"),
                    (attempt_files(attempts=[]), {}, "does not hold together. madeup: its load did not complete and its record does not say how")):
                with self.subTest(kind=kind, said=said), self.assertRaisesRegex(ValueError, said):
                    marked_block(files, **{kind: {**held, **change}})
        for change in ({"rows": 5}, {"engine": "Madeup 0.9"}, {"machine": "big.large"}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "not of the same engine and rows on the test's own machine"):
                marked_block(attempt_files(**change), load_machine_changed=MACHINE)

    def test_the_second_set_has_the_mark_of_the_table_it_was_asked_of(self):
        base = {**marked_block(load_machine_changed=MACHINE), "record": "made-up.json"}
        ask = lambda **marks: importer.set_engine_block("madeup", {**second_record(1.0, 1.0, 1.0, 1.0), **marks}, ROWS, QUESTIONS, base, lambda truth: None)
        self.assertEqual(ask(load_machine_changed=MACHINE)["marks"], base["marks"])
        for marks in ({}, {"load_machine_changed": {**MACHINE, "load_machine_memory_gib": 128}}, {"settings_changed": SETTINGS}):
            with self.subTest(marks=marks), self.assertRaisesRegex(ValueError, "do not have the same marks"):
                ask(**marks)

    def test_the_csv_says_the_mark_in_its_last_columns(self):
        engines = [{**marked_block(load_machine_changed=MACHINE), "id": "marked-one"}, {**block(1.0, 1.0, 1.0, 1.0), "id": "plain"}]
        questions = [{"id": ident, "name": name, "family": None, "description": name, "sql": "x", "siglake_sql": "x", "siglake": {}} for ident, name in OPERATIONS]
        reader = csv.DictReader(io.StringIO(importer.export_csv(questions, engines).decode()))
        rows = list(reader)
        self.assertEqual(reader.fieldnames[-1], "marked_one_lake_trials_mark")
        self.assertEqual({row["marked_one_lake_trials_mark"] for row in rows}, {engines[0]["marks"][0]["text"]})
        self.assertNotIn("plain_lake_trials_mark", reader.fieldnames)


class TheRecordsDirectory(unittest.TestCase):
    SPEC = {"id": "hard-2b"}

    def read(self, files):
        with tempfile.TemporaryDirectory() as root:
            for name, held in files.items():
                (Path(root) / name).write_text(json.dumps(held))
            return importer.load_records(Path(root), self.SPEC)

    def test_the_attempt_a_mark_names_is_read_beside_its_record_and_is_no_record_of_its_own(self):
        files = {"hard-2b-madeup.json": {**record(1.0, 1.0, 1.0, 1.0), "load_machine_changed": MACHINE}, ATTEMPT: unloaded_record(), "attempt-2b-madeup-other.json": unloaded_record()}
        raw, records, _ = self.read(files)
        self.assertEqual((list(records), sorted(raw)), (["madeup"], [ATTEMPT, "hard-2b-madeup.json"]))
        held, environment = records["madeup"]
        self.assertEqual(importer.engine_block("madeup", held, environment, ROWS, OPERATIONS, raw)["marks"][0]["earlier_attempt"]["file"], ATTEMPT)
        # Where the file is not there, reading goes on and the record is refused by name.
        raw, records, _ = self.read(without(files, ATTEMPT))
        with self.assertRaisesRegex(ValueError, "which is not beside the record"):
            importer.engine_block("madeup", *records["madeup"], ROWS, OPERATIONS, raw)

    def test_a_second_record_of_an_engine_at_a_size_is_refused(self):
        with self.assertRaisesRegex(ValueError, "hard-2b-madeup-again.json: its name is not hard-2b and one engine's. An engine has one record at a size"):
            self.read({"hard-2b-madeup.json": unloaded_record(), "hard-2b-madeup-again.json": record(1.0, 1.0, 1.0, 1.0)})

    def test_a_file_kept_beside_siglakes_own_record_is_passed_over_and_one_beside_anothers_is_refused(self):
        _, records, said = self.read({"hard-2b-madeup.json": unloaded_record(), "hard-2b-siglake.another-way.load-client.json": {}})
        self.assertEqual((list(records), said), (["madeup"], []))
        with self.assertRaisesRegex(ValueError, "hard-2b-madeup.another-way.json: its name is not hard-2b and one engine's"):
            self.read({"hard-2b-madeup.json": unloaded_record(), "hard-2b-madeup.another-way.json": {}})


class ARunOfOursBesideThePublishedField(unittest.TestCase):
    """trials/records/hippodrome-1b-<engine>.json, the reduced record of our own rounds."""
    SPEC = {"id": "hippodrome-9b"}
    FIELD = {"cohort": {"rows": 1000, "uncompressed_bytes": 5_000_000},
             "cost_model": {"node_hour": 3.6, "vcpus": 4, "decimal_gb_month": 0.02, "thousand_gets": 0.0004}}
    QUESTIONS = [{"id": "Q01", "description": "a count"}, {"id": "Q02", "description": "another"}]

    def reduced(self, **changes):
        queries = {ident: {"cold_ms": cold, "hot_ms": cold / 2, "cold_cpu_seconds": 1.0, "hot_cpu_seconds": 0.5, "cold_gets": 10, "cold_bytes": 1000, "hot_gets": 4, "hot_bytes": 400}
                   for ident, cold in (("Q01", 100.0), ("Q02", 400.0))}
        return {"source": "a made-up run", "engine": "Quickwit 9.9", "version": "9.9", "date": "2026-01-02", "machine": "test.large", "region": "eu-west-9", "rows": 1000, "rounds": 3, "rule": "a rule",
                "load": {"seconds": 13.0, "engine_cpu_seconds": 40.0, "client_cpu_seconds": 5.0, "phases": {"ingest": 9.0, "merge_after": 1.0, "check": 3.0}}, "stored": {"bytes": 2_000_000, "units": {"count": 3, "unit": "splits"}},
                "cold_ms": 200.0, "hot_ms": 100.0, "cold_cpu_seconds": 2.0, "hot_cpu_seconds": 1.0, "cold_gets": 20, "cold_bytes": 2000, "hot_gets": 8, "hot_bytes": 800,
                "checked": {"queries": 2, "right": 2, "answers": 6, "equal": 6, "reference": "made up", "reference_sha256": "0" * 64, "differ": {}}, "notes": ["A note."], "queries": queries, **changes}

    def read(self, held, name="hippodrome-9b-quickwit.json"):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / name).write_text(json.dumps(held))
            (Path(root) / "hippodrome-9b-quickwit-round-1.json").write_text("{}")
            return importer.field_runs(Path(root), self.SPEC, self.FIELD, self.QUESTIONS)

    def test_it_is_in_the_fields_terms_and_by_its_cost_formulas_and_a_rounds_file_is_no_record(self):
        found, raw = self.read(self.reduced())
        self.assertEqual((len(found), list(raw)), (1, ["hippodrome-9b-quickwit.json"]))
        ours = found[0]
        self.assertEqual((ours["id"], ours["label"], ours["engine"], ours["version"]), ("quickwit-oss", "Quickwit", "Quickwit 9.9", "9.9"))
        self.assertEqual((ours["throughput"], ours["live_files"], ours["attempts"], ours["qualified"]), (100.0, 3, 18, 2))
        # Thirteen seconds recorded, three of them the wait that proves its merges have ended.
        self.assertEqual((ours["load_wall"], ours["load_wall_recorded"], ours["settle_check"]), (10.0, 13.0, 3.0))
        self.assertAlmostEqual(ours["ingest_cost"], 40 / 3600 / 4 * 3.6)
        self.assertAlmostEqual(ours["node_cost"], 10 / 3600 * 3.6)
        self.assertAlmostEqual(ours["search_cost"], 250 * 3.6 / 3600 + 10 * 0.0004)
        self.assertAlmostEqual(ours["hot_cost"], 125 * 3.6 / 3600 + 4 * 0.0004)
        self.assertEqual(ours["checked"], {"queries": 2, "right": 2, "answers": 6, "equal": 6, "reference": "made up"})

    def one_wrong(self, **changes):
        """The same with one of Q01's three answers another than the reference's: the means and the sums are over Q02 alone."""
        whole = self.reduced()
        queries = {**whole["queries"], "Q01": {**whole["queries"]["Q01"], "failed": "wrong_answer", "compared": 3, "compared_equal": 2}}
        return {**whole, "queries": queries, "checked": {**whole["checked"], "right": 1, "equal": 5, "differ": {"Q01": ["13 where the reference has 12", None, None]}},
                **{key: queries["Q02"][key] for key in queries["Q02"]}, **changes}

    def test_a_query_with_a_wrong_answer_has_no_figure_and_the_run_no_mean_over_them_all(self):
        ours = self.read(self.one_wrong())[0][0]
        self.assertEqual(ours["failed"], [{"id": "Q01", "name": "a count", "failed": "wrong_answer", "compared": 3, "compared_equal": 2}])
        self.assertEqual(ours["queries"]["Q01"], {"failed": "wrong_answer", "compared": 3, "compared_equal": 2})
        self.assertEqual([ours[key] for key in ("cold_ms", "hot_ms", "cold_gets", "hot_bytes", "search_cost", "hot_cost")], [None] * 6)
        self.assertEqual((ours["part"]["questions"], ours["part"]["cold_ms"], ours["part"]["cold_gets"], ours["qualified"]), (1, 400.0, 10, 1))
        # What the load and the table are does not turn on an answer.
        self.assertEqual((ours["load_wall"], ours["live_bytes"]), (10.0, 2_000_000))
        self.assertNotIn("part", self.read(self.reduced())[0][0])

    def test_its_mark_is_read_as_a_hard_tests_is(self):
        mark, = self.read(self.reduced(settings_apart=APART))[0][0]["marks"]
        self.assertEqual((mark["kind"], mark["line"]), ("settings_apart", "two settings differ from its adapter's"))
        with self.assertRaisesRegex(ValueError, "mark settings_apart lacks why"):
            self.read(self.reduced(settings_apart=without(APART, "why")))

    def test_an_account_of_its_answers_or_a_figure_that_does_not_follow_is_refused(self):
        wrong, unsaid = self.one_wrong(), self.reduced()["queries"]
        for changes, said in (({"checked": wrong["checked"]}, "the queries it calls failed are not those with another answer"),
                              ({**wrong, "queries": unsaid}, "the queries it calls failed are not those with another answer"),
                              ({**wrong, "checked": {**wrong["checked"], "equal": 6}}, "its counts of right answers do not follow"),
                              ({**wrong, "checked": {**wrong["checked"], "right": 2}}, "its counts of right answers do not follow"),
                              ({**wrong, "queries": {**wrong["queries"], "Q01": {**wrong["queries"]["Q01"], "compared_equal": 1}}}, "its count of right answers is not that of its verdicts"),
                              ({**wrong, "cold_ms": 200.0}, "hippodrome-9b-quickwit.json cold"), ({"cold_ms": 150.0}, "hippodrome-9b-quickwit.json cold"), ({"cold_gets": 21}, "cold gets"),
                              ({"rows": 999}, "do not hold together"), ({"engine": "Datadog BYOC 9.9"}, "the figures of Datadog BYOC are its publisher's"), ({"aside": 1}, "its keys are not those"),
                              ({"queries": {"Q01": self.reduced()["queries"]["Q01"]}}, "its queries are not the test's")):
            with self.assertRaisesRegex(ValueError, said):
                self.read(self.reduced(**changes))


class TheReleasesOwnLoad(unittest.TestCase):
    """Made-up rows of the dataset: a billion rows, whose merges of rows just written ended after 188.67134 seconds."""

    def loaded(self, settled, **changes):
        rows, merged, per_row = 1_000_000_000, 5_300_222, 429.7
        mib = lambda rate: round(rate * per_row / (1 << 20))
        return importer.siglake_block({
            "rows": rows, "measured": "2 January, release 1.0.1", "input_bytes_per_row": per_row, "turns": 6,
            "rows_per_s": 5_570_516, "mib_per_s": mib(5_570_516), "merged_rows_per_s": merged, "merged_mib_per_s": mib(merged),
            "settled_seconds": settled, "settled_rows_per_s": round(rows / settled), "settled_cpu_s": 2821,
            "stored_bytes_per_row": 33.7, "data_bytes_per_row": 25.0, "index_bytes_per_row": 8.7, "files": 101, "duckdb_rows": rows,
            "questions": 57, "matching": 57, "cold_ms": 129.3, "warm_ms": 63.7, "cached_ms": 20.1,
            "old_merges_at_work": 0, "rows_at_work": 0, "rows_due": 0, **changes,
        }, ("Siglake 1.0", ""), None, at_rest=True)["load"]

    def test_the_last_merge_can_be_one_of_the_rows_just_written(self):
        # The dataset rounds the time at rest to a thousandth, here to below the rows over the merged rate, which is the same moment.
        load = self.loaded(188.671, settled_rows_per_s=5_300_222)
        self.assertGreater(load["merges_due"]["seconds"], load["seconds"])
        self.assertAlmostEqual(load["merges_due"]["seconds"], load["seconds"], places=3)
        self.assertEqual((load["until"], load["rows_per_s"]), (importer.AT_REST, 5_300_222))

    def test_a_table_at_rest_before_that_is_refused(self):
        for settled in (188.670, 188.0, 180.0):
            with self.assertRaisesRegex(ValueError, "the table was at rest before the time the load is given"):
                self.loaded(settled)
        self.assertEqual(self.loaded(213.063)["seconds"], 213.063)


class WhatIsSaidBesideItsFigures(unittest.TestCase):
    """Made-up notes on the release's figures, as trials/records/siglake-notes.json holds them."""

    def read(self, notes, test="hard-1b"):
        with tempfile.TemporaryDirectory() as root:
            if notes is not None:
                (Path(root) / importer.SIGLAKE_NOTES).write_text(json.dumps({"notes": notes}))
            return importer.siglake_notes(Path(root), next(spec for spec in importer.TESTS if spec["id"] == test))

    def test_each_set_has_its_own_and_the_load_is_of_the_first(self):
        note = {"line": "a made-up line", "text": "A made-up text."}
        held = {"hard-1b": {"load": note, "warm": note}, "shaped-1b": {"cold": note}}
        first, second, contents = self.read(held)
        self.assertEqual((first, second, json.loads(contents)), (held["hard-1b"], held["shaped-1b"], {"notes": held}))
        self.assertEqual(self.read(held, "hard-10b"), ({}, {}, None))
        self.assertEqual((self.read({"hippodrome-1b": {"load": note}}, "hippodrome-1b")[:2], self.read(None)), (({"load": note}, {}), ({}, {}, None)))

    def test_a_note_that_is_of_no_figure_or_is_not_whole_is_refused(self):
        note = {"line": "a made-up line", "text": "A made-up text."}
        for held, said in (({"hard-9b": {"load": note}}, "hard-9b is no set of a test here"), ({"shaped-1b": {"load": note}}, "shaped-1b has a note of load, which is no figure of it"),
                           ({"hard-1b": {"cached": note}}, "a note of cached"), ({"hard-1b": {"cold": {"line": "a line"}}}, "is not a line and a text"),
                           ({"hard-1b": {"cold": {**note, "text": " "}}}, "is not a line and a text"), ({"hard-1b": {"cold": {**note, "line": "A line."}}}, "full stop"),
                           ({"hard-1b": {"cold": {**note, "text": "No end"}}}, "full stop")):
            with self.assertRaisesRegex(ValueError, said):
                self.read(held)


class TheTrackedFiles(unittest.TestCase):
    def test_a_published_load_does_not_count_the_wait_that_proves_its_merges_have_ended(self):
        field = json.loads((ROOT / "site/data/published-field.json").read_text())
        for key, engine in field["engines"].items():
            self.assertAlmostEqual(engine["load_wall"], engine["load_wall_recorded"] - engine["settle_check"], places=3, msg=key)
            self.assertAlmostEqual(engine["throughput"], engine["rows"] / engine["load_wall"], msg=key)
            self.assertAlmostEqual(engine["node_cost"], engine["load_wall"] / 3600 * field["cost_model"]["node_hour"], msg=key)
        waited = {key: engine["load_wall_recorded"] for key, engine in field["engines"].items() if engine["settle_check"]}
        self.assertEqual({engine["settle_check"] for engine in field["engines"].values()}, {0, 180.0})
        self.assertEqual(sorted(waited), ["clickhouse", "quickwit"])
        # Each engine's load ends at a moment of its own, and the page's words are the files' figures.
        self.assertTrue(all(engine["load_until"] for engine in field["engines"].values()))
        page, shown = " ".join((ROOT / "site/index.html").read_text().split()), {key: engine["load_wall"] for key, engine in field["engines"].items()}
        self.assertIn(f"{shown['quickwit']:,.1f} seconds are shown for Datadog BYOC and {shown['clickhouse']:,.1f} for ClickHouse. "
                      f"The publisher's table gives {waited['quickwit']:,.0f} s and {waited['clickhouse']:,.0f} s with it.", page)

    def test_siglakes_load_ends_at_rest_beside_the_published_field_and_says_both_ends_on_a_hard_test(self):
        page, loads = " ".join((ROOT / "site/index.html").read_text().split()), {}
        for test in json.loads((ROOT / "site/data/runs.json").read_text())["tests"]:
            data = json.loads((ROOT / "site" / test["data"]).read_text())
            load = loads[test["id"]] = data["siglake"]["load"]
            self.assertAlmostEqual(load["rows_per_s"] * load["seconds"] / test["rows"], 1, places=5)
            self.assertAlmostEqual(load["rows_per_s"] * data["input_bytes_per_row"] / (1 << 20), load["mib_per_s"], delta=1)
        shown, one, ten = loads["hippodrome-1b"], loads["hard-1b"], loads["hard-10b"]
        self.assertEqual(shown["until"], importer.AT_REST)
        # Its last merge was one of rows just written. The two are one moment, of which the dataset rounds the first to a thousandth, or apart by the server's wait for a quiet table and that merge.
        waited = json.loads((REPO / "trials/records" / importer.SIGLAKE_NOTES).read_text())["shown"]["hippodrome-1b"]["load"]["last_merge_waited_ms"] / 1000
        self.assertGreaterEqual(shown["seconds"] - shown["merges_due"]["seconds"], waited - 0.0005)
        self.assertLess(shown["seconds"] - shown["merges_due"]["seconds"], waited + 3 if waited else 0.0005)
        for load in (one, ten):
            self.assertEqual(load["until"], importer.NEW_ROWS_MERGED)
            self.assertGreater(load["at_rest"]["seconds"], load["seconds"])
        # The merges after the time shown, by the server's statistics, and not its count over the whole load, which was 203 of older files.
        self.assertEqual(ten["after"], {"merges": 835 - 681, "old_merges": 203 - 163, "folds": 31, "fold_rows": 348_339_558})
        self.assertEqual(one["after"], {"merges": 2, "old_merges": 5, "folds": 0, "fold_rows": 0})
        self.assertEqual([load["engine_cpu_seconds"] for load in (shown, one, ten)], [2772, 5581, 58723], "the server's CPU to the table at rest")
        # What was at work and due at the time shown, by the same statistics, and how long each engine's work went on after its time.
        self.assertEqual(ten["left"], {"old_merges_at_work": 4, "rows_at_work": 184_920_716, "rows_due": 2_017_918_848})
        self.assertEqual(one["left"], {"old_merges_at_work": 4, "rows_at_work": 190_069_656, "rows_due": 45_765_039})
        # The page draws those from the files, a test at a time: page.test.mjs holds what it says of them.
        definitions = (REPO / "web/definitions.json").read_text()
        for engine, ten_billion, billion in (("quickwit", "ended {} seconds later at ten billion and {} at a billion;", "ended {} seconds later at a billion rows and {} at ten;"),
                                             ("clickhouse", "ended {} seconds later and {};", "ended {} seconds later and {};"), ("loki", "changed {} seconds later and {}.", "changed {} seconds later and {}.")):
            went_on = []
            for size in ("10b", "1b"):
                load = json.loads((REPO / f"trials/records/hard-{size}-{engine}.json").read_text())["load"]
                went_on.append(f"{load['settled_seconds'] - load['quiet_seconds'] - load['visible_seconds']:,.0f}")
            self.assertIn(ten_billion.format(*went_on), page)
            self.assertIn(billion.format(*reversed(went_on)), definitions)
        # The table at rest, one measure on every test.
        self.assertIn(f"after its last merge of any kind, {shown['seconds']:,.1f} seconds after the first request", page)
        self.assertIn(f"{one['seconds']:,.1f} seconds at a billion rows, with the table at rest at {one['at_rest']['seconds']:,.1f}, and "
                      f"{ten['seconds']:,.1f} at ten billion, with the table at rest at {ten['at_rest']['seconds']:,.1f}.", page)

    def test_siglakes_server_ran_on_its_defaults_and_no_file_marks_it(self):
        page = " ".join((ROOT / "site/index.html").read_text().split())
        self.assertIn("The server ran on the release's own defaults, and so did the reader of the fully cached figure.", page)
        self.assertIn("Siglake's own records, which are of its defaults, carry none.", page)
        for stem in ("hippodrome-1b", "hard-1b", "hard-10b"):
            server, = re.findall(r"^SERVER=(.*)$", (REPO / "trials/records" / f"{stem}-siglake.environment.txt").read_text(), re.M)
            self.assertEqual(re.findall(r"--([a-z-]+)", server), ["sink", "wal-dir", "scratch-dir"])
        for name in ("hippodrome-1b-records.csv", "hard-logs-1b-records.csv", "hard-logs-10b-records.csv"):
            with open(REPO / "web/site/data" / name, encoding="utf-8", newline="") as handle:
                self.assertEqual([row["mark"] for row in csv.DictReader(handle) if row["engine"] == "siglake"], [""], name)

    def test_what_is_said_of_the_earlier_records_is_what_the_two_sets_of_records_hold(self):
        trials = REPO / "trials/records"
        held = json.loads((trials / importer.SIGLAKE_NOTES).read_text())
        first, earlier, shown, repeat, notes = (held[key] for key in ("first", "earlier", "shown", "repeat", "notes"))
        data = {test["id"]: json.loads((ROOT / "site" / test["data"]).read_text()) for test in json.loads((ROOT / "site/data/runs.json").read_text())["tests"]}
        sets = {**data, "shaped-1b": data["hard-1b"]["sets"][1], "shaped-10b": data["hard-10b"]["sets"][1]}
        now = {name: of["siglake"] for name, of in sets.items()}
        question = {name: {q["id"]: q["siglake"] for q in of["questions"]} for name, of in sets.items()}
        about = {q["id"]: q["description"] for q in sets["shaped-1b"]["questions"]}
        page, readme, trials_readme = (" ".join(path.read_text().split()) for path in (ROOT / "site/index.html", trials / "README.md", REPO / "trials/README.md"))
        tests = json.loads((REPO / "web/definitions.json").read_text())["tests"]
        hippodrome, hard = (" ".join(next(test for test in tests if test["id"] == name)["method"]) for name in ("hippodrome", "hard-logs"))
        ms = lambda value: f"{value:,.1f}"
        day = lambda records: (lambda date: f"{date.day} {date:%B}")(datetime.date.fromisoformat(records["measured"]))
        release, was = shown["release"], f"{day(earlier)}, of release {earlier['release']}"
        self.assertEqual({of["release"] for of in now.values()}, {release})
        self.assertIn(f"Its figures here are of release {release}, run with", page)
        dated = lambda records: f"{day(records)} {records['measured'][:4]}, of release {records['release']}"
        for text, those in ((page, "those"), (hippodrome, "one"), (hard, "those"), (trials_readme, "those"), (readme, "those")):
            self.assertRegex(text, f"Before the records? shown now, (this page|the pages) showed {those} of " + re.escape(dated(earlier)))
        self.assertIn(f"as the asker wrote them on {day(shown)} {shown['measured'][:4]}. The build is release {release} as its release page holds it", readme)
        # How often the rows had been loaded, before the first record and from then to these.
        loaded, since = ([held["loads"][key][name] for name in ("hippodrome-1b", "hard-1b", "hard-10b")] for key in ("before_20_december", "from_then"))
        for text, these, corpus in ((page, "these tests", "hard corpus"), (hippodrome + hard + (REPO / "web/definitions.json").read_text(), "the log tests", "hard log corpus"), (trials_readme, "these tests", "hard corpus")):
            self.assertRegex(text, f"Before 1\\.0\\.1 was first measured on {these}, on 20 December 2026, earlier builds( of the 1\\.0 code)? had loaded Hippodrome's billion rows (at least )?{loaded[0]} times, the {corpus}'s billion (at least )?{loaded[1]} times "
                             f"and its ten billion (at least )?{loaded[2]} times\\. From then until {re.escape(release)} was first measured on them, on {day(shown)}, they were loaded at least {since[0]}, {since[1]} and {since[2]} times more\\.")
        # What was sent: the same file at a billion rows, by its SHA-256 on both days, and at ten billion the same parts, compared before the load.
        settings = {name: dict(line.split("=", 1) for line in (trials / f"{name}-siglake.environment.txt").read_text().splitlines()) for name in data}
        for name, digest in earlier["requests_sha256"].items():
            self.assertRegex(digest, "^[0-9a-f]{64}$")
            self.assertEqual(settings[name]["REQUESTS_FILE"], f"SHA-256 {digest}, the same file as the record of {day(earlier)} 2026 was sent")
        self.assertEqual(sorted(earlier["requests_sha256"]), ["hard-1b", "hippodrome-1b"])
        self.assertRegex(settings["hard-10b"]["REQUESTS_FILE"], f"^[0-9,]+ bytes, made again by siglake prep of release \\S+ \\(\\w+\\) from the Parquet files of the record of {day(earlier)} 2026; its 1,000 parts are the same as "
                         "that record's in rows, OTLP bytes, stored bytes and requests, and were not compared byte for byte$")
        parts = "made again from the same Parquet files by the same program{} their thousand parts are the same as before in rows, bytes and requests, {}not compared byte for byte."
        self.assertIn(f"The requests of the two tests of a billion rows were the same files, by their SHA-256. Those of the ten billion were {parts.format(';', 'and were ')}", page)
        self.assertIn(f"The billion's requests were the same file, by its SHA-256. Those of the ten billion were {parts.format(';', 'and were ')}", hard)
        self.assertIn(f"The requests of both tests of a billion rows were the same files, by their SHA-256; those of the ten billion were {parts.format(', and', '')}", readme)
        longest = max(line["ms"] for name in sets for line in self.lines_of(name)) / 1000
        self.assertIn(f"The longest of them took {longest:.1f} seconds, so no answer turned on it.", page)
        self.assertIn(f"The longest took {longest:.1f} s.", readme)
        # Of the three sets of records the first alone had a setting off its default, by the program that says what one is.
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "hard-1b-siglake.environment.txt").write_text(f"SERVER=siglake ingest --sink made-up --index {first['index']}\n")
            self.assertEqual([mark["kind"] for mark in importer.siglake_marks(Path(root), {"id": "hard-1b"}, first["release"], [])], ["settings_apart"])
        self.assertNotIn("index", earlier)

        # The end of Hippodrome's load, with the server's wait for a quiet table or without it, and both loads until every row was committed.
        new, old, said = shown["hippodrome-1b"]["load"], earlier["hippodrome-1b"]["load"], notes["hippodrome-1b"]["load"]["text"]
        for load in (new, old, shown["hard-1b"]["load"], earlier["hard-1b"]["load"]):
            self.assertAlmostEqual(load["committed"]["seconds"] * load["committed"]["rows_per_s"] / 1e9, 1, places=5)
        # Ten million rows left to merge decide whether the server waits 30 seconds for the table to go quiet, and what is left of the time after the commit is that merge.
        for load, seconds in ((new, now["hippodrome-1b"]["load"]["seconds"]), (old, old["seconds"])):
            wait = load["last_merge_waited_ms"] / 1000
            self.assertEqual(wait, 30 if 0 < load["rows_left_to_merge"] < 10_000_000 else 0)
            self.assertTrue(wait <= seconds - load["committed"]["seconds"] + 0.001 < wait + (3 if wait else 5))
        left = f"{new['rows_left_to_merge'] / 1e6:.1f} million rows were still to be merged" if new["rows_left_to_merge"] else "no rows were still to be merged"
        ends = [f"was committed, at {ms(new['committed']['seconds'])} seconds, {left}, so it had {'that wait, which is in' if new['last_merge_waited_ms'] else 'no such wait.'}",
                f"In the record of {was}, it was {old['rows_left_to_merge'] / 1e6:.1f} million, so that one had none, and ended at {ms(old['seconds'])} seconds. Counted until every row was in the table,",
                f"took {ms(new['committed']['seconds'])} seconds, {new['committed']['rows_per_s']:,} rows a second, and the earlier {ms(old['committed']['seconds'])} and {old['committed']['rows_per_s']:,}."]
        for name, sent_bytes in held["otlp_bytes"].items():
            self.assertAlmostEqual(sent_bytes / data[name]["rows"], data[name]["input_bytes_per_row"], delta=0.0501)
        mib = lambda rate, name="hippodrome-1b": f"{rate * held['otlp_bytes'][name] / data[name]['rows'] / (1 << 20):,.0f} MiB/s"
        # The page has this in the note alone, which it shows whole under its methodology.
        for text in (hippodrome, said):
            for words in ends[:2] + (ends[2:] if text is not said else [f"took {ms(new['committed']['seconds'])} seconds, {new['committed']['rows_per_s']:,} rows a second ({mib(new['committed']['rows_per_s'])}), "
                                     f"and the earlier {ms(old['committed']['seconds'])} and {old['committed']['rows_per_s']:,} ({mib(old['committed']['rows_per_s'])})."]):
                self.assertIn(words, text)
        self.assertEqual("30 seconds of this load's time are the server's wait for a quiet table" in notes["hippodrome-1b"]["load"]["line"], bool(new["last_merge_waited_ms"]))
        self.assertIn(f"that of {day(earlier)} left {old['rows_left_to_merge'] / 1e6:.1f} million and did not. The record shown now left {new['rows_left_to_merge'] / 1e6:.1f} million and {'waited' if new['last_merge_waited_ms'] else 'did not wait'}.", readme)
        again = shown.get("hippodrome-1b.again", [])
        for text in (hippodrome, said, readme):
            self.assertEqual("more in the same way, as" in text, bool(again))
            if again:
                waited = sum(bool(load["last_merge_waited_ms"]) for load in [new, *again])
                self.assertIn(f"at rest at {' and '.join(ms(load['seconds']) for load in again)} seconds, with every row in the table at {' and '.join(ms(load['committed']['seconds']) for load in again)}. "
                              "The wait came in " + ({2: "both", 3: "all three", 4: "all four"}[1 + len(again)] if waited == 1 + len(again) else f"{['none', 'one', 'two', 'three'][waited]} of the {['two', 'three', 'four'][len(again) - 1]}") + " loads.", text)

        # A load that made its requests as it sent them, by the line its client wrote: the release's own where one was made, and 1.0.2's through the adapter.
        adapter = json.loads((trials / "hippodrome-1b-siglake.adapter-run.load-client.json").read_text())
        harness = json.loads((trials / "hippodrome-1b-siglake.adapter-run.load-record.json").read_text())
        same = trials / "hippodrome-1b-siglake.while-sending.load-client.json"
        sent = json.loads(same.read_text()) if same.exists() else adapter
        for load, version in ((sent, release if same.exists() else "1.0.2"), (adapter, "1.0.2")):
            self.assertEqual([load[key] for key in ("mode", "encoding", "connections", "rows", "errors")] + [load["version"].split()[0]], ["convert", "identity", 16, data["hippodrome-1b"]["rows"], 0, version])
            self.assertAlmostEqual(load["otlp_bytes"] / load["rows"], data["hippodrome-1b"]["input_bytes_per_row"], places=1)
        self.assertEqual((harness["engine_version"], harness["date"]), ("1.0.2", "2026-12-26"))
        self.assertGreater(harness["load_time"], adapter["settled_seconds"])
        self.assertIn(f"another load, of {'the same release' if same.exists() else 'release 1.0.2'}, that made its requests as it sent them took {ms(sent['settled_seconds'])} seconds", notes["hippodrome-1b"]["load"]["line"])
        self.assertIn(f"Every row was in the table at {ms(sent['committed_seconds'])} seconds ({sent['committed_rows_per_s']:,.0f} rows a second, {sent['otlp_bytes'] / sent['committed_seconds'] / (1 << 20):,.0f} MiB/s), and the last merge ended at {ms(sent['settled_seconds'])} "
                      f"({sent['settled_rows_per_s']:,.0f} rows a second, {sent['otlp_bytes'] / sent['settled_seconds'] / (1 << 20):,.0f} MiB/s), some 30 seconds of which the server waited", said)
        self.assertIn(f"Its server used {sent['server_cpu_s_settled']:,.0f} seconds of CPU. Five loads of 26 December, all of release 1.0.2", said)
        columns = [adapter] if not same.exists() else [sent, adapter]
        if same.exists():
            self.assertIn("were also loaded with the step in the time, twice: `siglake loadgen --parquet` read the Parquet file and made the requests as it sent them. On 26 December 2026 an adapter for SearchBench that Limnion has prepared made the whole load, of release 1.0.2. "
                          f"On {day(shown)} the same adapter started the server of release {release}, and a script of ours ran that release's client as the adapter runs it.", readme)
            self.assertIn(f"| | The record, {day(shown)} | Made while sending, {day(shown)} | Made while sending, through the adapter, 26 December |", readme)
        for name, own, key, show in (("Every row committed, s", ms(new["committed"]["seconds"]), "committed_seconds", ms), ("Rows/s to there", f"{new['committed']['rows_per_s']:,}", "committed_rows_per_s", "{:,.0f}".format),
                                     ("Last merge ended, s", ms(now["hippodrome-1b"]["load"]["seconds"]), "settled_seconds", ms), ("Rows/s to there", f"{now['hippodrome-1b']['load']['rows_per_s']:,}", "settled_rows_per_s", "{:,.0f}".format),
                                     ("Server's CPU, s", f"{now['hippodrome-1b']['load']['engine_cpu_seconds']:,}", "server_cpu_s_settled", "{:,.0f}".format)):
            self.assertIn(f"| {name} | {own} | " + " | ".join(show(load[key]) for load in columns) + " |", readme)
        self.assertIn(f"| {harness['data_size'] / adapter['rows']:.1f} |", readme)
        # What makes the difference, by the clients' reports of five loads of release 1.0.2 that change one thing at a time.
        with gzip.open(trials / "hippodrome-1b-siglake.five-loads.load-client.jsonl.gz", "rt", encoding="utf-8") as lines:
            loads = [json.loads(line) for line in lines]
        self.assertEqual([(load["version"].split()[0], load["mode"], load["encoding"]) for load in loads],
                         [("1.0.2", "replay", "zstd")] * 2 + [("1.0.2", "replay", "identity"), ("1.0.2", "convert", "identity"), ("1.0.2", "convert", "zstd")])
        for load in loads:
            self.assertEqual([load[key] for key in ("rows", "requests", "otlp_bytes", "connections", "errors", "retries")], [sent[key] for key in ("rows", "requests", "otlp_bytes", "connections", "errors", "retries")])
            self.assertIn(round(load["settled_seconds"] - load["committed_seconds"]), (31, 32))
        at = [load["committed_seconds"] for load in loads]
        self.assertLess(max(at[:2]), old["committed"]["seconds"], "the release is not the cause")
        self.assertEqual([round(at[3] - at[2]), round(at[4] - at[0]), round(at[2] - at[0]), round(at[2] - at[1])], [75, 112, 38, 38])
        self.assertLess(abs(at[3] - at[4]), 2)
        self.assertIn(f"it had every row in the table at {ms(at[0])} and {ms(at[1])} seconds. Sent the same requests not compressed, it had them at {ms(at[2])}. "
                      f"With the requests made as they were sent it took about the same either way, {ms(at[3])} seconds not compressed and {ms(at[4])} compressed. "
                      "So making the requests on the server's machine while sending them costs 75 to 112 seconds, and sending them not compressed costs 38 where they were made beforehand.", said)
        for name, load in zip(("A | made beforehand, zstd", "A again | made beforehand, zstd", "B | made beforehand, not compressed", "C | made while sending, not compressed", "D | made while sending, zstd"), loads):
            self.assertIn(f"| {name} | {ms(load['committed_seconds'])} | {ms(load['settled_seconds'])} |", readme)
        self.assertIn(f"| The record of {day(earlier)}, {earlier['release']} | made beforehand, zstd | {ms(old['committed']['seconds'])} | {ms(old['seconds'])} |", readme)
        self.assertIn(f"The record shown now, sent the same file, had them at {ms(new['committed']['seconds'])} s.", readme)
        for name in ("hippodrome-1b", "hard-1b", "hard-10b"):
            self.assertRegex((trials / f"{name}-siglake.environment.txt").read_text(), r"siglake loadgen .*--payloads \S+\.zstd\.otlp", "requests made before the load")
        self.assertIn("The requests had been made from the test's Parquet files before the load began, and making them is in none of the load times shown.", page)

        # The means at both sizes, beside the earlier record's and, at ten billion rows, those of a second load of its release.
        means = lambda of, name: f"{ms(of[name]['latency']['cold_ms'])} ms cold and {ms(of[name]['latency']['warm_ms'])} warm"
        pair = lambda of, name: f"{ms(of[name]['latency']['cold_ms'])} and {ms(of[name]['latency']['warm_ms'])}"
        for size, opening in (("1b", "t a billion rows the sixteen operations take"), ("10b", "t ten billion rows the sixteen take")):
            for text in (page, hard):
                self.assertIn(f"{opening} {means(now, 'hard-' + size)}, where they took {pair(earlier, 'hard-' + size)}, and the 41 queries take {pair(now, 'shaped-' + size)}, where they took {pair(earlier, 'shaped-' + size)}.", text)
        for name in ("hard-10b", "shaped-10b"):
            lines = samples.figures(samples.read(trials, f"{name}.second-load", question[name]), False)
            self.assertEqual(repeat[name]["latency"], {key: round(importer.geomean([one[key] for one in lines.values()]), 1) for key in ("cold_ms", "warm_ms", "cached_ms")})
        self.assertEqual((repeat["release"], repeat["measured"]), (earlier["release"], earlier["measured"]))
        for text in (page, hard):
            self.assertIn(f"and the second table, a repeat, gave {ms(repeat['hard-10b']['latency']['cold_ms'])} and {ms(repeat['hard-10b']['latency']['warm_ms'])} ms over the sixteen and {pair(repeat, 'shaped-10b')} over the 41.", text)
        quick = earlier["hard-1b"]["questions"]
        self.assertEqual([name for name, q in question["hard-1b"].items() if q["warm_ms"] < 2], list(quick))
        listed = lambda values: ", ".join(values[:-1]) + " and " + values[-1]
        others = importer.geomean([q["warm_ms"] for name, q in question["hard-1b"].items() if name not in quick])
        self.assertIn(f"Four of the sixteen, {listed(list(quick))}, are answered warm in about a millisecond: {listed([ms(question['hard-1b'][name]['warm_ms']) for name in quick])} ms, where it was {listed([ms(q['warm_ms']) for q in quick.values()])}. "
                      f"Over the other twelve the warm mean is {ms(others)} ms and was {ms(earlier['hard-1b']['warm_ms_without_these'])}.", page)
        # Where the 41 gained at ten billion rows: the queries for the hundred newest rows that take less than nine tenths of what they took, cold and warm, beside all the others.
        was10, now10, both_keys = earlier["shaped-10b"]["questions"], question["shaped-10b"], ("cold_ms", "warm_ms")
        self.assertEqual([list(was10), list(earlier["shaped-1b"]["questions"])], [list(now10), list(question["shaped-1b"])])
        self.assertEqual(len(was10), 41)
        sql = {q["id"]: q["sql"] for q in sets["shaped-10b"]["questions"]}
        newest = [name for name, text in sql.items() if text.endswith('ORDER BY "timestamp" DESC LIMIT 100') and all(now10[name][key] < 0.9 * was10[name][key] for key in both_keys)]
        rest = [name for name in sql if name not in newest]
        over = lambda of, names: [importer.geomean([of[name][key] for name in names]) for key in both_keys]
        gain = lambda names, key: sum(math.log(was10[name][key] / now10[name][key]) for name in names)
        said_of_them = (2 <= len(newest) <= 6 and all("regexp_matches(body" in sql[name] for name in newest) and all(abs(x / y - 1) <= 0.03 for x, y in zip(over(now10, rest), over(was10, rest)))
                        and all(gain(newest, key) > gain(sql, key) / 2 > 0 for key in both_keys))
        self.assertEqual("Most of what the 41 gained" in page, said_of_them)
        if said_of_them:
            (cold, warm), (cold_was, warm_was), (rest_cold, rest_warm), (rest_cold_was, rest_warm_was) = over(now10, newest), over(was10, newest), over(now10, rest), over(was10, rest)
            self.assertIn(f"Most of what the 41 gained at this size is in {['two', 'three', 'four', 'five', 'six'][len(newest) - 2]} queries for the hundred newest rows that hold given words, {listed(newest)}: "
                          f"they take {ms(cold)} ms cold and {ms(warm)} warm, where they took {ms(cold_was)} and {ms(warm_was)}. "
                          f"Over the other {len(rest)} the means are {ms(rest_cold)} and {ms(rest_warm)} ms and were {ms(rest_cold_was)} and {ms(rest_warm_was)}.", page)
        # How many of the 41 are slower, and how many faster, by more than a tenth at both sizes, cold and warm: which they are and no other, each with its figures.
        pairs = {name: [(earlier[f"shaped-{size}"]["questions"][name], question[f"shaped-{size}"][name]) for size in ("1b", "10b")] for name in sql}
        slower = [name for name, both in pairs.items() if all(new[key] > 1.1 * old[key] for old, new in both for key in both_keys)]
        faster = [name for name, both in pairs.items() if all(old[key] > 1.1 * new[key] for old, new in both for key in both_keys)]
        figures = lambda name: f"{name} ({about[name]}) takes " + ", and ".join(f"{ms(new['cold_ms'])}{cold}{ms(new['warm_ms'])}{warm}, where it took {ms(old['cold_ms'])} and {ms(old['warm_ms'])}"
                                                                                for (old, new), cold, warm in zip(pairs[name], (" ms cold and ", " and "), (" warm at a billion rows", " at ten billion")))
        many = lambda names: (["None", "One", "Two", "Three", "Four", "Five", "Six"] + list(map(str, range(7, 42))))[len(names)] + " {}" + (" is" if len(names) < 2 else " are")
        named = lambda names: ": " + "; ".join(map(figures, names)) + "." if names else "."
        moved = many(slower).format("of the 41") + " slower by more than a tenth at both sizes, cold and warm" + named(slower) + " " + many(faster).replace(" {}", "") + " faster by more than a tenth at both sizes, cold and warm" + named(faster)
        halved = [name for name in sql if now10[name]["warm_ms"] < was10[name]["warm_ms"] / 2]
        half = f"At ten billion rows alone {many(halved).split()[0].lower()}, which fetch the newest hundred rows with given words, take less than half as long warm: {listed(halved)}." if halved else "take less than half as long warm"
        for text in (page, hard):
            self.assertEqual(half in text, bool(halved) and not said_of_them)
        self.assertTrue(set(halved) <= {name for name, text in sql.items() if text.endswith('ORDER BY "timestamp" DESC LIMIT 100') and "regexp_matches(body" in text})
        self.assertEqual([name for name in sql if question["shaped-1b"][name]["warm_ms"] < earlier["shaped-1b"]["questions"][name]["warm_ms"] / 2], [])
        for text in (page, hard):
            self.assertIn(moved, text)
        # What the loads of the hard corpus took and what each test stores.
        three = ("hippodrome-1b", "hard-1b", "hard-10b")
        stored = [[ms(value) for value in of] for of in ([now[name]["stored"]["bytes_per_row"] for name in three], [earlier[name]["stored_bytes_per_row"] for name in three])]
        took = [[ms(of[name]["load"]["seconds"]) for name in three[1:]] for of in (now, earlier)]
        until = [ms(of["hard-1b"]["load"]["committed"]["seconds"]) for of in (shown, earlier)]
        self.assertIn("Siglake stores {}, {} and {} bytes a row on the three tests, where it stored {}, {} and {}.".format(*stored[0], *stored[1]), page)
        self.assertIn("the time shown is {} seconds at a billion rows and {} at ten billion, where it was {} and {}.".format(*took[0], *took[1]), page)
        # How far two loads of one release have lain apart at ten billion rows, and where this one lies: neither slower nor level is said of one load.
        two, mine = held["two_loads"], now["hard-10b"]["load"]["seconds"]
        self.assertEqual([round(value, 1) for value in two[earlier["release"]]], sorted(round(of["hard-10b"]["load"]["seconds"], 1) for of in (earlier, repeat)))
        slowest = max(max(pair) for pair in two.values())
        self.assertGreater(mine, slowest)
        self.assertIn(f"two loads of one release have had times {max(100 * (max(pair) / min(pair) - 1) for pair in two.values()):.1f}% apart: two of the release candidate 1.0.3-rc.1 took {' and '.join(map(ms, two['1.0.3-rc.1']))} seconds, "
                      f"and two of release {earlier['release']} {' and '.join(map(ms, two[earlier['release']]))}. This record's is {100 * (mine / slowest - 1):.2f}% past the slowest of those four.", page)
        self.assertIn(f"The record shown now stores {stored[0][0]} bytes a row; that one stored {stored[1][0]}.", hippodrome)
        self.assertIn("this release takes {} and {} seconds to the time shown and stores {} and {} bytes a row, where those records have {} and {}, and {} and {}.".format(*took[0], *stored[0][1:], *took[1], *stored[1][1:]), hard)
        for text in (page, hard):
            self.assertIn("Counted until every row was in the table, this load of a billion took {} seconds and the earlier one {}.".format(*until), text)
        # The work after the time shown at ten billion rows, in the record and in the earlier one.
        later = [load["at_rest"]["seconds"] - load["seconds"] for load in (now["hard-10b"]["load"], earlier["hard-10b"]["load"])]
        rest = [f"{ms(load['at_rest']['seconds'])} seconds, {load['at_rest']['rows_per_s']:,} rows a second ({mib(load['at_rest']['rows_per_s'], 'hard-10b')})." for load in (now["hard-10b"]["load"], earlier["hard-10b"]["load"])]
        self.assertIn(f"In the record of {was}, it was {later[1]:,.0f} seconds more.", hard)
        one, ten = (now[name]["load"] for name in ("hard-1b", "hard-10b"))
        self.assertIn(f"at a billion rows {one['left']['old_merges_at_work']} were at work on {one['left']['rows_at_work']:,} rows, and merges of {one['left']['rows_due']:,} more rows were due; at ten billion {ten['left']['old_merges_at_work']} were at work on {ten['left']['rows_at_work']:,} rows, "
                      f"and merges and folds of {ten['left']['rows_due']:,} more rows were due.", hard)
        self.assertIn(f"Siglake's table was at rest {one['at_rest']['seconds'] - one['seconds']:,.0f} seconds after its shown time at a billion rows and {later[0]:,.0f} at ten.", hard)
        self.assertIn(f"At ten billion rows the server worked {later[0]:,.0f} seconds more than the time shown, on {ten['after']['old_merges']} merges of older files, {ten['after']['folds']} folds that put {ten['after']['fold_rows']:,} late rows into their days, and {ten['after']['merges']} other merges.", hard)
        self.assertEqual(f"merging went on {later[0]:,.0f} seconds more, in its former record {later[1]:,.0f}", notes["hard-10b"]["load"]["line"])
        self.assertIn(f"the table was at rest {later[0]:,.0f} seconds later, at {rest[0]}", notes["hard-10b"]["load"]["text"])
        self.assertIn(f"it was at rest {later[1]:,.0f} seconds after the time shown, at {rest[1]}", notes["hard-10b"]["load"]["text"])
        # Why it rests later than that record did: the room the folds of late rows share, and that they ran one at a time but for one, beside the candidate's load with more room.
        folds, more = held["folds"]["shown"], held["folds"]["with_more_room"]
        room = ("Since release 1.0.2 the folds of a server share 8 GiB of its scratch disk by default, or less on a small disk ({}), and in this load they ran one at a time" + (", but for a smaller one near the end that ran beside another" if folds["ran_side_by_side_rows"] else "") + ". A load of the release candidate "
                f"{more['release']} with {more['merge_fold_room_mib'] / 1024:.0f} GiB and no other setting changed ran about {['one', 'two', 'three', 'four', 'five'][more['most_folds_ended_in_30_s'] - 1]} at a time and was at rest after {ms(more['at_rest_seconds'])} seconds. "
                "That is one load and no record, and several folds at once need the memory for them.")
        one_at_a_time = (folds["merge_fold_room_mib"], folds["most_folds_ended_in_30_s"]) == (8 * 1024, 1) and len(folds["ran_side_by_side_rows"]) < 2
        for smaller, larger in folds["ran_side_by_side_rows"]:
            self.assertLess(smaller, 0.75 * larger)
        for text, setting in ((hard, "--merge-fold-room-mib"), (notes["hard-10b"]["load"]["text"], "--merge-fold-room-mib")):
            self.assertEqual(room.format(setting) in text, one_at_a_time)
            self.assertEqual("--merge-fold-room-mib" in text, one_at_a_time)
        self.assertIn("16 time-window fetches, eight of which ask for", page)
        self.assertIn("and 10 row fetches over the corpus's own words, fields", page)
        # The three sets of records side by side in the records' README.
        table, shown_means = (trials / "README.md").read_text(), lambda of: " / ".join(ms(of["latency"][key]) for key in ("cold_ms", "warm_ms", "cached_ms"))
        for name, label in zip(three, ("Hippodrome 1B", "Hard 1B", "Hard 10B")):
            other = name.replace("hard", "shaped")
            for records, of, bytes_per_row in ((first, first, first[name]["stored_bytes_per_row"]), (earlier, earlier, earlier[name]["stored_bytes_per_row"]), (shown, now, now[name]["stored"]["bytes_per_row"])):
                load = of[name]["load"]
                self.assertIn(f"| {label} | {day(records)}, {records['release']} | {ms(load['seconds'])} | {load['rows_per_s']:,} | {ms(load.get('at_rest', load)['seconds'])} | {ms(bytes_per_row)} | {shown_means(of[name])} | {shown_means(of[other]) if other != name else ''} |\n", table)
        load = repeat["hard-10b"]["load"]
        self.assertIn(f"{ms(load['seconds'])} seconds to the time shown, {ms(load['at_rest']['seconds'])} to the table at rest, {repeat['hard-10b']['stored_bytes_per_row']} bytes a row, and cold means of {ms(repeat['hard-10b']['latency']['cold_ms'])} and {ms(repeat['shaped-10b']['latency']['cold_ms'])} ms.", readme)
        self.assertIn("than the one before it; at a billion rows the list was of both sets together, the 41 first, so the sixteen were asked in one order in every round.", page)

    def test_the_load_at_a_held_rate_is_no_record_and_its_figures_are_those_of_both_servers_statistics(self):
        trials, stem = REPO / "trials/records", "hard-10b-siglake.held-rate."
        beside = json.loads((trials / f"{stem}load-record.json").read_text())
        client = json.loads((trials / f"{stem}load-client.json").read_text())
        with gzip.open(trials / f"{stem}server-statistics.jsonl.gz", "rt", encoding="utf-8") as held:
            lines = [json.loads(line) for line in held]
        test = next(test for test in json.loads((ROOT / "site/data/runs.json").read_text())["tests"] if test["id"] == "hard-10b")
        own = json.loads((ROOT / "site" / test["data"]).read_text())["siglake"]
        sent = json.loads((trials / importer.SIGLAKE_NOTES).read_text())["otlp_bytes"]["hard-10b"]
        loads, marks = beside["loads"], beside["marks"]["each"]
        record, slower = loads["record"], loads["held_rate"]
        # One release, one kind of machine and the same rows, and the rate the client says it was held to.
        settings = dict(line.split("=", 1) for line in (trials / "hard-10b-siglake.environment.txt").read_text().splitlines())
        self.assertEqual((beside["version"], beside["version"].split()[0], beside["machine"], beside["region"]), (client["version"], own["release"], settings["MACHINE"], settings["AWS_REGION"]))
        self.assertEqual((client["rows"], client["otlp_bytes"], client["errors"], client["committed"], client["settled"], client["label"], client["server_config"]), (test["rows"], sent, 0, True, True, "", ""))
        self.assertEqual((client["paced_rows_per_s"], beside["held_to"]["rows_per_s"], beside["held_to"]["mib_per_s"]), (2_200_000, 2_200_000, round(2_200_000 * sent / test["rows"] / (1 << 20))))
        for name, key, rate in (("acknowledged", "send_seconds", "rows_per_s"), ("committed", "committed_seconds", "committed_rows_per_s"), ("merged", "merged_seconds", "merged_rows_per_s"), ("at_rest", "settled_seconds", "settled_rows_per_s")):
            self.assertEqual(slower[name], {"seconds": round(client[key], 3), "rows_per_s": round(client[rate]), "mib_per_s": round(sent / client[key] / (1 << 20))}, name)
        # The other of the two is the record the page shows, by the page's own figures.
        for shown, there in ((own["load"], record["merged"]), (own["load"]["at_rest"], record["at_rest"])):
            self.assertAlmostEqual(shown["seconds"], there["seconds"], delta=0.01)
            self.assertEqual(shown["rows_per_s"], there["rows_per_s"])
        self.assertEqual((own["load"]["acknowledged_rows_per_s"], own["load"]["left"]["rows_due"], own["load"]["left"]["rows_at_work"], own["load"]["after"]["folds"]),
                         (record["acknowledged"]["rows_per_s"], record["at_the_last_commit"]["rows_waiting"], record["at_the_last_commit"]["rows_under_way"], record["folds"]))
        self.assertEqual([load["rows_counted"] for load in (record, slower)], [{"duckdb": test["rows"], "pyiceberg": test["rows"]}] * 2)
        # Processors, rows waiting, folds and the three marks, from the statistics: a line a second of each server's.
        cpu = lambda line: line["cpu_user_s"] + line["cpu_sys_s"]
        for name, load in loads.items():
            of = [line for line in lines if line["load"] == name]
            last = next(n for n, line in enumerate(of) if line["rows_committed"] == test["rows"])
            seconds = [load["committed"]["seconds"] + (line["unix_ms"] - of[last]["unix_ms"]) / 1000 for line in of]
            self.assertTrue(-1 < seconds[0] < 1 and 0 <= seconds[-1] - load["at_rest"]["seconds"] < 2, name)
            self.assertAlmostEqual((cpu(of[last]) - cpu(of[0])) / (seconds[last] - seconds[0]), load["processors_until_the_last_commit"], delta=0.0051)
            self.assertEqual({"until_the_last_commit": round(cpu(of[last]) - cpu(of[0])), "from_then_to_the_table_at_rest": round(cpu(of[-1]) - cpu(of[last]))}, load["server_cpu_seconds"])
            self.assertEqual({"rows_waiting": of[last]["old_rows_waiting"], "rows_under_way": of[last]["merge_rows_under_way"], "merges_of_older_files_and_folds_under_way": of[last]["old_merges_in_flight"],
                              "folds_ended": of[last]["folds"]}, load["at_the_last_commit"])
            self.assertEqual((of[-1]["folds"], of[-1]["old_rows_waiting"], of[-1]["merge_rows_under_way"], of[-1]["old_merges_in_flight"]), (load["folds"], 0, 0, 0))
            points = [(at, line["old_rows_waiting"] + line["merge_rows_under_way"]) for at, line in zip(seconds, of) if load["committed"]["seconds"] / 3 <= at <= load["committed"]["seconds"]]
            slope = 100 * statistics.linear_regression(*zip(*points)).slope / load["committed"]["rows_per_s"]
            rests = load["at_rest"]["seconds"] - load["committed"]["seconds"]
            figures = [mark[name] for mark in marks]
            self.assertAlmostEqual(figures[0]["figure"], slope, delta=0.051)
            self.assertEqual((figures[1]["figure"], figures[1]["of"], figures[2]["figure"]), (of[last]["folds"], of[-1]["folds"], round(rests, 1)))
            self.assertEqual([figure["holds"] for figure in figures], [slope < 2, 2 * of[last]["folds"] >= of[-1]["folds"], rests <= 300])
            self.assertEqual({figure["holds"] for figure in figures}, {name == "held_rate"})
            if name == "record":
                # One merge of older files under way for nearly all of the load, and more rows waiting at each eighth of it than at the one before.
                self.assertGreater(sum(line["old_merges_in_flight"] == 1 for line in of[:last]) / last, 0.95)
                waiting = [of[last * n // 8]["old_rows_waiting"] for n in range(8)]
                self.assertEqual(waiting, sorted(set(waiting)))
        # What the pages and the records' README say of it.
        after = {name: load["at_rest"]["seconds"] - load["committed"]["seconds"] for name, load in loads.items()}
        said = [f"was sent as fast as the server answered, {record['acknowledged']['rows_per_s'] / 1e6:.1f} million rows a second, and at that rate the server put part of its merging off.",
                f"Until the last commit it used {record['processors_until_the_last_commit']:.1f} of the machine's 16 processors and had one merge of older files under way for nearly all of the load.",
                f"The rows waiting for such merges and for folds grew through the load and were {record['at_the_last_commit']['rows_waiting'] / 1e6:,.0f} million at the last commit, and no fold had ended by then.",
                f"On 28 December 2026 the same release, on its defaults and the same type of machine, was sent the same rows held at {client['paced_rows_per_s'] / 1e6:.1f} million a second ({beside['held_to']['mib_per_s']:,} MiB/s).",
                f"It used {slower['processors_until_the_last_commit']:.1f} of the 16 processors, had no rows waiting at its last commit and had ended {slower['at_the_last_commit']['folds_ended']} of its {slower['folds']} folds by then, "
                f"and its table was at rest {after['held_rate']:,.0f} seconds later, at {slower['at_rest']['seconds']:,.1f} seconds.",
                "That is one load and no record, and no rate between the two was tried.",
                "In both, the load's client and a reader that was asked a question every 30 seconds ran on the same machine."]
        self.assertEqual((beside["loads"]["held_rate"]["date"], slower["at_the_last_commit"]["rows_waiting"], record["at_the_last_commit"]["folds_ended"]), ("2026-12-28", 0, 0))
        self.assertTrue(own["notes"]["load"]["text"].endswith("The questions were asked of the table at rest. The load shown " + " ".join(said)))
        method = next(test for test in json.loads((REPO / "web/definitions.json").read_text())["tests"] if test["id"] == "hard-logs")["method"]
        self.assertIn("Siglake's record at ten billion rows " + " ".join(said), method)
        readme = (trials / "README.md").read_text()
        one, three = lambda value: f"{value:,.1f}", lambda value: f"{value:,.0f}"
        for name, show in (("Every row acknowledged", "acknowledged"), ("Every row committed", "committed"), ("No merge of rows just written under way", "merged"), ("Table at rest", "at_rest")):
            self.assertIn(f"| {name}, s | {one(record[show]['seconds'])} | {one(slower[show]['seconds'])} |\n| Rows/s to there | {three(record[show]['rows_per_s'])} | {three(slower[show]['rows_per_s'])} |\n", readme)
        for name, show in (("Processors the server used until the last commit, of 16", lambda load: one(load["processors_until_the_last_commit"])), ("Server's CPU until the last commit, s", lambda load: three(load["server_cpu_seconds"]["until_the_last_commit"])),
                           ("Server's CPU from then to the table at rest, s", lambda load: three(load["server_cpu_seconds"]["from_then_to_the_table_at_rest"])),
                           ("Rows waiting for merges of older files and for folds, at the last commit", lambda load: three(load["at_the_last_commit"]["rows_waiting"])),
                           ("Rows in merges and folds under way, at the last commit", lambda load: three(load["at_the_last_commit"]["rows_under_way"]))):
            self.assertIn(f"| {name} | {show(record)} | {show(slower)} |\n", readme)
        self.assertRegex(readme, r"under 2% of the rate of the rows committed \| {record[0]:.1f}% \| {slower[0]:.1f}% \|\n\| [^|]+ \| {record[1]} of {of[0]} \| {slower[1]} of {of[1]} \|\n\| [^|]+ \| {record[2]:,.1f} s \| {slower[2]:,.1f} s \|\n".format(
            record=[mark["record"]["figure"] for mark in marks], slower=[mark["held_rate"]["figure"] for mark in marks], of=[marks[1][name]["of"] for name in loads]))
        flat = " ".join(readme.split())
        self.assertIn(f"At rest {slower['late_rows_at_rest']['in_files_of_several_days']:,} of its late rows stood in two files of several days each, where the record has every late row in a file of its day.", flat)
        self.assertEqual((slower["late_rows_at_rest"]["such_files"], record["late_rows_at_rest"]["in_files_of_several_days"], record["late_rows_at_rest"]["in_files_of_one_day"]), (2, 0, own["load"]["after"]["fold_rows"]))
        for limit in beside["does_not_show"]:
            self.assertIn("- " + limit, flat)
        # It is a note on the record: no importer lists it, and the main view's line on this load says nothing of it.
        self.assertEqual([name for name in importer.load_records(trials, {"id": "hard-10b"}, "hard-10b")[1] if "siglake" in name], [])
        self.assertEqual(own["notes"]["load"]["line"].count("seconds"), 1)

    def mean_from_the_lines(self, stem, keep, without=()):
        """The geometric mean of a set's medians, unrounded, of the requests kept, over the questions but these, from Siglake's request lines."""
        taken = {}
        for line in self.lines_of(stem):
            if keep(line) and line["id"] not in without:
                taken.setdefault(line["id"], []).append(line["ms"])
        return importer.geomean([statistics.median(held) for held in taken.values()])

    def lines_of(self, stem):
        with gzip.open(samples.sample_path(REPO / "trials/records", stem), "rt", encoding="utf-8") as lines:
            return [json.loads(line) for line in lines]

    def test_the_lines_of_the_second_load_are_no_record(self):
        trials = REPO / "trials/records"
        again = sorted(path.name for path in trials.iterdir() if ".second-load." in path.name)
        self.assertEqual(again, [f"{stem}-siglake.second-load.samples.jsonl.gz" for stem in ("hard-10b", "shaped-10b")])
        with tempfile.TemporaryDirectory() as root:
            for path in trials.iterdir():
                if path.name not in again:
                    (Path(root) / path.name).symlink_to(path)
            for spec in importer.TESTS:
                for stem in filter(None, (spec["id"], spec.get("second"))):
                    if stem != "hippodrome-1b":
                        kept, records, _ = importer.load_records(trials, spec, stem)
                        self.assertEqual((kept, records), importer.load_records(Path(root), spec, stem)[:2], stem)
                        self.assertNotIn("siglake", records)

    def test_siglakes_own_records_are_held_to_the_rule_of_the_others(self):
        with tempfile.TemporaryDirectory() as root:
            def read(server, release="1.0.1"):
                (Path(root) / "hippodrome-1b-siglake.environment.txt").write_text(f"SERVER={server}\n")
                return importer.siglake_marks(Path(root), {"id": "hippodrome-1b"}, release, [])
            given = "siglake ingest --sink made-up --index time-buckets,group-counts,seg3,positions,fields,minutes,keys"
            mark, = read(given)
            self.assertEqual((mark["kind"], mark["load_ranked"], mark["line"]), ("settings_apart", True, "one setting differs from its defaults"))
            self.assertIn("any-script,resource-attributes, here time-buckets,", mark["differs"][0])
            # On its defaults it has none, whether the list is left to it or written out.
            self.assertEqual((read("siglake ingest --sink made-up"), read(given + ",resource-attributes"), read(given + ",any-script,resource-attributes")), ([], [], []))
            # What the program has no words for is no mark left out: it is refused.
            for server, release, said in ((given + " --commit-interval 9", "1.0.1", "whether commit-interval is at its default"), (given[:-5], "1.0.1", "has no words for"),
                                          (given + ",trigram", "1.0.1", "has no words for"), (given, "1.0.9", "the default --index of release 1.0.9")):
                with self.assertRaisesRegex(ValueError, said):
                    read(server, release)
            with self.assertRaisesRegex(ValueError, "are not in the records directory"):
                importer.siglake_marks(Path(root), {"id": "hard-1b"}, "1.0.1", [])

    def test_the_day_of_siglakes_run_has_its_year_from_its_settings_file_and_is_the_datasets(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "hard-1b-siglake.environment.txt").write_text("ASKED_BY=made up\nASKED=2 January 2026, 23:50 to 0:10 on 3 January UTC\n")
            on = lambda measured: importer.measured_on(Path(root), {"id": "hard-1b"}, measured)
            self.assertEqual(on("2 January, release 1.0.1"), "2026-01-02")
            for other in ("3 January, release 1.0.1", "2 February, release 1.0.1"):
                with self.assertRaisesRegex(ValueError, "is not the dataset's"):
                    on(other)

    def test_the_marks_of_settings_that_are_not_an_engines_defaults_or_its_adapters(self):
        kinds = {}
        for name in ("hard-1b", "hard-10b"):
            for path in (ROOT / "site/data").glob(f"{name}-[0-9a-f]*.json"):
                held = json.loads(path.read_text())
                kinds[name] = {held_by["id"]: [mark["kind"] for mark in held_by["marks"]] for held_by in [{**held["siglake"], "id": "siglake"}, *held["engines"]] if held_by.get("marks")}
        self.assertEqual({engine for engine, marks in kinds["hard-1b"].items() if "settings_apart" in marks}, {"quickwit-oss"})
        self.assertEqual({engine for engine, marks in kinds["hard-10b"].items() if "settings_apart" in marks}, {"quickwit-oss", "clickhouse", "opensearch"})
        self.assertEqual(kinds["hard-10b"]["opensearch"], ["settings_apart", "adapter_wait_not_kept", "load_disk_added"])

    def test_the_page_says_who_made_it_before_any_figure_is_explained(self):
        page, readme = (" ".join(path.read_text().split()) for path in (ROOT / "site/index.html", README))
        said = page.index("Limnion makes Siglake, one of the engines measured here, and wrote the hard corpus.")
        self.assertLess(page.index('id="method-title"'), said)
        self.assertLess(said, page.index('id="method-list-full"'))
        self.assertIn("Limnion</a>, which makes Siglake", page)
        for text in (page, readme):
            self.assertNotRegex(text, r"(?i)\bindependent(ly)?\b")
            # Where the others are said not to be tuned for the corpus, the next sentence says what Siglake was.
            for after in re.findall(r"tuned for this corpus\. (.{0,40})", text):
                self.assertTrue(after.startswith("Siglake was developed against it."), after)

    def test_the_page_has_a_word_for_every_ending_the_files_can_hold(self):
        page = (ROOT / "site/assets/comparison.js").read_text()
        words = re.search(r"const endings = \{(.*?)\n\};", page, re.DOTALL)[1]
        self.assertEqual(set(re.findall(r"^  (\w+): \[", words, re.MULTILINE)), set(importer.ENDING_WORDS))
        # The importer's CSV files use the same words.
        self.assertEqual(dict(re.findall(r'^  (\w+): \["([^"]+)"', words, re.MULTILINE)), importer.ENDING_WORDS)


if __name__ == "__main__":
    unittest.main()
