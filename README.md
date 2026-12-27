# Lake Trials

Log, trace and metric tests of database engines over object storage: the
records of the runs, the scripts that most of them were made with, and the
pages that show them. This repository is the project's home. It holds what
https://trials.limnion.ai shows: the Lake Trials page is in `site/`, and
the records of our runs on it are in `trials/records/`. `web/` holds the sources
of the per-test pages shown at https://benchmarks.siglake.dev.

Limnion makes Siglake, one of the engines measured. Limnion also wrote the
generators of the hard log corpus and the metric corpus, the converter that
makes the trace corpus, and the questions of every test but Hippodrome. Siglake
was developed against the hard log corpus and against Hippodrome's public rows
and queries, and its release 1.0.1 was changed after what 1.0.0 did on the trace
and metric tests; its changelog says how. No other engine was developed against
the hard log corpus. Read the results with that in mind. The records, the
request samples and the scripts are here so that figures can be checked and runs
taken again. What cannot be is named [below](#run-a-test-again).

On the Hippodrome test the Datadog BYOC, ClickHouse, OpenSearch and DuckDB
figures are their publisher's own: Datadog released them in
[its fork](https://github.com/quickwit-oss/searchbench) of SereneDB's
[SearchBench](https://github.com/serenedb/searchbench). The costs, totals and
means beside them are our arithmetic. We measured the rest, and that includes
the open-source Quickwit shown beside them. We also ran ClickHouse, OpenSearch
and DuckDB on Hippodrome ourselves: those rounds are in `trials/records/` and on
neither site.

## Where things are

| Path | What it holds |
| --- | --- |
| [`trials/README.md`](trials/README.md) | the log tests: the rules, the settings of each engine, and the commands to run them |
| [`trials/records/`](trials/records/README.md) | the log tests' records, request samples and environments, with three loads at ten billion rows that did not complete |
| `trials/hard/`, `bench/hippodrome_stress/` | the hard log corpus: [how to make and check it](trials/hard/CORPUS.md), the reference answers, the questions and the harness |
| [`trials/hard-metrics/`](trials/hard-metrics/README.md) | the metric test: generator, questions, engines, records |
| [`trials/agent-traces/`](trials/agent-traces/README.md) | the agent-trace test: converter, questions, engines, records |
| `trials/hippodrome/`, `trials/searchbench/` | the Hippodrome test: the script that runs an engine, the one that makes a record of a run, the script that fetches SearchBench and our five patches to it |
| `site/` | the Lake Trials page as it is served, with its data files |
| `scripts/`, `tests/` | the page's importers and their tests, and `scripts/check.sh` ([below](#check-the-figures)) |
| [`docs/page.md`](docs/page.md) | what the page shows, how its data files are made and checked, and its [deployment](docs/page.md#cloudflare) |
| [`web/`](web/README.md) | the benchmarks site as it is served, with its data files, importer and [deployment](web/README.md#deployment) |
| [`NOTICE`](NOTICE) | what here is other people's work, and its licences |

## Check the figures

```sh
bash scripts/check.sh
```

runs every check that needs only a clone, and says at its end which it could not
run and why. It needs Python with no packages, and node for the pages' tests; it
was last run with Python 3.14 and node 22. The parts, and a few that it leaves
out, from the top of the repository:

```sh
python3 web/scripts/build_data.py --check            # the benchmarks site's data files are what the records give
python3 scripts/siglake-samples.py                   # Siglake's query figures on the log tests, worked out again from its request samples
python3 trials/records/tables.py hard-1b-clickhouse.json hard-1b-duckdb.json     # the tables of trials/records/README.md
python3 trials/records/hippodrome.py clickhouse duckdb opensearch quickwit       # our own Hippodrome rounds
python3 scripts/import-published-field.py --check                # the published figures, against SearchBench's files (uses the network)
python3 -m http.server 8080 --directory site                     # the page, at http://127.0.0.1:8080
```

A `*.samples.jsonl.gz` file has a line for each timed request.

## Run a test again

`trials/README.md`, `trials/hard-metrics/README.md` and
`trials/agent-traces/README.md` each give the commands for their test. A run
needs an AWS account, a bucket and a machine of the type the record names. The
largest corpora take hundreds of gigabytes of disk, and DuckDB's load at ten
billion rows had 7.15 TB of temporary files. The corpora are not in this
repository: the scripts make them or fetch them from public sources, and the
manifests here say whether the bytes are the same.

Siglake's log runs cannot be taken again from this repository alone. They were
driven by scripts of its own repository: the `.environment.txt` files beside the
samples name them, at the tag `v1.0.1` of https://github.com/siglake/siglake.

Quickwit's records on the hard log corpus, at a billion and at ten billion rows,
were made by an earlier form of the scripts in `trials/hard/`. The form here has
been run at ten million rows only:
[`trials/README.md`](trials/README.md#quickwit) says so in full.

`scripts/import-trials.py`, which writes the Lake Trials page's data files, reads Limnion's own run records. They are not here; what it writes is. So
Siglake's load rates, CPU time and stored bytes on the log tests cannot be
checked from this repository; its query figures can.

The records, the `source` line that the scripts write and the scope name in the
trace corpus say `siglake-benchmarks`: the repository the project was kept in
until 24 December 2026, which is not public.

## Corrections

If an engine is set up wrongly, or a figure or a sentence is wrong, open an
issue at https://github.com/siglake/lake-trials/issues. Please name the record or the
setting, and point to the engine's documentation where it says otherwise.
Questions are welcome as issues too.

## Licence

What is ours here is under the Apache License, Version 2.0: see
[`LICENSE`](LICENSE). [`NOTICE`](NOTICE) lists what is not ours, with its
licences.
