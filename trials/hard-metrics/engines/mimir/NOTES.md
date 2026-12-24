# Grafana Mimir on the hard metrics test: what was run, set and found

## The program

**The release.** Grafana Mimir 3.2.7, the open-source project's release
`mimir-3.2.7` of 30 November 2026
(`https://github.com/grafana/mimir/releases/tag/mimir-3.2.7`): on the day of
the run, 19 December 2026, the newest release of `grafana/mimir` not marked a
pre-release (`mimir-3.3.0-rc.0` of 8 December is one).

**The image.** The project's own public image on Docker Hub,
`grafana/mimir:3.2.7`, pulled on the test machine, linux/arm64, and run by its
digest:

    grafana/mimir@sha256:f040b3af6573f8f84403888ff121b45f0d981369622a5f93740d157367346fa6

It says of itself `Mimir, version 3.2.7 (branch: HEAD, revision: 8ee7c078)`,
built with go1.26.11. Its labels give the source as
`https://github.com/grafana/mimir/tree/main/cmd/mimir` and the revision as
`8ee7c078`; the tag `mimir-3.2.7` of that repository names the commit
`8ee7c07863ad0692dea3cc149d2a0d2279e5a330`. Docker Hub's page for the image
says "Where to get the source code: https://github.com/grafana/mimir".

**The licence.** The `LICENSE` of `grafana/mimir` at the tag `mimir-3.2.7`
(SHA-256 `0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0`)
is the GNU Affero General Public License, version 3, and `LICENSING.md` beside
it says "The default license for this project is AGPL-3.0-only". The program
was run unmodified, from that image.

Every setting used is one of that release, named below.

## How Mimir was run

One process on the one machine, the official image by its digest, in Docker on
the host's network (`run.sh`), as Mimir's "Get started" page runs it for one
process (its `demo.yaml`) with the blocks in S3 as "Configure Grafana Mimir
object storage backend" has them. All of its parts are in that process:
distributor, ingester, querier, query-frontend, query-scheduler,
store-gateway, compactor. `mimir.yaml` is the whole configuration; nothing is
given on the command line but the file. What `/config?mode=diff` then says is
not Mimir's default, and why:

| setting | default | here | why |
|---|---|---|---|
| `multitenancy_enabled` | true | false | one tenant (Mimir names it `anonymous`); the Get started page does the same |
| `usage_stats.enabled` | true | false | Mimir would report its use to Grafana Labs; nothing of this test is sent to anyone |
| `server.http_listen_port` | 8080 | 9009 | the Get started page's port |
| `common.storage.backend`, `.s3.endpoint`, `.s3.region`, `blocks_storage.s3.bucket_name`, `blocks_storage.storage_prefix` | filesystem | S3 in the machine's region, a prefix of this load's own | where the blocks are. No credentials are named: the machine's own are used |
| `blocks_storage.tsdb.dir`, `.bucket_store.sync_dir`, `compactor.data_dir`, `ruler_storage` (filesystem) | relative paths | under the one directory on the NVMe disk | one place on the machine for what Mimir keeps there |
| `distributor.ring`, `ingester.ring` (`instance_addr` 127.0.0.1), `ingester.ring.replication_factor` and `store_gateway.sharding_ring.replication_factor` 1 | 3 | 1 | there is one process: the Get started page's own lines |
| `limits.max_global_series_per_user` | 150000 | 0 (none) | a limit on the series a tenant has in the ingester's memory at once. The corpus has 1,636,986 series of its own, each histogram series is seventeen in Mimir, and the ingester held over a million at once while the sample was loaded. Not tried at the default |
| `limits.ingestion_rate`, `limits.ingestion_burst_size` | 10000 samples/s, 200000 | 1e9, 1e9 | the corpus is sent as fast as Mimir answers, which was some 800,000 samples a second on the sample, against a default of 10,000 a second for a tenant. Not tried at the default |
| `limits.out_of_order_time_window` | 0 | 1h | the corpus's points come up to 50 minutes and 2 seconds late, behind newer points of the same series. At the default Mimir answers 200 and drops them (63,605 samples of the smallest corpus, counted by `cortex_discarded_samples_total{reason="sample-out-of-order"}`) |
| `limits.otel_native_delta_ingestion` (experimental) | false | true | the corpus has a delta sum. At the default the request it comes in is answered 400 ("otlp parse error: invalid temporality and type combination for metric") and its delta points are dropped: "If disabled, delta metrics will be rejected" |
| `limits.promote_otel_resource_attributes` (experimental) | none | the corpus's 25 resource attributes, by name | see below: without it the corpus's series cannot be told apart |
| `server.grpc_server_max_recv_msg_size`, `ingester_client.grpc_client_config.max_send_msg_size` | 104857600 | 268435456 | the corpus's largest requests (up to 12,599 points, 5.4 MiB of OTLP) are each one message from the distributor to the ingester of over 100 MiB; at the default that request is answered 503 ("trying to send message larger than max (123244226 vs. 104857600)") however often it is sent |
| `limits.enabled_promql_extended_range_selectors` (experimental) | none | `anchored` | for asking only: the increase of a counter with no extrapolation. Nothing stored depends on it |

Left as they come, among much else: the lookback of five minutes, the 2 s the
distributor gives the ingester to take a request (`-distributor.remote-timeout`),
the limits on what a query may fetch (2,000,000 chunks) and how long it may
take (2 minutes), the query-frontend's sharding (16) and splitting, the
compactor's hour between runs and its 25 minutes' wait for a new block, the
15 minutes after which a new block is looked for, the 12 hours a replaced
block is kept. No cache but the process's own is configured (no memcached),
which is Mimir's default: the query-frontend's cache of results is off.

### The three experimental settings

Mimir's documentation marks three of the settings above experimental
("all features and flags that we don't consider production-ready"). Each is
here because the corpus cannot be held, or a question cannot be said, without
it; none was chosen by what it does to a timing.

**`-distributor.otel-native-delta-ingestion`.** The corpus has one delta sum
(`messaging.client.consumed.messages`, 11,739,401 points of the billion).
Without it, the test's smallest corpus (556,780 points in 2,515 requests) was
sent to a Mimir set up as the record's with this one setting at its default.
Every request that carries a delta point was answered 400, "otlp parse error:
invalid temporality and type combination for metric
\"messaging.client.consumed.messages\"": 360 requests, which carry 195,983
points. Of those Mimir kept every point but the delta sum's: counted
afterwards (`count.py`), every other metric had the corpus's count and the
delta sum had none of its 6,266 points. (Mimir's own counter of what it
discarded for this, `cortex_discarded_samples_total{reason="otlp_parse_error"}`,
said 720, which is not the number of points.) So a sender is told that 195,983
points were refused where 6,266 were dropped, and the metric that m16 asks of
is not there; the documentation says "If disabled, delta metrics will be
rejected". Mimir has no other way of
its own to take a delta: the setting is described as "storing the raw delta
sample values without converting them to cumulative values". Turning deltas
into cumulative sums before they reach Mimir is the work of another program,
an OpenTelemetry Collector in front of it, and this test sends a store the
corpus's requests at its own endpoint.

**`-distributor.otel-promote-resource-attributes`.** Without it, on the
smallest corpus: the points of different pods, containers and nodes fell into
the same series, because what tells them apart is in the resource
(`k8s.pod.uid`, `k8s.node.name` and the rest) and Mimir makes labels of a
resource only from its service name and instance (`job`, `instance`), which
these metrics' resources do not have. Mimir then dropped 235,415 samples that
had the time of a sample already in the series
(`cortex_discarded_samples_total{reason="sample_duplicate_timestamp"}`) inside
answers of 200, and nothing kept said which pod a sample was of. Mimir's way
as it comes is `target_info`: "Mimir stores additional OTel resource
attributes in a separate series called `target_info`, which you can query
using a join query or the Prometheus `info()` function", and that series is
joined by `job` and `instance`, so it cannot serve a resource that has
neither. The 25 names promoted are every resource attribute the corpus has;
none was picked for a question.

**`-query-frontend.enabled-promql-extended-range-selectors=anchored`.** For
asking only; nothing stored depends on it. PromQL's `increase` as it comes
"is extrapolated to cover the full time range as specified in the range vector
selector, so that it is possible to get a non-integer result even if a counter
increases only by integer increments". The test's increases are plain
differences of what was sent, whole numbers compared exactly, and `anchored`
is PromQL's way to that: "No extrapolation or interpolation is applied, so
this is useful to get the direct difference between sample values." This
release of Mimir has it behind the setting.
What it changes was measured on the billion: the five questions about counters
were asked once with the word `anchored` taken out and nothing else changed.
Then no row of m04 or of m14 is the truth's (m04's bytes come out 0.10% over
and are not whole numbers, m14's requests 0.37% over), 304 of m06's 555 rows
are not (0.42% over) where 19 are not with it, and none of m03's 72 windows
is where one is not with it. With `anchored`, m04 and m14 are the truth's.
PromQL has a way that is not experimental to a plain difference, `x - x
offset r`, and it is not used: it takes a counter that began again as a fall.

**Old samples.** The corpus's times are in the first week of November 2026 and
it was sent in December. Mimir took them: `-validation.past-grace-period` is 0
("0 to disable") as it comes, and a new ingester's TSDB begins where its first
samples are. What is refused is a sample older than the out-of-order window
behind the newest the tenant has sent, which is what the window is set for.

**Tried on a small corpus and not used:**
`-distributor.otel-created-timestamp-zero-ingestion-enabled` (experimental),
which writes a sample of nought at a point's start time. With it m03 was the
truth's on the sample, but Mimir wrote such samples for gauges and the delta
sum too and five other questions were then not (m00, m09, m11, m13, m16: more
samples than the corpus has points). It changes what is stored, so it is not
in the record.

## What Mimir's OTLP endpoint keeps of the corpus

Sent straight to `POST /otlp/v1/metrics`, protobuf with zstd bodies as the
corpus has them (its documentation names gzip; the changelog has "Distributor:
Support zstd decompression of OTLP messages", and it took them). Found on the
smallest corpus and counted on each:

- **Names.** A dot in a metric's or an attribute's name is an underscore
  (`k8s.pod.cpu.usage` is `k8s_pod_cpu_usage`). No suffix for the unit or
  `_total` is added (`-distributor.otel-metric-suffixes-enabled` is false as
  it comes).
- **Gauge, cumulative sum.** One float sample a point, at the point's time to
  the millisecond, which is all the corpus's times have. The start time is not
  kept, nor whether a sum is monotonic, nor its unit beyond Mimir's metadata.
  A whole number is a float, exact below 2^53.
- **Delta sum.** One float sample a point holding the delta as sent. Nothing
  in the series says it is a delta.
- **Histogram** (14 bounds). Seventeen series for one of the corpus's: fifteen
  `_bucket` series with `le` (each bound and `+Inf`), each holding the count
  up to its bound, and `_sum` and `_count`. So 5.69 samples a point over the
  corpus. Min and max are not sent by the corpus.
- **Exponential histogram.** One series of native histograms, a sample a
  point, with the point's scale and buckets (native histograms are taken by
  default in this release).
- **Resource attributes.** Not labels unless promoted. As it comes, Mimir makes
  `job` from `service.namespace`/`service.name` and `instance` from
  `service.instance.id`, and puts the rest in a series `target_info` for
  resources that have a `job` or an `instance`. The corpus's node, pod and
  container metrics have neither, so with nothing promoted the points of
  different pods fall into one series: on the smallest corpus 235,415 samples
  were dropped as `sample_duplicate_timestamp` and nothing said which pod a
  sample was of. With the 25 promoted, every series of the corpus is a series
  in Mimir (the counts below). An attribute that is a list
  (`container.image.tags`) is its JSON text (`["1.0.0"]`), and a
  whole-number attribute (`http.response.status_code`, `server.port`) is its
  digits as text.
- **What a 200 means.** That the request's samples are in the ingester's log
  on the machine's disk and in its memory. It does not mean each sample was
  kept: samples Mimir drops for being out of order or twice at a time are
  dropped inside a 200.

## The eighteen questions in PromQL

Each question is one request to Mimir's Prometheus API (`mimir_promql.py`
writes it; `questions.py` asks it as the engine `mimir`): an instant query,
or a range query whose steps are the question's windows. Mimir computes the
answer. What is done with its reply is only to lay it out as the truth's
rows: a series of the reply is a number in a row, its labels say which row
and which column, a step gives the row's window, and a time in seconds is
written in nanoseconds. Nothing is added up, compared, sorted or left out
outside Mimir, and a question whose answer would have to be worked out from
Mimir's reply is not asked.

**What Mimir was given and what it keeps, for the questions about counters.**
Every cumulative point of the corpus comes with its start time, as OTLP has
it, and the test's two rules for an increase go by it: a counter has begun
again when its start time is newer, whatever its value. As it was
run here Mimir keeps a float sample at the point's time and no start time.
PromQL over what is kept sees
that a counter began again only where a value is lower than the one before
it, which a counter that begins again often, and climbs past its last value
between two reports, does not show. That comes of what is kept and not of
the load: the samples Mimir holds are the corpus's, to the point (the
counts above), and no query over them can tell the two cases apart. Mimir's
own way to keep a start, a sample of nought written at the start time
(`-distributor.otel-created-timestamp-zero-ingestion-enabled`, experimental),
was tried on a small corpus and is not used: it wrote such samples for gauges
and for the delta sum as well, and five questions that are right without it
were then wrong.

What PromQL can say honestly from what is kept, it says:

- an increase is `increase(... anchored)`: the plain difference from the
  sample before the range (looked for in the five minutes before it, which is
  the rule's own five minutes) to the last in it, with a fall taken as a new
  beginning;
- a series with no sample in those five minutes is new in the range, and its
  first value is counted whole, as both rules count it:
  `first_over_time(x[r]) unless x offset r`.

So a question about counters is the truth's wherever no counter of its
series began again without its value falling, and is not where one did.

| | how it is said | |
|---|---|---|
| m00 | with a difference | its series do not say a metric's kind: the question names the metrics of each kind, and counts a histogram's points as the samples of its `_count` series |
| m01 | exactly | an instant query looks back five minutes (Mimir's default lookback), the question's five minutes; `timestamp()` gives the sample's time |
| m02 | exactly | `last_over_time(...[2m])`, counted and summed |
| m03 | with a difference | no start time (above); `resets` counts the falls of a value |
| m04 | with a difference | no start time (above) |
| m05 | exactly | `sort_desc(topk(10, last_over_time(...[1m])))`; the order of two pods with the same bytes is not PromQL's to say |
| m06 | with a difference | no start time (above); a bucket's own count is the count up to its bound less the count up to the bound below |
| m07 | with a difference | no start time (above); `histogram_quantile` places the rank by the same straight line |
| m08 | cannot be said | PromQL has no function that gives the bucket of a native histogram a rank falls in, that bucket's bound, or the histogram's scale: `histogram_quantile` "interpolates the quantile value within the bucket the quantile value falls into" |
| m09 | exactly | a series is a metric with all its labels, which are the point's attributes and the promoted resource attributes |
| m10 | with a difference | the series do not say a metric's kind, as m00 |
| m11 | exactly | the average of the points is `sum_over_time` over `count_over_time` |
| m12 | exactly | a PromQL pattern is matched against the whole value, as the question's `^` and `$` ask |
| m13 | exactly | |
| m14 | with a difference | no start time (above); a status of 500 or more is said as a pattern, the status being text in Mimir |
| m15 | exactly | by a longer way: the greatest of the times seen at each second of the ten minutes, `unless` the pod has a sample in the ten after |
| m16 | exactly | the delta sum's samples are the deltas as sent, summed with `sum_over_time` |
| m17 | exactly | |

A range query's steps are put a millisecond before each boundary, so that a
window is from its first instant up to but not its last, as the truth's are.
At a range's two ends this leaves one difference from the truth's rule, which
takes a range after its first instant and up to its last: a point on the
range's very first millisecond is in, and one on its very last is out (m03,
m04, m16). The corpus has no point there in these questions' ranges.

## What came out on the billion

The record is `records/hard-metrics-1b-mimir.json`, and `records/README.md`
has its figures beside the other stores'. Fourteen of the eighteen answers
were the truth's in every request. m08 cannot be said and was not asked. m03,
m06 and m07 are not the truth's, each for want of the start time:

- m03: one of the 72 windows differs, 4 new beginnings where the truth has 6
  and 510.7020 CPU seconds where it has 512.2728;
- m06: 19 of the 555 rows differ, none by more than 3 requests, 26 requests
  fewer in all of 4,780,193;
- m07: 15 of the 37 routes differ in their count of requests, 26 fewer in
  all; the bucket is the truth's for every route.

m04 and m14, said the same way, are the truth's on this corpus.

## When a table is at rest for a question

Found on the billion, and a rule for whoever takes the rounds again:

- Mimir's compactor merges the ingester's 2-hour blocks into blocks of 12 and
  of 24 hours and marks what it replaced for deletion. For 50 minutes after
  that mark the querier still asks for the replaced block beside its
  replacement (`-blocks-storage.bucket-store.ignore-deletion-marks-while-querying-delay`,
  50m as it comes and experimental: "This ensures queriers still query blocks
  that are meant to be deleted but do not have a replacement yet"), and the
  store-gateway serves it for an hour
  (`-blocks-storage.bucket-store.ignore-deletion-marks-delay`). Rounds begun
  40 minutes after the last compaction read replaced blocks beside the seven
  live ones in their first round, and m00's first request there had no answer
  within 60 s; the same request took 28 to 33 s once the 50 minutes were
  over. So the rounds are begun no sooner than 50 minutes after the last
  compaction, and the record's were begun 118 minutes after it.
- Whether a process read replaced blocks can be seen from Mimir itself:
  `cortex_bucket_store_series_blocks_queried` counts the blocks each call
  read by compaction level, and the counters begin again with each start.
  The record's rounds read the seven blocks and no other in every process.
- Every start of the process begins a compactor run at once. A process that
  is stopped and started while the compactor is at work does not come to
  rest as one left alone would, and the record gives no time until rest for
  that reason.
- The store-gateway keeps a block's index header in a file on the machine's
  disk, and at a start it opens again the headers that were in use before
  the stop (the changelog: "retain lazy-loaded index headers between restarts
  by eagerly loading them during startup"). A cold request therefore fetches
  from S3 the rest of a block's index and its chunks, not the headers.
- Mimir's API does not say what a request read from S3. Its counters of
  operations on the bucket and of bytes fetched are a process's, so they are
  read before each stop of the rounds, where a process answers one
  question's six requests.
