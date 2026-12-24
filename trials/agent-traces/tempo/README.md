# Grafana Tempo on the agent-trace test

Tempo is the open-source tracing backend of Grafana Labs. It is run here as
its documentation sets one process up, from the image its release
publishes, and asked the test's questions through its own HTTP API.

## What was run, and where it came from

- **The program**: Tempo 3.1.2, the newest stable release on the day of the
  run (tag `v3.1.2`, commit `91520114b4bf77bb168c53c2e9f02ec4f3462035`,
  published 10 December 2026:
  <https://github.com/grafana/tempo/releases/tag/v3.1.2>).
- **The image**: `grafana/tempo:3.1.2`, pulled from Docker Hub by digest,
  `grafana/tempo@sha256:9864b014568ad47fb5e8aab0a7b177c93fd4c0de73d80b2d7375a17cf0b0a731`
  (the arm64 image of that index is
  `sha256:89a68dff5668bf121531b0f6af3a5c55e5c3ebb6173ac366434709094cbe538d`).
  It is the image the open-source project publishes: its documentation
  lists `grafana/tempo` and `grafana/tempo-cli` among "the following images
  published to Docker Hub", and gives the way to check a digest against the
  project's build (`operations/verify-container-images.md`; that check was
  not made here). The running process says of itself, at
  `/api/status/buildinfo`, version `v3.1.2`, revision `91520114b`: the
  tag's commit.
- **The licence**: `LICENSE` at the tag is the GNU Affero General Public
  License, version 3; `LICENSING.md` beside it says "The default license
  for this project is AGPL-3.0-only", with Apache-2.0 for
  `operations/` and `pkg/tempopb`. No line of Tempo was changed: the image
  as published, and a configuration file.
- **The one other piece of Tempo's**: `grafana/tempo-cli:3.1.2`, from
  Docker Hub by digest
  (`sha256:900b98a247a8fa7792aef8e2accb41132f5e0ec714ef15492184212c6e3c3327`),
  the same release's command-line tool, used once to suggest the dedicated
  columns (below).
- **The documentation** quoted here is the release's own,
  `docs/sources/tempo` at the tag.

## How it was set up

One process on one machine (`-target=all`, which the documentation calls
monolithic mode), its blocks in S3 under one prefix, the machine's role for
the bucket. The requests of a tier go straight to Tempo's own OTLP receiver
over HTTP, nothing between.

The documentation says of this arrangement: "Monolithic mode is suitable
for getting started, development environments, and low to moderate trace
volumes where operational simplicity matters more than independent
scaling", and of the other, "This is the recommended mode for production."
Its sizing page gives a distributor "1 replica per every 10MB/s of received
traffic" and a live-store "1 replica per every 6-10MB/s of received
traffic". One process was run because the test is of one machine, as it is
for every engine here. A reader should hold both in mind with the figures:
this is not the arrangement Tempo's documentation recommends for a load of
this size, and no cache was run beside it ("you can use Memcached or Redis
for increased query performance"; neither was).

- `tempo.yaml`: the configuration. Every line that is not Tempo's default
  has its reason beside it.
- `tempo.sh`: the container (`run`, `start`, `stop`).
- `tempo_load.sh`, `tempo_watch.py`: a load, watched until Tempo is at
  rest, and what it left.
- `suggest-columns.txt`: where the dedicated columns of `tempo.yaml` come
  from.
- The questions as they are said to Tempo are in `../questions.py`
  (`tempo_questions`, `class Tempo`): `questions.py show --engine tempo`
  prints them.

## What is not Tempo's default, and why

Tempo's limits are set for traces of services: short attributes, traces of
a few megabytes, spans that arrive as they happen. A run of this corpus is
one trace whose model calls each carry the conversation so far in one
attribute: 111 kB at the median of a model call and 1.0 MB at most, 4.4 MB
a run at the median, and of the small tier's 17,810 runs 8,133 are over
5 MB, 2,314 over 15 MB, 47 over 60 MB, the largest 186 MB (the bytes of a
run's five long attributes together). On its defaults Tempo would cut every
attribute over 2,048 bytes and refuse the later spans of nearly half the
runs. The limits below are raised so that it keeps the corpus whole; none
is set for a question. The sentences are the documentation's at the release
(`docs/sources/tempo`).

| setting | default | here | why |
|---|---|---|---|
| `distributor.max_attribute_bytes` | 2048 | 0 | "Any key or value that exceeds this limit will be truncated before storing. Setting this parameter to '0' would disable this check against attribute size". Tempo's page on running out of memory says of this limit: "Very large attributes, 10KB or longer, can spike the memory usage of each component when they are encountered." The corpus is such attributes. |
| `overrides.defaults.global.max_bytes_per_trace` | 5 MB | 0 | "Maximum size of a single trace in bytes. A value of 0 disables the size check." "During ingestion, traces that exceed this threshold will be refused." The same page: "Start with a smaller trace size limit of 15MB, and increase it as needed", and "The largest recommended limit is 60MB." 47 runs of the small tier are larger than that; with any limit they would be cut, so there is none. (In the live-store of this release a span past the limit is dropped after its request was answered, and counted in `tempo_discarded_spans_total`: the load checks that count is nothing.) |
| `overrides.defaults.ingestion.rate_limit_bytes`, `burst_size_bytes` | 30 MB a second, 30 MB | 10 GB | Beyond them a request is refused, "RATE_LIMITED: ingestion rate limit (30000000 bytes) exceeded". The test sends as fast as it is answered; with these Tempo refuses nothing by rate and sets the pace by when it answers. |
| `live_store.max_live_traces_bytes` | 250 MB | 4 GB | "Maximum size of live traces in bytes." While the traces in the live-store's memory are more than this, requests wait. On the default the first 60,046 spans of the small tier went in at 25.8 MiB/s of OTLP, all of it this wait; at 4 GB the first 300,043 went in at 456.6 MiB/s with 22.8 GiB resident at most. It is the one setting here that is for the pace and not for keeping the corpus whole. |
| `live_store.wal.ingestion_time_range_slack`, `storage.trace.wal.ingestion_time_range_slack` | 2m | 8760h | By the source (`tempodb/wal`, `AdjustTimeRangeForSlack`), a span's times move its block's start and end only if they are within this of the moment it arrives; outside it the block is stamped with the arrival. The corpus's spans are of September 2026 and arrived in December: with the default every block would say December and no question of September would find it. |
| `block_retention` (the scheduler's and the worker's) | 336h | 8760h | Retention is by a block's end time, so a block of September is past 14 days when it arrives. |
| `query_frontend.search.max_duration`, `query_frontend.metrics.max_duration` | 168h, 24h | 8760h | "The maximum allowed time range for a search." The questions are of the whole corpus: 34 hours on the small tier, 270 on the large. |
| `server.http_server_read_timeout`, `http_server_write_timeout`, `querier.search.query_timeout`, `querier.trace_by_id.query_timeout` | 30s, 30s, 30s, 10s | 5m | The test gives a request 60 seconds by the asker's clock. With these it is that clock which ends a request, not a shorter one of the server's. |
| `server.grpc_server_max_recv_msg_size`, `grpc_server_max_send_msg_size`, `querier.frontend_worker.grpc_client_config.max_send_msg_size` | 16 MiB | 1 GiB | In one process too the querier hands what it read to the query frontend as a gRPC message, and a trace by its id is one message. On the defaults a run over 16 MiB was answered `500 response larger than the max (102768564 vs 16777216)`. These are the three the documentation's page for that error names. |
| `storage.trace.block.parquet_dedicated_columns` | fourteen attributes of Kubernetes and HTTP | sixteen attributes of this corpus | See the next section. |
| `usage_report.reporting_enabled` | true | false | The anonymous usage report is off, as the documentation shows how to turn it off. |

Left at their defaults, with what that meant: `max_traces_per_user`
(10,000 live traces; the most seen in the small tier's load was 674), the compaction settings, the
five-minute `blocklist_poll`, `complete_block_timeout`, every setting of
the query path but the ones above, and no cache.

## The dedicated columns

Tempo's blocks are Parquet. An attribute is an entry of a list of keys and
values unless it is given a column of its own, and "Reducing the generic
attribute key-value list size significantly improves query performance."
The documentation: "As a rule of thumb, good candidates for dedicated
attribute columns are attributes that contribute the most to the block
size, even if they aren't frequently queried", and "You can use the
`tempo-cli` tool to find good candidates". That tool was run on blocks of
this corpus written with the default columns, before any of the test's
questions was put to Tempo, and `tempo.yaml` has what it printed, none
added and none taken out. `suggest-columns.txt` is the command and its
whole output. The tool reads the blocks in the object store; it sees how
many bytes each attribute holds and nothing of what is asked.

A reader should know what the choice does, since the test's questions and
the corpus's bytes are of the same few attributes. The sixteen are: the
five long texts (`gen_ai.input.messages`, `gen_ai.output.messages`,
`gen_ai.tool.definitions`, `gen_ai.tool.call.arguments`,
`gen_ai.tool.call.result`), seven short strings (`gen_ai.operation.name`,
`gen_ai.request.model`, `gen_ai.tool.name`, `gen_ai.tool.type`,
`gen_ai.tool.call.id`, `gen_ai.conversation.id`, `gen_ai.agent.name`),
three integers (`agent_traces.input.characters`,
`agent_traces.output.characters`, `process.exit.code`) and the resource's
`service.instance.id`. A trace by its id reads every column of its spans.
Every other question that is said names `gen_ai.operation.name`, so each
reads a dedicated column; the questions by model, by tool and of the
character counts read others of them. `swe.repository` and `swe.resolved`,
which three questions name, are not among the sixteen and are read from the
generic list. With the default
columns, on the first 60,046 spans of the small tier, a count of tool calls
by tool took 2.2 s and looked through 627 MB; with the sixteen, 0.11 s and
0.5 MB.

The whole small tier was not measured with Tempo's default columns. One
load of it was begun so, with every other setting as above: 23 seconds in,
with 11.2 GiB of OTLP acknowledged (186,859 spans) and the first blocks
being completed, the machine's kernel ended Tempo for want of memory, at
60.8 GiB resident of the machine's 62. With the default `max_live_traces_bytes` as well, the
first 60,046 spans did go in with the default columns, at 18.4 GiB resident
at most; the same spans with the sixteen columns took 2.9 GiB. A load of
the tier on both defaults would have run some 80 minutes at the 25.8 MiB/s
measured on those spans, and was not made. The figures of the sample are
what there is of that arrangement.

## The load's words

- **Acknowledged**: Tempo answered the request. The spans are in the
  live-store's memory or its write-ahead log on the machine's disk. No
  block of them need be in the object store yet.
- **In store**: the live-store's last block of the load is in the object
  store, and it holds no trace in memory.
- **Committed**: Tempo counts every span when it is asked as a question is
  asked (`{ } | count_over_time()` over the tier's days). That needs more
  than the blocks being in the object store: "After the block is written,
  queriers won't discover it until their next polling cycle completes", and
  the cycle is `storage.trace.blocklist_poll`, five minutes by default. The
  documentation gives the setting and no advice to shorten it, so it is at
  its default, and the wait for it is inside the committed figure
  (`in_store_to_committed_seconds` in a record's load). In a Tempo set up
  for production the gap is covered for new spans by the live-stores
  ("Time ranges newer than query_backend_after will be searched in the
  live-stores only", 15 minutes); the spans of this corpus are months old
  when they arrive, so every question goes to the blocks in the object
  store and none is answered from a live-store. A record gives the rate
  until acknowledged and the rate until committed, as every record of a
  store that was sent the requests does, and the page's load rate is the
  committed one for each of them: Tempo's stands beside the others' by the
  same clock, and `committed_waited_for` in its load says how much of its
  time was this wait.
- **Settled**: no compaction job under way, no block outstanding for
  compaction and no job made through a quiet wait of 720 seconds, that wait
  included. The questions are asked after it.

Before any question the load checks Tempo's count of spans against the
manifest's, and its count of the runs' root spans against the manifest's
runs (each run is one trace with one `invoke_agent` span at its root), and
that Tempo's own counters of discarded spans and of cut attributes are
nothing.

## How the questions are said

Tempo has no SQL. A question is said through its HTTP API: a trace by its
id (`/api/v2/traces/<id>`), a TraceQL search (`/api/search`), or a TraceQL
metrics query (`/api/metrics/query`, `/api/metrics/query_range`). Tempo
works out every figure. The adapter in `questions.py` lays its replies out
as the truth's rows: it picks fields, names them as the truth does, writes
an id at its full length, and does three things that are differences from
a question said in one statement and are named in each record
(`asked.said`):

- **order**: where the answer is the whole of a set (every span of a run,
  every tool, every period and agent), Tempo returns it in no order the
  test asks for, and the adapter puts the rows in the truth's order. Where
  the answer is the first few by an order, the choosing is Tempo's
  (`most_recent`, `topk`), and the adapter only puts the rows Tempo chose
  in order.
- **calls**: where a row has two or three figures (failed calls beside all
  calls; calls, characters given and characters answered), each figure is a
  metrics query of its own. They are sent one after the other on the
  question's one clock, and the adapter sets them side by side by the
  labels Tempo gave them.
- **seconds**: TraceQL metrics give a duration in seconds, the truth has
  nanoseconds; the adapter multiplies.

A question whose answer the asker would have to work out from what Tempo
returns is not said. Fourteen are said. Three cannot be said in TraceQL, and
three were not asked because we did not find the form.

| | question | how | difference |
|---|---|---|---|
| A01 | trace_outline | the trace by its id | order |
| A02 | trace_whole | the trace by its id | order |
| A03 | trace_whole_long | the trace by its id | order |
| A04 | final_output | cannot be said in TraceQL | |
| A05 | latest_for_repository | search, `most_recent`, limit 20 | none; `most_recent` is a hint whose section of the documentation is headed "(experimental)" |
| A06 | latest_for_model | search, `most_recent`, limit 20 | the same |
| A07 | calls_by_tool | `count_over_time() by (tool)` | order |
| A08 | failures_by_tool | the same of failed calls, and of all | order, two calls |
| A09 | failures_by_period_and_agent | the same by agent, a step a period | order, two calls |
| A10 | call_length_p95_by_model | `count_over_time()` and `quantile_over_time(span:duration, .95)` by model | order, two calls, seconds; the quantile is worked out from a histogram of the durations in buckets of powers of two, between which it interpolates (`Log2Quantile` in the source), so it is near the truth's and not within the test's one part in a million |
| A11 | characters_by_model_and_period | `count_over_time()`, `sum_over_time()` of each count of characters, a step a period | order, three calls |
| A12 | resolved_by_agent_and_model | `count_over_time() by (agent, model)` of the runs, and of those resolved | order, two calls |
| A13–A15 | rare_word, common_word, phrase | not asked: we did not find the form, and TraceQL's parent operator appears to allow it | |
| A16 | latest_with_word | cannot be said in TraceQL | |
| A17 | many_tool_calls | `count_over_time() by (trace:id) \| topk(50)` | order of the fifty; `topk` has no second key, so which of the runs tied with the fiftieth it keeps is its own choice, which the question leaves open (the test's rule of first rows) |
| A18 | failed_then_tried_again | cannot be said in TraceQL | |
| A19 | longest_runs | `max_over_time(span:duration) by (trace:id, agent, model) \| topk(20)` | order of the twenty, seconds |
| A20 | largest_calls | `max_over_time(span.agent_traces.input.characters) by (trace:id, span:id, model) \| topk(20)` | order of the twenty |

A period of A09 and A11 is a step of the range query. Tempo names a step by
its end and counts into it the spans that began in the step before that
instant; the adapter writes the step that ends at the base plus n + 1
periods as period n.

### The six that were not asked, and the nearest thing that was sent

TraceQL is a language for finding traces and for metrics of spans. A04, A16
and A18 ask for something else: the last of a run's spans, an order of spans
across runs, the span that follows another. For A13 to A15 we did not find a
form, and there appears to be one. None of the nearest things below is an
answer to its question; none is judged and none is in a record's times. `questions.py ask --engine
tempo --nearest` sends them.

- **A04 final_output** (what the last model call of a run answered).
  TraceQL has no order among the spans of a trace and nothing that keeps
  the last of them. Nearest: the run by its id with a filter (`q`), which
  returns its model calls and no other span, each with what it answered
  and when it began. It lacks the choosing of the last.
- **A13 rare_word, A14 common_word, A15 phrase** (the model calls that hold
  a text, and the runs they belong to). Nearest: the count of the model
  calls, with the text as a regular expression on the two attributes
  (`=~ ".*text.*"`; TraceQL has no other test of a text within a text).
  It lacks the count of the runs. We did not find a form for that count when
  the test was run. TraceQL appears to have one: its parent operator `<`
  "looks for spans matching {condB} that are direct parent spans of a child
  matching {condA}"
  ([Tempo's documentation](https://grafana.com/docs/tempo/latest/traceql/construct-traceql-queries/)),
  every model call is a direct child of its run's root span, and a metrics
  function can end any query. So `{ a model call that holds the text } <
  { a run } | count_over_time()` appears to count the runs. That is to be run.
- **A16 latest_with_word** (the twenty latest model calls that hold the
  rare word). Nearest: a search with `most_recent` for the twenty runs that
  began latest among those with such a call, with some of those calls of
  each. It lacks the order of the calls themselves: "returns traces sorted
  by start time" is of when a run began, not of when its matching call did.
- **A18 failed_then_tried_again** (failed tool calls by tool, and those
  whose next call in the run is of the same tool). Nearest: the count of
  failed tool calls by tool, the question's first figure. It lacks the
  second: TraceQL relates two spans as parent and child, ancestor and
  descendant, or siblings, and has no relation of one span to the next by
  time.
