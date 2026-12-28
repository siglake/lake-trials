#!/usr/bin/env python3
"""Siglake's request lines: recompute the page's figures from them, or write them.

The other engines of the log tests have a sample file beside their record under
trials/records, one line a request. Siglake has no record there, since its
figures come from the rewrite's own datasets (import-trials.py), but its
request lines lie in the same directory under the same names:

  hippodrome-1b-siglake.samples.jsonl.gz   the 57 queries
  hard-1b-siglake.samples.jsonl.gz         the sixteen operations, a billion rows
  shaped-1b-siglake.samples.jsonl.gz       the 41 queries of the same table
  hard-10b-siglake.samples.jsonl.gz        the sixteen operations, ten billion rows
  shaped-10b-siglake.samples.jsonl.gz      the 41 queries of the same table

Without an argument this program computes every figure of a Siglake query that
the page's data holds (site/data) from those five files and nothing else, and
compares: each question's cold, warm and fully cached latency, its requests and
bytes of the store and the state of its answer, each set's and family's means,
the summed requests and bytes, the rounds and the number of askings. It ends
with a failure when one differs. --table prints each question's figures.

  python3 scripts/siglake-samples.py [--table]

With --write it makes the five files from the rewrite's result lines, each from
the run named for it, and then compares as above:

  python3 scripts/siglake-samples.py --records DIR --write \\
      hippodrome-1b=RUN hard-1b=RUN shaped-1b=RUN hard-10b=RUN shaped-10b=RUN

The ten billion rows were loaded a second time, a repeat and no record. Its lines
are in hard-10b-siglake.second-load.samples.jsonl.gz and
shaped-10b-siglake.second-load.samples.jsonl.gz, and no record and no place on the
page is taken from them. They are made in the same way, by themselves:

  python3 scripts/siglake-samples.py --records DIR --write \\
      hard-10b.second-load=RUN shaped-10b.second-load=RUN

What a line holds is in trials/records/README.md ("Siglake's request lines").
"""

import argparse
import gzip
import io
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[1]
# The repository: the directory above the page's, or the page's own where the page lies at the repository's root.
REPO = ROOT if (ROOT / "trials").is_dir() else ROOT.parent
MEGABYTE = 1_000_000  # the page's data gives bytes in tenths of a megabyte of 1e6 bytes
# The sample files: the test of the page's data each belongs to, and which of the test's sets of questions it holds.
FILES = {
    "hippodrome-1b": ("hippodrome-1b", None),
    "hard-1b": ("hard-1b", None), "shaped-1b": ("hard-1b", "shaped"),
    "hard-10b": ("hard-10b", None), "shaped-10b": ("hard-10b", "shaped"),
}
# The second load of the ten billion rows, a repeat: its files are written and read as the others are, and compared with nothing here.
SECOND_LOAD = ("hard-10b.second-load", "shaped-10b.second-load")
# The two ways the reader was started, by the flag it was given, and the arm of the rewrite's runs that each is.
READERS = {"meta": "keep-no-data", "kept": "defaults"}
# The rewrite's result lines, as import-trials.py reads them: a line a request, and a line a question and turn.
RESULTS = {"tries": "results/hippo-bench.jsonl", "verdicts": "results/hippo-bench-summary.jsonl"}
# Everything a result line can hold. A key that is not here is refused, so that nothing is published unread.
TRY_KEYS = {"label", "id", "round", "try", "ms", "rows", "stats", "launch_to_ready_ms", "launch_to_first_ms", "ready_gets", "ready_bytes"}
FIGURES = ("cold_ms", "warm_ms", "cached_ms", "cold_gets", "cold_bytes", "warm_gets", "warm_bytes")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def geomean(values):
    values = list(values)
    return math.exp(sum(math.log(v) for v in values) / len(values))


def sample_path(trials, stem):
    stem, dot, which = stem.partition(".")
    return trials / f"{stem}-siglake{dot}{which}.samples.jsonl.gz"


def page_data(directory):
    """The page's data of each test, by the test's id, from the files its list names."""
    listed = json.loads((directory / "runs.json").read_bytes())["tests"]
    return {test["id"]: json.loads((directory.parent / test["data"]).read_bytes()) for test in listed}


def questions_of(data, stem):
    """The questions of the page's data that a sample file holds, with what the data says of Siglake over them."""
    test, chosen = FILES[stem.partition(".")[0]]
    data = data[test]
    if chosen:
        data = next(s for s in data["sets"] if s["id"] == chosen)
    return {q["id"]: q for q in data["questions"]}, data["siglake"]


def one_line(raw, turn, reader, name, answer):
    """A result line as the sample files have it. Nothing measured is changed or left out."""
    require(set(raw) <= TRY_KEYS, f"a result line of {raw['label']} holds {sorted(set(raw) - TRY_KEYS)}, which this program does not know")
    # Since 1.0.3 a reader's counts hold one group of numbers: what it planned to read before it read.
    counts = [*(v for k, v in raw["stats"].items() if k != "planned"), *raw["stats"].get("planned", {}).values()]
    require(raw["round"] == 1 and all(isinstance(v, (int, float)) for v in counts), f"{raw['label']} {raw['id']} is not a line of numbers of one round")
    stats = dict(raw["stats"])
    first = raw["try"] == 1
    line = {"engine": "siglake", "id": raw["id"]}
    if name:
        line["name"] = name
    line.update({"reader": reader, "round": turn - 1, "seq": raw["try"] - 1,
                 "phase": "cold" if first else "warm" if reader == "keep-no-data" else "cached",
                 "ms": raw["ms"], "gets": stats.pop("gets"), "bytes": stats.pop("bytes"), "rows": raw["rows"], "status": "answered",
                 # The answer of a turn's first request was compared with the reference; the later ones were not.
                 "answer": answer if first else "not compared"})
    line.update({key: raw[key] for key in ("launch_to_ready_ms", "ready_gets", "ready_bytes", "launch_to_first_ms") if key in raw})
    return {**line, "stats": stats}


def write(source, trials, runs, data):
    """The sample files from the result lines of the runs named, in the order the questions were asked."""
    require(set(runs) in (set(FILES), set(SECOND_LOAD)), f"--write needs a run for each of {', '.join(FILES)}, or for each of {' and '.join(SECOND_LOAD)}")
    label = re.compile(r"(%s)-(%s)-(\d+)" % ("|".join(sorted({re.escape(r) for r in runs.values()}, key=len, reverse=True)), "|".join(READERS)))
    found = {}
    for key, path in RESULTS.items():
        found[key] = []
        with open(source / path, "rb") as lines:
            for line in lines:
                if any(f'"{run}-'.encode() in line for run in set(runs.values())):
                    held = json.loads(line)
                    match = label.fullmatch(held["label"])
                    if match:
                        found[key].append((match[1], match[2], int(match[3]), held))
    answers = {}
    for run, arm, turn, held in found["verdicts"]:
        require((run, arm, turn, held["id"]) not in answers, f"{held['label']} was asked twice")
        answers[run, arm, turn, held["id"]] = held["answer"]
    for stem, run in runs.items():
        questions, _ = questions_of(data, stem)
        out = [one_line(held, turn, READERS[arm], questions[held["id"]]["name"], answers[run, arm, turn, held["id"]])
               for name, arm, turn, held in found["tries"] if name == run and held["id"] in questions]
        require(out, f"no line of {run} is of {stem}")
        packed = io.BytesIO()
        with gzip.GzipFile(fileobj=packed, mode="wb", compresslevel=9, mtime=0) as file:
            file.write("".join(json.dumps(line, separators=(",", ":")) + "\n" for line in out).encode())
        sample_path(trials, stem).write_bytes(packed.getvalue())
        print(f"{sample_path(trials, stem).name}: {len(out)} requests, {len(packed.getvalue()):,} bytes")


def read(trials, stem, questions):
    """The requests of a sample file by reader, question and round, each round's in the order they were asked."""
    held = {}
    with gzip.open(sample_path(trials, stem), "rt", encoding="utf-8") as lines:
        for line in map(json.loads, lines):
            asked = held.setdefault(line["reader"], {}).setdefault(line["id"], {}).setdefault(line["round"], [])
            require(line["seq"] == len(asked), f"{stem}: a request of {line['id']} is missing or out of its order")
            asked.append(line)
    require(set(held) == set(READERS.values()), f"{stem}: its requests are not of the two readers")
    for reader, asked in held.items():
        require(set(asked) == set(questions), f"{stem}: its questions are not the page's")
        shapes = {(tuple(rounds), tuple(len(r) for r in rounds.values())) for rounds in asked.values()}
        require(len(shapes) == 1 and len(set(next(iter(shapes))[1])) == 1, f"{stem}: its questions were not asked equally often")
    return held


def figures(held, published_rule):
    """Each question's figures by the rule of the test, unrounded.

    Cold is the median of the rounds' first requests of a reader that keeps no data between requests. On the
    hard corpus warm is the median of all its later requests, and the requests and bytes are medians over the
    same. On Hippodrome the rule is the publisher's: warm is the lower of the medians of the second requests
    and of the third, and the requests and bytes are those of the first round's first and second request.
    Fully cached is the warm figure of a reader with its defaults.
    """
    def again(rounds):
        if published_rule:
            return min(median(r[n]["ms"] for r in rounds) for n in range(1, len(rounds[0])))
        return median(one["ms"] for r in rounds for one in r[1:])

    found = {}
    for ident in held["keep-no-data"]:
        plain, kept = (list(held[reader][ident].values()) for reader in ("keep-no-data", "defaults"))
        cold = [plain[0][0]] if published_rule else [r[0] for r in plain]
        warm = [plain[0][1]] if published_rule else [one for r in plain for one in r[1:]]
        every = [one for r in plain + kept for one in r]
        right = all(one["status"] == "answered" for one in every) and all(r[0]["answer"] == "matches" for r in plain + kept)
        found[ident] = {
            "cold_ms": median(r[0]["ms"] for r in plain), "warm_ms": again(plain), "cached_ms": again(kept),
            "cold_gets": median(one["gets"] for one in cold), "cold_bytes": median(one["bytes"] for one in cold),
            "warm_gets": median(one["gets"] for one in warm), "warm_bytes": median(one["bytes"] for one in warm),
            "answer": "matches" if right else "differs",
        }
    return found


def shown(key, value):
    """A figure as the page's data rounds it: a tenth of a millisecond, whole requests, a tenth of a megabyte."""
    if key.endswith("_ms"):
        return round(value, 1)
    return round(value) if key.endswith("_gets") else round(round(value / MEGABYTE, 1) * MEGABYTE)


def compare(trials, data, table=False):
    """Every figure of a Siglake query in the page's data beside the one its request lines give."""
    said, differing, absent, total, kept = [], [], [], 0, {}

    def beside(where, stated, computed):
        nonlocal total
        if stated is None:
            absent.append(f"{where}: the page's data has none, the lines give {computed:,}")
            return
        total += 1
        if stated != computed:
            differing.append(f"{where}: the page's data has {stated!r}, the lines give {computed!r}")

    for stem, (test, chosen) in FILES.items():
        questions, own = questions_of(data, stem)
        held = read(trials, stem, questions)
        exact = figures(held, data[test]["published_field"])
        kept[stem] = exact
        for ident, q in questions.items():
            for key in FIGURES:
                beside(f"{stem} {ident} {key}", q["siglake"][key], shown(key, exact[ident][key]))
            beside(f"{stem} {ident} answer", q["siglake"]["answer"], exact[ident]["answer"])
        means = lambda ids: {key: round(geomean(exact[i][key] for i in ids), 1) for key in ("cold_ms", "warm_ms", "cached_ms")}
        for key, value in means(questions).items():
            beside(f"{stem} mean {key}", own["latency"][key], value)
        for family, stated in (own.get("families") or {}).items():
            for key, value in means([i for i, q in questions.items() if q["family"] == family]).items():
                beside(f"{stem} {family} mean {key}", stated[key], value)
        for key in FIGURES[3:]:
            beside(f"{stem} sum {key}", own["object_reads"][key], sum(shown(key, one[key]) for one in exact.values()))
        rounds = next(iter(held["keep-no-data"].values()))
        beside(f"{stem} rounds", own["turns"], len(rounds))
        beside(f"{stem} questions matching", own["checked"]["matching"], sum(one["answer"] == "matches" for one in exact.values()))
        if "asks" in own:
            beside(f"{stem} askings a round", own["asks"], len(rounds[0]))
        lines = sum(len(r) for asked in held.values() for of in asked.values() for r in of.values())
        said.append(f"{stem}: {len(questions)} questions, {lines} requests, " + ", ".join(
            f"{name} {means(questions)[key]} ms" for name, key in (("cold", "cold_ms"), ("warm", "warm_ms"), ("fully cached", "cached_ms"))))
        if table:
            said.append("  " + "\t".join(("id", *FIGURES, "answer")))
            said += ["  " + "\t".join([ident, *(str(shown(key, one[key])) for key in FIGURES), one["answer"]]) for ident, one in exact.items()]
    # The billion rows' two sets were asked in the same rounds, and the data states their means together too.
    both = data["hard-1b"]["siglake"].get("all_questions")
    if both:
        every = [*kept["hard-1b"].values(), *kept["shaped-1b"].values()]
        for key in ("cold_ms", "warm_ms", "cached_ms"):
            beside(f"hard-1b both sets mean {key}", both[key], round(geomean(one[key] for one in every), 1))
        beside("hard-1b both sets matching", both["matching"], sum(one["answer"] == "matches" for one in every))
    return said, differing, absent, total


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--records", type=Path,
                        help="with --write: directory of Limnion's own run records, which hold the result lines and are not published")
    parser.add_argument("--trials", type=Path, default=REPO / "trials/records", help="directory of the sample files (default: this repository's trials/records)")
    parser.add_argument("--data", type=Path, default=ROOT / "site/data", help="the page's data (default: site/data)")
    parser.add_argument("--table", action="store_true", help="print each question's figures")
    parser.add_argument("--write", nargs="+", metavar="FILE=RUN", help="make the sample files from the result lines of the runs named")
    args = parser.parse_args()
    if args.write and not args.records:
        parser.error("--write reads the result lines: name their directory with --records")
    data = page_data(args.data)
    if args.write:
        write(args.records, args.trials, dict(pair.split("=", 1) for pair in args.write), data)
    said, differing, absent, total = compare(args.trials, data, args.table)
    print("\n".join(said + absent + differing))
    print(f"{total - len(differing)} of {total} figures of the page's data are those of the request lines")
    return 1 if differing else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, ValueError, TypeError, StopIteration, OSError) as error:
        sys.exit(f"Failed: {error!r}")
