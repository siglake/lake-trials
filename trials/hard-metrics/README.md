# The hard metrics test

A corpus of metric data points and the questions asked of it, for comparing
stores of metrics. The corpus is what a made-up Kubernetes fleet would send
over OTLP: pods that come and go, counters that begin again, histograms with
many series, and requests that arrive late and out of order. The answers are
counted by DuckDB from the generator's own Parquet before any store is sent a
point.

Version `hard-metrics-v1`. The generator, the questions and a sample of 82
million points are here, and the sample is proved end to end. The two full
sizes, `1b` of 1,004,992,911 points and `10b` of 10,086,793,150, have been
made and counted, and what was run on them is in `records/`.

| file | what it is |
|---|---|
| `gen.py` | the generator: the requests, the same points as Parquet, the manifest, and a check of one against the other |
| `questions.py` | the questions, their SQL for each engine and their PromQL for Grafana Mimir, the truth by DuckDB, and the asking and comparing |
| `requirements.txt` | the libraries, pinned |
| `engines/` | how the stores other than Siglake were set up, loaded, stopped and started: ClickHouse behind the OpenTelemetry Collector, DuckDB, and Grafana Mimir at its own OTLP endpoint (`engines/mimir/NOTES.md` says what it was given, what it keeps and how it is asked) |
| `sample/manifest.json` | what the sample holds, with the SHA-256 of each of its 40 files |
| `sample/questions.json` | the eighteen questions as they are put to the sample, with their SQL and their PromQL |
| `sample/truth.json` | their answers |
| `records/` | the runs of the full sizes: a record of each with every request beside it, and the manifest and the truth of each corpus |

## The corpus is made, not observed

Every value in the corpus is made by `gen.py` from a seed. No fleet was
observed, and no number in the corpus says anything about a real system.

What is modelled, and on what:

- **Names, units, kinds and attributes** follow the OpenTelemetry semantic
  conventions as they stood at commit `5f5350e` of
  `open-telemetry/semantic-conventions` (17 December 2026), for Kubernetes,
  containers, the system, HTTP and messaging. Most of the Kubernetes,
  container and system metrics are marked `development` or
  `release_candidate` there; the two HTTP durations are `stable`. Where the
  conventions and today's collectors differ, the conventions are followed:
  memory in use is a sum that may fall, not a gauge, and a container's image
  tag is the array `container.image.tags`.
- **Who sends what** is modelled on the OpenTelemetry Collector's kubelet
  stats, host metrics and Kubernetes cluster receivers and on SDKs that export
  through a gateway. The scopes bear names in their manner. The version
  numbers in the scopes and resources are made.
- **The explicit histogram's bounds** are the fourteen the conventions advise
  for HTTP durations, from 0.005 s to 10 s.
- **The fleet's behaviour** (how long nodes and pods live, how often
  deployments roll, how collectors fail) is chosen to be plausible and hard.
  It is fitted to no data.

## The fleet

Three clusters. A preset's `fleet` multiplies the counts below; 1.0 is the
sample's.

- **Nodes**: 50 places a cluster, each filled by one node after another. A
  node has 8 or 16 CPUs and lives five days on average (two hours at least);
  its successor comes two to five minutes later under a new name and uid. A
  node that ends takes its pods with it, and they are scheduled again
  elsewhere half a minute to a minute and a half later, as new pods.
- **Deployments**: 130 a cluster in 24 namespaces, unevenly. Seven in ten are
  services that answer HTTP, the rest workers that take messages from queues.
  Replicas are 2 to 120, four at the median. Six in ten are scaled with the
  time of day by 20 to 50 percent, each cluster's day being a third of a day
  apart. Every deployment is rolled out again and again, between every six
  hours and every five days on average depending on the deployment, and a
  rollout replaces every pod, one each twenty seconds.
- **Containers**: the application's, a proxy beside it in six pods of ten, a
  log agent in one of ten. A container begins again about once in four days.
  Three deployments in a hundred have a crash loop of one to six hours in
  which one pod's application container begins again and again, at first
  every half minute and backing off to every five minutes.
- **Cron jobs**: 12 a cluster, run every 5, 10, 15 or 60 minutes with one to
  three pods that live 45 s to 6 minutes. In the full sizes most pods ever
  seen are these.
- **Daemon sets**: two pods on every node.

So the series of a pod, of its containers and of its application live as long
as the pod does, and a large share of all series ever seen is not alive at
any one time.

## The metrics

A series is a metric with all its resource attributes and all its point
attributes. A histogram's point is one point.

| metric | sent as | unit | value | point attributes | from |
|---|---|---|---|---|---|
| `k8s.node.cpu.usage` | gauge | `{cpu}` | double | | node agent, every 30 s |
| `k8s.node.memory.working_set` | sum, cumulative, may fall | `By` | whole | | node agent |
| `k8s.node.filesystem.usage` | sum, cumulative, may fall | `By` | whole | | node agent |
| `k8s.node.network.io` | sum, cumulative, monotonic | `By` | whole | `network.interface.name`, `network.io.direction` | node agent |
| `k8s.node.uptime` | gauge | `s` | double | | node agent |
| `system.cpu.time` | sum, cumulative, monotonic | `s` | double | `cpu.mode` (4), `cpu.logical_number` (8 or 16, a whole number) | node agent |
| `system.disk.io` | sum, cumulative, monotonic | `By` | whole | `system.device.name` (2), `disk.io.direction` | node agent |
| `k8s.pod.cpu.usage` | gauge | `{cpu}` | double | | node agent |
| `k8s.pod.cpu.time` | sum, cumulative, monotonic | `s` | double | | node agent |
| `k8s.pod.memory.working_set` | sum, cumulative, may fall | `By` | whole | | node agent |
| `k8s.pod.network.io` | sum, cumulative, monotonic | `By` | whole | `network.interface.name`, `network.io.direction` | node agent |
| `container.cpu.time` | sum, cumulative, monotonic | `s` | double | `cpu.mode` (2) | node agent |
| `container.memory.working_set` | sum, cumulative, may fall | `By` | whole | | node agent |
| `k8s.deployment.pod.desired` | sum, cumulative, may fall | `{pod}` | whole | | cluster agent, every 30 s |
| `k8s.deployment.pod.available` | sum, cumulative, may fall | `{pod}` | whole | | cluster agent |
| `k8s.container.restart.count` | sum, cumulative, may fall | `{restart}` | whole | | cluster agent |
| `http.server.request.duration` | histogram, cumulative, 15 buckets | `s` | | `http.request.method`, `http.route`, `http.response.status_code` (a whole number), `url.scheme`, `network.protocol.version` | a service's SDK, every 60 s |
| `http.server.active_requests` | sum, cumulative, may fall | `{request}` | whole | `http.request.method`, `url.scheme` | a service's SDK |
| `http.client.request.duration` | exponential histogram, cumulative | `s` | | `http.request.method`, `server.address`, `server.port` (a whole number), `http.response.status_code` | a service's SDK |
| `messaging.client.consumed.messages` | sum, **delta**, monotonic | `{message}` | whole | `messaging.system`, `messaging.destination.name`, `messaging.operation.name` | a worker's SDK |

- **Counters that begin again.** A cumulative point carries its start time.
  A container that begins again keeps its series: the start time is renewed
  and the count is from nought. Within one start time a cumulative value
  never falls.
- **Histograms that multiply.** A service has 4 to 39 routes, each with one
  method and up to five statuses, so a pod of a busy service has about a
  hundred histogram series. A series first appears with its first request, so
  rare ones are born long after their pod.
- **Exponential histograms.** One series for each of a service's one to four
  destinations, at a scale of 2 to 5 that the destination keeps, up to 64
  buckets. Empty buckets at either end are left out, so the offset and the
  length change as a series fills. No negative values, no zero count.
- **The delta sum.** A point is the messages taken since the last export, and
  none is sent when none were taken.
- **Resources.** A node's has 7 attributes, a pod's 6 or 7, a container's 9
  or 10, an application's 14, with `service.name` on applications only. The
  widest series has 19 attributes: an application's resource and the five of
  a request histogram.

## Arrival

The requests are written in the order they are sent, which is not the order
of their points' times.

- A node agent sends one request a scrape: the node's resource, each of its
  pods' and each of their containers'. A cluster agent sends its share of the
  deployments and restart counts. A gateway sends, once a minute, what the
  SDKs of its pods exported in that minute.
- A request is sent 0.3 to 2.8 s after its points' time (a gateway's, after
  the end of its minute). One in a hundred fails first and is sent again 5 to
  90 s later, behind newer ones.
- Every collector is cut off from the store now and then: twice a day for one
  to ten minutes and once in two days for 25 to 50 minutes, on average. It
  keeps what it has and sends it all when the outage ends, oldest first.
- **No point is sent twice in this version.** A sender's retry here delays a
  request and never repeats it, and the manifest counts the points of one
  series at one time: none.

The shares are measured when a corpus is made and are in its manifest. In the
sample 1.5% of the points are sent more than five minutes after their time,
0.44% more than half an hour after, the latest 50 minutes after, and 2.4%
are more than a minute older than the newest point sent before them.

## The sizes

| | `sample` | `1b` | `10b` |
|---|---|---|---|
| span | 9 hours | 7 days | 14 days |
| `fleet` | 1.0 | 0.71 | 3.4 |
| deployments | 390 | 276 | 1,326 |
| nodes ever | 160 | 250 | 1,912 |
| pods ever | 7,974 | 92,165 | 721,216 |
| points | 81,810,532 | 1,004,992,911 | 10,086,793,150 |
| OTLP requests | 173,277 | 2,297,264 | 22,004,975 |
| series alive in an hour | 119,339 to 127,436 | 76,300 to 87,229 | 392,935 to 421,910 |
| series ever seen | 218,631 | 1,636,986 | 14,163,659 |
| uncompressed OTLP | 26.87 GB, 328 bytes a point | 322.26 GB, 321 bytes a point | 3,287.86 GB, 326 bytes a point |
| request files, zstd | 2.86 GB | 34.60 GB | 368.97 GB |
| Parquet | 1.80 GB | 21.53 GB | 225.71 GB |

Every figure is counted from the corpus and is in its manifest:
`sample/manifest.json`, `records/hard-metrics-1b.manifest.json` and
`records/hard-metrics-10b.manifest.json`. A GB is 10^9 bytes.

## What makes it hard

Counted from the corpora:

- **Series die.** Of the 218,631 series seen in the sample's nine hours,
  107,250 are not alive at its end. In its week `1b` has about 81,000 series
  alive in an hour and 1,636,986 ever seen, so one in twenty of the series a
  store has met is alive in any hour; `10b` in its two weeks has about
  405,000 alive and 14,163,659 ever seen, one in thirty-five. A corpus of a
  fixed set of series has every series alive all the time.
- **Series are wide.** Up to 19 attributes, 14 of them the resource's,
  repeated in every request. Three attributes are whole numbers and one is an
  array.
- **Histograms.** 41% of the sample's points are explicit histograms of 15
  buckets and 2.9% are exponential histograms of up to 64, and 54% of the
  series ever seen are histogram series.
- **Counters begin again.** The sample's containers begin again about 940
  times, and the question about a crash-looping deployment meets 116 resets
  of its counters in six hours.
- **Arrival is out of order**, by minutes for whole collectors at a time.
- **Kinds are mixed**: gauges, sums that rise, sums that may fall, a delta
  sum, both kinds of histogram; whole numbers and doubles.

## The files

`gen.py generate` writes a corpus in shards, each a window of sending time
(half an hour in `sample` and `1b`, five minutes in `10b`), made
independently and in parallel. A shard is two files of the same points.

`requests-NNNNN.otlp`: OTLP `ExportMetricsServiceRequest` bodies in the order
they are sent. A 16-byte header (`SIGLAKE2`, a byte 2 for zstd, seven zero
bytes), then for each request three little-endian 32-bit numbers (the
compressed length, the data points, the uncompressed length) and the
zstd-compressed protobuf. It is the file Siglake's loader replays. Any other
sender posts each body to an OTLP/HTTP metrics endpoint with
`content-type: application/x-protobuf` and `content-encoding: zstd`, in the
file's order. `gen.py payload` puts the shards' requests in one file.

`points-NNNNN.parquet`: a row a data point, Zstandard level 3, Parquet 2.6.
`arrival` (the request's place in the order of sending), `sent_ns`, `time_ns`,
`start_ns`, `metric`, `kind`, `temporality`, `monotonic`, the identifying
attributes as columns (`cluster`, `namespace`, `node`, `node_uid`, `pod`,
`pod_uid`, `container`, `workload`, `workload_kind`, `deployment_uid`,
`direction`, `cpu_mode`, `cpu_logical`, `device`, `method`, `route`, `status`,
`server_address`, `destination`), the values (`value_int`, `value_double`,
`count`, `sum`, `bucket_counts`, `scale`, `positive_offset`,
`positive_counts`), and `series`, a number that stands for the series. The
attributes that are the same for every point of a metric or follow from the
others (an image's name, the SDK's language, `url.scheme`) are in the
requests and not in the Parquet: the Parquet is for counting the truth, and
is narrower than what a store is sent.

`manifest.json`, written last by `gen.py finish`: the preset and seed, the
libraries, the SHA-256 of the generator and of every file, the
points and requests, the uncompressed OTLP bytes, the points by metric and by
kind, the fleet, the series ever seen, those not alive at the end, the series
alive in each hour, the widest histograms, the arrival shares, and `picks`:
the instant, pod, namespace and services the questions ask about, chosen by
rule from the corpus.

## What the manifest proves, and what it does not

- **The same recipe gives the same bytes.** All randomness is a hash of the
  seed and of what a number belongs to, so a shard does not depend on the
  others or on how many processes run.
- **On every machine.** IEEE 754 says to the last bit what adding,
  subtracting, multiplying, dividing and a square root give, and says no
  such thing of a sine, a logarithm, an exponential or a power. The
  generator calls no library for those and no library's random
  distribution: its daily wave is a polynomial, its logarithm and
  exponential are series added up in a fixed order, its random numbers are
  whole-number arithmetic, its bell curve is twelve of them added, and sums
  of products are added one term at a time. The sample was made on arm64 (an `m9gd.4xlarge`) and on x86-64 (an
  `m8id.4xlarge`): all 40 files, zstd request files and Parquet included,
  were the same bytes, and so were the two manifests.
  `sample/manifest.json` has the files' hashes. `finish` has since been
  changed to count the sets of attributes a part at a time, which `10b`
  needed; the manifest here is the changed generator's, made on arm64 only,
  and differs from the two that were compared in the generator's hash
  alone. The bytes do depend on the versions in `requirements.txt`: the
  Zstandard in the request files and Arrow's Parquet writer.
- **The truth's floating-point figures are not the same bytes from run to
  run.** DuckDB adds doubles in the order its threads finish. Two countings
  of the sample's truth differed in three answers by at most 7 parts in
  10^16; whole numbers and text were the same. The tolerance of 1e-9 is for
  that.
- **The requests and the Parquet hold the same points.** `gen.py verify`
  decodes a shard's requests with the official OpenTelemetry protobuf
  classes, not with the generator's own encoder, and compares every point
  with the Parquet rows: metric, kind, times, identifying attributes and
  values. Two shards of the sample were checked so, 4,505,943 and 100,755
  points, one for one.
- **`series` stands for the attributes.** `finish` fails unless the number
  of distinct `series`, the number of distinct sets of identifying
  attributes and the number of distinct pairs of the two are one number,
  and unless no series has two points at one time.
- It does not prove that the fleet is like any real one.

## The questions

Eighteen, in the families metrics are asked in. Each has its SQL for Siglake
1.0.0 (a row a data point, attributes in maps), for DuckDB over the Parquet,
which is the truth's, for ClickHouse behind the OpenTelemetry Collector's
exporter (a table a kind of metric, attributes in maps of text) and for
DuckDB as a store. Grafana Mimir is asked in PromQL, the one metrics language
the questions have been put in so far, by the rules under
[A store asked in PromQL](#a-store-asked-in-promql).
`python questions.py sql --manifest M` prints every form.

| id | family | what is asked | compared |
|---|---|---|---|
| m00 | everything that was sent | every point in the table, by kind | exact |
| m01 | newest value of a gauge | one pod's CPU in use at an instant | exact |
| m02 | newest value of a gauge | each pod's newest memory, summed over a namespace | exact |
| m03 | a counter's rate, with resets | CPU seconds of a crash-looping deployment's containers in each five minutes of six hours, and how often a counter began again | 1e-9; resets exact |
| m04 | a counter's rate, with resets | bytes received and sent by a namespace's pods in each hour of a day | exact |
| m05 | the top at an instant | the ten pods of a cluster with the most memory | exact, in order |
| m06 | a histogram's counts | a service's requests in a day by route and bucket | exact |
| m07 | a quantile from a histogram | the 95th percentile by route over a day | 1e-9; bucket exact |
| m08 | a quantile from an exponential histogram | the 99th percentile of a service's calls to one address over an hour | bucket exact; bound 1e-9 |
| m09 | how many series were alive | series with a point in one hour, by metric | exact |
| m10 | how many series were alive | series ever seen in the whole span, by kind | exact |
| m11 | an average over the whole span | average pod CPU by cluster for each day (each hour in the sample) | 1e-9; points exact |
| m12 | a selection by a pattern | pods and most memory of the deployments whose name matches a regular expression | exact |
| m13 | a ratio of two metrics | CPU for each GiB of memory, by pod | 1e-9 |
| m14 | a ratio of two metrics | requests and those with a status of 500 or more, by route | exact |
| m15 | what was absent | pods that reported in the ten minutes to an instant and not in the ten after | exact |
| m16 | a sum of deltas | messages taken from each queue in each hour | exact |
| m17 | two metrics at an instant | deployments with fewer pods available than desired | exact |

**What a store is given.** A store under test is sent the OTLP requests, by
its own way in for OTLP, and nothing else. The Parquet beside them is for
counting the truth: its `series` column is the generator's own knowledge of
which points belong together, which OTLP does not carry, and no store is
handed it. A store that keeps a number for a series makes that number itself
from what it is sent, inside the time its load is measured by. Where a store
keeps none, a question about series is asked of it by the attributes that
make a series, as `questions.py` does for Siglake.

DuckDB itself has no OTLP receiver. A community extension,
[`otlp`](https://duckdb.org/community_extensions/extensions/otlp), adds one;
it was not used or tried here. Where DuckDB is run as a store it is given the
Parquet without that column and without the two that say how a point was
sent, and its record says that its load is not an ingest of OTLP and what its
table lacks that the requests have.

**A store that keeps less than it was sent.** The tables that the
OpenTelemetry Collector's exporter makes in ClickHouse keep a point's time and
its start time to the second. The rules are stated again for it, in
`questions.py`: a range after *a* and up to *b* is asked as from the second
*a* up to but not the second *b*, which holds the same points but those that
fall on a whole second at either end; and a time it answers with is a second.
A question whose answer is a point's own time (m01, m15) is put to it as to
the others and judged as the others are, and what it answers cannot be the
truth's. That verdict stands. Beside it a record of ClickHouse keeps a second
one for these two, which changes nothing of the first: whether the answer is
the truth's with its times cut down to the whole second
(`engines/clickhouse/to_the_second.py`). Its values of gauges and sums are
all floating point, exact for whole numbers below 2^53, and are asked back as
whole numbers where the truth has whole numbers.

<a id="a-store-asked-in-promql"></a>
**A store asked in PromQL.** Grafana Mimir takes the OTLP requests at its own
endpoint and is asked through its Prometheus API
(`engines/mimir/mimir_promql.py`). The rules, stated again for it:

- A question is one request, an instant query or a range query whose steps
  are the question's windows. The engine computes the answer. What is done
  with its reply is only to lay it out as the truth's rows: a series of the
  reply is a number in a row, its labels say which row and which column, a
  step gives a row's window, and a time in seconds is written in nanoseconds.
  Nothing is added up, compared, sorted or left out outside the engine.
- Each question's text says, in its first line of comment, how PromQL says
  it: *exactly*; *with a difference*, which the text names; or *cannot be
  said*. A question whose answer would have to be worked out from the
  engine's reply cannot be said. It is not asked, has no time, and is not
  right.
- A question said with a difference is judged as every other: right where
  its answer is the truth's in every request, wrong where it is not. The
  difference is kept beside the verdict and changes nothing of it.
- Mimir, as it was run here, keeps a sample for a point, at the point's time
  to the millisecond, and not a cumulative point's start time. Its
  experimental setting for start times
  (`-distributor.otel-created-timestamp-zero-ingestion-enabled`) was tried
  on a small corpus and not used. PromQL over what it keeps sees that a counter began again only where its value falls. The
  truth's two rules for an increase go by the start time (below), so a
  question about counters is the truth's only where no counter of its series
  began again and passed its old value between two reports. The truth is not
  changed for it: what was counted is a real quantity, and the start time is
  part of what a store is sent.
- A histogram of the corpus is seventeen series in Mimir, one for the count
  up to each bound, a sum and a count, and an exponential histogram is one
  series of native histograms. Mimir's series do not say a metric's kind: a
  question by kind names the metrics of each kind.

**Comparing.** Rows are matched by their key columns, or by their order where
the order is the answer. Whole numbers and text must be equal. Numbers an
engine adds up or divides in floating point may differ by 1e-9 of the larger.
Numbers only carried from a point to the answer must be equal.

**Increases.** Cumulative points become increases by one of two rules, the
same in every engine and written out in `questions.py`. *Pairs*: a series'
points in time order; a point adds its value less the one before it when the
two have the same start time, and its whole value when its start time is
newer. *Lives*: a life is a series and a start time; the increase over a
range is the largest value in the range less the largest in the five minutes
before it, or less nothing where the life has no point there. Neither rule
extrapolates, so counts of requests come out as whole numbers and are
compared exactly.

**Quantiles.** For the explicit histogram the estimator is stated and done in
SQL: the rank 0.95 of the count, placed in its bucket by a straight line
between the bucket's bounds, from nought in the first bucket and 10 s in the
last. The buckets' exact counts are a question of their own (m06), so an
engine whose arithmetic differs still has an answer that can be compared
exactly. For the exponential histogram the answer is the bucket the rank
falls in, a whole number, and its upper bound, 2^((bucket + 1) / 2^scale).

## Running it

```sh
python3.12 -m venv venv && venv/bin/pip install -r requirements.txt

venv/bin/python gen.py plan     --preset sample                 # what it will hold, in a second
venv/bin/python gen.py generate --preset sample --out OUT       # every processor unless --workers N
venv/bin/python gen.py finish   --preset sample --out OUT       # checks, then OUT/manifest.json
venv/bin/python gen.py verify   --preset sample --out OUT --shard 3
venv/bin/python gen.py payload  --preset sample --out OUT --file OUT/sample.zstd.otlp

venv/bin/python questions.py truth --manifest OUT/manifest.json --points OUT --out OUT/truth.json
```

`cmp OUT/manifest.json sample/manifest.json` then says whether the corpus is
the one the truth here is of.

Into Siglake, and asked of it:

```sh
siglake serve --sink LOCATION --wal-dir DIR --scratch-dir DIR --shape metrics &
siglake loadgen --payloads OUT/sample.zstd.otlp --connections 16 --wait-committed --wait-merged --shape metrics

siglake-query serve --metrics-table metrics=LOCATION &
venv/bin/python questions.py answers --manifest OUT/manifest.json --truth OUT/truth.json \
    --url http://127.0.0.1:7280 --table metrics --out RUN
venv/bin/python questions.py timed --manifest OUT/manifest.json --truth OUT/truth.json \
    --url http://127.0.0.1:7280 --table metrics --out RUN \
    --stop 'COMMAND that stops the reader and drops the page cache' \
    --start 'COMMAND that starts the reader again'
venv/bin/python questions.py record --manifest OUT/manifest.json --run RUN --load load.json \
    --table metrics --engine-name NAME --machine TYPE --region WHERE --source TEXT -o record.json
```

Into ClickHouse through the OpenTelemetry Collector, and asked of it; the
scripts say at their heads what they need and do:

```sh
engines/clickhouse/run.sh                                       # the server in Docker, its parts on S3, the exporter's tables
#   (CH_POLICY=default puts the tables on the machine's own disk instead, where ClickHouse puts them by default)
engines/clickhouse/load.sh OUT/sample.zstd.otlp POINTS RUN      # the collector, Siglake's loader as the sender, watch.py
venv/bin/python questions.py answers --engine clickhouse --manifest OUT/manifest.json --truth OUT/truth.json \
    --url http://127.0.0.1:8123 --out RUN
venv/bin/python questions.py timed --engine clickhouse --manifest OUT/manifest.json --truth OUT/truth.json \
    --url http://127.0.0.1:8123 --out RUN --stop engines/clickhouse/stop.sh --start engines/clickhouse/start.sh
```

Into Grafana Mimir at its own OTLP endpoint, and asked of it in PromQL; one
process with its blocks in S3, from its public image (`engines/mimir/NOTES.md`
has every setting that is not its default, with its reason):

```sh
MM_IMAGE=grafana/mimir@sha256:DIGEST MM_DIR=DIR MM_BACKEND=s3 MM_S3_BUCKET=BUCKET MM_S3_REGION=REGION MM_PREFIX=PREFIX \
    engines/mimir/run.sh                                                          # one process in Docker, its blocks under PREFIX
engines/mimir/load.sh OUT/sample.zstd.otlp OUT/manifest.json RUN                  # send.py as the sender, then flushed, uploaded, counted, at rest
python engines/mimir/count.py OUT/manifest.json --buckets                         # every metric's samples against the manifest's points
venv/bin/python questions.py answers --engine mimir --manifest OUT/manifest.json --truth OUT/truth.json \
    --url http://127.0.0.1:9009 --out RUN
venv/bin/python questions.py timed --engine mimir --manifest OUT/manifest.json --truth OUT/truth.json \
    --url http://127.0.0.1:9009 --out RUN --stop engines/mimir/stop.sh --start engines/mimir/start.sh
```

DuckDB, in an environment of its own (`engines/duckdb/requirements.txt`),
given the Parquet:

```sh
python engines/duckdb/serve.py load --points 'OUT/points-*.parquet' --to s3://BUCKET/PREFIX/points.parquet --out load.json
DUCKDB_TABLE=s3://BUCKET/PREFIX/points.parquet engines/duckdb/start.sh
venv/bin/python questions.py answers --engine duckdb --manifest OUT/manifest.json --truth OUT/truth.json \
    --url http://127.0.0.1:7281 --out RUN
venv/bin/python questions.py timed --engine duckdb --manifest OUT/manifest.json --truth OUT/truth.json \
    --url http://127.0.0.1:7281 --out RUN --stop engines/duckdb/stop.sh --start engines/duckdb/start.sh
```

`answers` asks every question once and compares. `timed` is the rule of the
Lake Trials hard test: for each question the reader is stopped, the page
cache dropped and a new reader started, then one cold request and five warm
ones; three rounds, the order turned from round to round; a request has 60
seconds; every answer is compared with the truth. `record` turns the run
into a record like those in `records/`; `load.json` is whatever the loader
and the store said of the load, and goes into the record whole.

A process holds up to 4.8 GB while it makes a shard, so on a machine of 16
processors and 61 GiB give `--workers 12`.

## The sample, end to end

The released programs of Siglake 1.0.0, with their own defaults, took the
sample's 173,277 requests and 81,810,532 points without an error, and
answered all eighteen questions as the truth has them, cold and warm. The
sample shows that the questions can be answered and the answers checked. Its
timings are not benchmark figures and are not given here.

## The full sizes

`1b` and `10b` were each made on the machine that ran the store, and their
request files and Parquet are kept so that another store can be sent the same
bytes. What Siglake 1.0.0 did with each (the load, what it stored, each
question cold and warm and whether its answer was the truth's, and what it
could not answer) is in `records/README.md`, with the files the figures are
read from, and so is what Siglake 1.0.1 did with the same requests two days
later, beside it. The `1b` has also been put to ClickHouse behind the OpenTelemetry
Collector, to DuckDB and to Grafana Mimir; their records are there too, each
with what in it is not the work Siglake's record is of. No timing is given in
this file.

## Not in this version

- Points sent twice.
- Summaries, exemplars, and exponential histograms with negative values or a
  zero count.
- Attributes that are doubles, booleans or bytes.
- Stores other than Siglake, ClickHouse behind the OpenTelemetry Collector,
  DuckDB over its Parquet and Grafana Mimir. Each needs the questions in its
  own dialect and its own way in for OTLP; a store that turns OTLP into
  another model (delta sums, start times, whole numbers, histograms as many
  series) needs the questions' rules stated again for it.
- A metrics language other than PromQL.
- ClickHouse, DuckDB and Grafana Mimir on `10b`; `records/README.md` says why.
