# The benchmarks site

`web/` is the site of the measurements that Limnion, which makes Siglake, has
made of it and of other engines: one page, a choice among
tests, each test with its corpus, its sizes, its questions and the records of
the engines that were run on it. It is served at
https://benchmarks.siglake.dev.

```
web/definitions.json   what each test is: signal, unit, sizes, sets of questions, rules, corpus
web/sources/           text collected from the tests' own harnesses, with the SHA-256 of its origin
web/scripts/           the importer, the collectors, a local server
web/site/              the site as it is served: index.html, assets/, data/
web/tests/             the importer's tests, and the page's on marked records
```

## Where a figure comes from

No figure is typed into the page or into `definitions.json`. The page reads
`web/site/data/index.json` and one file a test, and `build_data.py` makes
those files:

```bash
python3 web/scripts/build_data.py            # write web/site/data
python3 web/scripts/build_data.py --check    # fail if the tracked files are not what the sources give
python3 -m unittest discover -s web/tests -v
node --test web/tests/page.test.mjs
```

| Test | Its records |
|---|---|
| Hippodrome, hard log corpus | `site/data`, the files the Lake Trials importer makes and checks: Siglake's own figures, the questions, and the published field, whose figures are marked as the publisher's and carry the address and SHA-256 of each file they were read from. |
| Hard log corpus, the other engines | `trials/records/hard-<rows>-<engine>.json` and, for the second set of questions, `shaped-<rows>-<engine>.json`, each with the settings file of its run beside it (`.environment.txt`), from which its region is read. They are read as the Lake Trials importer reads them (`scripts/import-trials.py`, whose functions this importer calls), not from the copies that page's files hold of them. |
| Agent traces, hard metrics | `trials/agent-traces/records/*.json`, `trials/hard-metrics/records/*.json`. The metrics test has a record of each of its sizes; a size or a test without a record shows its corpus, sizes and questions and no figure. A size's manifest and truth, kept beside its records (`<size>.manifest.json`, `<size>.truth.json`, or the same packed with gzip), are not records and are passed over. So is a file with words after a dot in its name whose record says `table_state`: a record of a table as it stood before the one the test asks (`4-256-siglake.before-merge.json`). Under a tier's plain name such a record is refused. |

The other engines' forms of the hard log corpus's questions, and the questions
of the trace and metrics tests, are printed by those tests' own programs and
kept in `web/sources/` by `collect_engine_queries.py` and
`collect_questions.py`. Both take `--check`. Quickwit's requests for the
sixteen operations are those the harness's adapter for the
Elasticsearch-compatible API sends, taken by calling it with a sender that
keeps what it is given. `collect_questions.py` also keeps what the manifest of
the metrics test's sample counts (`web/sources/hard-metrics-corpus.json`):
the corpus's facts on the page are read from it, and a size's facts from the
`corpus` block of its records, which is that size's manifest. A size that has
not been made keeps the estimates of `definitions.json`, marked as estimates.

A recipe's entry in `definitions.json` that names a `path` is a link into the
repository only where that path is in the tree. Where it is not there yet,
the entry is shown as its label and the words of its `until`, with no link;
with neither the path nor the words the importer refuses it. A rebuild makes
the link once the path exists, and `--check` fails until then.

The importer reads only the files of a `records` directory itself, nothing
beneath it. It refuses, with a message and a non-zero exit:

- a record of Datadog BYOC other than the published field's, whose figures of
  it are its publisher's;
- a record of the hard log test that does not hold together as the Lake
  Trials importer reads it, with that importer's words;
- an engine `definitions.json` does not name, a record with no date, two
  records of one engine, size, date and arrangement, and an answer called
  right whose requests did not all equal the truth;
- any string that holds an account number, a private path, a bucket address or
  a host name. A SHA-256 is set aside first, so its digits are not taken for
  an account's.

## A record

Every record in a data file has one shape, whatever its origin:

```
engine, name, version, date            the engine's id, and the release and day of the run
origin {kind: own | trial | published} and, when published, the publisher, its address and its files
machine {instance, region}
load {per_s, mib_per_s, ack_per_s, ack_mib_per_s, seconds, engine_cpu_seconds, until, input}
stored {bytes, per_unit, data_per_unit, index_per_unit, objects {kind, count}}
sets {<set>: {rounds, latency {asked, of, cold_ms, warm_ms, cached_ms}, families,
              checked {right, of, requests, equal},
              reads {cold_gets, cold_bytes, warm_gets, warm_bytes, questions},
              questions {<id>: {status, cold_ms, warm_ms, cold_gets, cold_bytes, warm_gets, warm_bytes, …}}}}
```

`checked` counts questions for every engine: `right` of the set's `of`
questions, a question being right when every answer of it that was compared
equalled the truth. Every answer is compared, but for Siglake's on the
Hippodrome and hard log tests: there the first answer of each round is, 1,368
of its 6,156 requests, and the later ones are checked for errors only.
`requests` and `equal` are the requests behind the count, shown in the opened
record; Siglake's records of those two tests have neither. `checked` is `null`
for a publisher's record, whose files hold no such count.
A question's `status` is `right`, `published`, `wrong`, `no answer`,
`refused`, `not asked` or `cannot be said`. `refused` is a question the
engine gave up for a reason it names: every request of it was answered with
an error of one kind. `cannot be said` is a question the engine's own
language has no way to say: it was sent no request, and it is no wrong
answer and no failure. Its reason is the record's own words on why, with the
nearest thing that can be said where the record names one. A question its
record says was put with a difference from the question's own words keeps its
verdict and carries the difference as its `note`.

Each size also has a `standing`: the machine type whose records are ranked
together, and for each engine its record on that type, its earlier records,
and its newest record on each other type (`elsewhere`). The type is the one
most engines have a record on and, among equals, the one with the newest
record. The page ranks the first and lists the last under the engine as also
run, with its figures and no place; an engine with no record on the type is
listed the same way. So when a release is first run on a new machine type it
is shown beside the standing, and it enters the ranking when the other
engines have been run there too.

`per_s` is in the test's own unit (rows, spans, points) and `mib_per_s` is the
same rate as uncompressed OTLP. A size keeps every record it has: the page
shows the newest of each engine and lists the earlier ones under it, so a
second release or a second machine is another record file, not a change to
the page.

### The tables as CSV

Beside each test's JSON file the importer writes the page's tables as CSV,
for each size that has a record: `<test>-<size>-records.csv` (the load and
storage figures of every record) and, for each set of questions,
`<test>-<size>-<set>-standings.csv`, `-families.csv` and `-questions.csv`
(a row for each question and record: status, times, what was read, the
reason where there is one). A size lists its files and their bytes under
`downloads`, and the page links each from the table it is of.

A CSV holds the JSON file's figures with the same digits, not the page's
rounding. It is RFC 4180 (lines end in CR LF, a cell with a comma, a quote
or a line break is quoted), UTF-8, with one header row whose names carry the
unit (`_ms`, `_bytes`, `_rows_per_s`, `_mib_per_s`). A cell is empty where
the JSON has `null`. `standing` says whether a record is `ranked`,
`also run` (on another machine), `earlier`, of an `other arrangement` of
its engine, a `build, not a release`, or of an engine whose `load did not
complete`. Such an engine has no table and no figure: the page lists it with
no place and says under the standings how each attempt at its load ended. `place_by_cold` and `place_by_warm` are the places the page
shows, which the JSON holds as each set's `place`. The files of a test that
set an engine up in more than one way have an `arrangement` column, and its
records file says of each record whether its table is in object storage and
carries the words the page puts beside its load and its answers. The files
of a test with a record of a build have a `build` column in its place, and
the records file the same words (`about_the_record`, `about_the_load`,
`about_what_is_stored`, `about_the_answers`) and `settled_seconds`. `--check` compares the CSV files as bytes, and
`web/.gitattributes` keeps git from changing their line ends.

The files of a size with a marked record have `mark` as their last column:
what the record was made with that is not the test's rule or its engine's
earlier settings, in words, and empty for every other record. Those with a
figure of the load or of what is stored have `load_ranked` before it, which
is `false` where the table was made on another machine than the test's: it
is of the load's figures alone, and what is stored is ranked.

### A record with a mark

An engine has one record of a test at a size. A record of the hard log test
can state that it was made with something other than the test's published
rule or the engine's earlier settings: settings changed, an adapter's wait
that the load outlasted, or a table made on another machine. The keys, their
fields and what is refused are Lake Trials' importer's, which this one calls
(`docs/page.md`, "Import the three tests"). Here such a record has
`marked`, a list with an entry a mark (`kind`, `line`, `load_ranked`,
`differs`, `why`, `means`, `reading`, `text`, and `earlier_attempt` with the
`path` of the file that holds it). The page puts an asterisk beside the
engine's name wherever a figure of the record stands, a line for each mark
under each such table, and a part "Records with a mark" under How it was
measured, all from those entries.

A load on another machine has `load.ranked: false` and `load.machine`, and
the page says "Not ranked" beside its rate. What it stored has no such words:
it is a count of bytes whichever machine wrote them. This page places engines
by their questions only, so such a load is in no place and in no ratio. It is
priced as the machine it ran on.

### Cost, as arithmetic

Each record has a `cost`, and the page shows it in the opened record beside
the figures it is made from, named as arithmetic:

```
cost.load.usd_per_billion              = load.seconds / 3600 * usd_per_hour * 1e9 / units
cost.stored.usd_per_month_per_billion  = stored.bytes / 2^30 * usd_per_gb_month * 1e9 / units
```

`usd_per_hour` is the on-demand price of the one machine the load ran on
(the one the record names, unless its mark names another for the load), in
its region (Linux, shared tenancy). `usd_per_gb_month` is the first-tier
price of Amazon S3 Standard in that region. `units` is the size's rows,
spans or points. The prices are in `definitions.json` under `prices`, each
with the day it was read, the price list's own description of it, its SKU
and the list's version. They were read from AWS's public price list:

```bash
aws pricing get-products --region us-east-1 --service-code AmazonEC2 --filters \
  Type=TERM_MATCH,Field=instanceType,Value=m8gd.4xlarge Type=TERM_MATCH,Field=regionCode,Value=us-west-2 \
  Type=TERM_MATCH,Field=operatingSystem,Value=Linux Type=TERM_MATCH,Field=tenancy,Value=Shared \
  Type=TERM_MATCH,Field=preInstalledSw,Value=NA Type=TERM_MATCH,Field=capacitystatus,Value=Used
aws pricing get-products --region us-east-1 --service-code AmazonS3 --filters \
  Type=TERM_MATCH,Field=regionCode,Value=us-west-2 "Type=TERM_MATCH,Field=storageClass,Value=General Purpose" \
  Type=TERM_MATCH,Field=volumeType,Value=Standard
```

A price is never typed from memory or estimated. Where a record does not
name its machine or its region, has no time or no stored bytes, or no price
was read for its machine and region, the figure is `null` and `why_not`
says which; the page shows the reason in place of the figure. To price a
new machine type or region, read it as above and add it to `prices` with
its description and the day.

It is not a bill: requests, transfer, the write-ahead log's volume and any
volume added to a machine for a load, compaction and query machines, and
any discount are left out. There is no cost of a question, no total for a
month and no ranking by cost.

### The record of a test of its own

The importer reads the record the metrics test's run writes, as it is
(`trials/hard-metrics/records/hard-metrics-1b-siglake.json`), and the shape
of the hard log test's records. A file is named `<size>-<engine>.json`, with
or without the test's name before it (or `<size>-<engine>.<anything>.json`
for a second record of the same two). The names of the run's record are
given after the others:

| Field | Meaning |
|---|---|
| `engine` or `version` | `"Siglake 1.0.1"`: the version is what follows the engine's name, and where the string does not begin with that name its last word is taken. What a record says after its version (what it stood behind, how it was set up) is kept in its full name |
| `collected` | the day of the run, `YYYY-MM-DD`; else the first date in the record's `source` line; a record with neither is refused |
| `machine`, `region` | `"m9gd.4xlarge"` |
| `spans` or `points` (or `units`), `otlp_bytes`; else `corpus.points`, `corpus.uncompressed_otlp_bytes`; else `rows` | what the size holds, and its bytes as uncompressed OTLP, from which MiB/s is made. The corpus's count comes before the record's `rows`, which is what its table ended with |
| `corpus` | the size's manifest as the run kept it: `series_alive_in_an_hour {least, most}`, `series_ever_seen`, `span_seconds`, `requests` become the size's facts |
| `protocol`, `rounds` | the rule as the run states it |
| `setup` | `release`, `server`, `loader`, `reader`, `table`: shown with the record's notes |
| `load` | `spans_per_second` or `points_per_second`, `acknowledged_…_per_second`, `settled_seconds`, `engine_cpu_seconds`, `peak_memory_bytes`, `until`, `input`, `live_bytes`, `data_bytes`, `index_bytes`, `live_splits`, `live_unit`; or the run's `rows_per_second_committed` (the rate shown, which must agree with its `otlp_mib_per_second_committed`), `rows_per_second_acknowledged`, `committed_seconds`, `live_data_bytes`, `live_index_bytes`, `live_files`, `live_rows` |
| `queries[]` | `id` (the question's), `status` (`passed`, `wrong`, `timeout`, `refused`, `error`, `not asked`), `requests`, `answers_equal_to_oracle` or `answers_equal_to_truth`, `cold_ms`, `warm_ms`, `cold_p95_ms`, `warm_p95_ms`, `cold_gets`, `cold_bytes`, `warm_gets`, `warm_bytes`, `reason` (a `timeout` without one is given the `deadline_seconds` of the question, or of the record, as its reason), `asks` (the question in this size's own words, shown in place of the sample's). An `error` whose `details` are all the engine's replies of one `kind` is `refused`, with the kind and the first line of what the engine said as its reason; any other is `no answer`. A `refused` with such `details` is given the same reason |
| `notes[]` | anything a reader must know about the run |

### An engine set up in more than one way

Where a test ran an engine in more than one arrangement, each has a record
named `<size>-<engine>-<arrangement>.json` (one may have the plain name),
and the test's definition lists them under `arrangements`: the engine, the
words the file's name carries after it, a `label`, `stands` on the one that
is ranked, and `object_storage: false` on one whose table is not in object
storage. The engine of a file is the longest name in `definitions.json` its
name begins with. The importer refuses an arrangement the definition does
not list, an engine with none or more than one that `stands`, a label with a
figure the record's own `engine` string does not have, and a record whose
count of objects in the store (`load.s3_objects`) is not what the definition
says of where its table is.

Only the arrangement that stands is ranked and drawn as a column of the
questions. The newest record of each other arrangement is listed under its
engine with its figures and no place (`arranged` in the size's `standing`).
A record whose table is not in object storage is not drawn on the axis of
those that are and has no month's storage priced.

A record's own fields decide what is shown as its load, and the words that
say so are made by the importer (`marks` beside a figure, `said` under the
table), with no figure typed:

| Field | What the importer does |
|---|---|
| `load.what_the_figure_is` | The record was not sent the requests: it has no load rate, no MiB/s and no time of a load. The words and the seconds are kept as what it did instead, with `load.input`, and its stored bytes are marked as being of what it was given |
| `load.live_rows` | What the table held. Bytes for a unit are over it, and over the corpus's count where a record has none |
| `load.rows_by_kind_equal_the_corpus: false` | Its tables did not end with the corpus: no load rate and no time. `live_rows`, `rows_by_kind_less_the_corpus` and the collector's count of points given up say how far off, and the two must agree |
| `load.the_first_load` | The load was sent twice: the record's rate is shown, the first load's is kept beside it with how far apart they are, which must be what `against_the_first_load_percent` says. The rate is called not settled closer than the next whole percent above that. `s3_requests_throttled` and `s3_slow_down_answers_in_clickhouse_log.while_sending` are shown with it |
| `queries[].to_the_second`, `verdicts` | A second verdict beside the first, which stands: the answer stays `wrong`, has no time and is in no mean. The questions `verdicts` names must be those that have the block |
| `queries[].said` `with a difference`, `said_how`; `verdicts.said_with_a_difference.questions`, `verdicts.language` | The engine is asked in a language of its own, and the question was put with a difference the record names. The verdict is the test's as for any other question: right where every answer was the truth's, wrong where not. The difference is shown with the question (`note`), in a column of its own in the questions' CSV, and a sentence under the table says which of those questions are right. The list in `verdicts` must name them, and `verdicts.language` the language. A question the language cannot say is `not_said` with its `why`, as in the agent-trace test's records below |

### A build that is not a release

A different build of an engine is not an arrangement of it: an arrangement
is one program set up in another way. A test whose definition names an
engine under `builds` may hold, beside the record of the release, a record
named `<size>-<engine>-<commit>.json` (seven to forty hexadecimal digits).
That record must say `setup.build`, naming that commit, and no
`setup.release`, and its `engine` string must carry the commit; the record
under the plain name must say `setup.release` and no `setup.build`. Either
is refused otherwise. The build's label and version on the page are the
words of its own `engine` string after the engine's name, and
`setup.build` is quoted whole, so a record of a later head replaces it as a
change of the record's files alone.

A build is listed under the release's record with its figures and no place,
as another arrangement is, under words of its own (`origin.as: build`,
`arrangement.build`). It is not a column of the questions; its answers are in
the CSV files.

### The records of the agent-trace test

Seven of its questions keep the first rows by a measure, and the test judges
rows tied in the measure by a rule of its own (its README, "First rows").
The set's definition names them (`first_rows`) beside the words of the rule
(`compared`), the test's `questions.py` names them too, and
`collect_questions.py` keeps for each how many rows it keeps: the two lists
must be the same, or the build is refused.

Its records are read as the metrics test's are, with these fields more:

| Field | What the importer does |
|---|---|
| `corpus.dataset`, `corpus.made`, `corpus.facts`, `corpus.requests` | The size's facts: its share of the runs, runs, model and tool calls, requests, the days its runs begin within. `dataset.dataset` and `dataset.license` must be what the definition says under `corpus.dataset`, and the records of a size must describe one corpus; `dataset.revision` is shown |
| no `region` | The region is read from the settings file of the run beside the record (`<record>.environment.txt`, its `AWS_REGION`), as for the hard log test's other engines; without it no cost is made |
| `setup.release`, `setup.build` | A release or a build, above. The definition's `source.setup` lists which of a record's words on its setup are shown with its notes; a line with a command is left out |
| `load.collector`, `load.retries`, `load.acknowledged_is`, `setup.collector_settings`, `setup.asked_of.what` | A store behind a collector: its row says so, with the requests sent again, and the record's own words on the collector's settings and on the tables it was asked of are quoted |
| `load.given`, `load.written` | A store given files and not the requests has no load rate, as above; its stored bytes are of what it wrote |
| `load.quiet_seconds`, `load.settled_seconds` | When the table was settled, shown with the load |
| `queries[].status` `no_answer`, `failed`; `outcomes[]`, `requests_without_answer`, `requests_failed`, `requests_wrong`, `limit_seconds` | A question with a request that had no answer inside the limit, or that the engine ended with an error, has no time and is in no mean. Its cell says how many of its requests were answered, and its reason how many had no answer and how many the engine's own error ended, with the words that error began with |
| `queries[].asked_again` | A second asking with a longer wait, kept beside the outcome and never in its place |
| `queries[].requests_wrong`, an outcome that begins `wrong:` | A request answered with something else than the truth is no error of the engine's: the question is `wrong`, its reason says how many requests were and, in the record's words, where an answer first differs, and the row and the words under the table name the question apart from those without an answer |
| `queries[].status` `not_said`; `why`, `nearest` | A question that cannot be said in the engine's own language: `cannot be said` on the page, with no time and in no mean, so the record has no place by a mean over every question. `why` is required and no request may have been sent; both are shown as its reason, and the record's row and the words under the table name the questions |
| `queries[].status` `not_asked`; `why` | A question whose form in the engine's language was not found, and may be sayable: `not asked` on the page, with no time and in no mean. `why` is what is known, and nothing is said of the engine. |
| `queries[].requests_right_with_other_tied_rows` | Kept in the record and not read here: the requests of a question of first rows whose right answer had other rows of a tie, or tied rows in another order, than the truth's own |
| `setup.defaults` | What a record says of its engine's defaults. Where it says the engine was not run on its defaults, the row says "Its settings are not its defaults" and the record's words are quoted under the table: what was changed, and what was seen of the defaults |
| `load.committed_waited_for` (`seconds`, `what`) | Part of the time until the last span was committed was a wait the record names (a store that answers from a list of its files which it reads at intervals). The rate shown is still the committed one, as for every store; the row says how long the wait was, and the words under the table give the acknowledged rate beside it |
| `load.table.blocks` | The objects the table is, where a store counts blocks and not files or parts |
| every right question has one request and no `warm_ms` | The record is of one asking, not of the test's rounds: its row says so with the rounds of the size's other records, it has no place, and no least time is marked in a table of questions that sets it beside records of rounds |
| `setup.not_as_siglakes_record[]` | The record's own list of what is not as Siglake's record has it, shown with its notes |

The definition gives a family of questions a note (`family_notes`), which
the questions' table shows in the family's row.

An engine that is asked in no SQL writes its own form of each question
(`<engine>_forms()` in the test's `questions.py`, which
`collect_questions.py` keeps): `text` is its calls and `note` how the
question is said, or `cannot_be_said` is why it cannot be, or `not_asked` why it was not, and `note` the
nearest thing that can.

### Warm requests that read little

Where every right question of a record has a count of its reads, the page
sums them; where some have none, no sum of warm reads is made and the page
says for how many (`reads.warm_uncounted`).

A record whose warm requests read under a tenth of the bytes its cold
requests read, on more than half of the questions that have both counts,
keeps what it has read between requests (`warm_kept`, with the two counts).
Its row and a sentence under the table say so. Its warm mean has no place
beside records that read from the store again, and the questions' table marks
no least warm time where its columns differ in this.

## Looking at it

```bash
python3 web/scripts/serve.py                 # http://127.0.0.1:8792/, as the deployment serves it
```

`serve.py` adds the headers of `web/site/_headers`, follows the redirects of
`web/site/_redirects` if there is one, and answers an address that has nothing
with `404.html` and the status 404, as the Worker's static assets do.

The page is static: `index.html`, one stylesheet, two scripts, two fonts and
the data files. It needs no build. `_headers` sets the same content policy as
the Lake Trials page, so the page uses no inline style or script. One thing
from outside the site is allowed on both: Cloudflare's Web Analytics.
Cloudflare adds its script (`static.cloudflareinsights.com`) to a page as it
serves it to a browser, and the policy allows that script and the address it
reports to (`cloudflareinsights.com`), and nothing else.

## Deployment

Two Cloudflare Workers of static assets serve the two sites, each deployed
through Workers Builds. The Lake Trials page's is `lake-trials`, deployed from the
public repository, `siglake/lake-trials`, with
[the settings its own document gives](../docs/page.md#cloudflare).
This site's is `siglake-benchmarks`, deployed from a
repository of Limnion's own with the settings below: every push to its `main`
deploys it. Its `wrangler.jsonc`, at that repository's root, names `web/site`
as its assets directory, with `404.html` for an address that has nothing.

| Setting | Value |
| --- | --- |
| Root directory | the repository's root |
| Production branch | `main` |
| Build command | `python3 web/scripts/build_data.py --check` |
| Deploy command | `npx wrangler deploy` |

The build command writes nothing: it stops a deployment whose data files are
not what the records give.
