#!/usr/bin/env python3
"""gen.py: the hard metrics corpus, the data points of a made-up Kubernetes fleet.

    gen.py plan     --preset P                      what the fleet holds and about how many points it makes
    gen.py generate --preset P --out DIR [--workers N] [--first I --stop J]
    gen.py finish   --preset P --out DIR            checks every shard's receipt and writes manifest.json
    gen.py payload  --preset P --out DIR --file F   the shards' requests in one file, in the order they are sent
    gen.py verify   --preset P --out DIR --shard I  decodes a shard's requests with the official protobuf
                                                    classes and compares them with its Parquet rows

Every shard is two files of the same points. requests-NNNNN.otlp holds OTLP
ExportMetricsServiceRequest bodies in the order they are sent: a 16-byte header
(`SIGLAKE2`, a byte 2 for zstd, seven zero bytes), then for each request three
little-endian u32 (compressed length, data points, uncompressed length) and the
zstd-compressed protobuf. points-NNNNN.parquet holds a row a data point.

Nothing here is measured from a real fleet. README.md says what is modelled on
what. The same preset gives the same bytes on every run and on every machine
with the pinned libraries (see README.md): every number is made by the five
operations IEEE 754 defines to the last bit, and no library's sine, logarithm,
exponential, power or random distribution is called.
"""
from __future__ import annotations

import argparse
import bisect
import datetime
import hashlib
import json
import math
import os
import struct
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import zstandard

VERSION = "hard-metrics-v1"
SEED = 20261101
SPAN_START = int(datetime.datetime(2026, 11, 1, tzinfo=datetime.timezone.utc).timestamp())
DAY = 86400.0
TWO_PI = 6.283185307179586
LN2 = 0.6931471805599453
NODE_I = 30          # seconds between scrapes by a node's agent and by a cluster's agent
SDK_I = 60           # seconds between exports by an application's SDK
LOOKBACK = 3600      # no request is sent later than this after its points' time
OUTAGES = ((2.0, 60.0, 600.0), (0.5, 1500.0, 3000.0))   # a day, and from how many to how many seconds: short ones and long ones
LONGEST = 3000.0     # the longest a collector is cut off, when one outage runs into the next
RETRIED = 0.01       # the share of requests sent again after a failure, 5 to 90 seconds on
WARM = 2 * 86400     # the fleet's life is laid out from this long before the span begins
PAD = 64             # the most buckets an exponential histogram's profile holds
C = 3
# fleet: how many times the base fleet; days: the span; window: seconds of arrival a shard holds
PRESETS = {
    "smoke": dict(fleet=0.1, days=1 / 24, window=900),
    "sample": dict(fleet=1.0, days=0.375, window=1800),
    "1b": dict(fleet=0.71, days=7.0, window=1800),
    "10b": dict(fleet=3.4, days=14.0, window=300),
}

CLUSTERS = ["prod-usw2", "prod-use1", "prod-euw1"]
REGIONS = ["us-west-2", "us-east-1", "eu-west-1"]
PREFIX = ("checkout cart catalog search payments orders inventory shipping billing identity profile recs pricing "
          "ledger notify media reviews fraud ingest reports geo promo session support feed ads audit export sync "
          "wallet returns loyalty tax quotes offers").split()
SVC = "api web svc gateway bff edge".split()
WRK = "worker consumer indexer scheduler mailer etl".split()
MIDW = "core internal public batch canary v2".split()
NS = ("shop pay search growth core data ml ops infra identity media support risk mobile partner finance logistics "
      "content platform edge labs billing trust search2").split() + ["observability", "kube-system"]
NOUNS = ("orders items users carts products payments invoices sessions tokens reviews shipments offers quotes "
         "accounts events files reports alerts").split()
VERBS = "search cancel refund confirm export validate".split()
EVENTS = "created updated deleted paid shipped failed requested".split()
EXT = "db-primary.internal cache.internal auth.internal queue.internal objects.internal ledger-db.internal".split()
JOBS = "cleanup report backup reindex rollup sync".split()
CNAMES = ["app", "istio-proxy", "log-agent", "job", "otel-agent", "kube-proxy"]
METHODS = ["GET", "POST", "PUT", "DELETE"]
MODES = ["user", "system", "idle", "iowait"]
MODE_RATE = [0.30, 0.08, 0.60, 0.02]
DEVICES = ["nvme0n1", "nvme1n1"]
DIRS = ["receive", "transmit", "read", "write"]
WKINDS = ["deployment", "deployment", "cronjob", "daemonset"]
BOUNDS = [0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 7.5, 10]
MIDS = np.array([0.003, 0.0075, 0.0175, 0.0375, 0.0625, 0.0875, 0.175, 0.375, 0.625, 0.875, 1.75, 3.75, 6.25, 8.75, 15.0])
LANGS = [("java", "io.opentelemetry.java-http-server", "2.21.0", "1.55.0"),
         ("go", "go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp", "0.63.0", "1.38.0"),
         ("nodejs", "@opentelemetry/instrumentation-http", "0.205.0", "2.1.0")]
# name, kind, unit, description, value (d double, i whole number, h histogram, e exponential histogram),
# aggregation temporality (0 none, 1 delta, 2 cumulative), monotonic
METRICS = [
    ("k8s.node.cpu.usage", "gauge", "{cpu}", "The CPU a node uses.", "d", 0, False),
    ("k8s.node.memory.working_set", "sum", "By", "The working set memory of a node.", "i", 2, False),
    ("k8s.node.filesystem.usage", "sum", "By", "The filesystem space a node uses.", "i", 2, False),
    ("k8s.node.network.io", "sum", "By", "The bytes a node's network has carried.", "i", 2, True),
    ("k8s.node.uptime", "gauge", "s", "How long a node has been up.", "d", 0, False),
    ("system.cpu.time", "sum", "s", "Seconds each logical CPU has spent in each mode.", "d", 2, True),
    ("system.disk.io", "sum", "By", "The bytes a disk has read and written.", "i", 2, True),
    ("k8s.pod.cpu.usage", "gauge", "{cpu}", "The CPU a pod uses.", "d", 0, False),
    ("k8s.pod.cpu.time", "sum", "s", "The CPU time a pod has used.", "d", 2, True),
    ("k8s.pod.memory.working_set", "sum", "By", "The working set memory of a pod.", "i", 2, False),
    ("k8s.pod.network.io", "sum", "By", "The bytes a pod's network has carried.", "i", 2, True),
    ("container.cpu.time", "sum", "s", "The CPU time a container has used.", "d", 2, True),
    ("container.memory.working_set", "sum", "By", "The working set memory of a container.", "i", 2, False),
    ("k8s.deployment.pod.desired", "sum", "{pod}", "The pods a deployment wants.", "i", 2, False),
    ("k8s.deployment.pod.available", "sum", "{pod}", "The pods of a deployment that are available.", "i", 2, False),
    ("k8s.container.restart.count", "sum", "{restart}", "How many times a container has restarted.", "i", 2, False),
    ("http.server.request.duration", "histogram", "s", "Duration of HTTP server requests.", "h", 2, False),
    ("http.server.active_requests", "sum", "{request}", "Number of active HTTP server requests.", "i", 2, False),
    ("http.client.request.duration", "exponential_histogram", "s", "Duration of HTTP client requests.", "e", 2, False),
    ("messaging.client.consumed.messages", "sum", "{message}", "Number of messages that were delivered to the application.", "i", 1, True),
]
MX = {m[0]: i for i, m in enumerate(METRICS)}
np.seterr(over="ignore")


# ---------------------------------------------------------------- protobuf, by hand

def vint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def zz32(n):
    return ((n << 1) ^ (n >> 31)) & 0xFFFFFFFF


def ld(tag, payload):
    return bytes((tag,)) + vint(len(payload)) + payload


def kv_s(k, v):
    return ld(0x0A, k.encode()) + ld(0x12, ld(0x0A, v.encode()))


def kv_i(k, v):
    return ld(0x0A, k.encode()) + ld(0x12, b"\x18" + vint(v))


def kv_a(k, values):
    return ld(0x0A, k.encode()) + ld(0x12, ld(0x2A, b"".join(ld(0x0A, ld(0x0A, v.encode())) for v in values)))


def attrs(tag, kvs):
    return b"".join(ld(tag, kv) for kv in kvs)


def resource(kvs):
    return ld(0x0A, attrs(0x0A, kvs))


def scope_hdr(name, version):
    return ld(0x0A, ld(0x0A, name.encode()) + ld(0x12, version.encode()))


def psize(parts):
    return sum(len(p) if isinstance(p, bytes) else 8 * (p[1] if isinstance(p, tuple) else 1) for p in parts)


def npoint(kvs, kind):
    """One NumberDataPoint as an entry of data_points: its start, its time and its value are slots."""
    a = attrs(0x3A, kvs)
    return [b"\x0a" + vint(len(a) + 27) + a + b"\x11", "<u8", b"\x19", "<u8",
            b"\x21" if kind == "d" else b"\x31", "<f8" if kind == "d" else "<i8"]


def mhead(name):
    n, _, unit, desc = METRICS[MX[name]][:4]
    return ld(0x0A, n.encode()) + ld(0x12, desc.encode()) + ld(0x1A, unit.encode())


MTAG = {"gauge": 0x2A, "sum": 0x3A, "histogram": 0x4A, "exponential_histogram": 0x52}


def mtail(name):
    _, kind, _, _, _, temp, mono = METRICS[MX[name]]
    return b"" if kind == "gauge" else b"\x10" + vint(temp) + (b"\x18\x01" if mono else b"")


def metric(name, points):
    """A Metric of a fixed shape, as an entry of ScopeMetrics.metrics."""
    pts = [x for p in points for x in p]
    head, tail = mhead(name), mtail(name)
    dlen = psize(pts) + len(tail)
    mlen = len(head) + 1 + len(vint(dlen)) + dlen
    return [b"\x12" + vint(mlen) + head + bytes((MTAG[METRICS[MX[name]][1]],)) + vint(dlen)] + pts + [tail]


def metric_var(name, data):
    """A Metric whose points were put together one at a time."""
    tail = mtail(name)
    m = mhead(name) + bytes((MTAG[METRICS[MX[name]][1]],)) + vint(len(data) + len(tail)) + data + tail
    return b"\x12" + vint(len(m)) + m


def scope_entry(hdr, metrics):
    body = [hdr] + [x for m in metrics for x in m]
    return [b"\x12" + vint(psize(body))] + body


class Layout:
    """Rows of one fixed shape: bytes that never change, with slots of eight bytes between them."""

    def __init__(self, parts):
        merged = []
        for p in parts:
            if isinstance(p, bytes) and merged and isinstance(merged[-1], bytes):
                merged[-1] += p
            else:
                merged.append(p)
        fields, self.statics, self.slots = [], [], []
        for i, p in enumerate(merged):
            if isinstance(p, bytes):
                if p:
                    fields.append((f"s{i}", "u1", (len(p),)))
                    self.statics.append((f"s{i}", np.frombuffer(p, np.uint8)))
            elif isinstance(p, tuple):
                fields.append((f"v{i}", p[0], (p[1],)))
                self.slots.append(f"v{i}")
            else:
                fields.append((f"v{i}", p))
                self.slots.append(f"v{i}")
        self.dtype = np.dtype(fields)
        self.size = self.dtype.itemsize

    def rows(self, n, values):
        a = np.zeros(n, self.dtype)
        for name, s in self.statics:
            a[name] = s
        assert len(values) == len(self.slots), (len(values), len(self.slots))
        for name, v in zip(self.slots, values):
            a[name] = v
        return a.tobytes()


def NET(d):
    return [kv_s("network.interface.name", "eth0"), kv_s("network.io.direction", d)]


CONTRIB = "github.com/open-telemetry/opentelemetry-collector-contrib/receiver/"
KUBELET = scope_hdr(CONTRIB + "kubeletstatsreceiver", "0.141.0")
HOSTM = scope_hdr(CONTRIB + "hostmetricsreceiver", "0.141.0")
CLUSTERR = scope_hdr(CONTRIB + "k8sclusterreceiver", "0.141.0")
SDK_SCOPE = [scope_hdr(l[1], l[2]) for l in LANGS]
L_NODE = Layout(scope_entry(KUBELET, [
    metric("k8s.node.cpu.usage", [npoint([], "d")]),
    metric("k8s.node.memory.working_set", [npoint([], "i")]),
    metric("k8s.node.filesystem.usage", [npoint([], "i")]),
    metric("k8s.node.network.io", [npoint(NET("receive"), "i"), npoint(NET("transmit"), "i")]),
    metric("k8s.node.uptime", [npoint([], "d")])]))
L_HOST = {nc: Layout(scope_entry(HOSTM, [
    metric("system.cpu.time", [npoint([kv_s("cpu.mode", m), kv_i("cpu.logical_number", l)], "d")
                               for l in range(nc) for m in MODES]),
    metric("system.disk.io", [npoint([kv_s("system.device.name", dv), kv_s("disk.io.direction", dr)], "i")
                              for dv in DEVICES for dr in ("read", "write")])])) for nc in (8, 16)}
L_POD = Layout(scope_entry(KUBELET, [
    metric("k8s.pod.cpu.usage", [npoint([], "d")]),
    metric("k8s.pod.cpu.time", [npoint([], "d")]),
    metric("k8s.pod.memory.working_set", [npoint([], "i")]),
    metric("k8s.pod.network.io", [npoint(NET("receive"), "i"), npoint(NET("transmit"), "i")])]))
L_CONT = Layout(scope_entry(KUBELET, [
    metric("container.cpu.time", [npoint([kv_s("cpu.mode", "user")], "d"), npoint([kv_s("cpu.mode", "system")], "d")]),
    metric("container.memory.working_set", [npoint([], "i")])]))
L_DEP = Layout(scope_entry(CLUSTERR, [
    metric("k8s.deployment.pod.desired", [npoint([], "i")]),
    metric("k8s.deployment.pod.available", [npoint([], "i")])]))
L_RST = Layout(scope_entry(CLUSTERR, [metric("k8s.container.restart.count", [npoint([], "i")])]))
L_ACT = Layout(metric("http.server.active_requests", [
    npoint([kv_s("http.request.method", "GET"), kv_s("url.scheme", "http")], "i"),
    npoint([kv_s("http.request.method", "POST"), kv_s("url.scheme", "http")], "i")]))
L_HIST = Layout([b"\x11", "<u8", b"\x19", "<u8", b"\x21", "<u8", b"\x29", "<f8", b"\x32\x78", ("<u8", 15),
                 b"\x3a\x70" + np.array(BOUNDS, "<f8").tobytes()])
L_NUMI = Layout([b"\x11", "<u8", b"\x19", "<u8", b"\x31", "<i8"])
HEADER = b"SIGLAKE2" + bytes((2,)) + bytes(7)


# ---------------------------------------------------------------- numbers that depend on nothing but their keys

def mix(x):
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return x ^ (x >> np.uint64(31))


def u01(salt, a, b=0):
    """A number in [0, 1) for each (a, b), the same wherever and whenever it is asked for."""
    a = np.asarray(a, np.int64).astype(np.uint64)
    b = np.asarray(b, np.int64).astype(np.uint64)
    x = mix(a * np.uint64(0x9E3779B97F4A7C15) + np.uint64(SEED * 1000 + salt)) ^ (b * np.uint64(0xC2B2AE3D27D4EB4F))
    return (mix(x) >> np.uint64(11)).astype(np.float64) * (1.0 / 9007199254740992.0)


def big_f(r, a, ph, t):
    """What a rate r(1 + a wave) has added up to at t: the phase is in turns of a day."""
    return r * (t - a * (DAY / TWO_PI) * wave(t / DAY + ph + 0.25))


def cum(r, a, ph, t, t0, jit, interval):
    """What a rate r(1 + a sin) has added up to from t0 to t, never less than a tick before."""
    return big_f(r, a, ph, t) - big_f(r, a, ph, t0) + 0.5 * r * (1 - a) * interval * jit


def ns_of(ms):
    return ((SPAN_START * 1000 + np.asarray(ms, np.int64)) * 1_000_000).astype(np.uint64)


# ---------------------------------------------------------------- arithmetic that is the same on every machine
# IEEE 754 says what +, -, *, / and sqrt give to the last bit. It does not say so of sin, exp, log or pow, and a
# library's may differ from one processor to the next. So what is needed of them is worked out here from the
# first four, in one fixed order, one operation at a time.

SIN_C = [1.0]
for _k in range(1, 12):
    SIN_C.append(-SIN_C[-1] / ((2 * _k) * (2 * _k + 1)))


def wave(turns):
    """The sine of a number of turns, of an array or of one number."""
    h = turns - np.floor(turns + 0.5)
    h = np.where(h > 0.25, 0.5 - h, np.where(h < -0.25, -0.5 - h, h))
    y = TWO_PI * h
    y2 = y * y
    s = SIN_C[-1]
    for c in SIN_C[-2::-1]:
        s = s * y2
        s = s + c
    return s * y


def xln(x):
    """The natural logarithm of a positive number."""
    m, e = math.frexp(x)
    if m < 0.7071067811865476:
        m, e = m * 2.0, e - 1
    z = (m - 1.0) / (m + 1.0)
    z2 = z * z
    s = 0.0
    for k in range(17, -1, -1):
        s = s * z2
        s = s + 1.0 / (2 * k + 1)
    return e * LN2 + 2.0 * (z * s)


def xexp(x):
    """e to the x."""
    k = math.floor(x / LN2 + 0.5)
    r = x - k * LN2
    s = 1.0
    for n in range(20, 0, -1):
        s = s * r
        s = 1.0 + s / n
    return math.ldexp(s, k)


def ncdf(x):
    """The share of a normal distribution below x, to about 1e-7 (Abramowitz and Stegun 7.1.26)."""
    z = abs(x) / 1.4142135623730951
    t = 1.0 / (1.0 + 0.3275911 * z)
    poly = 1.061405429
    for c in (-1.453152027, 1.421413741, -0.284496736, 0.254829592):
        poly = poly * t
        poly = poly + c
    tail = 0.5 * ((poly * t) * xexp(-(z * z)))
    return 1.0 - tail if x >= 0 else tail


class Draws:
    """Random numbers from whole-number arithmetic (splitmix64), and the distributions built on them by hand."""

    def __init__(self, seed):
        self.s = seed & 0xFFFFFFFFFFFFFFFF

    def raw(self):
        self.s = (self.s + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
        z = self.s
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
        return z ^ (z >> 31)

    def random(self):
        return (self.raw() >> 11) * (1.0 / 9007199254740992.0)

    def integers(self, low, high=None):
        if high is None:
            low, high = 0, low
        return low + self.raw() % (high - low)

    def uniform(self, a, b):
        return a + (b - a) * self.random()

    def exponential(self, mean):
        return -mean * xln(1.0 - self.random())

    def normal(self):
        """Twelve uniform numbers added up, less six: near enough to normal, and never past six either way."""
        s = 0.0
        for _ in range(12):
            s = s + self.random()
        return s - 6.0

    def lognormal(self, median, sigma):
        return median * xexp(sigma * self.normal())

    def poisson(self, mean):
        n, s = 0, self.exponential(1.0)
        while s < mean:
            n, s = n + 1, s + self.exponential(1.0)
        return n

    def choice(self, values, p=None):
        values = list(range(values)) if isinstance(values, int) else list(values)
        if p is None:
            return values[self.integers(len(values))]
        u, upto = self.random(), 0.0
        for v, w in zip(values, p):
            upto = upto + w
            if u < upto:
                return v
        return values[-1]


def sfx(tag, i, n):
    h = hashlib.blake2b(f"{SEED}/{tag}/{i}".encode(), digest_size=8).digest()
    v = int.from_bytes(h, "big")
    out = []
    for _ in range(n):
        out.append("bcdfghjklmnpqrstvwxz2456789"[v % 27])
        v //= 27
    return "".join(out)


def uid(tag, i):
    h = hashlib.blake2b(f"{SEED}/uid/{tag}/{i}".encode(), digest_size=16).hexdigest()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


# ---------------------------------------------------------------- the fleet's whole life, laid out once

def build_plan(preset):
    cfg = PRESETS[preset]
    fleet, span = cfg["fleet"], int(round(cfg["days"] * 86400))
    rng = Draws(SEED)
    n_nodes = max(4, round(50 * fleet))
    n_dep = max(6, round(130 * fleet))
    n_cj = max(2, round(12 * fleet))
    gws = max(2, round(3 * fleet))
    parts = max(1, round(2 * fleet))
    P = SimpleNamespace(preset=preset, span=span, window=cfg["window"], gws=gws, parts=parts, n_dep_c=n_dep)

    # nodes: a slot is a place in a cluster's node group, filled by one node after another
    nd = dict(cluster=[], start=[], end=[], ncpu=[], name=[], uid=[], phase=[])
    slot_starts = [[[] for _ in range(n_nodes)] for _ in range(C)]
    slot_idx = [[[] for _ in range(n_nodes)] for _ in range(C)]
    node_names = set()
    for c in range(C):
        for s in range(n_nodes):
            ncpu = 8 if rng.random() < 0.5 else 16
            t = -rng.uniform(0, 5 * DAY)
            while t < span:
                life = max(7200.0, rng.exponential(5 * DAY))
                if t + life > 0:
                    i = len(nd["start"])
                    nd["cluster"].append(c)
                    nd["start"].append(int(t))
                    nd["end"].append(int(t + life))
                    nd["ncpu"].append(ncpu)
                    while True:
                        name = f"ip-10-{20 + c}-{int(rng.integers(0, 256))}-{int(rng.integers(1, 255))}.{REGIONS[c]}.compute.internal"
                        if name not in node_names:
                            node_names.add(name)
                            break
                    nd["name"].append(name)
                    nd["uid"].append(uid("node", i))
                    nd["phase"].append(int(rng.integers(0, NODE_I * 1000)))
                    slot_starts[c][s].append(int(t))
                    slot_idx[c][s].append(i)
                t = t + life + rng.uniform(120, 300)
    n_end = nd["end"]

    def node_at(c, t, h):
        for j in range(n_nodes):
            s = (h + j) % n_nodes
            i = bisect.bisect_right(slot_starts[c][s], t) - 1
            if i >= 0 and n_end[slot_idx[c][s][i]] > t + 30:
                return slot_idx[c][s][i]
        return -1

    pd = dict(cluster=[], ns=[], wl=[], wkind=[], dep=[], slot=[], gen=[], node=[], start=[], end=[], job=[],
              cpu=[], mem=[], net=[], rps=[], a=[], ph=[], phase=[])
    cd = dict(pod=[], cslot=[], cname=[], kind=[], start=[], end=[], restarts=[])

    def add_pod(c, ns, wl, wkind, dep, slot, gen, s, e, job, cpu, mem, net, rps, a, ph, conts, crash=None):
        """Lays a pod over as many nodes as it takes: a node that ends takes its pods with it."""
        t = s
        while t < e and t < span:
            ni = node_at(c, t, int(rng.integers(0, 1 << 30)))
            if ni < 0:
                t += 60
                continue
            pe = min(e, n_end[ni])
            if pe > 0 and pe - t >= 5:
                p = len(pd["start"])
                for k, v in (("cluster", c), ("ns", ns), ("wl", wl), ("wkind", wkind), ("dep", dep), ("slot", slot), ("gen", gen),
                             ("node", ni), ("start", int(t)), ("end", int(pe)), ("job", job),
                             ("cpu", cpu * rng.uniform(0.8, 1.2)), ("mem", mem * rng.uniform(0.8, 1.2)),
                             ("net", net * rng.uniform(0.7, 1.3)), ("rps", rps * rng.uniform(0.8, 1.2)), ("a", a), ("ph", ph),
                             ("phase", int(rng.integers(0, SDK_I * 1000)))):
                    pd[k].append(v)
                for cslot, (cname, kind) in enumerate(conts):
                    times = set()
                    life = min(pe, span) - max(t, 0)
                    for _ in range(int(rng.poisson(max(0.0, life) / (4 * DAY)))):
                        times.add(int(rng.uniform(max(t, 0) + 1, min(pe, span))))
                    if crash and slot == 0 and kind == 0:
                        x, k = max(t, crash[0]) + rng.uniform(8, 40), 0
                        while x < min(pe, crash[1]):
                            times.add(int(x))
                            x += min(300, 10 * 2 ** k) + rng.uniform(8, 40)
                            k += 1
                    bounds = [int(t)] + sorted(x for x in times if t < x < pe) + [int(pe)]
                    for i in range(len(bounds) - 1):
                        for kk, v in (("pod", p), ("cslot", cslot), ("cname", cname), ("kind", kind), ("start", bounds[i]),
                                      ("end", bounds[i + 1]), ("restarts", i)):
                            cd[kk].append(v)
            if pe >= e:
                break
            t = pe + int(rng.uniform(30, 90))

    # deployments, with what their applications' SDKs send
    dep = dict(cluster=[], ns=[], name=[], uid=[], kind=[], lang=[])
    grid = np.arange(-WARM, span + 300, 300)
    targets = []
    routes, route_id, addrs, addr_id, dests, dest_id = [], {}, [], {}, [], {}
    K, K_off, combo = [], [], dict(w=[], q=[], hdr=[], method=[], route=[], status=[])
    D, D_off, dst = [], [], dict(w=[], p=[], mid=[], i0=[], scale=[], attr=[], addr=[], method=[])
    Q, Q_off, que = [], [], dict(w=[], hdr=[], dest=[])
    wl_name, wl_kind = [], []
    for c in range(C):
        used = set()
        for d in range(n_dep):
            kind = 0 if rng.random() < 0.7 else 1
            tries = 0
            while True:
                name = f"{PREFIX[int(rng.integers(len(PREFIX)))]}-" + (f"{MIDW[int(rng.integers(len(MIDW)))]}-" if tries >= 5 else "") + \
                       (SVC if kind == 0 else WRK)[int(rng.integers(6))]
                tries += 1
                if name not in used:
                    used.add(name)
                    break
            di = len(dep["name"])
            u = rng.random()
            ns = int(24 * (u * u))
            base = min(120, max(2, round(rng.lognormal(4.0, 0.9))))
            amp = rng.uniform(0.2, 0.5) if rng.random() < 0.6 else 0.0
            ph = (c / 3 + rng.uniform(-0.08, 0.08)) % 1.0
            mean_roll = float(rng.choice([6 * 3600, 12 * 3600, DAY, 2 * DAY, 5 * DAY], p=[0.15, 0.2, 0.3, 0.2, 0.15]))
            rollouts, t = [], -float(WARM)
            while True:
                t += rng.exponential(mean_roll)
                if t >= span:
                    break
                rollouts.append(int(t))
            crash = None
            if rng.random() < 0.03 or (d == 1 and c == 0):
                w0 = rng.uniform(0, span * 0.8)
                crash = (int(w0), int(w0 + rng.uniform(3600, 6 * 3600)))
            conts = [(0, 0)] + ([(1, 1)] if rng.random() < 0.6 else []) + ([(2, 2)] if rng.random() < 0.1 else [])
            cpu, mem = rng.lognormal(0.15, 0.8), rng.lognormal(300e6, 0.7)
            net, rps = rng.lognormal(4e4, 1.0), rng.lognormal(20 if kind == 0 else 30, 1.0)
            lang = int(rng.integers(0, 3))
            for k, v in (("cluster", c), ("ns", ns), ("name", name), ("uid", uid("dep", di)), ("kind", kind), ("lang", lang)):
                dep[k].append(v)
            wl_name.append(name)
            wl_kind.append(kind)
            target = np.clip(np.rint(base * (1 + amp * wave(grid / DAY + ph))), 1, None).astype(np.int16)
            targets.append(target)
            for j in range(int(target.max())):
                on = (target > j).astype(np.int8)
                edges = np.flatnonzero(np.diff(np.concatenate(([0], on, [0]))))
                for ia, ib in zip(edges[0::2], edges[1::2]):
                    ra = int(grid[ia]) + (int(rng.integers(0, 60)) if ia else 0)
                    rb = int(grid[ib]) if ib < len(grid) else span + 600
                    cuts = [r + 20 * j for r in rollouts if ra < r + 20 * j < rb]
                    for s, e in zip([ra] + cuts, cuts + [rb]):
                        if e <= 0:
                            continue
                        add_pod(c, ns, di, kind, di, j, bisect.bisect_right(rollouts, s - 20 * j), s, e, "", cpu, mem, net, rps,
                                amp, ph, conts, crash)
            # what the SDK of each of its pods sends
            K_off.append(len(combo["w"]))
            D_off.append(len(dst["w"]))
            Q_off.append(len(que["w"]))
            if kind == 0:
                u = rng.random()
                n_r, seen, ws = int(4 + 36 * (u * u)), set(), []
                for r in range(n_r):
                    while True:
                        path = f"/api/v{int(rng.integers(1, 3))}/{NOUNS[int(rng.integers(len(NOUNS)))]}" + \
                               ("/{id}" if rng.random() < 0.5 else "") + (f"/{VERBS[int(rng.integers(len(VERBS)))]}" if rng.random() < 0.2 else "")
                        if path not in seen:
                            seen.add(path)
                            break
                    rid = route_id.setdefault(path, len(routes))
                    if rid == len(routes):
                        routes.append(path)
                    method = int(rng.choice(4, p=[0.7, 0.2, 0.06, 0.04]))
                    med, sig, pop = min(2.0, max(0.002, rng.lognormal(0.04, 1.0))), rng.uniform(0.5, 1.1), xexp(-1.1 * xln(r + 1.0))
                    statuses = [(201 if method == 1 and rng.random() < 0.5 else 200, 1.0)]
                    for code, p_has, w in ((400, 0.4, 0.012), (404, 0.3, 0.008), (500, 0.5, 0.004), (503, 0.2, 0.002)):
                        if rng.random() < p_has:
                            statuses.append((code, w))
                    for code, w in statuses:
                        mu = xln(med * (3 if code >= 500 else 1))
                        cdf = [0.0]
                        for b in BOUNDS:
                            cdf.append(min(1.0, max(cdf[-1], ncdf((xln(b) - mu) / sig))))
                        cdf = cdf[1:] + [1.0]
                        q = np.diff(np.array([0.0] + cdf))
                        a_ = attrs(0x4A, [kv_s("http.request.method", METHODS[method]), kv_s("http.route", path),
                                          kv_i("http.response.status_code", code), kv_s("url.scheme", "http"),
                                          kv_s("network.protocol.version", "1.1")])
                        combo["q"].append(q)
                        combo["hdr"].append(b"\x0a" + vint(len(a_) + L_HIST.size) + a_)
                        combo["method"].append(method)
                        combo["route"].append(rid)
                        combo["status"].append(code)
                        ws.append(pop * w)
                tot = sum(ws)
                combo["w"].extend(w / tot for w in ws)
                n_d, ws, seen = int(rng.integers(1, 5)), [], set()
                for _ in range(n_d):
                    while True:
                        addr = EXT[int(rng.integers(len(EXT)))] if rng.random() < 0.3 else \
                            f"{PREFIX[int(rng.integers(len(PREFIX)))]}-{SVC[int(rng.integers(6))]}.{NS[int(rng.integers(24))]}.svc.cluster.local"
                        if addr not in seen:
                            seen.add(addr)
                            break
                    aid = addr_id.setdefault(addr, len(addrs))
                    if aid == len(addrs):
                        addrs.append(addr)
                    method = 0 if rng.random() < 0.8 else 1
                    scale = int(rng.integers(2, 6))
                    mu, sig = xln(0.02) + 0.8 * rng.normal(), rng.uniform(0.4, 0.9)
                    lb = LN2 / (1 << scale)
                    i_lo, i_hi = math.floor((mu - 3 * sig) / lb), math.floor((mu + 3 * sig) / lb)
                    if i_hi - i_lo + 1 > PAD:
                        i_lo = math.floor(mu / lb) - PAD // 2
                        i_hi = i_lo + PAD - 1
                    p = np.zeros(PAD)
                    mid = np.zeros(PAD)
                    for i in range(i_lo, i_hi + 1):
                        p[i - i_lo] = max(0.0, ncdf((lb * (i + 1) - mu) / sig) - ncdf((lb * i - mu) / sig))
                        mid[i - i_lo] = xexp(lb * (i + 0.5))
                    total = 0.0
                    for x in p.tolist():
                        total = total + x
                    dst["p"].append(p / total)
                    dst["mid"].append(mid)
                    dst["i0"].append(i_lo)
                    dst["scale"].append(scale)
                    dst["attr"].append(attrs(0x0A, [kv_s("http.request.method", METHODS[method]), kv_s("server.address", addr),
                                                    kv_i("server.port", 8080), kv_i("http.response.status_code", 200)]))
                    dst["addr"].append(aid)
                    dst["method"].append(method)
                    ws.append(rng.random() + 0.2)
                tot = sum(ws)
                dst["w"].extend(w / tot for w in ws)
            else:
                n_q, ws, seen = int(rng.integers(1, 4)), [], set()
                for _ in range(n_q):
                    while True:
                        name_q = f"{PREFIX[int(rng.integers(len(PREFIX)))]}.{EVENTS[int(rng.integers(len(EVENTS)))]}"
                        if name_q not in seen:
                            seen.add(name_q)
                            break
                    qid = dest_id.setdefault(name_q, len(dests))
                    if qid == len(dests):
                        dests.append(name_q)
                    a_ = attrs(0x3A, [kv_s("messaging.system", "kafka"), kv_s("messaging.destination.name", name_q),
                                      kv_s("messaging.operation.name", "poll")])
                    que["hdr"].append(b"\x0a" + vint(len(a_) + L_NUMI.size) + a_)
                    que["dest"].append(qid)
                    ws.append(rng.random() + 0.2)
                tot = sum(ws)
                que["w"].extend(w / tot for w in ws)
            K.append(len(combo["w"]) - K_off[-1])
            D.append(len(dst["w"]) - D_off[-1])
            Q.append(len(que["w"]) - Q_off[-1])
    n_dep_total = len(dep["name"])

    # cronjobs: pods that live for minutes
    for c in range(C):
        for j in range(n_cj):
            wl = len(wl_name)
            wl_name.append(f"{PREFIX[int(rng.integers(len(PREFIX)))]}-{JOBS[int(rng.integers(len(JOBS)))]}-{j}")
            wl_kind.append(2)
            ns, period = int(rng.integers(0, 24)), int(rng.choice([300, 600, 900, 3600]))
            cpu, mem, net = rng.lognormal(0.3, 0.6), rng.lognormal(200e6, 0.6), rng.lognormal(2e4, 0.8)
            t = float(rng.integers(0, period)) - period
            while t < span:
                dur = rng.uniform(45, 360)
                job = f"{wl_name[wl]}-{(SPAN_START + int(t)) // 60}"
                for _ in range(int(rng.integers(1, 4))):
                    s = int(t + rng.uniform(0, 5))
                    add_pod(c, ns, wl, 2, -1, 0, 0, s, int(s + dur), job, cpu, mem, net, 0.0, 0.0, 0.0, [(3, 0)])
                t += period
    # a daemonset's pods live as long as their node
    ds = []
    for name, ns, cname in (("otel-agent", 24, 4), ("kube-proxy", 25, 5)):
        ds.append((len(wl_name), ns, cname))
        wl_name.append(name)
        wl_kind.append(3)
    for ni in range(len(nd["start"])):
        for wl, ns, cname in ds:
            p = len(pd["start"])
            s, e = nd["start"][ni] + 15, nd["end"][ni]
            for k, v in (("cluster", nd["cluster"][ni]), ("ns", ns), ("wl", wl), ("wkind", 3), ("dep", -1), ("slot", 0), ("gen", 0),
                         ("node", ni), ("start", s), ("end", e), ("job", ""), ("cpu", 0.05), ("mem", 120e6), ("net", 2e4), ("rps", 0.0),
                         ("a", 0.1), ("ph", 0.0), ("phase", 0)):
                pd[k].append(v)
            for kk, v in (("pod", p), ("cslot", 0), ("cname", cname), ("kind", 0), ("start", s), ("end", e), ("restarts", 0)):
                cd[kk].append(v)

    # when a collector cannot reach the store, it keeps what it has and sends it all when it can again
    def outages(s, e):
        found = []
        for a_day, shortest, longest in OUTAGES:
            for _ in range(int(rng.poisson(a_day * max(0, e - s) / DAY))):
                p0 = rng.uniform(s, e)
                found.append((p0, p0 + rng.uniform(shortest, longest)))
        merged = []
        for p0, p1 in sorted(found):
            if merged and p0 < merged[-1][1]:
                merged[-1] = (merged[-1][0], min(max(merged[-1][1], p1), merged[-1][0] + LONGEST))
            else:
                merged.append((p0, p1))
        return merged

    win_node, win_ca, win_gw = {}, {}, {}
    for ni in range(len(nd["start"])):
        win_node[ni] = outages(max(0, nd["start"][ni]), min(span, nd["end"][ni]))
    for table, n in ((win_ca, C * parts), (win_gw, C * gws)):
        for cid in range(n):
            table[cid] = outages(0, span)
    P.win_node, P.win_ca, P.win_gw = win_node, win_ca, win_gw
    P.ca_phase = [int(rng.integers(0, NODE_I * 1000)) for _ in range(C)]
    P.cl_phase = [c / 3 for c in range(C)]

    # names
    pod_name, pod_uid = [], []
    for p in range(len(pd["start"])):
        wk = pd["wkind"][p]
        if wk <= 1:
            pod_name.append(f"{wl_name[pd['wl'][p]]}-{sfx('rs', (pd['wl'][p], pd['gen'][p]), 9)}-{sfx('pod', p, 5)}")
        elif wk == 2:
            pod_name.append(f"{pd['job'][p]}-{sfx('pod', p, 5)}")
        else:
            pod_name.append(f"{wl_name[pd['wl'][p]]}-{sfx('pod', p, 5)}")
        pod_uid.append(uid("pod", p))
    P.n = {k: (v if k in ("name", "uid") else np.array(v, np.int64)) for k, v in nd.items()}
    P.p = {k: (v if k == "job" else np.array(v, np.float64 if k in ("cpu", "mem", "net", "rps", "a", "ph") else np.int64))
           for k, v in pd.items()}
    P.p["name"], P.p["uid"] = pod_name, pod_uid
    P.c = {k: np.array(v, np.int64) for k, v in cd.items()}
    P.dep = {k: (v if k in ("name", "uid") else np.array(v, np.int64)) for k, v in dep.items()}
    P.targets = np.stack(targets)
    P.wl_name, P.wl_kind = wl_name, np.array(wl_kind, np.int64)
    P.routes, P.addrs, P.dests = routes, addrs, dests
    P.K, P.K_off, P.D, P.D_off, P.Q, P.Q_off = (np.array(x, np.int64) for x in (K, K_off, D, D_off, Q, Q_off))
    P.combo_w, P.combo_q, P.combo_hdr = np.array(combo["w"]), np.array(combo["q"]).reshape(-1, 15), combo["hdr"]
    P.combo_method, P.combo_route, P.combo_status = (np.array(combo[k], np.int64) for k in ("method", "route", "status"))
    P.dst_w, P.dst_p, P.dst_mid = np.array(dst["w"]), np.array(dst["p"]).reshape(-1, PAD), np.array(dst["mid"]).reshape(-1, PAD)
    P.dst_i0, P.dst_scale, P.dst_addr, P.dst_method = (np.array(dst[k], np.int64) for k in ("i0", "scale", "addr", "method"))
    P.dst_attr = dst["attr"]
    P.que_w, P.que_hdr, P.que_dest = np.array(que["w"]), que["hdr"], np.array(que["dest"], np.int64)
    P.n_dep = n_dep_total
    P.shards = math.ceil((span + LOOKBACK) / P.window)
    return P


def estimate(P):
    """About how many points the plan makes, without making them."""
    span = P.span
    life = lambda s, e: np.clip(np.minimum(e, span) - np.maximum(s, 0), 0, None)
    nl = life(P.n["start"], P.n["end"])
    out = {"node": float((nl / NODE_I * (10 + 4 * P.n["ncpu"])).sum()),
           "pod": float((life(P.p["start"], P.p["end"]) / NODE_I * 5).sum()),
           "container": float((life(P.c["start"], P.c["end"]) / NODE_I * 4).sum()),
           "deployment": P.n_dep * span / NODE_I * 2.0}
    app = (P.c["kind"] == 0) & (P.p["wkind"][P.c["pod"]] <= 1)
    cl, d, rps = life(P.c["start"], P.c["end"])[app], P.p["dep"][P.c["pod"][app]], P.p["rps"][P.c["pod"][app]]
    sdk = 0.0
    qmax, pmax = P.combo_q.max(1) if len(P.combo_w) else np.zeros(0), P.dst_p.max(1) if len(P.dst_w) else np.zeros(0)
    for dd in np.unique(d):
        m = d == dd
        if P.K[dd]:
            w = P.combo_w[P.K_off[dd]:P.K_off[dd] + P.K[dd]] * qmax[P.K_off[dd]:P.K_off[dd] + P.K[dd]]
            sdk += float(np.clip(cl[m][:, None] - 1.0 / (rps[m][:, None] * w[None, :]), 0, None).sum() / SDK_I) + float(cl[m].sum() / SDK_I * 2)
            w = 1.5 * P.dst_w[P.D_off[dd]:P.D_off[dd] + P.D[dd]] * pmax[P.D_off[dd]:P.D_off[dd] + P.D[dd]]
            sdk += float(np.clip(cl[m][:, None] - 1.0 / (rps[m][:, None] * w[None, :]), 0, None).sum() / SDK_I)
        else:
            w = P.que_w[P.Q_off[dd]:P.Q_off[dd] + P.Q[dd]]
            sdk += float((cl[m][:, None] / SDK_I * np.minimum(1.0, SDK_I * rps[m][:, None] * w[None, :])).sum())
    out["sdk"] = sdk
    out["total"] = sum(out.values())
    return out


# ---------------------------------------------------------------- a shard: the requests sent in one window of time

class Cols:
    NAMES = dict(req="i4", time_ms="i8", start_ms="i8", metric="i2", cluster="i1", ns="i2", node="i4", pod="i4", cname="i1", wl="i4",
                 dir="i1", mode="i1", logical="i2", device="i1", method="i1", route="i4", status="i2", addr="i4", dest="i4",
                 vi="i8", vd="f8", hcount="i8", hsum="f8", hrow="i4", erow="i4", scale="i1", eoff="i4", series="i8")

    def __init__(self):
        self.c = {k: [] for k in self.NAMES}
        self.n = 0

    def emit(self, n, **kw):
        if n == 0:
            return
        for k, dt in self.NAMES.items():
            v = kw.get(k)
            if v is None:
                a = np.full(n, 0 if k in ("vi", "vd", "hcount", "hsum") else -1, dt)
            elif np.ndim(v) == 0:
                a = np.full(n, v, dt)
            else:
                a = np.asarray(v).astype(dt, copy=False)
                assert len(a) == n, (k, len(a), n)
            self.c[k].append(a)
        self.n += n

    def done(self):
        return {k: (np.concatenate(v) if v else np.zeros(0, self.NAMES[k])) for k, v in self.c.items()}


def sid(metric, entity, combo=0):
    return (np.int64(metric) << np.int64(52)) | (np.asarray(entity, np.int64) << np.int64(12)) | np.asarray(combo, np.int64)


def arrival(T, typ, cid, windows, interval):
    """When each request is sent, by nothing but which collector's it is and what time it is of."""
    key = np.int64(cid) * (1 << 24) + np.rint(T * 10).astype(np.int64)
    send = T + 0.3 + 2.5 * u01(100 + typ, key)
    send = np.where(u01(200 + typ, key) < RETRIED, send + 5 + 85 * u01(300 + typ, key), send)
    for p0, p1 in windows:
        m = (T >= p0) & (T < p1)
        if m.any():
            send[m] = p1 + 0.5 + 0.02 * np.floor((T[m] - p0) / interval)
    return send


PLAN = None
_CACHE = {}


def pod_kvs(P, p):
    c, wk, name = int(P.p["cluster"][p]), int(P.p["wkind"][p]), P.wl_name[int(P.p["wl"][p])]
    kvs = [kv_s("k8s.cluster.name", CLUSTERS[c]), kv_s("k8s.namespace.name", NS[int(P.p["ns"][p])]),
           kv_s("k8s.node.name", P.n["name"][int(P.p["node"][p])]), kv_s("k8s.pod.name", P.p["name"][p]),
           kv_s("k8s.pod.uid", P.p["uid"][p])]
    if wk <= 1:
        kvs.append(kv_s("k8s.deployment.name", name))
    elif wk == 2:
        kvs += [kv_s("k8s.cronjob.name", name), kv_s("k8s.job.name", P.p["job"][p])]
    else:
        kvs.append(kv_s("k8s.daemonset.name", name))
    return kvs


def res(P, what, i, cslot=0, cname=0):
    key = (what, i, cslot)
    b = _CACHE.get(key)
    if b is None:
        if what == "node":
            c, name, nc = int(P.n["cluster"][i]), P.n["name"][i], int(P.n["ncpu"][i])
            b = resource([kv_s("k8s.cluster.name", CLUSTERS[c]), kv_s("k8s.node.name", name), kv_s("k8s.node.uid", P.n["uid"][i]),
                          kv_s("host.name", name), kv_s("host.type", "m7g.2xlarge" if nc == 8 else "m7g.4xlarge"),
                          kv_s("cloud.availability_zone", REGIONS[c] + "abc"[i % 3]), kv_s("os.type", "linux")])
        elif what == "pod":
            b = resource(pod_kvs(P, i))
        elif what == "cont":
            ns, name = NS[int(P.p["ns"][i])], P.wl_name[int(P.p["wl"][i])]
            b = resource(pod_kvs(P, i) + [kv_s("k8s.container.name", CNAMES[cname]),
                                          kv_s("container.image.name", f"registry.internal/{ns}/{name}" if cname in (0, 3) else f"registry.internal/base/{CNAMES[cname]}"),
                                          kv_a("container.image.tags", [f"1.{int(P.p['gen'][i])}.0"])])
        elif what == "dep":
            b = resource([kv_s("k8s.cluster.name", CLUSTERS[int(P.dep["cluster"][i])]), kv_s("k8s.namespace.name", NS[int(P.dep["ns"][i])]),
                          kv_s("k8s.deployment.name", P.dep["name"][i]), kv_s("k8s.deployment.uid", P.dep["uid"][i])])
        else:
            d = int(P.p["dep"][i])
            lang = LANGS[int(P.dep["lang"][d])]
            b = resource([kv_s("service.name", P.dep["name"][d]), kv_s("service.namespace", NS[int(P.p["ns"][i])]),
                          kv_s("service.version", f"1.{int(P.p['gen'][i])}.0"), kv_s("service.instance.id", P.p["name"][i]),
                          kv_s("telemetry.sdk.language", lang[0]), kv_s("telemetry.sdk.name", "opentelemetry"),
                          kv_s("telemetry.sdk.version", lang[3])] + pod_kvs(P, i) + [kv_s("k8s.container.name", "app")])
        _CACHE[key] = b
    return b


def gen_shard(si):
    P = PLAN
    t_begin = time.time()
    span, W = P.span, P.window
    a, b = si * W, (si + 1) * W
    lo, hi = max(0, a - LOOKBACK), min(span, b)
    name_r, name_p = f"requests-{si:05d}.otlp", f"points-{si:05d}.parquet"
    cols, hist_rows, exph_rows = Cols(), [], []
    rt, rc, rk, rs = [], [], [], []
    nsel = np.flatnonzero((P.n["start"] < hi) & (P.n["end"] > lo)) if lo < hi else np.zeros(0, np.int64)
    A = []
    for li, n in enumerate(nsel):
        ph = P.n["phase"][n] / 1000.0
        k0 = math.ceil((max(lo, float(P.n["start"][n])) - ph) / NODE_I)
        k1 = math.ceil((min(hi, float(P.n["end"][n])) - ph) / NODE_I)
        if k1 <= k0:
            continue
        ks = np.arange(k0, k1, dtype=np.int64)
        send = arrival(ks * NODE_I + ph, 1, int(n), P.win_node.get(int(n), ()), NODE_I)
        m = (send >= a) & (send < b)
        if m.any():
            A.append((li, ks[m]))
            rt.append(np.full(int(m.sum()), 0))
            rc.append(np.full(int(m.sum()), int(n)))
            rk.append(ks[m])
            rs.append(send[m])
    for c in range(C):
        ph = P.ca_phase[c] / 1000.0
        for part in range(P.parts):
            cid = c * P.parts + part
            ks = np.arange(math.ceil((lo - ph) / NODE_I), math.ceil((hi - ph) / NODE_I), dtype=np.int64)
            if len(ks):
                send = arrival(ks * NODE_I + ph, 2, cid, P.win_ca.get(cid, ()), NODE_I)
                m = (send >= a) & (send < b)
                rt.append(np.full(int(m.sum()), 1))
                rc.append(np.full(int(m.sum()), cid))
                rk.append(ks[m])
                rs.append(send[m])
    kc0, kc1 = max(0, math.ceil((a - LOOKBACK) / SDK_I) - 1), min(math.ceil(b / SDK_I) - 1, math.ceil(span / SDK_I))
    for cid in range(C * P.gws):
        ks = np.arange(kc0, max(kc0, kc1), dtype=np.int64)
        if len(ks):
            send = arrival((ks + 1.0) * SDK_I, 3, cid, P.win_gw.get(cid, ()), SDK_I)
            m = (send >= a) & (send < b)
            rt.append(np.full(int(m.sum()), 2))
            rc.append(np.full(int(m.sum()), cid))
            rk.append(ks[m])
            rs.append(send[m])
    rt, rc, rk, rs = (np.concatenate(x) if x else np.zeros(0) for x in (rt, rc, rk, rs))
    rt, rc, rk = rt.astype(np.int64), rc.astype(np.int64), rk.astype(np.int64)
    rs_ns = np.rint(rs * 1e9).astype(np.int64)
    order = np.lexsort((rk, rc, rt, rs_ns))
    rt, rc, rk, rs_ns = rt[order], rc[order], rk[order], rs_ns[order]
    R = len(rt)
    parts = [[] for _ in range(R)]
    rpoints = np.zeros(R, np.int64)
    RM = b"\x0a"

    def put(reqs, n_pts, bodies):
        for r, body in zip(reqs.tolist(), bodies):
            parts[r].append(RM + vint(len(body)) + body)
        np.add.at(rpoints, reqs, n_pts)

    def by_k(typ):
        ix = np.flatnonzero(rt == typ)
        ix = ix[np.argsort(rk[ix], kind="stable")]
        if not len(ix):
            return
        cut = np.flatnonzero(np.diff(rk[ix])) + 1
        for g in np.split(ix, cut):
            yield int(rk[g[0]]), rc[g], g

    # ---- node agents: the node, the host, the pods on it and their containers
    if len(nsel):
        node_local = np.full(len(P.n["start"]), -1, np.int64)
        node_local[nsel] = np.arange(len(nsel))
        n_phase, n_cl, n_ncpu = P.n["phase"][nsel], P.n["cluster"][nsel], P.n["ncpu"][nsel]
        n_s = P.n["start"][nsel].astype(np.float64)
        n_phc = np.array(P.cl_phase)[n_cl]
        psel = np.flatnonzero((P.p["start"] < hi) & (P.p["end"] > lo))
        p_nl = node_local[P.p["node"][psel]]
        ps_ms, pe_ms = P.p["start"][psel] * 1000, P.p["end"][psel] * 1000
        csel = np.flatnonzero((P.c["start"] < hi) & (P.c["end"] > lo))
        c_pod = P.c["pod"][csel]
        c_nl = node_local[P.p["node"][c_pod]]
        cs_ms, ce_ms = P.c["start"][csel] * 1000, P.c["end"][csel] * 1000
        c_share = np.array([0.8, 0.15, 0.05])[P.c["kind"][csel]]
        for k, nodes, ords in by_k(0):
            nl = node_local[nodes]
            node_req = np.full(len(nsel), -1, np.int64)
            node_req[nl] = ords
            T_ms_n = k * NODE_I * 1000 + n_phase
            # the node itself and its host
            n = len(nl)
            T, s, nc, phc, t_ms = T_ms_n[nl] / 1000.0, n_s[nl], n_ncpu[nl], n_phc[nl], T_ms_n[nl]
            st, tt = ns_of(P.n["start"][nodes] * 1000), ns_of(t_ms)
            usage = nc * (0.25 + 0.35 * (0.5 + 0.5 * wave(T / DAY + phc))) * (0.9 + 0.2 * u01(21, nodes, k))
            memws = (nc * 4 * 1073741824.0 * (0.45 + 0.2 * u01(22, nodes, k // 20))).astype(np.int64)
            fs = (20e9 + np.mod(1e5 * (T - s), 30e9)).astype(np.int64)
            rx = np.floor(cum(nc * 3e5, 0.4, phc, T, s, u01(23, nodes, k), NODE_I)).astype(np.int64)
            tx = np.floor(cum(nc * 2.4e5, 0.4, phc, T, s, u01(24, nodes, k), NODE_I)).astype(np.int64)
            up = T - s
            rows0 = L_NODE.rows(n, [st, tt, usage, st, tt, memws, st, tt, fs, st, tt, rx, st, tt, tx, st, tt, up])
            com = dict(req=ords, time_ms=t_ms, start_ms=P.n["start"][nodes] * 1000, cluster=n_cl[nl], node=nodes)
            cols.emit(n, metric=MX["k8s.node.cpu.usage"], vd=usage, series=sid(MX["k8s.node.cpu.usage"], nodes), **com)
            cols.emit(n, metric=MX["k8s.node.memory.working_set"], vi=memws, series=sid(MX["k8s.node.memory.working_set"], nodes), **com)
            cols.emit(n, metric=MX["k8s.node.filesystem.usage"], vi=fs, series=sid(MX["k8s.node.filesystem.usage"], nodes), **com)
            cols.emit(n, metric=MX["k8s.node.network.io"], vi=rx, dir=0, series=sid(MX["k8s.node.network.io"], nodes, 0), **com)
            cols.emit(n, metric=MX["k8s.node.network.io"], vi=tx, dir=1, series=sid(MX["k8s.node.network.io"], nodes, 1), **com)
            cols.emit(n, metric=MX["k8s.node.uptime"], vd=up, series=sid(MX["k8s.node.uptime"], nodes), **com)
            rows1 = [None] * n
            for ncpu in (8, 16):
                g = np.flatnonzero(nc == ncpu)
                if not len(g):
                    continue
                combo = np.arange(ncpu * 4)
                key = nodes[g][:, None] * 256 + combo[None, :]
                rate = np.array(MODE_RATE)[combo % 4][None, :] * (0.8 + 0.4 * u01(25, key))
                cpu_t = cum(rate, 0.3, phc[g][:, None], T[g][:, None], s[g][:, None], u01(26, key, k), NODE_I)
                dkey = nodes[g][:, None] * 256 + 128 + np.arange(4)[None, :]
                dio = np.floor(cum(2e6 * (0.5 + u01(27, dkey)), 0.3, phc[g][:, None], T[g][:, None], s[g][:, None], u01(28, dkey, k), NODE_I)).astype(np.int64)
                vals = []
                for j in range(ncpu * 4):
                    vals += [st[g], tt[g], cpu_t[:, j]]
                for j in range(4):
                    vals += [st[g], tt[g], dio[:, j]]
                raw, sz = L_HOST[ncpu].rows(len(g), vals), L_HOST[ncpu].size
                for i, gi in enumerate(g.tolist()):
                    rows1[gi] = raw[i * sz:(i + 1) * sz]
                m_, rep = ncpu * 4, lambda x, m: np.repeat(x, m)
                comg = lambda m: dict(req=rep(ords[g], m), time_ms=rep(t_ms[g], m), start_ms=rep(P.n["start"][nodes[g]] * 1000, m),
                                      cluster=rep(n_cl[nl][g], m), node=rep(nodes[g], m))
                cols.emit(len(g) * m_, metric=MX["system.cpu.time"], vd=cpu_t.ravel(), mode=np.tile(combo % 4, len(g)),
                          logical=np.tile(combo // 4, len(g)), series=sid(MX["system.cpu.time"], rep(nodes[g], m_), np.tile(combo, len(g))), **comg(m_))
                cols.emit(len(g) * 4, metric=MX["system.disk.io"], vi=dio.ravel(), device=np.tile(np.arange(4) // 2, len(g)),
                          dir=np.tile(2 + np.arange(4) % 2, len(g)), series=sid(MX["system.disk.io"], rep(nodes[g], 4), np.tile(np.arange(4), len(g))), **comg(4))
            sz = L_NODE.size
            put(ords, 10 + 4 * nc, [res(P, "node", int(nodes[i])) + rows0[i * sz:(i + 1) * sz] + rows1[i] for i in range(n)])
            # the pods on the nodes
            Tp_ms = T_ms_n[p_nl]
            idx = np.flatnonzero((node_req[p_nl] >= 0) & (ps_ms <= Tp_ms) & (Tp_ms < pe_ms))
            n = len(idx)
            if n:
                pid, t_ms = psel[idx], Tp_ms[idx]
                T, s = t_ms / 1000.0, P.p["start"][pid].astype(np.float64)
                r, am, ph = P.p["cpu"][pid], P.p["a"][pid], P.p["ph"][pid]
                usage = r * (1 + am * wave(T / DAY + ph)) * (0.85 + 0.3 * u01(11, pid, k))
                cput = cum(r, am, ph, T, s, u01(12, pid, k), NODE_I)
                mem = (P.p["mem"][pid] * (0.8 + 0.25 * np.modf((T - s) / 21600.0)[0] + 0.05 * u01(13, pid, k))).astype(np.int64)
                rx = np.floor(cum(P.p["net"][pid], am, ph, T, s, u01(14, pid, k), NODE_I)).astype(np.int64)
                tx = np.floor(cum(0.7 * P.p["net"][pid], am, ph, T, s, u01(15, pid, k), NODE_I)).astype(np.int64)
                st, tt = ns_of(ps_ms[idx]), ns_of(t_ms)
                raw, sz = L_POD.rows(n, [st, tt, usage, st, tt, cput, st, tt, mem, st, tt, rx, st, tt, tx]), L_POD.size
                reqs = node_req[p_nl[idx]]
                put(reqs, 5, [res(P, "pod", p) + raw[i * sz:(i + 1) * sz] for i, p in enumerate(pid.tolist())])
                com = dict(req=reqs, time_ms=t_ms, start_ms=ps_ms[idx], cluster=P.p["cluster"][pid], ns=P.p["ns"][pid],
                           node=P.p["node"][pid], pod=pid, wl=P.p["wl"][pid])
                cols.emit(n, metric=MX["k8s.pod.cpu.usage"], vd=usage, series=sid(MX["k8s.pod.cpu.usage"], pid), **com)
                cols.emit(n, metric=MX["k8s.pod.cpu.time"], vd=cput, series=sid(MX["k8s.pod.cpu.time"], pid), **com)
                cols.emit(n, metric=MX["k8s.pod.memory.working_set"], vi=mem, series=sid(MX["k8s.pod.memory.working_set"], pid), **com)
                cols.emit(n, metric=MX["k8s.pod.network.io"], vi=rx, dir=0, series=sid(MX["k8s.pod.network.io"], pid, 0), **com)
                cols.emit(n, metric=MX["k8s.pod.network.io"], vi=tx, dir=1, series=sid(MX["k8s.pod.network.io"], pid, 1), **com)
            # their containers
            Tc_ms = T_ms_n[c_nl]
            idx = np.flatnonzero((node_req[c_nl] >= 0) & (cs_ms <= Tc_ms) & (Tc_ms < ce_ms))
            n = len(idx)
            if n:
                ci, pid, t_ms = csel[idx], c_pod[idx], Tc_ms[idx]
                ent = pid * 4 + P.c["cslot"][ci]
                T, s = t_ms / 1000.0, P.c["start"][ci].astype(np.float64)
                r, am, ph = P.p["cpu"][pid] * c_share[idx], P.p["a"][pid], P.p["ph"][pid]
                cu = cum(0.85 * r, am, ph, T, s, u01(16, ent, k), NODE_I)
                cy = cum(0.15 * r, am, ph, T, s, u01(17, ent, k), NODE_I)
                mem = (P.p["mem"][pid] * c_share[idx] * (0.75 + 0.3 * np.modf((T - s) / 21600.0)[0] + 0.05 * u01(18, ent, k))).astype(np.int64)
                st, tt = ns_of(cs_ms[idx]), ns_of(t_ms)
                raw, sz = L_CONT.rows(n, [st, tt, cu, st, tt, cy, st, tt, mem]), L_CONT.size
                reqs = node_req[c_nl[idx]]
                cslot, cname = P.c["cslot"][ci].tolist(), P.c["cname"][ci].tolist()
                put(reqs, 3, [res(P, "cont", p, cslot[i], cname[i]) + raw[i * sz:(i + 1) * sz] for i, p in enumerate(pid.tolist())])
                com = dict(req=reqs, time_ms=t_ms, start_ms=cs_ms[idx], cluster=P.p["cluster"][pid], ns=P.p["ns"][pid],
                           node=P.p["node"][pid], pod=pid, wl=P.p["wl"][pid], cname=P.c["cname"][ci])
                cols.emit(n, metric=MX["container.cpu.time"], vd=cu, mode=0, series=sid(MX["container.cpu.time"], ent, 0), **com)
                cols.emit(n, metric=MX["container.cpu.time"], vd=cy, mode=1, series=sid(MX["container.cpu.time"], ent, 1), **com)
                cols.emit(n, metric=MX["container.memory.working_set"], vi=mem, series=sid(MX["container.memory.working_set"], ent), **com)

    # ---- cluster agents: what deployments want and have, and how often containers have restarted
    if lo < hi:
        d_all = np.arange(P.n_dep)
        d_cid = P.dep["cluster"] * P.parts + d_all % P.parts
        d_phase = np.array(P.ca_phase)[P.dep["cluster"]]
        csel = np.flatnonzero((P.c["start"] < hi) & (P.c["end"] > lo))
        c_pod = P.c["pod"][csel]
        c_cl = P.p["cluster"][c_pod]
        c_cid, c_phase = c_cl * P.parts + c_pod % P.parts, np.array(P.ca_phase)[c_cl]
        cs_ms, ce_ms = P.c["start"][csel] * 1000, P.c["end"][csel] * 1000
        for k, cids, ords in by_k(1):
            ca_req = np.full(C * P.parts, -1, np.int64)
            ca_req[cids] = ords
            idx = np.flatnonzero(ca_req[d_cid] >= 0)
            n = len(idx)
            if n:
                t_ms = k * NODE_I * 1000 + d_phase[idx]
                gi = np.clip((t_ms // 1000 + WARM) // 300, 0, P.targets.shape[1] - 1)
                want = P.targets[idx, gi].astype(np.int64)
                have = want - (u01(31, idx, k) < 0.03)
                st, tt = ns_of(np.full(n, -WARM * 1000)), ns_of(t_ms)
                raw, sz = L_DEP.rows(n, [st, tt, want, st, tt, have]), L_DEP.size
                reqs = ca_req[d_cid[idx]]
                put(reqs, 2, [res(P, "dep", d) + raw[i * sz:(i + 1) * sz] for i, d in enumerate(idx.tolist())])
                com = dict(req=reqs, time_ms=t_ms, start_ms=-WARM * 1000, cluster=P.dep["cluster"][idx], ns=P.dep["ns"][idx], wl=idx)
                cols.emit(n, metric=MX["k8s.deployment.pod.desired"], vi=want, series=sid(MX["k8s.deployment.pod.desired"], idx), **com)
                cols.emit(n, metric=MX["k8s.deployment.pod.available"], vi=have, series=sid(MX["k8s.deployment.pod.available"], idx), **com)
            Tc_ms = k * NODE_I * 1000 + c_phase
            idx = np.flatnonzero((ca_req[c_cid] >= 0) & (cs_ms <= Tc_ms) & (Tc_ms < ce_ms))
            n = len(idx)
            if n:
                ci, pid, t_ms = csel[idx], c_pod[idx], Tc_ms[idx]
                ent, val = pid * 4 + P.c["cslot"][ci], P.c["restarts"][ci]
                st, tt = ns_of(P.p["start"][pid] * 1000), ns_of(t_ms)
                raw, sz = L_RST.rows(n, [st, tt, val]), L_RST.size
                reqs = ca_req[c_cid[idx]]
                cslot, cname = P.c["cslot"][ci].tolist(), P.c["cname"][ci].tolist()
                put(reqs, 1, [res(P, "cont", p, cslot[i], cname[i]) + raw[i * sz:(i + 1) * sz] for i, p in enumerate(pid.tolist())])
                cols.emit(n, metric=MX["k8s.container.restart.count"], vi=val, series=sid(MX["k8s.container.restart.count"], ent), req=reqs,
                          time_ms=t_ms, start_ms=P.p["start"][pid] * 1000, cluster=P.p["cluster"][pid], ns=P.p["ns"][pid],
                          node=P.p["node"][pid], pod=pid, wl=P.p["wl"][pid], cname=P.c["cname"][ci])

    # ---- gateways: what the applications' SDKs export
    if kc1 > kc0:
        lo_c, hi_c = kc0 * SDK_I, kc1 * SDK_I + SDK_I
        e_all = np.flatnonzero((P.c["kind"] == 0) & (P.c["start"] < hi_c) & (P.c["end"] > lo_c) & (P.p["wkind"][P.c["pod"]] <= 1))
        e_pod = P.c["pod"][e_all]
        e_dep, e_wk = P.p["dep"][e_pod], P.p["wkind"][e_pod]
        e_gw = P.p["cluster"][e_pod] * P.gws + e_pod % P.gws
        e_phase = P.p["phase"][e_pod]
        es_ms, ee_ms = P.c["start"][e_all] * 1000, P.c["end"][e_all] * 1000
        e_s = P.c["start"][e_all].astype(np.float64)
        e_rps, e_a, e_ph = P.p["rps"][e_pod], P.p["a"][e_pod], P.p["ph"][e_pod]
        HS, NS_ = L_HIST.size, L_NUMI.size
        for k, cids, ords in by_k(2):
            gw_req = np.full(C * P.gws, -1, np.int64)
            gw_req[cids] = ords
            Te_ms = k * SDK_I * 1000 + e_phase
            al = np.flatnonzero((gw_req[e_gw] >= 0) & (es_ms <= Te_ms) & (Te_ms < ee_ms) & (Te_ms < span * 1000))
            if not len(al):
                continue
            pid, t_ms, s_ms, T, s = e_pod[al], Te_ms[al], es_ms[al], Te_ms[al] / 1000.0, e_s[al]
            N = np.floor(cum(e_rps[al], e_a[al], e_ph[al], T, s, u01(41, pid, k), SDK_I))
            reqs, dd, wk = gw_req[e_gw[al]], e_dep[al], e_wk[al]
            ent_metrics = [[] for _ in range(len(al))]
            ent_points = np.zeros(len(al), np.int64)
            com_all = dict(cluster=P.p["cluster"][pid], ns=P.p["ns"][pid], node=P.p["node"][pid], pod=pid, wl=P.p["wl"][pid], cname=0)

            def pairs(sub, counts, offs):
                cnt = counts[dd[sub]]
                tot = int(cnt.sum())
                pe = np.repeat(np.arange(len(sub)), cnt)
                within = np.arange(tot) - np.repeat(np.cumsum(cnt) - cnt, cnt)
                return pe, within + np.repeat(offs[dd[sub]], cnt), within

            def com_of(sub, pe):
                return {kk: (v[sub][pe] if np.ndim(v) else v) for kk, v in com_all.items()}

            sv = np.flatnonzero(wk == 0)
            if len(sv):
                # histograms of the server's requests, a series a route, method and status
                pe, pc, pk = pairs(sv, P.K, P.K_off)
                nk = np.floor(P.combo_w[pc] * N[sv][pe])
                cb = np.floor(P.combo_q[pc] * nk[:, None]).astype(np.int64)
                hc = cb.sum(1)
                act = np.flatnonzero(hc >= 1)
                pe, pc, pk, cb, hc = pe[act], pc[act], pk[act], cb[act], hc[act]
                hsum = np.zeros(len(cb))
                for j in range(15):
                    hsum += cb[:, j] * MIDS[j]
                st, tt = ns_of(s_ms[sv][pe]), ns_of(t_ms[sv][pe])
                raw = L_HIST.rows(len(act), [st, tt, hc.astype(np.uint64), hsum, cb.astype(np.uint64)])
                bnd, pcl, hdr = np.searchsorted(pe, np.arange(len(sv) + 1)), pc.tolist(), P.combo_hdr
                for i, e in enumerate(sv.tolist()):
                    i0, i1 = int(bnd[i]), int(bnd[i + 1])
                    if i1 > i0:
                        ent_metrics[e].append(metric_var("http.server.request.duration",
                                                         b"".join([hdr[pcl[j]] + raw[j * HS:(j + 1) * HS] for j in range(i0, i1)])))
                        ent_points[e] += i1 - i0
                base = sum(len(x) for x in hist_rows)
                hist_rows.append(cb)
                cols.emit(len(act), metric=MX["http.server.request.duration"], req=reqs[sv][pe], time_ms=t_ms[sv][pe], start_ms=s_ms[sv][pe],
                          method=P.combo_method[pc], route=P.combo_route[pc], status=P.combo_status[pc], hcount=hc, hsum=hsum,
                          hrow=base + np.arange(len(act)), series=sid(MX["http.server.request.duration"], pid[sv][pe], pk), **com_of(sv, pe))
                # requests under way
                g_ = (e_rps[al][sv] * 0.05 * (0.5 + u01(42, pid[sv], k))).astype(np.int64)
                p_ = (e_rps[al][sv] * 0.01 * (0.5 + u01(43, pid[sv], k))).astype(np.int64)
                st, tt = ns_of(s_ms[sv]), ns_of(t_ms[sv])
                rawa, sz = L_ACT.rows(len(sv), [st, tt, g_, st, tt, p_]), L_ACT.size
                for i, e in enumerate(sv.tolist()):
                    ent_metrics[e].append(rawa[i * sz:(i + 1) * sz])
                ent_points[sv] += 2
                for mth, v in ((0, g_), (1, p_)):
                    cols.emit(len(sv), metric=MX["http.server.active_requests"], req=reqs[sv], time_ms=t_ms[sv], start_ms=s_ms[sv], method=mth,
                              vi=v, series=sid(MX["http.server.active_requests"], pid[sv], mth), **{kk: (v2[sv] if np.ndim(v2) else v2) for kk, v2 in com_all.items()})
                # exponential histograms of the client's requests, a series a destination
                pe, pc, pk = pairs(sv, P.D, P.D_off)
                nd_ = np.floor(P.dst_w[pc] * 1.5 * N[sv][pe])
                eb = np.floor(P.dst_p[pc] * nd_[:, None]).astype(np.int64)
                ec = eb.sum(1)
                act = np.flatnonzero(ec >= 1)
                pe, pc, pk, eb, ec = pe[act], pc[act], pk[act], eb[act], ec[act]
                nz = eb > 0
                f_, l_ = nz.argmax(1), PAD - nz[:, ::-1].argmax(1)
                mid, esum = P.dst_mid[pc], np.zeros(len(eb))
                for j in range(PAD):
                    esum += eb[:, j] * mid[:, j]
                stl, ttl = ns_of(s_ms[sv][pe]).tolist(), ns_of(t_ms[sv][pe]).tolist()
                offs = (P.dst_i0[pc] + f_).tolist()
                bnd, pcl, ecl, esl, scl = np.searchsorted(pe, np.arange(len(sv) + 1)), pc.tolist(), ec.tolist(), esum.tolist(), P.dst_scale[pc].tolist()
                base = len(exph_rows)
                for i, e in enumerate(sv.tolist()):
                    i0, i1 = int(bnd[i]), int(bnd[i + 1])
                    if i1 <= i0:
                        continue
                    pts = []
                    for j in range(i0, i1):
                        counts = eb[j, f_[j]:l_[j]]
                        exph_rows.append(counts)
                        packed = b"".join([vint(x) for x in counts.tolist()])
                        buckets = b"\x08" + vint(zz32(offs[j])) + b"\x12" + vint(len(packed)) + packed
                        pt = P.dst_attr[pcl[j]] + b"\x11" + struct.pack("<Q", stl[j]) + b"\x19" + struct.pack("<Q", ttl[j]) + \
                            b"\x21" + struct.pack("<Q", ecl[j]) + b"\x29" + struct.pack("<d", esl[j]) + b"\x30" + vint(2 * scl[j]) + \
                            b"\x42" + vint(len(buckets)) + buckets
                        pts.append(b"\x0a" + vint(len(pt)) + pt)
                    ent_metrics[e].append(metric_var("http.client.request.duration", b"".join(pts)))
                    ent_points[e] += i1 - i0
                cols.emit(len(act), metric=MX["http.client.request.duration"], req=reqs[sv][pe], time_ms=t_ms[sv][pe], start_ms=s_ms[sv][pe],
                          method=P.dst_method[pc], addr=P.dst_addr[pc], status=200, hcount=ec, hsum=esum, erow=base + np.arange(len(act)),
                          scale=P.dst_scale[pc], eoff=P.dst_i0[pc] + f_, series=sid(MX["http.client.request.duration"], pid[sv][pe], pk), **com_of(sv, pe))
            wv = np.flatnonzero(wk == 1)
            if len(wv):
                # messages taken from queues since the last export, a series a queue
                prev_ok = t_ms[wv] - SDK_I * 1000 >= s_ms[wv]
                Np = np.where(prev_ok, np.floor(cum(e_rps[al][wv], e_a[al][wv], e_ph[al][wv], T[wv] - SDK_I, s[wv], u01(41, pid[wv], k - 1), SDK_I)), 0.0)
                pe, pc, pk = pairs(wv, P.Q, P.Q_off)
                delta = (np.floor(P.que_w[pc] * N[wv][pe]) - np.floor(P.que_w[pc] * Np[pe])).astype(np.int64)
                act = np.flatnonzero(delta > 0)
                pe, pc, pk, delta = pe[act], pc[act], pk[act], delta[act]
                st_ms = np.where(prev_ok[pe], t_ms[wv][pe] - SDK_I * 1000, s_ms[wv][pe])
                raw = L_NUMI.rows(len(act), [ns_of(st_ms), ns_of(t_ms[wv][pe]), delta])
                bnd, pcl, hdr = np.searchsorted(pe, np.arange(len(wv) + 1)), pc.tolist(), P.que_hdr
                for i, e in enumerate(wv.tolist()):
                    i0, i1 = int(bnd[i]), int(bnd[i + 1])
                    if i1 > i0:
                        ent_metrics[e].append(metric_var("messaging.client.consumed.messages",
                                                         b"".join([hdr[pcl[j]] + raw[j * NS_:(j + 1) * NS_] for j in range(i0, i1)])))
                        ent_points[e] += i1 - i0
                cols.emit(len(act), metric=MX["messaging.client.consumed.messages"], req=reqs[wv][pe], time_ms=t_ms[wv][pe], start_ms=st_ms,
                          dest=P.que_dest[pc], vi=delta, series=sid(MX["messaging.client.consumed.messages"], pid[wv][pe], pk), **com_of(wv, pe))
            keep = [i for i in range(len(al)) if ent_metrics[i]]
            langs = P.dep["lang"][dd].tolist()
            bodies = []
            for i in keep:
                mb = b"".join(ent_metrics[i])
                sh = SDK_SCOPE[langs[i]]
                bodies.append(res(P, "sdk", int(pid[i])) + b"\x12" + vint(len(sh) + len(mb)) + sh + mb)
            put(reqs[keep], ent_points[keep], bodies)

    # ---- the two files
    out = P.out
    cctx = zstandard.ZstdCompressor(level=3)
    raw_bytes = n_req = 0
    tmp_r = os.path.join(out, name_r + ".tmp")
    with open(tmp_r, "wb") as f:
        f.write(HEADER)
        for r in range(R):
            if parts[r]:
                body = b"".join(parts[r])
                z = cctx.compress(body)
                f.write(struct.pack("<III", len(z), int(rpoints[r]), len(body)))
                f.write(z)
                raw_bytes += len(body)
                n_req += 1
    os.replace(tmp_r, os.path.join(out, name_r))
    c = cols.done()
    perm = np.argsort(c["req"], kind="stable")
    c = {k: v[perm] for k, v in c.items()}
    hist = np.concatenate(hist_rows) if hist_rows else np.zeros((0, 15), np.int64)
    assert int(rpoints.sum()) == cols.n, (int(rpoints.sum()), cols.n)
    write_parquet(P, os.path.join(out, name_p), si, c, rs_ns, hist, exph_rows)
    by_metric = np.bincount(c["metric"], minlength=len(METRICS)).tolist()
    receipt = dict(shard=si, requests=n_req, points=cols.n, uncompressed_bytes=raw_bytes, by_metric=by_metric, seconds=round(time.time() - t_begin, 1),
                   files={n: dict(sha256=sha256(os.path.join(out, n)), bytes=os.path.getsize(os.path.join(out, n))) for n in (name_r, name_p)})
    with open(os.path.join(out, f"receipt-{si:05d}.json"), "w") as f:
        json.dump(receipt, f)
    return receipt


SCHEMA = pa.schema([
    ("arrival", pa.int64()), ("sent_ns", pa.int64()), ("time_ns", pa.int64()), ("start_ns", pa.int64()),
    ("metric", pa.string()), ("kind", pa.string()), ("temporality", pa.int8()), ("monotonic", pa.bool_()),
    ("cluster", pa.string()), ("namespace", pa.string()), ("node", pa.string()), ("node_uid", pa.string()),
    ("pod", pa.string()), ("pod_uid", pa.string()), ("container", pa.string()), ("workload", pa.string()),
    ("workload_kind", pa.string()), ("deployment_uid", pa.string()),
    ("direction", pa.string()), ("cpu_mode", pa.string()), ("cpu_logical", pa.int32()), ("device", pa.string()),
    ("method", pa.string()), ("route", pa.string()), ("status", pa.int32()), ("server_address", pa.string()),
    ("destination", pa.string()),
    ("value_int", pa.int64()), ("value_double", pa.float64()), ("count", pa.int64()), ("sum", pa.float64()),
    ("bucket_counts", pa.list_(pa.int64())), ("scale", pa.int32()), ("positive_offset", pa.int32()),
    ("positive_counts", pa.list_(pa.int64())), ("series", pa.int64()),
])


def write_parquet(P, path, si, c, rs_ns, hist, exph_rows):
    d = _CACHE.get("dicts")
    if d is None:
        d = _CACHE["dicts"] = {k: pa.array(v, pa.string()) for k, v in dict(
            metric=[m[0] for m in METRICS], kind=[m[1] for m in METRICS], cluster=CLUSTERS, ns=NS, node=P.n["name"], node_uid=P.n["uid"],
            pod=P.p["name"], pod_uid=P.p["uid"], cname=CNAMES, wl=P.wl_name, wkind=WKINDS, dep_uid=P.dep["uid"], dir=DIRS, mode=MODES,
            device=DEVICES, method=METHODS, route=P.routes, addr=P.addrs, dest=P.dests).items()}
    vk = np.array([m[4] for m in METRICS])
    temp, mono = np.array([m[5] for m in METRICS], np.int8), np.array([m[6] for m in METRICS])
    wl_kind = P.wl_kind

    def take(name, codes):
        return d[name].take(pa.array(codes, pa.int32(), mask=codes < 0))

    tmp = path + ".tmp"
    with pq.ParquetWriter(tmp, SCHEMA, compression="zstd", compression_level=3, version="2.6") as w:
        n = len(c["req"])
        for i0 in range(0, n, 1 << 20):
            s = slice(i0, min(n, i0 + (1 << 20)))
            m = c["metric"][s].astype(np.int64)
            k = vk[m]
            is_h, is_e = k == "h", k == "e"
            hrow, erow = c["hrow"][s], c["erow"][s]
            hoff = np.concatenate(([0], np.cumsum(np.where(is_h, 15, 0)))).astype(np.int32)
            hval = hist[hrow[is_h]].ravel() if is_h.any() else np.zeros(0, np.int64)
            er = [exph_rows[j] for j in erow[is_e].tolist()]
            elen = np.zeros(len(m), np.int64)
            elen[is_e] = [len(x) for x in er]
            eoff = np.concatenate(([0], np.cumsum(elen))).astype(np.int32)
            eval_ = np.concatenate(er) if er else np.zeros(0, np.int64)
            wl = c["wl"][s]
            depuid = np.where((m == MX["k8s.deployment.pod.desired"]) | (m == MX["k8s.deployment.pod.available"]), wl, -1)
            t = pa.table([
                pa.array((np.int64(si) << np.int64(32)) + c["req"][s]), pa.array(rs_ns[c["req"][s]] + SPAN_START * 1_000_000_000),
                pa.array(ns_of(c["time_ms"][s]).astype(np.int64)), pa.array(ns_of(c["start_ms"][s]).astype(np.int64)),
                take("metric", m), take("kind", m), pa.array(temp[m]), pa.array(mono[m]),
                take("cluster", c["cluster"][s]), take("ns", c["ns"][s]), take("node", c["node"][s]), take("node_uid", c["node"][s]),
                take("pod", c["pod"][s]), take("pod_uid", c["pod"][s]), take("cname", c["cname"][s]), take("wl", wl),
                take("wkind", np.where(wl >= 0, wl_kind[np.clip(wl, 0, None)], -1)), take("dep_uid", depuid),
                take("dir", c["dir"][s]), take("mode", c["mode"][s]), pa.array(c["logical"][s].astype(np.int32), mask=c["logical"][s] < 0),
                take("device", c["device"][s]), take("method", c["method"][s]), take("route", c["route"][s]),
                pa.array(c["status"][s].astype(np.int32), mask=c["status"][s] < 0), take("addr", c["addr"][s]), take("dest", c["dest"][s]),
                pa.array(c["vi"][s], mask=k != "i"), pa.array(c["vd"][s], mask=k != "d"),
                pa.array(c["hcount"][s], mask=~(is_h | is_e)), pa.array(c["hsum"][s], mask=~(is_h | is_e)),
                pa.ListArray.from_arrays(pa.array(hoff), pa.array(hval.astype(np.int64)), mask=pa.array(~is_h)),
                pa.array(c["scale"][s].astype(np.int32), mask=~is_e), pa.array(c["eoff"][s], mask=~is_e),
                pa.ListArray.from_arrays(pa.array(eoff), pa.array(eval_.astype(np.int64)), mask=pa.array(~is_e)),
                pa.array(c["series"][s]),
            ], schema=SCHEMA)
            w.write_table(t)
    os.replace(tmp, path)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def _init(preset, out):
    global PLAN
    if PLAN is None:
        PLAN = build_plan(preset)
    PLAN.out = out


def frames(path):
    dctx = zstandard.ZstdDecompressor()
    with open(path, "rb") as f:
        assert f.read(16) == HEADER, path
        while True:
            h = f.read(12)
            if not h:
                return
            n, points, raw = struct.unpack("<III", h)
            yield points, dctx.decompress(f.read(n), max_output_size=raw)


def main():
    global PLAN
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["plan", "generate", "finish", "payload", "verify"])
    ap.add_argument("--preset", required=True, choices=sorted(PRESETS))
    ap.add_argument("--out")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    ap.add_argument("--first", type=int, default=0)
    ap.add_argument("--stop", type=int)
    ap.add_argument("--file")
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--consume", action="store_true", help="payload: remove each shard's request file once it is in the one file")
    args = ap.parse_args()
    t0 = time.time()
    PLAN = P = build_plan(args.preset)
    if args.command == "plan":
        e = estimate(P)
        pods = P.p["wkind"]
        print(json.dumps(dict(preset=args.preset, version=VERSION, seed=SEED, span_seconds=P.span, shards=P.shards, nodes=len(P.n["start"]),
                              deployments=P.n_dep, pods=len(pods), pods_of_cronjobs=int((pods == 2).sum()), container_lives=len(P.c["start"]),
                              restarts=int((P.c["restarts"] > 0).sum()), histogram_series_a_pod_at_most=int(P.K.max()), routes=len(P.routes),
                              estimate={k: round(v) for k, v in e.items()}, plan_seconds=round(time.time() - t0, 1)), indent=1))
        return
    os.makedirs(args.out, exist_ok=True)
    P.out = args.out
    if args.command == "generate":
        todo = list(range(args.first, P.shards if args.stop is None else args.stop))
        done = 0
        with ProcessPoolExecutor(args.workers, initializer=_init, initargs=(args.preset, args.out)) as ex:
            for r in ex.map(gen_shard, todo):
                done += r["points"]
                print(f"shard {r['shard']} {r['points']} points {r['requests']} requests {r['seconds']} s", flush=True)
        print(json.dumps(dict(shards=len(todo), points=done, seconds=round(time.time() - t0, 1), points_per_second=round(done / (time.time() - t0)))))
    elif args.command == "finish":
        import duckdb
        rec = [json.load(open(os.path.join(args.out, f"receipt-{i:05d}.json"))) for i in range(P.shards)]
        for r in rec:
            for name, f in r["files"].items():
                assert sha256(os.path.join(args.out, name)) == f["sha256"], name
        con = duckdb.connect()
        src = f"read_parquet('{args.out}/points-*.parquet')"
        q = lambda sql: con.execute(sql.replace("SRC", src)).fetchall()
        points = sum(r["points"] for r in rec)
        assert q("select count(*) from SRC")[0][0] == points
        late = q("select avg(case when sent_ns - time_ns > 300e9 then 1 else 0 end), avg(case when sent_ns - time_ns > 1800e9 then 1 else 0 end), "
                 "max(sent_ns - time_ns) / 1e9, min(sent_ns - time_ns) / 1e9 from SRC")[0]
        ooo = q("select sum(case when time_ns < m - 60e9 then n else 0 end) / sum(n), sum(case when time_ns < m - 300e9 then n else 0 end) / sum(n) "
                "from (select n, time_ns, max(time_ns) over (order by arrival rows between unbounded preceding and 1 preceding) m "
                "from (select arrival, max(time_ns) time_ns, count(*) n from SRC group by 1))")[0]
        hours = q("select time_ns // 3600000000000 * 3600 h, count(distinct series) n from SRC group by 1 order by 1")
        alive = (min(n for _, n in hours), sorted(n for _, n in hours)[len(hours) // 2], max(n for _, n in hours))
        widest = q("select max(len(positive_counts)), max(len(bucket_counts)) from SRC")[0]
        ever = q("select count(distinct series) from SRC")[0][0]
        # a series' number and its attributes, each the other's only one: gathered four hours of shards at a time
        attrs = ("metric, cluster, namespace, node_uid, pod_uid, container, workload, deployment_uid, direction, cpu_mode, cpu_logical, device, "
                 "method, route, status, server_address, destination")
        con.execute(f"create temp table ids as select series, {attrs} from {src} limit 0")
        step = max(1, 14400 // P.window)
        for i0 in range(0, P.shards, step):
            files = [f"{args.out}/points-{i:05d}.parquet" for i in range(i0, min(P.shards, i0 + step))]
            con.execute(f"insert into ids select distinct series, {attrs} from read_parquet({files})")
        by_attributes = con.execute(f"select count(*) from (select distinct {attrs} from ids)").fetchone()[0]
        pairs = con.execute(f"select count(*) from (select distinct series, {attrs} from ids)").fetchone()[0]
        con.execute("drop table ids")
        assert ever == by_attributes == pairs, (ever, by_attributes, pairs)
        # two points of one series at one time: looked for an hour of the points' times at once, in the shards such points can be in
        same_time = 0
        for h0 in range(0, P.span, 3600):
            files = [f"{args.out}/points-{i:05d}.parquet" for i in range(h0 // P.window, min(P.shards - 1, (h0 + 3600 + LOOKBACK) // P.window) + 1)]
            same_time += con.execute(f"select count(*) from (select series, time_ns from read_parquet({files}) where time_ns >= {(SPAN_START + h0) * 10**9} "
                                     f"and time_ns < {(SPAN_START + h0 + 3600) * 10**9} group by 1, 2 having count(*) > 1)").fetchone()[0]
        assert same_time == 0, same_time
        died = q(f"select count(*) from (select series, max(time_ns) m from SRC group by 1) where m < {(SPAN_START + P.span - 300) * 10**9}")[0][0]
        manifest = dict(
            version=VERSION, preset=args.preset, seed=SEED, span_start=SPAN_START, span_seconds=P.span, shards=P.shards,
            fleet=dict(clusters=C, nodes=len(P.n["start"]), deployments=P.n_dep, pods=len(P.p["start"]), pods_of_cronjobs=int((P.p["wkind"] == 2).sum()),
                       times_a_container_began_again=int((P.c["restarts"] > 0).sum())),
            libraries=dict(python=sys.version.split()[0], numpy=np.__version__, pyarrow=pa.__version__, zstandard=zstandard.__version__, duckdb=duckdb.__version__),
            generator_sha256=sha256(os.path.abspath(__file__)), points=points, requests=sum(r["requests"] for r in rec),
            uncompressed_otlp_bytes=sum(r["uncompressed_bytes"] for r in rec),
            by_metric={METRICS[i][0]: sum(r["by_metric"][i] for r in rec) for i in range(len(METRICS))},
            by_kind={k: sum(sum(r["by_metric"][i] for r in rec) for i in range(len(METRICS)) if METRICS[i][1] == k) for k in MTAG},
            series_ever_seen=ever, series_not_alive_at_the_end=died, points_of_one_series_at_one_time=same_time,
            series_alive_in_an_hour=dict(least=alive[0], median=alive[1], most=alive[2]), series_alive_by_hour=[list(h) for h in hours],
            widest_histogram_buckets=dict(explicit=widest[1], exponential=widest[0]),
            arrival=dict(share_of_points_sent_over_5_minutes_late=late[0], share_sent_over_30_minutes_late=late[1], latest_seconds=late[2],
                         soonest_seconds=late[3], share_of_points_over_a_minute_older_than_the_newest_sent_before=ooo[0],
                         share_of_points_over_5_minutes_older_than_the_newest_sent_before=ooo[1]),
            picks=picks(P, con, src), files={n: f for r in rec for n, f in r["files"].items()})
        with open(os.path.join(args.out, "manifest.json"), "w") as f:
            json.dump(manifest, f, indent=1)
        print(json.dumps({k: v for k, v in manifest.items() if k not in ("files", "picks", "series_alive_by_hour")}, indent=1))
    elif args.command == "payload":
        with open(args.file, "wb") as o:
            o.write(HEADER)
            for i in range(P.shards):
                with open(os.path.join(args.out, f"requests-{i:05d}.otlp"), "rb") as f:
                    assert f.read(16) == HEADER
                    while chunk := f.read(1 << 22):
                        o.write(chunk)
                if args.consume:
                    os.remove(os.path.join(args.out, f"requests-{i:05d}.otlp"))
        print(json.dumps(dict(file=args.file, bytes=os.path.getsize(args.file), sha256=sha256(args.file))))
    elif args.command == "verify":
        verify(P, args.out, args.shard)


def picks(P, con, src):
    """What the questions ask about, chosen by rule from the corpus itself."""
    q = lambda sql: con.execute(sql.replace("SRC", src)).fetchall()
    t0 = SPAN_START + max(3600, int(P.span * 0.75) // 3600 * 3600)
    cluster = CLUSTERS[0]
    w = f"cluster = '{cluster}' and time_ns >= {(t0 - 3600) * 10**9} and time_ns < {t0 * 10**9}"
    ns = q(f"select namespace from SRC where metric = 'k8s.pod.cpu.usage' and workload_kind = 'deployment' and {w} group by 1 order by count(*) desc, 1 limit 1")[0][0]
    svc = q(f"select workload, namespace from SRC where metric = 'http.server.request.duration' and {w} group by 1, 2 order by count(distinct route) * count(distinct pod) desc, 1 limit 1")[0]
    pod = q(f"select pod_uid, pod from SRC where metric = 'k8s.pod.cpu.usage' and workload = '{svc[0]}' and namespace = '{svc[1]}' and {w} group by 1, 2 order by count(*) desc, 1 limit 1")[0]
    crash = q("select workload, namespace, cluster from SRC where metric = 'k8s.container.restart.count' group by 1, 2, 3 order by max(value_int) desc, 1 limit 1")[0]
    crash_from = q(f"select min(time_ns) // 3600000000000 * 3600 from SRC where metric = 'k8s.container.restart.count' and value_int >= 3 "
                   f"and workload = '{crash[0]}' and namespace = '{crash[1]}' and cluster = '{crash[2]}'")[0][0]
    client = q(f"select workload, namespace, server_address from SRC where metric = 'http.client.request.duration' and {w} group by 1, 2, 3 order by count(distinct pod) desc, 1, 3 limit 1")[0]
    worker = q(f"select workload, namespace from SRC where metric = 'messaging.client.consumed.messages' and {w} group by 1, 2 order by count(*) desc, 1 limit 1")[0]
    return dict(instant=t0, cluster=cluster, namespace=ns, service=svc[0], service_namespace=svc[1], pod_uid=pod[0], pod=pod[1],
                crash_workload=crash[0], crash_namespace=crash[1], crash_cluster=crash[2], crash_from=int(crash_from), client_service=client[0],
                client_namespace=client[1], client_address=client[2], worker=worker[0], worker_namespace=worker[1])


def verify(P, out, si):
    """The requests decoded by the official classes, against the Parquet rows: the same points, one for one."""
    from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
    from collections import Counter
    seen, n_wire = Counter(), 0

    def av(v):
        return v.string_value if v.HasField("string_value") else v.int_value

    for points, body in frames(os.path.join(out, f"requests-{si:05d}.otlp")):
        req = ExportMetricsServiceRequest.FromString(body)
        got = 0
        for rm in req.resource_metrics:
            ra = {kv.key: av(kv.value) for kv in rm.resource.attributes}
            ident = (ra.get("k8s.cluster.name"), ra.get("k8s.namespace.name"), ra.get("k8s.node.name"), ra.get("k8s.node.uid"), ra.get("k8s.pod.name"),
                     ra.get("k8s.pod.uid"), ra.get("k8s.container.name"),
                     ra.get("k8s.deployment.name") or ra.get("k8s.cronjob.name") or ra.get("k8s.daemonset.name"), ra.get("k8s.deployment.uid"))
            for sm in rm.scope_metrics:
                for m in sm.metrics:
                    kind = m.WhichOneof("data")
                    data = getattr(m, kind)
                    temp, mono = getattr(data, "aggregation_temporality", 0), getattr(data, "is_monotonic", False)
                    for p in data.data_points:
                        pa_ = {kv.key: av(kv.value) for kv in p.attributes}
                        at = (pa_.get("network.io.direction") or pa_.get("disk.io.direction"), pa_.get("cpu.mode"), pa_.get("cpu.logical_number"),
                              pa_.get("system.device.name"), pa_.get("http.request.method"), pa_.get("http.route"), pa_.get("http.response.status_code"),
                              pa_.get("server.address"), pa_.get("messaging.destination.name"))
                        if kind in ("gauge", "sum"):
                            val = (p.as_int if p.HasField("as_int") else None, p.as_double if p.HasField("as_double") else None, None, None, None, None, None, None)
                        elif kind == "histogram":
                            assert list(p.explicit_bounds) == BOUNDS
                            val = (None, None, p.count, p.sum, tuple(p.bucket_counts), None, None, None)
                        else:
                            val = (None, None, p.count, p.sum, None, p.scale, p.positive.offset, tuple(p.positive.bucket_counts))
                        seen[(m.name, kind, temp, mono, p.time_unix_nano, p.start_time_unix_nano) + ident + at + val] += 1
                        got += 1
        assert got == points, (got, points)
        n_wire += got
    t = pq.read_table(os.path.join(out, f"points-{si:05d}.parquet")).to_pylist()
    rows = Counter()
    for r in t:
        rows[(r["metric"], r["kind"], r["temporality"], r["monotonic"], r["time_ns"], r["start_ns"], r["cluster"], r["namespace"],
              r["node"], r["node_uid"] if r["pod"] is None else None, r["pod"], r["pod_uid"], r["container"],
              r["workload"] if r["workload_kind"] else None, r["deployment_uid"], r["direction"], r["cpu_mode"], r["cpu_logical"], r["device"],
              r["method"], r["route"], r["status"], r["server_address"], r["destination"], r["value_int"], r["value_double"], r["count"], r["sum"],
              tuple(r["bucket_counts"]) if r["bucket_counts"] is not None else None, r["scale"], r["positive_offset"],
              tuple(r["positive_counts"]) if r["positive_counts"] is not None else None)] += 1
    wire = Counter({(k[0], "exponential_histogram" if k[1] == "exponential_histogram" else k[1]) + k[2:]: v for k, v in seen.items()})
    only_wire, only_rows = wire - rows, rows - wire
    print(json.dumps(dict(shard=si, points_in_requests=n_wire, rows=len(t), same=not only_wire and not only_rows,
                          only_in_requests=len(only_wire), only_in_rows=len(only_rows))))
    for name, side in (("requests", only_wire), ("rows", only_rows)):
        for k in list(side)[:3]:
            print(name, k)
    sys.exit(0 if not only_wire and not only_rows else 1)


if __name__ == "__main__":
    main()
