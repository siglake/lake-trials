# Lake Trials: the other engines, each test, one command each

This directory holds what it takes to take the Lake Trials figures again for
ClickHouse, DuckDB over Parquet and OpenSearch, and on the hard corpus for
open-source Quickwit and open-source Grafana Loki, and the records of those
five. An outside reader with an AWS account, one bucket and one machine of the
class named below should get from here to a record file without asking anyone.

Quickwit's records are here with the settings it ran with, and on the hard
corpus with every request it was sent. Those of the hard corpus were made by an
earlier form of its scripts than the one here, which has been run at ten
million rows only: [Quickwit](#quickwit) says so in full. Its Hippodrome run is
`hippodrome/run.sh quickwit`, below.

Limnion makes Siglake, one of the engines measured, and wrote the hard
corpus. Siglake was developed against that corpus and against Hippodrome's
public rows and queries, and its release 1.0.1 was changed after what 1.0.0 did
on the trace and metric tests; its changelog says how. Before 1.0.1 was first
measured on these tests, on 20 December 2026, earlier builds of the 1.0 code had
loaded Hippodrome's billion rows at least 166 times, the hard corpus's billion
at least 195 times and its ten billion at least 15 times. Siglake 1.0 is a
rewrite, and any loads by the code before it are not counted. No other engine
was developed against the hard corpus. The
other engines were set up and run by us, and we have not asked their
makers to review these runs. A correction to an engine's setup is welcome as an issue
in this repository.

Siglake's own server ran on the release's defaults on these three tests (the
`SERVER` line of each `records/*-siglake.environment.txt`). Before the records
shown now, the pages showed those of 20 December 2026, of the same release, made
with one setting of the server off its default: `--index` was given the default
list without the values of the resource's and the scope's attributes
(`resource-attributes`), for which no question of the three asks. [Both sets of
figures](records/README.md#the-records-these-replaced) stand side by side in the
records' README.

There are three tests.

| Test | Rows | What is loaded | What is asked | Rule for a timed request |
| --- | ---: | --- | --- | --- |
| Hippodrome 1B | 1,000,000,000 | the public OpenTelemetry log corpus of ClickHouse's TextBench, one Parquet file of 40,991,166,725 bytes | SearchBench's 92 tagged queries | SearchBench's, below |
| Hard 1B | 1,000,000,000 | the 90-day derivative of that corpus made by `bench/hippodrome_stress/scale_corpus.py`: 100 files, 45.5 GB | sixteen operations | the hard corpus's, below |
| Hard 10B | 10,000,000,000 | the same derivative ten passes long: 1,000 files, 446 GB | the same sixteen | the same |

**SearchBench's rule (Hippodrome).** Before every query the engine is stopped,
the host's page cache is dropped and the engine is started. The query is then
sent three times: the first try is the cold one, the other two the hot ones.
A try has 60 seconds. Three rounds. The adapters switch off each engine's
caches of results and of data and leave its caches of metadata on, so a hot
try of ClickHouse or DuckDB reads its data from S3 again; OpenSearch keeps
what the cold try fetched in its file cache on local disk until its adapter
empties that cache at the next start, and the adapter's README says that only its first try is comparable with the others.

**The hard corpus's rule.** For each operation the engine's process is
stopped, the host's page cache dropped, the engine started and ready; then one
cold request and five warm ones. Three rounds, the order of the operations
turned from round to round. A request has 60 seconds from when it is sent. A
record gives the median of the 3 cold requests and the median of the 15 warm
ones, and every one of the 18 answers is compared with the oracle's: an
operation with any answer that is not the oracle's has no latency in the
record. That is the rule every engine but Siglake was timed by. Siglake's runs
were made by scripts of its own. Each round put each question to two readers,
one with its data caches off and one with its defaults: 3 requests to each in 6
rounds on Hippodrome, 6 to each in 3 rounds on the hard corpus. A request had
120 seconds. Only the first answer of each reader in each round was compared:
1,368 of the 6,156 requests, Hippodrome's among them
([its request lines](records/README.md#siglakes-request-lines)).

Time is the asker's clock, the asker being one process on the
engine's own machine: from the sending of a request until its reply's body
has been read whole. Decoding the reply, reading the engine's counters and
comparing the answer are outside it; where an operation takes two requests,
both are inside. A record whose clock held more than that says so in its
notes.

Every engine runs alone on one `m8gd.4xlarge` (16 Graviton4 vCPUs, 64 GiB, one
local NVMe disk), with its table on S3 in the machine's own region. One record
has a table made elsewhere: DuckDB's at ten billion rows was made on an
`r8gd.8xlarge` and asked on the `m8gd.4xlarge`, and has a mark for it. That is
the machine and the storage of the published Hippodrome run set
(`runs/hippo-20261105` of SearchBench).

## What is here

```
searchbench/fetch.sh     fetches SearchBench at commit 1c980fe and applies patches/
searchbench/patches/     our five changes to it, as patch files
hippodrome/run.sh        Hippodrome 1B for one engine: the published settings, the published rule
hippodrome/record.py     such a run as a record: the published statistic, and every kept answer compared
hard/CORPUS.md           the hard corpus: what makes it, each size's command, how to check the bytes
hard/corpus.sh           makes a hard-corpus table's input and the oracle's answers
hard/fetch_corpus.sh     copies a made corpus between a directory and S3
hard/ops.py              the sixteen operations in each engine's own language
hard/engines.py          stop, start and ask for each engine
hard/env.sh              each engine's settings, those of its published Hippodrome run
hard/load.sh             the adapter's own load, timed
hard/quickwit.py         for Quickwit, what load.sh runs in place of the adapter's scripts
hard/run.py              the answers check and the timed run
hard/record.py           a timed run as a record
hard/trial.sh            all of the above for one engine and one table
hard/shaped.py           a second question set for the hard corpus, and shaped/: its questions and truth
hard/loki.sh             the hard corpus on Grafana Loki: its load through OTLP, then run.py and shaped.py
hard/loki_send.py        sends a payload file of OTLP requests to Loki, each request once
hard/loki/loki.yaml      the whole of Loki's configuration, with the reason for every key that is not its default
node/boot.sh             what a fresh Amazon Linux 2023 node needs
records/                 what the runs of this tree wrote
NOTICE                   whose corpus the truth files hold rows of, and its licence
```

The truth files of the shaped questions (`hard/shaped/truth-*.json.gz`) hold
rows of the corpus the hard corpus is made from. [`NOTICE`](NOTICE) says where
that corpus comes from and under what licence.

SearchBench is a benchmark made by SereneDB (its NOTICE: "Copyright 2026
SereneDB GmbH", Apache-2.0). Datadog published its Hippodrome runs in a fork
of it, <https://github.com/quickwit-oss/searchbench>, and the harness here is
that fork. Its corpus is that of ClickHouse's TextBench
(<https://github.com/ClickHouse/TextBench>), whose repository is Apache-2.0
and states no terms for the data. None of it is copied here. `fetch.sh` clones it at the commit our runs used and applies:

| Patch | What it changes | Applied |
| --- | --- | --- |
| `0001-clickhouse-s3-region-and-prefix-guard` | the S3 disk's region comes from `AWS_REGION` instead of a fixed `us-east-1`; `./install` may empty a prefix under `$SEARCHBENCH_S3_GUARD` as well as under `searchbench/` | by default |
| `0002-opensearch-s3-prefix-guard` | the snapshot repository may live under `$SEARCHBENCH_S3_GUARD` | by default |
| `0003-quickwit-adapter-s3-prefix-guard` | the same for the index root of the Quickwit adapter (SearchBench's `datadog-byoc` directory) | by default |
| `0004-quickwit-adapter-microsecond-timestamps` | that adapter's loader and index keep timestamps to the microsecond instead of the millisecond | only when named |
| `0005-quickwit-adapter-open-source-release` | that adapter's node configuration for S3 without its `docs_clustering` section, a setting Quickwit 0.9.3 does not have, and the engine's name in the result files from `QW_ENGINE_NAME` | only when named |

The first three change where a table may live and nothing about the table.
The fourth changes what is stored: Quickwit's records on the hard corpus were
taken with it, because `latest_25` is made of microseconds, and
`hard/quickwit.py` applies it to a checkout of its own. The fifth is needed to
run open-source Quickwit on Hippodrome (`hippodrome/run.sh quickwit`).

## A node

Amazon Linux 2023 on an `m8gd.4xlarge`, the NVMe disk mounted at `/data`, an
instance role that may read and write one bucket. Then:

```bash
bash trials/node/boot.sh                       # Docker, Python 3.12, the pinned libraries
bash trials/searchbench/fetch.sh /data/sb      # SearchBench at 1c980fe, patched
export BUCKET=<your bucket> AWS_REGION=<its region> SEARCHBENCH_DIR=/data/sb
export OS_PYTHON=/data/venv-os/bin/python      # for the OpenSearch loader
```

The engines take their S3 credentials from the instance role themselves.
Nothing here reads, stores or passes a key.

## Hippodrome 1B

```bash
export DATA_ROOT=/data/hippo                   # the corpus is downloaded here (41 GB)
bash trials/hippodrome/run.sh clickhouse <label>
bash trials/hippodrome/run.sh duckdb     <label>
bash trials/hippodrome/run.sh opensearch <label>
bash trials/hippodrome/run.sh quickwit   <label>   # needs patches 0003 and 0005, and QW_PYTHON with pyarrow, orjson, requests
```

Each loads the billion rows by the adapter's `./load`, then asks the 92
queries in three rounds. Results are SearchBench's own JSON, one file a round
(`/data/runs/<label>/round-N.json`), with the load's time and size in each.
The table goes to `s3://$BUCKET/runs/<label>/<engine>/`.

What `run.sh` takes from the published run set, read from the environments
recorded with it: each adapter's settings; for ClickHouse the query file of
serenedb/searchbench#17 (`queries-pr17.sql`, which the adapter keeps beside
its default `queries.sql`), for the others the adapter's own query file;
three tries of 60 seconds; a restart before every query. Where it differs:

* The published runs also recorded CPU seconds (`SEARCHBENCH_CPU=on`), which
  needs the cgroup slice SearchBench's README describes. `run.sh` leaves it
  off unless it is set, so its results carry no CPU figures.
* The published runs were taken on Ubuntu 24.04 with the bucket in
  us-east-1. `node/boot.sh` prepares Amazon Linux 2023, and the bucket is
  wherever yours is.
* The published DuckDB column is one round; `run.sh` asks three unless told
  otherwise.
* `quickwit` has no published column of its own release. It is SearchBench's
  Quickwit adapter with the settings of the published Datadog BYOC column and
  the official image of Quickwit 0.9.3, without two of them that the release
  does not have: document clustering, which patch 0005 takes out, and
  in-memory indexing, which is set and not read. The checkout for it is
  `fetch.sh /data/sb 0003-quickwit-adapter-s3-prefix-guard.patch
  0005-quickwit-adapter-open-source-release.patch`. Our run set
  `SEARCHBENCH_CPU=on`. `hippodrome/record.py` makes its record: the
  published statistic, and one answer of each query a round compared with
  DuckDB's over the same file.

`SKIP_LOAD=yes` asks a table again that the same label loaded before.

## The hard corpus

Make the corpus once ([`hard/CORPUS.md`](hard/CORPUS.md) has each size's
command, its bytes and the check). The generator refuses any source but the public
Hippodrome file and is pinned to DuckDB 1.5.5 and PyArrow 25.0.1, whose hashes
decide which row gets which word, tenant and time: other versions make another
corpus.

```bash
aws s3 cp --no-sign-request --region eu-west-3 \
    s3://public-pme/text_bench/part_000.parquet /data/source/part_000.parquet
export SOURCE=/data/source/part_000.parquet PYTHON=/data/venv-gen/bin/python
bash trials/hard/corpus.sh /data/corpus/hard10m     10000000  1000000 10   # the smoke table, 33 s
bash trials/hard/corpus.sh /data/corpus/hard1b    1000000000 10000000 12   # hard 1B
bash trials/hard/corpus.sh /data/corpus/hard10b  10000000000 10000000 12   # hard 10B
```

`oracle.json` in each is the sixteen answers, counted by DuckDB from the
finished Parquet before any engine has seen a row.

Then one command an engine and a table:

```bash
bash trials/hard/trial.sh clickhouse <label> /data/corpus/hard1b timed
bash trials/hard/trial.sh duckdb     <label> /data/corpus/hard1b timed
bash trials/hard/trial.sh opensearch <label> /data/corpus/hard1b timed
bash trials/hard/trial.sh quickwit   <label> /data/corpus/hard1b timed
```

`fetch_corpus.sh` copies a made corpus to a bucket and back, for a second
node.

`answers` in place of `timed` stops after comparing the sixteen answers with
the oracle's: the smoke, to be run on `hard10m` first. `timed` goes on to the
timed run and writes `/data/runs/<label>/record.json`. For `hard10b` the same
commands take the other directory.

### How each engine is set up

The table or index of ClickHouse, DuckDB and OpenSearch is the one its
SearchBench adapter makes for Hippodrome, with the settings of its published
run. Only the rows and the sixteen operations differ. Quickwit's index is
described [below](#quickwit).

| | ClickHouse | DuckDB | OpenSearch | Quickwit |
| --- | --- | --- | --- | --- |
| Version | 26.10.2.103, the official image by digest | 2.0.0, pip with hashes | 3.8.0, the official image with `repository-s3` | 0.9.3, the official release image by digest |
| Table | MergeTree ordered by (ServiceName, Timestamp), text index on Body with phrase search, parts capped at 1.7 GiB | one Parquet file sorted by ServiceName, Timestamp, row groups of 122,880, no index | lean mapping, 16 shards merged to one segment each, index sort ServiceName ascending, Timestamp descending | 48 ingest shards, splits of 10 million documents, stable-log merges |
| On S3 | an S3 disk, no filesystem cache | the file itself | a snapshot mounted as a searchable snapshot | the index and its metastore |
| Loaded by | one `INSERT ... FROM file()` of the Parquet files | one `COPY ... ORDER BY` | its bulk API, 8 processes of 4 threads | its ingest API, the files in arrival order |
| Ready after a restart | answers `SELECT 1` | the worker's socket answers | cluster green | searcher ready |

The engines are not loaded the same way, because each is loaded the way its
adapter loads it: ClickHouse and DuckDB read the Parquet files directly and
sort them, OpenSearch is sent documents by a client, and Quickwit (like
Siglake) is sent the rows in arrival order through its ingest API. A load
figure says how long that engine's own load took until every row could be
searched from S3. It does not say the engines did the same work.

### Quickwit

Open-source Quickwit 0.9.3 (Apache-2.0), the official release image
`quickwit/quickwit:0.9.3` by digest. SearchBench's adapter for it,
`datadog-byoc`, is the one the published run of Datadog BYOC was made with, a
fork of Quickwit; the published run set has no column for Quickwit itself.
`hard/quickwit.py` takes the loader and the index and node configurations from
that adapter, and `hard/env.sh` the settings from that run's script
(`runs/hippo-20261105/extra/datadog-byoc-c30/run.sh`): 48 ingest shards of at
most 20mb a second, splits of ten million documents, stable-log merges, a
commit every 30 s, no document validation, an ingest queue of up to 80 GiB on
disk, and a loader of 16 threads that sends 2,000 documents a request. Beside
the version, this differs from that run:

* Documents are not clustered. The node configuration's `docs_clustering`
  section is a key 0.9.3 does not know and refuses to start with, so it is
  left out.
* Splits are built on the machine's disk. The published run built them in
  memory (`QW_ENABLE_IN_MEMORY_INDEXING`), which 0.9.3 has no setting for:
  that bears on the time of the load.
* The adapter's other variables that 0.9.3 does not read are not set:
  `QW_DISABLE_DOCS_CLUSTERING`, `QW_DISABLE_TELEMETRY` and
  `CP_ENABLE_REVERSE_CONNECTION`. The records' runs still set the first two
  and `QW_ENABLE_IN_MEMORY_INDEXING`, to no effect, as their notes say.
* Timestamps are kept to the microsecond (patch 0004) and not to the
  millisecond, because `latest_25` is made of microseconds.
* The container has a memory limit of 56 GiB and listens on the machine's own
  address alone. The adapter sets no limit and listens on every address.
* A restarted node is ready by its own word: `/health/readyz`, the cluster's
  list of ready searchers and the line of its log that says so. The adapter's
  `./check` also asks the index a search, after which the first request no
  longer reads the metastore's file on that index: one GET less.
* The corpus's files are sent one after another, in arrival order, each by a
  loader of its own. The adapter gives all of its files to one loader; the
  published run had one file.

The load is counted until a count of the index gives every row ("searchable")
and until no merge has run and no split has changed for 180 s ("settled").
Then, as in the adapter, a fresh node with the searcher and the metastore
alone takes the loading one's place and answers the questions, through the
Elasticsearch-compatible API. The loader is built in the official image of
Rust, so the machine needs Docker and nothing of Rust.

```bash
bash trials/hard/trial.sh        quickwit <label> /data/corpus/hard10m timed      # the load, then the sixteen: record.json
bash trials/hard/shaped_trial.sh quickwit <label> /data/corpus/hard10m answers    # the forty-one, each once
bash trials/hard/shaped_trial.sh quickwit <label> /data/corpus/hard10m timed
bash trials/hard/shaped_trial.sh quickwit <label> /data/corpus/hard10m record --words "letters and digits of any script"
```

**The records in `records/` were not made by the scripts in this form.** Those
at a billion and at ten billion rows are of 18 December 2026, by an earlier
form of them, which each record's `source` line names as it was then. The
settings, the requests and the rule were the same, and each record's
`.environment.txt` has the image, the container's environment, the node
configuration and the index as they ran. The form here was run on 24 December
2026 and at ten million rows only: every answer was equal to the reference's,
in all 288 requests of the sixteen and all 738 of the forty-one. It has loaded
neither a billion rows nor ten. Four loads made that day at this size, alike
in every setting, ended with 1, 7, 1 and 1 splits.

### Loki

`hard/loki.sh` runs the hard corpus on open-source Grafana Loki 3.7.11
(AGPL-3.0-only), the official image `grafana/loki` by digest. Its whole
configuration is here, [`hard/loki/loki.yaml`](hard/loki/loki.yaml), and says
key by key what is not Loki's default and why. Its records at a billion and at
ten billion rows are in `records/`.

SearchBench has an adapter for Loki 3.7.9 (its `loki` directory at commit
`1c980fe`) and a published run of it on Hippodrome, and neither was used here.
The adapter does not take this corpus as it is: its loader refuses one that
spans an hour or more, and this one spans ninety days. Loki's records say so
in the mark `own_configuration`. What differs, read from both:

| | Here | In the adapter |
| --- | --- | --- |
| Loki | 3.7.11 | 3.7.9 |
| A stored line | the record's body as it is | a JSON frame of the body and an id of the row's own |
| Stream labels | the service's name | the service's name, the severity and one constant |
| Sent to | Loki's OTLP endpoint | Loki's own push endpoint |
| A word in a question | a filter for its first word, case ignored, then the exact expression, both on the line | a filter for a plain literal of it, case ignored, on the frame (`LOKI_LITERAL_PREFILTER=on`), then the exact expression on the body taken out of the frame |
| Late records | taken up to a week behind by time sharding at a billion rows (`max_chunk_age` 336h), up to 50 days behind at ten billion (2400h, no time sharding) | `max_chunk_age` 2h, and a corpus that spans an hour or more is refused |
| `chunk_idle_period` | 30m | 30s |
| A question is cut into pieces of | 168h | 15m, and 1h for a count (`split_queries_by_interval`, `split_instant_metric_queries_by_interval`) |
| `tsdb_max_query_parallelism` | Loki's default | 32 |
| Cache of chunks | Loki's default, 100 MB in memory | off |
| Memory | a container of 56 GiB, `GOMEMLIMIT` 50 GiB | no limit set |
| Answered by | the one process that loaded | a process with the read path only, which asks the store and not the ingester |
| Loki's own time limit for a question | 3h, with the asker's 60 s in force | 600 s, which was also the asker's in the published run |
| Service name and log level discovery | Loki's defaults | off |

The querier's concurrency (16), the index (TSDB, schema v13, a file a day), the
chunks' encoding (snappy) and target size (1,572,864 bytes) and the caches of
results (off) are the same in both. How Loki does on this corpus with the
adapter's settings has not been measured.

* One process (Loki's monolithic mode) with its chunks and its TSDB index
  (schema v13) in S3. Loki's documentation gives that mode "up to
  approximately 20GB per day"; the corpus is about 8 GB a day over ninety
  days by Loki's own count of what it is sent, and is loaded in one go.
* One stream label, the service's name. A record's body is the log line, and
  everything else (severity, scope name, trace and span ids, the resource's
  and the record's attributes) is structured metadata, as Loki's OTLP endpoint
  stores it. Loki "does not index the contents of the logs, but only indexes
  metadata about your logs as a set of labels for each log stream" (its
  overview), so a question about a word, a tenant or a severity reads every
  line of the streams and the time range it names. Its bloom filters for
  structured metadata cannot be had in this way of running it: by its
  documentation "building and querying bloom filters are by design not
  supported in single binary deployment"
  (<https://grafana.com/docs/loki/latest/operations/bloom-filters/>).
* The corpus arrives out of order, some records 45 days behind their
  service's newest, and Loki takes a record into a stream only if it is no
  further than `ingester.max_chunk_age / 2` behind the stream's newest (an
  hour, by default). Its documentation names two ways with older records, and
  `loki.sh` has a setting for each. The one it runs by default, and the one
  the billion rows were loaded with, is
  `limits_config.shard_streams.time_sharding_enabled`, which cuts every stream
  into buckets of `max_chunk_age / 2`, with that key at 336 h, a bucket of a
  week, where the documentation says to leave it at its 2 h (buckets of an
  hour would be 2,160 streams a service). The other is a larger
  `max_chunk_age` alone (`LOKI_TIME_SHARDING=false LOKI_MAX_CHUNK_AGE=2400h`:
  no buckets and an out-of-order window of 50 days), which the ten billion
  rows were loaded with: with the first way that load did not complete.
  Questions are cut into pieces of a week
  (`split_queries_by_interval`); the yaml gives the measurement behind that.
* The limits of a small tenant are lifted for a backfill: old records are not
  rejected, and the limits on rate, streams, line size, query length, series
  and chunks and the timeouts are raised or off.
* It is loaded through its OTLP endpoint (`/otlp/v1/logs`) with the payload
  files Siglake's own loads are sent: the corpus's rows in arrival order as
  OTLP requests of at most 2,000 records, zstd. `hard/loki_send.py` POSTs
  every request once over 16 connections, retries nothing and stops at the
  first reply that is not 2xx. Records this old are not asked of the
  ingester's memory, so a row can be searched once its chunk is in S3:
  `visible_seconds` runs until the ingester holds no chunk, after a
  `POST /flush` at the end of the sending.
* By the rule, before each operation the container is stopped, the page cache
  dropped and the container started. Loki keeps a local copy of every index
  file it has fetched from S3 (`tsdb_shipper.cache_location`); that copy is
  emptied while Loki is down, as OpenSearch's adapter empties its file cache,
  so a cold request reads its index from S3 as well as its chunks.

```bash
for f in /data/corpus/hard1b/data/part-*.parquet; do          # the corpus as OTLP requests, once
    siglake prep --parquet "$f" --out "/data/payloads/hard1b/$(basename "$f" .parquet).zstd.otlp" \
        --batch-rows 2000 --row-groups 1000000 --encoding zstd
done
bash trials/hard/loki.sh <label> /data/corpus/hard1b load /data/payloads/hard1b/part-*.zstd.otlp
bash trials/hard/loki.sh <label> /data/corpus/hard1b count          # every row, each once, with no limit on the request's time
bash trials/hard/loki.sh <label> /data/corpus/hard1b timed          # the sixteen, by the hard corpus's rule
bash trials/hard/loki.sh <label> /data/corpus/hard1b shaped-timed   # the forty-one
bash trials/hard/loki.sh <label> /data/corpus/hard1b record
```

### The sixteen operations

`python3 trials/hard/ops.py` prints all sixteen for each engine. Their meaning
is the contract's (`bench/hippodrome_stress/scale_query_contract.py`), which
`ops.py` reads the words, windows and caps from:

* a word matches a row when it stands in `Body` as a whole token, letters
  compared without case, a token being a run of ASCII letters and digits; a
  phrase is its words as neighbouring tokens in order;
* a window is half open and UTC;
* the tenant is `ScopeName`, compared exactly;
* `distinct_tenants`, `top_services` and `latest_25` are exact.

| Engine | Word | Phrase | Not asked |
| --- | --- | --- | --- |
| ClickHouse | `hasToken(Body, 'w')` | `matchPhrase(Body, 'a b')` | none |
| DuckDB | the adapter's `sb_term(Body, 'w')` | the adapter's `sb_phrase(Body, 'a b')` | none |
| OpenSearch | `match` on `Body` | `match_phrase` on `Body` | `latest_25` |
| Loki | a regular expression over the line, letters without case | the same, the words parted by what is neither letter nor digit | `latest_25` |

OpenSearch is not asked `latest_25` because, set up as its adapter sets it up,
it cannot answer it: the adapter's loader sends `Timestamp` as epoch
milliseconds, so the microseconds the answer is made of are not in the index
(the smoke index holds 1766361595790 where the corpus has 1766361595790936),
and `SpanId`, which breaks ties, is a stored field that cannot be sorted on
(the request is refused: "Can't load fielddata on [SpanId]"). A loader that
sent finer timestamps and a mapping with doc values on `SpanId` would be
another setup than the published one. The record says `unsupported` and gives
no figure.

Quickwit is asked through its Elasticsearch-compatible API
(`bench/hippodrome_stress/scale_query_adapters.py`: `elastic`): `match` and
`match_phrase` on `Body`, all sixteen.

Loki is asked in LogQL (`ops.py`: `loki`). A word is a line filter with a
regular expression for the word as a whole token; before it stands a filter
for the first word anywhere in the line, which leaves the answer as it is. A
count is an instant query of
`count_over_time` over the window, evaluated at the window's last nanosecond;
a count over the whole table is asked over the corpus's ninety days, since
LogQL takes a range in every query. The tenant is the structured metadata
`scope_name`, compared exactly. `distinct_tenants` counts the groups of
`sum by (scope_name)`. `top_services` asks for every service's count, and the
asker keeps the twenty largest with ties in the contract's order. Loki is not
asked `latest_25`: its OTLP endpoint keeps a record's `SpanId` as the
structured metadata `span_id` and keeps a log attribute named `span_id` under
the same name. 13.5% of the corpus's records carry such an attribute, never
equal to their `SpanId`, and for those a query returns the attribute's value
(on the ten-million-row table: for one of the newest 25 rows), so the
answer's `SpanId`s cannot be read back exactly. To drop the attribute before
the load would be to load another corpus than the other engines hold.


### The shaped questions

`hard/shaped.py` holds a second set for the same tables: forty-one questions
in the shapes of Hippodrome's published queries, with literals from the hard
corpus's own words (`hard/shaped/queries.json`: 23 counts, 8 groupings, 10
that return rows). They are recorded apart (`shaped-*.json`), so no figure
of the sixteen depends on them. Its header says how an answer is compared
and where the truth comes from.

```bash
python3 trials/hard/shaped.py show --engine quickwit            # what is sent
python3 trials/hard/shaped.py truth /data/corpus/hard10m/data /data/shaped10m
python3 trials/hard/shaped.py answers --engine quickwit --truth /data/shaped10m/truth.json --out /data/shaped10m/quickwit   # of a running Quickwit

# ClickHouse, DuckDB, OpenSearch or Quickwit, on the table trial.sh loaded under the same label
bash trials/hard/shaped_trial.sh clickhouse <label> /data/corpus/hard1b answers   # each question once, beside both truths
bash trials/hard/shaped_trial.sh clickhouse <label> /data/corpus/hard1b timed     # by the hard corpus's rule
bash trials/hard/shaped_trial.sh clickhouse <label> /data/corpus/hard1b record --words "..."
```

The forms for ClickHouse, DuckDB and OpenSearch are written from their
SearchBench adapters' query files (`queries.sql`, `queries.dsl`), one form a
shape, and sent through the adapters of `hard/engines.py`. A question an
engine's table cannot answer is not asked and the record says why: nothing
is approximated.

Loki is given `source_sql`'s own regular expressions as line filters, so it is
held to the truth of ASCII words. A service is the stream selector; a count is
an instant query; a grouping is `sum by`, with `topk` and `sort_desc` where
the question orders by the count. Counts by minute are grouped by a label made
of each line's timestamp: a range query in steps of a minute counts a line
that falls on a whole minute into the minute before, and an offset of a
nanosecond to mend that returned nothing. Rows are a log query, newest first,
which Loki returns stream by stream and the asker merges.

OpenSearch is asked the Elasticsearch forms Quickwit is asked, with three
things of its own: the grouping by minute as its query file has it; one more
group asked of each shard than the column has values where a column's largest
groups are wanted (asked for exactly as many, it says the counts may be cut
short, and the asker refuses such an answer); and a range's ends written to
the millisecond (written to the second, the later end was taken for the whole
of that second, which counted one row too many in G21).

A sample carries two times. `request_ms` is the rule's clock: from the
sending of the request until the reply's body has been read whole.
`ms` runs on until the answer has been decoded, put in the truth's shape and
compared, which for an answer of thousands of rows is largely the asker's own
work. A record gives both (`cold_request_ms`, `warm_request_ms`; `cold_ms`,
`warm_ms`), and the first pair is the one to set beside another engine's.

Three counts (G10, G11, G22) depend on what a word is, so there are two
truth files a size: words of letters and digits of any script
(`truth-1b.json.gz`) and of ASCII letters and digits alone
(`truth-1b-ascii-words.json.gz`). An engine is held to the one its tokenizer
makes, and its record says which and how many of its answers equal the
other.

`shaped.py truth --work DIR` makes both truth files in one pass over the
corpus for sizes where forty-one scans are too many: one scan keeps, in a
DuckDB file under DIR, every row that any of the set's patterns matches with
one column a pattern, and each question is then its own `source_sql` over
those rows. `shaped.py same A B` says whether two truth files hold the same
answers; the one-pass way is held to the plain way with it before it is
trusted at a new size.

`truth-10b.json.gz` and `truth-10b-ascii-words.json.gz` are the ten billion
rows' answers, made that way on 18 December 2026 with DuckDB 1.5.5: one pass
of 2,266 s over the 1,000 files on an `m8gd.4xlarge`, which kept
6,330,055,791 of the 10,000,000,000 rows. Before it, the same way over the
billion rows gave the two billion-row files answer for answer (41 of 41
each). At ten billion rows every question is of the kind it is at a billion:

* the word no row holds (G04) is still in no row, and the two pairs of words
  that no row holds together (G05, G06) still count nothing;
* a count with no bound of time or service is exactly ten times the
  billion's; the others are between 5.7 and 10.4 times;
* every grouping has the billion's number of groups, but the phrase by minute
  (G29), which has all 12,961 minutes of its range where the billion has
  12,923;
* every ordered answer has its hundred rows;
* the corpus spans the same ninety days (2025-09-23 00:00:00 to 2025-12-21
  23:59:59.799472 UTC), so every time range of the set lies inside it;
* the same three counts depend on what a word is (G10, G11, G22).

## Records

Every record of the hard corpus has the same keys:
`source`, `protocol`, `engine`, `rows`, `load` and sixteen `queries` with
`cold_ms`, `cold_p95_ms`, `warm_ms`, `warm_p95_ms`, `cold_gets`, `cold_bytes`,
`warm_gets`, `warm_bytes` and `warm_cpu_seconds`. Beside them:

* `load.visible_seconds`: until every row could be searched from S3;
  `settled_seconds`: until the engine had nothing left to do to the table and
  had stayed so for `quiet_seconds`, that wait included; `wall_seconds`: the
  adapter's whole `./load`.
* `load.rows_per_second` and `load.mib_per_second` are over `visible_seconds`;
  the MiB are those of the Parquet files given, as stored.
* `load.live_bytes` is what the engine says its live table occupies;
  `physical_bytes_including_history` is everything listed under the run's
  prefix right after the load, and `s3_bytes_after_queries` the same listing
  after the timed run. Quickwit's prefix was listed once, after the timed
  run, and its record says so (`physical_listed`).
* GETs and bytes are each engine's own count of its S3 reads for a request:
  ClickHouse's `system.query_log` (`S3GetObject`, `ReadBufferFromS3Bytes`),
  DuckDB's HTTP log, OpenSearch's repository statistics and the growth of its
  file cache, Quickwit's storage metrics, and for Loki the chunks it says it
  downloaded for the query and their compressed bytes (its index reads are
  not in them). CPU seconds are the engine's container's (cgroup) or process's
  around the request.
* a query's `status` is `passed` only when all 18 answers were the oracle's.
* `cold_ms` and `warm_ms` are by the rule's clock, which stops when the
  reply's body has been read whole. Where a record also has `cold_whole_ms`
  and `warm_whole_ms`, they are the same requests timed around the adapter's
  whole call. Where an engine was asked a second time for the clock, the
  first asking's medians are kept under keys that end in what they were
  (`warm_ms_first_run_with_decoding` and the like), `former_run` holds the
  first asking's source and, where the table was loaded again, its load, and
  the notes say in words what the first clock held and what it cost.

A record of the shaped questions (`shaped-*.json`) has `set: "shaped"`, the
`table` it asked, the `truth` it was held to, `families` with the geometric
means, and forty-one `queries`. There the rule's clock is `cold_request_ms`
and `warm_request_ms`, with its 95th percentiles in `cold_request_p95_ms` and
`warm_request_p95_ms` (in `families`: `cold_request_geomean_ms`,
`warm_request_geomean_ms`); `cold_ms`, `warm_ms`, `cold_p95_ms` and
`warm_p95_ms` run on until the answer had been compared. The percentiles of
both clocks are counted the same way from the same samples.

Every record of a timed run has a note that begins `Clock:` and says where
its clock stops. `answers_equal_to_other_truth` counts a question's
answers that also equal the truth of the other meaning of a word. A question
that was not asked has `requests: 0` and a `reason`. A question that was asked
and has no latency has a `status` other than `passed` (`timeout`: a request
ran past the rule's 60 s; `wrong_answer`: an answer was not the truth's), the
count of its requests by status in `statuses`, a `reason`, and no place in a
geometric mean; `answers_equal_to_oracle` counts the requests that ended
within the 60 s with the truth's answer. One of the sixteen with a request
that failed or was refused has likewise a `status` other than `passed`, its
`statuses` and no latency.

Beside a record are its `.samples.jsonl.gz` (one line a request) and, for a
table of its own, its `.environment.txt`. Where there was more than one
asking, the samples of each asking the record's figures are not of have a
name that says which: `.first-run.`, `.first-forms.`, `.third-asking.`, and
`.second-load.` of a table loaded again.
`hard-10b-quickwit.network-counters.txt.gz` is a log of that node's network
interface counters, every ten seconds, while the ten billion rows were asked.
Loki's record has three more files beside it: the configuration its
container read (`hard-1b-loki.loki.yaml`), the sender's log
(`hard-1b-loki.send-log.txt`) and a line a minute of Loki during the load
(`hard-1b-loki.load-watch.txt`). At ten billion rows there is a fourth,
`hard-10b-loki.count-pieces.jsonl.gz`: the count of every row, which Loki was
asked for in pieces, a line a piece. A fifth, `hard-10b-loki.rows-alike.jsonl`,
has the twenty requests that were asked about the rows this count leaves out,
and `hard-1b-loki.rows-alike.jsonl` the 21 pairs of such rows at a billion that
the note on the ten billion's count rests on.

What this tree's own runs wrote is in `records/`, with a note of what was and
was not run: [`records/README.md`](records/README.md).
