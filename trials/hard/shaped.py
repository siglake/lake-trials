#!/usr/bin/env python3
"""The hard corpus's second question set, "shaped".

Forty-one questions in the shapes of Hippodrome's published queries (a word,
words together, any of several, a phrase, words that begin or end alike, a
word without another, a time range, a service, counts by a column, counts by
minute, the newest hundred, any hundred), with literals drawn from the hard
corpus's own words. They are asked beside the sixteen operations, never in
their place, and are kept in records of their own (shaped-*.json).

    shaped.py check
    shaped.py show    --engine quickwit|clickhouse|duckdb|opensearch|loki
    shaped.py truth   <dir of the corpus's Parquet files> <out dir> [--work DIR]
    shaped.py same    <truth file> <truth file>
    shaped.py answers --engine E --truth T [--truth-ascii A] --out DIR
    shaped.py timed   --engine E [--truth T] --ids G01,G02 --out DIR [--container C] [--rounds 3]
    shaped.py judge   --timed DIR --truth T [--field KEY]
    shaped.py record  --timed DIR [--answers answers.json] [--load load.json] --engine-name "..." --rows N --machine M -o record.json

shaped/queries.json holds each question's id, family (count, group_by, recent),
description and source_sql: what DuckDB is asked over a table `logs`, which
defines the meaning. There a word is matched between characters that are not
ASCII letters or digits, case ignored.

Truth. shaped/truth-1b.json.gz holds DuckDB's answers over the corpus's billion
rows where a word's edge is any character that is not a letter or digit of any
script (Unicode's Alphabetic, Nd, Nl and No: shaped/word_characters.txt), and
shaped/truth-1b-ascii-words.json.gz the answers by source_sql as written. Three
counts differ between the two (G10, G11, G22). Both were made for siglake's
release checks and are copied here. `truth` makes the same two files for
another corpus from its Parquet files: in memory for a small one such as the
ten-million-row smoke (shaped/truth-10m*.json.gz), and with --work in one pass
over the files for one that does not fit: shaped/truth-10b.json.gz and
shaped/truth-10b-ascii-words.json.gz, the ten billion rows, made that way after
`same` had held its result for the billion to the two files above.

An answer is compared as those checks compare it. A count or a grouping must be
the same rows. An ordered answer must also be in the order of its sort key
(rows that tie may come in any order). An ordered answer cut off by LIMIT must
have the same sort keys and the same rows above the last key kept. Where any
hundred rows are asked for there is no one right answer: the number of rows
returned must be the lesser of the limit and the count of rows that qualify.

`timed` asks by the hard corpus's rule: the engine stopped, the page cache
dropped, the engine started and ready, one cold request and five warm; three
rounds, the questions rotated; a deadline of 60 s a request. A sample's
request_ms runs from the sending of the request until the reply's body has been
read whole, before it is decoded or compared: the figure to set beside another
system's. Its ms runs on until the answer was decoded, put in the truth's shape
and compared, which for an answer of thousands of rows is the asker's own work
(the first records of this set held only ms). Without --truth the
answers are kept and `judge` compares them when there is a truth; with --field
`judge` sets a second truth beside the first.

Engines. quickwit: the forms of SearchBench's Quickwit adapter
(datadog-byoc/queries.dsl) with the hard corpus's literals. `show` and
`answers` need a running Quickwit and nothing else. Its `timed` took the stop,
start, readiness and counters from the runner Quickwit's sixteen were asked by,
which is not in this tree (trials/README.md), so `timed --engine quickwit`
stops and says so.
clickhouse, duckdb, opensearch: the tables their SearchBench adapters set up
(env.sh, load.sh), asked in the forms of the adapters' query files and
stopped, started and accounted for by hard/engines.py as for the sixteen
(shaped_trial.sh runs them). loki: Grafana Loki as hard/loki.sh sets it up,
asked in LogQL (the class Loki below says how each shape is written). Where a
grouping has no LIMIT every group is asked
for, and an answer is refused unless the engine says none was left out. A
question an engine cannot be asked is not asked in some nearby form: `show`
prints why.
"""
import argparse
import calendar
import gzip
import hashlib
import json
import math
import os
import re
import socket
import statistics
import subprocess
import sys
import time
import uuid
from urllib import error, request
from urllib.parse import urlencode

HERE = os.path.dirname(os.path.abspath(__file__))
SET = os.path.join(HERE, "shaped")
FAMILIES = ("count", "group_by", "recent")

EDGE = "[^A-Za-z0-9]"
LEAD, TRAIL = "(?:^|" + EDGE + ")", "(?:" + EDGE + "|$)"
CALL = r"regexp_matches\(body, '([^']*)', 'i'\)"
CALL_ = CALL.replace("(", "(?:", 1).replace(r"\(?:", r"\(")  # the same, capturing nothing
ROW_COLUMNS = '"timestamp", service_name, severity_text, body'
MINUTE = "date_trunc('minute', \"timestamp\") AS minute, count(*) AS cnt"


class Unsupported(Exception):
    """The engine has no way to ask this question; the reason is the message."""


# ---------------------------------------------------------------- the questions

def _pattern(text):
    lead, trail = text.startswith(LEAD), text.endswith(TRAIL)
    core = text[len(LEAD) if lead else 0:len(text) - (len(TRAIL) if trail else 0)]
    words = core.split(EDGE + "+")
    if not all(re.fullmatch(r"[a-z0-9]+", w) for w in words):
        raise ValueError(f"not a pattern of words: {text}")
    if lead and trail:
        return ["word", words[0]] if len(words) == 1 else ["phrase", words]
    if len(words) == 1 and lead:
        return ["prefix", words[0]]
    if len(words) == 1 and trail:
        return ["suffix", words[0]]
    raise ValueError(f"not a pattern of words: {text}")


def _pattern_sql(clause):
    kind, value = clause
    text = {"word": lambda: LEAD + value + TRAIL, "phrase": lambda: LEAD + (EDGE + "+").join(value) + TRAIL,
            "prefix": lambda: LEAD + value, "suffix": lambda: value + TRAIL}[kind]()
    return f"regexp_matches(body, '{text}', 'i')"


def _where(text):
    out, rest = [], text
    while rest:
        if m := re.match(CALL, rest):
            out.append(_pattern(m[1]))
        elif m := re.match(r"NOT \(" + CALL + r"\)", rest):
            out.append(["not", _pattern(m[1])])
        elif m := re.match(r"\((" + CALL_ + r"(?: OR " + CALL_ + r")+)\)", rest):
            out.append(["any", [_pattern(p) for p in re.findall(CALL, m[1])]])
        elif m := re.match(r"\"timestamp\" BETWEEN '([^']+)' AND '([^']+)'", rest):
            out.append(["time", m[1], m[2]])
        elif m := re.match(r"service_name = '([^']+)'", rest):
            out.append(["service", m[1]])
        else:
            raise ValueError(f"not a condition this set has: {rest}")
        rest = rest[m.end():]
        if rest:
            if not rest.startswith(" AND "):
                raise ValueError(f"conditions not joined by AND: {rest}")
            rest = rest[5:]
    return out


def _where_sql(clauses):
    parts = []
    for clause in clauses:
        kind = clause[0]
        if kind == "not":
            parts.append("NOT (" + _pattern_sql(clause[1]) + ")")
        elif kind == "any":
            parts.append("(" + " OR ".join(_pattern_sql(c) for c in clause[1]) + ")")
        elif kind == "time":
            parts.append(f"\"timestamp\" BETWEEN '{clause[1]}' AND '{clause[2]}'")
        elif kind == "service":
            parts.append(f"service_name = '{clause[1]}'")
        else:
            parts.append(_pattern_sql(clause))
    return " AND ".join(parts)


def parse(question):
    """The question with what its source_sql asks, taken apart: where (a list of
    conditions, all to hold), select (count, group, minute, rows), by (the
    grouping columns), order (None, cnt, minute, timestamp) and limit."""
    sql = question["source_sql"]
    m = re.fullmatch(r"SELECT (.+?) FROM logs WHERE (.+?)(?: GROUP BY (.+?))?(?: ORDER BY (.+?))?(?: LIMIT (\d+))?", sql)
    if not m:
        raise ValueError(f"{question['id']}: not a statement this set has")
    columns, where, group, order, limit = m.groups()
    q = dict(question, where=_where(where), by=[], limit=int(limit) if limit else None,
             order={None: None, "cnt DESC": "cnt", "minute": "minute", '"timestamp" DESC': "timestamp"}[order])
    if columns == "count(*)":
        q["select"] = "count"
    elif columns == MINUTE:
        q["select"] = "minute"
    elif columns == ROW_COLUMNS:
        q["select"] = "rows"
    else:
        q["select"], q["by"] = "group", group.split(", ")
        if columns != group + ", count(*) AS cnt":
            raise ValueError(f"{question['id']}: not a grouping this set has")
    q["width"] = {"count": 1, "minute": 2, "rows": 4, "group": len(q["by"]) + 1}[q["select"]]
    # What was understood, written out again, must be the statement itself.
    again = "SELECT " + columns + " FROM logs WHERE " + _where_sql(q["where"])
    again += {"count": "", "rows": "", "minute": " GROUP BY minute", "group": " GROUP BY " + ", ".join(q["by"])}[q["select"]]
    again += {None: "", "cnt": " ORDER BY cnt DESC", "minute": " ORDER BY minute", "timestamp": ' ORDER BY "timestamp" DESC'}[q["order"]]
    again += f" LIMIT {q['limit']}" if q["limit"] else ""
    if again != sql or (group is None) != (q["select"] in ("count", "rows")) or (q["select"] == "minute") != (group == "minute"):
        raise ValueError(f"{question['id']}: read as something other than what it says")
    return q


def questions():
    with open(os.path.join(SET, "queries.json")) as f:
        return [parse(q) for q in json.load(f)]


def load_truth(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return {t["id"]: t for t in json.load(f)}


# ---------------------------------------------------------------- comparing

STAMP = re.compile(r"^(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.(\d+))?(?:Z|\+00(?::00)?)?$")


def stamp(value):
    """A time as an engine printed it, as {"us": microseconds since 1970}."""
    if isinstance(value, str):
        m = STAMP.match(value)
        if not m:
            raise ValueError(f"not a time: {value!r}")
        seconds = calendar.timegm(tuple(int(x) for x in m.groups()[:6]) + (0, 0, 0))
        return {"us": seconds * 1_000_000 + int((m[7] or "0").ljust(6, "0")[:6])}
    raise ValueError(f"not a time: {value!r}")


def key(row):
    return json.dumps(row, sort_keys=True)


def compare(q, rows, expected):
    """None when the answer is the expected one, or what differs."""
    want = expected["rows"]
    if expected["kind"] == "qualifying_rows":
        n = min(q["limit"], want[0][0])
        return None if len(rows) == n else f"{len(rows)} rows, expected {n} of the {want[0][0]} that qualify"
    if len(rows) != len(want):
        return f"{len(rows)} rows, expected {len(want)}"
    if not expected["ordered"] or q["limit"] is None:
        if sorted(map(key, rows)) != sorted(map(key, want)):
            return "different rows"
        if expected["ordered"]:
            # Rows that tie may come in any order: the sort key must agree.
            column = 0 if q["order"] == "minute" else q["width"] - 1
            if [key(r[column]) for r in rows] != [key(r[column]) for r in want]:
                return "different order"
        return None
    # Ordered and cut off: rows tied with the last one kept are interchangeable.
    column = 0 if q["family"] == "recent" else q["width"] - 1
    if [key(r[column]) for r in rows] != [key(r[column]) for r in want]:
        return "different sort keys"
    last = key(want[-1][column]) if want else None
    if sorted(key(r) for r in rows if key(r[column]) != last) != sorted(key(r) for r in want if key(r[column]) != last):
        return "different rows above the cut"
    return None


def digest(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def shown(rows, other=None):
    """An answer small enough to read, or what there is to say of a large one."""
    if len(json.dumps(rows, ensure_ascii=False)) <= 3000:
        return rows
    out = {"rows": len(rows), "sha256": digest(rows), "first": rows[:3]}
    if other is not None:
        theirs = set(map(key, other))
        out["not_in_the_other"] = [r for r in rows if key(r) not in theirs][:5]
    return out


# ---------------------------------------------------------------- engines

class Quickwit:
    """Through the Elasticsearch-compatible API, in the forms of SearchBench's
    datadog-byoc/queries.dsl. Body is tokenized by Quickwit's default tokenizer:
    a word is a run of letters and digits of any script, lowercased."""
    name = "quickwit"
    url = "http://127.0.0.1:7280"
    path = "/api/v1/_elastic/otel_logs/_search"
    FIELD = {"severity_text": "SeverityText", "service_name": "ServiceName", "scope_name": "ScopeName"}
    # No grouping column has more values than this in the hard corpus (its contract's caps).
    EVERY = {"severity_text": 100, "service_name": 36_865, "scope_name": 4_096}

    def _clause(self, clause):
        kind, value = clause[0], clause[1]
        if kind == "word":
            return {"match": {"Body": value}}
        if kind == "phrase":
            return {"match_phrase": {"Body": " ".join(value)}}
        if kind == "prefix":
            return {"prefix": {"Body": value}}
        if kind == "suffix":
            return {"wildcard": {"Body": "*" + value}}
        if kind == "any":
            return {"bool": {"should": [self._clause(c) for c in value], "minimum_should_match": 1}}
        raise ValueError(kind)

    def _query(self, where):
        must = [self._clause(c) for c in where if c[0] in ("word", "phrase", "prefix", "suffix", "any")]
        must_not = [self._clause(c[1]) for c in where if c[0] == "not"]
        narrowed = [{"term": {"ServiceName": c[1]}} for c in where if c[0] == "service"]
        narrowed += [{"range": {"Timestamp": {"gte": c[1].replace(" ", "T"), "lte": c[2].replace(" ", "T")}}}
                     for c in where if c[0] == "time"]
        if len(must) == 1 and not must_not and not narrowed:
            return must[0]
        query = {"must": must}
        if must_not:
            query["must_not"] = must_not
        if narrowed:
            query["filter"] = narrowed
        return {"bool": query}

    def request(self, q):
        body = {"query": self._query(q["where"])}
        if q["select"] == "count":
            body.update(size=0, track_total_hits=True)
        elif q["select"] == "rows":
            body.update(size=q["limit"], _source=["Timestamp", "ServiceName", "SeverityText", "Body"])
            if q["order"] == "timestamp":
                body["sort"] = [{"Timestamp": "desc"}]
        elif q["select"] == "minute":
            body.update(size=0, aggs={"by": {"date_histogram": {
                "field": "Timestamp", "min_doc_count": 1, "order": {"_key": "asc"}, "fixed_interval": "60s"}}})
        else:
            aggs = None
            for depth, column in reversed(list(enumerate(q["by"]))):
                terms = {"field": self.FIELD[column], "size": self.EVERY[column]}
                if depth == 0 and q["order"] == "cnt":
                    terms["order"] = {"_count": "desc"}
                    if q["limit"]:
                        # The largest few, counted from every split's whole list and not from its largest few.
                        terms.update(size=q["limit"], shard_size=self.EVERY[column])
                level = {"terms": terms}
                if aggs:
                    level["aggs"] = aggs
                aggs = {"by": level}
            if q["limit"] and q["order"] != "cnt":
                raise Unsupported("a grouping cut off without an order")
            body.update(size=0, aggs=aggs)
        return body

    def rows(self, q, reply):
        if reply.get("timed_out") or reply.get("error") or reply.get("_shards", {}).get("failed", 0):
            raise ValueError(str(reply)[:1000])
        if q["select"] == "count":
            total = reply["hits"]["total"]
            if total["relation"] != "eq":
                raise ValueError("Incomplete hit count")
            return [[total["value"]]]
        if q["select"] == "rows":
            return [[stamp(h["_source"]["Timestamp"]), h["_source"].get("ServiceName"), h["_source"].get("SeverityText"),
                     h["_source"].get("Body")] for h in reply["hits"]["hits"]]
        top = reply["aggregations"]["by"]
        if q["select"] == "minute":
            return [[{"us": int(b["key"]) * 1000}, b["doc_count"]] for b in top["buckets"]]

        def walk(agg, depth, prefix):
            whole = depth > 0 or not q["limit"]
            if (whole and agg.get("sum_other_doc_count")) or agg.get("doc_count_error_upper_bound"):
                raise ValueError("Truncated or approximate term histogram")
            for bucket in agg["buckets"]:
                if depth + 1 < len(q["by"]):
                    yield from walk(bucket["by"], depth + 1, prefix + [bucket["key"]])
                else:
                    yield prefix + [bucket["key"], bucket["doc_count"]]
        return list(walk(top, 0, []))

    def send(self, q, deadline):
        return fetch(self.url + self.path, self.request(q), deadline), {}

    def decode(self, raw):
        return json.loads(raw), {}

    def open(self):
        pass

    def settle(self, block):
        pass

    # The timed run's stop, drop, start and readiness, and its read counters, were those of the
    # runner Quickwit's sixteen were asked by. That runner is not in this tree.
    def attach(self, container):
        raise SystemExit("quickwit: `timed` stopped, started and read the counters of the searcher through the runner "
                         "Quickwit's sixteen were asked by, which is not in this tree (trials/README.md)")


# ------------------------------------------------ engines set up by their adapters
# ClickHouse, DuckDB and OpenSearch as their SearchBench adapters set them up
# (trials/hard/env.sh, load.sh): stopped, started and accounted for by
# hard/engines.py, the sixteen's own, and asked in the forms of the adapters'
# query files (clickhouse/queries-pr17.sql, duckdb-parquet/queries.sql,
# opensearch/queries.dsl) with the hard corpus's literals.

_SQL_COLUMN = {"severity_text": "SeverityText", "service_name": "ServiceName", "scope_name": "ScopeName"}


def _sql(q, forms, count, minute):
    words = [c[1] for c in q["where"] if c[0] == "word"]
    parts = [f"ServiceName = '{c[1]}'" for c in q["where"] if c[0] == "service"]
    if len(words) == 1:
        parts.append(forms["word"](words[0]))
    elif words:
        parts.append(forms["all"](words))
    for c in q["where"]:
        if c[0] == "any":
            if any(x[0] != "word" for x in c[1]):
                raise Unsupported("any of several that are not all words")
            parts.append(forms["any"]([x[1] for x in c[1]]))
        elif c[0] in ("phrase", "prefix", "suffix"):
            parts.append(forms[c[0]](" ".join(c[1]) if c[0] == "phrase" else c[1]))
        elif c[0] == "not":
            if c[1][0] != "word":
                raise Unsupported("without something that is not a word")
            parts.append("NOT " + forms["word"](c[1][1]))
    parts += [f"Timestamp BETWEEN '{c[1]}' AND '{c[2]}'" for c in q["where"] if c[0] == "time"]
    where = " WHERE " + " AND ".join(parts)
    if q["select"] == "count":
        return f"SELECT {count} FROM otel_logs" + where
    if q["select"] == "rows":
        return ("SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs" + where
                + (" ORDER BY Timestamp DESC" if q["order"] else "") + f" LIMIT {q['limit']}")
    if q["select"] == "minute":
        return f"SELECT {minute} AS minute, {count} AS cnt FROM otel_logs" + where + " GROUP BY minute ORDER BY minute"
    by = ", ".join(_SQL_COLUMN[c] for c in q["by"])
    return (f"SELECT {by}, {count} AS cnt FROM otel_logs" + where + f" GROUP BY {by}"
            + (" ORDER BY cnt DESC" if q["order"] else "") + (f" LIMIT {q['limit']}" if q["limit"] else ""))


def _sql_rows(q, data):
    """A SQL engine's rows in the truth's shape: times as microseconds, counts as numbers."""
    if q["select"] == "count":
        return [[int(data[0][0])]]
    if q["select"] == "rows":
        return [[stamp(r[0]), r[1], r[2], r[3]] for r in data]
    if q["select"] == "minute":
        return [[stamp(r[0]), int(r[1])] for r in data]
    return [list(r[:-1]) + [int(r[-1])] for r in data]


def _list(words):
    return "[" + ", ".join(f"'{w}'" for w in words) + "]"


class _Meter:
    """CPU seconds of an engine's process between two readings, in the shape the sixteen's runner gives."""

    def __init__(self, read):
        self._read = read

    def usage_us(self):
        seconds = self._read()
        return None if seconds is None else seconds * 1e6

    def interval(self, prior):
        now = self.usage_us()
        return {"cpu_seconds": None if prior is None or now is None else (now - prior) / 1e6}


class _Adapted:
    def __init__(self):
        sys.path.insert(0, HERE)
        import engines
        self._engines, self.inner = engines, engines.engine(self.name)

    def open(self):
        self.inner.start()

    def reset(self):
        """The hard corpus's rule: the process stopped, the page cache dropped, started and ready."""
        self.inner.stop()
        subprocess.run(["sudo", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"], check=True)
        began = time.monotonic()
        self.inner.start()
        return {"startup_ms": (time.monotonic() - began) * 1000}

    def counters(self):
        return {}

    def cpu(self):
        return _Meter(self.inner.cpu)

    def settle(self, block):
        pass

    def describe(self):
        return self.inner.describe()


class ClickHouse(_Adapted):
    """The table of clickhouse/create.sql: a text index on Body (tokenizer
    splitByNonAlpha over lower(Body), phrase search), ordered by (ServiceName,
    Timestamp). A token there is a run of ASCII letters and digits and of bytes
    that are not ASCII."""
    name = "clickhouse"
    _TOKENS = ("(SELECT groupUniqArray(token) FROM mergeTreeTextIndex(currentDatabase(), otel_logs, text_idx)"
               " WHERE startsWith(token, '{}'))")

    def request(self, q):
        return _sql(q, {
            "word": lambda w: f"hasToken(Body, '{w}')",
            "all": lambda ws: f"hasAllTokens(Body, {_list(ws)})",
            "any": lambda ws: f"hasAnyTokens(Body, {_list(ws)})",
            "phrase": lambda text: f"matchPhrase(Body, '{text}')",
            "prefix": lambda w: f"hasAnyTokens(Body, {self._TOKENS.format(w)})",
            "suffix": lambda w: f"position(lower(Body), '{w}') > 0 AND arrayExists(x -> endsWith(x, '{w}'), tokens(lower(Body), 'splitByNonAlpha'))",
        }, "count()", "toStartOfMinute(Timestamp)")

    def send(self, q, deadline):
        # What engines.py's _post sends, with the reply left as it was read.
        query_id = str(uuid.uuid4())
        params = dict(self.inner.settings, default_format="JSONCompact", output_format_json_quote_64bit_integers=0,
                      query_id=query_id)
        try:
            return self._engines._http(self.inner.url + "?" + urlencode(params), self.request(q).encode(),
                                       deadline), {"query_id": query_id}
        except self._engines.Refused as ex:
            raise Refused(str(ex)) from None

    def decode(self, raw):
        return (json.loads(raw)["data"] if raw.strip() else []), {}

    def rows(self, q, reply):
        return _sql_rows(q, reply)

    def settle(self, block):
        """What system.query_log says of a block's requests, read after them and beside the measurement."""
        try:
            said = self.inner.account([s["query_id"] for s in block if s.get("query_id")])
        except Exception as ex:
            print("account failed:", repr(ex)[:300], flush=True)
            return
        for sample in block:
            mine = said.get(sample.get("query_id"))
            if mine:
                sample["reads"] = {"gets": mine["gets"], "bytes": mine["bytes"]}
                sample.update(engine_ms=mine["engine_ms"], engine_cpu_seconds=mine["engine_cpu_seconds"])


class DuckDB(_Adapted):
    """The adapter's view otel_logs over one sorted Parquet file on S3, no index.
    Words are matched by the adapter's helpers (duckdb-parquet/macros.sql), whose
    tokens are runs of ASCII letters and digits of lower(Body)."""
    name = "duckdb"

    def request(self, q):
        return _sql(q, {
            "word": lambda w: f"sb_term(Body, '{w}')",
            "all": lambda ws: f"sb_all(Body, {_list(ws)})",
            "any": lambda ws: f"sb_any(Body, {_list(ws)})",
            "phrase": lambda text: f"sb_phrase(Body, '{text}')",
            "prefix": lambda w: f"sb_prefix(Body, '{w}')",
            "suffix": lambda w: f"sb_suffix(Body, '{w}')",
        }, "count()", "make_timestamptz(epoch_ns(Timestamp) // 60000000000 * 60000000)")

    def send(self, q, deadline):
        # What engines.py's _rpc sends to the adapter's worker, read to the end of the answer and left as it was read.
        message = {"command": "query", "config": self.inner.config, "sql": self.request(q)}
        raw, marks = bytearray(), []
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(deadline)
            sock.connect(os.path.join(self.inner.state, "worker.sock"))
            sock.sendall((json.dumps(message) + "\n").encode())
            while True:
                data = sock.recv(1 << 20)
                if not data:
                    break
                raw += data
                marks.append((len(raw), time.monotonic()))
        raw = bytes(raw)
        # The answer is the lines of rows. The last line is the worker's account of the request, which it
        # makes up after the answer is sent (with the HTTP log on, by reading that log through). The clock
        # stops when the last byte of the rows had been read; an answer of no rows has only the account.
        end = raw.rstrip(b"\n").rfind(b"\n") + 1
        return raw, ({"replied_at": next(at for size, at in marks if size >= end)} if end else {})

    def decode(self, raw):
        rows, said = [], None
        for line in raw.decode().splitlines():
            if not line.strip():
                continue
            reply = json.loads(line)
            if "error" in reply:
                raise Refused(reply["error"])
            if "rows" in reply:
                rows.extend(reply["rows"])
            else:
                said = reply
        if not said or "elapsed" not in said:
            raise Refused("the worker closed the connection before the end of the answer")
        account = {"engine_ms": said["elapsed"] * 1000}
        if "http_gets" in said:
            account["reads"] = {"gets": said["http_gets"], "bytes": said["http_bytes"]}
        return rows, account

    def rows(self, q, reply):
        return _sql_rows(q, reply)


class OpenSearch(_Adapted):
    """The index of opensearch/config/index_mapping_lean.json: Body split on
    whitespace, punctuation and symbols and lowercased, Timestamp sent by the
    adapter's loader as epoch milliseconds. The requests are Quickwit's above,
    which are SearchBench's Elasticsearch forms, with the minute as OpenSearch's
    query file has it, a range's ends written to the millisecond and one more
    group asked of a shard where the largest groups of a column are wanted."""
    name = "opensearch"
    NO_MICROSECONDS = ("the adapter's loader (opensearch/ingest.py) sends Timestamp as epoch milliseconds, so the "
                       "index holds neither the microseconds the answer is made of nor their order within a millisecond")

    def __init__(self):
        super().__init__()
        self._forms = Quickwit()

    def request(self, q):
        if q["select"] == "rows" and q["order"]:
            raise Unsupported(self.NO_MICROSECONDS)
        body = self._forms.request(q)
        for narrowed in body["query"].get("bool", {}).get("filter", []):
            for side, at in narrowed.get("range", {}).get("Timestamp", {}).items():
                # A range's ends are instants. Given to the second, as Quickwit's form has them, OpenSearch takes
                # the later end for the whole of that second: G21 then counted the row 870 ms after its end. They
                # are written here to the millisecond, which is as fine as the index's times are.
                narrowed["range"]["Timestamp"][side] = at + ".000"
        if q["select"] == "minute":
            body["aggs"]["by"]["date_histogram"] = {"field": "Timestamp", "calendar_interval": "minute", "min_doc_count": 1,
                                                    "order": {"_key": "asc"}}
        terms = body.get("aggs", {}).get("by", {}).get("terms") or {}
        if "shard_size" in terms:
            # The largest groups of a column, counted from every shard's whole list. OpenSearch takes a shard that
            # returns as many groups as it was asked for as one that may have been cut short, and says so in
            # doc_count_error_upper_bound, which rows() refuses; the column has exactly as many values as
            # Quickwit's form asks for, so one more is asked here and the answer is whole and known to be.
            terms["shard_size"] += 1
        return body

    def counters(self):
        gets, fetched = self.inner.counters()
        return {"gets": gets, "bytes": fetched}

    def send(self, q, deadline):
        try:
            return self._engines._http(
                f"{self.inner.base}/{self.inner.index}/_search?request_cache=false&allow_partial_search_results=false",
                json.dumps(self.request(q)).encode(), deadline, {"Content-Type": "application/json"}), {}
        except self._engines.Refused as ex:
            raise Refused(str(ex)) from None

    def decode(self, raw):
        reply = json.loads(raw)
        return reply, {"engine_ms": reply.get("took")}

    def rows(self, q, reply):
        shards = reply.get("_shards") or {}
        if reply.get("timed_out") or shards.get("failed") or shards.get("successful") != shards.get("total"):
            raise ValueError(f"partial answer: {shards}")
        if q["select"] == "rows":
            # Any hundred rows: only their number is compared. The time is the index's millisecond.
            def when(value):
                return stamp(value) if isinstance(value, str) else {"us": int(value) * 1000}
            return [[when(h["_source"]["Timestamp"]), h["_source"].get("ServiceName"), h["_source"].get("SeverityText"),
                     h["_source"].get("Body")] for h in reply["hits"]["hits"]]
        return self._forms.rows(q, reply)


class Loki(_Adapted):
    """Grafana Loki, loaded through its OTLP endpoint and set up by hard/loki.sh
    (hard/loki/loki.yaml). body is the log line and service_name the one stream
    label; severity_text and scope_name are structured metadata, kept with each
    line. Loki has no index of the text: a word is matched by reading the lines
    of the streams and the time range asked for, here with source_sql's own
    regular expression (RE2 there and here), behind a plain case-blind search
    for the words themselves, which is how LogQL is written to be fast and
    changes nothing in what matches.

    A count is an instant query of count_over_time, whose window is
    (time - range, time]. A question without a time range is asked over the
    corpus's own 90 days, since Loki asks for a range in every query. BETWEEN
    is closed at both ends and a range is a whole number of milliseconds, so a
    count is asked from one second before the range's start and the lines
    before the start are left out by their own timestamps (label_format with
    __timestamp__). Counts by minute are the same count grouped by a label
    made of each line's timestamp, its whole minutes since 1970: a range query
    in steps of a minute would be the usual way, but its windows are open at
    their start and closed at their end, which puts a line on a whole minute
    into the minute before, and an offset of a nanosecond to mend that returns
    nothing. LogQL orders a vector by its values only (sort, sort_desc), so the
    minutes are put in order by the asker. Rows are a log query, newest first;
    Loki returns them by stream, each stream's newest first, and the asker
    merges the streams."""
    name = "loki"
    STREAMS = '{service_name=~".+"}'
    CORPUS = (1758585600, 1758585600 + 90 * 86400)   # 2025-09-23T00:00:00Z and 90 days on, in seconds

    @staticmethod
    def _exact(clause):
        kind, value = clause
        return {"word": lambda: LEAD + value + TRAIL, "phrase": lambda: LEAD + (EDGE + "+").join(value) + TRAIL,
                "prefix": lambda: LEAD + value, "suffix": lambda: value + TRAIL}[kind]()

    @staticmethod
    def _first(clause):
        return clause[1][0] if clause[0] == "phrase" else clause[1]

    def _pipeline(self, where):
        """(the stream selector, the line filters, the time range in seconds or None)."""
        streams, lines, between = self.STREAMS, "", None
        for clause in where:
            kind = clause[0]
            if kind == "service":
                streams = '{service_name="%s"}' % clause[1]
            elif kind == "time":
                between = (stamp(clause[1])["us"] // 1_000_000, stamp(clause[2])["us"] // 1_000_000)
            elif kind == "any":
                lines += (" |~ `(?i)" + "|".join(self._first(c) for c in clause[1]) + "`"
                          + " |~ `(?i)" + "|".join("(?:" + self._exact(c) + ")" for c in clause[1]) + "`")
            elif kind == "not":
                lines += " !~ `(?i)" + self._exact(clause[1]) + "`"
            else:
                lines += " |~ `(?i)" + self._first(clause) + "` |~ `(?i)" + self._exact(clause) + "`"
        return streams, lines, between

    def request(self, q):
        streams, lines, between = self._pipeline(q["where"])
        begin, end = between or self.CORPUS
        if q["select"] == "rows":
            # start is the first nanosecond wanted and end the first one not wanted.
            return {"requests": [{"path": "/loki/api/v1/query_range", "params": {
                "query": streams + lines, "direction": "backward", "limit": str(q["limit"]),
                "start": str(begin * 10**9), "end": str(end * 10**9 + (1 if between else 0))}}]}
        made = "minute=`{{ div (unixEpoch __timestamp__) 60 }}`" if q["select"] == "minute" else ""
        if between:
            made = f"since_start=`{{{{ sub (unixEpochNanos __timestamp__) {begin * 10**9} }}}}`" + ("," + made if made else "")
            window, at = f" | label_format {made} | since_start >= 0 [{end - begin + 1}s]", end * 10**9
        else:
            window, at = (f" | label_format {made}" if made else "") + f" [{end - begin}s]", end * 10**9 - 1
        counted = f"count_over_time({streams}{lines}{window})"
        if q["select"] == "count":
            query = f"sum({counted})"
        elif q["select"] == "minute":
            query = f"sum by (minute) ({counted})"
        else:
            query = f"sum by ({', '.join(q['by'])}) ({counted})"
            if q["limit"]:
                if q["order"] != "cnt":
                    raise Unsupported("a grouping cut off without an order")
                query = f"topk({q['limit']}, {query})"
            if q["order"] == "cnt":
                query = f"sort_desc({query})"
        return {"requests": [{"path": "/loki/api/v1/query", "params": {"query": query, "time": str(at)}}]}

    def send(self, q, deadline):
        began, raws = time.monotonic(), []
        for form in self.request(q)["requests"]:
            left = deadline - (time.monotonic() - began)
            if left <= 0:
                raise TimeoutError("the deadline passed between the question's requests")
            try:
                raws.append(self.inner.query(form, left)[0])
            except self._engines.Refused as ex:
                raise Refused(str(ex)) from None
        return raws, {"replied_at": time.monotonic()}

    def decode(self, raws):
        replies = [json.loads(raw) for raw in raws]
        said = [self.inner.said(r) for r in replies if r.get("status") == "success"]
        more = {"engine_ms": sum(x["engine_ms"] for x in said), "lines_read": sum(x["lines_read"] or 0 for x in said)}
        if said and all(x["gets"] is not None and x["bytes"] is not None for x in said):
            more["reads"] = {"gets": sum(x["gets"] for x in said), "bytes": sum(x["bytes"] for x in said)}
        return replies, more

    def rows(self, q, replies):
        for reply in replies:
            if reply.get("status") != "success":
                raise ValueError(str(reply)[:1000])
        if q["select"] == "rows":
            found = [[{"us": int(at) // 1000}, s["stream"].get("service_name"), s["stream"].get("severity_text", ""), line,
                      int(at)] for s in replies[0]["data"]["result"] for at, line in s["values"]]
            found.sort(key=lambda row: -row[4])   # Loki gives each stream's lines newest first; the streams are merged here
            return [row[:4] for row in found]
        result = replies[0]["data"]["result"]
        if q["select"] == "minute":
            return sorted(([{"us": int(r["metric"]["minute"]) * 60_000_000}, int(r["value"][1])] for r in result),
                          key=lambda row: row[0]["us"])
        if q["select"] == "count":
            if len(result) > 1:
                raise ValueError(f"{len(result)} values where one was asked for")
            return [[int(result[0]["value"][1]) if result else 0]]   # no value is how Loki answers a count of nothing
        return [[r["metric"].get(column, "") for column in q["by"]] + [int(r["value"][1])] for r in result]


ENGINES = {"quickwit": Quickwit, "clickhouse": ClickHouse, "duckdb": DuckDB, "opensearch": OpenSearch, "loki": Loki}


def show(args):
    engine = ENGINES[args.engine].__new__(ENGINES[args.engine])   # the forms alone: nothing is started or reached
    if args.engine == "opensearch":
        engine._forms = Quickwit()
    print(f"== {args.engine}")
    for q in questions():
        try:
            form = engine.request(q)
        except Unsupported as ex:
            print(q["id"], "not asked:", ex)
            continue
        print(q["id"], form if isinstance(form, str) else json.dumps(form))


class Refused(Exception):
    pass


def fetch(url, body, timeout):
    """The reply's body as it was read, whole and not decoded."""
    req = request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with request.urlopen(req, timeout=timeout) as response:
            return response.read()
    except error.HTTPError as ex:
        raw = ex.read()
        if ex.code in (408, 504):
            raise TimeoutError(f"HTTP {ex.code}: {raw[:700]!r}") from ex
        raise Refused(f"HTTP {ex.code}: {raw[:700].decode(errors='replace')}") from ex


# ---------------------------------------------------------------- truth

def _plain(value):
    import datetime
    if isinstance(value, datetime.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=datetime.timezone.utc)
        return {"us": calendar.timegm(value.utctimetuple()) * 1_000_000 + value.microsecond}
    return value


def truth_staged(args, wide_edge):
    """The same answers for a corpus too large to hold in memory, from one pass
    over its files. The pass keeps, in a DuckDB file under --work, every row
    that some pattern of the set matches (or that is of a service the set
    names), with one true-or-false column for each pattern by each meaning of a
    word, and where the row lies in its file. Each question is then its
    source_sql asked of those rows with the pattern's column in place of the
    pattern, and the bodies of the newest hundreds are read back from the files.

    A pattern's column is regexp_matches(body, pattern, 'i') as source_sql has
    it. A row of ASCII alone is first tested for the pattern's longest word
    with contains(lower(body), word), which such a row must pass to match, so
    the regular expression runs only where it can hold. `same` compares the
    result with a truth made the plain way."""
    import duckdb
    import glob
    qs = questions()
    patterns = {}
    for q in qs:
        if not any(c[0] in ("word", "phrase", "prefix", "suffix", "any", "service") for c in q["where"]):
            raise ValueError(f"{q['id']}: nothing a kept row would be kept for")
        for text in re.findall(CALL, q["source_sql"]):
            kind, value = _pattern(text)
            patterns.setdefault(text, max(value, key=len) if kind == "phrase" else value)
    column = {text: i for i, text in enumerate(patterns)}
    services = sorted({c[1] for q in qs for c in q["where"] if c[0] == "service"})
    files = sorted(glob.glob(os.path.join(args.parquet, "*.parquet")))
    if not files:
        raise SystemExit(f"no Parquet files in {args.parquet}")
    os.makedirs(args.work, exist_ok=True)
    con = duckdb.connect(os.path.join(args.work, "truth.duckdb"))
    con.execute("SET TimeZone='UTC'")
    con.execute(f"SET temp_directory='{os.path.join(args.work, 'tmp')}'")
    con.execute("SET preserve_insertion_order=false")
    listed = "[" + ", ".join("'" + f.replace("'", "''") + "'" for f in files) + "]"
    rows = con.execute(f"SELECT sum(num_rows) FROM parquet_file_metadata({listed})").fetchone()[0]
    if not con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'kept'").fetchone()[0]:
        started = time.time()
        inner, outer, any_of = [], [], []
        for text, word in patterns.items():
            k = column[text]
            inner.append(f"CASE WHEN wide THEN regexp_matches(Body, '{text}', 'i') WHEN contains(lb, '{word}') "
                         f"THEN regexp_matches(Body, '{text}', 'i') ELSE false END AS f{k}")
            inner.append(f"CASE WHEN wide THEN regexp_matches(Body, '{text.replace(EDGE, wide_edge)}', 'i') ELSE false END AS x{k}")
            outer.append(f"f{k}, CASE WHEN wide THEN x{k} ELSE f{k} END AS w{k}")
            any_of += [f"f{k}", f"x{k}"]
        named = ", ".join("'" + name + "'" for name in services) or "NULL"
        con.execute("DROP TABLE IF EXISTS hits")
        con.execute(f"""CREATE TABLE hits AS
            SELECT ts AS "timestamp", service_name, severity_text, scope_name, wide, file, rn, {", ".join(outer)}
            FROM (SELECT make_timestamp(epoch_us(Timestamp)) AS ts, ServiceName AS service_name, SeverityText AS severity_text,
                         ScopeName AS scope_name, wide, filename AS file, file_row_number AS rn, {", ".join(inner)}
                  FROM (SELECT *, lower(Body) AS lb, coalesce(regexp_matches(Body, '[^\\x{{0}}-\\x{{7F}}]'), false) AS wide
                        FROM read_parquet({listed}, filename = true, file_row_number = true)))
            WHERE wide OR service_name IN ({named}) OR {" OR ".join(any_of)}""")
        con.execute("CREATE TABLE kept AS SELECT count(*) AS n, count(*) FILTER (WHERE wide) AS wide FROM hits")
        print(json.dumps({"rows": rows, "pass_seconds": round(time.time() - started, 1)}), flush=True)
    kept, wide = con.execute("SELECT n, wide FROM kept").fetchone()
    print(json.dumps({"rows": rows, "rows_kept": kept, "rows_not_ascii": wide, "patterns": len(patterns)}), flush=True)

    both = {"truth.json": [], "truth-ascii-words.json": []}
    wanted = set()
    for q in qs:
        for name, meaning in (("truth-ascii-words.json", "f"), ("truth.json", "w")):
            sql = re.sub(CALL, lambda m: f"{meaning}{column[m.group(1)]}", q["source_sql"]).replace(" FROM logs ", " FROM hits ")
            if " FROM hits " not in sql or "regexp_matches" in sql:
                raise ValueError(f"{q['id']}: not rewritten")
            any_rows = q["select"] == "rows" and q["order"] is None
            if any_rows:
                sql = "SELECT count(*) FROM (" + re.sub(r"\s+LIMIT\s+\d+\s*$", "", sql.replace(ROW_COLUMNS, "rn")) + ")"
            elif q["select"] == "rows":
                sql = sql.replace(ROW_COLUMNS, '"timestamp", service_name, severity_text, file, rn')
            answer = [list(row) for row in con.execute(sql).fetchall()]
            if q["select"] == "rows" and not any_rows:
                wanted.update((row[3], row[4]) for row in answer)
            both[name].append({"id": q["id"], "kind": "qualifying_rows" if any_rows else "rows",
                               "ordered": q["order"] is not None, "rows": answer})
        print(q["id"], len(both["truth.json"][-1]["rows"]), flush=True)
    # The bodies of the rows the ordered answers name, read back from their files.
    bodies = {}
    if wanted:
        con.execute("CREATE OR REPLACE TEMP TABLE wanted (file VARCHAR, rn BIGINT)")
        con.executemany("INSERT INTO wanted VALUES (?, ?)", sorted(wanted))
        named = "[" + ", ".join("'" + f.replace("'", "''") + "'" for f in sorted({f for f, _ in wanted})) + "]"
        for file, rn, body in con.execute(f"""SELECT p.filename, p.file_row_number, p.Body
                FROM read_parquet({named}, filename = true, file_row_number = true) p
                JOIN wanted w ON p.filename = w.file AND p.file_row_number = w.rn""").fetchall():
            bodies[(file, rn)] = body
        if len(bodies) != len(wanted):
            raise SystemExit(f"{len(wanted)} rows wanted, {len(bodies)} read back")
    for entries in both.values():
        for q, entry in zip(qs, entries):
            if q["select"] == "rows" and entry["kind"] == "rows":
                entry["rows"] = [[row[0], row[1], row[2], bodies[(row[3], row[4])]] for row in entry["rows"]]
            entry["rows"] = [[_plain(v) for v in row] for row in entry["rows"]]
    for name, entries in both.items():
        with open(os.path.join(args.out, name), "w") as f:
            json.dump(entries, f, separators=(",", ":"), ensure_ascii=False)
            f.write("\n")
    with open(os.path.join(args.out, "truth-about.json"), "w") as f:
        json.dump({"rows": rows, "rows_not_ascii": wide, "rows_kept_by_the_pass": kept, "duckdb": duckdb.__version__,
                   "parquet": args.parquet, "made": "in one pass over the files (shaped.py truth --work)"}, f)
    differ = [a["id"] for a, b in zip(both["truth.json"], both["truth-ascii-words.json"])
              if sorted(map(key, a["rows"])) != sorted(map(key, b["rows"]))]
    print("truth done; the two meanings of a word differ for", differ, flush=True)


def same(args):
    """Two truth files hold the same answers, as an engine's answer would be held to either."""
    a, b = load_truth(args.one), load_truth(args.other)
    known = {q["id"]: q for q in questions()}
    bad = 0
    for ident, q in known.items():
        x, y = a[ident], b[ident]
        said = None
        if (x["kind"], x["ordered"]) != (y["kind"], y["ordered"]):
            said = "of different kinds"
        elif x["kind"] == "qualifying_rows":
            said = None if x["rows"] == y["rows"] else f"{x['rows']} against {y['rows']}"
        else:
            said = compare(q, x["rows"], y) or compare(q, y["rows"], x)
        bad += said is not None
        if said is not None:
            print(ident, "DIFFERS:", said, flush=True)
    print(f"{len(known) - bad} of {len(known)} answers the same")
    return 1 if bad else 0


def truth(args):
    """DuckDB's answers from the corpus's Parquet files, by both meanings of a word."""
    import duckdb
    ranges = []
    with open(os.path.join(SET, "word_characters.txt")) as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if line:
                first, _, last = line.partition("..")
                ranges.append((int(first, 16), int(last or first, 16)))
    wide_edge = "[^" + "".join("\\x{%X}" % a if a == b else "\\x{%X}-\\x{%X}" % (a, b) for a, b in ranges) + "]"
    os.makedirs(args.out, exist_ok=True)
    if args.work:
        return truth_staged(args, wide_edge)
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    started = time.time()
    con.execute(f"""CREATE TABLE logs AS SELECT make_timestamp(epoch_us(Timestamp)) AS "timestamp",
        ServiceName AS service_name, SeverityText AS severity_text, ScopeName AS scope_name, Body AS body,
        regexp_matches(Body, '[^\\x{{0}}-\\x{{7F}}]') AS wide FROM read_parquet('{args.parquet.rstrip("/")}/*.parquet')""")
    rows, wide = con.execute("SELECT count(*), count(*) FILTER (WHERE wide) FROM logs").fetchone()
    print(json.dumps({"rows": rows, "rows_not_ascii": wide, "read_seconds": round(time.time() - started, 1)}), flush=True)

    plain = _plain

    def again(match):
        # A row of ASCII alone has the same words by both meanings, so only the others are asked the wider pattern.
        return f"(CASE WHEN wide THEN regexp_matches(body, '{match.group(1).replace(EDGE, wide_edge)}', 'i') ELSE {match.group(0)} END)"

    both = {"truth.json": [], "truth-ascii-words.json": []}
    for q in questions():
        for name, sql in (("truth-ascii-words.json", q["source_sql"]), ("truth.json", re.sub(CALL, again, q["source_sql"]))):
            any_rows = q["select"] == "rows" and q["order"] is None
            if any_rows:
                sql = "SELECT count(*) FROM (" + re.sub(r"\s+LIMIT\s+\d+\s*$", "", sql) + ")"
            answer = [[plain(v) for v in row] for row in con.execute(sql).fetchall()]
            both[name].append({"id": q["id"], "kind": "qualifying_rows" if any_rows else "rows",
                               "ordered": q["order"] is not None, "rows": answer})
        a, b = both["truth.json"][-1]["rows"], both["truth-ascii-words.json"][-1]["rows"]
        print(q["id"], len(a), str(a[0])[:70] if a else "",
              "" if sorted(map(key, a)) == sorted(map(key, b)) else "DIFFERS by ASCII words: " + str(b[0])[:70], flush=True)
    for name, entries in both.items():
        with open(os.path.join(args.out, name), "w") as f:
            json.dump(entries, f, separators=(",", ":"), ensure_ascii=False)
            f.write("\n")
    with open(os.path.join(args.out, "truth-about.json"), "w") as f:
        json.dump({"rows": rows, "rows_not_ascii": wide, "duckdb": duckdb.__version__, "parquet": args.parquet}, f)
    print("truth done", flush=True)


# ---------------------------------------------------------------- answers

def answers(args):
    engine = ENGINES[args.engine]()
    engine.open()
    want = load_truth(args.truth)
    ascii_want = load_truth(args.truth_ascii) if args.truth_ascii else None
    os.makedirs(args.out, exist_ok=True)
    results = []
    for q in questions():
        entry = {"id": q["id"], "family": q["family"], "description": q["description"]}
        results.append(entry)
        try:
            body = engine.request(q)
        except Unsupported as ex:
            entry.update(status="unsupported", reason=str(ex))
            continue
        entry["request"] = body
        started = time.monotonic()
        try:
            rows = engine.rows(q, engine.decode(engine.send(q, args.deadline)[0])[0])
        except Refused as ex:
            entry.update(status="refused", error=str(ex))
            continue
        except (TimeoutError, socket.timeout) as ex:
            entry.update(status="timeout", error=str(ex))
            continue
        except (OSError, KeyError, ValueError, IndexError, TypeError) as ex:
            entry.update(status="timeout" if "timed out" in repr(ex).lower() else "error", error=repr(ex)[:1000])
            continue
        entry["ms"] = round((time.monotonic() - started) * 1000, 1)
        difference = compare(q, rows, want[q["id"]])
        entry.update(status="passed" if difference is None else "wrong_answer", rows=len(rows), sha256=digest(rows))
        if ascii_want:
            entry["equal_to_ascii_words_truth"] = compare(q, rows, ascii_want[q["id"]]) is None
            entry["truths_differ"] = (sorted(map(key, want[q["id"]]["rows"])) != sorted(map(key, ascii_want[q["id"]]["rows"])))
        if difference is not None:
            entry.update(difference=difference, answer=shown(rows, want[q["id"]]["rows"]),
                         expected=shown(want[q["id"]]["rows"], rows))
        print(q["id"], entry["status"], entry["ms"], difference or "", flush=True)
    asked = [r for r in results if r["status"] != "unsupported"]
    out = {"engine": args.engine, "set": "shaped", "questions": len(results), "asked": len(asked),
           "equal": sum(r["status"] == "passed" for r in results),
           "truth": os.path.basename(args.truth), "results": results}
    with open(os.path.join(args.out, "answers.json"), "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
        f.write("\n")
    for r in results:
        if r["status"] != "passed":
            print(r["id"], r["status"], r.get("reason") or r.get("error") or r.get("difference"), flush=True)
    print(f"{out['equal']} of {out['asked']} asked answers equal ({len(results)} questions)")


# ---------------------------------------------------------------- timed

def measure(engine, q, expected, mode, lifecycle, cpu, deadline_s, dest):
    before = engine.counters()
    prior = cpu.usage_us()
    started = time.monotonic()
    status, message, difference, rows, reply, said, replied = "error", None, None, None, None, {}, None
    try:
        raw, said = engine.send(q, deadline_s)
        replied = said.pop("replied_at", time.monotonic())   # the reply's body read whole; nothing decoded yet
        reply, more = engine.decode(raw)
        said = {**said, **more}
        rows = engine.rows(q, reply)
        if time.monotonic() > started + deadline_s:
            raise TimeoutError("End-to-end deadline expired")
        if expected is None:
            status = "answered"   # kept, to be compared when there is a truth (judge)
        else:
            difference = compare(q, rows, expected)
            status = "passed" if difference is None else "wrong_answer"
    except (TimeoutError, socket.timeout) as ex:
        status, message = "timeout", str(ex)
    except (OSError, Refused, KeyError, ValueError, IndexError, TypeError) as ex:
        message = repr(ex)[:1000]
        if "timed out" in message.lower() or "deadline" in message.lower():
            status = "timeout"
    elapsed = time.monotonic() - started
    cpu_seconds = cpu.interval(prior)["cpu_seconds"]
    said = dict(said)
    reads = said.pop("reads", None)
    if reads is None:
        try:
            after = engine.counters()
            reads = {k: after[k] - before.get(k, 0) for k in after} or None
        except (OSError, ValueError, TimeoutError):
            reads = None
    with gzip.open(dest, "wt", compresslevel=3) as out:
        json.dump({"request": engine.request(q), "response": reply, "normalized": rows}, out, ensure_ascii=False)
    # request_ms: from the sending of the request until its reply's body was read whole, before decoding or comparing.
    # ms runs on until the answer was decoded, put in the truth's shape and compared.
    return {"engine": engine.name, "set": "shaped", "query": q["id"], "family": q["family"], "status": status, "mode": mode,
            "ms": elapsed * 1000, "request_ms": None if replied is None else (replied - started) * 1000,
            "cpu_seconds": cpu_seconds, "reads": reads, "error": message, "difference": difference,
            "rows": None if rows is None else len(rows), "sha256": None if rows is None else digest(rows), **said, **lifecycle}


def timed(args):
    engine = ENGINES[args.engine]()
    if args.engine == "quickwit":
        if not args.container:
            raise SystemExit("quickwit: --container names the searcher to stop and start")
        engine.attach(args.container)
    else:
        engine.open()   # its description is asked of the running engine
    want = load_truth(args.truth) if args.truth else None
    ids = args.ids.split(",")
    active = [q for q in questions() if q["id"] in ids]
    if len(active) != len(ids) or args.rounds < 1 or args.warm < 0:
        raise SystemExit("ids not of the set, or no rounds")
    for q in active:
        engine.request(q)   # a question the engine cannot be asked is left out of --ids, with its reason in the record
    os.makedirs(args.out, exist_ok=False)
    about = {"engine": engine.name, "set": "shaped", "ids": [q["id"] for q in active], "rounds": args.rounds, "warm": args.warm,
             "deadline_s": args.deadline, "truth": os.path.basename(args.truth) if args.truth else None,
             "truth_sha256": hashlib.sha256(open(args.truth, "rb").read()).hexdigest() if args.truth else None,
             "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **engine.describe()}
    with open(os.path.join(args.out, "about.json"), "w") as f:
        json.dump(about, f, indent=1)
    with open(os.path.join(args.out, "samples.jsonl"), "x", buffering=1) as out:
        for block in range(args.rounds):
            shift = block * 5 % len(active)
            for q in active[shift:] + active[:shift]:
                lifecycle = engine.reset()
                cpu = engine.cpu()
                asked = []
                for attempt in range(args.warm + 1):
                    dest = os.path.join(args.out, f"{q['id']}-b{block + 1}-a{attempt + 1}.json.gz")
                    sample = measure(engine, q, want[q["id"]] if want else None, "cold" if attempt == 0 else "warm",
                                     lifecycle, cpu, args.deadline, dest)
                    sample.update(block=block + 1, attempt=attempt + 1)
                    asked.append(sample)
                    print(q["id"], sample["status"], round(sample["ms"], 2), flush=True)
                    if sample["status"] == "timeout":
                        # The next question starts a new process; warm requests after a timeout would not be warm.
                        break
                engine.settle(asked)
                for sample in asked:
                    print(json.dumps(sample, separators=(",", ":")), file=out)
    with open(os.path.join(args.out, "finished.json"), "w") as f:
        json.dump({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, f)
    print("TIMED-DONE", flush=True)


# ---------------------------------------------------------------- judge

def judge(args):
    """Compare the answers a timed run kept with a truth: one made after the run
    (the statuses are set from it), or, with --field, a second truth beside the
    first (each sample gains the field, true or false, and keeps its status)."""
    want = load_truth(args.truth)
    known = {q["id"]: q for q in questions()}
    path = os.path.join(args.timed, "samples.jsonl")
    with open(path) as f:
        samples = [json.loads(line) for line in f]
    equal = 0
    for sample in samples:
        kept = os.path.join(args.timed, f"{sample['query']}-b{sample['block']}-a{sample['attempt']}.json.gz")
        with gzip.open(kept, "rt", encoding="utf-8") as f:
            rows = json.load(f)["normalized"]
        difference = None if rows is None else compare(known[sample["query"]], rows, want[sample["query"]])
        same = rows is not None and difference is None
        equal += same
        if args.field:
            sample[args.field] = same if rows is not None else None
        elif rows is not None and sample["status"] in ("answered", "passed", "wrong_answer"):
            sample.update(status="passed" if same else "wrong_answer", difference=difference)
    if not os.path.exists(path + ".before-judge"):
        os.replace(path, path + ".before-judge")
    with open(path, "w") as f:
        for sample in samples:
            print(json.dumps(sample, separators=(",", ":")), file=f)
    if not args.field:
        with open(os.path.join(args.timed, "about.json")) as f:
            about = json.load(f)
        about.update(truth=os.path.basename(args.truth), truth_sha256=hashlib.sha256(open(args.truth, "rb").read()).hexdigest())
        with open(os.path.join(args.timed, "about.json"), "w") as f:
            json.dump(about, f, indent=1)
    print(f"{equal} of {len(samples)} kept answers equal {os.path.basename(args.truth)}"
          + (f" (field {args.field})" if args.field else " (statuses set)"))


# ---------------------------------------------------------------- record

CLOCK = ("Clock: cold_request_ms and warm_request_ms run from the sending of a request until its reply's body has been "
         "read whole, before the reply is decoded or compared. cold_ms and warm_ms run on until the answer was decoded, "
         "put in the truth's shape and compared with it.")


def p95(values):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def record(args):
    with open(os.path.join(args.timed, "about.json")) as f:
        about = json.load(f)
    with open(os.path.join(args.timed, "samples.jsonl")) as f:
        samples = [json.loads(line) for line in f]
    qualified = {}
    if args.answers:
        with open(args.answers) as f:
            qualified = {r["id"]: r for r in json.load(f)["results"]}
    queries = []
    for q in questions():
        entry = {"id": q["id"], "name": q["description"], "family": q["family"]}
        queries.append(entry)
        mine = [s for s in samples if s["query"] == q["id"]]
        if not mine:
            before = qualified.get(q["id"], {})
            entry["status"] = "unsupported" if before.get("status") in ("unsupported", "refused") else "not_asked"
            entry["requests"] = 0
            entry["reason"] = args.reason.get(q["id"]) or before.get("reason") or before.get("error") or before.get("difference") \
                or "not qualified on the smoke table"
            continue
        cold = [s for s in mine if s["mode"] == "cold"]
        warm = [s for s in mine if s["mode"] == "warm"]
        statuses = sorted({s["status"] for s in mine})
        entry["requests"] = len(mine)
        entry["answers_equal_to_oracle"] = sum(s["status"] == "passed" for s in mine)
        if args.other_truth:
            entry["answers_equal_to_other_truth"] = sum(bool(s.get(args.other_truth)) for s in mine)
        if statuses != ["passed"] or len(mine) != about["rounds"] * (1 + about["warm"]):
            entry["status"] = "timeout" if "timeout" in statuses else (statuses[0] if len(statuses) == 1 else "mixed")
            entry["statuses"] = {st: sum(s["status"] == st for s in mine) for st in statuses}
            if args.reason.get(q["id"]):
                entry["reason"] = args.reason[q["id"]]   # why an asked question has no latency here
            continue
        entry["status"] = "passed"
        entry["cold_ms"] = round(statistics.median(s["ms"] for s in cold), 1)
        entry["cold_p95_ms"] = round(p95([s["ms"] for s in cold]), 1)
        entry["warm_ms"] = round(statistics.median(s["ms"] for s in warm), 1)
        entry["warm_p95_ms"] = round(p95([s["ms"] for s in warm]), 1)
        if all(s.get("request_ms") is not None for s in mine):
            # Until the reply was read, without the asker's own shaping and comparing of the answer.
            entry["cold_request_ms"] = round(statistics.median(s["request_ms"] for s in cold), 1)
            entry["warm_request_ms"] = round(statistics.median(s["request_ms"] for s in warm), 1)
            entry["cold_request_p95_ms"] = round(p95([s["request_ms"] for s in cold]), 1)
            entry["warm_request_p95_ms"] = round(p95([s["request_ms"] for s in warm]), 1)
        for phase, group in (("cold", cold), ("warm", warm)):
            if all(s.get("reads") for s in group):
                entry[f"{phase}_gets"] = int(statistics.median(s["reads"]["gets"] for s in group))
                entry[f"{phase}_bytes"] = int(statistics.median(s["reads"]["bytes"] for s in group))
        if all(s.get("cpu_seconds") is not None for s in warm):
            entry["warm_cpu_seconds"] = round(statistics.median(s["cpu_seconds"] for s in warm), 3)
        entry["ready_seconds"] = round(statistics.median(s["startup_ms"] for s in cold) / 1000, 1)
    families = {}
    for family in FAMILIES + ("all",):
        of = [e for e in queries if family in (e["family"], "all")]
        passed = [e for e in of if e["status"] == "passed"]
        families[family] = {"questions": len(of), "asked": sum(e["requests"] > 0 for e in of), "equal": len(passed)}
        if passed:
            families[family]["cold_geomean_ms"] = round(statistics.geometric_mean(e["cold_ms"] for e in passed), 1)
            families[family]["warm_geomean_ms"] = round(statistics.geometric_mean(e["warm_ms"] for e in passed), 1)
            if all("warm_request_ms" in e for e in passed):
                families[family]["cold_request_geomean_ms"] = round(statistics.geometric_mean(e["cold_request_ms"] for e in passed), 1)
                families[family]["warm_request_geomean_ms"] = round(statistics.geometric_mean(e["warm_request_ms"] for e in passed), 1)
    extra = {}
    if args.setup_file:
        with open(args.setup_file) as f:
            extra = json.load(f)
    out = {
        "source": args.source,
        "protocol": "Each question: the engine's process stopped, the host page cache dropped, the engine started and ready, "
                    f"then one cold request and {about['warm']} warm ones; {about['rounds']} rounds. Medians of the cold and of the warm requests.",
        "set": "shaped",
        "engine": args.engine_name,
        "machine": args.machine,
        "rows": args.rows,
        "table": args.table,
        "truth": {"file": about["truth"], "sha256": about["truth_sha256"], "words": args.words},
        "setup": {**{k: about[k] for k in ("image", "memory_limit", "version", "server_timezone", "units", "shards",
                                            "live_bytes", "settings", "store") if k in about}, **extra},
        "notes": args.note + ([CLOCK] if any("warm_request_ms" in e for e in queries) else []),
        "families": families,
        "queries": queries,
    }
    if args.former:
        # An earlier record of the same engine and table: its latencies kept beside these, under keys that say what they are.
        if not args.former_suffix:
            raise SystemExit("--former needs --former-suffix")
        with open(args.former) as f:
            former = json.load(f)
        was = {q["id"]: q for q in former["queries"]}
        for entry in queries:
            for name in ("cold_ms", "cold_p95_ms", "warm_ms", "warm_p95_ms"):
                if name in was.get(entry["id"], {}):
                    entry[f"{name}_{args.former_suffix}"] = was[entry["id"]][name]
        out["former_run"] = {"source": former["source"], "table": former["table"],
                             "families": {k: {n: v for n, v in f.items() if n.endswith("geomean_ms")} for k, f in former["families"].items()}}
    if args.load:
        # A table loaded for this set alone: its load, in the keys of the sixteen's records (hard/record.py).
        with open(args.load) as f:
            load = json.load(f)
        visible = load["visible_seconds"]
        loaded = {
            "visible_seconds": visible, "settled_seconds": load["settled_seconds"], "quiet_seconds": load["quiet_seconds"],
            "wall_seconds": load["wall_seconds"], "live_splits": about["units"]["count"], "live_unit": about["units"]["unit"],
            "live_bytes": about["live_bytes"], "physical_bytes_including_history": load["s3"]["bytes"],
            "s3_objects": load["s3"]["objects"], "input_files": load["files"], "input_bytes": load["input_bytes"],
            "input": "the corpus's Parquet files as stored (ZSTD inside), read from local disk",
            "rows_per_second": round(args.rows / visible), "mib_per_second": round(load["input_bytes"] / 2**20 / visible, 1),
        }
        if "phases" in load:
            loaded["phases"] = load["phases"]
        out = {k: v for key in out for k, v in ((key, out[key]),) + ((("load", loaded),) if key == "table" else ())}
    with open(args.output, "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"{args.output}: {families['all']['equal']} of {families['all']['asked']} asked with every answer the truth's "
          f"({families['all']['questions']} questions)")


def check(_args):
    """The set reads back as written, and the two truth files differ where the header says."""
    qs = questions()
    a = load_truth(os.path.join(SET, "truth-1b.json.gz"))
    b = load_truth(os.path.join(SET, "truth-1b-ascii-words.json.gz"))
    differ = [q["id"] for q in qs if sorted(map(key, a[q["id"]]["rows"])) != sorted(map(key, b[q["id"]]["rows"]))]
    for name in ENGINES:
        engine = ENGINES[name].__new__(ENGINES[name])
        if name == "opensearch":
            engine._forms = Quickwit()
        for q in qs:
            try:
                engine.request(q)
            except Unsupported:
                pass
    print(len(qs), "questions;", {f: sum(q["family"] == f for q in qs) for f in FAMILIES}, "; truths differ for", differ)


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("check").set_defaults(run=check)
    p = sub.add_parser("show")
    p.add_argument("--engine", choices=sorted(ENGINES), required=True)
    p.set_defaults(run=show)
    p = sub.add_parser("truth")
    p.add_argument("parquet")
    p.add_argument("out")
    p.add_argument("--work", help="a directory on disk for the one-pass way, for a corpus that does not fit in memory")
    p.set_defaults(run=truth)
    p = sub.add_parser("same")
    p.add_argument("one")
    p.add_argument("other")
    p.set_defaults(run=same)
    p = sub.add_parser("answers")
    p.add_argument("--engine", choices=sorted(ENGINES), required=True)
    p.add_argument("--truth", required=True)
    p.add_argument("--truth-ascii")
    p.add_argument("--out", required=True)
    p.add_argument("--deadline", type=float, default=600)
    p.set_defaults(run=answers)
    p = sub.add_parser("timed")
    p.add_argument("--engine", choices=sorted(ENGINES), required=True)
    p.add_argument("--truth", help="left out, the answers are kept and not compared: judge compares them later")
    p.add_argument("--ids", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--container", help="quickwit: the searcher's container")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--warm", type=int, default=5)
    p.add_argument("--deadline", type=float, default=60)
    p.set_defaults(run=timed)
    p = sub.add_parser("judge")
    p.add_argument("--timed", required=True)
    p.add_argument("--truth", required=True)
    p.add_argument("--field", help="write the comparison into this key of each sample and leave the statuses")
    p.set_defaults(run=judge)
    p = sub.add_parser("record")
    p.add_argument("--timed", required=True)
    p.add_argument("--answers", help="the smoke table's answers.json, for why a question was not asked")
    p.add_argument("--engine-name", required=True)
    p.add_argument("--rows", type=int, required=True)
    p.add_argument("--machine", required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--table", required=True, help="which loaded table was asked")
    p.add_argument("--words", required=True, help="which meaning of a word the truth compared with has")
    p.add_argument("--setup-file")
    p.add_argument("--load", help="load.json of a table loaded for this set (hard/load.sh)")
    p.add_argument("--other-truth", help="the samples' key that judge --field wrote, counted for each question")
    p.add_argument("--former", help="an earlier record of this engine and table, whose latencies are kept beside the new ones")
    p.add_argument("--former-suffix", help="the end of the kept keys (cold_ms_<suffix>), saying what they are")
    p.add_argument("--note", action="append", default=[])
    p.add_argument("--reason", action="append", default=[], help="G17=why it was not asked, or was asked and has no latency")
    p.add_argument("-o", "--output", required=True)
    p.set_defaults(run=record)
    args = cli.parse_args()
    if args.command == "record":
        args.reason = dict(r.split("=", 1) for r in args.reason)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
