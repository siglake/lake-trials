#!/usr/bin/env python3
"""The questions of the agent-trace test, their truth, and asking them.

    questions.py parameters --spans DIR --out FILE
    questions.py truth      --spans DIR --parameters FILE --out DIR [--tied]
    questions.py ask        --url http://HOST:7280 --parameters FILE --truth DIR --out FILE [--rounds N] [--label L]
                            [--restart "COMMAND"] [--only NAME,NAME] [--engine E] [--nearest]
    questions.py timed      --url http://HOST:7280 --parameters FILE --truth DIR --out DIR --stop "COMMAND" --start "COMMAND"
                            [--pid-file FILE] [--rounds 3] [--warm 5] [--deadline 60] [--only NAME,NAME] [--engine E]
    questions.py record     --run DIR --load FILE [--manifest FILE] [--setup FILE] [--again DIR] --engine-name E --machine M --tier T
                            --source S [--note N] -o FILE
    questions.py show       --parameters FILE [--engine E]

The spans are convert.py's Parquet rendering: `truth` answers every question
from it with DuckDB, `ask` puts the same question to a Siglake reader whose
table `traces` was loaded from the requests made of those spans, and says
for each whether the answer is the truth's. With --restart the command is
run before each question, to start the reader afresh: the first of a
question's askings is then cold and the others warm.

A question's trace, repository and model are picked from the spans by the
rules of `parameters`, so the same questions stand on a sample and on the
whole corpus. The words searched are written here.

Seven questions keep the first rows by a measure (FIRST_ROWS): the latest,
the most, the longest. Their words do not say which of several rows equal in
the measure are meant, so rows equal in it may come in any order and any of
those tied with the last row kept are right. For them `truth` writes, beside
a question's own rows, NAME.tied.json: the measure of each row and every row
tied with the last. `truth --tied` writes only those files beside a truth
already made, and checks them against it.

`timed` asks by the rule of this repository's hard log test: before each
question the reader is stopped (--stop), the host's page cache dropped (with
sudo) and the reader started (--start) and ready; then one cold request and
--warm warm ones; --rounds rounds, the questions' order turned from round to
round. A request has 60 seconds from when it is sent, by the asker's clock,
which stops when the reply's body has been read whole. Every answer of every
round is compared with the truth. Each request is a line of
DIR/samples.jsonl; `record` makes the record of them: medians of the cold
and of the warm requests, the reads the reader counted for them, and no
latency for a question that was not answered right every time. An asking
outside the test's rule says so in its record: `--rounds 1 --warm 0` is one
asking, and --deadline another time than the 60 seconds; `record --again
DIR` sets such a second asking beside each question's own outcome, never in
its place.

--engine says whose SQL is asked and how: siglake (the default), clickhouse
(the table the OpenTelemetry Collector's ClickHouse exporter makes, asked
over ClickHouse's HTTP interface) or duckdb (Parquet files of the same
columns, asked through duckdb/duckdb_worker.py). Each engine's SQL is below,
written under the README's rule of what an engine may ask. tempo is Grafana
Tempo, which has no SQL: a question is its calls of Tempo's HTTP API, and
six of the twenty are not asked of it: three TraceQL cannot say, and three
whose form was not found (tempo_questions, class Tempo; `ask --nearest` sends
the nearest thing that was found for those six).

Needs duckdb (parameters, truth); the others need nothing but Python.
"""
import argparse
import base64
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

# A word few runs hold, a word most hold, and a phrase.
RARE_WORD = "deadlock"
COMMON_WORD = "Traceback"
PHRASE = "No such file or directory"

CHAT = "span_attributes['gen_ai.operation.name'] = 'chat'"
TOOL = "span_attributes['gen_ai.operation.name'] = 'execute_tool'"
RUN = "span_attributes['gen_ai.operation.name'] = 'invoke_agent'"
MODEL = "span_attributes['gen_ai.request.model']"
TOOL_NAME = "span_attributes['gen_ai.tool.name']"
INPUT = "span_attributes['gen_ai.input.messages']"
OUTPUT = "span_attributes['gen_ai.output.messages']"


def held(text):
    """Where a model call's prompt or output holds the text, for each side."""
    return (
        "({i} like '%{t}%' or {o} like '%{t}%')".format(i=INPUT, o=OUTPUT, t=text),
        "(contains(input_messages, '{t}') or contains(output_messages, '{t}'))".format(t=text),
    )


def questions():
    """name, family, what is asked, Siglake's SQL, DuckDB's SQL over the spans."""
    rare, common, phrase = held(RARE_WORD), held(COMMON_WORD), held(PHRASE)
    return [
        ("trace_outline", "a trace by its id", "Every span of one run, as a waterfall draws it",
         "select encode(span_id, 'hex') as span_id, encode(parent_span_id, 'hex') as parent_span_id, span_name, timestamp_ns, duration_ns, status_code "
         "from traces where trace_id = X'{trace}' order by timestamp_ns, span_id",
         "select span_id, parent_span_id, name as span_name, start_us * 1000 as timestamp_ns, (end_us - start_us) * 1000 as duration_ns, status_code "
         "from spans where trace_id = '{trace}' order by start_us, span_id"),
        ("trace_whole", "a trace by its id", "Every span of one run with all it carries",
         "select encode(span_id, 'hex') as span_id, span_name, span_attributes, span_attributes_int "
         "from traces where trace_id = X'{trace}' order by timestamp_ns, span_id",
         "select span_id, name as span_name, input_messages, output_messages, tool_definitions, tool_arguments, tool_result, input_characters "
         "from spans where trace_id = '{trace}' order by start_us, span_id"),
        ("trace_whole_long", "a trace by its id", "The same of a long run: the one at the 99th percentile of spans",
         "select encode(span_id, 'hex') as span_id, span_name, span_attributes, span_attributes_int "
         "from traces where trace_id = X'{long_trace}' order by timestamp_ns, span_id",
         "select span_id, name as span_name, input_messages, output_messages, tool_definitions, tool_arguments, tool_result, input_characters "
         "from spans where trace_id = '{long_trace}' order by start_us, span_id"),
        ("final_output", "a trace by its id", "What the last model call of one run answered",
         "select encode(span_id, 'hex') as span_id, " + OUTPUT + " as output_messages "
         "from traces where trace_id = X'{trace}' and " + CHAT + " order by timestamp_ns desc limit 1",
         "select span_id, output_messages from spans where trace_id = '{trace}' and operation = 'chat' order by start_us desc limit 1"),
        ("latest_for_repository", "the latest runs", "The twenty latest runs on one repository",
         "select encode(trace_id, 'hex') as trace_id, timestamp_ns, duration_ns, " + MODEL + " as model, span_attributes_int['swe.resolved'] as resolved "
         "from traces where " + RUN + " and span_attributes['swe.repository'] = '{repository}' order by timestamp_ns desc, trace_id limit 20",
         "select trace_id, start_us * 1000 as timestamp_ns, (end_us - start_us) * 1000 as duration_ns, model, resolved "
         "from spans where operation = 'invoke_agent' and repository = '{repository}' order by start_us desc, trace_id limit 20"),
        ("latest_for_model", "the latest runs", "The twenty latest runs of one model",
         "select encode(trace_id, 'hex') as trace_id, timestamp_ns, service_name, span_attributes['swe.repository'] as repository, span_attributes_int['swe.resolved'] as resolved "
         "from traces where " + RUN + " and " + MODEL + " = '{model}' order by timestamp_ns desc, trace_id limit 20",
         "select trace_id, start_us * 1000 as timestamp_ns, service_name, repository, resolved "
         "from spans where operation = 'invoke_agent' and model = '{model}' order by start_us desc, trace_id limit 20"),
        ("calls_by_tool", "counts and groupings", "Tool calls by tool",
         "select " + TOOL_NAME + " as tool, count(*) as calls from traces where " + TOOL + " group by 1 order by 2 desc, 1",
         "select tool_name as tool, count(*) as calls from spans where operation = 'execute_tool' group by 1 order by 2 desc, 1"),
        ("failures_by_tool", "counts and groupings", "Failed tool calls by tool, beside all its calls",
         "select " + TOOL_NAME + " as tool, count(*) filter (where status_code = 2) as failed, count(*) as calls "
         "from traces where " + TOOL + " group by 1 order by 2 desc, 1",
         "select tool_name as tool, count(*) filter (where status_code = 2) as failed, count(*) as calls "
         "from spans where operation = 'execute_tool' group by 1 order by 2 desc, 1"),
        ("failures_by_period_and_agent", "counts and groupings", "Failed tool calls by period and agent, a period being a ninetieth of the span of time",
         "select (timestamp_ns - {base_ns}) / {period_ns} as period, service_name, count(*) filter (where status_code = 2) as failed, count(*) as calls "
         "from traces where " + TOOL + " group by 1, 2 order by 1, 2",
         "select (start_us * 1000 - {base_ns}) // {period_ns} as period, service_name, count(*) filter (where status_code = 2) as failed, count(*) as calls "
         "from spans where operation = 'execute_tool' group by 1, 2 order by 1, 2"),
        ("call_length_p95_by_model", "counts and groupings", "How long a model call takes at the 95th percentile, by model",
         "select " + MODEL + " as model, count(*) as calls, percentile_cont(0.95) within group (order by duration_ns) as p95_ns "
         "from traces where " + CHAT + " group by 1 order by 1",
         "select model, count(*) as calls, quantile_cont((end_us - start_us) * 1000, 0.95) as p95_ns "
         "from spans where operation = 'chat' group by 1 order by 1"),
        ("characters_by_model_and_period", "counts and groupings", "What the models were given and answered, in characters, by model and period",
         "select (timestamp_ns - {base_ns}) / {period_ns} as period, " + MODEL + " as model, count(*) as calls, "
         "sum(span_attributes_int['agent_traces.input.characters']) as input_characters, sum(span_attributes_int['agent_traces.output.characters']) as output_characters "
         "from traces where " + CHAT + " group by 1, 2 order by 1, 2",
         "select (start_us * 1000 - {base_ns}) // {period_ns} as period, model, count(*) as calls, "
         "sum(input_characters) as input_characters, sum(output_characters) as output_characters "
         "from spans where operation = 'chat' group by 1, 2 order by 1, 2"),
        ("resolved_by_agent_and_model", "counts and groupings", "Runs and the runs that solved their task, by agent and model",
         "select service_name, " + MODEL + " as model, count(*) as runs, count(*) filter (where span_attributes_int['swe.resolved'] = 1) as resolved "
         "from traces where " + RUN + " group by 1, 2 order by 1, 2",
         "select service_name, model, count(*) as runs, count(*) filter (where resolved = 1) as resolved "
         "from spans where operation = 'invoke_agent' group by 1, 2 order by 1, 2"),
        ("rare_word", "a search in prompts and outputs", "Model calls and runs that hold a rare word: " + RARE_WORD,
         "select count(*) as calls, count(distinct trace_id) as runs from traces where " + CHAT + " and " + rare[0],
         "select count(*) as calls, count(distinct trace_id) as runs from spans where operation = 'chat' and " + rare[1]),
        ("common_word", "a search in prompts and outputs", "Model calls and runs that hold a common word: " + COMMON_WORD,
         "select count(*) as calls, count(distinct trace_id) as runs from traces where " + CHAT + " and " + common[0],
         "select count(*) as calls, count(distinct trace_id) as runs from spans where operation = 'chat' and " + common[1]),
        ("phrase", "a search in prompts and outputs", "Model calls and runs that hold a phrase: " + PHRASE,
         "select count(*) as calls, count(distinct trace_id) as runs from traces where " + CHAT + " and " + phrase[0],
         "select count(*) as calls, count(distinct trace_id) as runs from spans where operation = 'chat' and " + phrase[1]),
        ("latest_with_word", "a search in prompts and outputs", "The twenty latest model calls that hold the rare word",
         "select encode(trace_id, 'hex') as trace_id, encode(span_id, 'hex') as span_id, timestamp_ns from traces where " + CHAT + " and " + rare[0] +
         " order by timestamp_ns desc, span_id limit 20",
         "select trace_id, span_id, start_us * 1000 as timestamp_ns from spans where operation = 'chat' and " + rare[1] + " order by start_us desc, span_id limit 20"),
        ("many_tool_calls", "the shape of a run", "The fifty runs with the most tool calls",
         "select encode(trace_id, 'hex') as trace_id, count(*) as calls from traces where " + TOOL + " group by trace_id order by 2 desc, 1 limit 50",
         "select trace_id, count(*) as calls from spans where operation = 'execute_tool' group by trace_id order by 2 desc, 1 limit 50"),
        ("failed_then_tried_again", "the shape of a run", "Failed tool calls by tool, and those whose next call in the run is the same tool",
         "with calls as (select " + TOOL_NAME + " as tool, status_code, lead(" + TOOL_NAME + ") over (partition by trace_id order by timestamp_ns, span_id) as next_tool "
         "from traces where " + TOOL + ") "
         "select tool, count(*) as failed, count(*) filter (where next_tool = tool) as tried_again from calls where status_code = 2 group by 1 order by 2 desc, 1",
         "with calls as (select tool_name as tool, status_code, lead(tool_name) over (partition by trace_id order by start_us, span_id) as next_tool "
         "from spans where operation = 'execute_tool') "
         "select tool, count(*) as failed, count(*) filter (where next_tool = tool) as tried_again from calls where status_code = 2 group by 1 order by 2 desc, 1"),
        ("longest_runs", "the longest", "The twenty runs that took longest",
         "select encode(trace_id, 'hex') as trace_id, service_name, " + MODEL + " as model, duration_ns from traces where " + RUN + " order by duration_ns desc, trace_id limit 20",
         "select trace_id, service_name, model, (end_us - start_us) * 1000 as duration_ns from spans where operation = 'invoke_agent' order by 4 desc, 1 limit 20"),
        ("largest_calls", "the longest", "The twenty model calls given the most to read",
         "select encode(trace_id, 'hex') as trace_id, encode(span_id, 'hex') as span_id, " + MODEL + " as model, span_attributes_int['agent_traces.input.characters'] as input_characters "
         "from traces where " + CHAT + " order by 4 desc, 2 limit 20",
         "select trace_id, span_id, model, input_characters from spans where operation = 'chat' order by 4 desc, 2 limit 20"),
    ]


# ClickHouse and DuckDB are asked of one shape: the columns of the table that the OpenTelemetry
# Collector's ClickHouse exporter makes (otel_traces), where every attribute of a span is an entry of
# the map SpanAttributes and its value is text, whatever its type was. A span's status is the column
# StatusCode ('Unset', 'Ok', 'Error'); the questions' 0, 1 and 2 are OpenTelemetry's numbers for them.
STATUS_NUMBER = {"clickhouse": "multiIf(StatusCode = 'Error', 2, StatusCode = 'Ok', 1, 0)",
                 "duckdb": "case StatusCode when 'Error' then 2 when 'Ok' then 1 else 0 end"}


def attribute(key):
    return "SpanAttributes['%s']" % key


def item(key, value):
    """ClickHouse: the spans whose attribute `key` is `value`, asked of the exporter's index of attributes.

    The exporter's table has the alias SpanAttributeItems, every attribute of a span as 'key=value', and a
    text index on it which its README gives for exact matches: has(SpanAttributeItems, 'key=value').
    SpanAttributes['key'] = 'value' names the same spans and reads the map of every span to find them."""
    return "has(SpanAttributeItems, '%s=%s')" % (key, value)


def clickhouse_questions():
    """The twenty for ClickHouse, of the exporter's tables in the database the request names.

    A trace is found by its id the way the exporter's README finds one: the span of time the trace
    lies in from otel_traces_trace_id_ts, then the spans of that time with that id. Where a question
    keeps the spans whose attribute has one value, that is asked by item(), again the README's way."""
    ns = "toUnixTimestamp64Nano(Timestamp)"
    model, tool = attribute("gen_ai.request.model"), attribute("gen_ai.tool.name")
    chat, call, run = (item("gen_ai.operation.name", operation) for operation in ("chat", "execute_tool", "invoke_agent"))
    held = lambda text: "(%s like '%%%s%%' or %s like '%%%s%%')" % (attribute("gen_ai.input.messages"), text, attribute("gen_ai.output.messages"), text)
    of = lambda trace: ("with '{%s}' as wanted, (select min(Start) from otel_traces_trace_id_ts where TraceId = wanted) as first_second, "
                        "(select max(End) + 1 from otel_traces_trace_id_ts where TraceId = wanted) as last_second " % trace)
    one_trace = "TraceId = wanted and Timestamp >= first_second and Timestamp <= last_second"
    period = "intDiv(%s - {base_ns}, {period_ns})" % ns
    characters = lambda which: "sum(toInt64(%s))" % attribute("agent_traces.%s.characters" % which)
    whole = "select SpanId as span_id, SpanName as span_name, SpanAttributes from otel_traces where " + one_trace + " order by Timestamp, SpanId"
    return {
        "trace_outline": of("trace") + "select SpanId as span_id, ParentSpanId as parent_span_id, SpanName as span_name, " + ns + " as timestamp_ns, "
                         "Duration as duration_ns, " + STATUS_NUMBER["clickhouse"] + " as status_code from otel_traces where " + one_trace + " order by Timestamp, SpanId",
        "trace_whole": of("trace") + whole,
        "trace_whole_long": of("long_trace") + whole,
        "final_output": of("trace") + "select SpanId as span_id, " + attribute("gen_ai.output.messages") + " as output_messages from otel_traces where " + one_trace +
                        " and " + chat + " order by Timestamp desc limit 1",
        "latest_for_repository": "select TraceId as trace_id, " + ns + " as timestamp_ns, Duration as duration_ns, " + model + " as model, "
                                 "toInt64OrNull(" + attribute("swe.resolved") + ") as resolved from otel_traces where " + run + " and " + item("swe.repository", "{repository}") +
                                 " order by Timestamp desc, TraceId limit 20",
        "latest_for_model": "select TraceId as trace_id, " + ns + " as timestamp_ns, ServiceName as service_name, " + attribute("swe.repository") + " as repository, "
                            "toInt64OrNull(" + attribute("swe.resolved") + ") as resolved from otel_traces where " + run + " and " + item("gen_ai.request.model", "{model}") +
                            " order by Timestamp desc, TraceId limit 20",
        "calls_by_tool": "select " + tool + " as tool, count() as calls from otel_traces where " + call + " group by tool order by calls desc, tool",
        "failures_by_tool": "select " + tool + " as tool, countIf(StatusCode = 'Error') as failed, count() as calls from otel_traces where " + call +
                            " group by tool order by failed desc, tool",
        "failures_by_period_and_agent": "select " + period + " as period, ServiceName as service_name, countIf(StatusCode = 'Error') as failed, count() as calls "
                                        "from otel_traces where " + call + " group by period, service_name order by period, service_name",
        "call_length_p95_by_model": "select " + model + " as model, count() as calls, quantileExactInclusive(0.95)(Duration) as p95_ns from otel_traces where " + chat +
                                    " group by model order by model",
        "characters_by_model_and_period": "select " + period + " as period, " + model + " as model, count() as calls, " + characters("input") + " as input_characters, " +
                                          characters("output") + " as output_characters from otel_traces where " + chat + " group by period, model order by period, model",
        "resolved_by_agent_and_model": "select ServiceName as service_name, " + model + " as model, count() as runs, countIf(" + attribute("swe.resolved") + " = '1') as resolved "
                                       "from otel_traces where " + run + " group by service_name, model order by service_name, model",
        "rare_word": "select count() as calls, uniqExact(TraceId) as runs from otel_traces where " + chat + " and " + held(RARE_WORD),
        "common_word": "select count() as calls, uniqExact(TraceId) as runs from otel_traces where " + chat + " and " + held(COMMON_WORD),
        "phrase": "select count() as calls, uniqExact(TraceId) as runs from otel_traces where " + chat + " and " + held(PHRASE),
        "latest_with_word": "select TraceId as trace_id, SpanId as span_id, " + ns + " as timestamp_ns from otel_traces where " + chat + " and " + held(RARE_WORD) +
                            " order by Timestamp desc, SpanId limit 20",
        "many_tool_calls": "select TraceId as trace_id, count() as calls from otel_traces where " + call + " group by TraceId order by calls desc, trace_id limit 50",
        "failed_then_tried_again": "with calls as (select " + tool + " as tool, StatusCode, leadInFrame(" + tool + ") over (partition by TraceId order by Timestamp, SpanId "
                                   "rows between unbounded preceding and unbounded following) as next_tool from otel_traces where " + call + ") "
                                   "select tool, count() as failed, countIf(next_tool = tool) as tried_again from calls where StatusCode = 'Error' group by tool order by failed desc, tool",
        "longest_runs": "select TraceId as trace_id, ServiceName as service_name, " + model + " as model, Duration as duration_ns from otel_traces where " + run +
                        " order by Duration desc, TraceId limit 20",
        "largest_calls": "select TraceId as trace_id, SpanId as span_id, " + model + " as model, toInt64(" + attribute("agent_traces.input.characters") + ") as input_characters "
                         "from otel_traces where " + chat + " order by input_characters desc, span_id limit 20",
    }


def duckdb_questions():
    """The twenty for DuckDB, of the view `traces` that duckdb/duckdb_worker.py lays over its Parquet files."""
    ns = "epoch_ns(Timestamp)"
    operation, model, tool = attribute("gen_ai.operation.name"), attribute("gen_ai.request.model"), attribute("gen_ai.tool.name")
    chat, call, run = operation + " = 'chat'", operation + " = 'execute_tool'", operation + " = 'invoke_agent'"
    held = lambda text: "(contains(%s, '%s') or contains(%s, '%s'))" % (attribute("gen_ai.input.messages"), text, attribute("gen_ai.output.messages"), text)
    period = "(%s - {base_ns}) // {period_ns}" % ns
    characters = lambda which: "sum(cast(%s as bigint))" % attribute("agent_traces.%s.characters" % which)
    whole = "select SpanId as span_id, SpanName as span_name, SpanAttributes from traces where TraceId = '{%s}' order by Timestamp, SpanId"
    return {
        "trace_outline": "select SpanId as span_id, ParentSpanId as parent_span_id, SpanName as span_name, " + ns + " as timestamp_ns, Duration as duration_ns, " +
                         STATUS_NUMBER["duckdb"] + " as status_code from traces where TraceId = '{trace}' order by Timestamp, SpanId",
        "trace_whole": whole % "trace",
        "trace_whole_long": whole % "long_trace",
        "final_output": "select SpanId as span_id, " + attribute("gen_ai.output.messages") + " as output_messages from traces where TraceId = '{trace}' and " + chat +
                        " order by Timestamp desc limit 1",
        "latest_for_repository": "select TraceId as trace_id, " + ns + " as timestamp_ns, Duration as duration_ns, " + model + " as model, "
                                 "cast(" + attribute("swe.resolved") + " as bigint) as resolved from traces where " + run + " and " + attribute("swe.repository") +
                                 " = '{repository}' order by Timestamp desc, TraceId limit 20",
        "latest_for_model": "select TraceId as trace_id, " + ns + " as timestamp_ns, ServiceName as service_name, " + attribute("swe.repository") + " as repository, "
                            "cast(" + attribute("swe.resolved") + " as bigint) as resolved from traces where " + run + " and " + model +
                            " = '{model}' order by Timestamp desc, TraceId limit 20",
        "calls_by_tool": "select " + tool + " as tool, count(*) as calls from traces where " + call + " group by 1 order by 2 desc, 1",
        "failures_by_tool": "select " + tool + " as tool, count(*) filter (where StatusCode = 'Error') as failed, count(*) as calls from traces where " + call +
                            " group by 1 order by 2 desc, 1",
        "failures_by_period_and_agent": "select " + period + " as period, ServiceName as service_name, count(*) filter (where StatusCode = 'Error') as failed, count(*) as calls "
                                        "from traces where " + call + " group by 1, 2 order by 1, 2",
        "call_length_p95_by_model": "select " + model + " as model, count(*) as calls, quantile_cont(Duration, 0.95) as p95_ns from traces where " + chat + " group by 1 order by 1",
        "characters_by_model_and_period": "select " + period + " as period, " + model + " as model, count(*) as calls, " + characters("input") + " as input_characters, " +
                                          characters("output") + " as output_characters from traces where " + chat + " group by 1, 2 order by 1, 2",
        "resolved_by_agent_and_model": "select ServiceName as service_name, " + model + " as model, count(*) as runs, count(*) filter (where " + attribute("swe.resolved") +
                                       " = '1') as resolved from traces where " + run + " group by 1, 2 order by 1, 2",
        "rare_word": "select count(*) as calls, count(distinct TraceId) as runs from traces where " + chat + " and " + held(RARE_WORD),
        "common_word": "select count(*) as calls, count(distinct TraceId) as runs from traces where " + chat + " and " + held(COMMON_WORD),
        "phrase": "select count(*) as calls, count(distinct TraceId) as runs from traces where " + chat + " and " + held(PHRASE),
        "latest_with_word": "select TraceId as trace_id, SpanId as span_id, " + ns + " as timestamp_ns from traces where " + chat + " and " + held(RARE_WORD) +
                            " order by Timestamp desc, SpanId limit 20",
        "many_tool_calls": "select TraceId as trace_id, count(*) as calls from traces where " + call + " group by TraceId order by 2 desc, 1 limit 50",
        "failed_then_tried_again": "with calls as (select " + tool + " as tool, StatusCode, lead(" + tool + ") over (partition by TraceId order by Timestamp, SpanId) as next_tool "
                                   "from traces where " + call + ") "
                                   "select tool, count(*) as failed, count(*) filter (where next_tool = tool) as tried_again from calls where StatusCode = 'Error' group by 1 order by 2 desc, 1",
        "longest_runs": "select TraceId as trace_id, ServiceName as service_name, " + model + " as model, Duration as duration_ns from traces where " + run +
                        " order by Duration desc, TraceId limit 20",
        "largest_calls": "select TraceId as trace_id, SpanId as span_id, " + model + " as model, cast(" + attribute("agent_traces.input.characters") + " as bigint) as input_characters "
                         "from traces where " + chat + " order by 4 desc, 2 limit 20",
    }


# Grafana Tempo has no SQL. A question is said to it through its HTTP API: a trace by its id
# (/api/v2/traces/<id>), a TraceQL search (/api/search), or a TraceQL metrics query (/api/metrics/query
# for one value a series, /api/metrics/query_range for a value a series and step). What is said is
# written down as the question's calls, in the order they are sent, and the name of the layout their
# replies are put in. Tempo works out every figure; the adapter (class Tempo) lays the replies out as
# the truth's rows and works out none. Three things it does are named, because they are differences
# from a question said in one statement:
#   order     where the answer is the whole of a set, the adapter puts its rows in the truth's order.
#             Where it is the first few by an order, the choosing is Tempo's (most_recent, topk) and
#             only the rows it chose are put in order
#   calls     where a row has two or three figures, each is a call of its own, sent one after the
#             other, and the adapter sets them side by side; the question's time is of all of them
#   seconds   Tempo's metrics give a duration in seconds: the adapter writes it in nanoseconds
# A question whose answer the asker would have to work out from what Tempo returns is not said:
# it cannot be said in TraceQL, which finds traces and makes metrics of spans. Each has why here.
TEMPO_NOT_SAID = {
    "final_output": "Cannot be said in TraceQL: it has no order among the spans of a trace and nothing that keeps the last of them. A trace by its id returns every "
                    "span, and with `q` every model call (\"A single TraceQL spanset filter [...] that returns only the matching spans\"); "
                    "taking the last would be the asker's work. The text itself comes back with trace_whole.",
    "latest_with_word": "Cannot be said in TraceQL: a search returns traces and, of each, some of its matching spans. With most_recent it \"returns traces sorted by start "
                        "time\": by when the trace began, not by when the matching span did, and nothing orders spans across traces.",
    "failed_then_tried_again": "Cannot be said in TraceQL: it relates two spans as parent and child, ancestor and descendant, or siblings (`>`, `<`, `>>`, `<<`, `~`). "
                               "It has no relation of one span to the next by time, so the tool call that follows a failed one cannot be named.",
}
# Three more were not asked, and TraceQL may well say them: no form was found when the test was run. They are to be run.
TEMPO_NOT_ASKED = dict.fromkeys(("rare_word", "common_word", "phrase"),
    "We did not find the form when the test was run, and TraceQL appears to have one. Its parent operator (`<`) \"looks for spans matching {condB} that are "
    "direct parent spans of a child matching {condA}\", a run is the parent of its model calls, and its metrics functions \"can be added as an operator at "
    "the end of any TraceQL query\": the runs would be counted by { a model call that holds the text } < { a run } | count_over_time(). That is to be run.")
# The nearest thing TraceQL can say to each of them, and what that lacks. These are notes: none is an
# answer to its question, none is judged, and none is in a record's times. `ask --engine tempo --nearest`
# sends them (tempo_nearest).
TEMPO_NEAREST = {
    "final_output": "The run by its id with a filter (`q`), which returns its model calls and no other span, each with what it answered "
                    "and when it began. It lacks the choosing of the last.",
    "rare_word": "The count of the model calls that hold the text (a regular expression, `.*text.*`, on the two attributes). It lacks the count of the runs.",
    "latest_with_word": "A search with most_recent for the twenty runs that began latest among those with a model call that holds the word, "
                        "with some of those calls of each (three, by default). It lacks the order of the calls themselves, across runs.",
    "failed_then_tried_again": "The count of failed tool calls by tool: the question's first figure. It lacks the second, the failed calls "
                               "whose next call in the run is of the same tool.",
}
TEMPO_NEAREST["common_word"] = TEMPO_NEAREST["phrase"] = TEMPO_NEAREST["rare_word"]
# How each of the fourteen is said, in words a record and the page carry beside its calls.
_ORDER = "The reply names its rows in no order, and the adapter puts them in the truth's."
_SPANS = "The reply is the run's spans, grouped by resource and scope; the adapter picks the truth's fields out of each and puts the spans in the truth's order."
_CALLS = ("Said in %s calls, one for each figure of a row, sent one after the other; the adapter sets their replies side by side, "
          "and the question's time is of the calls together.")
_SECONDS = "Tempo gives a duration in seconds, which the adapter writes as nanoseconds."
_LATEST = ("One search, as it is. `with (most_recent=true)` is the hint of the documentation's section \"Retrieve most recent results "
           "(experimental)\"; the adapter picks the fields out of the reply and changes nothing.")
_TOPK = "Each %s is a series, and topk keeps the %s with the greatest value; the adapter puts those rows in order."
TEMPO_SAID = {
    "trace_outline": _SPANS,
    "trace_whole": _SPANS,
    "trace_whole_long": _SPANS,
    "latest_for_repository": _LATEST,
    "latest_for_model": _LATEST,
    "calls_by_tool": _ORDER,
    "failures_by_tool": _CALLS % "two" + " " + _ORDER,
    "failures_by_period_and_agent": _CALLS % "two" + " " + _ORDER,
    "call_length_p95_by_model": _CALLS % "two" + " " + _ORDER + " " + _SECONDS + " quantile_over_time works the percentile out from a histogram of the durations "
                                "in buckets of powers of two, between which it interpolates (Log2Quantile in its source), and not from the durations themselves.",
    "characters_by_model_and_period": _CALLS % "three" + " " + _ORDER,
    "resolved_by_agent_and_model": _CALLS % "two" + " " + _ORDER,
    "many_tool_calls": _TOPK % ("run", "fifty") + " topk has no second key: which of the runs tied with the fiftieth it keeps is its own choice, "
                       "which the question leaves open (the test's rule of first rows).",
    "longest_runs": _TOPK % ("run", "twenty") + " " + _SECONDS,
    "largest_calls": _TOPK % ("model call", "twenty"),
}


def tempo_forms():
    """Each question as a page shows it for Tempo: its calls with the test's names in braces and how it is said, or why it was not asked and the nearest thing to it."""
    stand_in = {"trace": "{trace}", "long_trace": "{long_trace}", "repository": "{repository}", "model": "{model}", "base_ns": 0, "period_ns": 10**9, "days": 1}
    said = {name: json.loads(statement) for name, statement in tempo_questions(stand_in).items()}
    forms = {}
    for name, _, _, _, _ in questions():
        if name in TEMPO_NOT_ASKED:
            forms[name] = {"not_asked": TEMPO_NOT_ASKED[name], "note": "What was sent apart from the timed questions. " + TEMPO_NEAREST[name]}
            continue
        if name not in said:
            forms[name] = {"cannot_be_said": TEMPO_NOT_SAID[name], "note": "The nearest thing that can be said. " + TEMPO_NEAREST[name]}
            continue
        statement = said[name]
        calls = statement["calls"] if isinstance(statement, dict) and "calls" in statement else statement if isinstance(statement, list) else [statement]
        lines, times = [], False
        for call in calls:
            lines.append("GET " + call["get"])
            lines.extend("  %s = %s" % (key, call[key]) for key in ("q", "limit") if key in call)
            if "start" in call:
                times = True
                lines.append("  start = {start}, end = {end}" + (", step = {period}" if "step" in call else ""))
        note = TEMPO_SAID[name]
        if times:
            note += " {start} is the second the test counts its periods from, {end} a day past the end of the time the tier's runs begin in, rounded up to a whole period%s." % (
                ", and {period} a period in seconds" if any("step" in call for call in calls) else "")
        forms[name] = {"text": "\n".join(lines), "note": note}
    return forms


def tempo_questions(parameters):
    """The twenty for Tempo: each one's calls and the layout of their replies, as JSON, or None where it is not said."""
    first, step = parameters["base_ns"] // 10**9, parameters["period_ns"] // 10**9
    # The spans begin in the tier's days; a run goes on for hours after it began. The questions of the whole
    # corpus are asked of those days and one more, in whole periods.
    last = first + -(-(int(parameters["days"] * 86400) + 86400) // step) * step
    quoted = lambda value: '"%s"' % str(value).replace("\\", "\\\\").replace('"', '\\"')
    chat, call, run = ("span.gen_ai.operation.name = %s" % quoted(operation) for operation in ("chat", "execute_tool", "invoke_agent"))
    model, tool, agent = "span.gen_ai.request.model", "span.gen_ai.tool.name", "resource.service.name"
    by_id = lambda key: {"get": "/api/v2/traces/" + parameters[key]}
    search = lambda q: {"get": "/api/search", "q": q, "limit": 20, "start": first, "end": last}
    value = lambda q: {"get": "/api/metrics/query", "q": q, "start": first, "end": last}
    steps = lambda q: {"get": "/api/metrics/query_range", "q": q, "start": first, "end": last, "step": "%ds" % step}
    periods = {"base_ns": parameters["base_ns"], "period_ns": parameters["period_ns"]}
    said = {
        "trace_outline": {"calls": [by_id("trace")], "rows": "outline"},
        "trace_whole": {"calls": [by_id("trace")], "rows": "whole"},
        "trace_whole_long": {"calls": [by_id("long_trace")], "rows": "whole"},
        "latest_for_repository": {"calls": [search("{ %s && span.swe.repository = %s } | select(%s, span.swe.resolved) with (most_recent=true)"
                                                   % (run, quoted(parameters["repository"]), model))], "rows": "latest_for_repository"},
        "latest_for_model": {"calls": [search("{ %s && %s = %s } | select(%s, span.swe.repository, span.swe.resolved) with (most_recent=true)"
                                              % (run, model, quoted(parameters["model"]), agent))], "rows": "latest_for_model"},
        "calls_by_tool": {"calls": [value("{ %s } | count_over_time() by (%s)" % (call, tool))], "rows": "calls_by_tool"},
        "failures_by_tool": {"calls": [value("{ %s && span:status = error } | count_over_time() by (%s)" % (call, tool)),
                                       value("{ %s } | count_over_time() by (%s)" % (call, tool))], "rows": "failures_by_tool"},
        "failures_by_period_and_agent": dict(periods, calls=[steps("{ %s && span:status = error } | count_over_time() by (%s)" % (call, agent)),
                                                             steps("{ %s } | count_over_time() by (%s)" % (call, agent))], rows="failures_by_period_and_agent"),
        "call_length_p95_by_model": {"calls": [value("{ %s } | count_over_time() by (%s)" % (chat, model)),
                                               value("{ %s } | quantile_over_time(span:duration, .95) by (%s)" % (chat, model))], "rows": "call_length_p95_by_model"},
        "characters_by_model_and_period": dict(periods, calls=[steps("{ %s } | count_over_time() by (%s)" % (chat, model)),
                                                               steps("{ %s } | sum_over_time(span.agent_traces.input.characters) by (%s)" % (chat, model)),
                                                               steps("{ %s } | sum_over_time(span.agent_traces.output.characters) by (%s)" % (chat, model))],
                                               rows="characters_by_model_and_period"),
        "resolved_by_agent_and_model": {"calls": [value("{ %s } | count_over_time() by (%s, %s)" % (run, agent, model)),
                                                  value("{ %s && span.swe.resolved = 1 } | count_over_time() by (%s, %s)" % (run, agent, model))],
                                        "rows": "resolved_by_agent_and_model"},
        "many_tool_calls": {"calls": [value("{ %s } | count_over_time() by (trace:id) | topk(50)" % call)], "rows": "many_tool_calls"},
        "longest_runs": {"calls": [value("{ %s } | max_over_time(span:duration) by (trace:id, %s, %s) | topk(20)" % (run, agent, model))], "rows": "longest_runs"},
        "largest_calls": {"calls": [value("{ %s } | max_over_time(span.agent_traces.input.characters) by (trace:id, span:id, %s) | topk(20)" % (chat, model))],
                          "rows": "largest_calls"},
    }
    assert set(said) == set(TEMPO_SAID) and not set(said) & (set(TEMPO_NOT_SAID) | set(TEMPO_NOT_ASKED))
    return {name: json.dumps(statement) for name, statement in said.items()}


def tempo_nearest(parameters):
    """The nearest thing that was found for each question Tempo was not asked (TEMPO_NEAREST), as its calls. The replies are kept as they come."""
    first, step = parameters["base_ns"] // 10**9, parameters["period_ns"] // 10**9
    last = first + -(-(int(parameters["days"] * 86400) + 86400) // step) * step
    chat = 'span.gen_ai.operation.name = "chat"'
    holds = lambda text: '%s && (span.gen_ai.input.messages =~ ".*%s.*" || span.gen_ai.output.messages =~ ".*%s.*")' % (chat, text, text)
    value = lambda q: {"get": "/api/metrics/query", "q": q, "start": first, "end": last}
    near = {
        "final_output": {"get": "/api/v2/traces/" + parameters["trace"], "q": "{ %s }" % chat},
        "rare_word": value("{ %s } | count_over_time()" % holds(RARE_WORD)),
        "common_word": value("{ %s } | count_over_time()" % holds(COMMON_WORD)),
        "phrase": value("{ %s } | count_over_time()" % holds(PHRASE)),
        "latest_with_word": {"get": "/api/search", "q": "{ %s } with (most_recent=true)" % holds(RARE_WORD), "limit": 20, "start": first, "end": last},
        "failed_then_tried_again": value('{ span.gen_ai.operation.name = "execute_tool" && span:status = error } | count_over_time() by (span.gen_ai.tool.name)'),
    }
    assert set(near) == set(TEMPO_NOT_SAID) | set(TEMPO_NOT_ASKED)
    return {name: json.dumps({"calls": [call], "rows": "as_it_came"}) for name, call in near.items()}


ENGINES = ("siglake", "clickhouse", "duckdb", "tempo")

# The attributes of a span's own that the truth of a whole trace is compared by.
WHOLE = (("gen_ai.input.messages", "input_messages"), ("gen_ai.output.messages", "output_messages"), ("gen_ai.tool.definitions", "tool_definitions"),
         ("gen_ai.tool.call.arguments", "tool_arguments"), ("gen_ai.tool.call.result", "tool_result"))
# A percentile between two values is worked out by each side in its own arithmetic: the two are taken
# for the same when they differ by less than one part in a million.
APPROXIMATE = {"call_length_p95_by_model": ("p95_ns", 1e-6)}
# The questions that order by a measure and keep the first rows of that order: the measure, as DuckDB's
# SQL over the spans says it (greatest first in every one), and how many rows are kept. A question's
# words do not say which of several rows equal in its measure are meant, nor in what order such rows
# come. So rows equal in the measure may come in any order, and where more rows are tied with the last
# one kept than the cut has room for, any of them are right. Nothing else is loosened: every row
# returned has to be a true row with all its figures, none twice, and the measure's values from first
# to last the truth's. Only the questions named here are judged so; the judge infers none.
FIRST_ROWS = {"final_output": ("start_us", 1), "latest_for_repository": ("start_us", 20), "latest_for_model": ("start_us", 20),
              "latest_with_word": ("start_us", 20), "many_tool_calls": ("count(*)", 50), "longest_runs": ("end_us - start_us", 20),
              "largest_calls": ("input_characters", 20)}


def digest(text):
    return None if text is None else "%d:%s" % (len(text), hashlib.sha256(text.encode()).hexdigest()[:16])


def plain(value):
    if value == "":
        return None
    if isinstance(value, float) and value == int(value):
        return int(value)
    return value


def shaped(name, row, engine):
    """A row of the truth (engine None) or of an engine in the one form they are compared in."""
    engine = {True: "siglake", False: None}.get(engine, engine)
    if name.startswith("trace_whole"):
        if engine == "siglake":
            own, numbers = row.get("span_attributes") or {}, row.get("span_attributes_int") or {}
            out = {"span_id": row.get("span_id"), "span_name": row.get("span_name"), "input_characters": numbers.get("agent_traces.input.characters")}
            out.update({column: digest(own.get(key)) for key, column in WHOLE})
            return out
        if engine is not None:
            # One map of text for every attribute: a count is written as its digits.
            own = row.get("SpanAttributes") or {}
            count = own.get("agent_traces.input.characters")
            out = {"span_id": row.get("span_id"), "span_name": row.get("span_name"), "input_characters": int(count) if count not in (None, "") else None}
            out.update({column: digest(own.get(key)) for key, column in WHOLE})
            return out
        out = {"span_id": row["span_id"], "span_name": row["span_name"], "input_characters": row["input_characters"]}
        out.update({column: digest(row[column]) for _, column in WHOLE})
        return out
    if name == "final_output":
        return {"span_id": row.get("span_id"), "output_messages": digest(row.get("output_messages"))}
    return {key: plain(value) for key, value in row.items()}


def same(name, mine, truth):
    if len(mine) != len(truth):
        return False
    approximate = APPROXIMATE.get(name)
    for a, b in zip(mine, truth):
        keys = set(a) | set(b)
        for key in keys:
            x, y = a.get(key), b.get(key)
            if approximate and key == approximate[0] and x is not None and y is not None:
                if abs(x - y) > approximate[1] * abs(y):
                    return False
            elif x != y:
                return False
    return True


def differs(name, mine, truth):
    """Where an answer first departs from the truth, in a few words for a sample."""
    if len(mine) != len(truth):
        return "%d rows where the truth has %d" % (len(mine), len(truth))
    for at, (a, b) in enumerate(zip(mine, truth), 1):
        keys = sorted(key for key in set(a) | set(b) if not same(name, [{key: a.get(key)}], [{key: b.get(key)}]))
        if keys:
            return "row %d of %d differs in %s: %s where the truth has %s" % (at, len(truth), keys[0], json.dumps(a.get(keys[0]))[:80], json.dumps(b.get(keys[0]))[:80])
    return None


def first_rows(name, mine, truth, tied):
    """Whether an answer is right by the rule of first rows (FIRST_ROWS).

    `tied` is what the truth keeps for the question beside its own rows: the measure of each of them, and
    every row tied with the last. Each row of the answer has to be one of those true rows, whole, whose
    measure is the truth's at that place, and no row may come twice.
    """
    if len(mine) != len(truth):
        return False
    pool = list(zip(tied["measure"], truth)) + [(tied["measure"][-1], row) for row in tied["tied_at_the_cut"]]
    for row, measure in zip(mine, tied["measure"]):
        at = next((at for at, (its, true) in enumerate(pool) if its == measure and same(name, [row], [true])), None)
        if at is None:
            return False
        del pool[at]
    return True


def truth_of(directory, name):
    """A question's truth and, for a question of first rows, what the truth keeps of its ties (None where the truth was made without them)."""
    with open(os.path.join(directory, name + ".json")) as handle:
        rows = json.load(handle)
    path = os.path.join(directory, name + ".tied.json")
    if name not in FIRST_ROWS or not os.path.exists(path):
        return rows, None
    with open(path) as handle:
        tied = json.load(handle)
    if len(tied["measure"]) != len(rows):
        raise SystemExit("%s does not go with %s.json: one measure for each row of the truth" % (path, name))
    return rows, tied


def tied_sql(name, sql):
    """The truth's SQL of a question of first rows, for every row down to the last one kept and the rows equal to it in the measure, each with its measure."""
    measure, keep = FIRST_ROWS[name]
    head, order = sql.rsplit(" order by ", 1)
    select, rest = head.split(" from ", 1)
    limit = " limit %d" % keep
    if not order.endswith(limit) or " desc" not in order:
        raise SystemExit("%s is not written as the first %d rows of an order" % (name, keep))
    return "%s, %s as measure_ from %s qualify rank() over (order by %s desc) <= %d order by %s" % (select, measure, rest, measure, keep, order[: -len(limit)])


def tied_truth(db, name, sql, kept):
    """What the truth keeps of a question's ties: the measure of each of its rows, and every row tied with the last that the cut left out."""
    cursor = db.execute(tied_sql(name, sql))
    columns = [d[0] for d in cursor.description]
    pool = []
    for row in cursor.fetchall():
        row = dict(zip(columns, row))
        measure = row.pop("measure_")
        pool.append(json.loads(json.dumps([measure, shaped(name, row, None)], default=str)))
    measures = []
    for row in kept:
        at = next((at for at, (_, true) in enumerate(pool) if true == row), None)
        if at is None:
            raise SystemExit("%s: a row of the truth is not among the first rows by its measure" % name)
        measures.append(pool.pop(at)[0])
    if measures != sorted(measures, reverse=True) or any(measure != measures[-1] for measure, _ in pool):
        raise SystemExit("%s: the truth's rows are not the first by its measure, with the rows left over tied with the last" % name)
    return {"measure": measures, "tied_at_the_cut": [row for _, row in pool]}


def spans_view(db, spans):
    db.execute("create view spans as select * from read_parquet('%s/**/*.spans.parquet')" % spans)


def run_parameters(args):
    import duckdb
    db = duckdb.connect()
    spans_view(db, args.spans)
    one = lambda sql: db.execute(sql).fetchone()[0]
    # The run at the middle and the run at the 99th percentile of the runs by their spans, ids deciding between equals;
    # the repository with the most runs and the model with the fewest, names deciding.
    ranked = "(select trace_id, count(*) as n, row_number() over (order by count(*), trace_id) as r, count(*) over () as of from spans group by trace_id)"
    out = {
        "trace": one("select trace_id from %s where r = (of + 1) // 2" % ranked),
        "long_trace": one("select trace_id from %s where r = greatest(1, of * 99 // 100)" % ranked),
        "repository": one("select repository from spans where operation = 'invoke_agent' group by 1 order by count(*) desc, 1 limit 1"),
        "model": one("select model from spans where operation = 'invoke_agent' group by 1 order by count(*), 1 limit 1"),
        "spans": one("select count(*) from spans"),
        "runs": one("select count(distinct trace_id) from spans"),
    }
    # A period is a ninetieth of the span of time the runs begin in: a day of the whole corpus.
    with open(os.path.join(args.spans, "spans.json")) as handle:
        made = json.load(handle)
    out.update(days=made["days"], base_ns=made["base_us"] * 1000, period_ns=int(made["days"] * 86_400 * 1_000_000 / 90) * 1000)
    with open(args.out, "w") as handle:
        json.dump(out, handle, indent=1)
        handle.write("\n")
    print(json.dumps(out))


def filled(parameters, engine="siglake"):
    """Every question with its parameters in: the engine's SQL fourth, the truth's fifth."""
    if engine == "tempo":
        # Tempo's statements are made with the parameters in them; a question it cannot say has None.
        own = tempo_questions(parameters)
        return [(name, family, about, own.get(name), truth.format(**parameters)) for name, family, about, _, truth in questions()]
    other = {"clickhouse": clickhouse_questions, "duckdb": duckdb_questions}.get(engine)
    own = other() if other else None
    return [(name, family, about, (own[name] if own else siglake).format(**parameters), truth.format(**parameters))
            for name, family, about, siglake, truth in questions()]


class Siglake:
    """A Siglake reader: POST /api/v1/sql, the answer and what was read for it in one reply."""
    name = "siglake"

    def __init__(self, url):
        self.url = url.rstrip("/")

    def request(self, sql):
        return urllib.request.Request(self.url + "/api/v1/sql", data=json.dumps({"query": sql}).encode(), headers={"Content-Type": "application/json"}), None

    def answer(self, body):
        answer = json.loads(body)
        stats = answer.get("stats") or {}
        return answer["rows"], answer["row_count"], {"gets": stats.get("gets"), "bytes": stats.get("bytes"), "engine_ms": stats.get("elapsed_ms")}

    def ready_url(self):
        return self.url + "/api/v1/tables"

    def after(self, sample, tag):
        pass

    def account(self, block):
        pass


class ClickHouse:
    """ClickHouse over its HTTP interface, the exporter's tables in the database `otel`.

    The settings are those the hard log test of this repository asked ClickHouse with (trials/hard/engines.py):
    no cache of results or of what a condition matched, the text index's caches of data off, no statistics,
    32 threads. What a request read from S3 is the server's own count, read from system.query_log by the
    request's id once the block of a question is over, outside every request's time; with it, how many of
    the request's reads S3 answered 503 Slow Down, which the server then asks again after a wait."""
    name = "clickhouse"
    settings = {
        "enable_full_text_index": 1, "use_query_cache": 0, "use_query_condition_cache": 0,
        "use_text_index_tokens_cache": 0, "use_text_index_negative_tokens_cache": 0,
        "use_text_index_pattern_bypass_cache": 0, "use_text_index_postings_cache": 0,
        "use_statistics": 0, "use_statistics_for_part_pruning": 0,
        "use_statistics_for_min_max_aggregation": 0, "max_threads": 32,
    }

    def __init__(self, url, database="otel"):
        self.url, self.database = url.rstrip("/"), database

    def _url(self, **more):
        return self.url + "/?" + urllib.parse.urlencode(dict(more, database=self.database, default_format="JSON", output_format_json_quote_64bit_integers=0))

    def request(self, sql):
        tag = str(uuid.uuid4())
        return urllib.request.Request(self._url(query_id=tag, **self.settings), data=sql.encode(), method="POST"), tag

    def answer(self, body):
        answer = json.loads(body)
        return answer["data"], answer["rows"], {}

    def ready_url(self):
        return self.url + "/ping"

    def after(self, sample, tag):
        sample["query_id"] = tag

    def _ask(self, sql, timeout=120):
        with urllib.request.urlopen(urllib.request.Request(self._url(), data=sql.encode(), method="POST"), timeout=timeout) as reply:
            body = reply.read()
        return json.loads(body)["data"] if body.strip() else []

    def account(self, block):
        ids = [sample["query_id"] for sample in block if sample.get("query_id")]
        if not ids:
            return
        try:
            self._ask("system flush logs")
            rows = self._ask("select query_id, ProfileEvents['S3GetObject'] as gets, ProfileEvents['ReadBufferFromS3Bytes'] as bytes, query_duration_ms as engine_ms, "
                             "ProfileEvents['OSCPUVirtualTimeMicroseconds'] / 1e6 as engine_cpu_seconds, ProfileEvents['S3ReadRequestsThrottling'] as slowed "
                             "from system.query_log "
                             "where type = 'QueryFinish' and query_id in (%s)" % ", ".join("'%s'" % tag for tag in ids))
        except Exception:   # a server still at a request that had no answer says nothing of the others either
            return
        found = {row["query_id"]: row for row in rows}
        for sample in block:
            row = found.get(sample.get("query_id"))
            if row:
                sample.update(gets=int(row["gets"]), bytes=int(row["bytes"]), engine_ms=int(row["engine_ms"]), engine_cpu_seconds=round(float(row["engine_cpu_seconds"]), 3),
                              reads_slowed_by_store=int(row["slowed"]))


class DuckDB(Siglake):
    """DuckDB behind duckdb/duckdb_worker.py, which answers as a Siglake reader does and counts its own
    reads from S3 after an answer is sent: they are fetched once the request's clock has stopped."""
    name = "duckdb"

    def answer(self, body):
        answer = json.loads(body)
        return answer["rows"], answer["row_count"], {"engine_ms": (answer.get("stats") or {}).get("elapsed_ms")}

    def after(self, sample, tag):
        try:
            with urllib.request.urlopen(self.url + "/api/v1/account", timeout=30) as reply:
                account = json.loads(reply.read())
            sample.update(gets=account.get("gets"), bytes=account.get("bytes"))
            if account.get("again") is not None:
                sample["reads_made_again"] = account["again"]
        except Exception:   # a worker still at a request that had no answer
            pass


class Tempo:
    """Grafana Tempo over its HTTP API. A question is its calls (tempo_questions), sent one after the other
    on the question's one clock, and a layout of their replies.

    The layouts below work out nothing: they pick fields out of Tempo's replies, name them as the truth
    does, set the figures of a question's calls side by side by the labels Tempo gave them, write an id
    Tempo shortened at its full length and a duration in seconds as nanoseconds, and sort rows where
    TEMPO_SAID says the order is the adapter's. A row with no figure from one call has 0 there: Tempo
    returns no series, and no step of one, for what it counted nothing of.

    What a question read is Tempo's own account. Its replies say the bytes it looked through
    (`metrics.inspectedBytes`), added here over the question's calls. Its counters say the requests it
    made of the object store (tempodb_backend_request_duration_seconds_count at /metrics): they are
    read before the question's clock starts and after it has stopped, and the difference is the
    question's GETs and those of them the store answered 503 Slow Down. The counters are of the
    whole process, so a reading of the list of blocks (every five minutes) that falls in between is
    counted too. Tempo does not count the bytes of its reads."""
    name = "tempo"

    def __init__(self, url):
        self.url = url.rstrip("/")
        self._before = None

    def _store(self):
        """(GETs, requests answered 503) of the object store, as the process has counted them since it started."""
        try:
            with urllib.request.urlopen(self.url + "/metrics", timeout=30) as reply:
                lines = reply.read().decode("utf-8", "replace").splitlines()
        except Exception:
            return None
        gets = slowed = 0
        for line in lines:
            if line.startswith("tempodb_backend_request_duration_seconds_count{"):
                labels, value = line.rsplit(" ", 1)
                gets += int(float(value)) if 'operation="GET"' in labels else 0
                slowed += int(float(value)) if 'status_code="503"' in labels else 0
        return gets, slowed

    def request(self, statement):
        self._before = self._store()
        return json.loads(statement), None

    def send(self, statement, deadline):
        began, replies = time.perf_counter(), []
        for call in statement["calls"]:
            left = deadline - (time.perf_counter() - began)
            if left <= 0:
                raise TimeoutError("timed out: the question's %d calls had %d seconds together" % (len(statement["calls"]), deadline))
            query = {key: value for key, value in call.items() if key != "get"}
            with urllib.request.urlopen(self.url + call["get"] + ("?" + urllib.parse.urlencode(query) if query else ""), timeout=left) as reply:
                replies.append(reply.read())
        return Replies(replies, statement)

    def answer(self, replies):
        parsed = [json.loads(reply) for reply in replies.parts]
        rows = getattr(self, "_" + replies.statement["rows"])(parsed, replies.statement)
        told = [reply.get("metrics") or {} for reply in parsed]
        total = lambda key: sum(int(metrics[key]) for metrics in told) if all(key in metrics for metrics in told) else None
        return rows, len(rows), {"inspected_bytes": total("inspectedBytes")}

    def ready_url(self):
        return self.url + "/ready"

    def after(self, sample, tag):
        before, after = self._before, self._store()
        if before and after and after[0] >= before[0]:
            sample.update(gets=after[0] - before[0], reads_slowed_by_store=after[1] - before[1])

    def account(self, block):
        pass

    # A trace by its id: OTLP as JSON, ids in base64 as protobuf's JSON has bytes.
    @staticmethod
    def _id(value):
        return base64.b64decode(value).hex() if value else None

    @staticmethod
    def _text(value):
        """An attribute's value as text, a number as its digits: the form shaped() takes a map of attributes in."""
        kind, held = next(iter(value.items())) if value else (None, None)
        return held if kind == "stringValue" else None if held is None else json.dumps(held) if kind in ("boolValue", "doubleValue") else str(held)

    def _spans(self, reply):
        spans = [span for resource in (reply.get("trace") or {}).get("resourceSpans") or [] for scope in resource.get("scopeSpans") or []
                 for span in scope.get("spans") or []]
        return sorted(spans, key=lambda span: (int(span["startTimeUnixNano"]), self._id(span["spanId"])))

    def _as_it_came(self, replies, statement):
        """For the nearest things (tempo_nearest): what Tempo returned, with a long text cut to its first characters."""
        short = lambda value: value if not isinstance(value, str) or len(value) <= 80 else value[:80] + "..."
        cut = lambda value: {k: cut(v) for k, v in value.items()} if isinstance(value, dict) else [cut(v) for v in value] if isinstance(value, list) else short(value)
        reply = replies[0]
        if "trace" in reply:
            return [{"span_id": self._id(span["spanId"]), "span_name": span.get("name"), "timestamp_ns": int(span["startTimeUnixNano"])} for span in self._spans(reply)]
        return [cut(row) for row in reply.get("series") or reply.get("traces") or []]

    def _outline(self, replies, statement):
        status = {"STATUS_CODE_UNSET": 0, "STATUS_CODE_OK": 1, "STATUS_CODE_ERROR": 2}
        code = lambda span: status.get((span.get("status") or {}).get("code", 0), (span.get("status") or {}).get("code", 0))
        return [{"span_id": self._id(span["spanId"]), "parent_span_id": self._id(span.get("parentSpanId")), "span_name": span.get("name"),
                 "timestamp_ns": int(span["startTimeUnixNano"]), "duration_ns": int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"]),
                 "status_code": code(span)} for span in self._spans(replies[0])]

    def _whole(self, replies, statement):
        return [{"span_id": self._id(span["spanId"]), "span_name": span.get("name"),
                 "SpanAttributes": {attribute["key"]: self._text(attribute.get("value") or {}) for attribute in span.get("attributes") or []}}
                for span in self._spans(replies[0])]

    # A search: the traces in the order Tempo returned them, each with the span that matched and what was selected of it.
    def _found(self, reply):
        for trace in reply.get("traces") or []:
            sets = trace.get("spanSets") or ([trace["spanSet"]] if trace.get("spanSet") else [])
            span = sets[0]["spans"][0]
            yield trace["traceID"].rjust(32, "0"), span, {attribute["key"]: self._text(attribute.get("value") or {}) for attribute in span.get("attributes") or []}

    def _latest_for_repository(self, replies, statement):
        return [{"trace_id": trace, "timestamp_ns": int(span["startTimeUnixNano"]), "duration_ns": int(span["durationNanos"]),
                 "model": own.get("gen_ai.request.model"), "resolved": None if own.get("swe.resolved") is None else int(own["swe.resolved"])}
                for trace, span, own in self._found(replies[0])]

    def _latest_for_model(self, replies, statement):
        return [{"trace_id": trace, "timestamp_ns": int(span["startTimeUnixNano"]), "service_name": own.get("service.name"),
                 "repository": own.get("swe.repository"), "resolved": None if own.get("swe.resolved") is None else int(own["swe.resolved"])}
                for trace, span, own in self._found(replies[0])]

    # A metrics query: for each series its labels, and its value (one, or one a step by the step's end in milliseconds).
    def _series(self, reply):
        for series in reply.get("series") or []:
            labels = {label["key"]: self._text(label.get("value") or {}) for label in series.get("labels") or []}
            labels.pop("__name__", None)
            labels.pop("p", None)   # the quantile asked for
            yield labels, series
    @staticmethod
    def _number(value):
        return 0 if value is None else value

    def _values(self, reply, *keys):
        return {tuple(labels.get(key) for key in keys): self._number(series.get("value")) for labels, series in self._series(reply)}

    def _steps(self, reply, statement, key):
        """(period, label) -> value. Tempo names a step by its end: the step that ends at base + (n + 1) periods is period n."""
        out = {}
        for labels, series in self._series(reply):
            for sample in series.get("samples") or []:
                value = sample.get("value")
                if value is None or value != value or value == 0:   # nothing counted in the step
                    continue
                period, rest = divmod(int(sample["timestampMs"]) * 10**6 - statement["base_ns"], statement["period_ns"])
                assert rest == 0, "a step that is not a period's end"
                out[(period - 1, labels.get(key))] = value
        return out

    def _calls_by_tool(self, replies, statement):
        calls = self._values(replies[0], "span.gen_ai.tool.name")
        return sorted(({"tool": tool, "calls": count} for (tool,), count in calls.items()), key=lambda row: (-row["calls"], row["tool"]))

    def _failures_by_tool(self, replies, statement):
        failed, calls = (self._values(reply, "span.gen_ai.tool.name") for reply in replies)
        return sorted(({"tool": tool, "failed": failed.get((tool,), 0), "calls": count} for (tool,), count in calls.items()),
                      key=lambda row: (-row["failed"], row["tool"]))

    def _failures_by_period_and_agent(self, replies, statement):
        failed, calls = (self._steps(reply, statement, "resource.service.name") for reply in replies)
        return [{"period": period, "service_name": agent, "failed": failed.get((period, agent), 0), "calls": calls[(period, agent)]}
                for period, agent in sorted(calls)]

    def _call_length_p95_by_model(self, replies, statement):
        calls, p95 = (self._values(reply, "span.gen_ai.request.model") for reply in replies)
        return [{"model": model, "calls": calls[(model,)], "p95_ns": p95[(model,)] * 1e9 if (model,) in p95 else None} for (model,) in sorted(calls)]

    def _characters_by_model_and_period(self, replies, statement):
        calls, given, answered = (self._steps(reply, statement, "span.gen_ai.request.model") for reply in replies)
        return [{"period": period, "model": model, "calls": calls[(period, model)], "input_characters": given.get((period, model), 0),
                 "output_characters": answered.get((period, model), 0)} for period, model in sorted(calls)]

    def _resolved_by_agent_and_model(self, replies, statement):
        runs, resolved = (self._values(reply, "resource.service.name", "span.gen_ai.request.model") for reply in replies)
        return [{"service_name": agent, "model": model, "runs": runs[(agent, model)], "resolved": resolved.get((agent, model), 0)} for agent, model in sorted(runs)]

    def _many_tool_calls(self, replies, statement):
        calls = self._values(replies[0], "trace:id")
        return sorted(({"trace_id": trace.rjust(32, "0"), "calls": count} for (trace,), count in calls.items()), key=lambda row: (-row["calls"], row["trace_id"]))

    def _longest_runs(self, replies, statement):
        longest = self._values(replies[0], "trace:id", "resource.service.name", "span.gen_ai.request.model")
        return sorted(({"trace_id": trace.rjust(32, "0"), "service_name": agent, "model": model, "duration_ns": round(seconds * 1e9)}
                       for (trace, agent, model), seconds in longest.items()), key=lambda row: (-row["duration_ns"], row["trace_id"]))

    def _largest_calls(self, replies, statement):
        largest = self._values(replies[0], "trace:id", "span:id", "span.gen_ai.request.model")
        return sorted(({"trace_id": trace.rjust(32, "0"), "span_id": span.rjust(16, "0"), "model": model, "input_characters": characters}
                       for (trace, span, model), characters in largest.items()), key=lambda row: (-row["input_characters"], row["span_id"]))


class Replies:
    """The replies to a question's calls, kept as they came until the question's clock has stopped."""

    def __init__(self, parts, statement):
        self.parts, self.statement = parts, statement

    def __len__(self):
        return sum(len(part) for part in self.parts)

    def __getitem__(self, piece):
        return b"\n".join(self.parts)[piece]


def engine_of(name, url):
    return {"siglake": Siglake, "clickhouse": ClickHouse, "duckdb": DuckDB, "tempo": Tempo}[name](url)


def sent(engine, request, timeout):
    """The reply to a question: an engine that says a question in several calls sends them itself."""
    if hasattr(engine, "send"):
        return engine.send(request, timeout)
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return reply.read()


def run_truth(args):
    import duckdb
    db = duckdb.connect()
    if args.temp:
        db.execute("set temp_directory='%s'" % args.temp)
    spans_view(db, args.spans)
    os.makedirs(args.out, exist_ok=True)
    parameters = json.load(open(args.parameters))
    for name, _, _, _, sql in filled(parameters):
        began = time.time()
        if not args.tied:
            cursor = db.execute(sql)
            columns = [d[0] for d in cursor.description]
            rows = [shaped(name, dict(zip(columns, row)), None) for row in cursor.fetchall()]
            with open(os.path.join(args.out, name + ".json"), "w") as handle:
                json.dump(rows, handle, default=str)
            print("%-28s %6d rows  %.1f s" % (name, len(rows), time.time() - began), flush=True)
        if name in FIRST_ROWS:
            # Read back as an asker reads it, so that what is kept of the ties is checked against the rows of the file itself.
            with open(os.path.join(args.out, name + ".json")) as handle:
                kept = json.load(handle)
            tied = tied_truth(db, name, sql, kept)
            with open(os.path.join(args.out, name + ".tied.json"), "w") as handle:
                json.dump(tied, handle)
            print("%-28s %6d rows tied with the last and left out by the cut  %.1f s" % (name, len(tied["tied_at_the_cut"]), time.time() - began), flush=True)
    print("TRUTH-DONE", flush=True)


def asked(engine, sql, timeout):
    """One question: seconds, the answer or None, and what was said when there was none."""
    request, _ = engine.request(sql)
    began = time.time()
    try:
        body = sent(engine, request, timeout)
        seconds = time.time() - began
        rows, count, stats = engine.answer(body)
        return seconds, {"rows": rows, "row_count": count, "truncated": False, "stats": stats}, None, len(body)
    except urllib.error.HTTPError as error:
        return time.time() - began, None, "%d %s" % (error.code, error.read()[:600].decode("utf-8", "replace")), 0
    except Exception as error:  # a refused or broken connection is a finding too
        return time.time() - began, None, "%s: %s" % (type(error).__name__, error), 0


def run_ask(args):
    parameters = json.load(open(args.parameters))
    out = open(args.out, "a")
    engine = engine_of(args.engine, args.url)
    nearest = tempo_nearest(parameters) if getattr(args, "nearest", False) else None
    for name, family, about, sql, _ in filled(parameters, args.engine):
        if args.only and name not in args.only.split(","):
            continue
        if nearest is not None:
            sql = nearest.get(name)
            if sql is None:
                continue
        if sql is None:
            print("%-28s %s" % (name, "not asked: no form of it is written yet" if name in TEMPO_NOT_ASKED else "cannot be said in TraceQL"), flush=True)
            continue
        truth, tied = truth_of(args.truth, name) if args.truth and nearest is None else (None, None)
        record = {"label": args.label, "question": name, "family": family, "seconds": [], "sql": sql}
        if args.restart:
            # A reader started afresh has read nothing: the first asking is then the cold one.
            subprocess.run(shlex.split(args.restart), check=True, stdout=subprocess.DEVNULL)
        for attempt in range(args.rounds):
            seconds, answer, failure, size = asked(engine, sql, args.timeout)
            record["seconds"].append(round(seconds, 4))
            if answer is None:
                record["failure"] = failure
                break
            rows = [shaped(name, row, args.engine) for row in answer["rows"]] if nearest is None else answer["rows"]
            record.update(rows=answer["row_count"], truncated=answer["truncated"], answer_bytes=size, stats=answer.get("stats"))
            if nearest is not None:
                record["returned"] = rows[:60]   # a note's figures: what came back, the first of it
            if truth is not None:
                record["right"] = same(name, rows, truth) or (tied is not None and first_rows(name, rows, truth, tied))
        out.write(json.dumps(record) + "\n")
        out.flush()
        print("%-28s %s  rows %s  right %s  %s" % (name, " ".join("%.3f" % s for s in record["seconds"]), record.get("rows"), record.get("right"),
                                                  (record.get("failure") or "")[:300]), flush=True)
    print("ASK-DONE", flush=True)


DEADLINE = 60.0
PROTOCOL = ("Each question: the reader stopped, the host page cache dropped, the reader started and ready, then one cold "
            "request and %d warm ones; %d rounds, the order of the questions turned from round to round. A request has %d "
            "seconds from when it is sent. Medians of the %d cold and of the %d warm requests; every answer is compared with the truth.")


ONE_ASKING = ("One asking, not the test's rounds. Each question once: the reader stopped, the host page cache dropped, the reader started "
              "and ready, then one request, which has %d seconds from when it is sent; its answer is compared with the truth.")


def cpu_seconds(pid_file):
    """The processor time the reader has used, by its pid's line in /proc."""
    try:
        with open(pid_file) as handle:
            pid = handle.read().strip()
        with open("/proc/%s/stat" % pid) as handle:
            fields = handle.read().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError, ValueError, TypeError):
        return None


def one(engine, name, sql, truth, pid_file, deadline=DEADLINE, tied=None):
    """One timed request: its time until the reply's body has been read whole, its outcome, what the reader says it read.

    With what the truth keeps of a question's ties (`tied`), an answer that is not the truth's own rows in
    the truth's own order is right where the rule of first rows says so, and the sample says that it was.
    """
    request, tag = engine.request(sql)
    before = cpu_seconds(pid_file) if pid_file else None
    sample = {"name": name, "sent": time.time()}
    begin = time.perf_counter()
    body = failure = None
    try:
        body = sent(engine, request, deadline)
    except urllib.error.HTTPError as error:
        failure = "%d %s" % (error.code, error.read()[:600].decode("utf-8", "replace"))
    except Exception as error:   # no answer in time, or no connection: both are outcomes to record
        failure = "%s: %s" % (type(error).__name__, error)
    elapsed = time.perf_counter() - begin
    sample["ms"] = elapsed * 1000
    if elapsed > deadline or (failure and "timed out" in failure):
        sample.update(status="no_answer", limit_seconds=deadline, detail=failure)
    elif failure:
        sample.update(status="failed", detail=failure)
    else:
        try:
            found, count, stats = engine.answer(body)
        except (ValueError, KeyError, IndexError, TypeError, AssertionError) as error:   # a reply that broke off: an engine's error in the middle of its answer
            found = None
            sample.update(status="failed", detail="the reply is not an answer (%s): %s" % (error, body[-300:].decode("utf-8", "replace")))
        if found is not None:
            rows = [shaped(name, row, engine.name) for row in found]
            exact = same(name, rows, truth)
            others = not exact and tied is not None and first_rows(name, rows, truth, tied)
            sample.update(status="passed" if exact or others else "wrong", rows=count, answer_bytes=len(body),
                          gets=stats.get("gets"), bytes=stats.get("bytes"), engine_ms=stats.get("engine_ms"))
            if stats.get("inspected_bytes") is not None:
                sample["inspected_bytes"] = stats["inspected_bytes"]
            if others:
                sample["other_tied_rows"] = True
            elif not exact:
                sample["detail"] = differs(name, rows, truth)
    engine.after(sample, tag)
    after = cpu_seconds(pid_file) if pid_file else None
    if before is not None and after is not None:
        sample["cpu_seconds"] = round(after - before, 3)
    return sample


def ready(engine, seconds=120):
    until = time.time() + seconds
    while time.time() < until:
        try:
            urllib.request.urlopen(engine.ready_url(), timeout=5).read()
            return
        except Exception:
            time.sleep(0.05)
    raise SystemExit("the reader did not come up")


def run_timed(args):
    parameters = json.load(open(args.parameters))
    engine = engine_of(args.engine, args.url)
    active = [q for q in filled(parameters, args.engine) if q[3] is not None and (not args.only or q[0] in args.only.split(","))]
    ids = {q[0]: "A%02d" % (i + 1) for i, q in enumerate(filled(parameters))}
    path = os.path.join(args.out, "samples.jsonl")
    if os.path.exists(path):
        raise SystemExit("%s exists: a run writes into a new directory" % path)
    os.makedirs(args.out, exist_ok=True)
    with open(path, "w") as log:
        for rnd in range(args.rounds):
            shift = rnd * 5 % len(active)
            for name, family, _, sql, _ in active[shift:] + active[:shift]:
                truth, tied = truth_of(args.truth, name)
                subprocess.run(shlex.split(args.stop), check=True, stdout=subprocess.DEVNULL)
                subprocess.run(["sudo", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"], check=True)
                began = time.perf_counter()
                subprocess.run(shlex.split(args.start), check=True, stdout=subprocess.DEVNULL)
                ready(engine)
                waited = time.perf_counter() - began
                block = []
                for seq in range(1 + args.warm):
                    sample = one(engine, name, sql, truth, args.pid_file, args.deadline, tied)
                    sample.update(id=ids[name], round=rnd, seq=seq, phase="cold" if seq == 0 else "warm")
                    if seq == 0:
                        sample["ready_seconds"] = waited
                    block.append(sample)
                    if sample["status"] == "no_answer":
                        break   # the reader may still be at it; the next block starts another
                engine.account(block)
                for sample in block:
                    log.write(json.dumps(sample) + "\n")
                log.flush()
                warm = sorted(sample["ms"] for sample in block[1:])
                print("round %d %s %-30s cold %9.1f ms (%s) warm median %9.1f ms gets %s" % (
                    rnd, ids[name], name, block[0]["ms"], block[0]["status"], warm[len(warm) // 2] if warm else float("nan"), block[0].get("gets")), flush=True)
    with open(os.path.join(args.out, "about.json"), "w") as handle:
        about = {"rounds": args.rounds, "warm": args.warm, "deadline_seconds": args.deadline, "finished": time.time(), "parameters": parameters}
        if args.engine != "siglake":
            about.update(engine=args.engine, sql={q[0]: q[3] for q in active})
            if hasattr(engine, "settings"):
                about["settings"] = engine.settings
            if args.engine == "tempo":
                about.update(said={q[0]: TEMPO_SAID[q[0]] for q in active}, not_said=TEMPO_NOT_SAID, not_asked=TEMPO_NOT_ASKED, nearest=TEMPO_NEAREST)
        json.dump(about, handle, indent=1)
    print("TIMED-DONE", flush=True)


def p95(values):
    ordered = sorted(values)
    return ordered[max(0, -(-95 * len(ordered) // 100) - 1)]


def median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def counted(samples, key):
    """The median of what the engine counted for these requests, or nothing where it did not say for each."""
    values = [sample.get(key) for sample in samples]
    return median(values) if values and all(value is not None for value in values) else None


def run_record(args):
    with open(os.path.join(args.run, "samples.jsonl")) as handle:
        samples = [json.loads(line) for line in handle]
    with open(os.path.join(args.run, "about.json")) as handle:
        about = json.load(handle)
    with open(args.load) as handle:
        load = json.load(handle)
    again, again_limit = {}, None
    if args.again:
        with open(os.path.join(args.again, "samples.jsonl")) as handle:
            again = {sample["name"]: sample for sample in map(json.loads, handle)}
        with open(os.path.join(args.again, "about.json")) as handle:
            again_limit = json.load(handle)["deadline_seconds"]
    queries = []
    for name, family, what, _, _ in filled(about["parameters"]):
        mine = [sample for sample in samples if sample["name"] == name]
        left = next((state for state in ("not_said", "not_asked") if name in (about.get(state) or {})), None)
        if not mine and left:
            queries.append({"id": "A%02d" % (1 + [q[0] for q in filled(about["parameters"])].index(name)), "name": name, "family": family, "asks": what,
                            "requests": 0, "status": left, "why": about[left][name], "nearest": (about.get("nearest") or {}).get(name)})
            continue
        if not mine:
            continue
        cold = [sample for sample in mine if sample["phase"] == "cold"]
        warm = [sample for sample in mine if sample["phase"] == "warm"]
        passed = sum(1 for sample in mine if sample["status"] == "passed")
        entry = {"id": mine[0]["id"], "name": name, "family": family, "asks": what, "requests": len(mine), "answers_equal_to_truth": passed}
        number = lambda values: round(median(values), 1)
        if passed == len(mine) and len(mine) == about["rounds"] * (1 + about["warm"]) and not warm:
            # One request a round and no warm ones: what there is.
            entry.update(status="passed", cold_ms=number([s["ms"] for s in cold]), cold_gets=counted(cold, "gets"),
                         cold_bytes=counted(cold, "bytes"), answer_bytes=int(median([s["answer_bytes"] for s in mine])),
                         ready_seconds=round(median([s["ready_seconds"] for s in cold]), 2))
            if all("cpu_seconds" in s for s in cold):
                entry["cold_cpu_seconds"] = round(median([s["cpu_seconds"] for s in cold]), 2)
        elif passed == len(mine) and len(mine) == about["rounds"] * (1 + about["warm"]):
            entry.update(status="passed", cold_ms=number([s["ms"] for s in cold]), cold_p95_ms=round(p95([s["ms"] for s in cold]), 1),
                         warm_ms=number([s["ms"] for s in warm]), warm_p95_ms=round(p95([s["ms"] for s in warm]), 1),
                         cold_gets=counted(cold, "gets"), cold_bytes=counted(cold, "bytes"),
                         warm_gets=counted(warm, "gets"), warm_bytes=counted(warm, "bytes"),
                         answer_bytes=int(median([s["answer_bytes"] for s in mine])),
                         ready_seconds=round(median([s["ready_seconds"] for s in cold]), 2))
            if all("cpu_seconds" in s for s in warm):
                entry["warm_cpu_seconds"] = round(median([s["cpu_seconds"] for s in warm]), 2)
        else:
            # No latency stands in a record for a question that was not answered, and rightly, every time.
            unanswered = sum(1 for s in mine if s["status"] == "no_answer")
            others = [s for s in mine if s["status"] not in ("passed", "no_answer")]
            if others or not unanswered:
                # An error or a wrong answer is not hidden behind the requests that had no answer: both are said.
                entry.update(status="failed", outcomes=sorted(set("%s: %s" % (s["status"], (s.get("detail") or "")[:200]) for s in others)))
                # What the engine ended with an error, and what it answered with something else than the truth, are counted apart.
                wrong = sum(1 for s in others if s["status"] == "wrong")
                if len(others) > wrong:
                    entry["requests_failed"] = len(others) - wrong
                if wrong:
                    entry["requests_wrong"] = wrong
            else:
                entry.update(status="no_answer")
            if unanswered:
                entry.update(limit_seconds=about["deadline_seconds"], requests_without_answer=unanswered)
        if entry["status"] == "passed" and all(sample.get("inspected_bytes") is not None for sample in mine):
            # Tempo: the bytes it says it looked through for a request, where its replies say.
            entry.update(cold_inspected_bytes=counted(cold, "inspected_bytes"), warm_inspected_bytes=counted(warm, "inspected_bytes"))
        if any(sample.get("other_tied_rows") for sample in mine):
            # A question of first rows: the requests whose answer was right with other rows of a tie, or tied rows in another order, than the truth's own.
            entry["requests_right_with_other_tied_rows"] = sum(1 for sample in mine if sample.get("other_tied_rows"))
        if any(sample.get("reads_slowed_by_store") for sample in mine):
            # Where the engine counts them: the question's requests of which the object store slowed a read (503 Slow Down).
            entry["requests_with_a_read_slowed_by_the_store"] = sum(1 for sample in mine if sample.get("reads_slowed_by_store"))
        if any(sample.get("reads_made_again") for sample in mine):
            # DuckDB's worker: the question's requests in which its log has a read with no answer, one it made again.
            entry["requests_with_a_read_made_again"] = sum(1 for sample in mine if sample.get("reads_made_again"))
        if name in again:
            # The same question asked once more with another limit: beside the record's own outcome, never in its place.
            second = again[name]
            entry["asked_again"] = {"asker_waited_at_most_seconds": again_limit, "status": second["status"], "seconds": round(second["ms"] / 1000, 1)}
            for key in ("gets", "bytes", "cpu_seconds", "answer_bytes"):
                if second.get(key) is not None:
                    entry["asked_again"][key] = second[key]
            if second.get("detail"):
                entry["asked_again"]["detail"] = second["detail"][:300]
        queries.append(entry)
    record = {
        "source": args.source,
        "protocol": (ONE_ASKING % about["deadline_seconds"] if (about["rounds"], about["warm"]) == (1, 0) else
                     PROTOCOL % (about["warm"], about["rounds"], about["deadline_seconds"], about["rounds"], about["rounds"] * about["warm"])),
        "engine": args.engine_name, "machine": args.machine, "tier": args.tier, "rows": about["parameters"]["spans"], "runs": about["parameters"]["runs"],
    }
    if args.manifest:
        with open(args.manifest) as handle:
            manifest = json.load(handle)
        requests = dict(manifest["requests"])
        record["corpus"] = {"dataset": manifest["corpus"], "made": manifest["made"], "facts": manifest["facts"],
                            "spans_parquet": {key: manifest["spans_files"][key] for key in ("files", "bytes")}, "requests": requests}
    record["load"] = load
    if args.setup:
        with open(args.setup) as handle:
            record["setup"] = json.load(handle)
    if about.get("engine"):
        record["asked"] = {"engine": about["engine"], "settings": about.get("settings"), "sql": about["sql"]}
        if about.get("said"):
            record["asked"]["said"] = about["said"]
    record.update(parameters=about["parameters"], notes=args.note, queries=queries)
    with open(args.output, "w") as handle:
        json.dump(record, handle, indent=1)
        handle.write("\n")
    print("%d questions: %s" % (len(queries), ", ".join("%s %s" % (q["id"], q["status"]) for q in queries)))


def run_show(args):
    parameters = json.load(open(args.parameters))
    shown = {"siglake": "Siglake", "clickhouse": "ClickHouse, of the exporter's tables", "duckdb": "DuckDB, of its Parquet table in the columns of the exporter's",
             "tempo": "Tempo, by its HTTP API: the calls and the layout of their replies"}[args.engine]
    for name, family, about, mine, truth in filled(parameters, args.engine):
        if mine is None:
            mine = "-- " + (TEMPO_NOT_SAID.get(name) or "Not asked. " + TEMPO_NOT_ASKED[name])
        print("-- %s (%s): %s\n-- %s\n%s\n-- DuckDB, over the spans: the truth\n%s\n" % (name, family, about, shown, mine, truth))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    parameters = commands.add_parser("parameters")
    parameters.add_argument("--spans", required=True)
    parameters.add_argument("--out", required=True)
    truth = commands.add_parser("truth")
    truth.add_argument("--spans", required=True)
    truth.add_argument("--parameters", required=True)
    truth.add_argument("--out", required=True)
    truth.add_argument("--temp")
    truth.add_argument("--tied", action="store_true", help="write only what the truth keeps of the ties of the questions of first rows, beside a truth already made")
    ask = commands.add_parser("ask")
    ask.add_argument("--url", required=True)
    ask.add_argument("--parameters", required=True)
    ask.add_argument("--truth")
    ask.add_argument("--out", required=True)
    ask.add_argument("--rounds", type=int, default=3)
    ask.add_argument("--label", default="")
    ask.add_argument("--only")
    ask.add_argument("--restart")
    ask.add_argument("--nearest", action="store_true", help="with --engine tempo: the nearest things to the questions it cannot say, kept as notes")
    ask.add_argument("--timeout", type=float, default=900)
    ask.add_argument("--engine", choices=ENGINES, default="siglake")
    timed = commands.add_parser("timed")
    timed.add_argument("--url", required=True)
    timed.add_argument("--parameters", required=True)
    timed.add_argument("--truth", required=True)
    timed.add_argument("--out", required=True)
    timed.add_argument("--stop", required=True)
    timed.add_argument("--start", required=True)
    timed.add_argument("--pid-file")
    timed.add_argument("--rounds", type=int, default=3)
    timed.add_argument("--warm", type=int, default=5)
    timed.add_argument("--deadline", type=float, default=DEADLINE, help="seconds a request has; the test's is 60")
    timed.add_argument("--only")
    timed.add_argument("--engine", choices=ENGINES, default="siglake")
    record = commands.add_parser("record")
    record.add_argument("--run", required=True)
    record.add_argument("--load", required=True)
    record.add_argument("--manifest")
    record.add_argument("--setup")
    record.add_argument("--again", help="a second timed run, of one asking under another limit, to set beside each question")
    record.add_argument("--engine-name", required=True)
    record.add_argument("--machine", required=True)
    record.add_argument("--tier", required=True)
    record.add_argument("--source", required=True)
    record.add_argument("--note", action="append", default=[])
    record.add_argument("-o", "--output", required=True)
    show = commands.add_parser("show")
    show.add_argument("--parameters", required=True)
    show.add_argument("--engine", choices=ENGINES, default="siglake")
    args = parser.parse_args()
    {"parameters": run_parameters, "truth": run_truth, "ask": run_ask, "timed": run_timed, "record": run_record,
     "show": run_show}[args.command](args)


if __name__ == "__main__":
    main()
