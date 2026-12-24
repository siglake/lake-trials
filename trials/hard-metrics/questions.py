#!/usr/bin/env python3
"""questions.py: what the hard metrics corpus is asked, and how the answers are checked.

    questions.py sql     --manifest M [--table NAME]            every question with its SQL for each engine, and its PromQL for Mimir, as JSON
    questions.py truth   --manifest M --points DIR --out FILE   the answers by DuckDB over the generator's Parquet
    questions.py answers --manifest M --truth FILE --url http://HOST:PORT --table NAME --out DIR [--engine E]
    questions.py timed   --manifest M --truth FILE --url http://HOST:PORT --table NAME --out DIR [--engine E]
                         --stop 'COMMAND' --start 'COMMAND' [--rounds 3] [--warm 5] [--deadline 60]
    questions.py record  --manifest M --run DIR --load load.json --table NAME --engine-name NAME --machine TYPE
                         [--engine E] [--region WHERE] [--date DAY] [--setup FILE] --source TEXT [--note TEXT]... -o record.json

--engine says whose SQL is asked and how: siglake (the default: a reader's SQL
endpoint), clickhouse (its HTTP interface; --table is the database the
OpenTelemetry Collector's exporter wrote its tables in) or duckdb (the worker
of engines/duckdb/serve.py, which answers as Siglake's reader does; --table is
the view of its Parquet file). mimir is asked in PromQL and not in SQL, through
its Prometheus API: engines/mimir/mimir_promql.py holds its questions and its
asking, and says what is done with a reply.

answers  every question once of a running engine, each answer set beside the
         truth. The engine's own limits apply. Exit 0 only when all are equal.
timed    the rule of the Lake Trials hard test: for each question the reader
         is stopped and the host's page cache dropped (--stop), a new reader
         started (--start) and waited for, then one cold request and --warm
         warm ones; --rounds rounds, the questions' order turned from round to
         round. A request has --deadline seconds from when it is sent. Every
         answer is compared with the truth. A request is a line of
         DIR/samples.jsonl: its ms runs from its sending until the reply's
         body has been read whole; decoding and comparing are outside it.
record   the timed run as a record: for each question the medians of its cold
         and of its warm requests, the GETs and bytes the reader says it read,
         and how many answers were the truth's. A question whose answers were
         not all the truth's, or that had no answer in the limit, carries its
         status and no latency.

What a question asks about (which pod, which service, which instant) is in
the manifest's `picks`, chosen by rule from the corpus when it was made.

How answers are compared. Rows are matched by their key columns, or by their
order where the order is the answer. Whole numbers and text must be equal.
Numbers an engine adds up or divides in floating point may differ by 1e-9 of
the larger of the two. Numbers that are only carried from a point to the
answer must be equal.

Cumulative points are turned into increases by one of two stated rules, the
same in every engine:
  pairs  a series' points in time order; a point adds its value less the
         point's before it when the two have the same start time, and its
         whole value when its start time is newer (the counter began again).
         Five minutes before the range are read so that the first point in
         the range has its neighbour.
  lives  a life is a series and a start time. Within a life a cumulative
         value never falls, so the increase over a range is the largest value
         in the range less the largest value in the five minutes before it,
         or less nothing where the life has no point there.
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

TOLERANCE = 1e-9
BOUNDS = [0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 7.5, 10]


def iso(sec):
    return datetime.datetime.fromtimestamp(sec, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Siglake:
    """Siglake 1.0.0: a row a data point, attributes in maps, those sent as whole numbers in a map of their own."""
    name = "siglake"
    time, start, metric, kind = "timestamp_ns", "start_timestamp_ns", "metric_name", "metric_type"
    vi, vd, count, buckets, scale, offset, positive = "value_int", "value_double", '"count"', "bucket_counts", "scale", "positive_offset", "positive_counts"
    c = dict(cluster="resource_attributes['k8s.cluster.name']", namespace="resource_attributes['k8s.namespace.name']",
             pod_uid="resource_attributes['k8s.pod.uid']", pod="resource_attributes['k8s.pod.name']",
             container="resource_attributes['k8s.container.name']", deployment="resource_attributes['k8s.deployment.name']",
             deployment_uid="resource_attributes['k8s.deployment.uid']", route="point_attributes['http.route']",
             method="point_attributes['http.request.method']", status="point_attributes_int['http.response.status_code']",
             address="point_attributes['server.address']", destination="point_attributes['messaging.destination.name']",
             direction="point_attributes['network.io.direction']", cpu_mode="point_attributes['cpu.mode']")
    series = "resource_attributes, point_attributes, point_attributes_int"

    def __init__(self, table):
        self.t = table

    def after(self, sec):
        return f"timestamp > '{iso(sec)}'"

    def upto(self, sec):
        return f"timestamp <= '{iso(sec)}'"

    def step(self, col, seconds):
        return f"({col} / {seconds * 10**9}) * {seconds}"

    def deployment(self, name):
        return f"resource_attributes['k8s.deployment.name'] = '{name}'"

    def deployment_like(self, pattern):
        return f"regexp_like(resource_attributes['k8s.deployment.name'], '{pattern}')"

    def length(self, col):
        return f"array_length({col})"


class DuckDB:
    """DuckDB over the generator's Parquet: a row a data point, an attribute a column."""
    name = "duckdb"
    t = "points"
    time, start, metric, kind = "time_ns", "start_ns", "metric", "kind"
    vi, vd, count, buckets, scale, offset, positive = "value_int", "value_double", '"count"', "bucket_counts", "scale", "positive_offset", "positive_counts"
    c = dict(cluster="cluster", namespace="namespace", pod_uid="pod_uid", pod="pod", container="container", deployment="workload",
             deployment_uid="deployment_uid", route="route", method="method", status="status", address="server_address",
             destination="destination", direction="direction", cpu_mode="cpu_mode")
    series = "series"

    def after(self, sec):
        return f"time_ns > {sec * 10**9}"

    def upto(self, sec):
        return f"time_ns <= {sec * 10**9}"

    def step(self, col, seconds):
        return f"({col} // {seconds * 10**9}) * {seconds}"

    def deployment(self, name):
        return f"workload = '{name}' AND workload_kind = 'deployment'"

    def deployment_like(self, pattern):
        return f"workload_kind = 'deployment' AND regexp_matches(workload, '{pattern}')"

    def length(self, col):
        return f"len({col})"


class DuckDBStore(DuckDB):
    """DuckDB as a store under test: the generator's Parquet without the columns no store is handed (`series`, and the
    two that say how a point was sent), sorted into one file. It keeps no number for a series, so a question about
    series is asked by the attributes that make one."""
    name = "duckdb-store"
    series = ("cluster, namespace, node, node_uid, pod, pod_uid, container, workload, workload_kind, deployment_uid, direction, cpu_mode, "
              "cpu_logical, device, method, route, status, server_address, destination")

    def __init__(self, table="points"):
        self.t = table


class ClickHouse:
    """ClickHouse behind the OpenTelemetry Collector's ClickHouse exporter (contrib v0.167.0): a table a kind of
    metric, as the exporter's own DDL makes them; attributes in maps of text, a whole number among them written as
    text; every value of a gauge or a sum a Float64, so a whole number is asked back as one.

    Those tables keep a point's time and its start time to the second (`TimeUnix DateTime`), the fraction cut off.
    The questions' rules are therefore stated again for it: a range after a and up to b, both whole seconds, is
    asked as `TimeUnix >= a AND TimeUnix < b`, which holds the same points but those that fall on a whole second at
    either end; and a time it gives back is the second, not the point's own time.

    Each question is written out for it here, by the rules the others are asked by (`pairs`, `lives`)."""
    name = "clickhouse"
    kinds = ("exponential_histogram", "gauge", "histogram", "sum")
    SEC = "toInt64(toUnixTimestamp(TimeUnix))"
    START = "toInt64(toUnixTimestamp(StartTimeUnix))"
    FRAME = "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"

    def __init__(self, database="default"):
        self.db = database

    def T(self, kind):
        return f"{self.db}.otel_metrics_{kind}"

    @staticmethod
    def R(key):
        return f"ResourceAttributes['{key}']"

    @staticmethod
    def A(key):
        return f"Attributes['{key}']"

    @staticmethod
    def rng(a, b):
        return f"TimeUnix >= toDateTime({a}) AND TimeUnix < toDateTime({b})"

    def where(self, metric, *more):
        return " AND ".join([f"MetricName = '{metric}'"] + list(more))

    def cl(self, cluster):
        return f"{self.R('k8s.cluster.name')} = '{cluster}'"

    def ns(self, name):
        return f"{self.R('k8s.namespace.name')} = '{name}'"

    def dep(self, name):
        return f"{self.R('k8s.deployment.name')} = '{name}'"

    def own(self, ident, K):
        return getattr(self, ident)(K)

    def m00(self, K):
        each = "\n  UNION ALL ".join(f"SELECT '{k}' AS kind, count() AS points FROM {self.T(k)}" for k in self.kinds)
        return f"""SELECT kind, points FROM (
  {each})
WHERE points > 0 ORDER BY kind"""

    def m01(self, K):
        p, at = K["p"], K["at"]
        return f"""SELECT {self.SEC} * 1000000000 AS time_ns, Value AS cores
FROM {self.T('gauge')}
WHERE {self.where('k8s.pod.cpu.usage', f"{self.R('k8s.pod.uid')} = '{p['pod_uid']}'", self.rng(at - 300, at))}
ORDER BY TimeUnix DESC LIMIT 1"""

    def m02(self, K):
        p, at = K["p"], K["at"]
        return f"""SELECT count() AS pods, toInt64(sum(bytes)) AS bytes FROM (
  SELECT argMax(Value, TimeUnix) AS bytes
  FROM {self.T('sum')}
  WHERE {self.where('k8s.pod.memory.working_set', self.cl(p['cluster']), self.ns(p['namespace']), self.rng(at - 120, at))}
  GROUP BY {self.R('k8s.pod.uid')})"""

    def pairs(self, metric, keys, conds, a, b, seconds, whole, direction=False):
        part = ", ".join(keys)
        extra_sel = f", {self.A('network.io.direction')} AS direction" if direction else ""
        group = "window_start, direction" if direction else "window_start"
        increase = "sum(CASE WHEN s = s0 THEN v - v0 WHEN s >= " + str(a - 300) + " THEN v ELSE 0 END)"
        return f"""WITH pairs AS (
  SELECT {self.SEC} AS t, {self.START} AS s, Value AS v{extra_sel},
         lagInFrame(toNullable(Value)) OVER w AS v0,
         lagInFrame(toNullable({self.START})) OVER w AS s0
  FROM {self.T('sum')}
  WHERE {self.where(metric, *conds, self.rng(a - 300, b))}
  WINDOW w AS (PARTITION BY {part} ORDER BY TimeUnix {self.FRAME}))
SELECT intDiv(t, {seconds}) * {seconds} AS {group},
       {f'toInt64({increase})' if whole else increase} AS increase,
       sum(CASE WHEN s != s0 THEN 1 ELSE 0 END) AS resets
FROM pairs WHERE t >= {a}
GROUP BY {group} ORDER BY {group}"""

    def m03(self, K):
        p = K["p"]
        return self.pairs("container.cpu.time", [self.R("k8s.pod.uid"), self.R("k8s.container.name"), self.A("cpu.mode")],
                          [self.cl(p["crash_cluster"]), self.ns(p["crash_namespace"]), self.dep(p["crash_workload"])],
                          K["crash0"], K["crash1"], 300, whole=False)

    def m04(self, K):
        p = K["p"]
        return self.pairs("k8s.pod.network.io", [self.R("k8s.pod.uid"), self.A("network.io.direction")],
                          [self.cl(p["cluster"]), self.ns(p["namespace"])], K["day"], K["at"], 3600, whole=True, direction=True)

    def m05(self, K):
        p, at = K["p"], K["at"]
        return f"""SELECT pod_uid, pod, namespace, toInt64(newest) AS bytes FROM (
  SELECT {self.R('k8s.pod.uid')} AS pod_uid, argMax({self.R('k8s.pod.name')}, TimeUnix) AS pod,
         argMax({self.R('k8s.namespace.name')}, TimeUnix) AS namespace, argMax(Value, TimeUnix) AS newest
  FROM {self.T('sum')}
  WHERE {self.where('k8s.pod.memory.working_set', self.cl(p['cluster']), self.rng(at - 60, at))}
  GROUP BY pod_uid)
ORDER BY newest DESC, pod_uid LIMIT 10"""

    def svc(self, K):
        p = K["p"]
        return [self.cl(p["cluster"]), self.ns(p["service_namespace"]), self.dep(p["service"])]

    def histogram_lives(self, K, a, b):
        return f"""lives AS (
  SELECT {self.A('http.route')} AS route, i,
         maxIf(c, TimeUnix >= toDateTime({a})) AS at_end, countIf(TimeUnix >= toDateTime({a})) AS points_at_end,
         maxIf(c, TimeUnix < toDateTime({a})) AS before
  FROM {self.T('histogram')} ARRAY JOIN BucketCounts AS c, arrayEnumerate(BucketCounts) AS i
  WHERE {self.where('http.server.request.duration', *self.svc(K), self.rng(a - 300, b))}
  GROUP BY {self.R('k8s.pod.uid')}, {self.A('http.request.method')}, route, {self.A('http.response.status_code')}, StartTimeUnix, i)"""

    def m06(self, K):
        return f"""WITH {self.histogram_lives(K, K['day'], K['at'])}
SELECT route, toInt64(i) AS bucket, sum(toInt64(at_end) - toInt64(before)) AS requests
FROM lives WHERE points_at_end > 0
GROUP BY route, i ORDER BY route, i"""

    def m07(self, K):
        edges = K["edges"]
        return f"""WITH {self.histogram_lives(K, K['day'], K['at'])},
by_route AS (SELECT route, i, sum(toInt64(at_end) - toInt64(before)) AS n FROM lives WHERE points_at_end > 0 GROUP BY route, i),
ranked AS (SELECT route, i, n, sum(n) OVER (PARTITION BY route ORDER BY i) AS upto_here, sum(n) OVER (PARTITION BY route) AS total FROM by_route),
hit AS (SELECT route, min(i) AS i FROM ranked WHERE total > 0 AND upto_here >= 0.95 * total GROUP BY route)
SELECT r.route AS route, toInt64(r.total) AS requests, toInt64(r.i) AS bucket,
       {edges[:-1]}[r.i] + ({edges[1:]}[r.i] - {edges[:-1]}[r.i]) * (0.95 * r.total - (r.upto_here - r.n)) / r.n AS p95
FROM ranked AS r INNER JOIN hit AS h ON r.route = h.route AND r.i = h.i
ORDER BY route"""

    def m08(self, K):
        p, at, hour = K["p"], K["at"], K["hour"]
        return f"""WITH lives AS (
  SELECT Scale AS scale, PositiveOffset + toInt32(j) - 1 AS bucket,
         maxIf(c, TimeUnix >= toDateTime({hour})) AS at_end, countIf(TimeUnix >= toDateTime({hour})) AS points_at_end,
         maxIf(c, TimeUnix < toDateTime({hour})) AS before
  FROM {self.T('exponential_histogram')} ARRAY JOIN PositiveBucketCounts AS c, arrayEnumerate(PositiveBucketCounts) AS j
  WHERE {self.where('http.client.request.duration', self.cl(p['cluster']), self.ns(p['client_namespace']), self.dep(p['client_service']),
                    f"{self.A('server.address')} = '{p['client_address']}'", self.rng(hour - 300, at))} AND j <= 64
  GROUP BY {self.R('k8s.pod.uid')}, {self.A('http.request.method')}, StartTimeUnix, scale, bucket),
by_bucket AS (SELECT scale, bucket, sum(toInt64(at_end) - toInt64(before)) AS n FROM lives WHERE points_at_end > 0 GROUP BY scale, bucket),
ranked AS (SELECT scale, bucket, sum(n) OVER (ORDER BY bucket) AS upto_here, sum(n) OVER () AS total FROM by_bucket)
SELECT scale, bucket, toInt64(total) AS requests, pow(2.0, (bucket + 1) / pow(2.0, scale)) AS p99_upper_bound
FROM ranked WHERE upto_here >= 0.99 * total ORDER BY bucket LIMIT 1"""

    def series(self, K, a, b, by):
        """The series of each kind's table with a point in a range, counted by `by` (the metric's name, or nothing for all of a kind)."""
        return [f"SELECT {f'MetricName AS metric' if by else repr(k) + ' AS kind'}, uniqExact(MetricName, ResourceAttributes, Attributes) AS series "
                f"FROM {self.T(k)} WHERE {self.rng(a, b)}{' GROUP BY metric' if by else ''}" for k in self.kinds]

    def m09(self, K):
        each = "\n  UNION ALL ".join(self.series(K, K["hour"], K["at"], True))
        return f"""SELECT metric, series FROM (
  {each})
ORDER BY metric"""

    def m10(self, K):
        each = "\n  UNION ALL ".join(self.series(K, K["s0"] - 1, K["s1"], False))
        return f"""SELECT kind, series FROM (
  {each})
WHERE series > 0 ORDER BY kind"""

    def m11(self, K):
        return f"""SELECT intDiv({self.SEC}, {K['step']}) * {K['step']} AS step_start, {self.R('k8s.cluster.name')} AS cluster, count() AS points, avg(Value) AS cores
FROM {self.T('gauge')}
WHERE {self.where('k8s.pod.cpu.usage', self.rng(K['s0'] - 1, K['s1']))}
GROUP BY step_start, cluster ORDER BY step_start, cluster"""

    def m12(self, K):
        p = K["p"]
        return f"""SELECT {self.R('k8s.namespace.name')} AS namespace, {self.R('k8s.deployment.name')} AS deployment,
       uniqExact({self.R('k8s.pod.uid')}) AS pods, toInt64(max(Value)) AS most_bytes
FROM {self.T('sum')}
WHERE {self.where('k8s.pod.memory.working_set', self.cl(p['cluster']), f"match({self.R('k8s.deployment.name')}, '{K['pattern']}')", self.rng(K['six'], K['at']))}
GROUP BY namespace, deployment ORDER BY namespace, deployment"""

    def m13(self, K):
        p = K["p"]
        conds = [self.cl(p["cluster"]), self.ns(p["namespace"]), self.rng(K["hour"], K["at"])]
        return f"""WITH cpu AS (
  SELECT {self.R('k8s.pod.uid')} AS pod_uid, avg(Value) AS cores
  FROM {self.T('gauge')}
  WHERE {self.where('k8s.pod.cpu.usage', *conds)}
  GROUP BY pod_uid),
mem AS (
  SELECT {self.R('k8s.pod.uid')} AS pod_uid, avg(Value) AS bytes
  FROM {self.T('sum')}
  WHERE {self.where('k8s.pod.memory.working_set', *conds)}
  GROUP BY pod_uid)
SELECT cpu.pod_uid AS pod_uid, cores, bytes, cores / (bytes / 1073741824.0) AS cores_per_gib
FROM cpu INNER JOIN mem ON cpu.pod_uid = mem.pod_uid ORDER BY pod_uid"""

    def m14(self, K):
        six, at = K["six"], K["at"]
        return f"""WITH lives AS (
  SELECT {self.A('http.route')} AS route, toInt64({self.A('http.response.status_code')}) AS status,
         maxIf(Count, TimeUnix >= toDateTime({six})) AS at_end, countIf(TimeUnix >= toDateTime({six})) AS points_at_end,
         maxIf(Count, TimeUnix < toDateTime({six})) AS before
  FROM {self.T('histogram')}
  WHERE {self.where('http.server.request.duration', *self.svc(K), self.rng(six - 300, at))}
  GROUP BY {self.R('k8s.pod.uid')}, {self.A('http.request.method')}, route, status, StartTimeUnix)
SELECT route, sum(toInt64(at_end) - toInt64(before)) AS requests,
       sumIf(toInt64(at_end) - toInt64(before), status >= 500) AS errors
FROM lives WHERE points_at_end > 0
GROUP BY route ORDER BY route"""

    def m15(self, K):
        p, at = K["p"], K["at"]
        return f"""SELECT {self.R('k8s.pod.uid')} AS pod_uid, {self.R('k8s.pod.name')} AS pod, {self.R('k8s.namespace.name')} AS namespace,
       toInt64(toUnixTimestamp(max(TimeUnix))) * 1000000000 AS last_time_ns
FROM {self.T('gauge')}
WHERE {self.where('k8s.pod.cpu.usage', self.cl(p['cluster']), self.rng(at - 600, at + 600))}
GROUP BY pod_uid, pod, namespace HAVING max(TimeUnix) < toDateTime({at})
ORDER BY pod_uid"""

    def m16(self, K):
        p = K["p"]
        return f"""SELECT intDiv({self.SEC}, 3600) * 3600 AS hour_start, {self.A('messaging.destination.name')} AS destination,
       toInt64(sum(Value)) AS messages, count() AS points
FROM {self.T('sum')}
WHERE {self.where('messaging.client.consumed.messages', self.cl(p['cluster']), self.ns(p['worker_namespace']), self.dep(p['worker']), self.rng(K['six'], K['at']))}
GROUP BY hour_start, destination ORDER BY hour_start, destination"""

    def m17(self, K):
        p, at = K["p"], K["at"]
        return f"""WITH newest AS (
  SELECT MetricName AS metric, {self.R('k8s.deployment.uid')} AS uid, argMax({self.R('k8s.namespace.name')}, TimeUnix) AS namespace,
         argMax({self.R('k8s.deployment.name')}, TimeUnix) AS deployment, argMax(Value, TimeUnix) AS pods
  FROM {self.T('sum')}
  WHERE MetricName IN ('k8s.deployment.pod.desired', 'k8s.deployment.pod.available') AND {self.cl(p['cluster'])} AND {self.rng(at - 60, at)}
  GROUP BY metric, uid),
pair AS (
  SELECT uid, namespace, deployment,
         maxIf(pods, metric = 'k8s.deployment.pod.desired') AS desired, countIf(metric = 'k8s.deployment.pod.desired') AS has_desired,
         maxIf(pods, metric = 'k8s.deployment.pod.available') AS available, countIf(metric = 'k8s.deployment.pod.available') AS has_available
  FROM newest GROUP BY uid, namespace, deployment)
SELECT uid, namespace, deployment, toInt64(desired) AS desired, toInt64(available) AS available
FROM pair WHERE has_desired > 0 AND has_available > 0 AND available < desired ORDER BY uid"""


DIALECTS = {"siglake": Siglake, "clickhouse": ClickHouse, "duckdb": DuckDBStore}
TABLES = {"siglake": "metrics", "clickhouse": "default", "duckdb": "points"}


def dialect(engine, table):
    return DIALECTS[engine](table or TABLES[engine])


def questions(m):
    p, s0 = m["picks"], m["span_start"]
    s1, at = s0 + m["span_seconds"], p["instant"]
    day, six, hour = max(s0, at - 86400), max(s0, at - 6 * 3600), at - 3600
    crash0 = max(s0, p["crash_from"] - 3600)
    crash1 = min(s1, crash0 + 6 * 3600)
    step = 86400 if m["span_seconds"] >= 2 * 86400 else 3600
    pattern = "^[a-c][a-z]*-(api|web)$"
    Q = []
    # What an engine that writes each question out itself is handed (its class has `own`).
    K = dict(p=p, s0=s0, s1=s1, at=at, day=day, six=six, hour=hour, crash0=crash0, crash1=crash1, step=step, pattern=pattern,
             edges=[0.0] + [float(x) for x in BOUNDS] + [float(BOUNDS[-1])])

    def add(ident, family, asks, sql, key=(), exact=(), approx=(), rule=""):
        Q.append(dict(id=ident, family=family, asks=asks, rule=rule, key=list(key), exact=list(exact), approx=list(approx),
                      sql=lambda d, ident=ident, sql=sql: d.own(ident, K) if hasattr(d, "own") else sql(d)))

    def where(d, metric, *more):
        return " AND ".join([f"{d.metric} = '{metric}'"] + list(more))

    def cl(d, cluster=p["cluster"]):
        return f"{d.c['cluster']} = '{cluster}'"

    def ns(d, name):
        return f"{d.c['namespace']} = '{name}'"

    def rng(d, a, b):
        return f"{d.after(a)} AND {d.upto(b)}"

    add("m00", "everything that was sent", "Every point in the table, by kind of metric.",
        lambda d: f"""SELECT {d.kind} AS kind, count(*) AS points FROM {d.t} GROUP BY 1 ORDER BY 1""", key=["kind"], exact=["points"])

    add("m01", "the newest value of a gauge", f"The newest k8s.pod.cpu.usage of pod {p['pod']} in the five minutes to the instant.",
        lambda d: f"""SELECT {d.time} AS time_ns, {d.vd} AS cores
FROM {d.t}
WHERE {where(d, 'k8s.pod.cpu.usage', f"{d.c['pod_uid']} = '{p['pod_uid']}'", rng(d, at - 300, at))}
ORDER BY 1 DESC LIMIT 1""", exact=["time_ns", "cores"])

    add("m02", "the newest value of a gauge", f"Each pod's newest k8s.pod.memory.working_set in the two minutes to the instant, summed over namespace {p['namespace']}.",
        lambda d: f"""WITH newest AS (
  SELECT {d.vi} AS bytes, row_number() OVER (PARTITION BY {d.c['pod_uid']} ORDER BY {d.time} DESC) AS rn
  FROM {d.t}
  WHERE {where(d, 'k8s.pod.memory.working_set', cl(d), ns(d, p['namespace']), rng(d, at - 120, at))})
SELECT count(*) AS pods, sum(bytes) AS bytes FROM newest WHERE rn = 1""", exact=["pods", "bytes"])

    def pairs(d, metric, value, keys, conds, a, b, seconds, extra_key="", extra_sel=""):
        part = ", ".join(keys)
        return f"""WITH pairs AS (
  SELECT {d.time} AS t, {d.start} AS s, {value} AS v{extra_sel},
         lag({value}) OVER (PARTITION BY {part} ORDER BY {d.time}) AS v0,
         lag({d.start}) OVER (PARTITION BY {part} ORDER BY {d.time}) AS s0
  FROM {d.t}
  WHERE {where(d, metric, *conds, rng(d, a - 300, b))})
SELECT {d.step('t', seconds)} AS window_start{extra_key},
       sum(CASE WHEN s = s0 THEN v - v0 WHEN s > {(a - 300) * 10**9} THEN v ELSE 0 END) AS increase,
       sum(CASE WHEN s <> s0 THEN 1 ELSE 0 END) AS resets
FROM pairs WHERE t > {a * 10**9}
GROUP BY {'1, 2' if extra_key else '1'} ORDER BY {'1, 2' if extra_key else '1'}"""

    add("m03", "a counter's rate, with resets",
        f"The CPU seconds the containers of deployment {p['crash_workload']} used in each five minutes of six hours in which one of them kept "
        "restarting (container.cpu.time, every mode), and how many times a counter began again.",
        lambda d: pairs(d, "container.cpu.time", d.vd, [d.c["pod_uid"], d.c["container"], d.c["cpu_mode"]],
                        [cl(d, p["crash_cluster"]), ns(d, p["crash_namespace"]), d.deployment(p["crash_workload"])], crash0, crash1, 300),
        key=["window_start"], exact=["resets"], approx=["increase"], rule="pairs")

    add("m04", "a counter's rate, with resets",
        f"The bytes the pods of namespace {p['namespace']} received and sent in each hour of the day to the instant (k8s.pod.network.io).",
        lambda d: pairs(d, "k8s.pod.network.io", d.vi, [d.c["pod_uid"], d.c["direction"]], [cl(d), ns(d, p["namespace"])], day, at, 3600,
                        extra_key=", direction", extra_sel=f", {d.c['direction']} AS direction"),
        key=["window_start", "direction"], exact=["increase", "resets"], rule="pairs")

    add("m05", "the top by a gauge at an instant", f"The ten pods of cluster {p['cluster']} with the most working set memory at the instant.",
        lambda d: f"""WITH newest AS (
  SELECT {d.c['pod_uid']} AS pod_uid, {d.c['pod']} AS pod, {d.c['namespace']} AS namespace, {d.vi} AS bytes,
         row_number() OVER (PARTITION BY {d.c['pod_uid']} ORDER BY {d.time} DESC) AS rn
  FROM {d.t}
  WHERE {where(d, 'k8s.pod.memory.working_set', cl(d), rng(d, at - 60, at))})
SELECT pod_uid, pod, namespace, bytes FROM newest WHERE rn = 1 ORDER BY bytes DESC, pod_uid LIMIT 10""",
        exact=["pod_uid", "pod", "namespace", "bytes"])

    svc = lambda d: [cl(d), ns(d, p["service_namespace"]), d.deployment(p["service"])]

    def histogram_lives(d, a, b, values):
        return f"""b AS (SELECT * FROM (VALUES {values}) AS v(i, lo, hi)),
lives AS (
  SELECT {d.c['route']} AS route, b.i AS i,
         max({d.buckets}[b.i]) FILTER (WHERE {d.after(a)}) AS at_end,
         max({d.buckets}[b.i]) FILTER (WHERE {d.upto(a)}) AS before
  FROM {d.t} CROSS JOIN b
  WHERE {where(d, 'http.server.request.duration', *svc(d), rng(d, a - 300, b))}
  GROUP BY {d.c['pod_uid']}, {d.c['method']}, {d.c['route']}, {d.c['status']}, {d.start}, b.i)"""

    edges = [0.0] + [float(x) for x in BOUNDS] + [float(BOUNDS[-1])]
    values = ", ".join(f"({i + 1}, {edges[i]}, {edges[i + 1]})" for i in range(15))

    add("m06", "a histogram's counts", f"The requests service {p['service']} served in the day to the instant, by route and by bucket of "
        "http.server.request.duration (bucket 1 is up to 0.005 s, bucket 15 is over 10 s).",
        lambda d: f"""WITH {histogram_lives(d, day, at, values)}
SELECT route, i AS bucket, sum(at_end - coalesce(before, 0)) AS requests
FROM lives WHERE at_end IS NOT NULL
GROUP BY route, i ORDER BY route, i""", key=["route", "bucket"], exact=["requests"], rule="lives")

    add("m07", "a quantile from a histogram", f"The 95th percentile of the duration of the requests service {p['service']} served in the day to the "
        "instant, by route: the rank 0.95 of the count, placed in its bucket by a straight line between the bucket's bounds; "
        "from nought in the first bucket; 10 s in the last.",
        lambda d: f"""WITH {histogram_lives(d, day, at, values)},
by_route AS (SELECT route, i, sum(at_end - coalesce(before, 0)) AS n FROM lives WHERE at_end IS NOT NULL GROUP BY route, i),
ranked AS (SELECT route, i, n, sum(n) OVER (PARTITION BY route ORDER BY i) AS upto_here, sum(n) OVER (PARTITION BY route) AS total FROM by_route),
hit AS (SELECT route, min(i) AS i FROM ranked WHERE total > 0 AND upto_here >= 0.95 * total GROUP BY route)
SELECT r.route AS route, r.total AS requests, r.i AS bucket,
       b.lo + (b.hi - b.lo) * (0.95 * r.total - (r.upto_here - r.n)) / r.n AS p95
FROM ranked r JOIN hit h ON r.route = h.route AND r.i = h.i JOIN b ON b.i = r.i
ORDER BY 1""", key=["route"], exact=["requests", "bucket"], approx=["p95"], rule="lives")

    add("m08", "a quantile from an exponential histogram",
        f"The 99th percentile of the duration of the requests service {p['client_service']} made to {p['client_address']} in the hour to the "
        "instant (http.client.request.duration): the bucket in which the rank 0.99 of the count falls, and that bucket's upper bound, "
        "2^((bucket + 1) / 2^scale).",
        lambda d: f"""WITH j AS (SELECT * FROM (VALUES {', '.join(f'({i})' for i in range(64))}) AS v(j)),
lives AS (
  SELECT {d.scale} AS scale, {d.offset} + j.j AS bucket,
         max({d.positive}[j.j + 1]) FILTER (WHERE {d.after(hour)}) AS at_end,
         max({d.positive}[j.j + 1]) FILTER (WHERE {d.upto(hour)}) AS before
  FROM {d.t} CROSS JOIN j
  WHERE {where(d, 'http.client.request.duration', cl(d), ns(d, p['client_namespace']), d.deployment(p['client_service']),
               f"{d.c['address']} = '{p['client_address']}'", rng(d, hour - 300, at))} AND j.j < {d.length(d.positive)}
  GROUP BY {d.c['pod_uid']}, {d.c['method']}, {d.start}, {d.scale}, {d.offset} + j.j),
by_bucket AS (SELECT scale, bucket, sum(at_end - coalesce(before, 0)) AS n FROM lives WHERE at_end IS NOT NULL GROUP BY scale, bucket),
ranked AS (SELECT scale, bucket, sum(n) OVER (ORDER BY bucket) AS upto_here, sum(n) OVER () AS total FROM by_bucket)
SELECT scale, bucket, total AS requests, power(2.0, (bucket + 1) / power(2.0, scale)) AS p99_upper_bound
FROM ranked WHERE upto_here >= 0.99 * total ORDER BY bucket LIMIT 1""",
        exact=["scale", "bucket", "requests"], approx=["p99_upper_bound"], rule="lives")

    add("m09", "how many series were alive", "The series with a point in the hour to the instant, by metric. A series is a metric with all its "
        "resource attributes and all its point attributes.",
        lambda d: f"""SELECT metric, count(*) AS series FROM (
  SELECT DISTINCT {d.metric} AS metric, {d.series}
  FROM {d.t}
  WHERE {rng(d, hour, at)})
GROUP BY 1 ORDER BY 1""", key=["metric"], exact=["series"])

    add("m10", "how many series were alive", "The series ever seen in the whole span, by kind of metric.",
        lambda d: f"""SELECT kind, count(*) AS series FROM (
  SELECT DISTINCT {d.kind} AS kind, {d.metric} AS metric, {d.series}
  FROM {d.t}
  WHERE {rng(d, s0 - 1, s1)})
GROUP BY 1 ORDER BY 1""", key=["kind"], exact=["series"])

    add("m11", "an average over the whole span", f"The average k8s.pod.cpu.usage and its points by cluster for each {'day' if step == 86400 else 'hour'} of the whole span.",
        lambda d: f"""SELECT {d.step(d.time, step)} AS step_start, {d.c['cluster']} AS cluster, count(*) AS points, avg({d.vd}) AS cores
FROM {d.t}
WHERE {where(d, 'k8s.pod.cpu.usage', rng(d, s0 - 1, s1))}
GROUP BY 1, 2 ORDER BY 1, 2""", key=["step_start", "cluster"], exact=["points"], approx=["cores"])

    add("m12", "a selection by a pattern", f"For the deployments of cluster {p['cluster']} whose name matches {pattern}: their pods and the most "
        "working set memory any of them had in the six hours to the instant.",
        lambda d: f"""SELECT {d.c['namespace']} AS namespace, {d.c['deployment']} AS deployment, count(DISTINCT {d.c['pod_uid']}) AS pods, max({d.vi}) AS most_bytes
FROM {d.t}
WHERE {where(d, 'k8s.pod.memory.working_set', cl(d), d.deployment_like(pattern), rng(d, six, at))}
GROUP BY 1, 2 ORDER BY 1, 2""", key=["namespace", "deployment"], exact=["pods", "most_bytes"])

    def avg_of(d, metric, value, name):
        return f"""SELECT {d.c['pod_uid']} AS pod_uid, avg({value}) AS {name}
  FROM {d.t}
  WHERE {where(d, metric, cl(d), ns(d, p['namespace']), rng(d, hour, at))}
  GROUP BY 1"""

    add("m13", "a ratio of two metrics", f"For each pod of namespace {p['namespace']}: its average CPU in use for each GiB of its average working "
        "set memory, over the hour to the instant.",
        lambda d: f"""WITH cpu AS (
  {avg_of(d, 'k8s.pod.cpu.usage', d.vd, 'cores')}),
mem AS (
  {avg_of(d, 'k8s.pod.memory.working_set', d.vi, 'bytes')})
SELECT cpu.pod_uid AS pod_uid, cores, bytes, cores / (bytes / 1073741824.0) AS cores_per_gib
FROM cpu JOIN mem ON cpu.pod_uid = mem.pod_uid ORDER BY 1""", key=["pod_uid"], approx=["cores", "bytes", "cores_per_gib"])

    add("m14", "a ratio of two metrics", f"The requests service {p['service']} served in the six hours to the instant and how many of them ended "
        "with a status of 500 or more, by route. The status is an attribute sent as a whole number.",
        lambda d: f"""WITH lives AS (
  SELECT {d.c['route']} AS route, {d.c['status']} AS status,
         max({d.count}) FILTER (WHERE {d.after(six)}) AS at_end,
         max({d.count}) FILTER (WHERE {d.upto(six)}) AS before
  FROM {d.t}
  WHERE {where(d, 'http.server.request.duration', *svc(d), rng(d, six - 300, at))}
  GROUP BY {d.c['pod_uid']}, {d.c['method']}, {d.c['route']}, {d.c['status']}, {d.start})
SELECT route, sum(at_end - coalesce(before, 0)) AS requests,
       sum(CASE WHEN status >= 500 THEN at_end - coalesce(before, 0) ELSE 0 END) AS errors
FROM lives WHERE at_end IS NOT NULL
GROUP BY route ORDER BY route""", key=["route"], exact=["requests", "errors"], rule="lives")

    add("m15", "what was absent", f"The pods of cluster {p['cluster']} that reported k8s.pod.cpu.usage in the ten minutes to the instant and "
        "nothing in the ten minutes after it.",
        lambda d: f"""SELECT {d.c['pod_uid']} AS pod_uid, {d.c['pod']} AS pod, {d.c['namespace']} AS namespace, max({d.time}) AS last_time_ns
FROM {d.t}
WHERE {where(d, 'k8s.pod.cpu.usage', cl(d), rng(d, at - 600, at + 600))}
GROUP BY 1, 2, 3 HAVING max({d.time}) <= {at * 10**9}
ORDER BY 1""", key=["pod_uid"], exact=["pod", "namespace", "last_time_ns"])

    add("m16", "a sum of deltas", f"The messages the pods of deployment {p['worker']} took from each queue in each hour of the six to the instant "
        "(messaging.client.consumed.messages, a sum whose points are deltas).",
        lambda d: f"""SELECT {d.step(d.time, 3600)} AS hour_start, {d.c['destination']} AS destination, sum({d.vi}) AS messages, count(*) AS points
FROM {d.t}
WHERE {where(d, 'messaging.client.consumed.messages', cl(d), ns(d, p['worker_namespace']), d.deployment(p['worker']), rng(d, six, at))}
GROUP BY 1, 2 ORDER BY 1, 2""", key=["hour_start", "destination"], exact=["messages", "points"])

    add("m17", "two metrics at an instant", f"The deployments of cluster {p['cluster']} with fewer pods available than desired at the instant: "
        "the newest point of each of the two metrics in the minute to it.",
        lambda d: f"""WITH newest AS (
  SELECT {d.metric} AS metric, {d.c['deployment_uid']} AS uid, {d.c['namespace']} AS namespace, {d.c['deployment']} AS deployment, {d.vi} AS pods,
         row_number() OVER (PARTITION BY {d.metric}, {d.c['deployment_uid']} ORDER BY {d.time} DESC) AS rn
  FROM {d.t}
  WHERE {d.metric} IN ('k8s.deployment.pod.desired', 'k8s.deployment.pod.available') AND {cl(d)} AND {rng(d, at - 60, at)}),
pair AS (
  SELECT uid, namespace, deployment,
         max(CASE WHEN metric = 'k8s.deployment.pod.desired' THEN pods END) AS desired,
         max(CASE WHEN metric = 'k8s.deployment.pod.available' THEN pods END) AS available
  FROM newest WHERE rn = 1 GROUP BY uid, namespace, deployment)
SELECT uid, namespace, deployment, desired, available FROM pair WHERE available < desired ORDER BY uid""",
        key=["uid"], exact=["namespace", "deployment", "desired", "available"])
    return Q


def compare(q, truth, got):
    """None when the answer is the truth's; otherwise the first difference, and the widest gap between numbers allowed to differ."""
    worst = 0.0
    if len(truth) != len(got):
        return f"{len(got)} rows where the truth has {len(truth)}", worst
    if q["key"]:
        index = {tuple(r.get(k) for k in q["key"]): r for r in got}
        if len(index) != len(got):
            return "two rows of the answer have the same key", worst
        pairs = []
        for r in truth:
            k = tuple(r[k] for k in q["key"])
            if k not in index:
                return f"no row for {dict(zip(q['key'], k))}", worst
            pairs.append((r, index[k]))
    else:
        pairs = list(zip(truth, got))
    for want, have in pairs:
        for col in q["exact"]:
            if col not in have or want[col] != have[col]:
                return f"{col}: {have.get(col)!r} where the truth has {want[col]!r} in {({k: want[k] for k in q['key']})}", worst
        for col in q["approx"]:
            a, b = want[col], have.get(col)
            if a is None or b is None:
                if a is not b:
                    return f"{col}: {b!r} where the truth has {a!r}", worst
                continue
            gap = abs(a - b) / max(abs(a), abs(b), 1e-300)
            worst = max(worst, gap)
            if gap > TOLERANCE:
                return f"{col}: {b!r} where the truth has {a!r} in {({k: want[k] for k in q['key']})}", worst
    return None, worst


def post(url, body, timeout=900):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json"}, method="POST")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, text = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read()
    except Exception as e:  # the reader went away, or never answered
        status, text = 0, repr(e).encode()
    return status, text, (time.perf_counter() - started) * 1000


def send(url, data, headers, timeout):
    """A POST: its status, the reply's body, and the milliseconds from its sending until the body had been read whole."""
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, text = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read()
    except Exception as e:  # the engine went away, or never answered
        status, text = 0, repr(e).encode()
    return status, text, (time.perf_counter() - started) * 1000


class AskSiglake:
    """A Siglake reader's SQL endpoint. The worker of engines/duckdb/serve.py answers in the same form."""
    engine = "siglake"

    def __init__(self, url):
        self.url = url

    def ask(self, sql, deadline, sample):
        return post(self.url + "/api/v1/sql", {"query": sql}, timeout=deadline)

    def answer(self, text):
        """The rows of a reply, whether it was cut short, and what the engine says of the request."""
        body = json.loads(text)
        stats = body.get("stats") or {}
        return body["rows"], body.get("truncated"), body.get("row_count"), {name: stats[key] for key, name in
                                                                         (("gets", "gets"), ("bytes", "bytes"), ("elapsed_ms", "reader_ms")) if key in stats}

    def after(self, sample):
        """What the engine can say of the request only once it is over; outside the request's time."""

    def account(self, block):
        """The same for a block of requests at once."""

    def is_ready(self):
        return urllib.request.urlopen(self.url + "/readyz", timeout=5).status == 200


class AskDuckDB(AskSiglake):
    """The worker of engines/duckdb/serve.py: Siglake's form, and its count of the GETs and bytes of the request just answered,
    which it makes from DuckDB's HTTP log after the answer has gone."""
    engine = "duckdb"

    def after(self, sample):
        try:
            with urllib.request.urlopen(self.url + "/account", timeout=120) as r:
                said = json.loads(r.read())
            sample.update(gets=said["gets"], bytes=said["bytes"], reader_ms=said["elapsed_ms"])
        except Exception as e:  # the account is beside the measurement, never part of it
            sample["account_failed"] = repr(e)[:200]


class AskClickHouse(AskSiglake):
    """ClickHouse's HTTP interface. Its caches of results are off (the query cache, which is off unless asked for, and the
    cache of which granules a condition matched), as the hard log test's ClickHouse had them; everything else is its own."""
    engine = "clickhouse"
    settings = dict(default_format="JSON", output_format_json_quote_64bit_integers=0, use_query_cache=0, use_query_condition_cache=0)

    def ask(self, sql, deadline, sample):
        sample["query_id"] = str(uuid.uuid4())
        return send(self.url + "/?" + urllib.parse.urlencode(dict(self.settings, query_id=sample["query_id"])), sql.encode(), {}, deadline)

    def answer(self, text):
        body = json.loads(text)
        return body["data"], False, body.get("rows"), {}

    def account(self, block):
        """S3 GETs, bytes read from S3 and the server's own time for finished requests, from system.query_log. That log
        alone is flushed: a flush of every log waits minutes for the log of stack samples after a load."""
        ids = ", ".join(f"'{s['query_id']}'" for s in block if "query_id" in s)
        try:
            send(self.url + "/", b"SYSTEM FLUSH LOGS query_log", {}, 120)
            status, text, _ = send(self.url + "/?" + urllib.parse.urlencode(dict(default_format="JSON", output_format_json_quote_64bit_integers=0)),
                                   ("SELECT query_id, ProfileEvents['S3GetObject'] AS gets, ProfileEvents['ReadBufferFromS3Bytes'] AS bytes, query_duration_ms "
                                    f"FROM system.query_log WHERE type = 'QueryFinish' AND query_id IN ({ids})").encode(), {}, 120)
            said = {r["query_id"]: r for r in json.loads(text)["data"]} if status == 200 else {}
        except Exception as e:
            said = {}
            print(f"account failed: {e!r}", flush=True)
        for s in block:
            if s.get("query_id") in said:
                r = said[s["query_id"]]
                s.update(gets=int(r["gets"]), bytes=int(r["bytes"]), reader_ms=int(r["query_duration_ms"]))

    def is_ready(self):
        if urllib.request.urlopen(self.url + "/ping", timeout=5).status != 200:
            return False
        return send(self.url + "/", b"SELECT 1", {}, 5)[0] == 200


ASKERS = {"siglake": AskSiglake, "clickhouse": AskClickHouse, "duckdb": AskDuckDB}

# Grafana Mimir is asked in PromQL, not SQL: its questions and its asking are kept with its recipe, engines/mimir.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "engines", "mimir"))
import mimir_promql  # noqa: E402

DIALECTS["mimir"], TABLES["mimir"], ASKERS["mimir"] = mimir_promql.Mimir, "anonymous", mimir_promql.AskMimir


def one(q, d, asker, want, deadline):
    """One request: its time by this process's clock, its outcome, and what the engine says it read."""
    begin = time.perf_counter()
    sent = time.time()
    sample = dict(id=q["id"], sent=round(sent, 3))
    status, text, ms = asker.ask(q["sql"](d), deadline, sample)
    sample.update(ms=round(ms, 3), http=status)
    words = text.decode("utf-8", "replace")
    if ms > deadline * 1000 or (status == 0 and "timed out" in words):
        sample["status"] = "timeout"
    elif status == 200:
        rows, truncated, row_count, said = asker.answer(text)
        diff, worst = compare(q, want, rows)
        if truncated:
            diff = "the answer was cut short"
        sample.update(status="passed" if diff is None else "wrong", rows=row_count, widest_gap=worst)
        sample.update(said)
        if diff is not None:
            sample["detail"] = diff
    else:
        sample.update(status="error", detail=words[:1500])
    if sample["status"] != "timeout":
        asker.after(sample)
    sample["whole_ms"] = round((time.perf_counter() - begin) * 1000, 3)
    return sample


def ready(asker, limit=900):
    began = time.perf_counter()
    while time.perf_counter() - began < limit:
        try:
            if asker.is_ready():
                return
        except Exception:
            pass
        time.sleep(0.05)
    raise SystemExit("the engine did not become ready")


def p95(values):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def refusal(samples):
    """Why an engine would not answer, where every request of a question was told so and told the same: the `kind` in its
    replies, or `memory` for a 507 that names none."""
    reasons = set()
    for s in samples:
        if s["status"] != "error":
            return None
        kind = re.search(r'"kind"\s*:\s*"([^"]+)"', s.get("detail", ""))
        named = re.search(r"\(([A-Z][A-Z_]+)\)", s.get("detail", ""))   # ClickHouse: Code: 241. DB::Exception: ... (MEMORY_LIMIT_EXCEEDED)
        reasons.add(kind.group(1) if kind else ("memory" if s.get("http") == 507 or (named and named.group(1) == "MEMORY_LIMIT_EXCEEDED")
                                                else named.group(1) if named else None))
    return reasons.pop() if len(reasons) == 1 and None not in reasons else None


def record(args, m, Q, about_corpus):
    with open(os.path.join(args.run, "samples.jsonl")) as f:
        samples = [json.loads(line) for line in f]
    about = json.load(open(os.path.join(args.run, "about.json")))
    load = json.load(open(args.load))
    once = {}
    if os.path.exists(os.path.join(args.run, "answers.json")):
        once = json.load(open(os.path.join(args.run, "answers.json")))["results"]
    queries = []
    for q in Q:
        entry = {"id": q["id"], "family": q["family"], "asks": q["asks"], "sql": q["sql"](dialect(args.engine, args.table)), "truth_sql": q["sql"](DuckDB())}
        mine = [s for s in samples if s["id"] == q["id"]]
        cold = [s for s in mine if s["phase"] == "cold"]
        warm = [s for s in mine if s["phase"] == "warm"]
        expected = about["rounds"] * (1 + about["warm"])
        statuses = sorted({s["status"] for s in mine})
        entry["requests"] = len(mine)
        entry["answers_equal_to_truth"] = sum(s["status"] == "passed" for s in mine)
        if q["id"] in once:
            entry["asked_once_before"] = {k: once[q["id"]][k] for k in ("status", "ms", "detail") if k in once[q["id"]]}
        if statuses != ["passed"] or len(mine) != expected:
            entry["status"] = "timeout" if "timeout" in statuses else (statuses[0] if len(statuses) == 1 else "mixed")
            entry["statuses"] = {st: sum(s["status"] == st for s in mine) for st in statuses}
            if refusal(mine):
                entry["status"], entry["reason"] = "refused", refusal(mine)
                entry["http"] = sorted({s["http"] for s in mine if s.get("http")})
            if "timeout" in statuses:
                entry["deadline_seconds"] = about["deadline_seconds"]
            details = sorted({s["detail"] for s in mine if "detail" in s})
            if details:
                entry["details"] = details[:3]
            queries.append(entry)
            continue
        entry["status"] = "passed"
        entry["cold_ms"] = round(statistics.median(s["ms"] for s in cold), 1)
        entry["cold_p95_ms"] = round(p95([s["ms"] for s in cold]), 1)
        entry["warm_ms"] = round(statistics.median(s["ms"] for s in warm), 1)
        entry["warm_p95_ms"] = round(p95([s["ms"] for s in warm]), 1)
        entry["cold_whole_ms"] = round(statistics.median(s["whole_ms"] for s in cold), 1)
        entry["warm_whole_ms"] = round(statistics.median(s["whole_ms"] for s in warm), 1)
        for phase, group in (("cold", cold), ("warm", warm)):
            for key in ("gets", "bytes"):
                if all(key in s for s in group):
                    entry[f"{phase}_{key}"] = int(statistics.median(s[key] for s in group))
        entry["ready_seconds"] = round(statistics.median(s["ready_seconds"] for s in cold), 2)
        queries.append(entry)
    rec = {
        "source": args.source,
        "protocol": (f"Each question: the reader's process stopped, the host page cache dropped, a new reader started and ready, then one cold "
                     f"request and {about['warm']} warm ones; {about['rounds']} rounds, the questions' order turned from round to round. A request "
                     f"has {about['deadline_seconds']:g} seconds from when it is sent. Medians of the {about['rounds']} cold and of the "
                     f"{about['rounds'] * about['warm']} warm requests. Every answer is compared with the truth."),
        "engine": args.engine_name,
        "machine": args.machine,
        "region": args.region,
        "date": args.date or time.strftime("%Y-%m-%d", time.gmtime(min(s["sent"] for s in samples))),
        "rounds": about["rounds"],
        "warm_requests_a_round": about["warm"],
        "deadline_seconds": about["deadline_seconds"],
        "table": args.table,
        "rows": m["points"],
        "corpus": dict(about_corpus, requests=m["requests"], uncompressed_otlp_bytes=m["uncompressed_otlp_bytes"], span_seconds=m["span_seconds"],
                       series_ever_seen=m["series_ever_seen"], series_alive_in_an_hour=m["series_alive_in_an_hour"], by_kind=m["by_kind"]),
        "load": load,
        "setup": json.load(open(args.setup)) if args.setup else about.get("setup", {}),
        "notes": args.note,
        "queries": queries,
    }
    rec["corpus"].pop("picks", None)
    with open(args.output, "w") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    print(f"{args.output}: {sum(e['status'] == 'passed' for e in queries)} of {len(queries)} questions with every answer the truth's")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["sql", "truth", "answers", "timed", "record"])
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--engine", default="siglake", choices=sorted(DIALECTS))
    ap.add_argument("--table", help="siglake: the table's name with the reader (metrics unless given); clickhouse: the database; duckdb: the view")
    ap.add_argument("--points")
    ap.add_argument("--out")
    ap.add_argument("--truth")
    ap.add_argument("--url")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--warm", type=int, default=5)
    ap.add_argument("--deadline", type=float)
    ap.add_argument("--stop")
    ap.add_argument("--start")
    ap.add_argument("--setup", help="a JSON file that says what was run and how. timed: kept in the run's about.json; record: written in its place")
    ap.add_argument("--only")
    ap.add_argument("--run")
    ap.add_argument("--load")
    ap.add_argument("--engine-name")
    ap.add_argument("--machine")
    ap.add_argument("--region", help="record: where the machine and the table were")
    ap.add_argument("--date", help="record: the day of the run, YYYY-MM-DD; the day the first request was sent if not given")
    ap.add_argument("--source")
    ap.add_argument("--note", action="append", default=[])
    ap.add_argument("-o", "--output")
    args = ap.parse_args()
    args.table = args.table or TABLES[args.engine]
    m = json.load(open(args.manifest))
    Q = questions(m)
    if args.only:
        Q = [q for q in Q if q["id"] in args.only.split(",")]
    about = dict(version=m["version"], preset=m["preset"], points=m["points"], generator_sha256=m["generator_sha256"], picks=m["picks"])
    if args.command == "sql":
        engines = (Siglake(args.table), DuckDB(), ClickHouse(), DuckDBStore(), mimir_promql.Mimir())
        json.dump(dict(corpus=about, tolerance=TOLERANCE, questions=[
            dict({k: q[k] for k in ("id", "family", "asks", "rule", "key", "exact", "approx")}, sql={e.name: q["sql"](e) for e in engines}) for q in Q]),
            sys.stdout, indent=1)
        print()
        return 0
    if args.command == "truth":
        import duckdb
        con = duckdb.connect()
        con.execute(f"CREATE VIEW points AS SELECT * FROM read_parquet('{args.points}/points-*.parquet')")
        answers = {}
        for q in Q:
            started = time.time()
            cur = con.execute(q["sql"](DuckDB()))
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            answers[q["id"]] = dict(columns=cols, rows=rows)
            print(f"{q['id']} {len(rows)} rows {time.time() - started:.2f} s  {q['family']}", flush=True)
        with open(args.out, "w") as f:
            json.dump(dict(corpus=about, by=f"duckdb {duckdb.__version__}", tolerance=TOLERANCE, answers=answers), f, indent=1)
        return 0
    if args.command == "record":
        record(args, m, Q, about)
        return 0
    truth = json.load(open(args.truth))
    assert truth["corpus"]["generator_sha256"] == m["generator_sha256"] and truth["corpus"]["points"] == m["points"], "the truth is of another corpus"
    d, asker = dialect(args.engine, args.table), ASKERS[args.engine](args.url)
    os.makedirs(args.out, exist_ok=True)
    if args.command == "answers":
        results = {}
        for q in Q:
            results[q["id"]] = s = one(q, d, asker, truth["answers"][q["id"]]["rows"], args.deadline or 900.0)
            asker.account([s])
            print(f"{q['id']} {s['status']:8s} {s['ms']:10.1f} ms  {s.get('detail', '')[:400]}", flush=True)
        equal = sum(s["status"] == "passed" for s in results.values())
        with open(os.path.join(args.out, "answers.json"), "w") as f:
            json.dump(dict(corpus={k: v for k, v in about.items() if k != "picks"}, asked=len(Q), equal=equal, results=results), f, indent=1)
        print(f"{equal} of {len(Q)} asked equal the truth's", flush=True)
        return 0 if equal == len(Q) else 1
    deadline = args.deadline or 60.0
    path = os.path.join(args.out, "samples.jsonl")
    if os.path.exists(path):
        raise SystemExit(f"{path} exists: a run writes into a new directory")
    with open(path, "w") as log:
        for rnd in range(args.rounds):
            shift = rnd * 5 % len(Q)
            for q in Q[shift:] + Q[:shift]:
                subprocess.run(args.stop, shell=True, check=True)
                began = time.perf_counter()
                subprocess.run(args.start, shell=True, check=True)
                ready(asker)
                waited = time.perf_counter() - began
                block = []
                for seq in range(1 + args.warm):
                    sample = one(q, d, asker, truth["answers"][q["id"]]["rows"], deadline)
                    sample.update(round=rnd, seq=seq, phase="cold" if seq == 0 else "warm")
                    if seq == 0:
                        sample["ready_seconds"] = round(waited, 3)
                    block.append(sample)
                    if sample["status"] == "timeout":
                        break   # the reader may still be at it; the next block starts a new one
                asker.account(block)
                for sample in block:
                    log.write(json.dumps(sample) + "\n")
                log.flush()
                cold, warm_ms = block[0], sorted(s["ms"] for s in block[1:])
                print(f"round {rnd} {q['id']} ready {waited:6.2f}s cold {cold['ms']:10.1f} ms ({cold['status']}) warm median "
                      f"{warm_ms[len(warm_ms) // 2] if warm_ms else float('nan'):10.1f} ms gets {cold.get('gets')} bytes {cold.get('bytes')}"
                      + (f"  {cold.get('detail', '')[:300]}" if cold["status"] != "passed" else ""), flush=True)
    with open(os.path.join(args.out, "about.json"), "w") as f:
        json.dump(dict(engine=args.engine, rounds=args.rounds, warm=args.warm, deadline_seconds=deadline, finished=time.time(),
                       setup=json.load(open(args.setup)) if args.setup else {}), f, indent=1)
    print("TIMED-DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
