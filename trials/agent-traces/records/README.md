# Records of the agent-trace test

One set of files for each tier of the corpus, and one for each engine run on
it. A tier's name is its share of the corpus: `4-256` is `--select 4/256`.

| file | what it is |
|---|---|
| `<tier>.manifest.json.gz` | The made corpus, as `convert.py manifest` wrote it: how it was made, the counted facts of its spans, the request file's size, SHA-256 and request sizes, and every Parquet file of spans with its size and SHA-256. All but the list of files is in each record too, under `corpus`. |
| `<tier>.truth.json.gz` | The parameters the questions were filled with and DuckDB's answer to each, as `questions.py truth` wrote them. Under `tied`, for the seven questions that keep the first rows by a measure: the measure of each row of the answer, and every row tied with the last that the cut left out. |
| `<tier>-<engine>.json` | The record: the load, the table it left, and each question's medians, reads and whether every answer was the truth's. |
| `<tier>-<engine>.samples.jsonl.gz` | Every timed request, one a line: when it was sent, how long it took, its outcome, the GETs and bytes the engine counted for it. |
| `<tier>-<engine>.environment.txt` | The machine, the programs and the commands. The bucket's name is written `<bucket>`. |
| `<tier>-<engine>.<release>.*` | The same files of a later release of an engine, named for it: `4-256-siglake.1.0.1.json` is Siglake 1.0.1's record of the small tier. The record of the release before keeps its name. |
| `<tier>-<engine>.before-merge.*` | Not the tier's record: the same questions asked of the table before the engine had merged it, kept beside the record and named for what it is. |
| `<tier>-<engine>.asked-again.samples.jsonl.gz` | The requests of a second asking under another limit, where a record has one. |

**The two records of Siglake 1.0.0 are not alike.** `4-256-siglake.json` is
of the test's five rounds on the settled table. `32-256-siglake.json` is of
one asking: each question once under the 60 seconds, and each that had no
answer once more with the reader's own limit of 300 seconds deciding, to
learn how long it takes and whether it is right. Its `protocol` says so, and
the second asking is under `asked_again`, beside the question's own outcome
and never in its place. The three rounds of the large tier have not been
run.

**`4-256-siglake.1.0.1.json` and `32-256-siglake.1.0.1.json`** are of
Siglake 1.0.1, run on 20 December 2026 with the programs its release page
holds: `setup` gives the file and its SHA-256. Both are of the test's
rounds, five on the small tier and three on the large, on the machine and
by the rules of 1.0.0's records, with no setting changed. 1.0.0's records
keep their names: a later release's record is another file, and the page
shows the newest with the one before it listed beneath. Their `setup` has
three things 1.0.0's records have not: `reader_peak_rss_bytes`, the
reader's peak resident memory question by question, read from `/proc`
beside the run; `table_columns`, from the footers of the table's data
files, with how much of what is stored is the copy of the attributes' short
values that 1.0.1 writes (`span_attributes_short`); and
`network_allowance`, how far the instance's own count of packets held back
for its inbound allowance rose while each question's requests were out.
The large tier's record has an `asked_again` for the three questions with
no answer inside the 60 seconds, as 1.0.0's has, and its asked-again
samples carry the reader's whole statistics of each request
(`reader_stats`).

In a record, `cold_ms` and `warm_ms` are medians over the rounds, and a
question has them only if every one of its answers in every round was the
truth's. `status` is `passed`, `no_answer` (a request had no answer inside
`limit_seconds`; the limit is the test's and was not raised) or `failed`
(the engine answered with an error, or the connection ended).
`gets` and `bytes` are what the engine's reader says it read from the object
store for the request.

The load's rates are of spans and of MiB of OTLP protobuf before
compression, to the last acknowledgement (`acknowledged`) and to the commit
of the last row (`committed`). `settled_seconds` runs from the sender's
start until the server had no merge under way or waiting and had begun none
for `quiet_seconds`; that wait is inside it, and `merges_ended_seconds` is
when the last merge ended. `table` is the table's newest version, which the
questions were asked of; `in_store` is every object under its prefix when
the server stopped, the files of earlier versions among them.

**The records of ClickHouse and DuckDB** have the same `queries`, and a
`load` that is each engine's own. Their `setup` names the release, its
checksum and its licence, says where the data is kept, and lists what is
not as Siglake's record has it; `asked` holds the SQL and the settings
every request was sent with.

- `4-256-clickhouse.json`: the load went through the OpenTelemetry
  Collector on the same machine. `acknowledged` is the collector's answer,
  with the spans in its memory; `committed` is the table counting every
  span; `settled_seconds` is as above, of ClickHouse's merges and
  mutations. `collector` holds the collector's own counters at the end,
  and the two peaks of resident memory are apart, the collector's and the
  server's. `table` is the active parts of `otel_traces` as the server
  counts them, the exporter's indexes inside `bytes` and apart as
  `index_bytes`. `in_store` is every object under the S3 disk's prefix when
  the collector stopped, parts that merges had replaced among them;
  `setup.asked_of` is what was there when the questions were asked, after
  the server had removed those. `setup.on_the_exporters_defaults` is what
  the same load did with the collector's settings untouched: not this
  record's figures, and the reason its collector has three settings
  changed. `gets` and `bytes` of a request are the server's own count of
  it in `system.query_log`.
- `4-256-duckdb.json`: no OTLP was sent. `load` is DuckDB's writing of
  its table from the Parquet rendering of the spans: `seconds` and
  `spans_per_second` of that, `given` the Parquet it read, and no rate of
  protobuf. There is no acknowledgement, commit or settling to time: the
  table is the files once the last COPY has returned. `gets` and `bytes`
  are what DuckDB's own log of HTTP requests holds for the request.

`32-256-clickhouse.json` and `32-256-duckdb.json` are the same two
arrangements on the large tier, with no setting changed, asked in that
tier's three rounds. A question whose requests were not all answered has
no latency: `requests_without_answer` counts those with no answer in the
60 seconds, and where the engine ended a request with an error the status
is `failed`, with `requests_failed` and what it said under `outcomes`.
ClickHouse's `load.store_requests` is the server's own count of its
requests to S3 and of those S3 answered 503 Slow Down, and each of its
samples has `reads_slowed_by_store`. DuckDB's `load.store_requests` and
its samples' `reads_made_again` count the requests that DuckDB's log of
HTTP requests has no answer for, which is how it shows an attempt that was
refused or broke off and was made again; that log keeps no status of them.

**`4-256-tempo.json` and `32-256-tempo.json`** are of Grafana Tempo 3.1.2,
the open-source release, run from the image the project publishes on Docker
Hub (`grafana/tempo:3.1.2`, by the digest the records give; AGPL-3.0-only)
as one process on one machine with its blocks in S3, with no setting changed
between the tiers, asked in each tier's rounds. They read as the other
records do, with these differences:

- Tempo was not run on its defaults. `setup.settings` names every setting
  that is not the default, and `setup.defaults` says what the defaults would
  have done with this corpus and what was seen of Tempo's default dedicated
  columns: a load of the small tier that ended for want of memory, and a
  sample.
- Tempo has no SQL. `asked.sql` holds each question's calls to its HTTP API
  (a trace by its id, a TraceQL search, TraceQL metrics queries), and
  `asked.said` how the adapter lays the replies out as the truth's rows.
- Three questions (A04, A16 and A18) have the status `not_said`: they cannot
  be said in TraceQL. Three more (A13 to A15) have `not_asked`: we did not
  find the form, and TraceQL's parent operator appears to allow it. Each has
  `why`, and `nearest`, the nearest thing that was found. Those
  were sent as notes after the rounds (`setup.nearest_things`, with their
  times) and are answers to no question: none is judged and none is in a
  mean.
- `load` gives the rate until the last request was acknowledged, until the
  last block was in the object store (`in_store_*`) and until Tempo counted
  every span when asked as a question is asked (`committed_*`).
  `committed_waited_for` is the part of the committed time that was the
  wait for Tempo's next reading of its list of blocks, which is every five
  minutes by default.
- `cold_gets` and `warm_gets` are Tempo's own count of its GET requests to
  the object store, taken before and after a question from the counters of
  the whole process. Tempo counts no bytes of its reads, so `cold_bytes`
  and `warm_bytes` are empty; `cold_inspected_bytes` and
  `warm_inspected_bytes` are what its replies say it looked through.
- `requests_right_with_other_tied_rows`, where a question has it, counts
  the requests that were right by the rule of first rows with other rows of
  a tie than the truth's own.
- `requests_wrong`, where a question has it, counts the requests that were
  answered with something else than the truth. Such a question has no
  latency; `outcomes` says where the answer first differs, and
  `requests_failed` counts only requests the engine ended with an error.

`tempo/README.md` is the recipe: where each piece came from, every setting
that is not Tempo's default with its reason, and how each question is said.
