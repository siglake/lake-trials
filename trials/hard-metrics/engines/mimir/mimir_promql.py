#!/usr/bin/env python3
"""mimir_promql.py: the hard metrics test's eighteen questions as Grafana Mimir is asked them, and the asking.

Mimir is asked in PromQL through its Prometheus query API
(`/prometheus/api/v1/query` and `/prometheus/api/v1/query_range`), one request
a question. questions.py takes the two classes here as its engine `mimir`.

A question's text is what `questions.py` keeps as its `sql`:

    #! {"api": "query", "time": 1793944800, ...}     the request, and how its reply is laid out as rows
    # said ...                                       how near the question PromQL can come, and where it cannot
    <PromQL>

Mimir computes the answer. What is done here with its reply is only this: a
series of the reply becomes a number in a row. The labels named in `keys` say
which row (under the truth's column names), the label `v` says which column
(a reply of one column names it in `value`), a step of a range query gives the
row's window, and a number is written as the truth writes it (a whole number
as a whole number; a time in seconds, which Mimir gives to the millisecond, in
nanoseconds). Nothing is added up, compared, sorted or left out here. A
question whose answer would have to be worked out from Mimir's reply is not
asked: its text says why, and it is recorded as `cannot_be_said`.

What Mimir's OTLP endpoint made of the corpus, which every question below
rests on (engines/mimir/NOTES.md has it whole):

  names        a dot in a metric's or an attribute's name is an underscore
  attributes   a point's attributes and the resource attributes named in
               -distributor.otel-promote-resource-attributes are labels; a
               value sent as a whole number is its digits as text
  times        to the millisecond, which is what the corpus has; the start
               time of a cumulative point is not kept
  histogram    one series for each bound (`_bucket`, with `le`, each holding
               the count up to that bound), and `_sum` and `_count`
  exponential  one series of native histograms
  delta sum    its points as they are
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

KINDS = {
    "gauge": ["k8s.node.cpu.usage", "k8s.node.uptime", "k8s.pod.cpu.usage"],
    "sum": ["k8s.node.memory.working_set", "k8s.node.filesystem.usage", "k8s.node.network.io", "system.cpu.time", "system.disk.io",
            "k8s.pod.cpu.time", "k8s.pod.memory.working_set", "k8s.pod.network.io", "container.cpu.time", "container.memory.working_set",
            "k8s.deployment.pod.desired", "k8s.deployment.pod.available", "k8s.container.restart.count", "http.server.active_requests",
            "messaging.client.consumed.messages"],
    "histogram": ["http.server.request.duration"],
    "exponential_histogram": ["http.client.request.duration"],
}
MS = 0.001   # Mimir's times are whole milliseconds


def name(metric, kind=None):
    """The series whose samples are a metric's points, one for one."""
    return metric.replace(".", "_") + ("_count" if kind == "histogram" else "")


def sel(metric, **labels):
    """A selector. A label given as NAME__re is matched by a pattern."""
    inside = ", ".join(f'{k[:-4]}=~"{v}"' if k.endswith("__re") else f'{k}="{v}"' for k, v in labels.items())
    return f"{metric}{{{inside}}}" if inside else metric


def dur(seconds):
    """A PromQL duration."""
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds % n == 0:
            return f"{seconds // n}{unit}"
    return f"{seconds}s"


def col(expr, column):
    return f'label_replace({expr}, "v", "{column}", "", "")'


def le(bound):
    return "+Inf" if bound is None else (str(int(bound)) if float(bound).is_integer() else repr(float(bound)))


def text(head, said, promql):
    return "\n".join(["#! " + json.dumps(head)] + ["# " + line for line in said] + [promql])


class Mimir:
    """Grafana Mimir 3.2.7 loaded through its own OTLP endpoint: a series a metric with its labels, asked in PromQL."""
    name = "mimir"

    def __init__(self, tenant="anonymous"):
        self.t = tenant

    def own(self, ident, K):
        return getattr(self, ident)(K)

    @staticmethod
    def where(cluster=None, namespace=None, deployment=None, **more):
        labels = {}
        if cluster:
            labels["k8s_cluster_name"] = cluster
        if namespace:
            labels["k8s_namespace_name"] = namespace
        if deployment:
            labels["k8s_deployment_name"] = deployment
        labels.update(more)
        return labels

    def m00(self, K):
        r = f"[{dur(K['s1'] - K['s0'] + 1)}]"
        each = [col_kind(" + ".join(f"sum(count_over_time({name(m, kind)}{r}))" for m in metrics), kind) for kind, metrics in KINDS.items()]
        return text(dict(api="query", time=K["s1"], keys={"kind": "kind"}, value="points", types={"points": "int"}),
                    ["said with a difference: Mimir's series do not say a metric's kind, so the question names the metrics of each kind;",
                     "a histogram's points are counted as the samples of its _count series."],
                    "\nor ".join(each))

    def m01(self, K):
        p = K["p"]
        x = sel("k8s_pod_cpu_usage", k8s_pod_uid=p["pod_uid"])
        return text(dict(api="query", time=K["at"], keys={}, types={"time_ns": "ns", "cores": "float"}),
                    ["said exactly: an instant query looks back five minutes for the newest sample, which is Mimir's default",
                     "(-querier.lookback-delta) and the question's five minutes."],
                    f"{col(f'timestamp({x})', 'time_ns')}\nor {col(x, 'cores')}")

    def m02(self, K):
        p = K["p"]
        x = f"last_over_time({sel('k8s_pod_memory_working_set', **self.where(p['cluster'], p['namespace']))}[2m])"
        return text(dict(api="query", time=K["at"], keys={}, types={"pods": "int", "bytes": "int"}),
                    ["said exactly."],
                    f"{col(f'count(count by (k8s_pod_uid) ({x}))', 'pods')}\nor {col(f'sum({x})', 'bytes')}")

    def windows(self, a, b, seconds):
        """A range query whose steps end a millisecond before each boundary: a window is then [start, start + seconds),
        as the truth's are, where a step on the boundary itself would make it (start, start + seconds]."""
        return dict(api="query_range", start=a + seconds - MS, end=b - MS, step=seconds)

    KEPT = ["PromQL then sees that a counter began again only where its value falls. What PromQL can say from what is",
            "kept, it says: an increase is the plain difference from the sample in the five minutes before a range to the",
            "last sample in it, a fall taken as a new beginning (`anchored`, which extrapolates nothing; experimental,",
            "-query-frontend.enabled-promql-extended-range-selectors), and a series with no sample in those five minutes",
            "is new in the range, its first value counted whole (first_over_time ... unless ... offset)."]
    NO_START = ["said with a difference: a cumulative point of the corpus carries its start time, and the truth takes a",
                "counter's whole value from where the start time is newer. Mimir keeps the sample and not the start time."] + KEPT

    @staticmethod
    def grown(x, seconds):
        """A series' increase over a range: `anchored`'s, and with it the first value of a series that has no sample in
        the five minutes before the range. A series with one of the two and not the other has that one."""
        r = dur(seconds)
        a, new = f"increase({x}[{r}] anchored)", f"(first_over_time({x}[{r}]) unless {x} offset {r})"
        return f"({a} + {new} or {a} or {new})"
    ENDS = ["The first window takes in a point on the range's first instant and the last leaves out one on its last,",
            "where the truth does the opposite."]

    def m03(self, K):
        p = K["p"]
        x = sel("container_cpu_time", **self.where(p["crash_cluster"], p["crash_namespace"], p["crash_workload"]))
        return text(dict(self.windows(K["crash0"], K["crash1"], 300), keys={}, window=dict(column="window_start", seconds=300),
                         types={"increase": "float", "resets": "int"}),
                    self.NO_START + ["`resets` counts the falls of a value."] + self.ENDS,
                    f"{col(f'sum({self.grown(x, 300)})', 'increase')}\nor {col(f'sum(resets({x}[5m] anchored))', 'resets')}")

    def m04(self, K):
        p = K["p"]
        x = sel("k8s_pod_network_io", **self.where(p["cluster"], p["namespace"]))
        by = "sum by (network_io_direction)"
        return text(dict(self.windows(K["day"], K["at"], 3600), keys={"network_io_direction": "direction"}, window=dict(column="window_start", seconds=3600),
                         types={"increase": "int", "resets": "int"}),
                    self.NO_START + ["`resets` counts the falls of a value."] + self.ENDS,
                    f"{col(f'{by} ({self.grown(x, 3600)})', 'increase')}\nor {col(f'{by} (resets({x}[1h] anchored))', 'resets')}")

    def m05(self, K):
        p = K["p"]
        x = sel("k8s_pod_memory_working_set", **self.where(p["cluster"]))
        return text(dict(api="query", time=K["at"], keys={"k8s_pod_uid": "pod_uid", "k8s_pod_name": "pod", "k8s_namespace_name": "namespace"},
                         value="bytes", types={"bytes": "int"}, order="as Mimir returns them"),
                    ["said exactly, but for the order of two pods with the same bytes, which PromQL does not say."],
                    f"sort_desc(topk(10, last_over_time({x}[1m])))")

    def svc(self, K, **more):
        p = K["p"]
        return self.where(p["cluster"], p["service_namespace"], p["service"], **more)

    LIVES = ["said with a difference: a cumulative point of the corpus carries its start time, and the truth's rule is by",
             "lives, a series and a start time. Mimir keeps the sample and not the start time."] + KEPT

    def m06(self, K):
        edges = [le(b) for b in K["edges"][1:-1]] + [le(None)]

        def upto(bound):
            return f"sum by (http_route) ({self.grown(sel('http_server_request_duration_bucket', **self.svc(K, le=bound)), K['at'] - K['day'])})"
        each = [col_bucket(upto(edges[0]), 1)] + [col_bucket(f"{upto(edges[i])}\n   - {upto(edges[i - 1])}", i + 1) for i in range(1, 15)]
        return text(dict(api="query", time=K["at"], keys={"http_route": "route", "bucket": "bucket"}, value="requests",
                         types={"bucket": "int", "requests": "int"}),
                    self.LIVES + ["A bucket's own count is the count up to its bound less the count up to the bound below it."],
                    "\nor ".join(each))

    def m07(self, K):
        r = K["at"] - K["day"]
        by_le = f"sum by (http_route, le) ({self.grown(sel('http_server_request_duration_bucket', **self.svc(K)), r)})"
        total = f"sum by (http_route) ({self.grown(sel('http_server_request_duration_bucket', **self.svc(K, le='+Inf')), r)})"
        some = f"({total} > 0)"
        bucket = f"(count by (http_route) ({by_le} < on (http_route) group_left () (0.95 * {total})) + 1 or {some} * 0 + 1)"
        return text(dict(api="query", time=K["at"], keys={"http_route": "route"}, types={"requests": "int", "bucket": "int", "p95": "float"}),
                    self.LIVES + ["histogram_quantile places the rank in its bucket by a straight line, from nought in the first bucket,",
                                  "and gives the highest bound, 10 s, for a rank in the last."],
                    f"{col(some, 'requests')}\nor {col(f'{bucket} and on (http_route) {some}', 'bucket')}\n"
                    f"or {col(f'histogram_quantile(0.95, {by_le}) and on (http_route) {some}', 'p95')}")

    def m08(self, K):
        return text(dict(cannot="PromQL has no function that gives the bucket of a native histogram a rank falls in, that bucket's bound or "
                                "the histogram's scale. What it has places a value inside the bucket (Prometheus' documentation: \"the "
                                "`histogram_quantile()` function interpolates the quantile value within the bucket the quantile value falls "
                                "into\"), so the scale, the bucket's number and its bound would have to be worked out outside Mimir from "
                                "the buckets it returns, and the test takes no answer that the engine did not compute."),
                    ["cannot be said. What PromQL can say instead is the 99th percentile itself, placed inside its bucket, and",
                     "the count of the requests:",
                     "histogram_quantile(0.99, sum(increase(http_client_request_duration{...}[1h] anchored)))",
                     "histogram_count(sum(increase(http_client_request_duration{...}[1h] anchored)))"],
                    "")

    def m09(self, K):
        each = [col_metric(f"count(last_over_time({name(m, kind)}[1h]))", m) for kind, metrics in KINDS.items() for m in metrics]
        return text(dict(api="query", time=K["at"], keys={"metric": "metric"}, value="series", types={"series": "int"}),
                    ["said exactly as far as a series is the same thing: here a metric with all its labels, which are the point's",
                     "attributes and the promoted resource attributes; a histogram's series are counted by its _count series.",
                     "Each metric is named with its own name, which Mimir holds with underscores for the dots."],
                    "\nor ".join(each))

    def m10(self, K):
        r = f"[{dur(K['s1'] - K['s0'] + 1)}]"
        each = [col_kind(" + ".join(f"count(last_over_time({name(m, kind)}{r}))" for m in metrics), kind) for kind, metrics in KINDS.items()]
        return text(dict(api="query", time=K["s1"], keys={"kind": "kind"}, value="series", types={"series": "int"}),
                    ["said with a difference: Mimir's series do not say a metric's kind, so the question names the metrics of each kind;",
                     "a series is a metric with all its labels, and a histogram's are counted by its _count series."],
                    "\nor ".join(each))

    def m11(self, K):
        r = f"[{dur(K['step'])}]"
        by = "sum by (k8s_cluster_name)"
        return text(dict(self.windows(K["s0"], K["s1"], K["step"]), keys={"k8s_cluster_name": "cluster"}, window=dict(column="step_start", seconds=K["step"]),
                         types={"points": "int", "cores": "float"}),
                    ["said exactly: the average of the points is the sum of the values over the count of the points."],
                    f"{col(f'{by} (count_over_time(k8s_pod_cpu_usage{r}))', 'points')}\n"
                    f"or {col(f'{by} (sum_over_time(k8s_pod_cpu_usage{r})) / {by} (count_over_time(k8s_pod_cpu_usage{r}))', 'cores')}")

    def m12(self, K):
        p = K["p"]
        x = sel("k8s_pod_memory_working_set", **self.where(p["cluster"], k8s_deployment_name__re=K["pattern"].strip("^$")))
        by, r = "(k8s_namespace_name, k8s_deployment_name)", f"[{dur(K['at'] - K['six'])}]"
        return text(dict(api="query", time=K["at"], keys={"k8s_namespace_name": "namespace", "k8s_deployment_name": "deployment"},
                         types={"pods": "int", "most_bytes": "int"}),
                    ["said exactly: a PromQL pattern is matched against the whole value, as the question's ^ and $ ask."],
                    f"{col(f'count by {by} (count by (k8s_namespace_name, k8s_deployment_name, k8s_pod_uid) (max_over_time({x}{r})))', 'pods')}\n"
                    f"or {col(f'max by {by} (max_over_time({x}{r}))', 'most_bytes')}")

    def m13(self, K):
        p = K["p"]

        def avg(metric):
            x = sel(metric, **self.where(p["cluster"], p["namespace"]))
            return f"(sum by (k8s_pod_uid) (sum_over_time({x}[1h])) / sum by (k8s_pod_uid) (count_over_time({x}[1h])))"
        cores, mem = avg("k8s_pod_cpu_usage"), avg("k8s_pod_memory_working_set")
        return text(dict(api="query", time=K["at"], keys={"k8s_pod_uid": "pod_uid"}, types={"cores": "float", "bytes": "float", "cores_per_gib": "float"}),
                    ["said exactly."],
                    f"{col(f'{cores} and on (k8s_pod_uid) {mem}', 'cores')}\nor {col(f'{mem} and on (k8s_pod_uid) {cores}', 'bytes')}\n"
                    f"or {col(f'{cores} / on (k8s_pod_uid) ({mem} / 1073741824)', 'cores_per_gib')}")

    def m14(self, K):
        def n(**more):
            return f"sum by (http_route) ({self.grown(sel('http_server_request_duration_count', **self.svc(K, **more)), K['at'] - K['six'])})"
        failed = n(http_response_status_code__re="[5-9]..")
        return text(dict(api="query", time=K["at"], keys={"http_route": "route"}, types={"requests": "int", "errors": "int"}),
                    self.LIVES + ["The status was sent as a whole number and is text in Mimir: 500 or more is said as a pattern, [5-9] and two more digits."],
                    f"{col(n(), 'requests')}\nor {col(f'({failed} or {n()} * 0)', 'errors')}")

    def m15(self, K):
        p, at = K["p"], K["at"]
        x = sel("k8s_pod_cpu_usage", **self.where(p["cluster"]))
        by = "max by (k8s_pod_uid, k8s_pod_name, k8s_namespace_name)"
        return text(dict(api="query", time=at, keys={"k8s_pod_uid": "pod_uid", "k8s_pod_name": "pod", "k8s_namespace_name": "namespace"},
                         value="last_time_ns", types={"last_time_ns": "ns"}),
                    ["said exactly, by a longer way: the time of a pod's newest sample is the greatest of the times seen at each second of",
                     "the ten minutes (an instant looks back five), kept where it is inside the ten minutes; `unless` then leaves out",
                     "the pods with a sample in the ten minutes after."],
                    f"({by} (max_over_time(timestamp({x})[10m:1s])) > {at - 600})\n"
                    f"unless on (k8s_pod_uid) last_over_time({x}[10m] @ {at + 600})")

    def m16(self, K):
        p = K["p"]
        x = sel("messaging_client_consumed_messages", **self.where(p["cluster"], p["worker_namespace"], p["worker"]))
        by = "sum by (messaging_destination_name)"
        return text(dict(self.windows(K["six"], K["at"], 3600), keys={"messaging_destination_name": "destination"}, window=dict(column="hour_start", seconds=3600),
                         types={"messages": "int", "points": "int"}),
                    ["said exactly but at the range's two ends: Mimir holds a delta point as the number it was sent",
                     "(-distributor.otel-native-delta-ingestion, experimental)."] + self.ENDS,
                    f"{col(f'{by} (sum_over_time({x}[1h]))', 'messages')}\nor {col(f'{by} (count_over_time({x}[1h]))', 'points')}")

    def m17(self, K):
        p = K["p"]
        a = f"last_over_time({sel('k8s_deployment_pod_available', **self.where(p['cluster']))}[1m])"
        d = f"last_over_time({sel('k8s_deployment_pod_desired', **self.where(p['cluster']))}[1m])"
        on = "on (k8s_deployment_uid, k8s_namespace_name, k8s_deployment_name)"
        return text(dict(api="query", time=K["at"], keys={"k8s_deployment_uid": "uid", "k8s_namespace_name": "namespace", "k8s_deployment_name": "deployment"},
                         types={"desired": "int", "available": "int"}),
                    ["said exactly."],
                    f"{col(f'{d} > {on} {a}', 'desired')}\nor {col(f'{a} < {on} {d}', 'available')}")


def col_kind(expr, kind):
    return f'label_replace({expr}, "kind", "{kind}", "", "")'


def col_metric(expr, metric):
    return f'label_replace({expr}, "metric", "{metric}", "", "")'


def col_bucket(expr, number):
    return f'label_replace({expr}, "bucket", "{number}", "", "")'


def number(said, kind):
    x = float(said)
    if kind == "ns":
        return round(x * 1000) * 1_000_000
    if kind == "int" and x.is_integer():
        return int(x)
    return x


def rows_of(head, result):
    """Mimir's reply as the truth's rows: see the top of this file."""
    keys, types, window = head.get("keys", {}), head.get("types", {}), head.get("window")
    rows = {}
    for series in result:
        labels = series["metric"]
        column = labels.get("v") or head["value"]
        named = [(out, number(labels[label], types[out]) if out in types else labels[label]) for label, out in keys.items() if label in labels]
        for t, said in ([series["value"]] if "value" in series else series.get("values", [])):
            at = [(window["column"], round(float(t) + MS) - window["seconds"])] if window else []
            row = rows.setdefault(tuple(v for _, v in at + named), dict(at + named))
            row[column] = number(said, types[column])
    return list(rows.values())


class AskMimir:
    """Mimir's Prometheus query API. Its results cache is off, as it is unless a cache is configured."""
    engine = "mimir"

    def __init__(self, url):
        self.url = url.rstrip("/")
        self.asked = None

    def ask(self, sql, deadline, sample):
        first, _, rest = sql.partition("\n")
        self.asked = head = json.loads(first[3:])
        if "cannot" in head:
            return 0, json.dumps({"kind": "cannot_be_said", "why": head["cannot"]}).encode(), 0.0
        promql = "\n".join(line for line in rest.split("\n") if not line.startswith("#"))
        form = dict(query=promql, **({"time": head["time"]} if head["api"] == "query" else {k: head[k] for k in ("start", "end", "step")}))
        req = urllib.request.Request(f"{self.url}/prometheus/api/v1/{head['api']}", data=urllib.parse.urlencode(form).encode(), method="POST")
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=deadline) as r:
                status, body = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, body = e.code, e.read()
        except Exception as e:  # Mimir went away, or never answered
            status, body = 0, repr(e).encode()
        return status, body, (time.perf_counter() - started) * 1000

    def answer(self, body):
        said = json.loads(body)
        rows = rows_of(self.asked, said["data"]["result"])
        notes = {k: said[k][:3] for k in ("warnings", "infos") if said.get(k)}
        return rows, False, len(rows), notes

    def after(self, sample):
        """Nothing: Mimir's API says nothing of what a request read."""

    def account(self, block):
        """Nothing, as above."""

    def is_ready(self):
        return urllib.request.urlopen(self.url + "/ready", timeout=5).status == 200
