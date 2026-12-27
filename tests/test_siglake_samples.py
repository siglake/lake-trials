"""Tests of scripts/siglake-samples.py: the page's Siglake figures are those of the request lines in trials/records.

    python3 -m unittest discover -s tests -v
"""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
# The repository: the directory above the page's, or the page's own where the page lies at the repository's root.
REPO = ROOT if (ROOT / "trials").is_dir() else ROOT.parent
SPEC = importlib.util.spec_from_file_location("siglake_samples", ROOT / "scripts" / "siglake-samples.py")
samples = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(samples)
RECORDS = REPO / "trials" / "records"


class TheTrackedFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = samples.page_data(ROOT / "site" / "data")

    def test_every_query_figure_of_the_page_is_that_of_the_lines(self):
        _, differing, _, total = samples.compare(RECORDS, self.data)
        self.assertEqual(differing, [])
        self.assertGreater(total, 1400)

    def test_a_figure_that_is_not_the_lines_is_named(self):
        data = copy.deepcopy(self.data)
        data["hard-1b"]["questions"][1]["siglake"]["warm_gets"] += 1
        data["hippodrome-1b"]["siglake"]["latency"]["cold_ms"] += 0.1
        _, differing, _, _ = samples.compare(RECORDS, data)
        self.assertEqual([said.split(":")[0] for said in differing], ["hippodrome-1b mean cold_ms", "hard-1b H02 warm_gets"])

    def test_the_records_readme_says_what_each_file_holds(self):
        readme, compared = (RECORDS / "README.md").read_text(), {}
        for stem in (*samples.FILES, *samples.SECOND_LOAD):
            questions, _ = samples.questions_of(self.data, stem)
            held = samples.read(RECORDS, stem, questions)
            rounds = [of for asked in held.values() for of in asked.values()]
            lines = [line for of in rounds for asked in of.values() for line in asked]
            self.assertIn(f"| `{samples.sample_path(RECORDS, stem).name}` | {len(questions)} | {len(rounds[0])} | {len(rounds[0][0])} | {len(lines):,} |", readme)
            said = compared.setdefault("." in stem, {"first": 0, "lines": 0})
            said["first"] += sum(line["answer"] == "matches" for line in lines)
            said["lines"] += len(lines)
            self.assertEqual({line["answer"] for line in lines if line["seq"] == 0}, {"matches"})
        self.assertIn("was compared: {first:,} of the {lines:,} of the first five files and ".format(**compared[False]) + "{first:,} of the {lines:,} of the last two, and all of them match.".format(**compared[True]), " ".join(readme.split()))

    def test_a_run_is_written_to_its_own_files(self):
        self.assertEqual([samples.sample_path(RECORDS, stem).name for stem in ("hard-10b", "hard-10b.second-load")], ["hard-10b-siglake.samples.jsonl.gz", "hard-10b-siglake.second-load.samples.jsonl.gz"])
        with self.assertRaisesRegex(ValueError, "--write needs a run for each of"):
            samples.write(RECORDS, RECORDS, {"hard-10b": "made-up", "hard-10b.second-load": "made-up"}, self.data)

    def test_a_line_holds_what_its_result_line_held(self):
        raw = {"label": "run-meta-2", "id": "H01", "round": 1, "try": 1, "ms": 2.5, "rows": 1, "launch_to_ready_ms": 9.5,
               "stats": {"gets": 3, "bytes": 40, "plan_ms": 1.5}}
        self.assertEqual(samples.one_line(raw, 2, "keep-no-data", "all_rows", "matches"), {
            "engine": "siglake", "id": "H01", "name": "all_rows", "reader": "keep-no-data", "round": 1, "seq": 0, "phase": "cold", "ms": 2.5,
            "gets": 3, "bytes": 40, "rows": 1, "status": "answered", "answer": "matches", "launch_to_ready_ms": 9.5, "stats": {"plan_ms": 1.5}})
        with self.assertRaisesRegex(ValueError, "does not know"):
            samples.one_line({**raw, "table": "somewhere"}, 2, "keep-no-data", None, "matches")


if __name__ == "__main__":
    unittest.main()
