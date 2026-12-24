"""Stop, start and ask each engine, set up by its SearchBench adapter.

An engine here is what the publisher's adapter makes of it: stop and start are
the adapter's own ./stop and ./start (run in the adapter's directory with the
environment env.sh exports), and a request goes to the endpoint the adapter's
./query uses, with the settings it sends. The request is sent from this process
so that the answer can be read and the time is the asker's, as it is for the
other systems of the hard corpus.

Every ask() returns (rows, extra): rows in the oracle's shape ([[n]] for a
count, [[name, n], ...], [[microseconds, span], ...]) and extra, the engine's
own account of the request where it gives one at once.

extra["read_seconds"] is the request's time: from its sending until the reply's
body had been read whole, before the reply is decoded. Nothing else is inside
it: OpenSearch's counters are read before and after, and DuckDB's worker's
account of the request, which it makes up after the answer is sent, is waited
for after the clock has stopped. (The first records of the sixteen timed the
whole of ask(), which for OpenSearch held two reads of the node's stats and for
DuckDB the worker's reading of its HTTP log.)
"""
import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import ops
from scale_query_adapters import elastic   # ops.py put its directory on the path

SB = os.environ.get("SEARCHBENCH_DIR", "")


class Refused(Exception):
    """The engine answered, and what it answered cannot be counted as an answer."""


def _adapter(directory, script, timeout=900):
    done = subprocess.run([f"./{script}"], cwd=os.path.join(SB, directory), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
    if done.returncode:
        raise RuntimeError(f"{directory}/{script} failed ({done.returncode}): {done.stdout[-2000:]}")
    return done.stdout


def _http(url, body, deadline, headers=None):
    request = urllib.request.Request(url, data=body, headers=headers or {}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=deadline) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise Refused(f"HTTP {error.code}: {error.read()[:600].decode(errors='replace')}") from None


def docker(*args, timeout=300):
    done = subprocess.run(["docker", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, timeout=timeout)
    if done.returncode:
        raise RuntimeError(f"docker {' '.join(args)} failed ({done.returncode}): {done.stdout[-2000:]}")
    return done.stdout


def _container_cpu(container):
    """CPU seconds a container has used, from its cgroup (None when it cannot be read)."""
    try:
        ident = subprocess.run(["docker", "inspect", "-f", "{{.Id}}", container], capture_output=True,
                               text=True, timeout=10).stdout.strip()
        for path in (f"/sys/fs/cgroup/system.slice/docker-{ident}.scope/cpu.stat",
                     f"/sys/fs/cgroup/docker/{ident}/cpu.stat"):
            if os.path.exists(path):
                with open(path) as stat:
                    for line in stat:
                        if line.startswith("usage_usec"):
                            return int(line.split()[1]) / 1e6
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


class ClickHouse:
    name = "clickhouse"
    directory = "clickhouse"
    # What clickhouse/query sends with every request, and the published runs'
    # CH_QUERY_SETTINGS="--max_threads=32".
    settings = {
        "enable_full_text_index": 1, "use_query_cache": 0, "use_query_condition_cache": 0,
        "use_text_index_tokens_cache": 0, "use_text_index_negative_tokens_cache": 0,
        "use_text_index_pattern_bypass_cache": 0, "use_text_index_postings_cache": 0,
        "use_statistics": 0, "use_statistics_for_part_pruning": 0,
        "use_statistics_for_min_max_aggregation": 0, "max_threads": 32,
    }

    def __init__(self):
        self.container = os.environ.get("CH_CONTAINER", "searchbench-clickhouse")
        self.url = f"http://127.0.0.1:{os.environ.get('CH_HTTP_PORT', '8123')}/"
        self.asked = []

    def stop(self):
        _adapter(self.directory, "stop")

    def start(self):
        _adapter(self.directory, "start")

    def _post(self, sql, deadline, query_id=None, **settings):
        params = dict(settings, default_format="JSONCompact", output_format_json_quote_64bit_integers=0)
        if query_id:
            params["query_id"] = query_id
        raw = _http(self.url + "?" + urllib.parse.urlencode(params), sql.encode(), deadline)
        return json.loads(raw)["data"] if raw.strip() else []

    def ask(self, name, deadline):
        query_id = str(uuid.uuid4())
        self.asked.append(query_id)
        # What _post sends, with the clock stopped when the reply has been read and before it is decoded.
        params = dict(self.settings, default_format="JSONCompact", output_format_json_quote_64bit_integers=0,
                      query_id=query_id)
        url, body = self.url + "?" + urllib.parse.urlencode(params), ops.clickhouse(name).encode()
        sent = time.perf_counter()
        raw = _http(url, body, deadline)
        read = time.perf_counter() - sent
        rows = json.loads(raw)["data"] if raw.strip() else []
        return [list(row) for row in rows], {"query_id": query_id, "read_seconds": read}

    def account(self, query_ids):
        """S3 GETs, bytes read from S3 and CPU of finished requests, from system.query_log."""
        if not query_ids:
            return {}
        self._post("SYSTEM FLUSH LOGS", 120)
        listed = ", ".join(f"'{q}'" for q in query_ids)
        rows = self._post(
            "SELECT query_id, ProfileEvents['S3GetObject'], ProfileEvents['ReadBufferFromS3Bytes'],"
            " ProfileEvents['OSCPUVirtualTimeMicroseconds'], query_duration_ms FROM system.query_log"
            f" WHERE type = 'QueryFinish' AND query_id IN ({listed})", 120)
        return {row[0]: {"gets": int(row[1]), "bytes": int(row[2]), "engine_cpu_seconds": int(row[3]) / 1e6,
                         "engine_ms": int(row[4])} for row in rows}

    def cpu(self):
        return _container_cpu(self.container)

    def describe(self):
        version = self._post("SELECT version(), timezone()", 30)[0]
        parts = self._post("SELECT count(), sum(rows), sum(bytes_on_disk) FROM system.parts"
                           " WHERE active AND database = 'default' AND table = 'otel_logs'", 60)[0]
        return {"version": version[0], "server_timezone": version[1], "image": os.environ.get("CH_IMAGE"),
                "units": {"count": int(parts[0]), "unit": "parts"}, "rows": int(parts[1] or 0),
                "live_bytes": int(parts[2] or 0), "settings": self.settings}


class DuckDB:
    name = "duckdb"
    directory = "duckdb-parquet"

    def __init__(self):
        self.state = os.environ["DUCKDB_STATE_DIR"]
        self.config = None

    def _rpc(self, message, deadline):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(deadline)
            sock.connect(os.path.join(self.state, "worker.sock"))
            sock.sendall((json.dumps(message) + "\n").encode())
            with sock.makefile("r") as stream:
                for line in stream:
                    reply = json.loads(line)
                    if "error" in reply:
                        raise Refused(reply["error"])
                    yield reply

    def stop(self):
        _adapter(self.directory, "stop")
        self.config = None

    def start(self):
        _adapter(self.directory, "start")
        # The worker answers only a request that carries its own configuration.
        self.config = next(self._rpc({"command": "check"}, 10))["config"]

    def ask(self, name, deadline):
        # What _rpc sends, read to the end as bytes. The answer is the lines of rows; the last line is the
        # worker's account of the request, which it makes up after the answer is sent (with the HTTP log
        # on, by reading that log through). The clock stops when the last byte of the rows had been read.
        message = (json.dumps({"command": "query", "config": self.config, "sql": ops.duckdb(name)}) + "\n").encode()
        raw, marks = bytearray(), []
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(deadline)
            sent = time.perf_counter()
            sock.connect(os.path.join(self.state, "worker.sock"))
            sock.sendall(message)
            while True:
                data = sock.recv(1 << 20)
                if not data:
                    break
                raw += data
                marks.append((len(raw), time.perf_counter()))
        whole = time.perf_counter() - sent
        raw = bytes(raw)
        end = raw.rstrip(b"\n").rfind(b"\n") + 1
        read = next(at for size, at in marks if size >= end) - sent if end else whole
        rows, extra = [], {}
        for line in raw.decode().splitlines():
            if not line.strip():
                continue
            reply = json.loads(line)
            if "error" in reply:
                raise Refused(reply["error"])
            if "rows" in reply:
                rows.extend(reply["rows"])
            else:
                extra = reply
        if "elapsed" not in extra:
            raise Refused("the worker closed the connection before the end of the answer")
        account = {"engine_ms": extra["elapsed"] * 1000, "read_seconds": read}
        if "http_gets" in extra:
            account.update(gets=extra["http_gets"], bytes=extra["http_bytes"])
        return [list(row) for row in rows], account

    def account(self, query_ids):
        return {}

    def cpu(self):
        try:
            with open(os.path.join(self.state, "worker.lock")) as lock:
                pid = int(lock.read().strip())
            with open(f"/proc/{pid}/stat") as stat:
                fields = stat.read().rsplit(")", 1)[1].split()
            return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
        except (OSError, ValueError, IndexError):
            return None

    def describe(self):
        version = next(r for r in self._rpc({"command": "query", "config": self.config,
                                             "sql": "SELECT version()"}, 60) if "rows" in r)["rows"][0][0]
        size = next(self._rpc({"command": "data-size", "config": self.config}, 600))["size"]
        return {"version": version, "units": {"count": 1, "unit": "files"}, "live_bytes": int(size),
                "settings": {k: self.config[k] for k in ("threads", "memory_limit", "external_file_cache",
                                                         "metadata_cache", "sort_by", "sort_row_group_size")}}


class OpenSearch:
    name = "opensearch"
    directory = "opensearch"

    def __init__(self):
        self.container = os.environ.get("OS_CONTAINER", "searchbench-os")
        self.base = f"http://127.0.0.1:{os.environ.get('OS_PORT', '9200')}"
        self.index = os.environ.get("OS_INDEX", "otel_logs")

    def stop(self):
        _adapter(self.directory, "stop")

    def start(self):
        # ./start empties the searchable-snapshot file cache while the node is
        # down (OS_FILE_CACHE_WIPE, on by default) and waits for green.
        _adapter(self.directory, "start")

    def _get(self, path, deadline=60):
        with urllib.request.urlopen(self.base + path, timeout=deadline) as response:
            return json.loads(response.read())

    def counters(self):
        """S3 GETs of the snapshot repository and bytes fetched into the file cache, so far."""
        node = next(iter(self._get("/_nodes/_local/stats")["nodes"].values()))
        gets = sum((r.get("request_success_total") or {}).get("GetObject", 0) for r in node.get("repositories") or [])
        return gets, (node.get("aggregate_file_cache") or {}).get("used_in_bytes", 0)

    def ask(self, name, deadline):
        body = json.dumps(ops.opensearch(name)).encode()
        before = self.counters()   # two reads of the node's stats, outside the request's time
        sent = time.perf_counter()
        raw = _http(f"{self.base}/{self.index}/_search?request_cache=false&allow_partial_search_results=false",
                    body, deadline, {"Content-Type": "application/json"})
        read = time.perf_counter() - sent
        after = self.counters()
        reply = json.loads(raw)
        shards = reply["_shards"]
        if reply.get("timed_out") or shards["failed"] or shards["successful"] != shards["total"]:
            raise Refused(f"partial answer: {shards}")
        if name == "distinct_tenants":
            found = reply["aggregations"]["tenants"]
            if found["sum_other_doc_count"]:
                raise Refused("more tenants than were listed")
            rows = [[len(found["buckets"])]]
        elif name == "top_services":
            found = reply["aggregations"]["services"]
            if found["doc_count_error_upper_bound"]:
                raise Refused("the service counts are not exact")
            rows = [[b["key"], b["doc_count"]] for b in found["buckets"]]
        else:
            total = reply["hits"]["total"]
            if total["relation"] != "eq":
                raise Refused("the count is a lower bound")
            rows = [[total["value"]]]
        return rows, {"gets": after[0] - before[0], "bytes": after[1] - before[1], "engine_ms": reply["took"],
                      "read_seconds": read}

    def account(self, query_ids):
        return {}

    def cpu(self):
        return _container_cpu(self.container)

    def describe(self):
        root = self._get("/")
        segments = self._get(f"/_cat/segments/{self.index}?format=json&h=shard,prirep,segment,searchable")
        size = sum(int(i["ss"]) for i in self._get("/_cat/indices?bytes=b&h=index,ss&format=json")
                   if not i["index"].startswith("."))
        settings = self._get(f"/{self.index}/_settings")
        store = next(iter(settings.values()))["settings"]["index"].get("store", {})
        live = [s for s in segments if s["prirep"] == "p" and str(s["searchable"]) == "true"]
        return {"version": root["version"]["number"], "units": {"count": len(live), "unit": "segments"},
                "shards": len({s["shard"] for s in live}), "live_bytes": size, "store": store}


class Loki:
    """Grafana Loki in one process, started by hard/loki.sh from the official
    image with hard/loki/loki.yaml: its chunks and its index in S3. stop and
    start are the container's (docker stop sends SIGTERM and waits for Loki to
    shut down). The container keeps its local directory, and in it Loki keeps a
    copy of every index file it has fetched from S3 (tsdb_shipper.cache_location):
    start empties that copy while Loki is down, as OpenSearch's adapter empties
    its file cache, so a cold request reads what it needs of the index from S3
    as it reads its chunks. Ready is GET /ready answering 200."""
    name = "loki"

    def __init__(self):
        self.container = os.environ.get("LOKI_CONTAINER", "trials-loki")
        self.base = os.environ.get("LOKI_URL", "http://127.0.0.1:3100")
        # The host's path of tsdb_shipper.cache_location. Unset, nothing is emptied.
        self.index_cache = os.environ.get("LOKI_INDEX_CACHE")

    def stop(self):
        docker("stop", "-t", "180", self.container)

    def _empty_index_cache(self):
        if not self.index_cache:
            return
        if os.path.basename(os.path.normpath(self.index_cache)) != "tsdb-cache":
            raise RuntimeError(f"LOKI_INDEX_CACHE is not a tsdb-cache directory: {self.index_cache}")
        if docker("inspect", "-f", "{{.State.Running}}", self.container).strip() != "false":
            return   # a running Loki has these files open: they are emptied only while it is down
        for entry in os.scandir(self.index_cache):
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.unlink(entry.path)

    def start(self):
        self._empty_index_cache()
        docker("start", self.container)
        until = time.monotonic() + 600
        while time.monotonic() < until:
            try:
                with urllib.request.urlopen(self.base + "/ready", timeout=5) as response:
                    if response.status == 200:
                        return
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(0.25)
        raise RuntimeError("Loki was not ready within 600 s")

    def query(self, form, deadline):
        """One request of a LogQL form ({"path", "params"}): the reply as read, and the seconds until it was."""
        body = urllib.parse.urlencode(form["params"]).encode()
        sent = time.perf_counter()
        raw = _http(self.base + form["path"], body, deadline, {"Content-Type": "application/x-www-form-urlencoded"})
        return raw, time.perf_counter() - sent

    @staticmethod
    def said(reply):
        """Loki's own account of a request, from the statistics it returns with the answer."""
        stats = reply["data"].get("stats") or {}
        summary, chunk = stats.get("summary") or {}, ((stats.get("querier") or {}).get("store") or {}).get("chunk") or {}
        store = (stats.get("querier") or {}).get("store") or {}
        return {"engine_ms": (summary.get("execTime") or 0) * 1000, "lines_read": summary.get("totalLinesProcessed"),
                "bytes_read_uncompressed": summary.get("totalBytesProcessed"),
                "gets": store.get("totalChunksDownloaded"), "bytes": chunk.get("compressedBytes")}

    def ask(self, name, deadline):
        raw, read = self.query(ops.loki(name), deadline)
        reply = json.loads(raw)
        if reply.get("status") != "success":
            raise Refused(str(reply)[:600])
        result = reply["data"]["result"]
        if name == "top_services":
            rows = sorted(([r["metric"].get("service_name", ""), int(r["value"][1])] for r in result),
                          key=lambda row: (-row[1], row[0]))[:20]
        else:
            if len(result) > 1:
                raise Refused(f"{len(result)} values where one was asked for")
            # No value at all is how Loki answers a count of nothing.
            rows = [[int(result[0]["value"][1]) if result else 0]]
        return rows, {**self.said(reply), "read_seconds": read}

    def account(self, query_ids):
        return {}

    def cpu(self):
        return _container_cpu(self.container)

    def _get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=60) as response:
            return response.read().decode()

    def describe(self):
        build = json.loads(self._get("/loki/api/v1/status/buildinfo"))
        image = subprocess.run(["docker", "inspect", "-f", "{{.Config.Image}} {{.Image}} {{.HostConfig.Memory}}",
                                self.container], capture_output=True, text=True, timeout=10).stdout.split()
        out = {"version": build.get("version"), "revision": build.get("revision"), "go": build.get("goVersion"),
               "image_pulled": image[0] if image else None, "image": image[1] if len(image) > 1 else None,
               "memory_limit": int(image[2]) if len(image) > 2 else None, "licence": "AGPL-3.0-only"}
        stored = os.environ.get("LOKI_STORED")   # what loki.sh listed under the run's prefix after the load
        if stored and os.path.exists(stored):
            with open(stored) as f:
                listed = json.load(f)
            out.update(units={"count": listed["chunks"], "unit": "chunks"}, live_bytes=listed["bytes"])
        return out


class Quickwit:
    """Open-source Quickwit 0.9.3 as hard/quickwit.py set it up and loaded it: a
    searcher and a metastore in one container, the index on S3, the searcher's
    caches of fast fields, partial requests and predicates off. stop and start
    are the container's. Ready is the node's own word and no search: /health/readyz
    answers, the cluster lists this start of the node as a ready searcher, and
    its log says that this start was added to the pool of searchers. (A search
    before the first request would leave that request less to read.) A request
    goes to the Elasticsearch-compatible API, in the forms of
    bench/hippodrome_stress/scale_query_adapters.py (elastic), which also reads
    the answers. GETs and bytes are the differences of the node's own counters,
    read before and after the request and outside its time."""
    name = "quickwit"
    url = "http://127.0.0.1:7280"
    COUNTERS = {"quickwit_storage_object_storage_gets_total": "gets",
                "quickwit_storage_object_storage_download_num_bytes": "bytes"}

    def __init__(self, container=None):
        self.container = container or os.environ.get("QW_CONTAINER", "trials-qw")

    def get(self, path, deadline=60):
        with urllib.request.urlopen(self.url + path, timeout=deadline) as response:
            return response.read().decode()

    def post(self, path, body, deadline):
        return json.loads(_http(self.url + path, json.dumps(body).encode(), deadline, {"Content-Type": "application/json"}))

    def stop(self):
        docker("stop", "-t", "60", self.container)

    @staticmethod
    def ready_searcher(cluster):
        """(node, start) of the ready searcher the cluster lists, or None."""
        ready = {(n["node_id"], n["generation_id"]) for n in cluster["ready_nodes"]}
        for state in cluster["chitchat_state_snapshot"]["node_states"]:
            node = (state["chitchat_id"]["node_id"], state["chitchat_id"]["generation_id"])
            said = state.get("key_values", {})
            if (node in ready and said.get("readiness", {}).get("value") == "READY"
                    and "searcher" in said.get("enabled_services", {}).get("value", "").split(",")):
                return node
        return None

    @staticmethod
    def in_searcher_pool(node, log):
        plain = re.sub(r"\x1b\[[0-9;]*m", "", log)
        this_start = re.compile(r"\bgeneration_id=" + str(int(node[1])) + r"\b")
        return any(f"adding node `{node[0]}` to searcher pool" in line and this_start.search(line)
                   for line in plain.splitlines())

    def start(self):
        docker("start", self.container)
        since = docker("inspect", "-f", "{{.State.StartedAt}}", self.container).strip()
        until = time.monotonic() + 150
        while time.monotonic() < until:
            try:
                self.get("/health/readyz", 10)
                node = self.ready_searcher(json.loads(self.get("/api/v1/cluster", 10)))
                if node and self.in_searcher_pool(node, docker("logs", "--since", since, self.container)):
                    return
            except (OSError, ValueError):
                pass
            time.sleep(0.4)
        raise RuntimeError("Quickwit was not ready within 150 s")

    def counters(self):
        out = {}
        for line in self.get("/metrics").splitlines():
            key = self.COUNTERS.get(line.partition("{")[0].partition(" ")[0])
            if key:
                out[key] = out.get(key, 0) + int(float(line.rsplit(" ", 1)[1]))
        return out

    def merges_running(self):
        return sum(float(line.rsplit(" ", 1)[1]) for line in self.get("/metrics").splitlines()
                   if line.startswith("quickwit_indexing_ongoing_merge_operations"))

    def published_splits(self):
        listed = json.loads(self.get("/api/v1/indexes/otel_logs/splits?split_states=Published&limit=1000000"))
        if listed["size"] != len(listed["splits"]) or any(s["split_state"] != "Published" for s in listed["splits"]):
            raise RuntimeError("the listing of the published splits is not whole")
        return listed

    def ask(self, name, deadline):
        until, spent = time.perf_counter() + deadline, []

        def post(path, body):
            data = json.dumps(body).encode()
            remaining = until - time.perf_counter()
            if remaining <= 0:
                raise TimeoutError("the operation's time is over")
            sent = time.perf_counter()
            try:
                raw = _http(self.url + path, data, remaining, {"Content-Type": "application/json"})
            except Refused as said:
                if str(said).startswith(("HTTP 408", "HTTP 504")):   # out of time by a limit of Quickwit's own
                    raise TimeoutError(str(said)) from None
                raise
            spent.append(time.perf_counter() - sent)   # latest_25 takes two requests, and both are counted
            return json.loads(raw)

        before = self.counters()
        try:
            rows = elastic(name, post)
        except ValueError as said:   # a partial or approximate answer, or one that is not JSON
            raise Refused(str(said)[:800]) from None
        after = self.counters()
        return rows, {"read_seconds": sum(spent), "calls": len(spent),
                      **{key: after[key] - before.get(key, 0) for key in after}}

    def account(self, query_ids):
        return {}

    def cpu(self):
        return _container_cpu(self.container)

    def describe(self):
        build = json.loads(self.get("/api/v1/version"))["build"]
        image, pulled, memory = docker("inspect", "-f", "{{.Image}} {{.Config.Image}} {{.HostConfig.Memory}}", self.container).split()
        config = json.loads(self.get("/api/v1/indexes/otel_logs"))["index_config"]
        indexing = config["indexing_settings"]
        stamp = next(f for f in config["doc_mapping"]["field_mappings"] if f["name"] == "Timestamp")
        listed = self.published_splits()["splits"]
        return {"version": build["version"], "commit": build["commit_hash"], "image": image, "image_pulled": pulled,
                "memory_limit": int(memory), "licence": "Apache-2.0",
                "units": {"count": len(listed), "unit": "splits"},
                "live_bytes": sum(s["footer_offsets"]["end"] for s in listed),
                "settings": {**config["ingest_settings"], "split_num_docs_target": indexing["split_num_docs_target"],
                             "merge_policy": indexing["merge_policy"]["type"],
                             "commit_timeout_secs": indexing["commit_timeout_secs"],
                             "timestamp_fast_precision": stamp["fast_precision"]}}


def engine(name):
    return {"clickhouse": ClickHouse, "duckdb": DuckDB, "opensearch": OpenSearch, "loki": Loki,
            "quickwit": Quickwit}[name]()
