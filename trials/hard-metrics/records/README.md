# What the hard metrics test's runs wrote

Every figure below is read from a file in this directory. What was not run is
said to be not run.

Siglake's runs: one `m9gd.4xlarge` in us-west-2 (Amazon Linux 2023, arm64, 16
processors, 61 GiB), the table on S3 in the same region, 18 December 2026.
The store is Siglake 1.0.0: the two programs of the GitHub release v1.0.0
for linux arm64, `siglake 1.0.0 (94a68304130f)` and
`siglake-query 1.0.0 (94a68304130f)`, with their own defaults. The
sender, the server and the reader were on the one machine.

Both corpora were put to Siglake 1.0.1 on 20 December 2026, by the same
commands on a machine of the same type. Its records are named for the
release, `hard-metrics-<size>-siglake.1.0.1.json`, and 1.0.0's keep their
names: a later release's record is another file, and the newest stands on the
page with the one before it listed beneath. What 1.0.1 did is under
[Siglake 1.0.1](#siglake-101), with 1.0.0's figures beside it. The sections
before that one are of 1.0.0's records.

Three other stores were put to the `1b` corpus the day after: ClickHouse
behind the OpenTelemetry Collector, DuckDB and Grafana Mimir. What they did, and where it is not the
work Siglake's record is of, is under [Other stores on `1b`](#other-stores-on-1b)
and in no table above it.

| file | what it is |
|---|---|
| `hard-metrics-1b-siglake.json` | the record of the `1b` corpus: the corpus, the load, what is stored, each question |
| `hard-metrics-1b-siglake.samples.jsonl.gz` | every request of its timed run: when it was sent, how long it took, what the reader said it read, whether the answer was the truth's |
| `hard-metrics-1b-siglake.environment.txt` | the programs, their commands, what the reader said of its limits, the machine, the generator's and the manifest's SHA-256 |
| `hard-metrics-1b.manifest.json` | the `1b` corpus's manifest: what it holds and the SHA-256 of each of its files |
| `hard-metrics-1b.truth.json` | its eighteen answers by DuckDB over the generator's Parquet, which every answer was compared with |
| `hard-metrics-10b-siglake.json` | the record of the `10b` corpus: the corpus, the load, what is stored, each question |
| `hard-metrics-10b-siglake.samples.jsonl.gz` | every request of its timed run: when it was sent, how long it took, what the reader said it read, whether the answer was the truth's |
| `hard-metrics-10b-siglake.environment.txt` | the programs, their commands, what the reader said of its limits, the machine, the generator's and the manifest's SHA-256 |
| `hard-metrics-10b.manifest.json` | the `10b` corpus's manifest: what it holds and the SHA-256 of each of its files |
| `hard-metrics-10b.truth.json` | its eighteen answers by DuckDB over the generator's Parquet, which every answer was compared with |
| `hard-metrics-1b-siglake.1.0.1.json`, `.samples.jsonl.gz`, `.environment.txt` | Siglake 1.0.1 on the `1b` corpus: its record, every request of its timed run, and what was run |
| `hard-metrics-10b-siglake.1.0.1.json`, `.samples.jsonl.gz`, `.environment.txt` | Siglake 1.0.1 on the `10b` corpus: the same three |
| `hard-metrics-1b-clickhouse-batch-10000.json`, `.samples.jsonl.gz`, `.environment.txt` | ClickHouse behind the OpenTelemetry Collector on `1b`, batches of 10,000, tables on S3: its record, every request of its timed run, and what was run |
| `hard-metrics-1b-clickhouse-batch-100000.json`, `.samples.jsonl.gz`, `.environment.txt` | the same with batches of 100,000 |
| `hard-metrics-1b-clickhouse-local-disk.json`, `.samples.jsonl.gz`, `.environment.txt` | the same with batches of 100,000 and the tables on the machine's own disk |
| `hard-metrics-1b-duckdb.json`, `.samples.jsonl.gz`, `.environment.txt` | DuckDB over one Parquet file on S3 on `1b`, the hard log test's settings |
| `hard-metrics-1b-duckdb-data-cache.json`, `.samples.jsonl.gz`, `.environment.txt` | the same file asked with DuckDB's cache of remote data on |
| `hard-metrics-1b-mimir.json`, `.samples.jsonl.gz`, `.environment.txt` | Grafana Mimir on `1b`, sent the requests at its own OTLP endpoint and asked in PromQL, its blocks on S3 |

## The corpora

Made by `gen.py` on the machine that ran the store; the manifests' SHA-256 are
in the environment files. The request files and the Parquet of both are kept
in object storage, so that another store can be sent the same bytes; the
manifests here have the SHA-256 of every one of those files.

| | `1b` | `10b` |
|---|---|---|
| points | 1,004,992,911 | 10,086,793,150 |
| OTLP requests | 2,297,264 | 22,004,975 |
| uncompressed OTLP | 322.26 GB, 321 bytes a point | 3,287.86 GB, 326 bytes a point |
| span | 7 days | 14 days |
| series ever seen | 1,636,986 | 14,163,659 |
| series alive in an hour | 76,300 to 87,229 | 392,935 to 421,910 |
| points of gauges | 41,540,278 | 405,676,306 |
| of sums | 551,916,231 | 5,401,480,722 |
| of histograms | 384,128,283 | 4,003,477,446 |
| of exponential histograms | 27,408,119 | 276,158,676 |

## The load

`siglake loadgen` replayed the corpus's requests, zstd bodies as the corpus has
them, in the corpus's order over 16 connections to `siglake serve` on the same
machine. *Acknowledged* is until the last request was answered; *committed* is
until the server said every point was in a committed snapshot of the table.
MiB are of uncompressed OTLP, 2^20 bytes. The server's memory is the highest of
the readings of its resident memory it logged, one a second.

| | `1b` | `10b` |
|---|---|---|
| points sent | 1,004,992,911 | 10,086,793,150 |
| requests that failed, were told to wait, timed out | 0, 0, 0 | 0, 0, 0 |
| requests sent a second time as their connection ended | 0 | 28 |
| acknowledged, seconds | 143.7 | 1,589.1 |
| points a second, acknowledged | 6,992,049 | 6,347,443 |
| MiB a second, acknowledged | 2,138 | 1,973 |
| committed, seconds | 154.1 | 1,597.6 |
| points a second, committed | 6,523,647 | 6,313,598 |
| MiB a second, committed | 1,995 | 1,963 |
| processor seconds of the server, to committed | 2,201 | 24,105 |
| to the table settled | 2,213 | 24,735 |
| most memory the server held, bytes | 20,841,553,920 | 23,720,914,944 |
| files the server wrote | 1,831 | 18,203 |
| merges, and those that failed | 40, 0 | 435, 0 |
| live files once settled | 33 | 211 |
| rows in them | 1,004,992,911 | 10,086,793,150 |
| their data, bytes | 20,469,547,845 (20.37 a point) | 256,627,067,034 (25.44 a point) |
| their indexes, bytes | 2,199,258,407 (2.19 a point) | 32,608,674,256 (3.23 a point) |
| stored for a point, bytes | 22.56 | 28.67 |
| in the table's prefix with the files merged away, bytes | 63,503,658,160 | 854,004,338,145 |

The table was left to settle before anything was asked: the run waited for the
server's merges to end (the waits are in a record's `load.settled`), and the
table's prefix held the same live files and the same bytes after the
questions as before them. The live files are those of the table's current
snapshot; a file's index is the object under `index/` named as the file is.
The files that merges replaced were still in the bucket, and the last row
counts them too.

## The questions

Each question: the reader's process stopped, the host page cache dropped, a
new reader started and ready, then one cold request and 5 warm ones; 3 rounds,
the questions' order turned from round to round. A request has 60 seconds from
when it is sent. Medians of the 3 cold and of the 15 warm requests. Every
answer is compared with the truth.

A time is from the sending of a request until its reply is read whole, by the
asker on the same machine. GETs and MiB are what the reader's reply says it
read from the store for that request. *Right* is how many of the requests'
answers equalled the truth's, by the rules of the test's README. The SQL of
each question as it was asked is in the record (`queries[].sql`), with
DuckDB's for the truth (`truth_sql`).

### `1b`: 1,004,992,911 points

| | what is asked | right | cold ms | warm ms | cold GETs | cold MiB | warm GETs | warm MiB |
|---|---|---|---|---|---|---|---|---|
| m00 | everything that was sent | 18 of 18 | 1,051 | 711 | 2,228 | 121.1 | 0 | 0.0 |
| m01 | the newest value of a gauge | 18 of 18 | 294 | 79.9 | 41 | 17.5 | 8 | 7.5 |
| m02 | the newest value of a gauge | 18 of 18 | 306 | 102 | 51 | 21.5 | 2 | 0.6 |
| m03 | a counter's rate, with resets | 18 of 18 | 548 | 250 | 320 | 181.4 | 76 | 87.2 |
| m04 | a counter's rate, with resets | 18 of 18 | 999 | 276 | 980 | 397.6 | 4 | 1.6 |
| m05 | the top by a gauge at an instant | 18 of 18 | 263 | 87.0 | 49 | 19.9 | 2 | 0.0 |
| m06 | a histogram's counts | 18 of 18 | 5,550 | 4,998 | 1,388 | 560.0 | 5 | 3.6 |
| m07 | a quantile from a histogram | 18 of 18 | 10,773 | 9,978 | 2,777 | 1,093.2 | 12 | 7.2 |
| m08 | a quantile from an exponential histogram | 18 of 18 | 464 | 123 | 130 | 55.9 | 2 | 0.6 |
| m09 | how many series were alive | 18 of 18 | 1,251 | 1,014 | 114 | 60.2 | 0 | 0.0 |
| m10 | how many series were alive | 0 of 18 | no answer: refused each time: memory | | | | | |
| m11 | an average over the whole span | 18 of 18 | 3,394 | 1,886 | 10,985 | 3,117.9 | 1,930 | 2,178.2 |
| m12 | a selection by a pattern | 18 of 18 | 481 | 120 | 277 | 89.7 | 3 | 0.0 |
| m13 | a ratio of two metrics | 18 of 18 | 531 | 170 | 236 | 66.5 | 26 | 28.5 |
| m14 | a ratio of two metrics | 18 of 18 | 454 | 132 | 335 | 158.2 | 4 | 2.1 |
| m15 | what was absent | 18 of 18 | 236 | 86.8 | 54 | 14.0 | 2 | 0.0 |
| m16 | a sum of deltas | 18 of 18 | 282 | 106 | 134 | 89.3 | 3 | 1.4 |
| m17 | two metrics at an instant | 18 of 18 | 237 | 85.5 | 29 | 13.2 | 2 | 0.0 |

17 of 18 questions were answered as the truth has them every time they were
asked.

m10, the series ever seen in the whole span, had no answer. Each time it was
asked the reader gave it up after about 20 seconds: HTTP 507, kind `memory`;
its words are in the question's `details`. Siglake 1.0.0 keeps no number for a
series, so the question groups every point by its metric's name and its maps
of attributes. The questions under way may hold 30,421 MiB together on this
machine by the reader's own default, the groups came to more, and the released
reader puts nothing on a disk to hold more.

The corpus that was loaded was made by gen.py as it stood one commit earlier
(SHA-256 61f81e0332b921124d132eecb4ef025118897522c61694b8ff32c81a4325c7ff),
and the questions were asked by questions.py as it stood then (SHA-256
ccfa30790616bd1a6420721aefc3c10c5af1b7bf0580356a6585da5a27bfb5e9). Since then
`finish` counts the sets of attributes a part at a time, which the ten billion
needed, and `record` writes more; the code that makes the points and the code
that asks are the same. The corpus made again by the changed generator is the
same 676 shard files to the byte, its manifest differs in the generator's hash
alone, and its truth is equal by the test's rules. The manifest beside this
record is the later one.

The sender, the server and the reader ran on the one machine: the sender and
the server together, the reader alone.

### `10b`: 10,086,793,150 points

| | what is asked | right | cold ms | warm ms | cold GETs | cold MiB | warm GETs | warm MiB |
|---|---|---|---|---|---|---|---|---|
| m00 | everything that was sent | 18 of 18 | 14,256 | 7,312 | 22,022 | 1,345.4 | 0 | 0.0 |
| m01 | the newest value of a gauge | 18 of 18 | 407 | 83.3 | 49 | 17.1 | 8 | 7.2 |
| m02 | the newest value of a gauge | 18 of 18 | 428 | 112 | 150 | 37.6 | 3 | 0.1 |
| m03 | a counter's rate, with resets | 18 of 18 | 1,844 | 560 | 2,127 | 1,119.6 | 362 | 393.9 |
| m04 | a counter's rate, with resets | 18 of 18 | 4,221 | 3,172 | 6,549 | 3,139.6 | 5,696 | 3,026.5 |
| m05 | the top by a gauge at an instant | 18 of 18 | 297 | 80.6 | 107 | 27.6 | 2 | 0.0 |
| m06 | a histogram's counts | 18 of 18 | 40,393 | 39,157 | 6,815 | 2,484.0 | 18 | 3.2 |
| m07 | a quantile from a histogram | 0 of 3 | no answer: none in 60 s | | | | | |
| m08 | a quantile from an exponential histogram | 18 of 18 | 814 | 152 | 467 | 172.6 | 5 | 0.7 |
| m09 | how many series were alive | 18 of 18 | 7,897 | 6,791 | 644 | 317.2 | 20 | 59.8 |
| m10 | how many series were alive | 0 of 18 | no answer: refused each time: memory | | | | | |
| m11 | an average over the whole span | 18 of 18 | 32,433 | 31,469 | 108,459 | 37,947.7 | 108,139 | 36,561.8 |
| m12 | a selection by a pattern | 18 of 18 | 1,139 | 242 | 1,379 | 508.0 | 5 | 0.0 |
| m13 | a ratio of two metrics | 18 of 18 | 682 | 261 | 764 | 243.6 | 94 | 92.3 |
| m14 | a ratio of two metrics | 18 of 18 | 1,164 | 343 | 1,769 | 598.0 | 5 | 1.1 |
| m15 | what was absent | 18 of 18 | 259 | 86.4 | 162 | 34.6 | 2 | 0.0 |
| m16 | a sum of deltas | 18 of 18 | 987 | 198 | 773 | 491.6 | 14 | 0.5 |
| m17 | two metrics at an instant | 18 of 18 | 234 | 77.9 | 71 | 19.5 | 2 | 0.0 |

16 of 18 questions were answered as the truth has them every time they were
asked.

m07, the 95th percentile of a service's requests by route over a day, had no
answer in the 60 seconds a request is given, in each of the three rounds.
Asked once before the timed run, under the reader's own limit of 300 seconds,
it answered in 79 seconds and its answer was the truth's
(`asked_once_before`).

m10, the series ever seen in the whole span, had no answer. Each time it was
asked the reader gave it up within ten seconds: HTTP 507, kind `memory`; its
words are in the question's `details`. Siglake 1.0.0 keeps no number for a
series, so the question groups every point by its metric's name and its maps
of attributes. The questions under way may hold 30,421 MiB together on this
machine by the reader's own default, the groups came to more, and the released
reader puts nothing on a disk to hold more.

28 requests were sent a second time: each had gone out as the server was
ending the connection it was on and was not acknowledged, so the loader sent
it once more on another. None failed, and the table holds each point once: its
live rows are the corpus's points.

The shards that were loaded were written by gen.py as it stood one commit
earlier (SHA-256
61f81e0332b921124d132eecb4ef025118897522c61694b8ff32c81a4325c7ff), whose code
for making the points is the same. `finish`, the manifest and the truth are
the present generator's. The sample and the billion made by both are the same
shard files to the byte.

The sender, the server and the reader ran on the one machine: the sender and
the server together, the reader alone.

## Siglake 1.0.1

Both corpora were put to Siglake 1.0.1 on 20 December 2026, on a machine of
the type 1.0.0's runs had (`m9gd.4xlarge` in us-west-2, the table on S3 in the
same region), one machine for each. The store is the two programs of the
GitHub release v1.0.1 for linux arm64, `siglake 1.0.1 (b61f6bc4f99b)` and
`siglake-query 1.0.1 (b61f6bc4f99b)`, with their own defaults, started by the
commands 1.0.0 was started by; the SHA-256 of the release's file is in a
record's `setup`. No corpus was made again: the request files are those kept
from 1.0.0's runs, each held to the size and the SHA-256 its manifest gives
before it was sent, the truth is the same file, and each question's SQL is
letter for letter the one 1.0.0 was asked. The records are
`hard-metrics-<size>-siglake.1.0.1.json`, with their samples and environment
files beside them; 1.0.0's keep their names. In every table below 1.0.0's
figures are beside 1.0.1's, read from its record.

### The load, 1.0.1 beside 1.0.0

As under [The load](#the-load): `siglake loadgen` replayed the corpus's
requests over 16 connections to `siglake serve` on the same machine, and the
table was left to settle before anything was asked.

| | `1b`, 1.0.1 | `1b`, 1.0.0 | `10b`, 1.0.1 | `10b`, 1.0.0 |
|---|---|---|---|---|
| points sent | 1,004,992,911 | 1,004,992,911 | 10,086,793,150 | 10,086,793,150 |
| requests that failed, were told to wait, timed out | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 |
| requests sent a second time as their connection ended | 0 | 0 | 38 | 28 |
| acknowledged, seconds | 142.5 | 143.7 | 1,593.5 | 1,589.1 |
| points a second, acknowledged | 7,050,701 | 6,992,049 | 6,330,140 | 6,347,443 |
| MiB a second, acknowledged | 2,156 | 2,138 | 1,968 | 1,973 |
| committed, seconds | 149.1 | 154.1 | 1,602.5 | 1,597.6 |
| points a second, committed | 6,742,565 | 6,523,647 | 6,294,482 | 6,313,598 |
| MiB a second, committed | 2,062 | 1,995 | 1,957 | 1,963 |
| processor seconds of the server, to committed | 2,171 | 2,201 | 24,122 | 24,105 |
| to the table settled | 2,188 | 2,213 | 24,735 | 24,735 |
| most memory the server held, bytes | 20,809,117,696 | 20,841,553,920 | 24,378,855,424 | 23,720,914,944 |
| files the server wrote | 1,840 | 1,831 | 18,198 | 18,203 |
| merges, and those that failed | 41, 0 | 40, 0 | 437, 0 | 435, 0 |
| live files once settled | 30 | 33 | 207 | 211 |
| rows in them | 1,004,992,911 | 1,004,992,911 | 10,086,793,150 | 10,086,793,150 |
| their data, bytes | 20,470,816,271 (20.37 a point) | 20,469,547,845 (20.37 a point) | 256,628,267,121 (25.44 a point) | 256,627,067,034 (25.44 a point) |
| their indexes, bytes | 2,202,419,381 (2.19 a point) | 2,199,258,407 (2.19 a point) | 32,608,762,303 (3.23 a point) | 32,608,674,256 (3.23 a point) |
| stored for a point, bytes | 22.56 | 22.56 | 28.67 | 28.67 |
| in the table's prefix with the files merged away, bytes | 64,660,420,670 | 63,503,658,160 | 855,411,120,724 | 854,004,338,145 |

### `1b`, 1.0.1 beside 1.0.0

1,004,992,911 points, asked as under [The questions](#the-questions): 3
rounds, a cold request and 5 warm ones of a reader just started, 60 seconds
for a request. The last three columns are 1.0.0's.

| | what is asked | right | cold ms | warm ms | cold GETs | cold MiB | warm GETs | warm MiB | 1.0.0: right | cold ms | warm ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| m00 | everything that was sent | 18 of 18 | 939 | 707 | 1,907 | 121.2 | 0 | 0.0 | 18 of 18 | 1,051 | 711 |
| m01 | the newest value of a gauge | 18 of 18 | 265 | 76.1 | 39 | 16.0 | 7 | 6.4 | 18 of 18 | 294 | 79.9 |
| m02 | the newest value of a gauge | 18 of 18 | 283 | 96.6 | 53 | 22.2 | 2 | 0.6 | 18 of 18 | 306 | 102 |
| m03 | a counter's rate, with resets | 18 of 18 | 505 | 249 | 340 | 196.0 | 78 | 89.6 | 18 of 18 | 548 | 250 |
| m04 | a counter's rate, with resets | 18 of 18 | 827 | 279 | 963 | 393.6 | 5 | 1.5 | 18 of 18 | 999 | 276 |
| m05 | the top by a gauge at an instant | 18 of 18 | 234 | 87.5 | 54 | 21.6 | 2 | 0.0 | 18 of 18 | 263 | 87.0 |
| m06 | a histogram's counts | 18 of 18 | 975 | 330 | 1,353 | 556.1 | 5 | 3.5 | 18 of 18 | 5,550 | 4,998 |
| m07 | a quantile from a histogram | 18 of 18 | 1,014 | 483 | 1,373 | 566.1 | 10 | 7.1 | 18 of 18 | 10,773 | 9,978 |
| m08 | a quantile from an exponential histogram | 18 of 18 | 354 | 109 | 99 | 44.5 | 2 | 0.6 | 18 of 18 | 464 | 123 |
| m09 | how many series were alive | 18 of 18 | 1,149 | 979 | 93 | 51.7 | 0 | 0.0 | 18 of 18 | 1,251 | 1,014 |
| m10 | how many series were alive | 0 of 18 | no answer: refused each time: memory | | | | | | 0 of 18 | no answer: refused each time: memory |  |
| m11 | an average over the whole span | 18 of 18 | 3,202 | 1,899 | 10,729 | 3,118.3 | 1,941 | 2,182.6 | 18 of 18 | 3,394 | 1,886 |
| m12 | a selection by a pattern | 18 of 18 | 306 | 101 | 253 | 79.1 | 2 | 0.0 | 18 of 18 | 481 | 120 |
| m13 | a ratio of two metrics | 18 of 18 | 482 | 170 | 205 | 58.9 | 24 | 24.7 | 18 of 18 | 531 | 170 |
| m14 | a ratio of two metrics | 18 of 18 | 381 | 124 | 319 | 139.9 | 3 | 0.7 | 18 of 18 | 454 | 132 |
| m15 | what was absent | 18 of 18 | 222 | 85.5 | 64 | 14.2 | 2 | 0.0 | 18 of 18 | 236 | 86.8 |
| m16 | a sum of deltas | 18 of 18 | 264 | 101 | 122 | 74.4 | 2 | 0.7 | 18 of 18 | 282 | 106 |
| m17 | two metrics at an instant | 18 of 18 | 219 | 86.6 | 30 | 12.8 | 2 | 0.0 | 18 of 18 | 237 | 85.5 |

17 of 18 questions were answered as the truth has them every time they were
asked; 1.0.0's record has 17 of 18. Over the 17 questions both releases
answered every time, the geometric mean of the cold medians is 495 ms and of
the warm ones 203 ms, where 1.0.0's are 710 and 293.

m10, the series ever seen in the whole span, had no answer. Each time it was
asked the reader gave it up, after 0.5 to 24.9 seconds: HTTP 507, kind
`memory`; its words are in the question's `details`. 1.0.0's record has the
same outcome for it.

m11 was not answered in the one asking before the timed run, in which a single
reader is asked the eighteen questions in their order: HTTP 507, kind
`memory`, after 1.4 seconds; the reply's words are under the question's
`asked_once_before`. In the rounds, where each question has a reader of its
own, every one of its 18 answers was the truth's.

The commands are the test's README's, which are 1.0.0's names for the
programs: `siglake serve` and `siglake-query serve`. 1.0.1 takes them still;
its own pages name the same programs `siglake ingest` and `siglake query`.

The loader's wait: with `--wait-merged` the loader of 1.0.1 returns when it
finds the table at rest, where 1.0.0's returned at the commit. Here the table
was at rest from 179.8 seconds after the loader's first request, when the last
merge was in it; the loader returned once that rest had lasted 15 seconds,
194.8 seconds after its first request, 45.8 of them waited after the commit,
and said the table settled, 7 merges having ended while it waited
(`load.loader_wait`). `committed_seconds` and the rates are by the clock of
1.0.0's record, and the server was then left up by the same waits
(`load.settled`).

The requests are the corpus's own files as they were kept when 1.0.0's record
was taken, each held to the size and the SHA-256 the manifest gives it before
it was sent; the corpus was not made again. The questions were asked by
questions.py as the repository had it on the day (its SHA-256 is in the
environment file): each question's SQL, and DuckDB's for the truth, is letter
for letter the one in 1.0.0's record.

The sender, the server and the reader ran on the one machine: the sender and
the server together, the reader alone.

### `10b`, 1.0.1 beside 1.0.0

10,086,793,150 points, asked as under [The questions](#the-questions): 3
rounds, a cold request and 5 warm ones of a reader just started, 60 seconds
for a request. The last three columns are 1.0.0's.

| | what is asked | right | cold ms | warm ms | cold GETs | cold MiB | warm GETs | warm MiB | 1.0.0: right | cold ms | warm ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| m00 | everything that was sent | 18 of 18 | 10,835 | 7,266 | 22,012 | 1,345.3 | 0 | 0.0 | 18 of 18 | 14,256 | 7,312 |
| m01 | the newest value of a gauge | 18 of 18 | 285 | 107 | 48 | 17.3 | 7 | 6.1 | 18 of 18 | 407 | 83.3 |
| m02 | the newest value of a gauge | 18 of 18 | 364 | 112 | 152 | 38.7 | 3 | 0.2 | 18 of 18 | 428 | 112 |
| m03 | a counter's rate, with resets | 18 of 18 | 1,642 | 538 | 2,133 | 1,122.0 | 365 | 392.1 | 18 of 18 | 1,844 | 560 |
| m04 | a counter's rate, with resets | 18 of 18 | 3,873 | 3,111 | 6,534 | 3,133.3 | 5,695 | 3,021.3 | 18 of 18 | 4,221 | 3,172 |
| m05 | the top by a gauge at an instant | 18 of 18 | 283 | 79.8 | 114 | 29.9 | 2 | 0.0 | 18 of 18 | 297 | 80.6 |
| m06 | a histogram's counts | 18 of 18 | 2,965 | 1,860 | 6,914 | 2,474.8 | 13 | 3.1 | 18 of 18 | 40,393 | 39,157 |
| m07 | a quantile from a histogram | 18 of 18 | 4,511 | 3,653 | 7,058 | 2,510.8 | 26 | 6.3 | 0 of 3 | no answer: none in 60 s |  |
| m08 | a quantile from an exponential histogram | 18 of 18 | 372 | 131 | 353 | 154.1 | 3 | 0.6 | 18 of 18 | 814 | 152 |
| m09 | how many series were alive | 18 of 18 | 7,878 | 6,823 | 621 | 299.1 | 23 | 67.5 | 18 of 18 | 7,897 | 6,791 |
| m10 | how many series were alive | 0 of 18 | no answer: refused each time: memory | | | | | | 0 of 18 | no answer: refused each time: memory |  |
| m11 | an average over the whole span | 18 of 18 | 32,232 | 31,248 | 108,399 | 37,945.0 | 107,993 | 36,558.9 | 18 of 18 | 32,433 | 31,469 |
| m12 | a selection by a pattern | 18 of 18 | 1,013 | 233 | 1,189 | 505.6 | 5 | 0.0 | 18 of 18 | 1,139 | 242 |
| m13 | a ratio of two metrics | 18 of 18 | 519 | 230 | 713 | 224.6 | 82 | 87.8 | 18 of 18 | 682 | 261 |
| m14 | a ratio of two metrics | 18 of 18 | 908 | 333 | 1,756 | 593.6 | 5 | 1.1 | 18 of 18 | 1,164 | 343 |
| m15 | what was absent | 18 of 18 | 277 | 84.4 | 185 | 37.7 | 2 | 0.0 | 18 of 18 | 259 | 86.4 |
| m16 | a sum of deltas | 18 of 18 | 896 | 187 | 776 | 490.7 | 15 | 0.7 | 18 of 18 | 987 | 198 |
| m17 | two metrics at an instant | 18 of 18 | 228 | 81.7 | 72 | 21.3 | 2 | 0.0 | 18 of 18 | 234 | 77.9 |

17 of 18 questions were answered as the truth has them every time they were
asked; 1.0.0's record has 16 of 18. Over the 16 questions both releases
answered every time, the geometric mean of the cold medians is 1,186 ms and of
the warm ones 497 ms, where 1.0.0's are 1,635 and 609.

m10, the series ever seen in the whole span, had no answer. Each time it was
asked the reader gave it up, after 6.3 to 15.6 seconds: HTTP 507, kind
`memory`; its words are in the question's `details`. 1.0.0's record has the
same outcome for it.

m11 was not answered in the one asking before the timed run, in which a single
reader is asked the eighteen questions in their order: HTTP 507, kind
`memory`, after 2.3 seconds; the reply's words are under the question's
`asked_once_before`. In the rounds, where each question has a reader of its
own, every one of its 18 answers was the truth's.

38 requests were sent a second time: each had gone out as the server was
ending the connection it was on and was not acknowledged, so the loader sent
it once more on another. None failed, and the table holds each point once: its
live rows are the corpus's points.

The commands are the test's README's, which are 1.0.0's names for the
programs: `siglake serve` and `siglake-query serve`. 1.0.1 takes them still;
its own pages name the same programs `siglake ingest` and `siglake query`.

The loader's wait: with `--wait-merged` the loader of 1.0.1 returns when it
finds the table at rest, where 1.0.0's returned at the commit. Here the table
was at rest from 2,104.3 seconds after the loader's first request, when the
last merge was in it; the loader returned once that rest had lasted 15
seconds, 2,119.4 seconds after its first request, 516.9 of them waited after
the commit, and said the table settled, 88 merges having ended while it waited
(`load.loader_wait`). `committed_seconds` and the rates are by the clock of
1.0.0's record, and the server was then left up by the same waits
(`load.settled`).

The requests are the corpus's own files as they were kept when 1.0.0's record
was taken, each held to the size and the SHA-256 the manifest gives it before
it was sent; the corpus was not made again. The questions were asked by
questions.py as the repository had it on the day (its SHA-256 is in the
environment file): each question's SQL, and DuckDB's for the truth, is letter
for letter the one in 1.0.0's record.

The sender, the server and the reader ran on the one machine: the sender and
the server together, the reader alone.

## Other stores on `1b`

Three other stores were put to the `1b` corpus on 19 December 2026, each on
one `m9gd.4xlarge` of its own in us-west-2, under the test's rules and by the
method of the hard log test: ClickHouse 26.11.24.18 behind the OpenTelemetry
Collector contrib 0.167.0, both under the Apache License 2.0, DuckDB 2.0.1,
under the MIT licence, and Grafana Mimir 3.2.7, under the AGPL-3.0, from the
image its open-source project publishes. Each was the newest stable release
on the day and was installed as its own documentation says; the checksums or
the image's digest, and where each licence was read, are in a record's
`setup` and in its environment file. None of them was given the work
Siglake's record is of, and each part below says where it differs. Nothing
above this section is changed by it. Siglake's column in the tables below is
of its 1.0.0 record, which stood when they were made; 1.0.1's figures are
under [Siglake 1.0.1](#siglake-101). `10b` was put to none of them; the last
part says why.

| record | the store | where its table is | what it was given |
|---|---|---|---|
| `hard-metrics-1b-clickhouse-batch-10000.json` | ClickHouse behind the collector, batches of 10,000 | an S3 disk | the corpus's requests, as OTLP |
| `hard-metrics-1b-clickhouse-batch-100000.json` | the same, batches of 100,000 | an S3 disk | the requests |
| `hard-metrics-1b-clickhouse-local-disk.json` | the same, batches of 100,000 | the machine's own NVMe disk | the requests |
| `hard-metrics-1b-duckdb.json` | DuckDB, the hard log test's settings | one Parquet file on S3 | the generator's Parquet of the same points, not the requests |
| `hard-metrics-1b-duckdb-data-cache.json` | DuckDB, its cache of remote data on | the same file | nothing more: the same file asked again |
| `hard-metrics-1b-mimir.json` | Grafana Mimir, one process | blocks on S3 | the corpus's requests, as OTLP, at its own endpoint |

### The loads beside Siglake's

| | Siglake 1.0.0 | ClickHouse, batches of 10,000, S3 | ClickHouse, batches of 100,000, S3: the first load | the same, sent again | ClickHouse, batches of 100,000, its own disk | DuckDB 2.0.1 | Grafana Mimir 3.2.7 |
|---|---|---|---|---|---|---|---|
| points sent | 1,004,992,911 | 1,004,992,911 | 1,004,992,911 | 1,004,992,911 | 1,004,992,911 | 1,004,992,911 | 1,004,992,911 |
| acknowledged, seconds | 143.7 | 8,675.5 | 1,315.1 | 1,279.2 | 953.3 |  | 7,020.1 |
| points a second, acknowledged | 6,992,049 | 115,843 | 764,187 | 785,647 | 1,054,269 |  | 143,159 |
| MiB of OTLP a second, acknowledged | 2,138.2 | 35.4 | 233.7 | 240.3 | 322.4 |  | 43.8 |
| every point in the table (committed), seconds | 154.1 | never | 1,320.1 | 1,284.2 | 958.3 | 570.7 | 8,674.3 |
| points a second, committed | 6,523,647 |  | 761,289 | 782,585 | 1,048,762 | 1,761,089 | 115,859 |
| MiB of OTLP a second, committed | 1,994.9 |  | 232.8 | 239.3 | 320.7 |  | 35.4 |
| MiB of Parquet read a second |  |  |  |  |  | 36.0 |  |
| merges ended, seconds | 154.1 | 9,668.5 | 2,949.8 | 2,980.0 | 989.5 |  | 11,594.7 ‡ |
| requests that failed, were told to wait, timed out | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 |  | 0, 1,786, 0 |
| points the collector gave up on |  | 652,191 | 0 | 0 | 0 |  |  |
| rows in the table once settled | 1,004,992,911 | 1,007,972,158 | 1,004,992,911 | 1,004,992,911 | 1,004,992,911 | 1,004,992,911 | 1,004,992,911 samples, one a point |
| stored for them, bytes | 22,668,806,252 (21.11 GiB) | 23,668,238,887 (22.04 GiB) | 23,821,257,205 (22.19 GiB) | 23,798,655,685 (22.16 GiB) | 23,801,087,260 (22.17 GiB) | 20,064,025,752 (18.69 GiB) | 18,370,980,014 (17.11 GiB) |
| stored for a point, bytes | 22.56 | 23.48 | 23.70 | 23.68 | 23.68 | 19.96 | 18.28 |
| most memory while loading, bytes | 20,841,553,920 (19.41 GiB) | 11,262,316,544 (10.49 GiB) | 11,686,989,824 (10.88 GiB) | 11,733,082,112 (10.93 GiB) | 7,617,646,592 (7.09 GiB) | 52,527,108,096 (48.92 GiB) | 62,463,242,240 (58.17 GiB) |
| most memory the collector held, bytes |  | 4,543,930,368 (4.23 GiB) | 7,075,467,264 (6.59 GiB) | 6,344,032,256 (5.91 GiB) | 6,842,818,560 (6.37 GiB) |  |  |
| requests to write to S3 until settled, and those S3 answered with SlowDown |  | 7,937,244, 158,105 |  | 3,080,648, 63,348 |  |  |  |
| lines of the store's log with S3's SlowDown while sending |  | 147,027 | 93,085 | 39,421 |  |  | 0 |

Siglake's column is its record's, as above. For ClickHouse *acknowledged* is
the collector's answer to the sender's last request, which says that the
points are in the collector's memory; *committed* is the first of the
once-a-second readings at which the tables' active parts held every point that
was sent. DuckDB was not sent the requests: its seconds are of one sorted COPY
of the generator's Parquet and are not to be read against the others'. Memory
is the most a process held: Siglake's server, ClickHouse's server with the
collector's in the row below it (a second process on the same machine), for
DuckDB the process that ran the COPY, and Mimir's one process. MiB are 2^20 bytes of uncompressed
OTLP, GiB 2^30 bytes. The load with batches of 100,000 on S3 was sent twice;
its part below says why, and what this test takes from the two. They are 2.8%
apart, and neither had the bucket to itself: something else was writing to it
under another prefix both times. So this test does not take ClickHouse's rate
into S3 as settled closer than 3%.

Grafana Mimir was sent the requests by this test's own sender
(`engines/mimir/send.py`) and answers them itself. *Acknowledged* is its 200 to
the last request: the samples are in its ingester's memory and in its log on
the machine's disk. *Committed* is when it had counted every point, asked as
a question is asked: every sample was in a block on S3 after 7,037.0 s
(142,815 points and 43.7 MiB a second), and the 1,637.3 s
after that are the wait for the bucket's index and the store-gateway's
reading of it, each every 15 minutes as they come, and the count itself. Its
"told to wait" are the requests it answered with 503 and was sent again. Its
rows are the samples of the series that stand for a point one for one; it
holds 7,395,551,374 samples in all, 7.36 a point, since a histogram of 15
buckets is seventeen series. Its stored bytes are of the 7 blocks its compactor
left.

‡ Mimir's compactions were last seen then, and the time is not what a Mimir
left alone would take: its process was stopped and started on the way. Its
part below says how.

### The questions beside Siglake's

Medians in milliseconds of the 3 cold requests, then of the 15 warm ones, by
the rule stated under [The questions](#the-questions). The last two columns
are DuckDB's second record and Grafana Mimir, which was asked in PromQL.

Cold:

| | Siglake 1.0.0 | ClickHouse, batches of 10,000, S3 | ClickHouse, batches of 100,000, S3 | ClickHouse, batches of 100,000, its own disk | DuckDB 2.0.1 | DuckDB, data cache on | Grafana Mimir 3.2.7 |
|---|---|---|---|---|---|---|---|
| m00 | 1,051 | not the truth's | 5,588 | 46.9 | 3,716 | 3,799 | 30,710 |
| m01 | 294 | 1,093 † | 1,437 † | 11.5 † | 274 | 247 | 231 |
| m02 | 306 | 1,320 | 823 | 92.0 | 323 | 208 | 300 |
| m03 | 548 | 1,712 | 1,798 | 138 | 875 | 303 | not the truth's |
| m04 | 999 | 2,338 | 1,938 | 193 | 643 | 370 | 474 |
| m05 | 263 | 1,255 | 764 | 79.1 | 307 | 244 | 259 |
| m06 | 5,550 | 1,633 | 2,356 | 266 | 5,097 | 4,063 | not the truth's |
| m07 | 10,773 | 2,355 | 2,388 | 456 | 4,946 | 4,395 | not the truth's |
| m08 | 464 | 1,263 | 1,287 | 59.8 | 679 | 551 | cannot be said |
| m09 | 1,251 | 1,977 | 2,208 | 382 | 345 | 353 | 6,434 |
| m10 | refused | 51,775 | 54,572 | 38,178 | 11,322 | 11,202 | 32,274 |
| m11 | 3,394 | not the truth's | 2,476 | 325 | 573 | 426 | 6,466 |
| m12 | 481 | 1,405 | 1,655 | 43.2 | 351 | 296 | 259 |
| m13 | 531 | 1,717 | 1,906 | 114 | 640 | 365 | 415 |
| m14 | 454 | 1,362 | 1,551 | 110 | 960 | 667 | 627 |
| m15 | 236 | 813 † | 1,143 † | 16.9 † | 240 | 187 | 474 |
| m16 | 282 | 1,350 | 1,349 | 64.2 | 392 | 248 | 436 |
| m17 | 237 | 1,240 | 1,324 | 56.7 | 1,073 | 297 | 296 |
| the truth's every time | 17 of 18 | 14 of 18 | 16 of 18 | 16 of 18 | 18 of 18 | 18 of 18 | 14 of 18 |
| the truth's to the second and no closer † |  | 2 | 2 | 2 |  |  |  |

Warm:

| | Siglake 1.0.0 | ClickHouse, batches of 10,000, S3 | ClickHouse, batches of 100,000, S3 | ClickHouse, batches of 100,000, its own disk | DuckDB 2.0.1 | DuckDB, data cache on | Grafana Mimir 3.2.7 |
|---|---|---|---|---|---|---|---|
| m00 | 711 | not the truth's | 2.0 | 1.9 | 3,619 | 390 | 20,834 |
| m01 | 79.9 | 163 † | 154 † | 5.0 † | 262 | 88.6 | 49.3 |
| m02 | 102 | 143 | 124 | 6.1 | 325 | 78.6 | 95.5 |
| m03 | 250 | 382 | 357 | 66.9 | 781 | 107 | not the truth's |
| m04 | 276 | 818 | 847 | 123 | 603 | 120 | 249 |
| m05 | 87.0 | 128 | 112 | 6.3 | 304 | 95.8 | 83.1 |
| m06 | 4,998 | 544 | 578 | 168 | 5,102 | 1,708 | not the truth's |
| m07 | 9,978 | 1,062 | 1,139 | 335 | 5,126 | 1,804 | not the truth's |
| m08 | 123 | 174 | 198 | 18.7 | 645 | 327 | cannot be said |
| m09 | 1,014 | 570 | 494 | 282 | 339 | 166 | 4,530 |
| m10 | refused | 43,225 | 47,844 | 37,891 | 11,236 | 10,618 | 21,408 |
| m11 | 1,886 | not the truth's | 633 | 218 | 493 | 127 | 5,786 |
| m12 | 120 | 199 | 196 | 20.5 | 329 | 86.0 | 81.0 |
| m13 | 170 | 287 | 263 | 21.7 | 639 | 158 | 178 |
| m14 | 132 | 202 | 216 | 49.5 | 961 | 132 | 230 |
| m15 | 86.8 | 107 † | 112 † | 12.2 † | 236 | 80.7 | 290 |
| m16 | 106 | 143 | 145 | 11.3 | 378 | 88.2 | 246 |
| m17 | 85.5 | 154 | 132 | 7.8 | 1,058 | 195 | 56.4 |

† Not the truth's by the test's rule, and the truth's with its times cut down
to the second: the tables that the collector's exporter makes keep a point's
time to the second and no more. The time is given beside that second verdict
and is no part of the first; the test gives no time to an answer that is not
the truth's.

A cold request is not the same work in every column. Siglake's reader is a
process started new, with nothing of the table on the machine. ClickHouse says
it is ready before it has read its tables' parts, so that reading, from S3 or
from the disk, is inside its cold time. DuckDB's worker reads the file's
footer before it says it is ready, outside its cold time. A warm request is
not the same either: ClickHouse with its tables on S3 fetches its columns
from S3 again and keeps marks and the primary index in memory; with its tables
on the machine's disk it finds them in the host's page cache; DuckDB with the
hard log test's settings reads from S3 again all but the footer, and with its
data cache on keeps what it read in memory. Mimir keeps each block's index
header in a file on the machine's disk, which a stop leaves there, and opens
at a start the headers that were in use before the stop: a cold request of
its fetches from S3 the rest of a block's index and its chunks. Between warm
requests it keeps what it has read of an index in its own memory and has no
cache of chunks or of results, as it comes.

### ClickHouse 26.11.24.18 behind the OpenTelemetry Collector

ClickHouse's documentation for OpenTelemetry has the OpenTelemetry Collector
take the OTLP and the
collector's ClickHouse exporter write it, into tables the exporter makes: one
for each kind of metric, a row for a point. That is what was run. The server
is the official image `clickhouse/clickhouse-server:26.11.24.18`, by its
digest, in Docker on the host's network as the hard log test ran it. The
collector is contrib 0.167.0, a process on the same machine, with the
exporter's settings as ClickHouse's documentation gives them: lz4,
asynchronous inserts, a timeout of 5 s, a queue of 1,000, retries for 300 s.
The sender is the loader that loaded Siglake's record, sending the same file
of requests over the same 16 connections to the collector's OTLP/HTTP
receiver. The questions are asked over ClickHouse's HTTP interface in its own
SQL (`questions.py`, the class `ClickHouse`); each question's SQL as it was
asked is in a record's `queries[].sql`.

Where this is not the work Siglake's record is of:

- **A second program stands between.** The collector answers the sender when
  a request's points are in the queue of its exporter, in memory; what
  ClickHouse then makes of them the sender is not told, and the first record
  below shows what that can come to. The collector's processors and memory are
  the machine's: in the record with the tables on the machine's disk it used
  6,339 processor seconds while the requests were sent, beside ClickHouse's
  6,752, on 16 processors that the sender shared. A store that takes OTLP
  itself has no second program.
- **The exporter's tables keep less than was sent.** A point's time and start
  time to the second (`TimeUnix DateTime`), every value of a gauge or a sum as
  a 64-bit float, every attribute as a string. The two questions that answer
  with a point's own time, m01 and m15, therefore cannot be answered as the
  truth has them, and in all three records they were not, 18 times of 18.
  That is the test's verdict and it stands. Beside it each record keeps a
  second one (`verdicts`, and `to_the_second` in the two questions): asked
  once more after the timed rounds, both answers were the truth's with its
  times cut down to the whole second, in all three records
  (`engines/clickhouse/to_the_second.py`). The other questions ask a range
  from its first second up to but not its last, as the test's README says.
- **A table on an S3 disk is not whole in S3.** In the two records with the
  tables on S3 a part's columns and indexes are objects in the bucket under
  names ClickHouse makes up, and which object is which file of which part is
  kept on the machine's disk (5,333,837 bytes of it for the tables that were
  asked). The bucket alone is not the table. No cache of S3 was put on the
  machine's disk: that is the disk the hard log test's ClickHouse had, and
  the disk ClickHouse's guide to tables in S3 puts a table on.
- **What is this test's and not the documentation's.** The tables were made
  beforehand from the exporter's own DDL at v0.167.0 with one setting added,
  the disk (`engines/clickhouse/tables.py`), and the exporter ran with
  `create_schema: false`. A full queue makes the sender wait
  (`block_on_overflow: true`) where the exporter by default refuses the
  request; on the sample of 82 million points that default lost nothing, the
  sender sending each refused request again, and took 4% longer. Batches are
  made in the exporter's own queue, where the exporter's README now has them
  made. ClickHouse's two caches of results were off for the questions
  (`use_query_cache`, `use_query_condition_cache`), as in the hard log test.
  Everything else is ClickHouse's and the exporter's own.
- **m00 is not a scan.** ClickHouse answers a count of a whole table from the
  row counts of its parts and reads no column: 2.0 ms warm with nothing
  fetched. Its cold time is the reading of the parts after a start.
- **Stopping and starting.** By the test's rule the server is stopped, the
  host's page cache dropped and the server started before each question. It
  answers `SELECT 1` between 1.5 and 1.9 seconds after the start. The first stop after
  a load took 1,748, 2,331 and 2,393 seconds in the three records, in the order
  below: ClickHouse was writing out its log of stack samples
  (`system.trace_log`), which it keeps by its own configuration, and does not
  stop before it has. That time is in no figure here.

GETs and MiB in the tables below are ClickHouse's own for a request
(`S3GetObject` and `ReadBufferFromS3Bytes` in `system.query_log`). Where a
warm cell is empty, ClickHouse's log had no row for one of the warm requests
when it was read, and the record gives no median.

#### Batches of 10,000, tables on S3: `hard-metrics-1b-clickhouse-batch-10000.json`

Batches of at least 10,000 points are the figure in the examples of
ClickHouse's documentation. At this size the load did not hold. The inserts
made parts faster than ClickHouse's merges, which read and write S3, joined
them: the tables had 1,296 active parts 60 seconds in and 26,475 at the most.
ClickHouse held inserts back 74,544 times, 47,221 seconds in all, and from
1,459 seconds on it refused inserts into a partition that had 3,000 parts
(`TOO_MANY_PARTS`; the limit is its default): 2,992 refusals by its own count.
The exporter writes a batch's points to each kind's table at once and fails
the whole batch if one table refuses; the collector then sends the whole
batch again, and after 300 seconds of that gives it up. It sent 844 batches
again and gave up 52, which held 652,191 points. The sender was told none of
this: every request was acknowledged, in 8,675.5 seconds, 115,843 points a
second (35.4 MiB a second).

When the tables came to rest they held 1,007,972,158 rows where the corpus
has 1,004,992,911 points: 424,788 fewer of histograms, and 171,939 more of
gauges, 2,683,359 more of sums and 548,737 more of exponential histograms,
written again with each batch that was sent again. There was no moment at
which they held every point that was sent and no other, and the record has no
committed time.

This load was not alone in the bucket: the load with batches of 100,000
began 1,004 seconds into it, under another prefix. Before that this one had
already slowed from about 418,000 points a second over its first two minutes
to about 151,000 between 300 and 600 seconds, and its parts had grown without
a pause; what share of what followed the other load had, this run cannot say.
Up to the tables' settling S3 answered 158,105 of ClickHouse's 7,937,244 requests
to write with 503 SlowDown, each of which ClickHouse sent again.

The questions were asked of the tables as they were:

| | what is asked | the truth's | cold ms | warm ms | cold GETs | cold MiB | warm GETs | warm MiB |
|---|---|---|---|---|---|---|---|---|
| m00 | everything that was sent | 0 of 18 | answered each time, and not as the truth has it |  |  |  |  |  |
| m01 | the newest value of a gauge | 0 of 18, and the truth's to the second † | 1,093 † | 163 † |  |  |  |  |
| m02 | the newest value of a gauge | 18 of 18 | 1,320 | 143 | 196 | 8.7 | 179 | 8.6 |
| m03 | a counter's rate, with resets | 18 of 18 | 1,712 | 382 | 858 | 163.2 |  |  |
| m04 | a counter's rate, with resets | 18 of 18 | 2,338 | 818 | 1,648 | 202.7 |  |  |
| m05 | the top by a gauge at an instant | 18 of 18 | 1,255 | 128 | 181 | 8.1 | 164 | 8.0 |
| m06 | a histogram's counts | 18 of 18 | 1,633 | 544 | 728 | 97.5 | 647 | 96.7 |
| m07 | a quantile from a histogram | 18 of 18 | 2,355 | 1,062 | 1,390 | 194.2 |  |  |
| m08 | a quantile from an exponential histogram | 18 of 18 | 1,263 | 174 | 488 | 32.6 |  |  |
| m09 | how many series were alive | 18 of 18 | 1,977 | 570 | 1,362 | 194.2 |  |  |
| m10 | how many series were alive | 18 of 18 | 51,775 | 43,225 | 5,778 | 11,942.9 |  |  |
| m11 | an average over the whole span | 0 of 18 | answered each time, and not as the truth has it |  |  |  |  |  |
| m12 | a selection by a pattern | 18 of 18 | 1,405 | 199 | 394 | 34.1 | 342 | 33.9 |
| m13 | a ratio of two metrics | 18 of 18 | 1,717 | 287 | 405 | 17.7 | 351 | 17.4 |
| m14 | a ratio of two metrics | 18 of 18 | 1,362 | 202 | 561 | 52.9 | 513 | 52.3 |
| m15 | what was absent | 0 of 18, and the truth's to the second † | 813 † | 107 † |  |  |  |  |
| m16 | a sum of deltas | 18 of 18 | 1,350 | 143 | 537 | 13.8 | 470 | 13.5 |
| m17 | two metrics at an instant | 18 of 18 | 1,240 | 154 | 214 | 7.5 |  |  |

14 of 18 questions were answered as the truth has them every time they were
asked, which does not make the tables the corpus. m00, which counts every
point, and m11, an average over the whole span that answers with the number
of points it is of, were not: the rows above are in their answers. m01 and
m15 are the two marked †.

#### Batches of 100,000, tables on S3: `hard-metrics-1b-clickhouse-batch-100000.json`

Batches of at least 100,000 points are the largest that ClickHouse's
documentation names ("values up to 100,000 can be used if memory allows"); a
second arrangement, run because the first did not hold. Here ClickHouse held
inserts back 34,604 times, 2,922 seconds in all, refused none, and the tables
held each kind's points to the row. The first stop after it is the 2,331
seconds above.

This load was sent twice, and the table of loads has both. The first time, the
load with batches of 10,000 was writing to the same bucket under another
prefix all the while, and ClickHouse's log has 93,085 lines in which S3
answered one of its requests with 503 SlowDown while the requests were sent.
That load was acknowledged in 1,315.1 seconds, 764,187 points a second (233.7
MiB a second); every point was in the tables at 1,320.1 seconds and its merges
ended at 2,949.8.

It was then sent again, into new tables under a prefix of its own, to see what
the other load had cost it. Another test, not this one, had a ClickHouse and a
DuckDB on two other machines writing to the same bucket under other prefixes
throughout; how much, this run did not see. Of this test, the server of the
record with its tables on the machine's own disk made the start-up check of
the S3 disk it does not use 23 times in this load's first five minutes, 3
requests to write each time. The second load was acknowledged in 1,279.2
seconds, 785,647 points a second (240.3 MiB a second), +2.8% against the
first; every point was in the tables at 1,284.2 seconds and its merges ended
at 2,980.0. ClickHouse held inserts back 32,742 times, 3,319 seconds in all,
and refused none. Until its tables settled it made 3,080,648 requests to write
to S3, of which S3 answered 63,348 with SlowDown (2.06%), and its log has
39,421 SlowDown lines while the requests were sent.

About one request to write in 49 answered with SlowDown is not a small part,
so this test does not take the rate of this arrangement as settled, and gives
both loads: 764,187 and 785,647 points a second, the second with fewer than
half the first's SlowDown lines while it was sent. The record's `load` is the
second load and `load.the_first_load` the first.

The questions were asked of the tables the first load made, and their times
are of those tables. Both loads' tables held every point of each kind:
23,821,257,205 bytes in 211 parts after the first, 23,798,655,685 in 185 after
the second.

| | what is asked | the truth's | cold ms | warm ms | cold GETs | cold MiB | warm GETs | warm MiB |
|---|---|---|---|---|---|---|---|---|
| m00 | everything that was sent | 18 of 18 | 5,588 | 2.0 | 154 | 0.6 | 0 | 0.0 |
| m01 | the newest value of a gauge | 0 of 18, and the truth's to the second † | 1,437 † | 154 † |  |  |  |  |
| m02 | the newest value of a gauge | 18 of 18 | 823 | 124 | 77 | 5.8 | 64 | 5.8 |
| m03 | a counter's rate, with resets | 18 of 18 | 1,798 | 357 | 675 | 138.4 |  |  |
| m04 | a counter's rate, with resets | 18 of 18 | 1,938 | 847 | 1,654 | 204.8 |  |  |
| m05 | the top by a gauge at an instant | 18 of 18 | 764 | 112 | 77 | 5.4 | 64 | 5.4 |
| m06 | a histogram's counts | 18 of 18 | 2,356 | 578 | 1,033 | 111.8 | 783 | 110.8 |
| m07 | a quantile from a histogram | 18 of 18 | 2,388 | 1,139 | 1,846 | 222.5 |  |  |
| m08 | a quantile from an exponential histogram | 18 of 18 | 1,287 | 198 | 489 | 30.6 |  |  |
| m09 | how many series were alive | 18 of 18 | 2,208 | 494 | 1,350 | 210.7 |  |  |
| m10 | how many series were alive | 18 of 18 | 54,572 | 47,844 | 6,935 | 12,037.1 |  |  |
| m11 | an average over the whole span | 18 of 18 | 2,476 | 633 | 1,117 | 756.3 | 567 | 755.6 |
| m12 | a selection by a pattern | 18 of 18 | 1,655 | 196 | 420 | 30.8 | 386 | 30.7 |
| m13 | a ratio of two metrics | 18 of 18 | 1,906 | 263 | 394 | 17.1 | 340 | 16.9 |
| m14 | a ratio of two metrics | 18 of 18 | 1,551 | 216 | 591 | 54.9 | 519 | 54.7 |
| m15 | what was absent | 0 of 18, and the truth's to the second † | 1,143 † | 112 † |  |  |  |  |
| m16 | a sum of deltas | 18 of 18 | 1,349 | 145 | 436 | 8.2 | 392 | 8.1 |
| m17 | two metrics at an instant | 18 of 18 | 1,324 | 132 | 77 | 3.3 | 64 | 3.3 |

16 of 18 questions were answered as the truth has them every time they were
asked; the other two, m01 and m15, were the truth's to the second. m10, the
series ever seen in the whole span, which Siglake 1.0.0 refuses for memory,
was answered in 54,572 ms cold of the 60,000 a request has. Of the 54 stops of its timed run two did not end in the 120 seconds Docker gives and ended in Docker's kill, each after the six requests of m10, as did the stop after the eighteen were asked once; the server started and answered after each.

#### Batches of 100,000, tables on the machine's own disk: `hard-metrics-1b-clickhouse-local-disk.json`

ClickHouse puts a table on the machine's own disk when it is told nothing
else, and neither its documentation for OpenTelemetry nor the exporter's says
to put it anywhere else. This record is that: every setting of the record
before it, and the tables' storage policy `default`. It is not a table in
object storage, as Siglake's is and as the tables of the two records before
it are. The disk is the instance's own NVMe volume (xfs, 884.8G as the
machine lists it), and a table on it is gone with the machine.

The load was acknowledged in 953.3 seconds, 1,054,269 points a second
(322.4 MiB a second); every point was in the tables at 958.3 seconds and
the merges ended at 989.5. ClickHouse held no insert back and refused none.
A part is counted when it is in the file system; ClickHouse as it comes does
not wait for the disk itself (`fsync_after_insert` is 0). The tables are
23,801,087,260 bytes in 276 parts, 23.68 a point.

| | what is asked | the truth's | cold ms | warm ms | cold GETs | cold MiB | warm GETs | warm MiB |
|---|---|---|---|---|---|---|---|---|
| m00 | everything that was sent | 18 of 18 | 46.9 | 1.9 | 0 | 0.0 | 0 | 0.0 |
| m01 | the newest value of a gauge | 0 of 18, and the truth's to the second † | 11.5 † | 5.0 † |  |  |  |  |
| m02 | the newest value of a gauge | 18 of 18 | 92.0 | 6.1 | 0 | 0.0 | 0 | 0.0 |
| m03 | a counter's rate, with resets | 18 of 18 | 138 | 66.9 | 0 | 0.0 |  |  |
| m04 | a counter's rate, with resets | 18 of 18 | 193 | 123 | 0 | 0.0 |  |  |
| m05 | the top by a gauge at an instant | 18 of 18 | 79.1 | 6.3 | 0 | 0.0 | 0 | 0.0 |
| m06 | a histogram's counts | 18 of 18 | 266 | 168 | 0 | 0.0 | 0 | 0.0 |
| m07 | a quantile from a histogram | 18 of 18 | 456 | 335 | 0 | 0.0 |  |  |
| m08 | a quantile from an exponential histogram | 18 of 18 | 59.8 | 18.7 | 0 | 0.0 |  |  |
| m09 | how many series were alive | 18 of 18 | 382 | 282 | 0 | 0.0 |  |  |
| m10 | how many series were alive | 18 of 18 | 38,178 | 37,891 | 0 | 0.0 |  |  |
| m11 | an average over the whole span | 18 of 18 | 325 | 218 | 0 | 0.0 | 0 | 0.0 |
| m12 | a selection by a pattern | 18 of 18 | 43.2 | 20.5 | 0 | 0.0 | 0 | 0.0 |
| m13 | a ratio of two metrics | 18 of 18 | 114 | 21.7 | 0 | 0.0 | 0 | 0.0 |
| m14 | a ratio of two metrics | 18 of 18 | 110 | 49.5 | 0 | 0.0 | 0 | 0.0 |
| m15 | what was absent | 0 of 18, and the truth's to the second † | 16.9 † | 12.2 † |  |  |  |  |
| m16 | a sum of deltas | 18 of 18 | 64.2 | 11.3 | 0 | 0.0 | 0 | 0.0 |
| m17 | two metrics at an instant | 18 of 18 | 56.7 | 7.8 | 0 | 0.0 |  |  |

16 of 18 questions were answered as the truth has them every time they were
asked; the other two, m01 and m15, were the truth's to the second. GETs and
MiB are 0 because they count what ClickHouse fetched from S3; what a request
read from the disk was not counted. A warm request finds in the host's page
cache what the requests before it read. m10 took 38,178 ms cold.

### DuckDB 2.0.1 over its own Parquet

DuckDB 2.0.1, installed from PyPI by its hash into an environment of its own,
no Docker. It was run as the hard log test runs DuckDB: the points sorted
into one Parquet file on S3, and a worker that holds one connection to it
(`engines/duckdb/serve.py`). The records are `hard-metrics-1b-duckdb.json`
and, for the same file asked a second time with one setting changed,
`hard-metrics-1b-duckdb-data-cache.json`.

Where this is not the work Siglake's record is of:

- **It was not sent the requests.** DuckDB itself has no OTLP receiver. A
  community extension, `otlp`, adds one; it was not used or tried here. It was
  given the generator's Parquet of the same points, 338 files and
  21,532,543,239 bytes on the machine's disk, without the columns `series`,
  `arrival` and `sent_ns`, and wrote them sorted by metric and time as one
  Parquet file on S3 with one COPY. That took 570.7 seconds: 1,761,089
  points a second, 36.0 MiB a second of the Parquet it read. It is the time
  of a sort, not of an ingest: nothing was decoded, nothing arrived over a
  network, and every point lay on the machine before the first byte was
  written. No rate in MiB of OTLP is given for it.
- **Its table is narrower.** The Parquet has a column for each attribute that
  tells one series from another and none for the attributes that are the same
  for every point of a metric or follow from the others. A store that was
  sent the requests keeps those too. So the 20,064,025,752 bytes it stores,
  19.96 a point, and the bytes it reads for a question are of less than
  Siglake's or ClickHouse's are, and its question about every series (m10)
  groups by nineteen columns where theirs group by maps.
- **It also counted the truth.** The truth is DuckDB 1.5.5 over the same
  Parquet with its `series` column. Here DuckDB 2.0.1 reads its own sorted
  copy from S3 and is asked the truth's SQL, except that a question about
  series is asked by the nineteen attribute columns. That all its answers are
  the truth's shows that the copy holds the points and that the two versions
  compute alike; it is not a second count.
- **One file and no table.** Committed is when the COPY returned: the file is
  then whole on S3 and nothing of it could be read before. Nothing settles
  afterwards and nothing can be added to it. The file has 8,179 row groups
  of 122,880 rows, zstd. The sort, by metric and then time, is this test's
  choice; nothing DuckDB publishes says how metrics are to be laid out.
- **Memory.** The process that ran the COPY held 52,527,108,096 bytes at the
  most (48.92 GiB). The worker held 10,468,876,288 bytes at the most over
  the eighteen questions asked once, and 14,165,491,712 with its data cache on.
- **The settings are the hard log test's**: every processor, `memory_limit`
  48 GB, the cache of data read from remote files off, the caches of Parquet
  footers and of object metadata on. DuckDB 2.0.1 by itself has the first on
  and the other two off. With the data cache off a warm request reads from S3
  again all that a cold one read but the footer, and is little faster; the
  second record leaves that cache on and changes nothing else.
- **The footer is read before the clock.** When the worker starts it binds
  the file and reads its footer, 14 GETs and 26.2 MiB, before it says it is
  ready; that is in a record's `ready_seconds` and not in a cold request's
  time. A cold request's GETs and MiB below include it.
- The worker answers one question at a time. It and the asker were on the
  one machine.

GETs and MiB are DuckDB's own log of its HTTP requests, counted after each
answer had gone.

The hard log test's settings, `hard-metrics-1b-duckdb.json`:

| | what is asked | the truth's | cold ms | warm ms | cold GETs | cold MiB | warm GETs | warm MiB |
|---|---|---|---|---|---|---|---|---|
| m00 | everything that was sent | 18 of 18 | 3,716 | 3,619 | 8,211 | 26.8 | 8,197 | 0.6 |
| m01 | the newest value of a gauge | 18 of 18 | 274 | 262 | 27 | 27.6 | 13 | 1.4 |
| m02 | the newest value of a gauge | 18 of 18 | 323 | 325 | 31 | 28.9 | 17 | 2.7 |
| m03 | a counter's rate, with resets | 18 of 18 | 875 | 781 | 220 | 78.7 | 209 | 52.0 |
| m04 | a counter's rate, with resets | 18 of 18 | 643 | 603 | 320 | 141.5 | 308 | 115.4 |
| m05 | the top by a gauge at an instant | 18 of 18 | 307 | 304 | 32 | 28.1 | 16 | 2.3 |
| m06 | a histogram's counts | 18 of 18 | 5,097 | 5,102 | 2,748 | 1,476.1 | 2,731 | 1,449.8 |
| m07 | a quantile from a histogram | 18 of 18 | 4,946 | 5,126 | 2,747 | 1,476.0 | 2,731 | 1,449.8 |
| m08 | a quantile from an exponential histogram | 18 of 18 | 679 | 645 | 58 | 74.7 | 44 | 48.5 |
| m09 | how many series were alive | 18 of 18 | 345 | 339 | 121 | 64.6 | 108 | 38.0 |
| m10 | how many series were alive | 18 of 18 | 11,322 | 11,236 | 8,193 | 2,736.9 | 8,179 | 2,710.7 |
| m11 | an average over the whole span | 18 of 18 | 573 | 493 | 447 | 481.9 | 433 | 455.6 |
| m12 | a selection by a pattern | 18 of 18 | 351 | 329 | 84 | 39.7 | 70 | 13.5 |
| m13 | a ratio of two metrics | 18 of 18 | 640 | 639 | 72 | 37.1 | 58 | 10.9 |
| m14 | a ratio of two metrics | 18 of 18 | 960 | 961 | 499 | 90.2 | 485 | 64.0 |
| m15 | what was absent | 18 of 18 | 240 | 236 | 28 | 28.3 | 13 | 2.3 |
| m16 | a sum of deltas | 18 of 18 | 392 | 378 | 61 | 30.0 | 47 | 3.8 |
| m17 | two metrics at an instant | 18 of 18 | 1,073 | 1,058 | 149 | 32.2 | 137 | 5.8 |

18 of 18 questions were answered as the truth has them every time they were
asked.

DuckDB's cache of remote data on, `hard-metrics-1b-duckdb-data-cache.json`,
the same file asked again:

| | what is asked | the truth's | cold ms | warm ms | cold GETs | cold MiB | warm GETs | warm MiB |
|---|---|---|---|---|---|---|---|---|
| m00 | everything that was sent | 18 of 18 | 3,799 | 390 | 8,193 | 58.5 | 0 | 0.0 |
| m01 | the newest value of a gauge | 18 of 18 | 247 | 88.6 | 23 | 27.2 | 0 | 0.0 |
| m02 | the newest value of a gauge | 18 of 18 | 208 | 78.6 | 26 | 28.7 | 0 | 0.0 |
| m03 | a counter's rate, with resets | 18 of 18 | 303 | 107 | 153 | 78.1 | 0 | 0.0 |
| m04 | a counter's rate, with resets | 18 of 18 | 370 | 120 | 231 | 141.6 | 0 | 0.0 |
| m05 | the top by a gauge at an instant | 18 of 18 | 244 | 95.8 | 26 | 28.0 | 0 | 0.0 |
| m06 | a histogram's counts | 18 of 18 | 4,063 | 1,708 | 2,296 | 1,482.7 | 447 | 905.0 |
| m07 | a quantile from a histogram | 18 of 18 | 4,395 | 1,804 | 2,296 | 1,482.7 | 447 | 905.0 |
| m08 | a quantile from an exponential histogram | 18 of 18 | 551 | 327 | 46 | 74.5 | 3 | 43.2 |
| m09 | how many series were alive | 18 of 18 | 353 | 166 | 121 | 64.4 | 0 | 0.0 |
| m10 | how many series were alive | 18 of 18 | 11,202 | 10,618 | 8,193 | 2,768.5 | 0 | 0.0 |
| m11 | an average over the whole span | 18 of 18 | 426 | 127 | 447 | 482.2 | 0 | 0.0 |
| m12 | a selection by a pattern | 18 of 18 | 296 | 86.0 | 82 | 39.7 | 0 | 0.0 |
| m13 | a ratio of two metrics | 18 of 18 | 365 | 158 | 57 | 37.0 | 0 | 0.0 |
| m14 | a ratio of two metrics | 18 of 18 | 667 | 132 | 381 | 91.4 | 0 | 0.0 |
| m15 | what was absent | 18 of 18 | 187 | 80.7 | 26 | 28.1 | 0 | 0.0 |
| m16 | a sum of deltas | 18 of 18 | 248 | 88.2 | 48 | 29.9 | 0 | 0.0 |
| m17 | two metrics at an instant | 18 of 18 | 297 | 195 | 33 | 27.4 | 0 | 0.0 |

18 of 18 questions were answered as the truth has them every time they were
asked.

### Grafana Mimir 3.2.7 at its own OTLP endpoint

Grafana Mimir takes OTLP itself, so the corpus's requests were sent straight
to it (`POST /otlp/v1/metrics`) and nothing stands between. It is the
open-source project's release `mimir-3.2.7` of 30 November 2026, the newest
not marked a pre-release on the day, under the AGPL-3.0, run unmodified from
the image the project publishes on Docker Hub: `grafana/mimir:3.2.7`, run by
its digest
(`sha256:f040b3af6573f8f84403888ff121b45f0d981369622a5f93740d157367346fa6`).
One process holds every part of Mimir, in Docker on the host's
network on one `m9gd.4xlarge` of its own, with its blocks in S3 in the same
region, set up as Mimir's "Get started" page has one process and its page on
object storage has S3. `engines/mimir/` is the recipe, and
`engines/mimir/NOTES.md` names every setting that is not Mimir's default with
its reason. The sender is this test's own (`engines/mimir/send.py`): the same
file of requests, in its order, over 16 connections, each answer waited for.
The record is `hard-metrics-1b-mimir.json`.

Where this is not the work Siglake's record is of:

- **It is asked in PromQL.** One request a question through Mimir's Prometheus
  API (`engines/mimir/mimir_promql.py`). Mimir computes the answer; the asker
  lays its reply out as the truth's rows and does no more. Each question's
  PromQL is in the record's `queries[].promql`, and `said` beside it is one of
  three: *exactly* (10 questions), *with a difference* that `said_how` names
  (7), or *cannot be said* (1). A question that cannot be said was not asked
  and is not right. One said with a difference is right where its answer is
  the truth's and wrong where it is not, as any other.
- **What Mimir keeps is not what was sent.** A float sample for a point of a
  gauge or a sum, at the point's time to the millisecond, which is all the
  corpus's times have; seventeen series for the histogram of 15 buckets (the
  count up to each bound, a sum and a count); one series of native histograms
  for the exponential histogram; a point's attributes and the resource's 25 as
  labels, a dot in a name an underscore. As it was run here it kept no start
  time of a cumulative point, and its series do not say a metric's kind. Its
  experimental setting for start times
  (`-distributor.otel-created-timestamp-zero-ingestion-enabled`) was tried on
  a small corpus and not used. It received 7,395,551,374 samples for the
  1,004,992,911 points, 7.36 a point, in 11,595,081 series.
- **Three settings are ones Mimir's documentation marks experimental.** Each
  is here because the corpus cannot be held, or a question cannot be said,
  without it, and the record's `setup.experimental_settings` says what happens
  without each. The native ingestion of delta sums: without it Mimir answers
  400 to every request that carries a delta point and keeps none of the delta
  sum's points (seen on the test's smallest corpus: 360 of 2,515 requests, and
  6,266 points not kept), so m16 has nothing to ask of. The promotion of the
  corpus's 25 resource attributes to labels: without it the points of
  different pods, containers and nodes fall into the same series, and on the
  test's smallest corpus Mimir then dropped 235,415 samples inside answers of
  200. PromQL's `anchored` range selector, for asking only: without it
  PromQL's `increase` extrapolates, and on this load no row of m04 or of m14
  was then the truth's.
- **Limits raised because the corpus needs them, none for a question.** No
  limit on a tenant's series in memory (150,000 as it comes) nor on its ingest
  rate (10,000 samples a second as it comes); samples up to an hour out of
  order taken (none as it comes: 236,710,330 samples were taken out of order);
  gRPC messages of up to 256 MiB between Mimir's own parts (100 MiB as it
  comes).
- **Acknowledged, in store, committed.** Mimir's 200 says a request's samples
  are in its ingester's memory and in its log on the machine's disk, and
  nowhere else. In store is every sample in a block in S3: Mimir's own flush
  was asked when the last request was answered, and the ingester had no block
  left to upload 7,037.0 s from the first request (142,815 points and 43.7 MiB
  of OTLP a second). A block in S3 is not answered from before the compactor
  has written it into the bucket's index and the store-gateway has read that,
  each every 15 minutes as they come; points that arrive as they happen are
  answered from the ingester meanwhile, and this corpus's, dated weeks before
  they arrive, from the blocks alone. Committed, the figure the tables above
  and the page give, is every point counted, asked as a question is asked:
  8,674.3 s from the first request. 1,637.3 s of that are the wait and the
  count itself: a query of the corpus's last minute first had an answer after
  8,278.5 s, and the count begun then took 395.7 s.
- **Requests sent again.** Mimir answered 1,786 of the 2,297,264 requests with
  503, most of them "context deadline exceeded": its distributor gives its
  ingester 2 s to take a request, as it comes. Each was sent again after a
  wait and then answered 200. Those waits, 12,211 connection-seconds of the
  112,322 the 16 connections had, are inside the acknowledged time. No request
  was refused and Mimir counted no sample discarded.
- **Memory.** Mimir's one process held 58.17 GiB at the most while it was
  loaded, on a machine of 61.6 GiB that the sender shared, and used 106,333
  processor seconds while the requests were sent, of the 112,322 that 16
  processors have in that time.
- **What is in S3, and when.** With every sample in a block the prefix held
  1,728 objects and 87,932,364,320 bytes (81.89 GiB): the 264 blocks the
  ingester had cut, each of two hours of the corpus's time, and what the
  compactor had made of them so far. The compactor merges them into blocks of
  12 and of 24 hours, a run an hour. Once it had nothing left to do, 7 blocks
  of 24 hours were live: 18,370,980,014 bytes (17.11 GiB), 18.28 bytes a
  point, 14,014,412,792 of chunks and 4,356,549,741 of indexes. That is the
  stored figure beside the others'. The 370 blocks it replaced stay in S3 for
  12 hours before Mimir deletes them, as it comes, and with them the prefix
  held 2,019 objects and 105,332,903,673 bytes (98.10 GiB).
- **The time until rest was not measured, and at rest for a question comes
  later.** ‡ The process was stopped and started from 10,899 s on, while the
  compactor's fifth run was at work: once after a count, and then for each
  question of a set of rounds that was begun too early, by a fault of this
  run's own scripts, and is not this record's. Every start begins a compactor
  run at once. The last compaction was seen 11,594.7 s from the first request
  and a run first ended with nothing to do at 11,719.8 s; what a Mimir left
  alone would take, this record does not say. For 50 minutes after it has
  replaced a block, Mimir's querier still asks for the replaced block beside
  its replacement, as it comes ("This ensures queriers still query blocks that
  are meant to be deleted but do not have a replacement yet"). A second set of
  rounds was begun 40 minutes after the last compaction, and in its first
  round nine questions read replaced blocks beside the seven: m00's first
  request had no answer within 60 s there, and took 32.8 and 32.5 s in the two
  rounds after. The record's rounds are a third set, begun 118 minutes after
  the last compaction with nothing else changed, in which every process read
  the 7 blocks alone. Every answer that came was the same in all three sets. A
  Mimir asked within 50 minutes of its compactor's last merge reads more than
  its table, and this record's times are not of that state.
- **Stopping and starting.** By the test's rule the process is stopped, the
  host's page cache dropped and the process started before each question. It
  said it was ready a median of 18.2 s after its start (17.1 to 47.3). Its
  first stop after the load took 1.1 s. Mimir keeps each block's index header
  in a file on the machine's disk (26 MB for the 7 blocks), which a stop
  leaves there, and at a start it opens again the headers that were in use
  before the stop (its changelog: "retain lazy-loaded index headers between
  restarts by eagerly loading them during startup", always on in this
  release). So a cold request does not fetch the index headers from S3; the
  rest of a block's index and its chunks it does. Between warm requests it
  keeps what it has read of an index in its own memory; no cache of chunks or
  of results is configured, as it comes.
- **What a question read from S3 is known only a process at a time.** Mimir's
  API gives no count of GETs or bytes for a request, so the record has none.
  Mimir's own counters say what a process did, and in the rounds a process
  answers one question's six requests, a cold one and five warm; the record's
  `queries[].six_requests_of_a_round` has them, the median of the three
  rounds. For the six requests of m00 the store-gateway fetched 188.9 GiB from
  S3 in 37,416 range reads, and for m10's 189.0 GiB in 37,869: eleven times
  the table of 17.11 GiB between the six. For m11's it fetched 23.7 GiB, for
  m09's 22.3 GiB, for m06's 6.5 GiB, and for every other question's under half
  a GiB. Mimir as it comes keeps no chunk between requests, so a warm request
  of m00 or m10 fetches again what the cold one did, and their warm medians
  are two thirds of their cold ones.
- **S3's slowing.** Mimir counts its operations on the bucket that failed and
  its log names a failure. None failed while it was loaded or in the record's
  rounds, and its log has no line that names SlowDown. 59 range reads failed
  within five seconds during a count made before the table was at rest: S3
  reset a connection, Mimir asked that query again by itself, and the count
  was equal. Neither the counter nor the log would show a request that S3
  answered with SlowDown and that was sent again inside an operation, so the
  record cannot say that S3 slowed nothing. Other runs may have been writing
  to the same bucket under other prefixes meanwhile.

Before any question, what Mimir holds was counted against the corpus's
manifest in PromQL (`engines/mimir/count.py`): 1,004,992,911 samples of the
series that stand for a point one for one, each of the twenty metrics equal to
the corpus's count, and a sample for every point of the histogram in each of
its 15 bucket series and its sum. Such a count cannot show that a value or a
time is as it was sent, which the questions speak to, nor the buckets inside a
native histogram's sample.

14 of the 18 answers were the truth's every time. Medians in milliseconds of
the 3 cold and of the 15 warm requests:

| | what is asked | said in PromQL | the truth's | cold ms | warm ms |
|---|---|---|---|---|---|
| m00 | everything that was sent | with a difference | 18 of 18 | 30,710 | 20,834 |
| m01 | the newest value of a gauge | exactly | 18 of 18 | 231 | 49.3 |
| m02 | the newest value of a gauge | exactly | 18 of 18 | 300 | 95.5 |
| m03 | a counter's rate, with resets | with a difference | 0 of 18 | answered each time, and not as the truth has it |  |
| m04 | a counter's rate, with resets | with a difference | 18 of 18 | 474 | 249 |
| m05 | the top by a gauge at an instant | exactly | 18 of 18 | 259 | 83.1 |
| m06 | a histogram's counts | with a difference | 0 of 18 | answered each time, and not as the truth has it |  |
| m07 | a quantile from a histogram | with a difference | 0 of 18 | answered each time, and not as the truth has it |  |
| m08 | a quantile from an exponential histogram | cannot be said | not asked | cannot be said |  |
| m09 | how many series were alive | exactly | 18 of 18 | 6,434 | 4,530 |
| m10 | how many series were alive | with a difference | 18 of 18 | 32,274 | 21,408 |
| m11 | an average over the whole span | exactly | 18 of 18 | 6,466 | 5,786 |
| m12 | a selection by a pattern | exactly | 18 of 18 | 259 | 81.0 |
| m13 | a ratio of two metrics | exactly | 18 of 18 | 415 | 178 |
| m14 | a ratio of two metrics | with a difference | 18 of 18 | 627 | 230 |
| m15 | what was absent | exactly | 18 of 18 | 474 | 290 |
| m16 | a sum of deltas | exactly | 18 of 18 | 436 | 246 |
| m17 | two metrics at an instant | exactly | 18 of 18 | 296 | 56.4 |

**The three that are not the truth's** are questions about counters. Every
cumulative point of the corpus carries its start time, and the truth counts a
counter whole from where its start time is newer. Mimir was sent the start
times and, as it was run here, keeps a sample without one, so PromQL over
what it keeps sees a new beginning only where a value falls. An answer differs wherever a counter began
again and had passed its old value by its next point; that comes of
what is kept and is no fault of the load, whose samples are the corpus's to the
point. m04 and m14, asked the same way, are the truth's on this corpus. How
far the three are off:

- **m03.** On this corpus one of the 72 windows is not the truth's: in the
  five minutes from 1793903400 the truth has 6 new beginnings and 512.2728 CPU
  seconds, and the answer 4 and 510.7020. The other 71 windows are the
  truth's; over the six hours the answer has 106 of the truth's 108 new
  beginnings and 1.57 of its 39,113.64 CPU seconds fewer.

- **m06.** On this corpus 19 of the 555 rows are not the truth's, none by more
  than 3 requests: over all rows the answer has 4,780,167 requests where the
  truth has 4,780,193, 26 fewer.

- **m07.** On this corpus 15 of the 37 routes are not the truth's: their
  counts of requests are 26 fewer in all (4,780,167 where the truth has
  4,780,193), none by more than 6. The bucket is the truth's for every route,
  and no 95th percentile is further from the truth's than 0.000013 s.

**m08 cannot be said in PromQL.** PromQL has no function that gives the bucket
of a native histogram a rank falls in, that bucket's bound or the histogram's
scale. What it has places a value inside the bucket (Prometheus'
documentation: "the `histogram_quantile()` function interpolates the quantile
value within the bucket the quantile value falls into"), so the scale, the
bucket's number and its bound would have to be worked out outside Mimir from
the buckets it returns, and the test takes no answer that the engine did not
compute. The nearest thing that can be said: `histogram_quantile(0.99,
sum(increase(http_client_request_duration{...}[1h] anchored)))` over the same
series and hour, which places a value inside the bucket: 0.06227 s on this
load, where the truth's bucket runs from 0.0612 to 0.0625 s; and
`histogram_count` of the same, 177,755, which is the truth's count. It lacks
the bucket's number, its upper bound and the histogram's scale.

### `10b` was put to none of them

ClickHouse on S3 with batches of 100,000 took, for the billion, 2,950 seconds
until its merges ended and 3,009,782 objects put to the store, with 2,450,323
fetched back while it merged, and then 2,331 seconds over its first stop. Ten
times that is hours of merges and some thirty million requests to write to
the store; with batches of 10,000 the billion itself did not hold, and the
rate of the larger batch is not settled at the billion. DuckDB's load is one sort
of every point, which held 48.92 GiB of the machine's 61 GiB at the
billion; at ten times the rows that sort does not fit in memory and has to
spill to the machine's disk beside the Parquet it reads, and whether it then
fits was not tried. Mimir's one process held 58.17 GiB of the machine's
61.6 GiB while it was loaded with the billion, with up to 1,069,838
series in its ingester's memory at once; the ten billion has 14,163,659 series
of its own where the billion has 1,636,986, and 405,610 alive in an hour
where the billion has 83,397. None of the three was run, and nothing here
says what any would do at that size.
