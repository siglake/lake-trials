# What this tree's runs wrote

Every figure below is read from a file in this directory. What was not run is
said to be not run.

All runs: one `m8gd.4xlarge` an engine, unless the record has a mark that
says otherwise (below), in us-west-2 (Amazon Linux 2023,
arm64), the table on S3 in the same region, 17 December 2026; Quickwit's on
18 December, and Loki's, which has [a section of its
own](#grafana-loki-on-the-hard-corpus-one-billion-rows), on 18 and 19 December.
The runs of ten billion rows have their dates in [their
section](#the-hard-corpus-ten-billion-rows).

An engine has one record of a test at a size: `<test>-<size>-<engine>.json`,
with its companions (`.environment.txt`, `.samples.jsonl.gz` and others)
beside it under the same name.

A hard-corpus record made with something other than the test's published rule
or the engine's earlier settings is still that one record, and says so in one
more top-level key, its mark: `settings_changed` (settings that differ from
the engine's first configuration), `own_configuration` (a configuration of
this tree's where a published one exists), `adapter_wait_not_kept` (a load that
outlasted its adapter's wait, its last steps run by a script of ours, line by
line as the adapter has them),
`load_machine_changed` (a table made on another machine than the one its
questions were asked on) or `load_disk_added` (a table made on the test's
machine with a disk added to it). A record whose engine took every row and does not
count every row has the mark `count_not_equal`. The fields of each are in
[`docs/page.md`](../../docs/page.md#import-the-three-tests).

Siglake has no record here: its figures on both pages come from Limnion's own
run records, which are not in this repository
([`docs/page.md`](../../docs/page.md#import-the-three-tests)).
The requests they are computed from are here, one line a request, under the
names a record's companions have ([below](#siglakes-request-lines)). So are seven
files of eight loads of Siglake's that are no records of either page: four of
[how its loads were sent](#how-siglakes-loads-were-sent) and three of [a load at
a held rate](#the-ten-billion-rows-at-a-held-rate).

`attempt-<size>-<engine>-<what>.json`, with its companions, is the record of
an earlier attempt whose load did not complete. The mark of the record that
replaced it names it; neither page lists it as an engine's record.

## The smoke: ten million rows, answers only

The corpus is `corpus.sh <dir> 10000000 1000000`: the generator's 90 days over
ten million rows, in ten files (472,158,011 bytes). `oracle-10m.json` is its
sixteen answers, counted by DuckDB 1.5.5 from the Parquet files. Each engine
was loaded by its adapter with the settings of its published Hippodrome run
and asked each operation once (`trial.sh <engine> <label> <dir> answers`).
Nothing was timed.

| | Operation | Oracle | ClickHouse 26.10.2.103 | DuckDB 2.0.0 | OpenSearch 3.8.0 | Quickwit 0.9.3 |
| --- | --- | ---: | --- | --- | --- | --- |
| H01 | `all_rows` | 10,000,000 | equal | equal | equal | equal |
| H02 | `scattered_word` | 1,221 | equal | equal | equal | equal |
| H03 | `clustered_word` | 1,224 | equal | equal | equal | equal |
| H04 | `exact_phrase` | 19,194 | equal | equal | equal | equal |
| H05 | `hot_tenant_scattered` | 601 | equal | equal | equal | equal |
| H06 | `archived_hour` | 6,717 | equal | equal | equal | equal |
| H07 | `recent_hour` | 6,733 | equal | equal | equal | equal |
| H08 | `archived_tenant_day` | 56,102 | equal | equal | equal | equal |
| H09 | `recent_tenant_day` | 53,590 | equal | equal | equal | equal |
| H10 | `historical_backfill` | 62,766 | equal | equal | equal | equal |
| H11 | `last_day_phrase` | 208 | equal | equal | equal | equal |
| H12 | `long_document_tail` | 4,883 | equal | equal | equal | equal |
| H13 | `absent_word` | 0 | equal | equal | equal | equal |
| H14 | `distinct_tenants` | 4,096 | equal | equal | equal | equal |
| H15 | `top_services` | 20 rows | equal | equal | equal | equal |
| H16 | `latest_25` | 25 rows | equal | equal | not asked | equal |

No translation had to be changed: each engine's first answers were the
oracle's. Files: `smoke-10m-clickhouse.json`, `smoke-10m-duckdb.json`,
`smoke-10m-opensearch.json`.

The Quickwit column is the official release image `quickwit/quickwit:0.9.3`
(open source, Apache-2.0) over the same ten files, loaded through its ingest
API and asked each operation six times (one cold, five warm) by the scripts
[the tree's README](../README.md#quickwit) describes. Its file,
`smoke-10m-quickwit.json`, holds the statuses only.

OpenSearch was not asked `latest_25`. On the smoke index the newest row's
`Timestamp` is held as 1766361595790 (milliseconds) where the oracle's answer
is 1766361595790936 (microseconds), and a request sorted by `Timestamp` then
`SpanId` is refused ("Can't load fielddata on [SpanId] because fielddata is
unsupported on fields of type [keyword]"). Both follow from the published
setup: the loader sends epoch milliseconds and `SpanId` is a stored field
without doc values.

## The hard corpus, one billion rows

The corpus is `corpus.sh <dir> 1000000000 10000000`: 100 files,
45,487,836,263 bytes. `oracle-1b.json` is its sixteen answers, and
[`hard/CORPUS.md`](../hard/CORPUS.md) says how that file checks the corpus's
bytes.

ClickHouse, DuckDB and OpenSearch: `trial.sh <engine> <label> <dir> timed` on
a node of its own. The adapter's `./install`, `./start` and `./load` with the
settings of its published Hippodrome run, then every operation asked once and
compared, then the timed run. Quickwit: the official release image of
open-source Quickwit 0.9.3 (Apache-2.0), loaded and timed by an earlier form
of the scripts in this tree; [the tree's README](../README.md#quickwit) says
what they do and at what size the present form has been run, and the record's
notes and `.environment.txt` say what it ran with.

The timed run is the hard corpus's rule for all: for each operation the
engine is stopped, the page cache dropped and the engine started, then one
cold request and five warm; three rounds. The figures are the medians of the
3 cold and of the 15 warm requests, timed by the asker on the same node.

A latency is meant to run from the sending of a request until its reply's
body has been read whole: decoding the reply, reading the engine's counters
and comparing the answer are outside it. The first runs' clocks were wider
than that. Each record's notes say what its clock held; in short:

- ClickHouse: asked once. Its clock ran until the reply had been decoded,
  which for these answers of at most 25 rows is 1.1 ms at the median over
  what ClickHouse itself gives as the query's duration.
- DuckDB: asked again, of a second table loaded the same way; the load
  above is that second load (the first took 1,676.2 s). The first clock had
  also held the adapter's reading of DuckDB's HTTP log after each answer:
  2.5 ms for `all_rows` and 78.6 to 530.9 ms for the other operations, 1.8
  to 5.2% of the whole call, the median of an operation's 18 requests.
- OpenSearch: asked again, of a second table loaded the same way; the load
  above is that second load (the first took 10,421.8 s). The first clock had
  also held two reads of the node's statistics, one before the search and
  one after it: 14.1 ms at the median of the warm requests and 67.7 ms at
  the median of the cold ones.
- Quickwit: its index was opened again from S3 on another node of the same
  type and asked again. The first clock had held the asker's decoding and
  shaping of the reply: 0.05 to 0.09 ms for the thirteen counts, 0.7 ms for
  `latest_25`, 1.7 ms (0.16%) for `distinct_tenants` and 15.8 ms (1.24%) for
  `top_services`, the median of an operation's 18 requests. The load is the
  first run's.

### Load

| | ClickHouse 26.10.2.103 | DuckDB 2.0.0 over Parquet | OpenSearch 3.8.0 | Quickwit 0.9.3 |
| --- | ---: | ---: | ---: | ---: |
| Every row searchable from S3 (s) | 460.4 | 1,726.3 | 10,448.5 | 2,172.7 |
| Rows a second until then | 2,172,054 | 579,259 | 95,708 | 460,251 |
| MiB a second of input Parquet until then | 94.2 | 25.1 | 4.2 | 20.0 |
| Settled, the quiet wait included (s) | 1,107.5 | 1,726.3 | 10,448.5 | 2,446.6 |
| The quiet wait (s) | 180 | 0 | 0 | 180 |
| Live table | 99 parts | 1 file | 16 segments | 57 splits |
| Live bytes, the engine's count | 106,014,749,010 | 51,606,226,523 | 129,314,566,772 | 95,664,969,438 |
| Bytes under the prefix after the load | 198,614,825,429 | 51,606,226,523 | 129,314,428,213 | not listed |
| Bytes under the prefix after the timed run | 106,711,460,005 | 51,606,226,523 | 129,314,428,213 | 259,660,656,804 |

What the rows mean for each engine:

- ClickHouse. The adapter inserts the 100 files, waits for merges to end and
  then for 180 quiet seconds. "Searchable" is the end of the inserts. The
  prefix held 51,371 objects after the load and 9,217 after the timed run.
- DuckDB. The adapter's load is one sorted copy of the 100 files into one
  Parquet file on S3 (`ServiceName, Timestamp`, row groups of 122,880). The
  rows can be asked for when the file is complete, so the two times are one.
  The sort's temporary files were read by hand while the first of its two
  loads ran: about 688 GiB (739 GB) of the node's disk at the last reading.
- OpenSearch. The adapter's loader sends the rows through the bulk API, the
  16 shards are merged to one segment each, a snapshot is written to S3 and
  mounted as a searchable snapshot. The rows can be asked for from S3 only
  then, so the two times are one. The rows were all sent after
  4,382.2 s, the merge ended at 10,191.1 s and the mounted snapshot answered
  at 10,448.5 s.
- Quickwit. The files are sent in arrival order through the ingest API.
  "Searchable" is when a count of the index gives every row; "settled" is
  when merges have been quiet for 180 seconds. Its prefix was listed only
  after the timed run.

Input bytes are the corpus's Parquet files as stored. ClickHouse and DuckDB
read them from the node's disk; the loaders of OpenSearch and Quickwit read
them from the node's disk and send the rows. Rows a second and MiB a second
are both to the "searchable" time. The loads are each engine's own and are
not the same work.

### The sixteen operations

Every answer of every request was compared with the oracle. Equal:
288 of 288 for ClickHouse, 288 of 288 for DuckDB, 270 of 270 for OpenSearch, 288 of 288 for Quickwit.

|  | Operation | ClickHouse cold ms | ClickHouse warm ms | ClickHouse cold GETs | DuckDB cold ms | DuckDB warm ms | DuckDB cold GETs | OpenSearch cold ms | OpenSearch warm ms | OpenSearch cold GETs | Quickwit cold ms | Quickwit warm ms | Quickwit cold GETs |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| H01 | `all_rows` | 18.4 | 2.4 | 0 | 410.6 | 61.6 | 12 | 67.3 | 7.3 | 0 | 54.4 | 1.1 | 1 |
| H02 | `scattered_word` | 268.1 | 103.4 | 198 | 10,592.6 | 10,235.9 | 8,151 | 1,220.3 | 10.5 | 16 | 313.5 | 86.6 | 172 |
| H03 | `clustered_word` | 221.5 | 100.8 | 198 | 10,589.4 | 10,232.9 | 8,151 | 1,249.5 | 10.5 | 16 | 451.4 | 87.5 | 172 |
| H04 | `exact_phrase` | 1,222.4 | 595.1 | 693 | 11,238.9 | 10,547.8 | 8,151 | 2,436.5 | 191.8 | 32 | 489.7 | 99.7 | 344 |
| H05 | `hot_tenant_scattered` | 2,354.0 | 1,949.7 | 1,983 | 20,867.1 | 21,073.3 | 22,216 | 8,522.9 | 16.9 | 208 | 1,231.6 | 982.3 | 286 |
| H06 | `archived_hour` | 2,812.2 | 2,693.1 | 1,769 | 2,688.2 | 2,076.0 | 3,801 | 752.4 | 13.2 | 16 | 2,235.8 | 1,887.1 | 91 |
| H07 | `recent_hour` | 2,531.8 | 2,281.8 | 1,711 | 2,567.5 | 2,057.5 | 3,780 | 577.2 | 12.2 | 16 | 1,146.9 | 1,046.8 | 4 |
| H08 | `archived_tenant_day` | 4,741.4 | 4,287.7 | 5,052 | 14,862.4 | 15,166.1 | 16,949 | 5,517.4 | 105.0 | 144 | 2,514.6 | 2,335.3 | 125 |
| H09 | `recent_tenant_day` | 4,711.6 | 4,284.1 | 4,968 | 15,257.2 | 15,529.6 | 17,334 | 4,852.4 | 99.9 | 128 | 1,170.9 | 1,093.1 | 5 |
| H10 | `historical_backfill` | 3,938.1 | 3,192.4 | 2,475 | 12,881.3 | 11,556.1 | 11,984 | 22,102.8 | 119.3 | 656 | 2,126.3 | 1,839.4 | 230 |
| H11 | `last_day_phrase` | 3,253.7 | 2,727.1 | 2,415 | 7,449.8 | 7,830.6 | 7,603 | 3,441.1 | 144.9 | 64 | 1,123.1 | 1,037.8 | 9 |
| H12 | `long_document_tail` | 330.8 | 118.4 | 198 | 10,933.7 | 10,553.6 | 8,151 | 988.9 | 10.7 | 16 | 265.6 | 71.1 | 172 |
| H13 | `absent_word` | 247.7 | 105.1 | 198 | 10,699.9 | 10,318.8 | 8,151 | 765.7 | 10.4 | 12 | 219.5 | 34.4 | 75 |
| H14 | `distinct_tenants` | 3,430.7 | 3,186.5 | 1,686 | 4,291.1 | 3,595.2 | 8,151 | 8,751.7 | 2,780.6 | 176 | 1,254.3 | 1,016.1 | 172 |
| H15 | `top_services` | 451.4 | 401.3 | 404 | 4,039.6 | 3,581.8 | 8,158 | 2,412.5 | 105.8 | 32 | 1,429.5 | 1,219.1 | 172 |
| H16 | `latest_25` | 2,841.0 | 2,472.6 | 2,323 | 3,145.4 | 2,824.0 | 3,242 | not asked |  |  | 3,078.3 | 2,921.3 | 95 |

Cold GETs are the engine's own count for the cold request, median of three:
ClickHouse's `S3GetObject` for the query in `system.query_log`, DuckDB's HTTP
statistics for the query, OpenSearch's repository statistics, Quickwit's
storage metrics. The records also hold the bytes read, the warm requests' GETs, the
95th percentiles, the CPU seconds of a warm request and the seconds from
start to ready; the `.samples.jsonl.gz` files hold every request.

OpenSearch's warm requests made no GET: what a cold request fetches stays in
its file cache on the node's disk, so its warm figures are reads of local disk
and only its cold figures are reads from S3 (its adapter's README says the
same of Hippodrome's hot tries). A restart does not empty that cache: by the
adapter's README "it survives restarts (restored from disk at startup)". The
adapter's `./start` deletes it while the node is down, which is what makes the
next request a cold one. It was not asked
`latest_25`, for the reason given with the smoke.

Seconds from start to ready, median of the cold requests' restarts:
ClickHouse 2.8, DuckDB 0.6, OpenSearch 36.5, Quickwit 1.6.
They are outside every figure above.

Files: `hard-1b-clickhouse.json`, `hard-1b-duckdb.json`, `hard-1b-opensearch.json`, `hard-1b-quickwit.json`, each with its
`.environment.txt` (the settings it ran with) and `.samples.jsonl.gz`.
`tables.py` prints the two tables above from them.

Where an engine was asked the sixteen twice, the figures above are the second
asking's and the first one's medians are in its record beside them.

## The shaped questions, one billion rows

`hard/shaped.py`: forty-one questions in the shapes of Hippodrome's published
queries, with literals from the hard corpus's own words, asked of each
engine's billion-row table. The rule is the sixteen's: the engine stopped, the
page cache dropped, the engine started and ready, one cold request and five
warm; three rounds; medians of the 3 cold and of the 15 warm requests. Every
answer was compared with DuckDB's over the same billion rows
(`hard/shaped/truth-1b*.json.gz`).

The times below are of the request alone: from its sending until the reply's
body had been read whole, before the reply is decoded or compared
(`cold_request_ms`, `warm_request_ms` in the records). The records also hold
the time until the answer had been decoded, put in the truth's shape and
compared (`cold_ms`, `warm_ms`), which for an answer of thousands of rows is
largely the asker's own work.

| | ClickHouse 26.10.2.103 | DuckDB 2.0.0 | OpenSearch 3.8.0 | Quickwit 0.9.3 |
| --- | ---: | ---: | ---: | ---: |
| Questions asked | 41 | 41 | 34 | 41 |
| Within the rule's 60 s and every answer the truth's | 41 | 39 | 34 | 41 |
| Over the 60 s | 0 | 2 | 0 | 0 |
| Not asked | 0 | 0 | 7 | 0 |
| Requests within the 60 s and equal to the truth, of those sent | 738 of 738 | 702 of 708 | 612 of 612 | 738 of 738 |
| Cold, geometric mean (ms) | 1,468.0 | 7,183.0 | 5,251.2 | 842.9 |
| Warm, geometric mean (ms) | 966.0 | 5,803.7 | 152.6 | 453.9 |
| Cold, the 32 every engine answered | 1,320.7 | 7,462.2 | 5,098.6 | 646.5 |
| Warm, the 32 every engine answered | 858.3 | 6,008.7 | 135.7 | 301.4 |

A mean covers the questions that engine was asked and answered as the truth
every time within the 60 s, so two engines' means can cover different
questions; the last two rows cover only the questions every engine here
answered so.

| Family | Questions | ClickHouse 26.10.2.103 asked, equal | cold | warm | DuckDB 2.0.0 asked, equal | cold | warm | OpenSearch 3.8.0 asked, equal | cold | warm | Quickwit 0.9.3 asked, equal | cold | warm |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| count | 23 | 23, 23 | 1,249.0 | 783.3 | 23, 23 | 10,471.7 | 9,644.7 | 23, 23 | 3,850.1 | 113.9 | 23, 23 | 578.7 | 232.0 |
| grouping | 8 | 8, 8 | 1,846.6 | 1,317.3 | 8, 6 | 6,796.7 | 5,437.9 | 8, 8 | 11,048.3 | 365.4 | 8, 8 | 1,113.9 | 892.1 |
| rows returned | 10 | 10, 10 | 1,771.7 | 1,220.7 | 10, 10 | 3,120.1 | 1,876.4 | 3, 3 | 7,801.3 | 139.9 | 10, 10 | 1,601.7 | 1,237.8 |

|  | Question | ClickHouse cold | warm | DuckDB cold | warm | OpenSearch cold | warm | Quickwit cold | warm |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| G01 | a common word | 232.2 | 104.3 | 12,987.1 | 12,687.6 | 1,117.2 | 9.3 | 317.0 | 117.8 |
| G02 | a middling word | 292.7 | 143.7 | 11,602.9 | 11,706.2 | 1,117.8 | 9.4 | 296.2 | 87.5 |
| G03 | a rare word | 419.4 | 145.7 | 7,749.7 | 8,226.0 | 667.5 | 9.3 | 539.9 | 75.4 |
| G04 | a word no row holds | 253.3 | 107.6 | 10,638.3 | 10,383.7 | 320.9 | 9.1 | 217.4 | 28.5 |
| G05 | two common words together | 1,087.7 | 615.0 | 13,186.6 | 11,576.7 | 3,625.0 | 473.9 | 451.3 | 317.9 |
| G06 | a common and a middling word together | 650.8 | 496.4 | 11,757.1 | 11,650.1 | 4,164.4 | 344.7 | 349.1 | 294.3 |
| G07 | two middling words together | 1,051.2 | 516.8 | 8,568.5 | 8,181.4 | 5,237.4 | 80.2 | 465.9 | 90.7 |
| G08 | a middling and a rare word together | 650.6 | 507.4 | 8,383.0 | 8,288.3 | 3,200.7 | 15.4 | 437.4 | 95.9 |
| G09 | either of two common words | 651.6 | 489.8 | 19,171.1 | 18,766.2 | 3,492.6 | 392.7 | 404.7 | 258.4 |
| G10 | any of three middling words | 1,267.8 | 779.5 | 18,852.3 | 18,535.5 | 6,151.7 | 55.1 | 519.1 | 99.9 |
| G11 | any of three rare words | 959.8 | 615.3 | 12,598.8 | 12,171.3 | 5,090.2 | 14.5 | 549.4 | 91.5 |
| G12 | the commonest pair of words, as a phrase | 14,189.6 | 14,293.7 | 14,051.1 | 13,450.4 | 12,489.1 | 5,205.1 | 1,748.4 | 1,476.5 |
| G13 | a middling pair of words, as a phrase | 2,352.8 | 1,214.4 | 9,148.4 | 9,066.7 | 5,451.9 | 93.1 | 542.9 | 97.3 |
| G14 | four words of one row, as a phrase | 3,380.7 | 2,489.8 | 12,080.4 | 11,614.5 | 7,736.6 | 239.5 | 665.8 | 368.5 |
| G15 | words that begin like a common word | 1,757.4 | 1,153.4 | 14,895.9 | 14,586.2 | 4,531.6 | 769.3 | 513.5 | 271.3 |
| G16 | words that begin like a middling word | 611.6 | 392.8 | 12,582.8 | 12,121.0 | 2,226.4 | 70.2 | 353.6 | 97.1 |
| G17 | words that end like a middling word | 12,488.9 | 10,927.1 | 13,954.7 | 13,456.2 | 34,082.7 | 1,723.3 | 3,194.1 | 2,947.8 |
| G18 | a common word without another | 1,016.6 | 544.8 | 15,124.0 | 15,080.9 | 5,273.9 | 2,273.0 | 435.9 | 206.3 |
| G19 | either of two words without a third | 1,421.0 | 892.7 | 21,263.4 | 20,822.4 | 5,999.2 | 444.8 | 456.3 | 307.5 |
| G20 | a common word in the last tenth of the time | 3,347.2 | 2,726.1 | 9,153.6 | 8,210.8 | 6,421.1 | 283.3 | 1,237.6 | 1,142.8 |
| G21 | a middling word in a hundredth of the time | 3,042.4 | 2,665.4 | 8,140.7 | 7,789.5 | 3,482.1 | 41.9 | 2,088.0 | 1,903.4 |
| G22 | any of three words in the last tenth of the time | 3,535.7 | 2,967.5 | 8,903.5 | 8,612.0 | 10,231.5 | 264.1 | 1,166.0 | 1,087.8 |
| G23 | a middling word in one service | 761.4 | 366.7 | 528.8 | 152.0 | 3,011.4 | 12.5 | 383.2 | 96.7 |
| G24 | by severity: either of two words | 1,173.7 | 666.8 | 18,608.7 | 18,201.2 | 8,073.3 | 975.2 | 686.5 | 388.2 |
| G25 | by service: a middling word | 829.5 | 424.2 | over 60 s |  | 5,208.5 | 240.4 | 1,381.1 | 1,218.1 |
| G26 | by scope: a common word, the twenty largest | 2,675.3 | 2,598.3 | 14,391.4 | 13,806.2 | 9,401.7 | 937.6 | 1,327.2 | 1,058.3 |
| G27 | by minute: a common word | 2,717.0 | 2,616.4 | 9,196.6 | 8,762.8 | 21,632.4 | 543.5 | 1,207.8 | 1,133.1 |
| G28 | by minute: a middling word | 2,699.1 | 2,417.2 | 8,578.9 | 8,480.2 | 18,066.5 | 267.1 | 1,173.0 | 1,095.4 |
| G29 | by minute: a phrase | 4,481.3 | 3,663.7 | 8,592.2 | 8,297.1 | 25,032.8 | 139.3 | 1,195.7 | 1,096.3 |
| G30 | by severity and service: either of two common words | 1,704.9 | 991.0 | over 60 s |  | 13,602.5 | 4,158.1 | 1,877.6 | 1,644.6 |
| G31 | by severity: a common word in one service | 926.6 | 537.4 | 543.0 | 166.9 | 4,219.9 | 17.2 | 592.0 | 358.1 |
| G32 | latest rows with a common word, in the last tenth of the time | 2,800.7 | 2,717.2 | 3,364.8 | 3,094.0 | not asked |  | 1,240.7 | 1,160.9 |
| G33 | latest rows with a middling word | 3,561.6 | 2,725.9 | 11,034.1 | 10,565.2 | not asked |  | 3,659.0 | 3,309.2 |
| G34 | latest rows with a rare word | 1,826.7 | 1,015.1 | 18,301.9 | 17,653.8 | not asked |  | 2,910.3 | 2,598.4 |
| G35 | latest rows with a phrase | 3,679.7 | 3,167.3 | 12,566.8 | 12,040.7 | not asked |  | 3,743.4 | 3,243.2 |
| G36 | latest rows with words that begin alike | 3,629.3 | 2,926.8 | 10,049.1 | 9,972.3 | not asked |  | 3,658.3 | 3,297.1 |
| G37 | latest rows with any of three words, in the last tenth of the time | 3,660.7 | 3,015.9 | 6,504.7 | 6,229.8 | not asked |  | 1,285.4 | 1,194.5 |
| G38 | latest rows of one service, in the last tenth of the time | 741.9 | 363.9 | 521.5 | 169.2 | not asked |  | 1,727.2 | 1,560.7 |
| G39 | any hundred rows with a common word, in the last tenth of the time | 781.7 | 445.6 | 659.6 | 226.6 | 7,065.4 | 233.3 | 1,243.1 | 1,163.5 |
| G40 | any hundred rows with a middling word | 566.9 | 390.1 | 752.4 | 179.6 | 6,259.5 | 70.9 | 301.3 | 152.2 |
| G41 | any hundred rows with a phrase | 1,040.7 | 552.3 | 605.2 | 182.0 | 10,735.6 | 165.4 | 738.8 | 239.6 |

Three counts (G10, G11, G22) depend on what a word is: DuckDB over the source
files counts one number with words of letters and digits of any script
(`truth-1b.json.gz`) and another with words of ASCII letters and digits
alone (`truth-1b-ascii-words.json.gz`). An engine is held to the truth its
tokenizer makes:

- words of any script: ClickHouse 26.10.2.103, OpenSearch 3.8.0, Quickwit 0.9.3.
- ASCII words: DuckDB 2.0.0.

ClickHouse 26.10.2.103's answers equal the other truth too for 38 of the 41
asked (all but G10, G11, G22); DuckDB 2.0.0's answers equal the other truth too
for 38 of the 41 asked (all but G10, G11, G22); OpenSearch 3.8.0's answers
equal the other truth too for 31 of the 34 asked (all but G10, G11, G22).

Not asked:

- OpenSearch 3.8.0, G32 to G38: the adapter's loader (opensearch/ingest.py)
  sends Timestamp as epoch milliseconds, so the index holds neither the
  microseconds the answer is made of nor their order within a millisecond.

Asked, and without a time here:

- DuckDB 2.0.0, G25: over the rule's 60 s in each of the three rounds: the cold
  requests took 89.7, 94.0 and 99.6 s by the request's clock. Each of the three
  answers, read to its end, equals the truth.
- DuckDB 2.0.0, G30: over the rule's 60 s in each of the three rounds: the cold
  requests took 153.3, 154.7 and 157.1 s by the request's clock. Each of the
  three answers, read to its end, equals the truth.

### The tables

ClickHouse's, DuckDB's and OpenSearch's first tables of the sixteen were gone
when the set was written, so each was loaded again the same way: the same
adapter, version, settings and machine type, from the same 100 files.
ClickHouse's second table was loaded for the set alone, and its sixteen are the
first table's. DuckDB's and OpenSearch's second tables were each asked the
sixteen again as well (for the clock), so for each of them the `hard-1b-*.json`
record and this one are of one table and one load. The loads of these tables:

| | ClickHouse 26.10.2.103 | DuckDB 2.0.0 | OpenSearch 3.8.0 |
| --- | ---: | ---: | ---: |
| Searchable from S3 (s) | 461.5 | 1,726.3 | 10,448.5 |
| Settled (s) | 1,057.0 | 1,726.3 | 10,448.5 |
| Rows/s to searchable | 2,166,613 | 579,259 | 95,708 |
| MiB/s of the source files | 94.0 | 25.1 | 4.2 |
| Bytes on S3 after the load | 202,847,177,420 | 51,606,226,523 | 129,314,428,213 |

Quickwit's table is the one of `hard-1b-quickwit.json`, its index on S3.
It was asked the set twice: first right after the sixteen on the node that
had loaded it, with one clock, which ran until the answer had been compared
(geometric means 848.7 ms cold and 486.8 ms warm); then, for the request's clock,
on another node of the same type with the searcher started as before
(852.0 and 459.5 ms by the first clock, 842.9 and 453.9 ms by the request's).
The figures above are the second asking's; the first one's medians are in
the record under keys that end in `_first_run`.

OpenSearch's seven questions with a time range (G20, G21, G22, G27, G28, G29,
G39) were asked twice by the rule. The first time their form gave a range's
ends to the second, and G21 was answered with 200,302 where the truth is
200,301: the later end was taken for the whole of its second, in which one
row holding the word lies (2025-11-07 21:36:00.870377 UTC). With the ends
written to the millisecond all seven equal the truth, and those are the
figures above. The other six equalled it both times; over them the geometric
mean of the medians was 12,491.3 ms cold and 270.5 ms warm the first time and
12,868.5 and 265.8 ms the second.

Before the billion, all forty-one were asked once of Quickwit's
ten-million-row smoke table and compared with DuckDB 1.5.5's answers over its
Parquet files (`shaped.py truth`): 41 of 41 equal
(`shaped-10m-quickwit.json`).

Files: `shaped-1b-clickhouse.json`, `shaped-1b-duckdb.json`,
`shaped-1b-opensearch.json`, `shaped-1b-quickwit.json`; beside each its
`.samples.jsonl.gz` (one line a request, both clocks) and, for a table loaded
for the set alone, its `.environment.txt` (a table shared with the sixteen has
its `hard-1b-*.environment.txt`).
`shaped-1b-quickwit.first-run.samples.jsonl.gz` is the first asking of
Quickwit, and `shaped-1b-opensearch.first-forms.samples.jsonl.gz` the first
asking of OpenSearch's seven questions with a time range, their ends written to
the second.

## Grafana Loki on the hard corpus, one billion rows

One run of open-source Grafana Loki 3.7.11 (AGPL-3.0-only) on the billion
rows, by this tree's harness (`hard/loki.sh`) and the hard corpus's rule, on
18 and 19 December 2026. It was pulled from Docker Hub as the project's public
image, `grafana/loki:3.7.11`, by the digest its record and its
`.environment.txt` give. SearchBench's adapter for Loki was not used (the mark
`own_configuration`), so its whole configuration is this tree's: [the tree's README](../README.md#loki) and
`hard/loki/loki.yaml` say key by key what is not Loki's default and why.

Its figures are in a section of their own because few of them can be set
beside the tables above: four of the sixteen operations and fourteen of the
forty-one shaped questions have a latency. Loki indexes a stream's labels and
not the words of a line, and it was run as one process with its chunk cache at
its default and without bloom filters, which by its documentation are "by
design not supported in single binary deployment"
(<https://grafana.com/docs/loki/latest/operations/bloom-filters/>): the notes of `hard-1b-loki.json` say each of these with the
run's figures. Its configuration was written for this corpus, and
`trials/hard/loki/loki.yaml` says key by key what is not Loki's default and
why.

### The files

| File | What it is |
| --- | --- |
| `hard-1b-loki.json` | the sixteen operations: the load, what is stored, the notes, a line an operation |
| `hard-1b-loki.samples.jsonl.gz` | every request of the sixteen, as sent and as answered |
| `shaped-1b-loki.json` | the forty-one shaped questions on the same table, with a reason for each without a figure |
| `shaped-1b-loki.samples.jsonl.gz` | every request of the forty-one |
| `hard-1b-loki.environment.txt` | the settings `loki.sh` ran with |
| `hard-1b-loki.loki.yaml` | Loki's configuration as the run's container read it, the bucket's name taken out. A comment in it says that 4 records in 100 come more than an hour late; it is more than a minute |
| `hard-1b-loki.send-log.txt` | the sender's progress every 30 s and its last line, the replies by status |
| `hard-1b-loki.load-watch.txt` | a line a minute of Loki during the load: memory, open streams, chunks |
| `hard-1b-loki.rows-alike.jsonl` | from the corpus's own files, not from Loki: of the 409 rows at a billion that share service, nanosecond and text with one before them, the 21 pairs that the note on the ten billion's count rests on: the 18 whose rows are in different files, two whose rows are over a million rows apart in one, and the one pair outside the hot service. Each with its files, the rows before each in its file, and the seconds between them by the send logs of both loads |
| `smoke-10m-loki.json`, `shaped-10m-loki.json` | the answers on the ten-million-row table (18 December), nothing timed |
| `trial-loki-second-way.json` | the other documented way with late records, on ten and on fifty million rows |

### What was run

Loki 3.7.11 (AGPL-3.0-only), `grafana/loki@sha256:4c86f2ad5003304c8da84d29da2279b04eb999d716f8089c88e4fa4a44b0781e`, one process
on one `m8gd.4xlarge` (16 vCPU, 61 GiB) with its chunks and its TSDB index in
S3, 18 and 19 December 2026. One stream label (`service_name`); everything
else of a record is structured metadata. Loki indexes labels and not the text
of the lines. `trials/README.md` (Loki) and `trials/hard/loki/loki.yaml` say
how it was set up and why; the notes in `hard-1b-loki.json` say it with the
run's figures.

### The load

1,000,000,000 rows as 504,567 OTLP requests through
`/otlp/v1/logs`, each sent once, in the corpus's arrival order over
16 connections. Every reply was 204 and Loki counts no record
discarded. Sending took 12,737 s; every chunk was in S3 and the
rows could be asked 12,847 s after the first request
(77,837 rows/s, 61.1 MiB/s of OTLP,
3.4 MiB/s of the corpus's Parquet bytes). Asked with no limit
on its time, Loki counted 1,000,000,000 rows.

Stored under the prefix: 113,638,487,349 bytes (105.83
GiB), which is 1,093,807 chunks of 113,552,078,735 bytes
and 90 index files of 86,408,614 bytes.

The rate fell as the load went, with Loki's resident memory at 51 to 52.5 GB
from the 226th million row on, under a GOMEMLIMIT of 50 GiB (53.7 GB) and with
Go's collector taking about half of the process's CPU time. Rates are the sender's, from
`hard-1b-loki.send-log.txt`; MiB/s is of OTLP at the corpus's average of
823 bytes a row; memory and streams are the line of
`hard-1b-loki.load-watch.txt` nearest the end of each hundred million rows
(the watch began at the 150th million).

| Rows | rows/s | MiB/s of OTLP | Resident memory at the end, GB | Open streams at the end |
| --- | ---: | ---: | ---: | ---: |
| 0-100 M | 183,517 | 144.0 | not sampled | not sampled |
| 100-200 M | 165,805 | 130.1 | 44.2 | 17,541 |
| 200-300 M | 149,422 | 117.2 | 51.1 | 23,730 |
| 300-400 M | 114,843 | 90.1 | 51.2 | 36,011 |
| 400-500 M | 79,378 | 62.3 | 51.7 | 42,080 |
| 500-600 M | 57,716 | 45.3 | 51.2 | 48,009 |
| 600-700 M | 46,438 | 36.4 | 52.0 | 50,637 |
| 700-800 M | 53,099 | 41.7 | 51.1 | 50,048 |
| 800-900 M | 61,258 | 48.1 | 51.6 | 48,919 |
| 900-1000 M | 72,091 | 56.6 | 51.1 | 48,707 |

### The sixteen operations

Three rounds; a request without a reply in 60 s is a timeout, by the hard
corpus's rule. 15 were asked. 4 have a
figure, and all 72 of their answers are the oracle's; the
geometric mean of those 4 alone is 21,199.0 ms cold and
19,726.1 ms warm, which is no figure for the sixteen. Latencies are
the median of the 3 cold and of the 15 warm requests, the 95th percentile in
brackets.

| | Operation | Outcome | Answers equal | Cold ms (p95) | Warm ms (p95) | Chunks read |
| --- | --- | --- | --- | ---: | ---: | ---: |
| H01 | `all_rows` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H02 | `scattered_word` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H03 | `clustered_word` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H04 | `exact_phrase` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H05 | `hot_tenant_scattered` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H06 | `archived_hour` | passed | 18 of 18 | 36,993.2 (42,221.9) | 31,076.9 (32,724.8) | 74,023 |
| H07 | `recent_hour` | passed | 18 of 18 | 11,399.8 (11,731.3) | 10,545.5 (11,199.3) | 13,912 |
| H08 | `archived_tenant_day` | passed | 18 of 18 | 13,012.6 (14,147.6) | 13,030.0 (15,496.7) | 84,945 |
| H09 | `recent_tenant_day` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H10 | `historical_backfill` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H11 | `last_day_phrase` | passed | 18 of 18 | 36,802.4 (37,443.6) | 35,458.4 (36,267.4) | 20,736 |
| H12 | `long_document_tail` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H13 | `absent_word` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H14 | `distinct_tenants` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H15 | `top_services` | no reply in 60 s, 3 of 3 rounds | 0 of 3 |  |  |  |
| H16 | `latest_25` | not asked | | | | |

`latest_25` was not asked: Loki's OTLP endpoint keeps a record's SpanId as the structured metadata span_id and keeps a log attribute named span_id under the same name; 13.5% of the corpus's records carry such an attribute, with a value that is never their SpanId, and for those a query returns the attribute's value (on the ten-million-row table: one of the newest 25 rows), so the answer's SpanIds cannot be read back exactly. The times of the 25 rows were the oracle's.

The eleven without a figure: nine are over all ninety days,
`historical_backfill` is over 45 days, and `recent_tenant_day` is one tenant's
rows of the last day, where the tenant is structured metadata and not a
label.

### The forty-one shaped questions

All 41 were asked. 14 have a figure. Every answer that came
within the 60 s is the truth's (283 of 283); the truth is the one of ASCII
words (`truth-1b-ascii-words.json.gz`). The geometric mean of the 14 alone is
6,867.2 ms cold and 1,923.2 ms warm (request
times), which says nothing of the set.

| | Question | Answers equal | Cold ms (p95) | Warm ms (p95) | Chunks read |
| --- | --- | --- | ---: | ---: | ---: |
| G21 | a middling word in a hundredth of the time | 18 of 18 | 17,559.8 (17,910.9) | 16,816.1 (17,442.3) | 36,033 |
| G23 | a middling word in one service | 18 of 18 | 1,027.9 (1,070.5) | 37.5 (41.2) | 184 |
| G28 | by minute: a middling word | 18 of 18 | 46,879.3 (48,470.5) | 47,600.7 (57,487.1) | 117,270 |
| G29 | by minute: a phrase | 18 of 18 | 42,759.1 (43,816.6) | 42,179.4 (49,292.3) | 117,270 |
| G31 | by severity: a common word in one service | 18 of 18 | 1,014.2 (1,023.1) | 39.9 (43.5) | 184 |
| G32 | latest rows with a common word, in the last tenth of the time | 18 of 18 | 1,710.1 (5,930.3) | 1,846.7 (3,921.3) | 4,198 |
| G33 | latest rows with a middling word | 18 of 18 | 21,728.8 (24,910.5) | 3,244.6 (13,013.8) | 5,900 |
| G35 | latest rows with a phrase | 18 of 18 | 25,229.8 (33,573.5) | 4,197.4 (9,481.7) | 7,200 |
| G36 | latest rows with words that begin alike | 18 of 18 | 16,071.0 (19,172.4) | 3,073.0 (18,097.0) | 5,650 |
| G37 | latest rows with any of three words, in the last tenth of the time | 18 of 18 | 2,168.5 (4,828.0) | 2,341.7 (4,634.5) | 5,798 |
| G38 | latest rows of one service, in the last tenth of the time | 18 of 18 | 203.3 (319.0) | 43.9 (45.7) | 7 |
| G39 | any hundred rows with a common word, in the last tenth of the time | 18 of 18 | 4,454.7 (4,570.9) | 1,852.8 (4,161.9) | 4,300 |
| G40 | any hundred rows with a middling word | 18 of 18 | 13,246.9 (27,406.4) | 3,176.7 (33,121.8) | 6,100 |
| G41 | any hundred rows with a phrase | 18 of 18 | 36,066.5 (37,003.4) | 4,007.2 (23,558.3) | 7,200 |

Without a figure, 27:

* G01, G02, G03, G04, G05, G06, G07, G08, G09, G10, G11, G12, G13, G14, G15, G16, G17, G18, G19, G24, G25, G26, G30, G34 (24 questions): no reply within the
  60 s in any of the three rounds, the cold request each time. None has a
  time range.
* G20 (a common word in the last tenth of the time): 3 of its 6 requests had no reply within the rule's 60 s: the cold request of the first round and of the second, and the fourth request of the third, whose first three replied in 55.1, 53.0 and 53.6 s with the truth's answer. A question with a request over the limit has no latency.
* G22 (any of three words in the last tenth of the time): 1 of its 18 requests had no reply within the rule's 60 s, the sixth of the second round; the other 17 replied in 50.5 to 56.8 s with the truth's answer. A question with a request over the limit has no latency.
* G27 (by minute: a common word): 2 of its 13 requests had no reply within the rule's 60 s, the third of the first round and the fourth of the second; the other 11 replied in 54.9 to 59.9 s with the truth's answer. A question with a request over the limit has no latency.

### The other documented way with late records, checked

No time sharding and `ingester.max_chunk_age` 2400h (one stream a service and
an out-of-order window of 50 days), on the same machine, 19 December. It was
run on the billion on 24 December, which is the next part.

| | The record's way (week buckets) | The other way |
| --- | ---: | ---: |
| Fifty million rows: replies | 25,230, all 204 | 25,230, all 204 |
| sending, s | 265.6 | 258.5 |
| rows/s | 188,222 | 193,457 |
| MiB/s of OTLP | 147.3 | 151.4 |
| the count of every row, s | 32.8 | 31.0 |
| rows counted | 50,000,000 | 50,000,000 |
| chunks the count read | 82,753 | 82,840 |

Those fifty million rows are the corpus's first four and a half days, which
lie inside one week's bucket (a bucket is a record's time truncated to 168h
and so begins on a Monday; the corpus begins on a Tuesday), so there the two
ways differ little: what slowed the record's way came with the buckets after.
The other way had 5,165 streams there and at most 18.2 GB resident. On the ten-million-row table, which has all
ninety days, the other way's answers were equal for 15 of the 15
operations asked and 41 of the 41 shaped questions; its chunks span
568.3 hours on average (the record's billion: 67.1), and its count of
every row read 21,002,674 lines for the table's 10,000,000 in 25.4 s.

### The other way, run on the billion

On 24 December 2026, after the ten billion rows had been loaded this way: the
same payload, machine type, image and memory as the record's, loaded once and
asked both sets by the same rule. It stands beside the record and not in its
place, and neither page shows it as a record.

By its own default Loki stops taking writes when the disk of its write-ahead
log is 90% full (`ingester.wal-disk-full-threshold`), and ours still held the
ten billion's files: an earlier start ended so after 63,880,720 rows, by our
placing of files. In the run told here the payload lay on the machine's other
disk, and the disk Loki wrote to was 78 to 87% full while the rows were sent.

| | The record's way (week buckets) | The other way |
| --- | ---: | ---: |
| sending, s | 12,737 | 6,406 |
| every row searchable after, s | 12,847 | 6,491 |
| rows/s | 77,837 | 154,063 |
| MiB/s of OTLP | 61.1 | 120.9 |
| stored, bytes | 113,638,487,349 | 111,564,038,145 |
| chunks | 1,093,807 | 944,940 |
| rows counted | 1,000,000,000 | 1,000,000,000 |
| of the 15 operations asked, with a figure | 4 | 2 |
| of the 41 shaped questions, with a figure | 14 | 8 |

Every answer that came within the 60 s is the truth's. `archived_hour`,
`archived_tenant_day` and G21 have figures in the record and none here: in each
of the three rounds the cold request took Loki past the container's 56 GiB and
the kernel killed it. So did the count of every row asked as one request, which
the record's way answered, and the rows were counted in 223 pieces. G28, G29,
G35, G40 and G41 have figures in the record too, and here at least one request
of each had no reply within the 60 s.

| File | What it is |
| --- | --- |
| `trial-loki-second-way-1b.json` | the load, the count, and a line for each question of both sets |
| `trial-loki-second-way-1b.samples.jsonl.gz`, `.shaped.samples.jsonl.gz` | every request of the sixteen, and of the forty-one |
| `trial-loki-second-way-1b.count-pieces.jsonl.gz` | the count of every row, a line a piece |
| `trial-loki-second-way-1b.environment.txt`, `.loki.yaml` | the settings `loki.sh` ran with, and Loki's configuration as the container read it; its comment that this way was not run on the billion was written before this run |
| `trial-loki-second-way-1b.send-log.txt`, `.load-watch.txt` | the sender's progress, and a line a minute of Loki during the load |

### The ten-million-row table

With the record's way and buckets of 3.5 days, 18 December, nothing timed:
15 of the 15 operations asked equal the oracle's (`latest_25` not asked) and
41 of the 41 shaped questions equal the truth's.

## The hard corpus, ten billion rows

The corpus is `corpus.sh <dir> 10000000000 10000000`: 1,000 files,
446,052,896,961 bytes. `oracle-10b.json` is its sixteen answers
(SHA-256 `97dd7750...c43a`; [`hard/CORPUS.md`](../hard/CORPUS.md) says how
that file checks the corpus's bytes).

Five engines have their records at this size here. A record
`hard-10b-<engine>.json` is of the load and the sixteen operations, and one
`shaped-10b-<engine>.json` of the shaped questions.

- Quickwit, on 18 December 2026: loaded and asked on one `m8gd.4xlarge`.
- ClickHouse, on 22 and 23 December: loaded and asked on one `m8gd.4xlarge`.
- DuckDB, on 23 December: its table was made on one `r8gd.8xlarge` and asked
  on one `m8gd.4xlarge`, which is the mark of its record. Two attempts to load
  it on the `m8gd.4xlarge`, on 22 December, did not complete:
  `attempt-10b-duckdb-test-machine.json`. Of the forty-one shaped questions,
  asked of the same table right after the sixteen, eight have figures; the
  other thirty-three were over the rule's 60 s, and the record says of each
  how it ended and what it took when asked once with 600 s allowed (39 were
  answered then, each with the truth's answer).
- OpenSearch, from 22 to 25 December: loaded and asked on one `m8gd.4xlarge`.
  Its index lay on an added EBS volume while it was loaded and merged, so its
  load is not ranked, which is one mark of its record. The merge of its
  sixteen shards took 36.1 hours where its adapter waits 24, and the steps
  after it were run by a script of ours, line by line as the adapter has
  them, which is a second. `trial.sh` stopped after the untimed asking, where
  historical_backfill passed the limit, and its last commands were run as it
  has them, unchanged. One
  limit of its adapter was raised, which is the third. Thirteen of the fifteen
  operations it was asked have figures, and twenty-seven of the thirty-four
  shaped questions it was asked have figures.
- Loki, on 23 and 24 December: loaded and asked on one `m8gd.4xlarge`, with
  two settings that are not those of its records at a billion rows, which is
  one mark of its record; that its configuration is ours and not the adapter's
  is a second. An attempt with the earlier settings, on 22 and 23
  December, did not complete: `attempt-10b-loki-time-sharding.json`. None of
  the fifteen operations it was asked has a figure, and six of the forty-one
  shaped questions have: the others had no reply within the rule's 60 s, or
  took Loki past the memory limit of its container, and the record says which.
  Its own count of its rows is 9,999,999,927, 73 short of the ten billion it
  was sent and accepted, which is explained in part and is the third mark of
  its record (`hard-10b-loki.count-pieces.jsonl.gz` is how they were counted).
  The corpus has rows alike in time, service and text. For one such pair, sent
  far apart, it is shown that Loki holds both rows and its count leaves one
  out; for the other three rows missing outside the hot service, both rows of a
  pair sent far apart were seen in the table; for the hot service's 69 it is
  inferred. `hard-10b-loki.rows-alike.jsonl` has the twenty requests this rests
  on, a line each, and the record's note on the count says what Loki's source
  does.

What follows is of Quickwit's run alone. The figures of the others are in
their records, whose notes tell each run.

Quickwit's corpus was made on its node and the files linked into the run's
input directory, where the harness checked each against its receipt before
the load.

### Load

| | Quickwit 0.9.3 |
| --- | ---: |
| Every row searchable from S3 (s) | 21,301.3 |
| Rows a second until then | 469,455 |
| MiB a second of input Parquet until then | 20.0 |
| Settled, the quiet wait included (s) | 21,554.6 |
| The quiet wait (s) | 180 |
| Live table | 562 splits |
| Live bytes, the engine's count | 968,482,510,853 |
| Bytes under the prefix after the load | not listed |
| Bytes under the prefix after the timed run | 1,160,639,020,614 |

"Searchable" and "settled" mean what they mean at a billion rows. The prefix
was listed only after the timed run.

### The sixteen operations

The sixteen were asked three times of this table, on the node that loaded
it, three rounds by the rule each time.

- First, right after the load (09:07 to 09:36 UTC), by the runner whose clock
  ran on until the asker had decoded the reply: 288 of 288 answers the
  oracle's.
- Second (09:36 to 10:06), by the clock that stops when the reply's body has
  been read whole: 282 of 283 requests answered, each as the oracle. The cold
  request of `distinct_tenants` in the third round was refused by Quickwit
  after 30.8 s (HTTP 408, "request timed out: timeout exceeded"). No warm
  request is asked after a cold one that fails, so the operation has 13
  requests and no figure from this asking. The searcher's configuration as
  loaded has `leaf_request_timeout_secs: 30` beside
  `request_timeout_secs: 300`; the adapter's node configuration sets the
  second and not the first (`hard-10b-quickwit.environment.txt`).
- Third (11:16 to 11:55), after the shaped questions, by the same command:
  272 of 275 requests answered, each as the oracle. `archived_tenant_day` was
  refused after 30 s once in every round, and the six operations that read
  most took 1.4 to 1.9 times as long warm as in the second asking.

The figures below are the second asking's. Which asking the record would show
was settled before the third was run: the third if it was complete, otherwise
the second; it was not complete. The first asking's medians are in the record
under keys that end in `_first_run_with_decoding`: for `distinct_tenants`
9,192.9 ms cold and 8,893.6 ms warm, where the second asking's two complete
rounds took 8,789.2 and 8,914.4 ms cold and 8,574.8 to 8,714.3 ms warm. The
record's notes give each asking's figures, and the samples of the first and
the third are `hard-10b-quickwit.first-run.samples.jsonl.gz` and
`hard-10b-quickwit.third-asking.samples.jsonl.gz`.

Observed on the node, and not offered as the cause of any of this: from 10:09
UTC the network interface's own counters were logged every ten seconds
(`hard-10b-quickwit.network-counters.txt.gz`). In the 106 minutes logged
6.43 TB arrived, `bw_in_allowance_exceeded` (packets held back or dropped
because inbound traffic was over the instance's allowance) rose by 1.95
billion, and from about 10:30 the traffic in a ten-second interval that had
any was most often 7.51 Gbit/s. A warm request reads 15.0 GB for
`distinct_tenants` and 34.3 GB for `archived_tenant_day`.

Equal to the oracle: 282 of 283 answers. Over the 15 operations with every
answer equal, the geometric mean is 2,356.8 ms cold and 1,237.2 ms warm.

|  | Operation | Quickwit cold ms | Quickwit warm ms | Quickwit cold GETs |
| --- | --- | ---: | ---: | ---: |
| H01 | `all_rows` | 53.1 | 3.2 | 1 |
| H02 | `scattered_word` | 1,397.8 | 319.0 | 1,687 |
| H03 | `clustered_word` | 833.9 | 421.6 | 1,687 |
| H04 | `exact_phrase` | 1,371.1 | 444.7 | 3,382 |
| H05 | `hot_tenant_scattered` | 8,633.2 | 8,565.9 | 2,811 |
| H06 | `archived_hour` | 15,166.1 | 15,150.3 | 856 |
| H07 | `recent_hour` | 1,276.4 | 1,055.1 | 19 |
| H08 | `archived_tenant_day` | 19,829.0 | 19,611.1 | 1,165 |
| H09 | `recent_tenant_day` | 1,622.4 | 1,135.6 | 33 |
| H10 | `historical_backfill` | 15,372.6 | 15,091.6 | 2,249 |
| H11 | `last_day_phrase` | 1,256.2 | 1,062.2 | 65 |
| H12 | `long_document_tail` | 1,453.2 | 512.4 | 1,687 |
| H13 | `absent_word` | 375.1 | 71.2 | 721 |
| H14 | `distinct_tenants` | no figure (12 passed, 1 timeout) |  |  |
| H15 | `top_services` | 10,792.4 | 10,526.0 | 1,687 |
| H16 | `latest_25` | 7,414.7 | 6,776.3 | 310 |

### The shaped questions

`shaped.py timed` asked the forty-one of the same table and searcher, three
rounds by the rule, from 10:05 to 11:16 UTC, between the second and the third
asking of the sixteen. The truth is DuckDB's answers over the corpus's 1,000
files (`hard/shaped/truth-10b.json.gz`, words of any script), made before the
run. No request was refused and none was over the 60 s; the longest took
29.9 s. The times are by the request's clock (`cold_request_ms`,
`warm_request_ms`), as at a billion rows.

The rounds differ. The geometric mean of a round's 41 warm medians is
1,899.4 ms in the first round, 2,424.5 in the second and 2,388.6 in the
third, and for 20 questions the warm median below is above the cold one. The
questions that read most took about half as long in the first round as in the
later two (G21's warm median: 14,760 ms, then 28,391 and 28,463). The log of
the network counters named above covers this run.

Asked 41 of 41; every answer the truth's for 41, 738 of 738 requests. By the
request's clock the geometric mean over those 41 is 3,036.7 ms cold and 2,322.5
ms warm.

| Family | Questions | Asked, equal | Cold ms | Warm ms |
| --- | ---: | ---: | ---: | ---: |
| count | 23 | 23, 23 | 2,177.3 | 1,162.3 |
| grouping | 8 | 8, 8 | 6,567.2 | 8,682.2 |
| rows returned | 10 | 10, 10 | 3,521.5 | 3,974.3 |

|  | Question | Cold ms | Warm ms | Cold GETs |
| --- | --- | ---: | ---: | ---: |
| G01 | a common word | 1,281.8 | 771.7 | 1,687 |
| G02 | a middling word | 1,094.1 | 357.2 | 1,682 |
| G03 | a rare word | 1,621.4 | 311.6 | 1,547 |
| G04 | a word no row holds | 345.4 | 42.9 | 593 |
| G05 | two common words together | 1,849.2 | 1,508.4 | 2,801 |
| G06 | a common and a middling word together | 1,332.6 | 983.7 | 2,787 |
| G07 | two middling words together | 1,704.8 | 402.2 | 2,801 |
| G08 | a middling and a rare word together | 1,099.4 | 360.9 | 2,811 |
| G09 | either of two common words | 1,701.3 | 1,427.2 | 2,801 |
| G10 | any of three middling words | 1,616.2 | 479.4 | 3,930 |
| G11 | any of three rare words | 1,530.4 | 383.2 | 3,795 |
| G12 | the commonest pair of words, as a phrase | 11,650.0 | 11,120.2 | 3,935 |
| G13 | a middling pair of words, as a phrase | 1,801.2 | 580.4 | 3,935 |
| G14 | four words of one row, as a phrase | 3,057.6 | 2,417.5 | 7,307 |
| G15 | words that begin like a common word | 2,350.5 | 1,692.9 | 1,687 |
| G16 | words that begin like a middling word | 1,246.8 | 441.2 | 1,687 |
| G17 | words that end like a middling word | 22,860.6 | 23,079.5 | 7,800 |
| G18 | a common word without another | 1,919.4 | 1,417.7 | 2,801 |
| G19 | either of two words without a third | 1,532.9 | 1,209.7 | 3,914 |
| G20 | a common word in the last tenth of the time | 4,240.7 | 5,169.7 | 286 |
| G21 | a middling word in a hundredth of the time | 15,773.6 | 28,344.1 | 1,405 |
| G22 | any of three words in the last tenth of the time | 3,654.0 | 5,613.1 | 497 |
| G23 | a middling word in one service | 1,254.6 | 402.9 | 2,804 |
| G24 | by severity: either of two words | 3,498.2 | 4,815.9 | 3,914 |
| G25 | by service: a middling word | 17,571.3 | 18,678.7 | 2,802 |
| G26 | by scope: a common word, the twenty largest | 14,741.5 | 17,557.4 | 2,811 |
| G27 | by minute: a common word | 3,671.0 | 5,543.0 | 286 |
| G28 | by minute: a middling word | 3,560.3 | 5,349.4 | 285 |
| G29 | by minute: a phrase | 3,755.0 | 5,210.6 | 514 |
| G30 | by severity and service: either of two common words | 22,437.4 | 24,652.3 | 4,487 |
| G31 | by severity: a common word in one service | 3,467.4 | 5,367.4 | 3,935 |
| G32 | latest rows with a common word, in the last tenth of the time | 4,585.0 | 5,913.4 | 290 |
| G33 | latest rows with a middling word | 8,064.6 | 10,418.1 | 519 |
| G34 | latest rows with a rare word | 8,136.1 | 10,626.5 | 780 |
| G35 | latest rows with a phrase | 7,693.0 | 10,012.5 | 976 |
| G36 | latest rows with words that begin alike | 7,108.4 | 10,405.5 | 511 |
| G37 | latest rows with any of three words, in the last tenth of the time | 3,888.3 | 5,731.0 | 519 |
| G38 | latest rows of one service, in the last tenth of the time | 3,802.3 | 5,581.7 | 380 |
| G39 | any hundred rows with a common word, in the last tenth of the time | 3,578.2 | 5,819.9 | 287 |
| G40 | any hundred rows with a middling word | 449.1 | 191.2 | 313 |
| G41 | any hundred rows with a phrase | 750.3 | 404.9 | 755 |

Files: `hard-10b-quickwit.json` with its `.environment.txt` and
`.samples.jsonl.gz`, and `shaped-10b-quickwit.json` with its
`.samples.jsonl.gz`; the other files named above are beside them.

## Hippodrome 1B

`hippodrome/run.sh <engine> <label>` on a node of its own: the adapter's load
of the public corpus, then SearchBench's 92 queries by its rule (the engine
stopped, the page cache dropped and the engine started before every query;
a cold try and two hot ones of 60 seconds each). The files are SearchBench's
own result files, one a round: `hippodrome-1b-<engine>-round-N.json`, with
the settings in `hippodrome-1b-<engine>.environment.txt`. `hippodrome.py`
prints this table from them. Of these runs only Quickwit's is on the page,
because the publisher's results have no column of an open-source Quickwit
release; the others are here for the comparison below.

| Engine | Load (s) | Bytes on S3 | Units | Round | Cold tries answered | All three tries answered | Median cold (s) | Median of the faster hot try (s) |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| ClickHouse 26.10.2.103 | 1,214.5 | 62,363,777,733 | 59 parts | 1 | 70 of 92 | 70 of 92 | 1.099 | 0.815 |
| ClickHouse 26.10.2.103 | 1,214.5 | 62,363,777,733 | 59 parts | 2 | 70 of 92 | 70 of 92 | 1.185 | 0.881 |
| ClickHouse 26.10.2.103 | 1,214.5 | 62,363,777,733 | 59 parts | 3 | 70 of 92 | 70 of 92 | 1.093 | 0.811 |
| DuckDB-Parquet 2.0.0 | 1,425.6 | 26,563,640,802 |   | 1 | 70 of 92 | 70 of 92 | 10.893 | 9.494 |
| DuckDB-Parquet 2.0.0 | 1,425.6 | 26,563,640,802 |   | 2 | 70 of 92 | 70 of 92 | 10.041 | 9.567 |
| DuckDB-Parquet 2.0.0 | 1,425.6 | 26,563,640,802 |   | 3 | 70 of 92 | 70 of 92 | 10.054 | 9.576 |
| OpenSearch 3.8.0 | 7,665.0 | 85,314,156,475 | 16 segments | 1 | 83 of 83 | 83 of 83 | 7.112 | 0.146 |
| OpenSearch 3.8.0 | 7,665.0 | 85,314,156,475 | 16 segments | 2 | 83 of 83 | 83 of 83 | 6.554 | 0.148 |
| OpenSearch 3.8.0 | 7,665.0 | 85,314,156,475 | 16 segments | 3 | 83 of 83 | 83 of 83 | 6.790 | 0.146 |
| Quickwit 0.9.3 | 2,257.8 | 75,168,951,498 | 81 splits | 1 | 77 of 92 | 77 of 92 | 0.857 | 0.636 |
| Quickwit 0.9.3 | 2,257.8 | 75,168,951,498 | 81 splits | 2 | 77 of 92 | 77 of 92 | 0.827 | 0.623 |
| Quickwit 0.9.3 | 2,257.8 | 75,168,951,498 | 81 splits | 3 | 77 of 92 | 77 of 92 | 0.834 | 0.616 |

A try that gave no answer in 60 seconds and a query the adapter does not
support are both null in SearchBench's file. The 70 queries ClickHouse and
DuckDB answered are, for each, the 70 answered in its published file.
OpenSearch's adapter has 83 queries, as its published file has, and all 83
were answered in every round. The answers of these three were not compared
with anything here; Quickwit's were, as told below. Quickwit's 77 are the
queries its adapter supports.

Quickwit's rounds have more files beside them. `hippodrome-1b-quickwit.json`
is the record the page reads, made by `../hippodrome/record.py` from the three
rounds, the server's counters around each request
(`hippodrome-1b-quickwit-round-N-metrics.jsonl`) and the answers the harness
kept, one try of each query a round
(`hippodrome-1b-quickwit-round-N.results.log.gz`, each row cut to its time,
service and severity, which are what is compared). Each answer to the 57
queries of the page was compared with DuckDB's over the same file: 155 of 171
are equal. The other 16 are of Q69 to Q75, which ask for the hundred newest
rows. Each is a hundred rows of the corpus in the right order, with newer ones
left out and rows 4 to 6 ms older in their place. The record says these seven
queries failed, and its means are over the other 50. Its note says which
published description of a fault in Quickwit this agrees with, and that the
cause was not proven. The table above is of every try that was answered, right
or wrong. In these files the bucket's name and part of the run's label are
replaced.

Against the published run set (`runs/hippo-20261105` of SearchBench: the
same machine class, settings and query files; Ubuntu 24.04 and us-east-1
there, Amazon Linux 2023 and us-west-2 here):

- ClickHouse. Published: 1,288.4 s, 62,382,447,136 bytes, 61 parts. (Both load
  times are as the harness records them, with the adapter's wait of 180 s
  after the last merge; the page shows the published one without it.) A query's
  cold time here (median of the three rounds) over its cold time in the
  published file lies between 0.46 and 1.21, median 0.85, over the 70.
- DuckDB. Published: 1,452.8 s, 26,563,676,013 bytes, one round. A query's
  cold time here over its cold time in the published file lies between 0.86
  and 1.35 in the first round, between 0.64 and 2.02 in the second and
  between 0.65 and 1.78 in the third, median 0.99 in each.
- OpenSearch. Published: 8,847.3 s, 85,863,516,007 bytes; its file holds, for
  each query and try, the median of three rounds. A query's cold time here
  (median of the three rounds) over its cold time in the published file lies
  between 0.75 and 1.26, median 0.96, over the 83.

Three earlier rounds of ClickHouse asked the adapter's default `queries.sql`
where the published column asked `queries-pr17.sql`. They are not the
published test and are not kept here.

## Siglake's request lines

Every request behind the query figures the two pages show of Siglake on the log
tests, as the asker wrote them on 30 and 31 December 2026. The build is release
1.0.4 as its release page holds it, run on its own defaults, and each run's
settings are in the `.environment.txt`. [Below](#the-records-these-replaced) is
what stood here before.

| File | Questions | Rounds | Requests a round | Lines | Settings |
| --- | ---: | ---: | ---: | ---: | --- |
| `hippodrome-1b-siglake.samples.jsonl.gz` | 57 | 6 | 3 | 2,052 | `hippodrome-1b-siglake.environment.txt` |
| `hard-1b-siglake.samples.jsonl.gz` | 16 | 3 | 6 | 576 | `hard-1b-siglake.environment.txt` |
| `shaped-1b-siglake.samples.jsonl.gz` | 41 | 3 | 6 | 1,476 | the same: one run asked both sets |
| `hard-10b-siglake.samples.jsonl.gz` | 16 | 3 | 6 | 576 | `hard-10b-siglake.environment.txt` |
| `shaped-10b-siglake.samples.jsonl.gz` | 41 | 3 | 6 | 1,476 | the same table, in rounds of its own |
| `hard-10b-siglake.second-load.samples.jsonl.gz` | 16 | 3 | 6 | 576 | release 1.0.1 on its defaults, 24 December |
| `shaped-10b-siglake.second-load.samples.jsonl.gz` | 41 | 3 | 6 | 1,476 | the same second table, in rounds of its own |

```bash
python3 scripts/siglake-samples.py            # from the repository's root
python3 scripts/siglake-samples.py --table    # with each question's figures
```

computes each query figure of the Lake Trials page's data from the first five
files alone and fails if one is not the page's. The benchmarks page reads the
same data. The last two are of a second load of the ten billion rows, by release
1.0.1 on 24 December, a repeat and no record: no record and no place on either
page is taken from them. The pages' words set its means beside the record's, and
a test works them out from these two files.

A round asks every question of a reader started with `--keep-no-data`, the
benchmarks' rule (`"reader": "keep-no-data"`), and then every question of one
started with its defaults (`"defaults"`). For each question the reader's
process is stopped, the page cache dropped and the process started; then come
the requests, `seq` 0 first. The lines of a file are in the order they were
sent. On Hippodrome that order is one in every round. On the hard corpus each
round begins five questions further on in the list than the one before it. At a
billion rows the list was of both sets together, the 41 first, so the sixteen
were asked in one order in every round; at ten billion each set has its own.

- Cold is the first request to the first reader, warm the later ones, and fully
  cached (`"phase": "cached"`) the later ones to the second. The first requests
  to the second reader are as cold, and are in no table or ranking of either
  page.
- On the hard corpus a figure is the median of its phase over all rounds, and
  so are the GETs and bytes. On Hippodrome the rule is the publisher's: cold
  the median of the first requests, warm and fully cached the lower of the
  medians of the second and of the third, and the GETs and bytes those of the
  first round's first and second request.
- `ms` runs, on the asker's clock, from the sending of a request until its
  reply's body has been read, before the reply is decoded or compared. The asker is
  on the reader's machine.
- `gets`, `bytes` and all of `stats` are the reader's own counts for the
  request. `stats` holds more than it did in the records of release 1.0.1, among
  it `planned`, a group of its own: what the question's plan left its scans to
  read. What a reader asks of the store before it says it is ready (the table's
  version and its list of files) is outside them and stands on a round's first
  line as `ready_gets` and `ready_bytes`, with the time from starting the
  process until it was ready and until the first answer (`launch_to_ready_ms`,
  `launch_to_first_ms`).
- `answer` is `matches` where the reply was compared with the reference and
  equal to it. Only a round's first request was compared: 1,368 of the 6,156 of
  the first five files and 342 of the 2,052 of the last two, and all of them
  match. The others say `not compared`: they were answered without an error, and
  nothing more is known of them. On the hard corpus the other engines' answers
  were compared at every request.
- The asker gave a request 120 s where the hard corpus's rule is 60. The longest
  took 8.1 s.

The lines carry no time of day. The billion-row tests' two tables were asked
turn about in one session.

### The records these replaced

Before the records shown now, the pages showed those of 27 December 2026, of
release 1.0.3 on its defaults, made in the same way on the same type of machine.
The requests of both tests of a billion rows were the same files, by their
SHA-256; those of the ten billion were made again from the same Parquet files,
by the program of release 1.0.3 where that of 1.0.1 had made them, and their
thousand parts are the same as before in rows, bytes and requests, not compared
byte for byte. Before those they showed the ones of 24 December, of release
1.0.1 on its defaults, and before them those of 20 December, of release 1.0.1
too, made with one setting of the server off its default: `--index` was given
the default list without the values of the resource's and the scope's attributes
(`resource-attributes`). Each record is of the first load that was made for it.
A second load of the ten billion rows by release 1.0.1, made on 24 December, is
a repeat and no record: 3,518.2 seconds to the time shown, 4,373.2 to the table
at rest, 60.2 bytes a row, and cold means of 226.1 and 703.1 ms.
`siglake-notes.json` holds its figures under `repeat`, and its request lines are
the two `second-load` files above.

| Test | Record of | Load, s | Rows/s | MiB/s | At rest, s | Stored, bytes a row | Latency, ms | The 41, ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Hippodrome 1B | 20 December, 1.0.1 | 213.1 | 4,693,391 | 1,923 | 213.1 | 29.8 | 137.7 / 67.5 / 20.8 |  |
| Hippodrome 1B | 24 December, 1.0.1 | 188.7 | 5,300,222 | 2,172 | 188.7 | 33.7 | 129.3 / 63.7 / 20.1 |  |
| Hippodrome 1B | 27 December, 1.0.3 | 215.0 | 4,650,843 | 1,906 | 215.0 | 33.7 | 126.4 / 61.0 / 16.0 |  |
| Hippodrome 1B | 30 December, 1.0.4 | 217.5 | 4,597,058 | 1,884 | 217.5 | 33.7 | 131.8 / 62.0 / 16.8 |  |
| Hard 1B | 20 December, 1.0.1 | 351.4 | 2,845,547 | 2,233 | 371.0 | 54.1 | 119.3 / 38.7 / 7.5 | 268.7 / 124.9 / 39.4 |
| Hard 1B | 24 December, 1.0.1 | 362.8 | 2,756,426 | 2,163 | 394.2 | 61.4 | 115.6 / 24.4 / 6.1 | 257.6 / 112.1 / 31.0 |
| Hard 1B | 27 December, 1.0.3 | 358.7 | 2,788,100 | 2,188 | 395.9 | 61.5 | 119.8 / 25.4 / 6.4 | 248.4 / 113.2 / 33.3 |
| Hard 1B | 30 December, 1.0.4 | 367.2 | 2,723,572 | 2,137 | 388.4 | 61.5 | 110.9 / 26.6 / 6.3 | 249.8 / 109.3 / 27.8 |
| Hard 10B | 20 December, 1.0.1 | 3,364.6 | 2,972,098 | 2,332 | 4,061.4 | 53.0 | 197.9 / 88.8 / 10.2 | 673.3 / 439.5 / 107.7 |
| Hard 10B | 24 December, 1.0.1 | 3,547.2 | 2,819,162 | 2,212 | 4,394.7 | 60.2 | 218.9 / 88.8 / 11.0 | 702.3 / 444.9 / 106.8 |
| Hard 10B | 27 December, 1.0.3 | 3,555.8 | 2,812,288 | 2,207 | 6,297.2 | 60.3 | 212.8 / 89.2 / 11.9 | 627.6 / 389.5 / 106.1 |
| Hard 10B | 30 December, 1.0.4 | 3,712.1 | 2,693,878 | 2,114 | 3,981.4 | 60.3 | 218.1 / 90.6 / 12.4 | 681.5 / 402.7 / 108.7 |

The load's time and rate are at the end each test's notes name: on Hippodrome
the table at rest, on the hard corpus the first moment at which every row was
committed and no merge of rows just written was under way, with the table at
rest beside it. The latencies, cold, warm and fully cached, are geometric means
over the 57 queries or the sixteen operations, and over the 41, of one figure a
question: the median of its requests of that kind, and for a warm or fully
cached figure of Hippodrome the lower of the medians of the second requests and
of the third. At a billion rows the hard corpus was asked in six rounds of three
requests on 20 December, and in three of six since; the requests of a kind are
15 where they were 12 for a warm figure, and 3 where they were 6 for a cold one.

Each record is of one load. What a second load of one release gives was measured
with release 1.0.1 at ten billion rows, and for the loading alone with 1.0.3 on
Hippodrome (below). `siglake-notes.json` holds what both pages say beside a
figure of Siglake's, and the figures that the pages' words name and their data
does not hold. The earlier records' request lines and settings, and what the
pages said of them, are in this repository's history, under the names above.

### How Siglake's loads were sent

The records' loads were sent OTLP requests that had been made beforehand. Each
test's Parquet files were turned into requests once and kept in a file with
zstd bodies, and `siglake loadgen --payloads` sent that file (the `SENDER` line
of each `.environment.txt`). Making the requests is in the load time of none of
these records, nor of Loki's on the hard corpus, which was sent the same files.
The clients of the adapters for Datadog BYOC, OpenSearch and Quickwit read the
Parquet and make their documents as they send them, and ClickHouse and DuckDB
read the Parquet themselves, all inside their load times.

Two loads of Hippodrome's billion rows with the step in the time are set beside
the record here: `siglake loadgen --parquet` read the Parquet file and made the
requests as it sent them. On 26 December 2026 an adapter for SearchBench that
Limnion has prepared made the whole load, of release 1.0.2. On 30 December the
same adapter started the server of release 1.0.4, and a script of ours ran that
release's client as the adapter runs it. The load that stood here before, made
so on 27 December with release 1.0.3, had every row committed at 290.7 s and its
last merge ended at 322.7 s. The machines were of the same type (m8gd.4xlarge in
us-west-2, the table on S3 in the same region), the client ran beside the
server, over sixteen connections as before, and the server had its defaults.

| | The record, 30 December | Made while sending, 30 December | Made while sending, through the adapter, 26 December |
| --- | ---: | ---: | ---: |
| Release | 1.0.4 | 1.0.4 | 1.0.2 |
| Requests | made beforehand, zstd | made while sending, not compressed | made while sending, not compressed |
| Every row committed, s | 186.5 | 294.9 | 298.3 |
| Rows/s to there | 5,362,856 | 3,391,537 | 3,351,823 |
| MiB/s to there | 2,198 | 1,390 | 1,374 |
| Last merge ended, s | 217.5 | 325.4 | 329.5 |
| Rows/s to there | 4,597,058 | 3,072,962 | 3,034,776 |
| MiB/s to there | 1,884 | 1,259 | 1,244 |
| Wait for the table to go quiet before the last merge, s | about 30 | about 30 | about 30 |
| Server's CPU, s | 2,752 | 3,140 | 3,223 |
| Stored, bytes a row | 33.7 | 33.9 | 34.0 |

The second column is read from
`hippodrome-1b-siglake.while-sending.load-client.json`, the line its client
wrote (without the run's label), and what it stored from a listing of the table.
The third is read from two files here, as the run wrote them:

- `hippodrome-1b-siglake.adapter-run.load-client.json`: the line the client
  wrote (`committed_seconds`, `settled_seconds`, their `_rows_per_s`,
  `server_cpu_s_settled`, `encoding`).
- `hippodrome-1b-siglake.adapter-run.load-record.json`: SearchBench's own load
  record (`data_size`). Its `load_time`, 347.7 s, is the harness's: it goes on
  past the last merge, through 15.1 s of watching that no other began
  (`phases.check`), the start of a reader and the count. `loaded_by` is a path
  on the test's machine.

What decides the wait in the table is told below; `phases` of the third column's
load gives 31.2 s from the last commit to the end of the merge.

Five more loads of 26 December show what makes the difference between the two
ways. All are of release 1.0.2 on one m8gd.4xlarge, the server on its defaults
and started as the adapter starts it, the client beside it, sixteen connections,
and an empty table on S3 each time.

| | Requests | Every row committed, s | Last merge ended, s |
| --- | --- | ---: | ---: |
| The record of 24 December, 1.0.1 | made beforehand, zstd | 185.1 | 188.7 |
| A | made beforehand, zstd | 183.3 | 214.5 |
| A again | made beforehand, zstd | 183.5 | 214.3 |
| B | made beforehand, not compressed | 221.2 | 253.2 |
| C | made while sending, not compressed | 296.3 | 327.2 |
| D | made while sending, zstd | 295.1 | 326.6 |

- **The release is not the cause.** A was sent the requests of the record of 24
  December, the same file by its SHA-256, and had every row committed no later
  than that record. The record shown now, sent the same file, had them at 186.5
  s, 1.4 s later than that record.
- **Making the requests on the server's machine while sending them** costs 75 s
  (C against B) to 112 s (D against A) to the last commit.
- **Sending them not compressed** costs 38 s where they were made beforehand (B
  against A). Where they are made while sending it is about the same either way
  (C against D). How the 38 s divide between client and server is not shown.
- **The wait for a quiet table** was 30.1 s in each of the five, by the server's
  own statistics, read once a second. How many rows the last commits leave
  decides it: a server merges freshly committed rows at once when ten million of
  them have gathered (`--merge-target-rows`) or ten commits of about one size
  (`--merge-factor`), and fewer when no row has been committed for 30 s
  (`--merge-quiet-secs`). The five left 1.2 to 3.0 million and waited, as did
  the record of 20 December, which left 9.1 million; that of 24 December left
  11.0 million and did not. The record of 27 December left 1.7 million and
  waited. The record shown now left 1.1 million and waited. Release 1.0.3 was
  loaded three times on 27 December, the record and two repeats: at rest at
  215.0, 212.6 and 212.3 seconds, with every row in the table at 184.0, 181.6
  and 181.4. The wait came in all three loads. This record's 217.5 seconds are
  later than all three.

A billion rows were counted after each of the five, and no load had an error. B,
C and D were run once each. `siglake prep` of 1.0.2 made the requests of A and B
in 107.4 s with 16 threads, which is in no load's time. B's were unpacked by the
client as it sent them. The clients' five reports are in
`hippodrome-1b-siglake.five-loads.load-client.jsonl.gz`, one line a load in the
order above (`label`, `mode`, `encoding`, `committed_seconds`,
`settled_seconds`). The server's statistics and the time of `prep` are in no
file here.

These loads are a note on the records and no records of their own. No importer
reads their files, and a test holds the note's figures (`siglake-notes.json`)
and these tables' to them.

### The ten billion rows at a held rate

The record of 27 December at ten billion rows, of release 1.0.3, was sent as
fast as the server answered, and its table was at rest 2,741 seconds after its
last commit. On 28 December 2026 the same rows were loaded once more with the
client held to 2,200,000 rows a second (`siglake loadgen --rows-per-second`),
1,726 MiB/s, to see whether the server keeps up with its merges of older files
and its folds of late rows below the full rate. The release, the server's
defaults, the type of machine and the script were that record's. The requests
were made again from the same Parquet files by the same program, and their
thousand parts are the same as that record's in rows, bytes and requests, not
compared byte for byte.

| | The record of 27 December | Held at 2.2 million rows/s, 28 December |
| --- | ---: | ---: |
| Every row acknowledged, s | 3,549.2 | 4,545.5 |
| Rows/s to there | 2,817,556 | 2,199,998 |
| MiB/s to there | 2,211 | 1,726 |
| Every row committed, s | 3,555.8 | 4,551.3 |
| Rows/s to there | 2,812,289 | 2,197,185 |
| MiB/s to there | 2,207 | 1,724 |
| No merge of rows just written under way, s | 3,555.8 | 4,564.3 |
| Rows/s to there | 2,812,288 | 2,190,908 |
| MiB/s to there | 2,207 | 1,719 |
| Table at rest, s | 6,297.2 | 4,657.4 |
| Rows/s to there | 1,588,000 | 2,147,121 |
| MiB/s to there | 1,246 | 1,685 |
| Processors the server used until the last commit, of 16 | 15.5 | 13.0 |
| Server's CPU until the last commit, s | 55,202 | 59,279 |
| Server's CPU from then to the table at rest, s | 3,512 | 229 |
| Rows waiting for merges of older files and for folds, at the last commit | 2,017,918,848 | 0 |
| Rows in merges and folds under way, at the last commit | 184,920,716 | 62,343,863 |

Three marks were written down before the load began. The record of 27 December
holds none of them, and this load all three.

| | The record of 27 December | Held at 2.2 million rows/s |
| --- | ---: | ---: |
| The rows waiting and under way do not climb: their slope over the last two thirds of the load, under 2% of the rate of the rows committed | 21.7% | 0.1% |
| At least half of the folds end before the last commit | 0 of 31 | 26 of 27 |
| The table is at rest within 300 s of the last commit | 2,741.4 s | 106.1 s |

At rest 8,336,009 of its late rows stood in two files of several days each,
where that record had every late row in a file of its day. By the server's rule
such a file is folded once it has five million rows or has waited a day, and
each of these has fewer.

What it does not show:

- Where between 2.2 and 2.8 million rows a second the server stops keeping up:
  no rate between the two was tried with that release.
- More than 76 minutes of such a load, another corpus or another machine: it
  is one load.
- The server with the machine to itself: in both loads the client and a reader
  that was asked a question every 30 seconds ran beside it.
- How fast its table answers: of the test's questions only H05
  (hot_tenant_scattered) was asked of it, by the reader beside the load and
  not by the test's rule.

DuckDB counted ten billion rows in both tables, the rows of the files that
PyIceberg finds listed in each add up to as many, and neither load had an error.
The files are beside the records':

- `hard-10b-siglake.held-rate.load-client.json`: the line the client wrote,
  without the run's label and the server's settings (`send_seconds`,
  `committed_seconds`, `merged_seconds`, `settled_seconds`,
  `paced_rows_per_s`).
- `hard-10b-siglake.held-rate.load-record.json`: the figures of both loads and
  the marks, as they stand here.
- `hard-10b-siglake.held-rate.server-statistics.jsonl.gz`: a line a second of
  each server's own statistics, from the first request to the table at rest,
  `load` saying whose (`record`, that of 27 December, or `held_rate`).
  `old_rows_waiting` is the rows waiting for merges of older files and for
  folds, `merge_rows_under_way` those of the merges and folds under way.

The record shown now, of release 1.0.4, was sent as fast as the server answered
too, 2.7 million rows a second (2,124 MiB/s), and was at rest 277 seconds after
its last commit. 541 million rows waited at the most and 427 million at the last
commit, and 24 of its 31 folds had ended by then (`siglake-notes.json`, under
`shown`). At that rate it holds all three of the marks above: a slope of 1.2%,
24 of 31 folds, and 276.9 seconds. At rest 10,824,880 of its late rows stood in
three files of several days each. What release 1.0.4 does at a held rate is not
measured here. The load at a held rate is a note on the records and no record of
its own. No importer reads its files. A test works the processors, the server's
CPU, the rows waiting and under way, the folds and the marks out again from the
statistics, and the four moments of the load at a held rate from its client's
line; the late rows at rest and the rows counted stand in the load record alone.

## Not run, or not over

- Loki's record at a billion rows is of one of the two ways its documentation
  gives for late records, and its record at ten billion of the other, which
  was also run on the billion (above). Each was run to its end once. Larger
  chunks, a chunk cache beyond its default and a deployment of more than one
  process, which its bloom filters need, were not tried.
- Asked more than once by one clock, and so saying something of how much a
  run varies: the sixteen of DuckDB, OpenSearch and Quickwit at a billion rows
  (the keys that end in `_whole_ms` beside those that end in
  `_first_run_...`), Quickwit's sixteen at ten billion (three askings),
  Quickwit's shaped questions at a billion and six of OpenSearch's (above).
  Loaded more than once at a billion rows, each time the same way: DuckDB
  (1,676.2 and 1,726.3 s), OpenSearch (10,421.8 and 10,448.5 s) and
  ClickHouse, whose second table was made for the 41 (460.4 and 461.5 s).
  No other table that these records give figures of was loaded or asked
  again.
