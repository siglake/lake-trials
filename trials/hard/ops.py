"""The sixteen operations of the hard corpus, written in each engine's own language.

What each one means is the frozen contract's
(bench/hippodrome_stress/scale_query_contract.py) and nothing here changes it:

  * a word or phrase matches a row when the words stand in Body as whole tokens,
    in that order and next to each other, letters compared without case; a token
    is a run of ASCII letters and digits (the oracle's regex,
    scale_query_oracle.py);
  * a window is half open and UTC: begin <= Timestamp < end;
  * the tenant is ScopeName, compared exactly;
  * distinct_tenants is the exact number of ScopeName values;
  * top_services is the exact top 20 ServiceName by rows, the larger first and
    names ascending among equals;
  * latest_25 is the 25 newest rows as [Timestamp in microseconds, SpanId],
    newest first and SpanId ascending among equal times.

An operation an engine cannot answer exactly, set up as its publisher's adapter
sets it up, is listed in UNSUPPORTED with what was observed. It is not asked in
some nearby form.

Loki is not set up by SearchBench's adapter: it is set up by hard/loki.sh as its
own documentation describes (hard/loki/loki.yaml) and asked in LogQL. Quickwit is
set up by hard/quickwit.py from its adapter's files and asked through its
Elasticsearch-compatible API.

    python3 ops.py                 # prints every operation for every engine
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "bench", "hippodrome_stress"))
from scale_query_adapters import elastic  # noqa: E402
from scale_query_contract import BASE, COUNTS, DAY, MAX_SERVICES, MAX_TENANTS, QUERIES  # noqa: E402

IDS = {name: f"H{i + 1:02d}" for i, name in enumerate(QUERIES)}
ENGINES = ("clickhouse", "duckdb", "opensearch", "loki", "quickwit")

# engine -> operation -> why it is not asked. Filled from what the smoke showed.
UNSUPPORTED = {
    "opensearch": {
        "latest_25": "the adapter's loader (opensearch/ingest.py) sends Timestamp as epoch "
                     "milliseconds, so the index holds neither the microseconds the answer "
                     "is made of nor their order within a millisecond; SpanId is a stored "
                     "field without doc values, so it cannot break ties either",
    },
    "loki": {
        "latest_25": "Loki's OTLP endpoint keeps a record's SpanId as the structured metadata "
                     "span_id and keeps a log attribute named span_id under the same name; "
                     "13.5% of the corpus's records carry such an attribute, with a value that "
                     "is never their SpanId, and for those a query returns the attribute's "
                     "value (on the ten-million-row table: one of the newest 25 rows), so the "
                     "answer's SpanIds cannot be read back exactly. The times of the 25 rows "
                     "were the oracle's",
    },
}


def _stamp(dt, sep=" "):
    return dt.strftime(f"%Y-%m-%d{sep}%H:%M:%S")


# ---------------------------------------------------------------- ClickHouse
# The table of clickhouse/create.sql: a text index on Body (tokenizer
# splitByNonAlpha, preprocessor lower(Body), phrase search), ordered by
# (ServiceName, Timestamp), Timestamp DateTime64(9).

def _ch_where(clauses):
    out = []
    for op, *args in clauses:
        if op == "term":
            out.append(f"hasToken(Body, '{args[0]}')")
        elif op == "phrase":
            out.append(f"matchPhrase(Body, '{args[0]}')")
        elif op == "equal":
            out.append(f"{args[0]} = '{args[1]}'")
        elif op == "window":
            out.append(f"Timestamp >= toDateTime64('{_stamp(args[0])}', 9, 'UTC')"
                       f" AND Timestamp < toDateTime64('{_stamp(args[1])}', 9, 'UTC')")
        else:
            raise ValueError(op)
    return " AND ".join(out)


def clickhouse(name):
    if name in COUNTS:
        where = _ch_where(COUNTS[name])
        return "SELECT count() FROM otel_logs" + (f" WHERE {where}" if where else "")
    if name == "distinct_tenants":
        return "SELECT uniqExact(ScopeName) FROM otel_logs"
    if name == "top_services":
        return ("SELECT ServiceName, count() AS n FROM otel_logs GROUP BY ServiceName"
                " ORDER BY n DESC, ServiceName ASC LIMIT 20")
    if name == "latest_25":
        return ("SELECT toUnixTimestamp64Micro(Timestamp), SpanId FROM otel_logs"
                " ORDER BY Timestamp DESC, SpanId ASC LIMIT 25")
    raise KeyError(name)


# -------------------------------------------------------------------- DuckDB
# The adapter's view otel_logs over one sorted Parquet file, no index. Words are
# matched by the adapter's own helpers (duckdb-parquet/macros.sql: sb_term,
# sb_phrase), which test tokens of ASCII letters and digits without case.
# Timestamp is read as TIMESTAMPTZ_NS; the session's time zone is UTC.

def _duck_where(clauses):
    out = []
    for op, *args in clauses:
        if op == "term":
            out.append(f"sb_term(Body, '{args[0]}')")
        elif op == "phrase":
            out.append(f"sb_phrase(Body, '{args[0]}')")
        elif op == "equal":
            out.append(f"{args[0]} = '{args[1]}'")
        elif op == "window":
            out.append(f"Timestamp >= '{_stamp(args[0])}+00' AND Timestamp < '{_stamp(args[1])}+00'")
        else:
            raise ValueError(op)
    return " AND ".join(out)


def duckdb(name):
    if name in COUNTS:
        where = _duck_where(COUNTS[name])
        return "SELECT count(*) FROM otel_logs" + (f" WHERE {where}" if where else "")
    if name == "distinct_tenants":
        return "SELECT count(DISTINCT ScopeName) FROM otel_logs"
    if name == "top_services":
        return ("SELECT ServiceName, count(*) AS n FROM otel_logs GROUP BY ServiceName"
                " ORDER BY n DESC, ServiceName ASC LIMIT 20")
    if name == "latest_25":
        return ("SELECT epoch_ns(Timestamp) // 1000, SpanId FROM otel_logs"
                " ORDER BY Timestamp DESC, SpanId ASC LIMIT 25")
    raise KeyError(name)


# ---------------------------------------------------------------- OpenSearch
# The index of opensearch/config/index_mapping_lean.json: Body analysed by a
# char_group tokenizer (whitespace, punctuation, symbol) and lowercased,
# Timestamp date_nanos (sent as epoch milliseconds), ServiceName a keyword,
# ScopeName a keyword with doc values and no inverted index.

def _os_clauses(clauses):
    out = []
    for op, *args in clauses:
        if op == "term":
            out.append({"match": {"Body": args[0]}})
        elif op == "phrase":
            out.append({"match_phrase": {"Body": args[0]}})
        elif op == "equal":
            out.append({"term": {args[0]: args[1]}})
        elif op == "window":
            out.append({"range": {"Timestamp": {"gte": _stamp(args[0], "T"), "lt": _stamp(args[1], "T")}}})
        else:
            raise ValueError(op)
    return out


def opensearch(name):
    if name in COUNTS:
        clauses = _os_clauses(COUNTS[name])
        query = {"bool": {"filter": clauses}} if clauses else {"match_all": {}}
        return {"query": query, "size": 0, "track_total_hits": True}
    if name == "distinct_tenants":
        # Every value listed and counted by the asker: exact while nothing is left
        # over (sum_other_doc_count 0). One more than the cap is asked for, so a
        # corpus beyond the cap fails the check instead of passing as 4,096.
        return {"size": 0, "aggs": {"tenants": {"terms": {
            "field": "ScopeName", "size": MAX_TENANTS + 1, "order": {"_key": "asc"}}}}}
    if name == "top_services":
        # shard_size covers every service, so each shard reports all of its counts
        # and the top 20 is exact (doc_count_error_upper_bound 0 is checked).
        return {"size": 0, "aggs": {"services": {"terms": {
            "field": "ServiceName", "size": 20, "shard_size": MAX_SERVICES,
            "order": [{"_count": "desc"}, {"_key": "asc"}]}}}}
    raise KeyError(name)


# ---------------------------------------------------------------------- Loki
# Loki 3.7.11 loaded through its OTLP endpoint (hard/loki/loki.yaml). Body is
# the log line. The service's name is the one stream label (service_name);
# ScopeName, SeverityText and SpanId are structured metadata (scope_name,
# severity_text, span_id), kept with each line and not indexed. Loki has no
# index of the text: a word is matched by reading every line of the streams and
# the time range asked for. The match is the oracle's own regular expression
# (RE2 in both), behind a plain case-blind search for the first word, which is
# how LogQL is written to be fast and changes nothing in what matches.
#
# A count is an instant query of count_over_time. Its window is
# (time - range, time], so the half-open window [begin, end) is asked at
# time = end - 1 ns with range = end - begin. An operation without a window is
# asked over the corpus's own, [BASE, BASE + 90 days): Loki asks for a time
# range in every query.

LOKI_STREAMS = '{service_name=~".+"}'
CORPUS_WINDOW = (BASE, BASE + 90 * DAY)


def _ns(moment):
    return int(moment.timestamp()) * 1_000_000_000


def loki_words(text):
    """LogQL line filters for words that stand together as whole tokens, case ignored."""
    words = text.split()
    exact = "(?i)(^|[^[:alnum:]])" + "[^[:alnum:]]+".join(words) + "($|[^[:alnum:]])"
    return f" |~ `(?i){words[0]}` |~ `{exact}`"


def loki_count(pipeline, begin, end, inner="sum(count_over_time({}))"):
    seconds = int((end - begin).total_seconds())
    return {"path": "/loki/api/v1/query",
            "params": {"query": inner.format(f"{LOKI_STREAMS}{pipeline} [{seconds}s]"), "time": str(_ns(end) - 1)}}


def loki(name):
    if name in COUNTS:
        lines, labels, window = "", "", CORPUS_WINDOW
        for op, *args in COUNTS[name]:
            if op in ("term", "phrase"):
                lines += loki_words(args[0])
            elif op == "equal" and args[0] == "ScopeName":
                labels += f' | scope_name="{args[1]}"'
            elif op == "window":
                window = (args[0], args[1])
            else:
                raise ValueError(op)
        return loki_count(lines + labels, *window)
    if name == "distinct_tenants":
        return loki_count("", *CORPUS_WINDOW, inner="count(sum by (scope_name) (count_over_time({})))")
    if name == "top_services":
        # Every service's count, of which the asker keeps the twenty largest:
        # LogQL's topk leaves services tied at the cut to chance and cannot order
        # them by name (the ten-million-row table has such a tie).
        return loki_count("", *CORPUS_WINDOW, inner="sum by (service_name) (count_over_time({}))")
    raise KeyError(name)


# ------------------------------------------------------------------ Quickwit
# The index of SearchBench's datadog-byoc/config/index_config.json: Body analysed
# by the default tokenizer (runs of letters and digits, lowercased) with
# positions, ServiceName, SeverityText and ScopeName fast fields. The requests
# and the reading of the answers are bench/hippodrome_stress/scale_query_adapters.py's
# (elastic), which engines.py calls; they are only shown here.

def quickwit(name):
    """The requests of an operation as [path, body]. The second request of latest_25 asks for every
    row at or after the time of the 25th, which the first one's reply gives."""
    sent = []

    def post(path, body):
        sent.append([path, body])
        last = {"_source": {"Timestamp": "the Timestamp of the 25th newest row", "SpanId": ""}}
        return {"hits": {"total": {"value": 0, "relation": "eq"}, "hits": [last] if len(sent) == 1 else []},
                "aggregations": {"v": {"buckets": [], "sum_other_doc_count": 0}}}

    elastic(name, post)
    return sent


def operation(engine, name):
    if name in UNSUPPORTED.get(engine, {}):
        return None
    return {"clickhouse": clickhouse, "duckdb": duckdb, "opensearch": opensearch, "loki": loki,
            "quickwit": quickwit}[engine](name)


if __name__ == "__main__":
    for engine in ENGINES:
        print(f"== {engine}")
        for name in QUERIES:
            op = operation(engine, name)
            if op is None:
                print(f"{IDS[name]} {name}: not asked: {UNSUPPORTED[engine][name]}")
            else:
                print(f"{IDS[name]} {name}: {op if isinstance(op, str) else json.dumps(op)}")
