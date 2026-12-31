#!/usr/bin/env python3
"""Build the benchmarks site's data files from the tests' definitions and their records.

    python3 web/scripts/build_data.py            # write web/site/data
    python3 web/scripts/build_data.py --check    # rebuild and compare with the tracked files

`web/definitions.json` says what each test is. The figures come from records:

  * the log tests from the Lake Trials page's data files
    (`site/data`), which its own importer makes and checks:
    Siglake's own figures, the questions and the published field. The other
    engines of the hard log test are read from the trials tree's records
    (`trials/records/*.json`, each with the settings file beside it) by that
    importer's own reading of a record;
  * the agent-trace and the metrics test from `trials/<test>/records/*.json`,
    one file for each size and engine, in the shape of the hard log test's
    records (see web/README.md); their questions from `web/sources`, where
    `collect_questions.py` keeps them. Where a test set an engine up in more
    than one way, its definition lists the arrangements and says which one
    stands in the ranking; the others are listed under it and have no place.

Beside each test's JSON file it writes the tables of the page as CSV, one
file for each table, test, size and set of questions: the load and storage
figures of every record, the standings, the families' means and every
question's times and answer. A CSV holds the figures of the JSON file, with
the same digits: RFC 4180, UTF-8, one header row, the unit in a column's name.

Nothing in the output is typed by hand: run this again when a record changes.
The figures of Datadog BYOC are its publisher's, and no other record of it is
read.
"""
import argparse
import csv
import hashlib
import importlib.util
import io
import json
import math
import os
import pathlib
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.normpath(os.path.join(HERE, ".."))
REPO = os.path.normpath(os.path.join(WEB, ".."))
# The Lake Trials page's directory: `lake-trials` where the tree has one, and the repository's root where the
# page lies there, as it does in the public repository.
PAGE = os.path.join(REPO, "lake-trials") if os.path.isdir(os.path.join(REPO, "lake-trials", "site")) else REPO
MIB = 1 << 20
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]

# Strings that must never reach a public file: infrastructure identifiers and private paths.
# Twelve digits standing alone are an account's number, except in a question's own text,
# where a time or a length of time in nanoseconds is written so, and except inside a
# SHA-256, whose 64 hexadecimal digits are set aside before a string is searched.
PRIVATE_WORDS = r"/home/|s3://|arn:aws|amazonaws|\bip-\d+-\d+"
PRIVATE = re.compile(r"(?<![\d.])\d{12}(?![\d.])|" + PRIVATE_WORDS, re.IGNORECASE)
PRIVATE_IN_A_QUESTION = re.compile(PRIVATE_WORDS, re.IGNORECASE)
SHA256 = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
# Datadog BYOC by its publisher's other name: its figures are read from the publisher's files only.
PUBLISHERS_ONLY = re.compile(r"cloud\s*prem", re.IGNORECASE)


class Refused(Exception):
    """A source the site must not publish, or one that does not hold together."""


def require(condition, message):
    if not condition:
        raise Refused(message)


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def sha256_of(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def geomean(values):
    values = [v for v in values if number(v) and v > 0]
    # Summed exactly and kept to a microsecond, so that every Python on every machine writes the same digits.
    return round(math.exp(math.fsum(math.log(v) for v in values) / len(values)), 3) if values else None


def held(path):
    """Whether a path lies under a directory named `held`."""
    return "held" in os.path.normpath(os.path.abspath(path)).split(os.sep)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def strings(value, question=False):
    """Every string of a value, keys included, each with whether it is the text of a question."""
    if isinstance(value, str):
        yield value, question
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield key, False
            yield from strings(inner, question or key == "forms")
    elif isinstance(value, list):
        for inner in value:
            yield from strings(inner, question)


def screened(value, what):
    """The value, unless one of its strings is a private identifier."""
    for text, question in strings(value):
        if (PRIVATE_IN_A_QUESTION if question else PRIVATE).search(SHA256.sub(" ", text)):
            raise Refused("%s would publish a private identifier: %r" % (what, text[:120]))
    return value


def shown_engine(record, what):
    """The record; the figures of Datadog BYOC are read from its publisher's files only."""
    named = " ".join(str(record.get(key) or "") for key in ("engine", "name", "version"))
    if record["origin"]["kind"] != "published" and PUBLISHERS_ONLY.search(named):
        raise Refused("%s is not read: the figures of Datadog BYOC are its publisher's" % what)
    return record


# ---------------------------------------------------------------- questions


def family_means(questions, answers, keys=("cold_ms", "warm_ms", "cached_ms")):
    """Geometric means of an engine's medians, family by family, over the questions it has a figure for."""
    means = {}
    for question in questions:
        family = question.get("family")
        if family is None:
            continue
        entry = means.setdefault(family, {"asked": 0, "of": 0, "_values": {key: [] for key in keys}})
        entry["of"] += 1
        answer = answers.get(question["id"]) or {}
        if number(answer.get("cold_ms")) or number(answer.get("warm_ms")):
            entry["asked"] += 1
            for key in keys:
                if number(answer.get(key)):
                    entry["_values"][key].append(answer[key])
    for entry in means.values():
        values = entry.pop("_values")
        for key in keys:
            if values[key] and len(values[key]) == entry["asked"]:
                entry[key] = geomean(values[key])
    return means


def family_list(declared, questions):
    """The families of a set in their declared order, each with its count; undeclared ones follow in the order met."""
    counts, order = {}, []
    for question in questions:
        family = question.get("family")
        if family is None:
            continue
        if family not in counts:
            order.append(family)
        counts[family] = counts.get(family, 0) + 1
    labels = {entry["id"]: entry["label"] for entry in declared or []}
    notes = {entry["id"]: entry["note"] for entry in declared or [] if entry.get("note")}
    listed = [family for family in labels if family in counts] + [family for family in order if family not in labels]
    return [{"id": family, "label": labels.get(family, family), "count": counts[family], **({"note": notes[family]} if family in notes else {})} for family in listed]


# ------------------------------------------------- the Lake Trials page's files


def reads_of(source, questions):
    """What was read from the store, summed, and the number of questions the sums are over."""
    source = source or {}
    reads = {key: source.get(key) for key in ("cold_gets", "cold_bytes", "warm_gets", "warm_bytes")}
    return {**reads, "questions": questions} if any(number(value) for value in reads.values()) else None


def release_date(definitions, release, measured):
    """The date of Siglake's record: the release's, which the file's own words must agree with.

    A release whose tests were loaded on more days than one has a list of them, and the file's words say which is this record's.
    """
    ours = next(engine for engine in definitions["engines"] if engine.get("ours"))
    dates = ours.get("releases", {}).get(release)
    require(dates, "definitions.json names no date for release %s" % release)
    dates = [dates] if isinstance(dates, str) else dates
    for date in dates:
        year, month, day = (int(part) for part in date.split("-"))
        if measured.startswith("%d %s," % (day, MONTHS[month - 1])):
            return date
    raise Refused("the record says %r and the release's date is %s" % (measured, " or ".join(dates)))


def siglake_answers(questions):
    answers = {}
    for question in questions:
        mine = question.get("siglake")
        if not mine:
            continue
        right = mine.get("answer") == "matches"
        entry = {"status": "right" if right else str(mine.get("answer") or "no answer")}
        for key in ("cold_ms", "warm_ms", "cached_ms", "cold_gets", "cold_bytes", "warm_gets", "warm_bytes"):
            if number(mine.get(key)):
                entry[key] = mine[key]
        answers[question["id"]] = entry
    return answers


def siglake_set(source, questions, object_reads, declared):
    latency = source["latency"]
    checked = source.get("checked") or {}
    answers = siglake_answers(questions)
    entry = {
        # The release's warm requests are asked of a reader with its data caches off: it keeps nothing of a table's data on the machine.
        "warm_from_local_disk": False,
        "rounds": source.get("turns"),
        "latency": {"asked": latency["questions"], "of": len(questions), "cold_ms": latency.get("cold_ms"), "warm_ms": latency.get("warm_ms"), "cached_ms": latency.get("cached_ms")},
        "checked": {"right": checked.get("matching"), "of": len(questions)},
        "reads": reads_of(object_reads, latency["questions"]),
        "questions": answers,
    }
    if source.get("families"):
        entry["families"] = {family: {"asked": figures["questions"], "of": figures["of"], "cold_ms": figures.get("cold_ms"), "warm_ms": figures.get("warm_ms"), "cached_ms": figures.get("cached_ms")}
                             for family, figures in source["families"].items()}
    else:
        entry["families"] = family_means(questions, answers)
    # What the file says beside a mean that is not to be read alone, and that a set was asked apart.
    notes = [source["notes"][kind]["text"] for kind in ("cold", "warm") if kind in (source.get("notes") or {})]
    if source.get("apart"):
        notes.append("This set was asked in rounds of its own, apart from the other set of the same table.")
    if notes:
        entry["notes"] = notes
    stated, mine = entry["latency"]["cold_ms"], geomean([a.get("cold_ms") for a in answers.values()])
    if number(stated) and mine and latency["questions"] == len(answers):
        require(abs(mine - stated) / stated < 0.02, "the stated cold mean %s is not the mean of the questions' %s" % (stated, round(mine, 1)))
    return entry


def settled_of(load):
    """When a load's table was at rest, where that is told beside a load time that ended before it.

    Another engine's record waits for quiet and counts that wait, `quiet_seconds`. The release's time is
    that of its last merge, with its server's own waits before it and nothing after it.
    """
    rest = load.get("at_rest") or {}
    if number(rest.get("seconds")):
        return {"seconds": rest["seconds"], "quiet_seconds": 0, "per_s": rest["rows_per_s"]}
    if number(load.get("settled_seconds")) and number(load.get("quiet_seconds")):
        return {"seconds": load["settled_seconds"], "quiet_seconds": load["quiet_seconds"]}
    return None


def siglake_record(definitions, data, per_unit_bytes):
    own = data["siglake"]
    load, stored, machine = own["load"], own["stored"], own["machine"]
    rate = load.get("rows_per_s")
    if number(rate) and number(load.get("mib_per_s")) and per_unit_bytes:
        require(abs(rate * per_unit_bytes / MIB - load["mib_per_s"]) <= 1.0, "the MiB/s of the load is not its rows/s as OTLP")
    return {
        "engine": "siglake",
        "name": "Siglake",
        "version": own["release"],
        "date": release_date(definitions, own["release"], own["measured"]),
        "origin": {"kind": "own"},
        "machine": {"instance": machine["instance"], "description": machine.get("description"), "region": machine.get("region")},
        "load": {
            "per_s": rate, "mib_per_s": load.get("mib_per_s"),
            "ack_per_s": load.get("acknowledged_rows_per_s"), "ack_mib_per_s": load.get("acknowledged_mib_per_s"),
            "seconds": load.get("seconds"), "engine_cpu_seconds": load.get("engine_cpu_seconds"),
            "until": load.get("until"), **({"settled": settled_of(load)} if settled_of(load) else {}),
        },
        "stored": {
            "bytes": stored.get("bytes"), "per_unit": stored.get("bytes_per_row"),
            "data_per_unit": stored.get("data_bytes_per_row"), "index_per_unit": stored.get("index_bytes_per_row"),
            "objects": {"kind": "files", "count": stored.get("files")},
        },
        "counted": (own.get("checked") or {}).get("counted_rows"),
        "sets": {},
        "notes": [own["notes"]["load"]["text"]] if "load" in (own.get("notes") or {}) else [],
        **({"marked": [marked(mark) for mark in own["marks"]]} if own.get("marks") else {}),
    }


def right_of(answers, questions):
    """How many of a set's questions an engine answered right: a question is right when every request of it was.

    The requests behind the count stay beside it, for the record's detail. They are summed over every
    question that was asked, so a question that failed part of the way keeps the requests it was sent.
    """
    requests = [answer["requests"] for answer in answers.values() if number(answer.get("requests"))]
    equal = [answer["answers_equal"] for answer in answers.values() if number(answer.get("answers_equal"))]
    checked = {"right": sum(1 for answer in answers.values() if answer["status"] == "right"), "of": len(questions),
               "requests": sum(requests) if requests else None, "equal": sum(equal) if equal else None}
    return checked


def trial_answers(operations):
    answers = {}
    for operation in operations:
        if not operation.get("asked", True):
            answers[operation["id"]] = {"status": "not asked", "reason": operation.get("reason")}
            continue
        entry = {key: operation[key] for key in ("requests", "answers_equal", "cold_ms", "cold_p95_ms", "warm_ms", "warm_p95_ms", "cold_gets", "cold_bytes", "warm_gets", "warm_bytes", "warm_cpu_seconds", "ready_seconds")
                 if number(operation.get(key))}
        if operation.get("failed"):
            entry["status"] = {"timeout": "no answer", "wrong_answer": "wrong", "ended_engine": "ended the engine"}.get(operation["failed"], str(operation["failed"]))
            entry["reason"] = {"timeout": "a request was not answered within its deadline", "wrong_answer": "an answer was not the reference answer"}.get(operation["failed"])
            if operation.get("ended_engine"):
                # A request of it ended the engine's own process, and the record says how.
                entry["ended_engine"] = operation["ended_engine"]
                entry["reason"] = operation["reason"]
            if operation.get("refused_itself"):
                entry["reason"] = operation["reason"]
            for key in ("cold_ms", "warm_ms", "cold_p95_ms", "warm_p95_ms"):
                entry.pop(key, None)
        else:
            entry["status"] = "right" if entry.get("requests") and entry.get("answers_equal") == entry.get("requests") else "wrong"
        answers[operation["id"]] = entry
    return answers


def trial_set(source, questions):
    latency = source["latency"]
    answers = trial_answers(source["operations"])
    entry = {
        "rounds": source.get("rounds"),
        "rule": source.get("protocol"),
        "latency": {"asked": latency["questions"], "of": len(questions), "cold_ms": latency.get("cold_ms"), "warm_ms": latency.get("warm_ms")},
        "checked": right_of(answers, questions),
        # The record's sums are over the questions its mean is over: those that passed.
        "reads": reads_of(source.get("object_reads"), latency["questions"]),
        "questions": answers,
    }
    if source.get("families"):
        entry["families"] = {family: {"asked": figures["questions"], "of": figures["of"], "cold_ms": figures.get("cold_ms"), "warm_ms": figures.get("warm_ms")}
                             for family, figures in source["families"].items()}
    else:
        entry["families"] = family_means(questions, answers, keys=("cold_ms", "warm_ms"))
    # Of most records every request was compared with the reference. Where fewer were, the counts are of those, and this says which.
    if source.get("compared"):
        entry["compared"] = source["compared"]
    # Whether its repeats read a local disk is said only where it is known: a record that does not tell it has no such key.
    if isinstance(source.get("warm_from_local_disk"), bool):
        entry["warm_from_local_disk"] = source["warm_from_local_disk"]
    return entry


def trial_record(source, per_unit_bytes, units):
    # An engine whose load did not complete has no table: nothing in its record's load or stored is a figure.
    load, stored = source["load"], source["stored"] or {}
    rate = load.get("rows_per_s")
    setup = source.get("setup") or {}
    adapter = source.get("adapter") or {}
    name = source["label"]
    machine = re.sub(r"^one\s+", "", source.get("machine") or "")
    record = {
        "engine": source["id"],
        "name": name,
        "version": source.get("version"),
        "full_name": source.get("engine"),
        "date": source.get("collected"),
        "origin": {"kind": "trial"},
        "machine": {"instance": machine, "region": source.get("region")},
        "load": {
            "per_s": rate,
            "mib_per_s": rate * per_unit_bytes / MIB if number(rate) and per_unit_bytes else None,
            "seconds": load.get("seconds"), "settled_seconds": load.get("settled_seconds"),
            **({"settled": settled_of(load)} if settled_of(load) else {}),
            "until": load.get("until"), "input": (load.get("input") or {}).get("what"),
            **({"engine_cpu_seconds": load["engine_cpu_seconds"]} if number(load.get("engine_cpu_seconds")) else {}),
        },
        "stored": {
            "bytes": stored.get("bytes"), "per_unit": stored.get("bytes_per_row"),
            "objects": stored.get("units"),
        },
        "setup": {key: value for key, value in (("licence", setup.get("licence")), ("adapter", adapter.get("of")), ("settings_of", adapter.get("settings_of"))) if value},
        "sets": {},
        "notes": list(source.get("notes") or []),
    }
    if number(stored.get("bytes")) and units:
        require(abs(stored["bytes"] / units - stored["bytes_per_row"]) < 0.01, "%s: stored bytes a row is not its bytes over its rows" % name)
    if did_not_load(record, load):
        attempts = "%d attempt%s" % (len(load["attempts"]), "" if len(load["attempts"]) == 1 else "s")
        record["load"].update(completed=False, attempts=load["attempts"], until="it did not complete, in %s" % attempts)
        record["marks"] = {"who": "Load did not complete: no table, so nothing was asked. Not ranked", "load": "Did not complete, in %s" % attempts, "stored": "No table"}
        record["said"] = [{"kind": "load", "text": "%s: its load did not complete, in %s, so it has no table, was asked nothing and has no place. %s" % (
            name, attempts, " ".join(map(record_reader().attempt_text, load["attempts"])))}]
    if source.get("marks"):
        record["marked"] = [marked(mark) for mark in source["marks"]]
        for mark in source["marks"]:
            if mark["kind"] == "load_machine_changed":
                # The table was made on another machine than the one its questions were asked on: said beside the load's rate, and not
                # beside what is stored, which is bytes whichever machine wrote them.
                machine = mark["stated"]["load_machine"]
                record["load"].update(ranked=False, machine={"instance": machine, "memory_gib": mark["stated"]["load_machine_memory_gib"]})
                record["marks"] = {"load": "Not ranked: made on %s" % machine}
            elif mark["kind"] == "load_disk_added":
                # The same of a table made on the test's machine with a disk added to it, which the machine's price does not hold.
                record["load"].update(ranked=False, added_disk=mark["stated"]["added_disk"])
                record["marks"] = {"load": "Not ranked: made with %s" % mark["stated"]["added_disk"]}
        require(any(not mark["load_ranked"] for mark in source["marks"]) == (record["load"].get("ranked") is False), "%s: this program does not know the mark that takes its load out of the ranks" % name)
    return record


def marked(mark):
    """A mark of a record as the importer words it: what the record was made with that is not the test's rule or its engine's earlier settings."""
    entry = {key: mark[key] for key in ("kind", "line", "load_ranked", "differs", "why", "means", "reading", "text") if key in mark}
    earlier = mark.get("earlier_attempt")
    if earlier:
        entry["earlier_attempt"] = {"path": "trials/records/" + earlier["file"], "date": earlier["collected"], "units": earlier["rows"], "machine": earlier["machine"],
                                    "ended": " ".join(map(record_reader().attempt_text, earlier["attempts"]))}
        if earlier.get("temporary_directory"):
            entry["earlier_attempt"]["ended"] = "Its temporary files were on %s. %s" % (earlier["temporary_directory"], entry["earlier_attempt"]["ended"])
    return entry


def did_not_load(record, load=None):
    """Whether a record is of an engine whose load did not complete."""
    return (load or record["load"]).get("completed") is False


def published_record(key, source, cohort, questions, per_unit_bytes):
    name = source["label"]
    engine = {"quickwit": "datadog-byoc"}.get(key, key)
    answers = {}
    for qid, figures in source["queries"].items():
        entry = {"status": "published"}
        for mine, theirs in (("cold_ms", "cold_ms"), ("warm_ms", "hot_ms"), ("cold_gets", "cold_gets"), ("warm_gets", "hot_gets"), ("cold_bytes", "cold_bytes"), ("warm_bytes", "hot_bytes"),
                             ("cold_cpu_seconds", "cold_cpu_seconds"), ("warm_cpu_seconds", "hot_cpu_seconds")):
            if number(figures.get(theirs)):
                entry[mine] = figures[theirs]
        answers[qid] = entry
    require(set(answers) == {question["id"] for question in questions}, "%s: the published queries are not the test's" % name)
    rate = source.get("throughput")
    rounds = source.get("round_data") or []
    files = [(label, entry) for label, entry in [("Results", source.get("result_data")), ("Load", source.get("load_data"))] + [("Round %d" % (at + 1), entry) for at, entry in enumerate(rounds)]
             if entry and entry.get("url")]
    said = source.get("warm_is")
    if said:
        files.append(("The run set's README", said))
    return {
        "engine": engine,
        "name": name,
        "version": source.get("version"),
        "date": source.get("measurement_date"),
        "origin": {"kind": "published", "publisher": cohort["publisher"], "url": cohort["benchmark_url"], "revision": cohort.get("data_revision"),
                   "files": [{"label": label, "url": entry["url"], "sha256": entry.get("sha256")} for label, entry in files]},
        "machine": {"instance": cohort.get("hardware"), "region": cohort.get("region")},
        "load": {
            "per_s": rate, "mib_per_s": rate * per_unit_bytes / MIB if number(rate) and per_unit_bytes else None,
            "seconds": source.get("load_wall"), "engine_cpu_seconds": source.get("engine_cpu"),
            "until": source.get("load_until"),
        },
        "stored": {
            "bytes": source.get("live_bytes"),
            "per_unit": source["live_bytes"] / source["rows"] if number(source.get("live_bytes")) and source.get("rows") else None,
            "objects": source.get("layout_units"),
        },
        "sets": {
            "queries": {
                "rounds": source.get("rounds"),
                "latency": {"asked": len(answers), "of": len(questions), "cold_ms": source.get("cold_ms"), "warm_ms": source.get("hot_ms")},
                "checked": None,
                "reads": reads_of({"cold_gets": source.get("cold_gets"), "cold_bytes": source.get("cold_bytes"), "warm_gets": source.get("hot_gets"), "warm_bytes": source.get("hot_bytes")}, len(answers)),
                "families": family_means(questions, answers, keys=("cold_ms", "warm_ms")),
                "warm_from_local_disk": source["warm_from_local_disk"],
                "questions": answers,
            }
        },
        "notes": [text for text in (source.get("ingestion"), source.get("storage_telemetry"), "%s says in its run set's README: \u201c%s\u201d" % (cohort["publisher"], said["quotation"]) if said else None) if text],
    }


def field_run(source, questions, per_unit_bytes):
    """An engine of the published workload that this repository's harness ran: the published field's terms, and no figure of the publisher's."""
    asked = [{"id": qid, "requests": source["rounds"], "answers_equal": figures.get("compared_equal", source["rounds"]), **({"failed": figures["failed"]} if "failed" in figures else {}), **{mine: figures.get(theirs) for mine, theirs in (
        ("cold_ms", "cold_ms"), ("warm_ms", "hot_ms"), ("cold_gets", "cold_gets"), ("warm_gets", "hot_gets"), ("cold_bytes", "cold_bytes"), ("warm_bytes", "hot_bytes"))}} for qid, figures in source["queries"].items()]
    require({operation["id"] for operation in asked} == {question["id"] for question in questions}, "%s: the queries of its run are not the test's" % source["label"])
    over = source.get("part") or {"questions": len(asked), **source}
    require(over["questions"] == source["checked"]["right"] == sum(1 for operation in asked if "failed" not in operation), "%s: its means are not over the queries it answered right" % source["label"])
    units = source["layout_units"]
    return trial_record({
        "id": source["id"], "label": source["label"], "engine": source["engine"], "version": source["version"], "collected": source["measurement_date"],
        "machine": source["machine"], "region": source["region"], "adapter": {"of": "SearchBench", "settings_of": "the published Datadog BYOC column"},
        "load": {"rows_per_s": source["throughput"], "seconds": source["load_wall"], "until": source["load_until"], "engine_cpu_seconds": source["engine_cpu"]},
        "stored": {"bytes": source["live_bytes"], "bytes_per_row": source["live_bytes"] / source["rows"], "units": units},
        "notes": source["notes"], "marks": source.get("marks"),
    }, per_unit_bytes, source["rows"]) | {"sets": {"queries": trial_set({
        "rounds": source["rounds"], "protocol": source["rule"][0].upper() + source["rule"][1:] + ".", "operations": asked, "compared": "one answer a round",
        "latency": {"questions": over["questions"], "cold_ms": over["cold_ms"], "warm_ms": over["hot_ms"]},
        "object_reads": {"cold_gets": over["cold_gets"], "cold_bytes": over["cold_bytes"], "warm_gets": over["hot_gets"], "warm_bytes": over["hot_bytes"]}, "warm_from_local_disk": False,
    }, questions)}}


def question_of(source, reference, forms):
    """A question as the site keeps it: what it is, and how it is written for each engine."""
    written = {}
    if source.get("sql"):
        written[reference["id"]] = {"text": source["sql"]}
    if source.get("siglake_sql"):
        written["siglake"] = {"text": source["siglake_sql"]}
    for engine, mine in forms.items():
        if source["id"] in mine:
            written[engine] = mine[source["id"]]
    return {"id": source["id"], "name": source.get("name"), "family": source.get("family"), "description": source.get("description"), "forms": written}


def record_reader():
    """The Lake Trials importer, whose reading of a trial record is the one reading of it in this repository."""
    path = os.path.join(PAGE, "scripts", "import-trials.py")
    spec = importlib.util.spec_from_file_location("lake_trials_importer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def other_engines(test_id, data, second, records):
    """The other engines of a hard log test, from the trials tree's own records of it.

    A record is <test>-<engine>.json and, for the second set of questions, <set>-<rows>-<engine>.json, with the
    settings file of the run beside it. Returns the engines of the test's operations, those of its second set,
    and the SHA-256 of every file that was read.
    """
    require(not held(records), "%s lies under a directory named held and is not read" % records)
    reader = record_reader()
    spec = next((spec for spec in reader.TESTS if spec["id"] == test_id), None)
    require(spec is not None, "the Lake Trials importer does not know the test %r" % test_id)
    directory = pathlib.Path(records)
    try:
        kept, found, passed = reader.load_records(directory, spec)
        blocks = {key: reader.engine_block(key, record, environment, data["rows"], [(q["id"], q["name"]) for q in data["questions"]], kept)
                  for key, (record, environment) in found.items()}
        shaped = []
        if second:
            more, found, also = reader.load_records(directory, spec, spec["second"])
            kept, passed = {**kept, **more}, passed + also
            base = {key: {**block, "record": "%s-%s.json" % (spec["id"], key)} for key, block in blocks.items()}
            wanted = [(q["id"], q["description"], q["family"]) for q in second["questions"]]
            # Whether an engine's reference answers are the ones Siglake's were compared with is the Lake Trials page's to say: it is not read here.
            shaped = [reader.set_engine_block(key, record, data["rows"], wanted, base.get(key), lambda truth: None) for key, (record, _) in found.items()]
    except ValueError as refusal:
        raise Refused("%s: %s" % (records, refusal))
    # What the Lake Trials importer does not read, and says so, is refused here.
    require(not passed, "%s: %s" % (records, "; ".join(passed)))
    return list(blocks.values()), shaped, {name: hashlib.sha256(contents).hexdigest() for name, contents in kept.items()}


def recipe_of(corpus, test_id, root=REPO):
    """A corpus as the page shows it: an entry of its recipe is a link into the repository only where its path is in the tree.

    An entry whose path is not there yet is shown as its label and the words of its `until`, and is no link.
    One with neither the path nor the words is refused, so that no link of the page leads nowhere.
    """
    if not corpus.get("recipe"):
        return corpus
    shown = []
    for entry in corpus["recipe"]:
        if "path" not in entry:
            shown.append({key: value for key, value in entry.items() if key != "until"})
        elif os.path.exists(os.path.join(root, entry["path"])):
            shown.append({"label": entry["label"], "path": entry["path"]})
        else:
            require(entry.get("until"), "%s: its recipe links %s, which is not in the tree, and gives no words to stand in the link's place (until)" % (test_id, entry["path"]))
            shown.append({"label": entry["label"], "note": entry["until"]})
    return {**corpus, "recipe": shown}


def lake_trials(definitions, test, directory, queries, trials_tree=None):
    """A log test from the Lake Trials page's data files, and the other engines of a hard test from the trials tree's records."""
    runs = {entry["id"]: entry for entry in read_json(os.path.join(directory, "runs.json"))["tests"]}
    field = read_json(os.path.join(directory, "published-field.json")) if test["source"].get("published_field") else None
    # The page's files are named as the public repository has them, where the page lies at the root.
    digests = {"site/data/runs.json": sha256_of(os.path.join(directory, "runs.json"))}
    if field:
        digests["site/data/published-field.json"] = sha256_of(os.path.join(directory, "published-field.json"))
    declared = {entry["id"]: entry for entry in test["sets"]}
    sets, sizes = {}, []
    for size in test["sizes"]:
        entry = runs[test["source"]["tests"][size["id"]]]
        name = os.path.basename(entry["data"])
        data = read_json(os.path.join(directory, name))
        digests["site/data/" + name] = sha256_of(os.path.join(directory, name))
        per_unit, units = data.get("input_bytes_per_row"), data["rows"]
        require(bool(data.get("published_field")) == bool(field), "%s: the published field is not where definitions.json says" % name)
        # The sets of questions this file holds, the first at its top.
        if field:
            held_sets = [("queries", data, data["questions"], [])]
        else:
            second = next((inner for inner in data.get("sets", []) if not inner.get("default")), None)
            # The other engines are not read from this file's copies of their records, but from the records.
            where = test["source"]["records"]
            engines, shaped, read = other_engines(entry["id"], data, second, trials_tree or os.path.join(REPO, where))
            digests.update({"%s/%s" % (where, name): sha for name, sha in read.items()})
            held_sets = [("operations", data, data["questions"], engines)]
            if second:
                held_sets.append((second["id"], second, second["questions"], shaped))
        records = {}
        own = siglake_record(definitions, data, per_unit)
        records["siglake"] = own
        for set_id, source, questions, engines in held_sets:
            require(set_id in declared, "%s holds a set %r that definitions.json does not name" % (name, set_id))
            forms = queries.get(set_id, {})
            mine = [question_of(question, declared[set_id]["reference"], forms) for question in questions]
            if set_id in sets:
                require([q["id"] for q in sets[set_id]] == [q["id"] for q in mine], "%s: the %s of two sizes are not the same" % (test["id"], set_id))
            else:
                sets[set_id] = mine
            top = source.get("siglake") if source is not data else data["siglake"]
            if top and top.get("latency"):
                reads = top.get("object_reads")
                own["sets"][set_id] = siglake_set(top, questions, reads, declared[set_id].get("families"))
            for engine in engines:
                record = records.get(engine["id"])
                if record is None:
                    require("load" in engine, "%s: %s is in a set and has no record of its load" % (name, engine["id"]))
                    record = records[engine["id"]] = trial_record(engine, per_unit, units)
                if not did_not_load(record):
                    record["sets"][set_id] = trial_set(engine, questions)
        if field:
            for key, source in field["engines"].items():
                record = published_record(key, source, field["cohort"], data["questions"], per_unit)
                records[record["engine"]] = record
            for source in data.get("field_runs", []):
                require(source["id"] not in records, "%s: two records of %s" % (name, source["id"]))
                records[source["id"]] = field_run(source, data["questions"], per_unit)
        order = [engine["id"] for engine in definitions["engines"]]
        for engine in records:
            require(engine in order, "definitions.json does not name the engine %r" % engine)
        listed = [shown_engine(records[engine], name) for engine in order if engine in records]
        sizes.append({**{key: size[key] for key in ("id", "key", "label", "short")}, "facts": size.get("facts", []), "units": units, "otlp_bytes_per_unit": per_unit, "records": listed})
    cohort = None
    if field:
        cohort = {key: field["cohort"].get(key) for key in ("publisher", "benchmark_url", "dataset", "rows", "uncompressed_bytes", "hardware", "region", "storage", "data_revision")}
        cohort["definitions"] = {key: field["definitions"][key] for key in ("cold_ms", "hot_ms", "object_counters", "throughput", "live_bytes", "load_wall") if key in field["definitions"]}
    return sets, sizes, digests, cohort


# ------------------------------------------------------- a test's own records


def captured_questions(path, reference):
    """A test's questions as web/scripts/collect_questions.py kept them, the truth's form under the reference's name."""
    captured = read_json(path)
    listed = []
    # Where the engine that made the truth is also a store under test, the test keeps the form it was asked as a store under `<engine>-store`: here it is the engine's own.
    as_a_store = reference["engine"] + "-store"
    for source in captured["questions"]:
        forms = {(reference["id"] if engine == reference["engine"] else reference["engine"] if engine == as_a_store else engine): form for engine, form in source["forms"].items()}
        listed.append({"id": source["id"], "name": source.get("name"), "family": slug(source["family"]), "family_label": source["family"], "description": source["description"], "forms": forms})
        if source.get("first_rows"):
            listed[-1]["first_rows"] = source["first_rows"]
    return listed, captured.get("files_sha256", {})


STATUS = {"passed": "right", "right": "right", "wrong": "wrong", "wrong_answer": "wrong", "timeout": "no answer", "no answer": "no answer", "not asked": "not asked",
          "refused": "refused", "error": "no answer", "no_answer": "no answer", "not_said": "cannot be said", "not_asked": "not asked"}
# Where a record's rate is read, in the order of choice, and what the load had come to when its clock stopped.
RATES = (("%s_per_second", None), ("rows_per_second", None), ("units_per_second", None),
         ("rows_per_second_committed", "the server said every %s was in a committed snapshot of the table"),
         ("committed_%s_per_second", "the last %s was committed"))
ACKNOWLEDGED = ("acknowledged_%s_per_second", "acknowledged_rows_per_second", "acknowledged_units_per_second", "rows_per_second_acknowledged")
SECONDS = ("settled_seconds", "wall_seconds", "committed_seconds")
SETUP = (("release", "Programs"), ("server", "Server"), ("loader", "Loader"), ("reader", "Reader"), ("table", "Table"))
# A build of an engine that is not a release is named by its commit, as git shortens or writes it.
BUILD = re.compile(r"[0-9a-f]{7,40}")
# The kinds of span the converter of the agent-trace test makes, as the page names them.
SPAN_KINDS = (("chat", "Model calls"), ("execute_tool", "Tool calls"))


def first(source, keys):
    return next((source[key] for key in keys if number(source.get(key))), None)


def whole(value):
    return format(value, ",")


def span(seconds):
    for size, one in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size and seconds % size == 0:
            return "%d %s%s" % (seconds // size, one, "" if seconds == size else "s")
    return "%s seconds" % whole(seconds)


def corpus_facts(corpus):
    """What a manifest counts of a corpus, as the page's facts. The units and their bytes are shown from the size itself."""
    facts = []
    alive = corpus.get("series_alive_in_an_hour") or {}
    if number(alive.get("least")) and number(alive.get("most")):
        facts.append({"label": "Series alive in an hour", "value": "%s to %s" % (whole(alive["least"]), whole(alive["most"]))})
    if number(corpus.get("series_ever_seen")):
        facts.append({"label": "Series ever seen", "value": whole(corpus["series_ever_seen"])})
    if number(corpus.get("span_seconds")):
        facts.append({"label": "Span", "value": span(corpus["span_seconds"])})
    if number(corpus.get("requests")):
        facts.append({"label": "OTLP requests", "value": whole(corpus["requests"])})
    # A tier of runs converted to spans: what its manifest counted, as each record carries it.
    made, counted, requests = (corpus.get(key) if isinstance(corpus.get(key), dict) else {} for key in ("made", "facts", "requests"))
    if isinstance(made.get("select"), str):
        facts.append({"label": "Share of the runs", "value": made["select"]})
    if number(counted.get("runs")):
        facts.append({"label": "Runs", "value": whole(counted["runs"])})
    kinds = counted.get("spans") if isinstance(counted.get("spans"), dict) else {}
    for kind, label in SPAN_KINDS:
        if number(kinds.get(kind)):
            facts.append({"label": label, "value": whole(kinds[kind])})
    if number(requests.get("requests")):
        facts.append({"label": "OTLP requests", "value": whole(requests["requests"])})
    if number(made.get("days")):
        facts.append({"label": "Runs begin within", "value": "%s days" % made["days"]})
    return facts


def began(outcomes):
    """What an engine's errors said, as far as each of them said the same: the words they share, cut back to a whole clause."""
    texts = [text.split(": ", 1)[1] if text.startswith("failed: ") else text for text in outcomes]
    if not texts:
        return None
    shared = os.path.commonprefix(texts)
    if any(text != shared for text in texts):
        cut = max(shared.rfind(": "), shared.rfind(". "))
        shared = shared[:cut] if cut > 0 else ""
    return shared.strip() or None


def gave_up_saying(detail):
    """The words of an engine's reply that gave a question up, where the reply is a status and JSON with an `error`; else the reply as it is."""
    found = re.match(r"\d{3}\s+(\{.*\})\s*$", str(detail or ""), re.DOTALL)
    try:
        reply = json.loads(found.group(1)) if found else None
    except ValueError:
        reply = None
    return str(reply["error"]) if isinstance(reply, dict) and isinstance(reply.get("error"), str) else (str(detail) if detail else None)


def runs_of(ids, order):
    """Question ids in words: three or more that follow one another in the test's order are said as the first to the last."""
    at = {qid: place for place, qid in enumerate(order)}
    ids = sorted(ids, key=lambda qid: at.get(qid, len(at)))
    groups = []
    for qid in ids:
        if groups and qid in at and groups[-1][-1] in at and at[qid] == at[groups[-1][-1]] + 1:
            groups[-1].append(qid)
        else:
            groups.append([qid])
    return and_list([word for run in groups for word in (["%s to %s" % (run[0], run[-1])] if len(run) >= 3 else run)])


def refusal(query):
    """Why an engine gave a question up, if every request of it was answered with an error of one kind the engine names.

    A reply is kept as the engine sent it: JSON with what it said and, where it says so, the kind of the error.
    """
    replies = []
    for detail in query.get("details") or []:
        try:
            reply = json.loads(detail)
        except ValueError:
            return None
        if not isinstance(reply, dict):
            return None
        replies.append(reply)
    kinds = {reply.get("kind") for reply in replies}
    if not replies or len(kinds) != 1 or not isinstance(replies[0].get("kind"), str) or (query.get("statuses") or {"error": 0}).keys() != {"error"}:
        return None
    said = str(replies[0].get("error") or "").split("\n")[0].strip()
    return "every request of it was answered with an error of the kind %s%s" % (replies[0]["kind"], ", which began: " + said if said else "")


def arrangement_of(test, engine, named, where, said_by_record="", setup=None):
    """How an engine was set up for a record, where a test set an engine up in more than one way.

    The test's definition lists an engine's arrangements: the words a record's name carries after the engine's
    (none for the plain name), a label, whether it is the one that stands in the ranking, and whether its table
    is in object storage. A name that carries words the definition does not list is refused.

    A build of an engine that is not a release is listed the same way, under the release's record and with no
    place, and is not an arrangement: the definition lists the engines that have such records (`builds`), and
    a record says by its own setup which commit it is a build of.
    """
    mine = next((entry for entry in test.get("arrangements") or [] if (entry["engine"], entry["id"]) == (engine, named)), None)
    setup = setup or {}
    if engine in (test.get("builds") or []):
        # An engine the test also runs as a build that is not a release. The record named for the engine alone is its
        # release's and stands; one named <engine>-<commit> is of the build at that commit, and its own setup has to
        # say so: the build and its commit, and no release. Its label is what its record calls the engine.
        if not named:
            require(isinstance(setup.get("release"), str) and not setup.get("build"), "%s: the record of %s that stands is its release's, and its setup names no release" % (where, engine))
            return None
        if mine is None and BUILD.fullmatch(named):
            built = setup.get("build")
            require(isinstance(built, str) and re.search(r"\bcommit %s[0-9a-f]*\b" % named, built) and not setup.get("release") and named in said_by_record,
                    "%s is named for the commit %s, and the record does not say it is a build at that commit and of no release" % (where, named))
            return {"id": named, "label": None, "stands": False, "object_storage": True, "build": built}
    require(mine is not None or not named, "%s: %s lists no arrangement %r of %s" % (where, test["id"], named, engine))
    if mine is None:
        return None
    # The label is the definitions' words; a figure in it must be one the record's own name of the engine has.
    for figure in re.findall(r"(?<!\w)\d[\d,]*\d|(?<!\w)\d", mine["label"]):
        require(figure in said_by_record, "%s: the definitions call this arrangement %r and the record's engine is %r" % (where, mine["label"], said_by_record))
    return {"id": mine["id"], "label": mine["label"], "stands": bool(mine.get("stands")), "object_storage": bool(mine.get("object_storage", True))}


def stands(record):
    """Whether a record is of the arrangement of its engine that stands in the ranking: any record that names no arrangement is."""
    return (record.get("arrangement") or {"stands": True})["stands"]


def and_list(words):
    return words[0] if len(words) == 1 else "%s and %s" % (", ".join(words[:-1]), words[-1])


def stated(record, test, set_id, order=(), beside=()):
    """What a reader must know of a record before reading its figures, in words made from the record's own fields.

    `marks` are short and stand in the row beside the figure they are about (`who`, `load`, `right`); `said`
    are whole sentences for under the table, each with its kind, so that a page says one kind once an engine.
    No figure in them is typed: each is the record's. `order` is the test's questions in their order, and
    `beside` the rounds the other records of the size were asked by, for a record that was asked otherwise.
    """
    marks, said = {}, []
    many, name, load = test["unit"]["many"], record["name"], record["load"]
    arrangement = record.get("arrangement")
    subject = name
    who = []
    if record["engine"] in (test.get("builds") or []) and not arrangement and record.get("version"):
        # Beside a build of the same engine, the release's record is named with its version.
        subject = "%s %s" % (name, record["version"])
    if arrangement and arrangement.get("build"):
        subject = record["full_name"]
        label = arrangement["label"]
        who.append(label[0].upper() + label[1:])
        who.append("A build, not a release: not ranked")
        said.append({"kind": "build", "text": "%s is a build of %s that is not a release. It is listed under the release's record with its figures and has no place. Its record: \u201c%s\u201d" % (
            subject, name, record["build"])})
    elif arrangement:
        label = arrangement["label"]
        marks["who"] = label[0].upper() + label[1:]
        if record["stored"].get("in_object_store") is False:
            marks["who"] += ". Not a table in object storage: not ranked, and not drawn beside the others"
        elif not arrangement["stands"]:
            marks["who"] += ". Another arrangement: not ranked"
        if not arrangement["stands"]:
            subject = "%s (%s)" % (name, label)
    if record["stored"].get("in_object_store") is False:
        marks["load"] = "Onto the machine's own disk, not into object storage"
    twice, lost, given = load.get("twice"), load.get("not_held"), load.get("given_instead")
    if twice:
        closer = math.ceil(twice["apart_percent"])
        marks["load"] = "Sent twice, %s%% apart: not settled closer than %d%%" % (twice["apart_percent"], closer)
        text = "%s was sent its load twice, into new tables each time. The rate shown is the second's, %s %s/s (%.1f MiB/s); the first's was %s %s/s (%.1f MiB/s). They are %s%% apart, so its rate is not settled closer than %d%%." % (
            subject, whole(load["per_s"]), many, load["mib_per_s"], whole(twice["first_per_s"]), many, twice["first_mib_per_s"], twice["apart_percent"], closer)
        if number(twice["write_requests"]) and number(twice["write_requests_slowed"]):
            text += " S3 throttled %s of the second load's %s requests to write (%.2f%%)" % (
                whole(twice["write_requests_slowed"]), whole(twice["write_requests"]), twice["write_requests_slowed"] / twice["write_requests"] * 100)
            lines = twice["slow_down_lines_while_sending"]
            text += ", and its log has S3 answering SlowDown %s times while the first was sent against %s while the second was." % (whole(lines["first"]), whole(lines["second"])) if lines else "."
        said.append({"kind": "twice", "text": text})
    if lost:
        marks["load"] = "No load rate: its tables did not end with the corpus"
        text = "%s: its tables did not end with the corpus. They held %s %s where %s were sent" % (subject, whole(lost["counted"]), many, whole(lost["sent"]))
        if lost["short"] or lost["over"]:
            text += ": %s too few of some kinds and %s too many of others" % (whole(lost["short"]), whole(lost["over"]))
        if number(lost["gave_up"]):
            text += ", and the collector's exporter counted %s it gave up on" % whole(lost["gave_up"])
        said.append({"kind": "not-held", "text": text + ". It has no load rate, and its answers are of those tables."})
    if given:
        marks["load"] = "No load rate: it was not sent the OTLP requests"
        # What it stored, and what it read for a question, are of what it was given in their place.
        marks["stored"] = "Of what it was given, not of the OTLP requests"
        text = "%s has no load rate. It was given %s" % (subject, load["input"]) if load.get("input") else "%s was not sent the OTLP requests and has no load rate." % subject
        if load.get("given") and given.get("is"):
            text += ". Its record calls its load \u201c%s\u201d." % given["is"]
        said.append({"kind": "not-sent", "text": text})
    waited = load.get("waited")
    if waited and number(load.get("per_s")) and number(load.get("seconds")):
        # The rate shown stops when the last unit could be asked for, and part of that time was a wait the record names.
        one = test["unit"]["one"]
        tenths = lambda seconds: format(seconds, ",.1f")
        marks["load"] = "Until every %s could be asked for: %s of the %s s were a wait" % (one, tenths(waited["seconds"]), tenths(load["seconds"]))
        text = "%s: the load rate shown is until its last %s was committed, %s %s/s (%.1f MiB/s) after %s s%s. %s s of those were the wait for %s." % (
            subject, one, whole(round(load["per_s"])), many, load["mib_per_s"], tenths(load["seconds"]),
            ", which its record says is when \u201c%s\u201d" % load["until"] if load.get("until") else "", tenths(waited["seconds"]), waited["what"])
        if number(load.get("ack_per_s")) and number(waited.get("acknowledged_seconds")):
            text += " Its last request was acknowledged after %s s, %s %s/s (%.1f MiB/s)%s." % (
                tenths(waited["acknowledged_seconds"]), whole(round(load["ack_per_s"])), many, load["ack_mib_per_s"], ": \u201c%s\u201d" % load["ack_is"] if load.get("ack_is") else "")
        said.append({"kind": "waited", "text": text})
    asked = record["sets"][set_id]
    answers = asked["questions"]
    # ---- a load that went through a collector, by the record's own words for it
    through = load.get("collector")
    if through:
        after = record["full_name"][len(name):].strip()
        after = re.sub(r"^v?\d[\w.\-]*\s*", "", after)
        if after:
            who.append(after[0].upper() + after[1:])
        if through["settings"] and re.search(r"\bnot (its|the exporter's) defaults\b", through["settings"]):
            who.append("The exporter's settings are not its defaults")
        if through["asked_of"] and re.search(r"\bmerges stopped\b", through["asked_of"]):
            who.append("Its merges were stopped while it was asked")
        text = "%s was loaded through a collector on the same machine" % subject
        if load.get("ack_is"):
            text += ", and an acknowledgement is the collector's: \u201c%s\u201d" % load["ack_is"]
        text += "."
        if number(through["sent_again"]) and through["sent_again"] > 0:
            marks["load"] = "Through the collector%s: %s requests were sent again" % (", which refused spans" if through["refused"] else "", whole(through["sent_again"]))
            text += " The sender sent %s requests again%s." % (whole(through["sent_again"]), " after the collector refused them" if through["refused"] else "")
        if through["settings"]:
            text += " The collector's settings, in its record's words: \u201c%s\u201d." % through["settings"]
        if through["asked_of"]:
            text += " It was asked of \u201c%s\u201d." % through["asked_of"]
        said.append({"kind": "collector", "text": text})
    # ---- a record that says its engine was not run on its defaults: the row says so, and the record's own words are under the table
    if isinstance(record.get("defaults"), str) and re.search(r"\bnot (run )?on its defaults\b", record["defaults"]):
        who.append("Its settings are not its defaults")
        said.append({"kind": "defaults", "text": "%s's settings are not its defaults. Its record says: \u201c%s\u201d." % (subject, record["defaults"].rstrip("."))})
    # ---- a record that was given something else than the requests, in a test whose truth its engine also makes
    reference = test["sets"][0]["reference"] if test.get("sets") else {}
    if given and load.get("given"):
        who.append("Given %s, not the OTLP requests" % load["given"]["what"] if load["given"].get("what") else "Not sent the OTLP requests")
    if reference.get("engine") == record["engine"] and reference.get("as_a_store"):
        who.append("It also computes the truth")
        said.append({"kind": "the-truth", "text": reference["as_a_store"]})
    # ---- how it was asked, where that is not by the test's rounds
    asking = asked.get("asked") or {}
    if asking.get("once"):
        others = and_list([str(rounds) for rounds in beside]) if beside else None
        who.append("One asking: each %s once, cold. Not the test's rounds%s" % (test["sets"][0]["unit"]["one"], "; the other records here are of %s rounds, cold and warm" % others if others else ""))
        text = "%s: its record of this size is of one asking, not of the test's rounds. Each %s was asked once, cold: its cold time is that one request's and no median, and it has no warm time." % (subject, test["sets"][0]["unit"]["one"])
        if others:
            text += " The other records of this size are of %s rounds, cold and warm." % others
        if asked.get("rule"):
            text += " Its record: \u201c%s\u201d" % asked["rule"]
        said.append({"kind": "one-asking", "text": text})
    kept = asked.get("warm_kept")
    if kept:
        one = test["sets"][0]["unit"]["one"]
        said.append({"kind": "warm-kept", "text": "%s keeps what it has read between requests: on %s of the %s %s its record counts, a warm request read under a tenth of the bytes from the store that the cold request of the same %s read. Its warm time is another measure than that of a store that reads again: it has no place by the warm mean beside one, and no least warm time is marked beside it." % (
            subject, kept["questions"], kept["of"], test["sets"][0]["unit"]["many"], one)})
    # ---- what it did not answer in every request, and what its own error ended
    ended = [qid for qid, answer in answers.items() if number(answer.get("ended_with_error"))]
    unanswered = [qid for qid, answer in answers.items() if number(answer.get("without_answer")) and qid not in ended]
    limit = next((answer["limit_seconds"] for answer in answers.values() if number(answer.get("limit_seconds"))), None)
    mistaken = [qid for qid, answer in answers.items() if number(answer.get("wrong_answers")) and qid not in ended]
    if unanswered or ended or mistaken:
        checked, unit = asked["checked"], test["sets"][0]["unit"]
        rights = []
        text = "%s answered %d of the %d %s with the truth's answer in every request." % (subject, checked["right"], checked["of"], unit["many"])
        if unanswered:
            within = " inside %g s" % limit if limit else ""
            rights.append("%s: no answer%s" % (runs_of(unanswered, order), within))
            text += " %s %s a request with no answer%s: %s." % (runs_of(unanswered, order), "had" if len(unanswered) == 1 else "each had",
                                                           " inside the %g seconds a request has" % limit if limit else "", "it has no time" if len(unanswered) == 1 else "none of them has a time")
        for qid in ended:
            answer = answers[qid]
            words = ": \u201c%s\u201d" % answer["error_began"] if answer.get("error_began") else ""
            rights.append("%s: ended by the engine's own error%s" % (qid, words))
            text += " %s has no right answer: the engine ended %d of its %d requests with its own error%s" % (qid, answer["ended_with_error"], answer["requests"], ", which began" + words if words else "")
            text += ", and %d had no answer%s." % (answer["without_answer"], " inside %g s" % limit if limit else "") if number(answer.get("without_answer")) else "."
        if mistaken:
            rights.append("%s: not the truth's answer" % runs_of(mistaken, order))
            text += " %s %s an answer that was not the truth's, and %s no time: under %s is where it first differs." % (
                runs_of(mistaken, order), "had" if len(mistaken) == 1 else "each had", "has" if len(mistaken) == 1 else "have",
                "the " + unit["one"] if len(mistaken) == 1 else "each " + unit["one"])
        marks["right"] = ". ".join(rights)
        said.append({"kind": "answered", "text": text})
    # ---- what cannot be said in the engine's own language: no wrong answer and no failure, and said apart from both
    unsaid = [qid for qid, answer in answers.items() if answer["status"] == "cannot be said"]
    if unsaid:
        unit = test["sets"][0]["unit"]
        marks["right"] = ". ".join(([marks["right"]] if marks.get("right") else []) + ["%s: cannot be said in its own language" % runs_of(unsaid, order)])
        said.append({"kind": "cannot-be-said", "text": "%s: %d of the %d %s cannot be said in its own language (%s). %s sent no request, and %s: under each %s is why, with the nearest thing that can be said where there is one. Its mean and its sums are over the %s it answered right." % (
            subject, len(unsaid), asked["checked"]["of"], unit["many"], runs_of(unsaid, order), "It was" if len(unsaid) == 1 else "They were",
            "is no wrong answer" if len(unsaid) == 1 else "are no wrong answers", unit["one"], unit["many"])})
    # ---- what was not asked because no form of it was found: that is the asker's, and nothing is said of the engine
    left = [qid for qid, answer in answers.items() if answer["status"] == "not asked"]
    if left:
        unit = test["sets"][0]["unit"]
        marks["right"] = ". ".join(([marks["right"]] if marks.get("right") else []) + ["%s: not asked" % runs_of(left, order)])
        said.append({"kind": "not-asked", "text": "%s: %d of the %d %s %s not asked (%s): we did not find the form in its language. That is no finding about the engine, and under each %s is what we know." % (
            subject, len(left), asked["checked"]["of"], unit["many"], "was" if len(left) == 1 else "were", runs_of(left, order), unit["one"])})
    again = {qid: answer["asked_again"] for qid, answer in answers.items() if answer.get("asked_again")}
    if again:
        right = [qid for qid, second in again.items() if second["right"]]
        gave_up = [qid for qid in again if qid not in right]
        waited = sorted({second["waited_seconds"] for second in again.values() if number(second.get("waited_seconds"))})
        text = "%s: the %d %s without an answer %s asked once more%s. That asking stands beside the record's outcome and not in its place." % (
            subject, len(again), test["sets"][0]["unit"]["one" if len(again) == 1 else "many"], "was" if len(again) == 1 else "were",
            ", the asker waiting up to %g seconds" % waited[-1] if waited else "")
        def between(values, form):
            return form % values[0] if values[0] == values[-1] else "%s to %s" % (form % values[0], form % values[-1])
        if right:
            took = sorted(again[qid]["seconds"] for qid in right)
            text += " %s %s answered, and right, in %s s" % (runs_of(right, order), "was" if len(right) == 1 else "were each", between(took, "%g"))
            read = sorted(again[qid]["bytes"] for qid in right if number(again[qid].get("bytes")))
            if len(read) == len(right) and number(record["stored"].get("bytes")):
                text += ", having read %s GiB of the %.1f GiB the table holds" % (between([value / 2 ** 30 for value in read], "%.1f"), record["stored"]["bytes"] / 2 ** 30)
            text += "."
        if gave_up:
            took = sorted(again[qid]["seconds"] for qid in gave_up)
            words = {again[qid].get("said") for qid in gave_up}
            text += " %s %s given up by the engine after %s s%s" % (
                ("The other %d" % len(gave_up) if right else runs_of(gave_up, order)), "was" if len(gave_up) == 1 else "were", between(took, "%g"),
                ": \u201c%s\u201d." % next(iter(words)) if len(words) == 1 and None not in words else ".")
        said.append({"kind": "asked-again", "text": text})
    if who:
        marks["who"] = ". ".join(([marks["who"]] if "who" in marks else []) + who)
    second = asked.get("to_the_second")
    if second:
        which, checked = and_list(second["questions"]), asked["checked"]
        one = len(second["questions"]) == 1
        marks["right"] = "%s: the truth's only to the whole second. The verdict stands" % which
        text = "%s: %d of its %d answers are the truth's, and that is the verdict. %s %s not; with the truth's times cut down to the whole second %s." % (
            subject, checked["right"], checked["of"], which, "is" if one else "are", "it is" if one else "they are")
        if second["is"]:
            text += " Its record: \u201c%s\u201d" % second["is"]
        said.append({"kind": "to-the-second", "text": text})
    spoken = asked.get("said")
    if spoken:
        # An engine asked in a language of its own: which questions that language says with a difference, by the record's own marks, and how their answers were judged.
        unit, differently = test["sets"][0]["unit"], spoken["with_a_difference"]
        right = [qid for qid in differently if answers[qid]["status"] == "right"]
        wrong = [qid for qid in differently if answers[qid]["status"] == "wrong"]
        other = [qid for qid in differently if qid not in right and qid not in wrong]
        text = "%s was asked in %s. %s %s said with a difference from the %s's own words, which each %s names" % (
            subject, spoken["language"], runs_of(differently, order), "was" if len(differently) == 1 else "were", unit["one"], unit["one"])
        parts = (["the answers to %s are the truth's" % runs_of(right, order)] if right else []) + \
            (["those to %s are not" % runs_of(wrong, order) if right else "the answers to %s are not the truth's" % runs_of(wrong, order)] if wrong else []) + \
            (["%s had no answer that counts" % runs_of(other, order)] if other else [])
        if len(parts) == 1 and not other:
            text += ": %s the truth's." % ("the answers are" if right else "none of the answers is")
        else:
            text += ": %s." % (", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1])
        text += " A difference in the saying changes no verdict: an answer is right where it is the truth's."
        said.append({"kind": "said", "text": text})
    return marks, said


def own_record(path, test, sizes, engines, set_id, questions):
    """A record of the agent-trace or the metrics test as its run wrote it, in the shape of the hard log test's records."""
    require(not held(path), "%s lies under a directory named held and is not read" % path)
    source = read_json(path)
    require(not isinstance(source.get("table_state"), str), "%s says its table was asked %s, which is not the table the test asks: it is no record of the test" % (os.path.basename(path), source.get("table_state")))
    setup = source.get("setup") if isinstance(source.get("setup"), dict) else {}
    # <size>-<engine>.json with or without the test's name before it, or <size>-<engine>.<anything>.json for a second record of the same two.
    stem = os.path.basename(path)[: -len(".json")].split(".", 1)[0]
    named = stem[len(test["id"]) + 1:] if stem.startswith(test["id"] + "-") else stem
    size = next((size for size in sorted(sizes, key=lambda s: -len(s["id"])) if named.startswith(size["id"] + "-")), None)
    require(size is not None, "%s is not named <size>-<engine>.json for a size of %s" % (os.path.basename(path), test["id"]))
    rest = named[len(size["id"]) + 1:]
    known = {engine["id"]: engine for engine in engines}
    # <engine>, or <engine>-<arrangement> where the test set the engine up in more than one way: the longest id the name begins with is the engine's.
    engine_id = next((mine for mine in sorted(known, key=len, reverse=True) if rest == mine or rest.startswith(mine + "-")), None)
    require(engine_id is not None, "%s: definitions.json does not name the engine %r" % (os.path.basename(path), rest))
    full = str(source.get("engine") or known[engine_id]["name"])
    arrangement = arrangement_of(test, engine_id, rest[len(engine_id) + 1:], os.path.basename(path), full, setup)
    # The version is what follows the engine's name; a record that says more after it (what it stood behind, how it was set up) keeps that in its full name.
    said = re.match(re.escape(known[engine_id]["name"]) + r"\s+v?(\d[\w.\-]*)", full)
    version = source.get("version") or (said.group(1) if said else full.split()[-1] if re.search(r"\d", full.split()[-1]) else None)
    if arrangement and arrangement.get("build"):
        # A build has no version: it is named by what its record calls the engine, after the engine's name.
        arrangement["label"] = version = full[len(known[engine_id]["name"]):].strip() if full.startswith(known[engine_id]["name"]) else full
    corpus = source.get("corpus") if isinstance(source.get("corpus"), dict) else {}
    load = source.get("load") or {}
    many = test["unit"]["many"]
    # The units are the corpus's: a record's own count of rows is what its table ended with, which is kept as `counted`.
    units = first(source, ("units", many)) or first(corpus, (many, "units", "rows")) or first(source, ("rows",))
    otlp_bytes = (first(source, ("otlp_bytes",)) or first(corpus, ("uncompressed_otlp_bytes",)) or first(load, ("otlp_bytes",))
                  or first(corpus.get("requests") if isinstance(corpus.get("requests"), dict) else {}, ("raw",)))
    per_unit = otlp_bytes / units if otlp_bytes and units else None
    # A record that says its figure is of something else than a load of the requests has no load rate: it was not sent them.
    # So has one that says what it was given in the requests' place and names no bytes of OTLP for its load.
    given = load.get("given") if isinstance(load.get("given"), dict) else None
    sent = not isinstance(load.get("what_the_figure_is"), str) and not (given is not None and not number(load.get("otlp_bytes")))
    # A load whose tables did not end with the corpus did not hold: it has no time of a load either.
    held_it = load.get("rows_by_kind_equal_the_corpus") is not False
    rate, until = next(((load[key % many if "%s" in key else key], said) for key, said in RATES if number(load.get(key % many if "%s" in key else key))), (None, None)) if sent else (None, None)
    acked = first(load, [key % many if "%s" in key else key for key in ACKNOWLEDGED]) if sent else None
    megabytes = rate * per_unit / MIB if number(rate) and per_unit else None
    its_mib = first(load, ("otlp_mib_per_second_committed", "committed_mib_per_second"))
    if megabytes and number(its_mib) and until:
        require(abs(megabytes - its_mib) <= 0.001 * megabytes, "%s: its MiB a second is not its rate times its bytes a %s" % (stem, test["unit"]["one"]))
    # What the table holds: under `load` itself, or in the load's block of the table the questions were asked of (`table`), or of the files it wrote (`written`).
    table = next((load[key] for key in ("table", "written") if isinstance(load.get(key), dict)), {})
    stored_bytes = load.get("live_bytes")
    data_bytes, index_bytes = first(load, ("data_bytes", "live_data_bytes")) or first(table, ("data_bytes",)), first(load, ("index_bytes", "live_index_bytes")) or first(table, ("index_bytes",))
    if not number(stored_bytes):
        stored_bytes = first(table, ("bytes",)) or (data_bytes + index_bytes if number(data_bytes) and number(index_bytes) else None)
    objects = ({"kind": load.get("live_unit"), "count": load["live_splits"]} if number(load.get("live_splits")) else {"kind": "files", "count": load["live_files"]} if number(load.get("live_files"))
               else {"kind": "parts", "count": load["live_parts"]} if number(load.get("live_parts")) else {"kind": "parts", "count": table["parts"]} if number(table.get("parts"))
               else {"kind": "files", "count": table["data_files"] + (first(table, ("index_files",)) or 0)} if number(table.get("data_files"))
               else {"kind": "files", "count": table["files"]} if number(table.get("files"))
               else {"kind": "blocks", "count": table["blocks"]} if number(table.get("blocks")) else None)
    # The time of a load is that of the clock its rate stopped: where the rate is until committed, the seconds until committed.
    seconds = (first(load, ("committed_seconds",)) if until else None) or first(load, SECONDS)
    # Bytes for a unit are over what the table holds, which is the corpus unless the record counted otherwise.
    in_table = first(load, ("live_rows",)) or first(table, ("rows",)) or first(load, ("%s_written" % many,)) or units
    for what, mine in (("bytes_a_%s" % test["unit"]["one"], stored_bytes), ("data_bytes_a_%s" % test["unit"]["one"], data_bytes), ("index_bytes_a_%s" % test["unit"]["one"], index_bytes)):
        # Where the record divides its bytes itself, its figure is the one made here.
        require(not (number(table.get(what)) and number(mine) and in_table) or abs(mine / in_table - table[what]) <= 0.06, "%s: its %s is not its bytes over its %s" % (stem, what, many))
    more = {}
    if number(load.get("settled_seconds")) and number(load.get("quiet_seconds")):
        more["settled"] = {"seconds": load["settled_seconds"], "quiet_seconds": load["quiet_seconds"]}
    through = load.get("collector") if isinstance(load.get("collector"), dict) else None
    if through is not None:
        # A load that went through a collector, whose own counters the record keeps: what it refused, how it was set, and what was then asked.
        asked_of = setup.get("asked_of") if isinstance(setup.get("asked_of"), dict) else {}
        more["collector"] = {"sent_again": first(load, ("retries",)) or 0, "refused": bool(number(through.get("receiver_refused_%s" % many)) and through["receiver_refused_%s" % many] > 0),
                             "settings": setup["collector_settings"] if isinstance(setup.get("collector_settings"), str) else None,
                             "asked_of": asked_of["what"] if isinstance(asked_of.get("what"), str) else None}
    if number(first(load, ("merges_ended_seconds", "merged_seconds"))):
        more["merges_ended_seconds"] = first(load, ("merges_ended_seconds", "merged_seconds"))
    if isinstance(load.get("acknowledged_is"), str) and number(acked):
        more["ack_is"] = load["acknowledged_is"]
    waited = load.get("committed_waited_for") if isinstance(load.get("committed_waited_for"), dict) else None
    if waited and until and number(waited.get("seconds")) and isinstance(waited.get("what"), str):
        # A load whose last unit was in the store before it could be asked for: the record says how long that wait was, and for what.
        more["waited"] = {"seconds": waited["seconds"], "what": waited["what"], "acknowledged_seconds": first(load, ("acknowledged_seconds",))}
    if not sent:
        seconds = None
        more["given_instead"] = {"seconds": first(load, ("committed_seconds", "wall_seconds") + (("seconds",) if given else ())),
                                 "is": load["what_the_figure_is"] if isinstance(load.get("what_the_figure_is"), str) else load.get("what") if isinstance(load.get("what"), str) else None}
        if given:
            more["given"] = {key: given.get(key) for key in ("files", "bytes", "what")}
    if not held_it:
        seconds = None
        apart_by_kind = [value for value in (load.get("rows_by_kind_less_the_corpus") or {}).values() if number(value)]
        more["not_held"] = {"counted": first(load, ("live_rows",)), "sent": units,
                            "short": -sum(value for value in apart_by_kind if value < 0), "over": sum(value for value in apart_by_kind if value > 0),
                            "gave_up": first(load.get("collector_counters") if isinstance(load.get("collector_counters"), dict) else {}, ("exporter_send_failed_metric_points",))}
        require(not apart_by_kind or more["not_held"]["over"] - more["not_held"]["short"] == more["not_held"]["counted"] - units, "%s: its kinds are not as far from the corpus as its rows are" % stem)
    earlier_load = load.get("the_first_load") if isinstance(load.get("the_first_load"), dict) else None
    if earlier_load:
        # A load that was sent twice: the record's figures are the second's, and the first's are kept beside them with how far apart the two are.
        was = first(earlier_load, ("rows_per_second_committed",))
        require(number(was) and number(rate), "%s: a load sent twice without the rate of each" % stem)
        slowed = load.get("s3_requests_throttled") if isinstance(load.get("s3_requests_throttled"), dict) else {}
        claimed = (load.get("against_the_first_load_percent") or {}).get("rows_per_second_committed")
        apart = abs(rate - was) / was * 100
        require(not number(claimed) or abs(abs(claimed) - apart) < 0.1, "%s: its two loads are not as far apart as it says" % stem)
        lines = [(block.get("s3_slow_down_answers_in_clickhouse_log") or {}).get("while_sending") for block in (earlier_load, load)]
        more["twice"] = {"first_per_s": was, "first_mib_per_s": was * per_unit / MIB if per_unit else None, "first_seconds": first(earlier_load, ("committed_seconds",)),
                         "first_stored_bytes": first(earlier_load, ("live_bytes",)), "apart_percent": round(apart, 1),
                         "write_requests": slowed.get("write_requests"), "write_requests_slowed": slowed.get("of_them_throttled"),
                         "slow_down_lines_while_sending": {"first": lines[0], "second": lines[1]} if all(number(line) for line in lines) else None,
                         "is": [load[key] for key in ("sent_twice", "rate_is") if isinstance(load.get(key), str)],
                         "sharing": {"first": earlier_load.get("what_else_was_writing_to_the_bucket"), "second": load.get("what_else_was_writing_to_the_bucket")}}
    in_store = (number(load.get("s3_objects")) and load["s3_objects"] > 0) or (isinstance(load.get("in_store"), dict) and any(number(value) and value > 0 for value in load["in_store"].values()))
    if arrangement:
        require(arrangement["object_storage"] == bool(in_store), "%s: the definitions say its table is %s object storage and the record counts %s objects there" % (
            stem, "in" if arrangement["object_storage"] else "not in", load.get("s3_objects") or "no"))
    verdicts = source.get("verdicts") if isinstance(source.get("verdicts"), dict) else {}
    to_the_second = list(verdicts.get("not_the_truths_and_the_truths_to_the_second") or [])
    answers, asks = {}, {}
    names = {question["id"]: question.get("name") for question in questions}
    for query in source.get("queries") or []:
        status = STATUS.get(str(query.get("status")), str(query.get("status")))
        equal = first(query, ("answers_equal_to_oracle", "answers_equal_to_truth"))
        outcomes = [str(text) for text in query.get("outcomes") or []] if query.get("status") == "failed" else []
        if query.get("status") == "failed":
            # The record calls a question failed where a request of it was answered wrongly or the engine ended one with an error: its outcomes say which.
            status = "wrong" if any(text.startswith("wrong") for text in outcomes) else "no answer"
        entry = {"status": status}
        require(not names.get(query["id"]) or not query.get("name") or names[query["id"]] == query["name"], "%s: %s is %r there and %r in the test's questions" % (stem, query["id"], query.get("name"), names.get(query["id"])))
        if query.get("status") == "not_asked":
            # A question whose form in the engine's own language was not found. It may be sayable: the record says why it was not asked, and the page says no more than that.
            require(isinstance(query.get("why"), str) and query["why"].strip(), "%s: %s was not asked, and the record does not say why" % (stem, query["id"]))
            require(not query.get("requests"), "%s: %s is called a question that was not asked, and was sent requests" % (stem, query["id"]))
            entry["reason"] = query["why"].strip()
            if isinstance(query.get("asks"), str):
                asks[query["id"]] = query["asks"]
            answers[query["id"]] = entry
            continue
        if query.get("status") == "not_said":
            # A question the engine's own language cannot say. It was sent no request; the record says why and, where there is one, the nearest thing that can be said.
            require(isinstance(query.get("why"), str) and query["why"].strip(), "%s: %s is called a question that cannot be said, and the record does not say why" % (stem, query["id"]))
            require(not query.get("requests"), "%s: %s is called a question that cannot be said, and was sent requests" % (stem, query["id"]))
            nearest = query["nearest"].strip() if isinstance(query.get("nearest"), str) else ""
            entry["reason"] = query["why"].strip() + (" The nearest thing that can be said. " + nearest if nearest else "")
            if isinstance(query.get("asks"), str):
                asks[query["id"]] = query["asks"]
            answers[query["id"]] = entry
            continue
        # What the engine said, where every request of the question was answered with an error of one kind it names.
        gave_up = refusal(query) if query.get("status") in ("error", "refused") else None
        if query.get("status") == "error":
            entry["status"] = status = "refused" if gave_up else "no answer"
            entry["reason"] = gave_up or "the engine answered with an error"
        if status == "right":
            require(number(equal) and equal == query.get("requests"), "%s: %s is called right with answers that are not the truth's" % (stem, query["id"]))
        for key in ("requests", "cold_ms", "cold_p95_ms", "warm_ms", "warm_p95_ms", "cold_gets", "cold_bytes", "warm_gets", "warm_bytes", "warm_cpu_seconds"):
            if number(query.get(key)) and (status == "right" or not key.endswith("_ms")):
                entry[key] = query[key]
        if number(equal):
            entry["answers_equal"] = equal
        deadline = first(query, ("deadline_seconds",)) or first(source, ("deadline_seconds",))
        if query.get("status") == "refused" and gave_up:
            # The record calls the question refused and names the kind of the error: the engine's own words say more.
            entry["reason"] = gave_up
        elif query.get("reason"):
            entry["reason"] = query["reason"]
        elif query.get("status") == "timeout" and deadline:
            # The record gives the question no words of its own: what is said is the deadline it names.
            entry["reason"] = "no answer within %g s" % deadline
        if status == "wrong" and "reason" not in entry and isinstance(query.get("details"), list) and query["details"] and isinstance(query["details"][0], str):
            # How an answer differed from the truth, in the words the comparison gave.
            entry["reason"] = "an answer was not the truth's: " + query["details"][0]
        without, ended = first(query, ("requests_without_answer",)), first(query, ("requests_failed",))
        if query.get("status") in ("no_answer", "failed") and number(query.get("requests")):
            # A question that was not answered in every request: how many were, what kept the others, and in the engine's words where it ended them.
            requests, within = query["requests"], first(query, ("limit_seconds",))
            answered = requests - (without or 0) - (ended or 0)
            require(answered >= 0 and (equal or 0) <= answered, "%s: %s counts more answers than requests that were answered" % (stem, query["id"]))
            entry["answered"] = answered
            parts = []
            if ended:
                entry["ended_with_error"] = ended
                entry["error_began"] = began([text for text in outcomes if text.startswith("failed")])
                parts.append("the engine ended %d of its %d requests with an error%s" % (ended, requests, ", which began: \u201c%s\u201d" % entry["error_began"] if entry["error_began"] else ""))
            if status == "wrong":
                # How the answers differed, in the record's own words for the first difference of each; a record may give none.
                how = [text.split(":", 1)[1].strip() for text in outcomes if text.startswith("wrong")]
                how = [text for text in how if text][:3]
                mistaken = first(query, ("requests_wrong",))
                if number(mistaken):
                    entry["wrong_answers"] = mistaken
                parts.append("%s not the truth's%s" % ("%d of its %d requests had an answer that was" % (mistaken, requests) if number(mistaken) else "an answer was", ": " + "; ".join(how) if how else ""))
            if without:
                entry["without_answer"] = without
                parts.append("%s had no answer%s" % ("its one request" if requests == 1 else "%d of its %d requests" % (without, requests), " inside %g s" % within if within else ""))
            if within:
                entry["limit_seconds"] = within
            if answered:
                parts.append("%d %s answered%s" % (answered, "was" if answered == 1 else "were", ", with the truth's answer" if equal == answered else ", %d of them with the truth's answer" % (equal or 0)))
            entry["reason"] = "; ".join(parts) if parts else "the record gives it no time and says no more"
        again = query.get("asked_again") if isinstance(query.get("asked_again"), dict) else None
        if again:
            # A second asking under another limit, which the record keeps beside the question's own outcome and never in its place.
            entry["asked_again"] = {"right": again.get("status") == "passed", "seconds": first(again, ("seconds",)), "waited_seconds": first(again, ("asker_waited_at_most_seconds",)),
                                    "gets": first(again, ("gets",)), "bytes": first(again, ("bytes",)), "said": gave_up_saying(again.get("detail")) if again.get("status") != "passed" else None}
            second = entry["asked_again"]
            entry["reason"] = "%s. Asked once more%s: %s" % (
                entry.get("reason", status), ", the asker waiting up to %g s" % second["waited_seconds"] if number(second["waited_seconds"]) else "",
                "answered, and right, in %g s" % second["seconds"] if second["right"] else "the engine gave it up after %g s%s" % (second["seconds"], ", saying: \u201c%s\u201d" % second["said"] if second["said"] else ""))
        if isinstance(query.get("to_the_second"), dict) and query["to_the_second"].get("the_truths_cut_to_the_second") is True:
            # The record's second verdict, kept beside the first, which stands: the question has no time and is not right.
            require(status == "wrong", "%s: %s has a second verdict and is not wrong by the first" % (stem, query["id"]))
            entry["to_the_second"] = True
            entry["reason"] = "%s. With the truth's times cut down to the whole second the answer is the truth's" % entry.get("reason", "an answer was not the truth's")
        if isinstance(query.get("asks"), str):
            asks[query["id"]] = query["asks"]
        if query.get("said") == "with a difference":
            # The record says the question was put to its engine with a difference from the question's own words, and names the difference. The verdict is not changed by it.
            require(isinstance(query.get("said_how"), str) and query["said_how"].strip(), "%s: %s is called said with a difference and the record does not name it" % (stem, query["id"]))
            entry["note"] = query["said_how"]
        answers[query["id"]] = entry
    ids = {question["id"] for question in questions}
    require(set(answers) <= ids, "%s answers questions the test does not have: %s" % (stem, sorted(set(answers) - ids)))
    right = [qid for qid, entry in answers.items() if entry["status"] == "right"]
    require(sorted(to_the_second) == sorted(qid for qid, entry in answers.items() if entry.get("to_the_second")), "%s: its second verdict does not name the questions that have one" % stem)
    # A record whose engine was asked in a language of its own lists the questions that language says with a difference: its list is the questions so marked, and it names the language.
    differently = [qid for qid, entry in answers.items() if entry.get("note")]
    require(sorted((verdicts.get("said_with_a_difference") or {}).get("questions") or []) == sorted(differently), "%s: its verdicts do not name the questions said with a difference" % stem)
    require(not differently or (isinstance(verdicts.get("language"), str) and verdicts["language"].strip()), "%s: it does not name the language its questions were said in" % stem)
    # How the questions were asked: by rounds, whose number the record's rule says where no field does, or once each and cold.
    asked_right = [query for query in source.get("queries") or [] if answers[query["id"]]["status"] == "right"]
    once = bool(asked_right) and all(query.get("requests") == 1 for query in source["queries"]) and not any(number(query.get("warm_ms")) for query in source["queries"])
    said_rounds = re.search(r"\b(\d+) rounds\b", str(source.get("protocol") or ""))
    rounds = source.get("rounds") if number(source.get("rounds")) else int(said_rounds.group(1)) if said_rounds and not once else None
    require(once or not said_rounds or number(source.get("rounds")) or all(query["requests"] % rounds == 0 for query in asked_right), "%s: its rule says %s rounds and a question it answered has requests that are no multiple of them" % (stem, rounds))
    dated = source.get("collected") or next(iter(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", str(source.get("source") or ""))), None)
    record = {
        "engine": engine_id,
        "name": known[engine_id]["name"],
        "version": version,
        "full_name": full,
        "date": dated,
        "origin": {"kind": "own" if known[engine_id].get("ours") else "trial"},
        "machine": {"instance": re.sub(r"^one\s+", "", str(source.get("machine") or "")), "region": source.get("region")},
        "load": {
            "per_s": rate, "mib_per_s": megabytes,
            "ack_per_s": acked, "ack_mib_per_s": acked * per_unit / MIB if number(acked) and per_unit else None,
            "seconds": seconds,
            "engine_cpu_seconds": load.get("engine_cpu_seconds"), "peak_memory_bytes": load.get("peak_memory_bytes"),
            # Where the record says in its own words when its points were committed, those are the words.
            "until": load.get("until") or ((load["committed_is"] if isinstance(load.get("committed_is"), str) else until % test["unit"]["one"]) if until else None),
            "input": load["input"] if isinstance(load.get("input"), str) else "%s files, %.2f GiB: %s" % (whole(given["files"]), given["bytes"] / 2 ** 30, given.get("what")) if not sent and given and number(given.get("files")) and number(given.get("bytes")) else None,
            **more,
        },
        "stored": {
            "bytes": stored_bytes, "per_unit": stored_bytes / in_table if number(stored_bytes) and in_table else None,
            "data_per_unit": data_bytes / in_table if data_bytes and in_table else None,
            "index_per_unit": index_bytes / in_table if index_bytes and in_table else None,
            "objects": objects,
        },
        "counted": in_table,
        "sets": {
            set_id: {
                "rounds": rounds,
                "rule": source.get("protocol"),
                "latency": {"asked": len(right), "of": len(questions),
                            "cold_ms": geomean([answers[qid].get("cold_ms") for qid in right]) if right else None,
                            "warm_ms": geomean([answers[qid].get("warm_ms") for qid in right]) if right else None},
                "checked": right_of(answers, questions),
                "reads": reads_of({key: sum(answers[qid][key] for qid in right) if all(number(answers[qid].get(key)) for qid in right) else None
                                   for key in ("cold_gets", "cold_bytes", "warm_gets", "warm_bytes")}
                                  if right and all(number(answers[qid].get("cold_gets")) for qid in right) else None, len(right)),
                "families": family_means(questions, answers, keys=("cold_ms", "warm_ms")),
                "questions": answers,
            }
        },
        # Which of a record's words on its setup are shown is the test's to say; a test that does not say shows the programs and the commands.
        "notes": list(source.get("notes") or []) + ["%s: %s" % (label, setup[key]) for key, label in test["source"].get("setup") or SETUP if isinstance(setup.get(key), str)],
    }
    if isinstance(setup.get("defaults"), str):
        # What a record says of its engine's defaults: whether it ran on them and, where not, what was changed and what was seen of them.
        record["defaults"] = setup["defaults"]
    if once:
        record["sets"][set_id]["asked"] = {"once": True}
    reads = record["sets"][set_id]["reads"]
    uncounted = sum(1 for qid in right if not all(number(answers[qid].get(key)) for key in ("warm_gets", "warm_bytes")))
    if reads and uncounted:
        # A sum is made only where every question it is over has a count: the warm reads of these have none in the record.
        reads["warm_uncounted"] = uncounted
    # What a warm request read from the store beside the cold request of the same question, by the record's own counts.
    # A record whose warm requests read under a tenth of the cold ones' bytes on most of its questions keeps what it
    # has read: its warm time is another measure than that of a store that reads again.
    both = [qid for qid in right if number(answers[qid].get("cold_bytes")) and number(answers[qid].get("warm_bytes")) and answers[qid]["cold_bytes"] > 0]
    little = [qid for qid in both if answers[qid]["warm_bytes"] * 10 < answers[qid]["cold_bytes"]]
    if both and len(little) * 2 > len(both):
        record["sets"][set_id]["warm_kept"] = {"questions": len(little), "of": len(both)}
    if isinstance(setup.get("not_as_siglakes_record"), list):
        # The record's own list of what is not as the record of Siglake has it.
        record["unlike_ours"] = [text for text in setup["not_as_siglakes_record"] if isinstance(text, str)]
    if arrangement and arrangement.get("build"):
        record["build"] = arrangement["build"]
        record["origin"]["as"] = "build"
    if arrangement:
        record["arrangement"] = {key: arrangement[key] for key in ("id", "label", "stands")}
        if arrangement.get("build"):
            record["arrangement"]["build"] = True
        if not arrangement["object_storage"]:
            record["stored"]["in_object_store"] = False
    if to_the_second:
        record["sets"][set_id]["to_the_second"] = {"questions": to_the_second, "is": verdicts.get("is") if isinstance(verdicts.get("is"), str) else None}
    if differently:
        record["sets"][set_id]["said"] = {"language": verdicts["language"], "with_a_difference": differently}
    record["marks"], record["said"] = stated(record, test, set_id, [question["id"] for question in questions])
    require(record["date"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", record["date"]), "%s has no date (collected: YYYY-MM-DD)" % stem)
    return {"size": size["id"], "units": units, "per_unit": per_unit, "record": shown_engine(record, os.path.basename(path)), "corpus": corpus, "asks": asks}


def machine_of(record):
    return (record.get("machine") or {}).get("instance") or None


def standing(records):
    """Which records of a size are ranked together: those taken on one machine type.

    The type is the one most engines have a record on and, among equals, the one with the newest record. An
    engine's newest record on it stands in the ranking and its older ones on it are its earlier records. Its
    newest record on each other type is listed under it as also run, with its figures, and is not ranked
    beside the others. A record is named by its place in the size's list.

    Where a test set an engine up in more than one way, only the arrangement its definition says stands is
    ranked. The newest record of each other arrangement is listed under the engine (`arranged`), with its
    figures and no place; a row has `arranged` only where there is one.
    """
    if not records:
        return None
    engines_on, newest_on, by_engine = {}, {}, {}
    for at, record in enumerate(records):
        machine = machine_of(record)
        if stands(record) or not any(stands(other) for other in records):
            engines_on.setdefault(machine, set()).add(record["engine"])
            newest_on[machine] = max(newest_on.get(machine, ""), record["date"])
        by_engine.setdefault(record["engine"], []).append(at)
    chosen = max(engines_on, key=lambda machine: (len(engines_on[machine]), newest_on[machine], str(machine)))
    rows = []
    for engine, mine in by_engine.items():
        mine = sorted(mine, key=lambda at: records[at]["date"], reverse=True)
        main = [at for at in mine if stands(records[at])]
        on = [at for at in main if machine_of(records[at]) == chosen]
        elsewhere, seen = [], set()
        for at in main:
            if machine_of(records[at]) != chosen and machine_of(records[at]) not in seen:
                seen.add(machine_of(records[at]))
                elsewhere.append(at)
        arranged, met = [], set()
        for at in mine:
            if not stands(records[at]) and records[at]["arrangement"]["id"] not in met:
                met.add(records[at]["arrangement"]["id"])
                arranged.append(at)
        rows.append({"engine": engine, "record": on[0] if on else None, "earlier": [at for at in mine if at not in on[:1] and at not in elsewhere and at not in arranged],
                     "elsewhere": elsewhere, **({"arranged": arranged} if arranged else {})})
    return {"machine": chosen, "machines": sorted(str(machine) for machine in engines_on), "rows": rows}


def of_the_corpus(name, test):
    """Whether a file beside the records is a corpus's own and no record: <size>.manifest.json or <size>.truth.json, with or without the test's name before it."""
    stem, _, rest = name.partition(".")
    named = stem[len(test["id"]) + 1:] if stem.startswith(test["id"] + "-") else stem
    return rest in ("manifest.json", "truth.json") and any(named == size["id"] for size in test["sizes"])


def trial_records(definitions, test, directory, captured=None):
    """The agent-trace or the metrics test: its questions as they were collected, and whatever records its directory holds."""
    require(not held(directory), "%s lies under a directory named held" % directory)
    for engine in sorted({entry["engine"] for entry in test.get("arrangements") or []}):
        require(sum(1 for entry in test["arrangements"] if entry["engine"] == engine and entry.get("stands")) == 1, "%s: one arrangement of %s stands in the ranking, and only one" % (test["id"], engine))
    declared = test["sets"][0]
    path = captured or os.path.join(REPO, test["source"]["questions"])
    digests, questions = {}, []
    if os.path.exists(path):
        questions, digests = captured_questions(path, declared["reference"])
        digests = dict(digests)
        digests[test["source"]["questions"]] = sha256_of(path)
    # The questions that keep the first rows by a measure are named twice, by the test's own questions and by its definition here, whose words say the rule: the two name the same.
    require(not os.path.exists(path) or sorted(question["id"] for question in questions if question.get("first_rows")) == sorted(declared.get("first_rows") or []),
            "%s: the questions its definition says keep the first rows by a measure are not those its own questions name" % test["id"])
    labels = {}
    for question in questions:
        labels.setdefault(question["family"], question.pop("family_label"))
        question.pop("family_label", None)
    about = declared.get("family_notes") or {}
    require(set(about) <= set(labels), "%s: a note on a family its questions do not have: %s" % (test["id"], sorted(set(about) - set(labels))))
    declared = {**declared, "families": [{"id": family, "label": label[0].upper() + label[1:], **({"note": about[family]} if family in about else {})} for family, label in labels.items()]}
    found = {size["id"]: {} for size in test["sizes"]}
    facts, counted, asks = {}, {}, {}
    described = test.get("corpus", {})
    kept = test["source"].get("corpus")
    if kept and os.path.exists(os.path.join(REPO, kept)):
        # What the sample's manifest counts stands for the corpus as a whole: its metrics, their kinds and the sample itself.
        capture = read_json(os.path.join(REPO, kept))
        manifest = capture["manifest"]
        digests.update(capture.get("files_sha256", {}))
        digests[kept] = sha256_of(os.path.join(REPO, kept))
        kinds = [kind.replace("_", " ") for kind in manifest["by_kind"]]
        described = {**described, "facts": [
            {"label": "Metrics", "value": "%d, of %d kinds: %s" % (len(manifest["by_metric"]), len(kinds), ", ".join(kinds))},
            {"label": "Generator", "value": manifest["version"]},
            {"label": "Its sample", "value": "%s %s over %s, %.1f GiB as OTLP, %s series ever seen" % (
                whole(manifest[test["unit"]["many"]]), test["unit"]["many"], span(manifest["span_seconds"]), manifest["uncompressed_otlp_bytes"] / 2 ** 30, whole(manifest["series_ever_seen"]))},
        ] + list(described.get("facts", []))}
    records = os.path.join(directory, "records")
    if os.path.isdir(records):
        # Files of the directory itself: nothing beneath it is read.
        for name in sorted(os.listdir(records)):
            full = os.path.join(records, name)
            if not name.endswith(".json") or not os.path.isfile(full) or of_the_corpus(name, test):
                continue
            if name.count(".") > 1 and isinstance(read_json(full).get("table_state"), str):
                # Kept beside a record and named for what it is: the same questions asked of the table in another state than the test asks it in. Not a record of the test.
                continue
            read = own_record(full, test, test["sizes"], definitions["engines"], declared["id"], questions)
            size, units, per_unit, record = read["size"], read["units"], read["per_unit"], read["record"]
            if read["corpus"]:
                require(counted.setdefault(size, read["corpus"]) == read["corpus"], "%s: the records of %s do not describe one corpus" % (test["id"], size))
            if read["asks"]:
                require(asks.setdefault(size, read["asks"]) == read["asks"], "%s: the records of %s were not asked the same questions" % (test["id"], size))
            # Two records of one engine, size and date are of two arrangements, or one of them is refused.
            key = (record["date"], (record.get("arrangement") or {}).get("id", ""))
            require(key not in found[size].get(record["engine"], {}), "%s: two records of one engine, size and date" % name)
            found[size].setdefault(record["engine"], {})[key] = record
            if units:
                require(facts.setdefault(size, (units, per_unit))[0] == units, "%s: the records of %s do not hold the same %s" % (test["id"], size, test["unit"]["many"]))
            digests["%s/records/%s" % (test["source"]["path"], name)] = sha256_of(full)
            beside = full[:-len(".json")] + ".environment.txt"
            if not record["machine"].get("region") and os.path.isfile(beside):
                # A record that does not name its region has it from the settings file of its run, kept beside it,
                # as the hard log test's records of the other engines have theirs.
                with open(beside, encoding="utf-8") as handle:
                    region = re.search(r"^AWS_REGION=([a-z]{2}-[a-z]+-\d+)$", handle.read(), re.MULTILINE)
                if region:
                    record["machine"]["region"] = region.group(1)
                    digests["%s/records/%s" % (test["source"]["path"], os.path.basename(beside))] = sha256_of(beside)
    said_of = described.get("dataset")
    if said_of:
        # A corpus that is another's: every record names the dataset it was made from, its revision and its licence, and they are the ones the page says.
        revisions = []
        for size_id, corpus in sorted(counted.items()):
            its = corpus.get("dataset") if isinstance(corpus.get("dataset"), dict) else {}
            require((its.get("dataset"), its.get("license")) == (said_of["name"], said_of["license"]), "%s: the records of %s are of %r under %r, and the page says %r under %r" % (
                test["id"], size_id, its.get("dataset"), its.get("license"), said_of["name"], said_of["license"]))
            if isinstance(its.get("revision"), str) and its["revision"] not in revisions:
                revisions.append(its["revision"])
        if revisions:
            described = {**described, "facts": list(described.get("facts", [])) + [{"label": "Revision read", "value": and_list(revisions)}]}
    order = [engine["id"] for engine in definitions["engines"]]
    sizes = []
    for size in test["sizes"]:
        # An engine's records: the newest first and, of one day, the arrangement that stands before the others.
        listed = [record for engine in order if engine in found[size["id"]]
                  for record in sorted(sorted(found[size["id"]][engine].values(), key=lambda record: (not stands(record), (record.get("arrangement") or {}).get("id", ""))),
                                       key=lambda record: record["date"], reverse=True)]
        for record in listed:
            if (record["sets"][declared["id"]].get("asked") or {}).get("once"):
                # A record of one asking says by how many rounds the other records of its size were asked.
                beside = sorted({other["sets"][declared["id"]]["rounds"] for other in listed if other is not record and number(other["sets"][declared["id"]].get("rounds"))})
                record["marks"], record["said"] = stated(record, test, declared["id"], [question["id"] for question in questions], beside)
        units, per_unit = facts.get(size["id"], (None, None))
        # A size that was made is described by what its manifest counted, as its records carry it; one that was not, by the estimates of the definitions.
        sizes.append({**{key: size[key] for key in ("id", "key", "label", "short")},
                      "facts": corpus_facts(counted[size["id"]]) if size["id"] in counted else [] if units else size.get("facts", []),
                      "estimated": bool(size.get("estimated")) and not units,
                      "pending": None if listed else size.get("pending"),
                      "units": units, "otlp_bytes_per_unit": per_unit, "asks": asks.get(size["id"]), "records": listed})
    return {declared["id"]: questions}, sizes, digests, declared, described


# ------------------------------------------------------------------ cost, as arithmetic

BILLION = 1000000000


def cost_of(record, units, prices):
    """Arithmetic on list prices for one record, each figure for a billion of the test's unit.

    The load: its seconds times the on-demand price of the machine it ran on, which is the one the record
    names unless the record's mark says that its table was made on another. What is stored: its
    bytes times the object store's first-tier price for a month. A figure is made only where the record
    names its machine and its region and a price was read from the list for them; else it is left empty
    and the reason is kept. Nothing is estimated.
    """
    instance, region = record["machine"].get("instance"), record["machine"].get("region")
    load = {"usd_per_billion": None, "usd_per_hour": None, "price": None, "why_not": None}
    stored = {"usd_per_month_per_billion": None, "usd_per_gb_month": None, "price": None, "store": None, "why_not": None}
    if not instance or not region:
        load["why_not"] = stored["why_not"] = "the record does not name %s" % ("its machine" if not instance else "the region it ran in")
        return {"load": load, "stored": stored}
    instance = (record["load"].get("machine") or {}).get("instance") or instance
    machine = next((entry for entry in prices["machines"] if (entry["instance"], entry["region"]) == (instance, region)), None)
    if machine is None:
        load["why_not"] = "no list price was read for %s in %s" % (instance, region)
    elif did_not_load(record):
        load["why_not"] = "its load did not complete"
    elif not number(record["load"].get("seconds")) or not units:
        load["why_not"] = "the record has no time for its load"
    elif record["load"].get("added_disk"):
        load["why_not"] = "its load used %s, whose price is not in the machine's" % record["load"]["added_disk"]
    else:
        load.update(usd_per_hour=machine["usd_per_hour"], price=machine["description"],
                    usd_per_billion=record["load"]["seconds"] / 3600 * machine["usd_per_hour"] * BILLION / units)
    store = next((entry for entry in prices["storage"] if entry["region"] == region), None)
    if record["stored"].get("in_object_store") is False:
        stored["why_not"] = "its table is not in object storage"
    elif did_not_load(record):
        stored["why_not"] = "its load did not complete, so it has no table"
    elif store is None:
        stored["why_not"] = "no list price was read for object storage in %s" % region
    elif not number(record["stored"].get("bytes")) or not units:
        stored["why_not"] = "the record does not say what it stored"
    else:
        stored.update(usd_per_gb_month=store["usd_per_gb_month"], price=store["description"], store=store["store"],
                      usd_per_month_per_billion=record["stored"]["bytes"] / prices["gb_bytes"] * store["usd_per_gb_month"] * BILLION / units)
    return {"load": load, "stored": stored}


# ------------------------------------------------------------------ the tables as CSV


def places(size, set_ids):
    """The place of each ranked record of a size, by its cold and by its warm mean, for each set of questions.

    Only the records the standing ranks have a place, and only with a mean over every question of the set.
    """
    for record in size["records"]:
        for asked in record["sets"].values():
            asked["place"] = {"cold": None, "warm": None}
    if not size.get("standing"):
        return
    ranked = [size["records"][row["record"]] for row in size["standing"]["rows"] if row["record"] is not None]
    for set_id in set_ids:
        for by in ("cold", "warm"):
            whole = [record["sets"][set_id] for record in ranked if set_id in record["sets"]]
            # A record of one asking is not ranked beside records of rounds.
            whole = [asked for asked in whole if asked["latency"]["asked"] == asked["latency"]["of"] and number(asked["latency"].get(by + "_ms")) and not (asked.get("asked") or {}).get("once")]
            if by == "warm" and len({bool(asked.get("warm_kept")) for asked in whole}) > 1:
                # A record that keeps what it has read is not ranked by its warm mean beside records that read again.
                whole = [asked for asked in whole if not asked.get("warm_kept")]
            for place, asked in enumerate(sorted(whole, key=lambda asked: asked["latency"][by + "_ms"]), 1):
                asked["place"][by] = place


def cell(value):
    """A value as a CSV holds it: a number with the digits the JSON file has, nothing for what is not there."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    return str(value)


def csv_text(header, rows):
    require(len(set(header)) == len(header), "a CSV with two columns of one name: %s" % header)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(header)
    for row in rows:
        require(len(row) == len(header), "a CSV row that is not as wide as its header")
        writer.writerow([cell(value) for value in row])
    return out.getvalue()


def where_it_stands(size):
    """For each record of a size, by its place in the list: ranked, also run (on another machine), earlier, of another arrangement of its engine, or without a table."""
    stands = {}
    for row in (size.get("standing") or {}).get("rows", []):
        if row["record"] is not None:
            stands[row["record"]] = "ranked"
        stands.update({at: "also run" for at in row["elsewhere"]})
        stands.update({at: "earlier" for at in row["earlier"]})
        stands.update({at: "build, not a release" if (size["records"][at].get("arrangement") or {}).get("build") else "other arrangement" for at in row.get("arranged", [])})
    stands.update({at: "load did not complete" for at, record in enumerate(size["records"]) if did_not_load(record)})
    return stands


def who(record, stands, at, arranged=False):
    named = [record["engine"], record["name"], record["version"], record["date"], record["origin"]["kind"], record["machine"].get("instance"), record["machine"].get("region"), stands.get(at)]
    # In a test that set an engine up in more than one way, a row also says which arrangement it is of.
    return named + [(record.get("arrangement") or {}).get("label")] if arranged else named


def marks_in(size, load=False):
    """The last columns of a size's files, and what a record has in them: nothing where no record of the size has a mark.

    `mark` is what a marked record was made with that is not the test's rule or its engine's earlier settings, in
    words. Where the file has figures of the load or of what is stored, `load_ranked` says whether the load's are ranked.
    """
    if not any(record.get("marked") for record in size["records"]):
        return [], lambda record: []
    words = lambda record: " ".join(mark["text"] for mark in record.get("marked") or []) or None
    if load:
        return ["load_ranked", "mark"], lambda record: [record["load"].get("ranked") is not False, words(record)]
    return ["mark"], lambda record: [words(record)]


WHO = ["engine", "name", "version", "date", "source", "machine", "region", "standing"]


def tables(test, size, sets):
    """The CSV files of one size of a test, by name: its records, and for each set its standings, families and questions."""
    many, one = test["unit"]["many"], test["unit"]["one"]
    stands = where_it_stands(size)
    name = "%s-%s" % (test["id"], size["id"])
    files = {}
    # A test that set an engine up in more than one way says in every row which arrangement it is of, and of each record whether its table is in object storage.
    arranged = bool(test.get("arrangements"))
    # A test with records of a build that is not a release says in every row which build it is of, and what each record's own fields say of it.
    builds = bool(test.get("builds"))
    named = WHO + ["arrangement"] if arranged else WHO + ["build"] if builds else WHO
    header = named + ["publisher", "load_%s_per_s" % many, "load_mib_per_s", "acknowledged_%s_per_s" % many, "acknowledged_mib_per_s", "load_seconds", "engine_cpu_seconds",
                    "peak_memory_bytes", "load_ended_when", "stored_bytes", "stored_bytes_per_%s" % one, "data_bytes_per_%s" % one, "index_bytes_per_%s" % one,
                    "stored_objects", "stored_object_kind", "%s_counted" % many,
                    "machine_usd_per_hour", "load_machine_usd_per_billion_%s" % many, "load_cost_not_made_because",
                    "storage_usd_per_gb_month", "stored_usd_per_month_per_billion_%s" % many, "stored_cost_not_made_because"]
    if arranged:
        header += ["table_in_object_storage", "about_the_load", "first_load_%s_per_s" % many, "first_load_mib_per_s", "about_the_answers"]
    elif builds:
        header += ["settled_seconds", "about_the_record", "about_the_load", "about_what_is_stored", "about_the_answers"]
    # Beside the released records of a test, the time each table was at rest where any of them tells it.
    settles = not arranged and not builds and any(record["load"].get("settled") for record in size["records"])
    if settles:
        header += ["settled_seconds", "quiet_seconds_in_settled"]
    columns, held_in = marks_in(size, load=True)
    header += columns
    rows = []
    for at, record in enumerate(size["records"]):
        load, stored = record["load"], record["stored"]
        objects = stored.get("objects") or {}
        cost = record.get("cost") or {"load": {}, "stored": {}}
        rows.append(who(record, stands, at, arranged or builds) + [
            record["origin"].get("publisher"), load.get("per_s"), load.get("mib_per_s"), load.get("ack_per_s"), load.get("ack_mib_per_s"), load.get("seconds"), load.get("engine_cpu_seconds"),
            load.get("peak_memory_bytes"), load.get("until"), stored.get("bytes"), stored.get("per_unit"), stored.get("data_per_unit"), stored.get("index_per_unit"),
            objects.get("count"), objects.get("kind"), record.get("counted"),
            cost["load"].get("usd_per_hour"), cost["load"].get("usd_per_billion"), cost["load"].get("why_not"),
            cost["stored"].get("usd_per_gb_month"), cost["stored"].get("usd_per_month_per_billion"), cost["stored"].get("why_not")])
        if arranged:
            marks, twice = record.get("marks") or {}, load.get("twice") or {}
            rows[-1] += [stored.get("in_object_store") is not False, marks.get("load"), twice.get("first_per_s"), twice.get("first_mib_per_s"), marks.get("right")]
        elif builds:
            marks = record.get("marks") or {}
            rows[-1] += [(load.get("settled") or {}).get("seconds"), marks.get("who"), marks.get("load"), marks.get("stored"), marks.get("right")]
        elif settles:
            rows[-1] += [(load.get("settled") or {}).get(key) for key in ("seconds", "quiet_seconds")]
        rows[-1] += held_in(record)
    files["%s-records.csv" % name] = csv_text(header, rows)
    listed = {"records": "%s-records.csv" % name, "sets": {}}
    for declared in sets:
        set_id = declared["id"]
        asked_of = [(at, record, record["sets"][set_id]) for at, record in enumerate(size["records"]) if set_id in record["sets"]]
        if not asked_of:
            continue
        mine = listed["sets"][set_id] = {}
        header = named + ["place_by_cold", "place_by_warm", "questions_in_mean", "questions", "cold_mean_ms", "warm_mean_ms", "cached_mean_ms", "right", "right_of",
                        "requests_checked", "requests_equal", "cold_gets", "cold_read_bytes", "warm_gets", "warm_read_bytes",
                        "load_%s_per_s" % many, "load_mib_per_s", "stored_bytes_per_%s" % one, "warm_from_local_disk"] + columns
        rows = []
        for at, record, asked in asked_of:
            latency, checked, reads = asked["latency"], asked.get("checked") or {}, asked.get("reads") or {}
            rows.append(who(record, stands, at, arranged or builds) + [
                asked["place"]["cold"], asked["place"]["warm"], latency.get("asked"), latency.get("of"), latency.get("cold_ms"), latency.get("warm_ms"), latency.get("cached_ms"),
                checked.get("right"), checked.get("of"), checked.get("requests"), checked.get("equal"),
                reads.get("cold_gets"), reads.get("cold_bytes"), reads.get("warm_gets"), reads.get("warm_bytes"),
                record["load"].get("per_s"), record["load"].get("mib_per_s"), record["stored"].get("per_unit"), asked.get("warm_from_local_disk")] + held_in(record))
        mine["standings"] = "%s-%s-standings.csv" % (name, set_id)
        files[mine["standings"]] = csv_text(header, rows)
        only, words_in = marks_in(size)
        if declared["families"]:
            header = named + ["family", "family_name", "questions_in_mean", "questions", "cold_mean_ms", "warm_mean_ms", "cached_mean_ms"] + only
            rows = []
            for at, record, asked in asked_of:
                for family in declared["families"]:
                    figures = (asked.get("families") or {}).get(family["id"]) or {}
                    rows.append(who(record, stands, at, arranged or builds) + [family["id"], family["label"], figures.get("asked"), figures.get("of"), figures.get("cold_ms"), figures.get("warm_ms"), figures.get("cached_ms")] + words_in(record))
            mine["families"] = "%s-%s-families.csv" % (name, set_id)
            files[mine["families"]] = csv_text(header, rows)
        header = ["question", "question_name", "family", "asked"] + named + ["status", "cold_ms", "warm_ms", "cached_ms", "cold_p95_ms", "warm_p95_ms",
                                                                          "cold_gets", "cold_read_bytes", "warm_gets", "warm_read_bytes", "requests", "requests_equal", "reason"]
        # Where a record says a question was put to its engine with a difference, the difference it names stands in a column of its own.
        noted = any(answer.get("note") for at, record, asked in asked_of for answer in asked["questions"].values())
        header += (["said_with_a_difference"] if noted else []) + only
        rows = []
        for question in declared["questions"]:
            words = (size.get("asks") or {}).get(question["id"]) or question.get("description")
            for at, record, asked in asked_of:
                answer = asked["questions"].get(question["id"])
                if answer is None:
                    continue
                rows.append([question["id"], question.get("name"), question.get("family"), words] + who(record, stands, at, arranged or builds) + [
                    answer["status"], answer.get("cold_ms"), answer.get("warm_ms"), answer.get("cached_ms"), answer.get("cold_p95_ms"), answer.get("warm_p95_ms"),
                    answer.get("cold_gets"), answer.get("cold_bytes"), answer.get("warm_gets"), answer.get("warm_bytes"), answer.get("requests"), answer.get("answers_equal"), answer.get("reason")]
                            + ([answer.get("note")] if noted else []) + words_in(record))
        mine["questions"] = "%s-%s-questions.csv" % (name, set_id)
        files[mine["questions"]] = csv_text(header, rows)
    return files, listed


def sized(listed, files):
    """The names of a size's CSV files with their bytes, for the links of the page."""
    if isinstance(listed, str):
        return {"file": "data/" + listed, "bytes": len(files[listed].encode("utf-8"))}
    return {key: sized(value, files) for key, value in listed.items()}


# ------------------------------------------------------------------ the output


def built(definitions, sources):
    """Every file of web/site/data, by name."""
    queries_path = os.path.join(WEB, "sources", "engine-queries.json")
    queries = read_json(queries_path) if os.path.exists(queries_path) else {"sets": {}}
    files, listed = {}, []
    for test in definitions["tests"]:
        kind = test["source"]["kind"]
        declared = {entry["id"]: entry for entry in test["sets"]}
        cohort = None
        if kind == "lake-trials":
            sets, sizes, digests, cohort = lake_trials(definitions, test, sources["lake-trials"], queries["sets"], sources.get("trial-records"))
            if os.path.exists(queries_path):
                digests["web/sources/engine-queries.json"] = sha256_of(queries_path)
        elif kind == "trial-records":
            sets, sizes, digests, only, described = trial_records(definitions, test, sources[test["id"]], (sources.get("questions") or {}).get(test["id"]))
            declared = {only["id"]: only}
            test = {**test, "corpus": described}
        else:
            raise Refused("%s: a source of kind %r" % (test["id"], kind))
        out_sets = []
        for entry in test["sets"]:
            questions = sets.get(entry["id"], [])
            mine = declared[entry["id"]]
            forms = []
            for question in questions:
                for form in question["forms"]:
                    if form not in forms:
                        forms.append(form)
            names = {engine["id"]: engine["name"] for engine in definitions["engines"]}
            names[mine["reference"]["id"]] = mine["reference"]["label"]
            out_sets.append({
                "id": entry["id"], "label": entry["label"], "unit": entry["unit"], "count": len(questions),
                "families": family_list(mine.get("families"), questions),
                "rule": entry.get("rule"), "compared": entry.get("compared"), "forms_note": entry.get("forms_note"),
                "forms": [{"id": form, "label": names.get(form, form)} for form in forms],
                "questions": questions,
            })
        for size in sizes:
            size["standing"] = standing(size["records"])
            places(size, [entry["id"] for entry in out_sets])
            for record in size["records"]:
                record["cost"] = cost_of(record, size["units"], definitions["prices"]) if definitions.get("prices") else None
        measured = sum(len(size["records"]) for size in sizes)
        document = {
            "schema": definitions["schema"], "id": test["id"], "key": test["key"], "name": test["name"], "signal": test["signal"], "unit": test["unit"],
            "summary": test["summary"], "about": test["about"], "corpus": recipe_of(test.get("corpus", {}), test["id"]), "method": test.get("method", []),
            "pending": test.get("pending") if not measured else None,
            "published": cohort, "sizes": sizes, "sets": out_sets, "sources_sha256": digests,
        }
        document = screened(document, test["id"])
        for size in sizes:
            # A size without a record has no table, so no file.
            size["downloads"] = None
            if size["records"]:
                made, listed_files = tables(test, size, out_sets)
                require(not set(made) & set(files), "%s: two CSV files of one name" % test["id"])
                files.update(made)
                size["downloads"] = sized(listed_files, made)
        files["%s.json" % test["id"]] = document
        listed.append({
            "id": test["id"], "key": test["key"], "name": test["name"], "signal": test["signal"], "unit": test["unit"], "summary": test["summary"],
            "file": "data/%s.json" % test["id"],
            "sizes": [{"id": size["id"], "key": size["key"], "short": size["short"], "label": size["label"], "records": len(size["records"]),
                       "engines": sorted({record["engine"] for record in size["records"]})} for size in sizes],
            "sets": [{"id": entry["id"], "label": entry["label"], "count": entry["count"]} for entry in out_sets],
            "measured": bool(measured),
        })
    files["index.json"] = screened({
        "schema": definitions["schema"], "site": definitions["site"], "terms": definitions["terms"], "origins": definitions["origins"],
        "prices": definitions.get("prices"),
        "engines": [{"id": engine["id"], "name": engine["name"], "ours": bool(engine.get("ours"))} for engine in definitions["engines"]],
        "tests": listed,
    }, "index.json")
    # A value a line, so that a change to a record is a change a reviewer can read. A CSV is text already.
    return {name: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False) + "\n" for name, value in files.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--definitions", default=os.path.join(WEB, "definitions.json"))
    parser.add_argument("--lake-trials", default=os.path.join(PAGE, "site", "data"), help="the Lake Trials page's data files")
    parser.add_argument("--trial-records", default=None, help="the trials tree's records of the other engines of the hard log test (default: where definitions.json says, trials/records)")
    parser.add_argument("--agent-traces", default=os.path.join(REPO, "trials", "agent-traces"), help="the agent-trace test's directory, for its records")
    parser.add_argument("--hard-metrics", default=os.path.join(REPO, "trials", "hard-metrics"), help="the metrics test's directory, for its records")
    parser.add_argument("--out", default=os.path.join(WEB, "site", "data"))
    parser.add_argument("--check", action="store_true", help="compare with the tracked files and write nothing")
    args = parser.parse_args(argv)
    definitions = read_json(args.definitions)
    try:
        files = built(definitions, {"lake-trials": args.lake_trials, "trial-records": args.trial_records, "agent-traces": args.agent_traces, "hard-metrics": args.hard_metrics})
    except Refused as refusal:
        print("refused: %s" % refusal, file=sys.stderr)
        return 1
    if args.check:
        # Compared as bytes: a CSV's lines end in CR LF and must stay so.
        different = [name for name, text in files.items() if not os.path.exists(os.path.join(args.out, name)) or open(os.path.join(args.out, name), "rb").read() != text.encode("utf-8")]
        stray = [name for name in os.listdir(args.out) if name.endswith((".json", ".csv")) and name not in files] if os.path.isdir(args.out) else []
        if different or stray:
            print("not what the sources give now: %s" % ", ".join(different + stray), file=sys.stderr)
            return 1
        print("web/site/data: as the sources give it (%d files)" % len(files))
        return 0
    os.makedirs(args.out, exist_ok=True)
    left = sorted(name for name in os.listdir(args.out) if name.endswith((".json", ".csv")) and name not in files)
    if left:
        # Nothing is deleted here: --check fails until these are removed.
        print("no longer made, remove: %s" % ", ".join(left), file=sys.stderr)
    for name, text in files.items():
        with open(os.path.join(args.out, name), "wb") as handle:
            handle.write(text.encode("utf-8"))
    index = json.loads(files["index.json"])
    for test in index["tests"]:
        print("%-13s %s" % (test["id"], "; ".join("%s: %s" % (size["short"], ", ".join(size["engines"]) or "no record yet") for size in test["sizes"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
