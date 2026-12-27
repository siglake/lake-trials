"""Tests of scripts/import-trials.py with made-up records of engines that fail some or all of a set, whose load did not complete, or whose record has a mark.

    python3 -m unittest discover -s tests -v
"""
import csv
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
        # Its last merge was one of rows just written: the two are one moment, of which the dataset rounds the first to a thousandth.
        self.assertAlmostEqual(shown["seconds"], shown["merges_due"]["seconds"], delta=0.0005)
        for load in (one, ten):
            self.assertEqual(load["until"], importer.NEW_ROWS_MERGED)
            self.assertGreater(load["at_rest"]["seconds"], load["seconds"])
        # The merges after the time shown, by the server's statistics (sgdtd in the rig's records), and not its count over the whole load, which was 205 of older files.
        self.assertEqual(ten["after"], {"merges": 832 - 687, "old_merges": 205 - 166, "folds": 30, "fold_rows": 340_316_805})
        self.assertEqual(one["after"], {"merges": 2, "old_merges": 5, "folds": 0, "fold_rows": 0})
        self.assertEqual([load["engine_cpu_seconds"] for load in (shown, one, ten)], [2821, 5597, 58162], "the server's CPU to the table at rest")
        # What was at work and due at the time shown, by the same statistics, and how long each engine's work went on after its time.
        self.assertEqual(ten["left"], {"old_merges_at_work": 4, "rows_at_work": 187_441_990, "rows_due": 1_966_543_245})
        self.assertEqual(one["left"], {"old_merges_at_work": 4, "rows_at_work": 190_956_909, "rows_due": 45_391_375})
        self.assertIn(f"at ten billion rows {ten['left']['old_merges_at_work']} were at work on {ten['left']['rows_at_work']:,} rows and merges and folds of {ten['left']['rows_due']:,} more rows were due, "
                      f"and at a billion {one['left']['old_merges_at_work']} were at work on {one['left']['rows_at_work']:,} rows and merges of {one['left']['rows_due']:,} more were due. The table was at rest {ten['at_rest']['seconds'] - ten['seconds']:.0f} seconds later "
                      f"at ten billion and {one['at_rest']['seconds'] - one['seconds']:.0f} seconds later at a billion.", page)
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
        self.assertIn(f"at rest after {one['at_rest']['seconds']:,.1f} seconds, which is {one['at_rest']['rows_per_s']:,} rows a second.", page)
        self.assertIn(f"the server worked {ten['at_rest']['seconds'] - ten['seconds']:.0f} seconds more than the time shown, on {ten['after']['old_merges']} merges of older files, "
                      f"{ten['after']['folds']} folds that put {ten['after']['fold_rows']:,} late rows into their days, and {ten['after']['merges']} other merges: at rest after {ten['at_rest']['seconds']:,.1f} seconds, {ten['at_rest']['rows_per_s']:,} rows a second.", page)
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
        earlier, shown, repeat, notes = held["earlier"], held["shown"], held["repeat"], held["notes"]
        data = {test["id"]: json.loads((ROOT / "site" / test["data"]).read_text()) for test in json.loads((ROOT / "site/data/runs.json").read_text())["tests"]}
        sets = {**{name: held for name, held in data.items()}, "shaped-1b": data["hard-1b"]["sets"][1], "shaped-10b": data["hard-10b"]["sets"][1]}
        now = {name: held["siglake"] for name, held in sets.items()}
        question = {name: {q["id"]: q["siglake"] for q in held["questions"]} for name, held in sets.items()}
        page = " ".join((ROOT / "site/index.html").read_text().split())
        benchmarks = json.loads((REPO / "web/definitions.json").read_text())["tests"]
        hippodrome, hard = ({"text": " ".join(next(test for test in benchmarks if test["id"] == name)["method"])}["text"] for name in ("hippodrome", "hard-logs"))
        ms = lambda value: f"{value:,.1f}"
        # The one setting that was not the default, by the program that says what a setting off its default is.
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "hard-1b-siglake.environment.txt").write_text(f"SERVER=siglake ingest --sink made-up --index {earlier['index']}\n")
            self.assertEqual([mark["kind"] for mark in importer.siglake_marks(Path(root), {"id": "hard-1b"}, earlier["release"], [])], ["settings_apart"])
        # The load on Hippodrome: sooner by the clock shown, slower counted until every row was committed, a moment both loads have.
        new, old, said = shown["hippodrome-1b"]["load"], earlier["hippodrome-1b"]["load"], notes["hippodrome-1b"]["load"]["text"]
        self.assertLess(now["hippodrome-1b"]["load"]["seconds"], old["seconds"])
        self.assertGreater(new["committed"]["seconds"], old["committed"]["seconds"])
        for load in (new, old, shown["hard-1b"]["load"], earlier["hard-1b"]["load"]):
            self.assertAlmostEqual(load["committed"]["seconds"] * load["committed"]["rows_per_s"] / 1e9, 1, places=5)
        for name in ("hippodrome-1b", "hard-1b"):
            self.assertLess(shown[name]["load"]["committed"]["seconds"], now[name]["load"]["seconds"])
        # The last merge of the one waited for the table to go quiet, and that of the other was under way when its last row was committed.
        self.assertEqual((old["last_merge_waited_ms"], new["last_merge_waited_ms"]), (30_000, 0))
        # What is left of each load's time after the commit and the wait is its last merge's, and the two merged at like rates.
        merging = [load["last_merge_rows"] / (seconds - load["committed"]["seconds"] - load["last_merge_waited_ms"] / 1000) for load, seconds in ((new, now["hippodrome-1b"]["load"]["seconds"]), (old, old["seconds"]))]
        self.assertTrue(2 / 3 < merging[0] / merging[1] < 3 / 2, merging)
        waited, then, here = f"the last {old['last_merge_rows'] / 1e6:.1f} million rows", ms(old["committed"]["seconds"]), f"{ms(new['committed']['seconds'])} seconds and {new['committed']['rows_per_s']:,} rows a second"
        self.assertIn(f"shorter than the {ms(old['seconds'])} seconds ({old['rows_per_s']:,} rows a second)", said)
        self.assertIn(f"no merge was under way when the last row was committed, at {then} seconds. {waited.capitalize()} then waited 30 seconds, until the server took the table to be quiet, before they were merged. "
                      "In this one the merge of the last rows began as they were committed. "
                      f"Counted until every row was in the table, this load is the slower one: {here}, where the earlier had {then} and {old['committed']['rows_per_s']:,}.", said)
        for text in (page, hippodrome):
            self.assertIn(f"The merge of its last rows began as they were committed. In the record of 20 December, which ended at {ms(old['seconds'])} seconds, {waited} first waited 30 seconds for the table to go quiet, and that wait and their merge are in its time.", text)
            self.assertIn(f"counted until every row was in the table this load is the slower one, {here} where the earlier had {then} and {old['committed']['rows_per_s']:,}.", text)
        # How the loads were sent, and the later load that made its requests as it sent them, by the two files of its run.
        run = lambda what: json.loads((trials / f"hippodrome-1b-siglake.adapter-run.{what}.json").read_text())
        sent, harness, line = run("load-client"), run("load-record"), notes["hippodrome-1b"]["load"]["line"]
        self.assertEqual((sent["mode"], sent["encoding"], sent["connections"], sent["rows"], sent["errors"]), ("convert", "identity", 16, data["hippodrome-1b"]["rows"], 0))
        self.assertEqual((harness["engine_version"], harness["date"], sent["version"].split()[0]), ("1.0.2", "2026-12-26", "1.0.2"))
        for moment in ("committed", "settled"):
            self.assertAlmostEqual(sent[f"{moment}_seconds"] * sent[f"{moment}_rows_per_s"] / sent["rows"], 1, places=5)
        self.assertAlmostEqual(sent["otlp_bytes"] / sent["rows"], data["hippodrome-1b"]["input_bytes_per_row"], places=1)
        self.assertGreater(harness["load_time"], sent["settled_seconds"])
        self.assertIn(f"making this load's OTLP requests is not in its time (a later load, of release 1.0.2, that made them as it sent took {ms(sent['settled_seconds'])} seconds)", line)
        self.assertIn(f"Every row was in the table at {ms(sent['committed_seconds'])} seconds ({sent['committed_rows_per_s']:,.0f} rows a second), and the last merge ended at {ms(sent['settled_seconds'])} "
                      f"({sent['settled_rows_per_s']:,.0f} rows a second, {sent['otlp_bytes'] / sent['settled_seconds'] / (1 << 20):,.0f} MiB/s), some 30 seconds of which the server waited", said)
        self.assertIn(f"Its server used {sent['server_cpu_s_settled']:,.0f} seconds of CPU. Five more loads of that day, all of release 1.0.2", said)
        readme = " ".join((trials / "README.md").read_text().split())
        for row in (f"| Every row committed, s | {ms(new['committed']['seconds'])} | {ms(sent['committed_seconds'])} | | Rows/s to there | {new['committed']['rows_per_s']:,} | {sent['committed_rows_per_s']:,.0f} |",
                    f"| Last merge ended, s | {ms(now['hippodrome-1b']['load']['seconds'])} | {ms(sent['settled_seconds'])} | | Rows/s to there | {now['hippodrome-1b']['load']['rows_per_s']:,.0f} | {sent['settled_rows_per_s']:,.0f} |",
                    f"| Server's CPU, s | {now['hippodrome-1b']['load']['engine_cpu_seconds']:,} | {sent['server_cpu_s_settled']:,.0f} |", f"| {harness['data_size'] / sent['rows']:.1f} |"):
            self.assertIn(row, readme)
        # What makes the difference, by the clients' reports of five loads that change one thing at a time.
        with gzip.open(trials / "hippodrome-1b-siglake.five-loads.load-client.jsonl.gz", "rt", encoding="utf-8") as lines:
            loads = [json.loads(line) for line in lines]
        ready, again, plain, making, packed = loads
        self.assertEqual([(load["version"].split()[0], load["mode"], load["encoding"]) for load in loads],
                         [("1.0.2", "replay", "zstd")] * 2 + [("1.0.2", "replay", "identity"), ("1.0.2", "convert", "identity"), ("1.0.2", "convert", "zstd")])
        for load in loads:
            self.assertEqual([load[key] for key in ("rows", "requests", "otlp_bytes", "connections", "errors", "retries")], [sent[key] for key in ("rows", "requests", "otlp_bytes", "connections", "errors", "retries")])
            self.assertIn(round(load["settled_seconds"] - load["committed_seconds"]), (31, 32))
        at = [load["committed_seconds"] for load in loads]
        self.assertLess(max(at[:2]), new["committed"]["seconds"], "the release is not the cause")
        self.assertEqual([round(at[3] - at[2]), round(at[4] - at[0]), round(at[2] - at[0]), round(at[2] - at[1])], [75, 112, 38, 38])
        self.assertLess(abs(at[3] - at[4]), 2)
        self.assertIn(f"it had every row in the table at {ms(at[0])} and {ms(at[1])} seconds, so the release is not the cause. Sent the same requests not compressed, it had them at {ms(at[2])}. "
                      f"With the requests made as they were sent it took about the same either way, {ms(at[3])} seconds not compressed and {ms(at[4])} compressed. "
                      "So making the requests on the server's machine while sending them costs 75 to 112 seconds, and sending them not compressed costs 38 where they were made beforehand.", said)
        for name, load in zip(("A | made beforehand, zstd", "A again | made beforehand, zstd", "B | made beforehand, not compressed", "C | made while sending, not compressed", "D | made while sending, zstd"), loads):
            self.assertIn(f"| {name} | {ms(load['committed_seconds'])} | {ms(load['settled_seconds'])} |", readme)
        for name in ("hippodrome-1b", "hard-1b", "hard-10b"):
            self.assertRegex((trials / f"{name}-siglake.environment.txt").read_text(), r"siglake loadgen .*--payloads \S+\.zstd\.otlp", "requests made before the load")
        self.assertIn("The requests had been made from the test's Parquet files before the load began, and making them is in none of the load times shown.", page)
        # The sixteen's warm mean at a billion rows: two of them, and the mean of the others from the request lines.
        new, old, said = question["hard-1b"], earlier["hard-1b"], notes["hard-1b"]["warm"]["text"]
        self.assertEqual([new[name]["warm_gets"] for name in ("H02", "H03")] + [old["questions"][name]["warm_gets"] for name in ("H02", "H03")], [0, 0, 1, 1])
        self.assertEqual(ms(new["H02"]["warm_ms"]), ms(new["H03"]["warm_ms"]))
        others = self.mean_from_the_lines("hard-1b", lambda line: line["reader"] == "keep-no-data" and line["phase"] == "warm", ("H02", "H03"))
        self.assertIn(f"{ms(old['questions']['H02']['warm_ms'])} and {ms(old['questions']['H03']['warm_ms'])} ms then, with one request of the store each, and {ms(new['H02']['warm_ms'])} ms each here with none", said)
        self.assertIn(f"lower than the {ms(old['latency']['warm_ms'])} ms", said)
        for text in (said, page):
            self.assertIn(f"a file of {old['smallest_file_rows']:,} late rows", text)
            self.assertIn(f"The smallest file this load left holds {shown['hard-1b']['smallest_file_rows']:,} rows", text)
        self.assertIn(f"Over the other fourteen the mean is {ms(others)} ms here and was {ms(old['warm_ms_without_these'])}.", said)
        self.assertIn(f"It is {ms(now['hard-1b']['latency']['warm_ms'])} ms, where it was {ms(old['latency']['warm_ms'])} in the record of 20 December", page)
        self.assertIn(f"Over the other fourteen the mean is {ms(others)} ms and was {ms(old['warm_ms_without_these'])}.", page)
        self.assertIn(f"lies in a row group of {shown['hard-1b']['newest_row_group_rows']:,} rows here, and each asking makes one request and takes {ms(new['H16']['cached_ms'])} ms; it lay in one of {old['newest_row_group_rows']:,} rows then, and each asking made two and took {ms(old['questions']['H16']['cached_ms'])}.", page)
        self.assertIn(f"warm mean at a billion rows, {ms(now['hard-1b']['latency']['warm_ms'])} ms where it was {ms(old['latency']['warm_ms'])}, is not to be read as a gain", hard)
        # The cold means at ten billion rows, with the questions that read far more.
        read, slower, grown, firsts = [0, 0], [], [], {}
        for name, ids, beyond in (("hard-10b", ["H15"], "without H15"), ("shaped-10b", ["G14", "G24", "G25", "G30", "G31"], "without these five")):
            new, old, said = question[name], earlier[name], notes[name]["cold"]
            means = now[name]["latency"]["cold_ms"], old["latency"]["cold_ms"]
            self.assertEqual(sorted(old["questions"]), ids)
            for text in said.values():
                self.assertIn(f"{100 * (means[0] / means[1] - 1):.1f}% slower than that of", text)
            self.assertIn(f"{ms(means[0])} ms where it was {ms(means[1])}.", said["text"])
            for ident in ids:
                then = old["questions"][ident]
                self.assertIn(ident, said["line"])
                self.assertRegex(said["text"], re.escape(ident) + r"\)?, " + re.escape(f"{ms(new[ident]['cold_bytes'] / 1e6)} MB in {ms(new[ident]['cold_ms'])} ms where it was {ms(then['cold_bytes'] / 1e6)} in {ms(then['cold_ms'])}"))
                read = [read[0] + new[ident]["cold_bytes"] / 1e9, read[1] + then["cold_bytes"] / 1e9]
            # The second load on the defaults, a repeat: its figures are those of its own request lines, by the statistic of the record's.
            again, lines = repeat[name], samples.figures(samples.read(trials, f"{name}.second-load", question[name]), False)
            self.assertEqual(again["questions"], {ident: {key: samples.shown(key, lines[ident][key]) for key in ("cold_ms", "cold_bytes")} for ident in ids})
            self.assertEqual(again["latency"], {key: round(importer.geomean([one[key] for one in lines.values()]), 1) for key in ("cold_ms", "warm_ms", "cached_ms")})
            grown += [100 * (again["questions"][ident]["cold_bytes"] / new[ident]["cold_bytes"] - 1) for ident in ids]
            # The first requests of both readers, twice as many as the page's figure is of: on 20 December, in the record and in the second load.
            firsts[name] = old["first_requests_of_both_readers"], self.first_requests(name, ids), self.first_requests(f"{name}.second-load", ids)
            self.assertEqual(again["first_requests_of_both_readers"], firsts[name][2])
            slower.append(f"{100 * (firsts[name][1]['cold_ms'] / firsts[name][0]['cold_ms'] - 1):.1f}%")
            self.assertIn(f"the mean is {slower[-1]} slower", said["text"])
            self.assertIn(f"Its cold mean is {ms(again['latency']['cold_ms'])} ms", said["text"])
            self.assertTrue(said["text"].endswith(" With the earlier setting there is one table of this size. The record is the first load."))
        # Each of the six reads one to two in a hundred more in the second load than in the record, and the five of the 41 about one.
        self.assertEqual({round(more) for more in grown}, {1, 2})
        self.assertEqual({round(more) for more in grown[1:]}, {1})
        then, here, second = ([mean["cold_ms_without_these"] for mean in held] for held in zip(*firsts.values()))
        self.assertIn(f"without these five it is {ms(here[1])} ms and was {ms(then[1])}.", notes["shaped-10b"]["cold"]["text"])
        self.assertIn("as a repeat, read about 1% more: " + "; ".join(f"{ident}, {ms(q['cold_bytes'] / 1e6)} MB in {ms(q['cold_ms'])} ms" for ident, q in repeat["shaped-10b"]["questions"].items())
                      + f". Its cold mean is {ms(repeat['shaped-10b']['latency']['cold_ms'])} ms; over the six of both readers, without these five, it is {ms(second[1])}.", notes["shaped-10b"]["cold"]["text"])
        # Beyond H15 the sixteen's are level in the record and slower in the second load.
        self.assertLess(abs(here[0] / then[0] - 1), 0.001)
        more = f"{100 * (second[0] / then[0] - 1):.1f}%"
        # H06 is slower in both, and reads more: without it neither load is slower than the table of 20 December.
        hour, beyond = [held["H06"] for held in firsts["hard-10b"]], [held["cold_ms_without_these_and_H06"] for held in firsts["hard-10b"]]
        self.assertLess(hour[0]["cold_ms"], min(hour[1]["cold_ms"], hour[2]["cold_ms"]))
        self.assertLess(max(beyond[1:]), beyond[0])
        took, takes, second_takes = (ms(held["cold_ms"]) for held in hour)
        was, reads = (ms(held["cold_bytes"] / 1e6) for held in hour[:2])
        said, h15 = notes["hard-10b"]["cold"]["text"], repeat["hard-10b"]["questions"]["H15"]
        self.assertIn(f"Without H15 it is level, {ms(here[0])} ms where it was {ms(then[0])}, but archived_hour (H06) is slower too: {takes} ms where it took {took}, reading {reads} MB where it read {was}.", said)
        self.assertIn(f"as a repeat, read {ms(h15['cold_bytes'] / 1e6)} MB in {ms(h15['cold_ms'])} ms for H15. Its cold mean is", said)
        self.assertIn(f"Without H15 it is {ms(second[0])} over both readers, {more} slower than on 20 December, all of it H06, at {second_takes}.", said)
        self.assertIn(f"Without H15 the sixteen's is level, {ms(here[0])} ms where it was {ms(then[0])}, but one of the others is slower too: <code>archived_hour</code> (H06) takes {takes} ms where it took {took}, and reads {reads} MB where it read {was}.", page)
        self.assertIn(f"In it the sixteen are slower without H15 too: {ms(second[0])} ms over both readers, {more} more than on 20 December, all of it H06, at {second_takes}.", page)
        self.assertIn(f"In it the sixteen are slower without H15 too, by {more} over both readers.", hard)
        cold = [ms(figure) for name in ("hard-10b", "shaped-10b") for figure in (now[name]["latency"]["cold_ms"], earlier[name]["latency"]["cold_ms"])]
        self.assertIn(f"{cold[0]} ms over the sixteen operations, where it was {cold[1]}, and {cold[2]} over the 41 queries, where it was {cold[3]}.", page)
        self.assertIn(f"between them {read[0]:.1f} GB cold, where it was {read[1]:.1f}.", page)
        self.assertIn(f"{cold[0]} ms over the sixteen operations and {cold[2]} over the 41 queries, where they were {cold[1]} and {cold[3]}:", hard)
        between, means = sum(q["cold_bytes"] for name in ("hard-10b", "shaped-10b") for q in repeat[name]["questions"].values()) / 1e9, [ms(repeat[name]["latency"]["cold_ms"]) for name in ("hard-10b", "shaped-10b")]
        for text in (page, hard):
            self.assertIn("the means are {} and {} slower.".format(*slower), text)
            self.assertIn(f"A second load on the defaults, made that day as a repeat, read 1 to 2% more than the first in each of the six, {between:.1f} GB cold between them, with cold means of {means[0]} and {means[1]} ms. In it the sixteen", text)
            self.assertIn("With the earlier setting there is one table of this size. The record is the first load.", text)
        # What the defaults store, and how long the hard corpus's loads take on them.
        tests = ("hippodrome-1b", "hard-1b", "hard-10b")
        stored = [[ms(value) for value in held] for held in ([now[name]["stored"]["bytes_per_row"] for name in tests], [earlier[name]["stored_bytes_per_row"] for name in tests])]
        loads = [[ms(held[name]["load"]["seconds"]) for name in tests[1:]] for held in (now, earlier)]
        self.assertIn("On its defaults Siglake stores more, {} and {} bytes a row on the three tests, where it stored {} and {}.".format(", ".join(stored[0][:2]), stored[0][2], ", ".join(stored[1][:2]), stored[1][2]), page)
        self.assertIn("the time shown is {} seconds at a billion rows and {} at ten billion, where it was {} and {}.".format(*loads[0], *loads[1]), page)
        self.assertIn(f"stores more, {stored[0][0]} bytes a row where that record has {stored[1][0]}.", hippodrome)
        self.assertIn("{} and {} seconds to the time shown, and {} and {} bytes a row, where those records have {} and {}, and {} and {}.".format(*loads[0], *stored[0][1:], *loads[1], *stored[1][1:]), hard)
        # At a billion rows both times hold a merge that was under way at the last commit, the earlier one more of it.
        until = [ms(held["hard-1b"]["load"]["committed"]["seconds"]) for held in (earlier, shown)]
        merging = [held["load"]["seconds"] - committed["load"]["committed"]["seconds"] for held, committed in ((earlier["hard-1b"], earlier["hard-1b"]), (now["hard-1b"], shown["hard-1b"]))]
        for text in (page, hard):
            self.assertIn(f"At a billion rows both times hold one merge that was under way when the last row was committed, {merging[0]:.1f} seconds of it in the earlier and {merging[1]:.1f} in this one. Counted until every row was in the table, the two are {until[0]} and {until[1]} seconds.", text)
        self.assertIn("than the one before it; at a billion rows the list was of both sets together, the 41 first, so the sixteen were asked in one order in every round.", page)
        # Both sets of records side by side in the records' README.
        readme, shown_means = (trials / "README.md").read_text(), lambda held: " / ".join(ms(held["latency"][key]) for key in ("cold_ms", "warm_ms", "cached_ms"))
        for name, label in zip(tests, ("Hippodrome 1B", "Hard 1B", "Hard 10B")):
            other = name.replace("hard", "shaped")
            for day, held, bytes_per_row in (("20 December", earlier, earlier[name]["stored_bytes_per_row"]), ("24 December", now, now[name]["stored"]["bytes_per_row"])):
                load = held[name]["load"]
                self.assertIn(f"| {label} | {day} | {ms(load['seconds'])} | {load['rows_per_s']:,} | {ms(load.get('at_rest', load)['seconds'])} | {ms(bytes_per_row)} | {shown_means(held[name])} | {shown_means(held[other]) if other != name else ''} |\n", readme)
        load = repeat["hard-10b"]["load"]
        self.assertIn(f"{ms(load['seconds'])} seconds to the time shown, {ms(load['at_rest']['seconds'])} to the table at rest, {repeat['hard-10b']['stored_bytes_per_row']} bytes a row, and cold means of {means[0]} and {means[1]} ms.", " ".join(readme.split()))
        early = [ms(self.mean_from_the_lines(name, lambda line: line["reader"] == "keep-no-data" and line["seq"] in (1, 2))) for name in ("hard-1b", "shaped-1b")]
        self.assertIn(f"by the first three alone the sixteen's warm mean is {early[0]} ms and the 41's {early[1]}.", " ".join(readme.split()))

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

    def first_requests(self, stem, without):
        """What siglake-notes.json keeps of the first requests of both readers, from a set's request lines."""
        first = lambda line: line["seq"] == 0
        found = {"cold_ms": round(self.mean_from_the_lines(stem, first), 3), "cold_ms_without_these": round(self.mean_from_the_lines(stem, first, without), 3)}
        if stem.startswith("hard"):
            asked = [line for line in self.lines_of(stem) if first(line) and line["id"] == "H06"]
            found["cold_ms_without_these_and_H06"] = round(self.mean_from_the_lines(stem, first, [*without, "H06"]), 3)
            found["H06"] = {"cold_ms": round(statistics.median(line["ms"] for line in asked), 3), "cold_bytes": round(statistics.median(line["bytes"] for line in asked))}
        return found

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
