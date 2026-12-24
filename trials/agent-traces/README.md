# Agent traces

A test of how a telemetry store takes and answers the traces of coding
agents: long runs in which every call to the model carries the conversation
so far, so that a span is tens or hundreds of kilobytes and a run is
megabytes.

The runs are real: the trajectories of
[nvidia/Open-SWE-Traces](https://huggingface.co/datasets/nvidia/Open-SWE-Traces).
The corpus keeps them as lists of messages, not as telemetry, so a converter
here makes OpenTelemetry spans of them. What is the corpus's and what the
converter adds is said below, value by value: nothing the converter makes up
is to be read as measured.

**What has been run.** Two tiers of the corpus are made. Siglake 1.0.0 has
been loaded with both. Its record of the small tier is of the test's five
rounds; its record of the large tier is of one asking, not of the three
rounds, and says so. Siglake 1.0.1, with the programs its release page holds,
was run on both tiers by the test's rounds on 20 December 2026; its records
are named for the release, and 1.0.0's keep their names. ClickHouse
26.11 behind the OpenTelemetry Collector and DuckDB 2.0.1 over Parquet have
been run on both tiers by the test's rounds, five on the small and three on
the large. Grafana Tempo 3.1.2, one process from its open-source image, has
been run on both tiers by the test's rounds; it was asked
fourteen of the twenty questions. `records/`.

## The data

| | |
|---|---|
| corpus | `nvidia/Open-SWE-Traces`, revision `ff9795fd83e47a856aacbbe8c3775ba5ec3100c8` |
| licence | Creative Commons Attribution 4.0 International (CC BY 4.0), as its card says: "this dataset is governed by the Creative Commons Attribution 4.0 International License" |
| by | NVIDIA. Ahmad, Ludwig, Majumdar, Ginsburg: *OPEN-SWE-TRACES: Advancing Dual-Mode Multilingual Distillation for Software Engineering Agents*, Findings of EMNLP 2026, <https://aclanthology.org/2026.findings-emnlp.131/> |
| size | 484 Parquet files, 63.7 GB as stored |

The corpus is not kept in this repository: `fetch.py` takes it from the hub
at that revision and checks every file against the hub's SHA-256. What is
kept of it is in the truth files (`records/*.truth.json.gz`): beside counts,
times and ids, the answers hold names read from the corpus (models,
repositories, tools and agents), and no text of a prompt, a reply or a tool's
result, each of which an answer gives as its length and a hash. `../NOTICE`
says so with the corpus's licence.
Whoever runs the test fetches the data under its licence, and the card asks
each user to check the content and the licences that apply. Every row also
names the licence of the repository its task comes from (`license`: MIT for
562,457 runs, Apache-2.0 for 415,947, BSD-3-Clause for 138,278, BSD-2-Clause
for 22,263): the runs quote those repositories' files.

What the corpus holds, counted over all of it (`skeleton.py`,
`corpus_facts.py`):

| | |
|---|---|
| runs | 1,138,945, of 42,555 tasks in 3,789 repositories |
| by agent | mini-swe-agent 305,269 · OpenHands 282,631 · SWE-agent 281,206 · opencode 136,463 · Claude Code 133,376 |
| by model | Qwen3.8-Flash-Next 489,109 · Qwen3.8-27B 235,391 · Qwen3.6-27B 212,931 · MiniMax-M2.5 90,422 · Qwen3.5-122B-A10B 60,797 · DeepSeek-V4-Flash-0731 50,295 |
| by task set | nebius/SWE-rebench-V2 677,093 · AweAI-Team/Scale-SWE 461,852 |
| solved | 494,983 (43.5%); not solved 581,141; not judged 62,821 |
| messages | 129,286,898: a run has 99 at the median, 246 at the 95th percentile, 335 at the 99th, 1,141 at most |
| model calls | 62,299,639 (the assistant's messages) |
| tool calls | 65,576,151, of 19 tool names; a run has 50 at the median, 572 at most |
| text | 225 GB in all; a run has 165 kB at the median and 5.4 MB at most |

A row has the run's messages (role, content, the model's reasoning, its tool
calls with their arguments), the tool definitions, the task (repository,
language, category), the model and how it was set to reason, whether the
run solved the task, and how many files and lines the patches touch. It has
**no times, no token counts, no provider, and no mark of a tool call that
failed** beyond what the tool's own output says.

A second corpus is read and not loaded:
[Exgentic/agent-llm-traces](https://huggingface.co/datasets/Exgentic/agent-llm-traces)
at revision `70036b93a04e61b0ea2706a68b962f4f26774587` (CDLA-Permissive-2.0,
"Collected by Exgentic"): 38,052 spans of 1,781 sessions as an
OpenTelemetry exporter really sent them. It is the check of the converter's
shape. Its spans are model calls alone, each with `gen_ai.input.messages`,
`gen_ai.output.messages` and `gen_ai.tool.definitions` as JSON text; of the
36,271 calls that follow another in their session, 34,016 (93.8%) carry the
whole input of the call before and add to it. A call's input is 35 kB at
the median and 1.2 MB at most; the tool definitions are sent on every call.

## What a run becomes

One trace a run, named and attributed by OpenTelemetry's
[semantic conventions for generative AI](https://github.com/open-telemetry/semantic-conventions-genai)
(v0.1.0, in development):

```
invoke_agent <agent>          the run: INTERNAL, the root
  chat <model>                one for each message of the assistant: CLIENT
  execute_tool <tool>         one for each tool call: INTERNAL
```

The run's span is the in-process agent invocation that the conventions'
main branch describes (`gen_ai.invoke_agent.internal`, read at commit
`be91a29`); v0.1.0 has a page for the invocation of a remote agent alone.

| | from the corpus | added by the converter |
|---|---|---|
| trace id | the run's `trajectory_id`, a UUID, as 16 bytes | |
| span ids | | the first 8 bytes of SHA-256 of the run's id and the span's place in the run |
| resource | `service.name`: the agent · `service.instance.id`: the run's id | |
| every span | `gen_ai.operation.name`, `gen_ai.agent.name`, `gen_ai.conversation.id` (the run's id) | |
| run | `gen_ai.request.model`, `swe.instance.id`, `swe.repository`, `swe.repository.license`, `swe.language`, `swe.category`, `swe.task_set`, `swe.resolved` (1, 0 or -1), `swe.thinking`, `swe.reasoning_effort`, `swe.patch.files`, `swe.patch.lines`, `swe.reference_patch.files`, `swe.reference_patch.lines` | |
| model call | `gen_ai.request.model` · `gen_ai.input.messages`: the messages before this one · `gen_ai.output.messages`: this message, with its reasoning and tool calls · `gen_ai.tool.definitions` | `gen_ai.response.finish_reasons`: `tool_calls` where the message calls a tool, else `stop` · `agent_traces.input.characters`, `agent_traces.output.characters`: the lengths of the two as written |
| tool call | `gen_ai.tool.name`, `gen_ai.tool.call.id`, `gen_ai.tool.type`, `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result` | `process.exit.code`, and with a code that is not 0 the status `ERROR`, `error.type` = `exit_code` |
| times | | all of them: see below |

The messages are written as the conventions' JSON, `{"role", "parts"}` with
parts of the types `text`, `reasoning`, `tool_call` and
`tool_call_response`, as text in a string attribute: what the real exporter
above sends. A tool's result is the message that follows the call, the
calls of a message and their results taken in order (the corpus's results
carry no id; 869,141 calls, such as `submit` and `finish`, have none). The
patches' text is not sent: one patch of the corpus is 1.6 GB.

**A failed tool call** is one whose output says a code other than 0, in the
words of its agent: mini-swe-agent's `<returncode>` or `"returncode"`,
OpenHands' `[Command finished with exit code N]`, Claude Code's
`Exit code N`. SWE-agent and opencode say no code, so none of their calls is
marked failed: the count of failures is a count of what the corpus lets be
told, not of what went wrong.

**Left out, because the corpus does not have them**: token counts
(`gen_ai.usage.*`), the provider (`gen_ai.provider.name`, which the
conventions require), the response's model and id. No count of tokens is
estimated: in the real spans read above, the characters of a call's input
for each token the provider reported run from 0.12 to 5.28 (5th to 95th
percentile), so no rule would be honest. The two counts of characters stand
where a question would ask for tokens, under names of the converter's own.

**Times are made up, by a rule that gives the same times every run:**

- a run begins at 2026-09-01T00:00:00Z plus SHA-256 of `start <run id>`
  modulo the tier's span of time, which is its share of ninety days (see
  the tiers below; `--days` says another);
- a model call lasts (250 ms + 5 µs for each character of the conversation it
  is given + 3 ms for each character it answers) × a factor between 0.75 and
  1.25 taken from its span id;
- a tool call lasts (20 ms + 20 µs a character of its arguments + 50 µs a
  character of its result) × a factor between 0.5 and 2;
- the spans of a run follow one another 2 ms apart, the first 1 ms after the
  run begins, and the run's span ends with the last.

By that rule a run lasts 4.5 minutes at the median and 3.5 hours at most
(of the 142,442 runs of the large tier).
Requests hold the spans in the order they end, as an exporter would send
them.

## How much of the conversation a model call carries

The test sends the **whole** conversation on every call, as the real
exporter above does: `convert.py --carry whole`, an assistant's earlier
reasoning not sent back with it. The converter has the other ways as
options, and what each would weigh is here because the choice decides the
size of everything else:

- `whole`: every call has the whole conversation before it and the tool
  definitions. An assistant's reasoning is in the output of the call that
  made it and is not sent back (`whole+reasoning` sends it back).
- `new`: a call has only the messages since the call before, and the first
  call alone the tool definitions.
- `cut:N`: as `whole`, each text attribute cut to N characters, as an SDK's
  limit on the length of an attribute's value cuts it. What is cut is no
  longer whole JSON.

Measured on one run in 64 (`convert.py sizes`) and **reckoned** from it for
the corpus, agent by agent. Bytes are of OTLP protobuf before compression,
spans alone:

| carry | corpus, reckoned | a model call's span: median | p95 | p99 | largest in the sample |
|---|---|---|---|---|---|
| `whole` | 7,791 GiB (8.37 TB) | 111,178 | 304,212 | 433,628 | 1,029,113 |
| `whole+reasoning` | 10,094 GiB (10.84 TB) | 132,478 | 434,736 | 741,483 | 4,096,089 |
| `cut:131072` | 5,912 GiB (6.35 TB) | 111,178 | 143,949 | 155,156 | 284,809 |
| `cut:32768` | 2,397 GiB (2.57 TB) | 37,330 | 55,225 | 60,751 | 88,455 |
| `cut:8192` | 978 GiB (1.05 TB) | 13,094 | 19,970 | 25,063 | 27,731 |
| `new` | 433 GiB (0.46 TB) | 2,683 | 14,479 | 31,331 | 205,760 |

The corpus is 129,014,735 spans whichever way: 62,299,639 model calls,
65,576,151 tool calls and 1,138,945 runs. A tool call's span is 1,578 bytes at
the median and 112,241 at most in the sample; a run's is under 1 kB.

## The tiers

A tier is a part of the corpus, named by its share: `--select K/256` takes
the runs whose id's SHA-256 falls in K parts of 256, so a tier is the same
runs every time and the small tier lies within the large one.

**Time.** Every tier has the corpus's own density: its runs begin within its
share of the ninety days, so the same number of runs is under way at once in
each as in the whole corpus over ninety days (52 on average in both tiers),
and a store sees the runs' spans as interleaved as the corpus has them. The
span of time is the tier's share of ninety days.

| | 4/256 | 32/256 | the whole corpus |
|---|---|---|---|
| | made and run | made and run | defined, not run |
| runs | 17,810 | 142,442 | 1,138,945 |
| spans | 2,023,391 | 16,165,160 | 129,014,735 |
| of them model calls | 977,521 | 7,806,076 | 62,299,639 |
| tool calls | 1,028,060 | 8,216,642 | 65,576,151 |
| tool calls that say an exit code | 430,489 | 3,433,174 | |
| tool calls marked failed | 36,974 | 293,430 | |
| runs begin within | 1.40625 days (33 h 45 min) | 11.25 days | 90 days |
| first span begins, last ends (UTC) | 2026-09-01 00:00:01, 2026-09-02 10:15:02 | 2026-09-01 00:00:10, 2026-09-12 06:40:35 | |
| OTLP protobuf, before compression | 131,351,197,070 bytes (122.3 GiB) | 1,043,975,362,220 bytes (972.3 GiB) | about 7,780 GiB, reckoned |
| requests | 32,066 | 254,854 | about 2,040,000, reckoned |
| the request file (zstd) | 19,377,681,465 bytes (18.0 GiB) | 154,764,901,674 bytes (144.1 GiB) | about 1,150 GiB, reckoned |
| spans as Parquet (the truth's rendering) | 3,391,857,688 bytes (3.16 GiB) | 26,567,305,170 bytes (24.74 GiB) | about 200 GiB, reckoned |

The whole corpus is not run because of its size: 7.6 TiB of requests to
send, and for each engine as much to take. Its figures above that are
marked reckoned are eight times the large tier's, not counts.
`records/` has each tier's manifest: every file's size and SHA-256, and the
counts above.

## Requests

A request holds spans in the order they end (the end time, then the trace
id, then the span id), spans of one hour alone, and closes at 512 spans or
before its protobuf would pass 4 MiB (4,194,304 bytes), whichever comes
first. A span larger than that alone would be a request by itself; no tier
has one. 512 is the most spans an OpenTelemetry SDK's batch processor
exports at once unless set otherwise (`OTEL_BSP_MAX_EXPORT_BATCH_SIZE`), and
4 MiB is gRPC's own default for the largest message a receiver takes
(`GRPC_DEFAULT_MAX_RECV_MESSAGE_LENGTH`): with whole conversations on every
call it is the bytes that close a request, not the count. Each request is
compressed with zstd (level 3) and sent over HTTP.

What a receiver has to take, a request:

| | 4/256: median | p99 | largest | 32/256: median | p99 | largest |
|---|---|---|---|---|---|---|
| spans | 63 | 89 | 193 | 63 | 89 | 186 |
| bytes of protobuf | 4,121,526 | 4,193,654 | 4,194,304 | 4,121,133 | 4,193,682 | 4,194,304 |
| bytes as sent (zstd) | 606,746 | 742,711 | 817,642 | 609,539 | 741,431 | 831,118 |

The requests are 6.8 times smaller as sent than as protobuf in the small
tier and 6.7 times in the large.

## The questions

Twenty, in `questions.py`, each with its SQL for Siglake and the SQL DuckDB
answers it by from the converter's Parquet rendering of the same spans: the
truth. ClickHouse's SQL and DuckDB's as an engine under test are there too
(`questions.py show --engine`). The trace, the repository and the model a
question names are picked from the tier's spans by rule
(`questions.py parameters`); `records/` has each tier's parameters and
truth.

| family | question |
|---|---|
| a trace by its id | `trace_outline`: every span of a run, as a waterfall draws it · `trace_whole`: the same with all the spans carry · `trace_whole_long`: of the run at the 99th percentile of spans · `final_output`: what the run's last model call answered |
| the latest runs | `latest_for_repository`, `latest_for_model`: the twenty latest |
| counts and groupings | `calls_by_tool` · `failures_by_tool` · `failures_by_period_and_agent` · `call_length_p95_by_model` · `characters_by_model_and_period` · `resolved_by_agent_and_model` |
| a search in prompts and outputs | `rare_word` (`deadlock`), `common_word` (`Traceback`), `phrase` (`No such file or directory`): the model calls and runs that hold it · `latest_with_word`: the twenty latest calls with the rare word |
| the shape of a run | `many_tool_calls`: the fifty runs with the most · `failed_then_tried_again`: failed calls whose next call in the run is the same tool |
| the longest | `longest_runs` · `largest_calls`: the model calls given the most to read |

**What an engine may ask.** A question names fields of the OpenTelemetry
data model: a span's attribute `gen_ai.tool.name`, its status, its trace id.
An engine's SQL may ask a column of its own where that column is its
store's home for the very field the question names: a span's status, name,
kind, times and ids, and `service.name` where a store keeps it apart. It may
not ask a different field that happens to agree with the one named in this
corpus: a tool's name read out of the span's name (`execute_tool bash`) is
that, and so is a model's.

**Text.** A search is for the text as it is written, capitals and all,
anywhere in a call's input or output messages (`like '%...%'`). Those are
JSON, where a line's end is written `\n`: a search by words would take
`\nTraceback` for the word `nTraceback` and miss it.

**Time.** No question names a date. A period is a ninetieth of the span of
time a tier's runs begin in (a day of the whole corpus; 22.5 minutes of the
small tier, 3 hours of the large), counted from 2026-09-01T00:00:00Z, and
any window of time a question takes is a share of that span.

**Equal.** An answer has to be the truth's exactly, rows in the order asked
for. The one exception is the 95th percentile, a value between two
measurements that each side works out in its own arithmetic: equal to one
part in a million.

**First rows.** Seven questions order by a measure and keep the first rows
of that order: the last model call of a run (`final_output`), the twenty
latest (`latest_for_repository`, `latest_for_model`, `latest_with_word`),
the fifty runs with the most tool calls (`many_tool_calls`), the twenty
longest runs (`longest_runs`) and the twenty largest calls
(`largest_calls`). A question's words do not say which of several rows
equal in its measure are meant, nor in what order such rows come, and so
neither is asked: rows equal in the measure may come in any order, and
where more rows are tied with the last one kept than the cut has room for,
any of them are right. Nothing else is loosened. Every row returned has to
be a true row with all its figures, no row may come twice, and the measure's
values from first to last have to be the truth's. The seven are named in
`questions.py` (`FIRST_ROWS`) with their measures, and the judge takes no
other question so. For them the truth keeps, beside its own rows, the
measure of each and every row tied with the last (`<name>.tied.json`), so
that a tied row can be told from an invented one. An engine's own SQL may
still say a second key, as the truth's does to be the same each time it is
made.

## The load

A tier's request file is sent once over HTTP, on 16 connections, from the
machine the engine runs on. The record gives the spans and the MiB of
protobuf a second up to the last acknowledgement and up to the commit of
the last row, and the server's peak memory. The questions are asked of the
table once it is settled: the engine has nothing left to do to it. For
Siglake that is no merge under way or waiting and none begun through a
quiet wait of 180 seconds (`siglake_load.sh`); the server begins to merge a
table some 30 seconds after its rows stop arriving, so a table asked as
soon as its last row is committed is not the table an engine left to
itself serves. The record says how long settling took and what the table
then holds, data and index apart.

## ClickHouse and DuckDB

Each is run at its stable release on one machine of the kind Siglake's
record names, set up as this repository's hard log test sets it up
(`trials/hard`) where that test says anything and as the engine's own
documentation does where it does not. What is not alike between the three
is in each record's notes; the heads of it are here.

**ClickHouse** (`clickhouse/`). Its documentation's way for OpenTelemetry
data is the OpenTelemetry Collector with the collector's ClickHouse
exporter, and the table is the one that exporter makes (`otel_traces`, and
its lookup table of traces by id). So the tier's requests are sent to a
collector on the engine's machine, and the collector's queue and memory are
part of what is measured.

- The exporter's own statements are read back from the server and the
  tables made again with one setting added, `storage_policy = 's3_main'`:
  columns, indexes and marks are then objects in S3 with no cache of them
  on the machine's disk, as in the hard log test (but for one setting,
  which `storage_s3.xml` explains: objects are deleted one request each).
  The small files that say which object is which column of which part stay
  on the machine's disk: the bucket alone is not the table, as Siglake's is.
- Acknowledged is the collector's answer: the spans are in a queue in its
  memory and nowhere else. Committed is the table counting every span.
  Settled is no merge or mutation under way and the active parts unchanged
  through the quiet wait. The questions are asked later still, once the
  server has removed the parts its merges replaced and deleted their
  objects (`clickhouse_old_parts.sh`): until then it has work left. And
  left alone it merges parts again from time to time long after a load, so
  its merges are stopped while the questions are asked (`clickhouse.sh`):
  every round is then of one table.
- On the exporter's defaults (`collector.yaml`) the small tier did not go
  in cleanly: the table held more rows than the spans sent. The record is
  of `collector-long-spans.yaml`, which measures the exporter's queue and
  batches in bytes and gives an insert 60 seconds. That file says why, and
  the record keeps what the defaults did.
- The questions are asked with the settings the hard log test asks
  ClickHouse with: no cache of results or of what a condition matched, no
  statistics. A trace is found by its id through the exporter's lookup
  table, and the spans with one value of an attribute through the
  exporter's index of attributes, both the way the exporter's README asks.

**DuckDB** (`duckdb/`) is a library and itself has no OTLP receiver. A
community extension,
[`otlp`](https://duckdb.org/community_extensions/extensions/otlp), adds one;
it was not used or tried here. As in the hard
log test it is given Parquet, writes a sorted Parquet table to S3, and a
worker process of its own answers from that with no cache of the files on
the machine. What it is given is the converter's rendering of the spans,
the files the truth is counted from; what it writes has the columns of the
exporter's table, a span's own fields in columns and every attribute an
entry of one map of text, so that it and ClickHouse are asked of one shape.
A table with a column for each attribute, which the rendering itself is,
was not measured: it knows the questions' attributes in advance. Its load
figure is its own COPY from Parquet to Parquet. It is not a rate of taking
OTLP, and no MiB a second of protobuf is given for it.

Two things are not as the hard log test has them, because these spans are
long. One COPY of the whole tier, sorted, ran out of DuckDB's memory, so the
table is written a piece at a time: the spans of one service and one span
name (of a share of their time, where they hold over 8 GiB of text), each
piece sorted by time, the files numbered in the table's order.
And a row group has 2,048 rows where DuckDB's default is 122,880, at which
a row group of model calls can be over 10 GiB. `duckdb_load.py` says both.

**On the large tier** both were run as on the small, with no setting
changed. ClickHouse's S3 disk deleted one object a request from the
server's first start there (on the small tier that setting came after the
load), so replaced parts were removed while the load went on. DuckDB's
table took 153 pieces, cut the same way. Each engine's own count of the
requests S3 slowed is in its record: ClickHouse counts those answered 503
Slow Down; DuckDB's log of HTTP requests shows an attempt it had to make
again and keeps no status of it. A question that was not answered in 60
seconds, or that the engine ended with an error, stands in the record as
that, with no latency.

## Grafana Tempo

**Tempo** (`tempo/`) is run at its stable release, 3.1.2, from the image
the open-source project publishes, as one process (`-target=all`) on one
machine of the same kind, its blocks in S3, the tier's requests sent
straight to its own OTLP receiver. `tempo/README.md` says where every piece
came from, names every setting that is not Tempo's default with its reason
and the documentation's sentence, and says how each question is said. The
heads of it:

- Tempo's defaults are for the traces of services. They limit an attribute
  to 2,048 bytes and a trace to 5 MB, and this corpus is past both by its
  nature (a model call's messages are one attribute of 111 kB at the
  median; a run is one trace of megabytes), so those limits are off and a
  few others are raised with them. None is set for a question. Tempo's
  documentation recommends another arrangement than one process for a load
  of this size, and sizes a part of it for a fraction of what one process
  took here; the record says so beside its figures.
- Its blocks are Parquet, and which attributes have columns of their own
  is a setting. They are the sixteen that Tempo's own tool suggested from
  blocks of this corpus before any question was asked
  (`tempo/suggest-columns.txt`).
- Tempo has no SQL. A question is said through its HTTP API: a trace by its
  id, a TraceQL search, or TraceQL metrics queries, and an adapter in
  `questions.py` lays the replies out as the truth's rows and works nothing
  out. Fourteen of the twenty are said so. Three (A04, A16 and A18) cannot be
  said in TraceQL, which finds traces and makes metrics of spans and has no
  last span of a run, no order of spans across runs and no next span by time;
  they stand in the record as `not_said`, each with why and with the nearest
  thing TraceQL can say, which is noted and never judged. Three (A13 to A15,
  which count the runs that hold a text) were not asked: we did not find the
  form, and TraceQL's parent operator appears to allow it. They stand as
  `not_asked` and are to be run.
  The page shows the first three as "cannot be said": no wrong answer and no failure,
  and a state any engine's record may use for a question its language
  cannot say.
- Committed, for Tempo, is every span counted when asked as a question is
  asked. A block in the object store is answered from only once Tempo has
  next read its list of blocks, every five minutes by default, and that
  wait is in the figure. For spans that arrive as they happen Tempo covers
  the wait from its live-store; this corpus's spans are months old when
  they arrive. Its record gives the rate until acknowledged and the rate
  until committed, as the others' do, and says how long the wait was.

## How a question is timed

By the rule of this repository's hard log test (`questions.py timed`). For
each question the reader's process is stopped, the host's page cache
dropped, the reader started and ready; then one cold request and five warm
ones. Rounds follow one another with the questions' order turned from round
to round: five on the small tier, three on the large. A request has 60
seconds from when it is sent, by the asker's clock, which stops when the
reply's body has been read whole. Every answer of every round is compared
with the truth. A record gives the median of the cold requests and of the
warm ones, with the GETs and bytes the reader counted for them; a question
with any answer that is not the truth's has no latency in the record, and
one with no answer inside the 60 seconds is recorded as that.

## Records

`records/` holds, for each tier: the manifest of the made corpus, the
parameters and the truth, and for each engine run the record, every timed
request (`samples.jsonl.gz`) and the environment it ran in. Its README says
what each file is. No timing is repeated here.

## Running it

Python 3.9 or later with `huggingface_hub`, `pyarrow`, `duckdb`,
`zstandard` and `opentelemetry-proto`. The corpus needs 64 GB of disk; the
large tier about 250 GB more while it is made.

```bash
# 1. The corpus, at the revision above, each file checked against the hub.
python3 fetch.py --dataset nvidia/Open-SWE-Traces --revision ff9795fd83e47a856aacbbe8c3775ba5ec3100c8 --out corpus

# 2. Its facts: sizes and counts without the text, then the tables above.
python3 skeleton.py --corpus corpus --out skeleton
python3 corpus_facts.py --skeleton skeleton --json corpus_facts.json

# 3. What each way of carrying the conversation weighs, on one run in 64.
python3 convert.py sizes --corpus corpus --select 4/256 --out sizes.json

# 4. A tier: spans as Parquet (the truth's rendering), requests in the order the spans end, the manifest.
python3 convert.py spans --corpus corpus --select 4/256 --carry whole --out tier/spans
python3 convert.py requests --spans tier/spans --out tier/requests.payload
python3 convert.py manifest --spans tier/spans --requests tier/requests.payload --corpus corpus --out tier/manifest.json

# 5. The truth.
python3 questions.py parameters --spans tier/spans --out tier/parameters.json
python3 questions.py truth --spans tier/spans --parameters tier/parameters.json --out tier/truth
python3 questions.py show --parameters tier/parameters.json    # every question's SQL, both sides

# 6. Siglake: a server on its defaults, the requests sent, the server left up until the table is settled.
export SIGLAKE=/path/to/siglake SIGLAKE_QUERY=/path/to/siglake-query
#    1.0.1 starts its reader as `siglake query`: export READER_COMMAND="/path/to/siglake query" for it.
./siglake_load.sh LABEL tier/requests.payload s3://BUCKET/PREFIX/traces work

# 7. The questions, timed, and the record.
python3 questions.py timed --url http://127.0.0.1:7280 --parameters tier/parameters.json --truth tier/truth --out work/timed \
    --rounds 5 --stop "./siglake_reader.sh stop work" --start "./siglake_reader.sh start s3://BUCKET/PREFIX/traces work" --pid-file work/reader.pid
python3 questions.py record --run work/timed --load work/LABEL.load.json --manifest tier/manifest.json \
    --engine-name "Siglake 1.0.0" --machine MACHINE --tier 4/256 --source "..." -o record.json

# 8. ClickHouse: the release's image under docker, the collector before it, the requests sent, the server left up
#    until the table is settled and then until its old parts are gone. ENDPOINT is https://BUCKET.s3.REGION.amazonaws.com/PREFIX/
export OTELCOL=/path/to/otelcol-contrib SIGLAKE=/path/to/siglake COLLECTOR_CONFIG=$PWD/clickhouse/collector-long-spans.yaml
./clickhouse/clickhouse_load.sh LABEL tier/requests.payload ENDPOINT work
./clickhouse/clickhouse_old_parts.sh LABEL ENDPOINT work
python3 questions.py timed --engine clickhouse --url http://127.0.0.1:8123 --parameters tier/parameters.json --truth tier/truth --out work/timed \
    --rounds 5 --stop "./clickhouse/clickhouse.sh stop LABEL" --start "./clickhouse/clickhouse.sh start LABEL"

# 9. DuckDB (Python 3.11 or later): its table written from the spans' Parquet, then its worker asked.
python3 -m pip install --require-hashes -r duckdb/requirements.txt
python3 duckdb/duckdb_load.py --spans tier/spans --to s3://BUCKET/PREFIX/traces --work work --out work/load.json
python3 questions.py timed --engine duckdb --url http://127.0.0.1:7281 --parameters tier/parameters.json --truth tier/truth --out work/timed \
    --rounds 5 --stop "./duckdb/duckdb_reader.sh stop work" --start "./duckdb/duckdb_reader.sh start s3://BUCKET/PREFIX/traces work" --pid-file work/reader.pid
```

Tempo (`tempo/README.md`), with docker and the machine's role for the
bucket:

```bash
export SIGLAKE=/path/to/siglake
./tempo/tempo_load.sh LABEL tier/requests.payload s3://BUCKET/PREFIX work tier/parameters.json
python3 questions.py timed --engine tempo --url http://127.0.0.1:3200 --parameters tier/parameters.json --truth tier/truth --out work/timed \
    --rounds 5 --stop "./tempo/tempo.sh stop LABEL" --start "./tempo/tempo.sh start LABEL work/tempo.pid" --pid-file work/tempo.pid
python3 questions.py ask --engine tempo --nearest --url http://127.0.0.1:3200 --parameters tier/parameters.json --out work/nearest.jsonl
```

The converter gives the same spans and the same requests every run:
nothing in it is drawn at random or taken from the clock. `spans` writes the
runs in slices of the days they begin in (`--slice-days`, one day), and
`requests` works through a slice at a time, so that it keeps on the disk
beside its file only about a slice of the spans once more: for the large
tier some 90 GiB.
