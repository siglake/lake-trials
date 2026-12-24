#!/usr/bin/env python3
"""Open-source Quickwit 0.9.3 set up and loaded for the hard corpus: the steps
load.sh takes from the other engines' SearchBench adapters.

    quickwit.py install   the image, SearchBench's loader, the node's and the index's configuration
    quickwit.py start     a new node with every service, ready, and the index made in it
    quickwit.py load      every file sent, every row searchable, the merges quiet; then the node that answers

load.sh calls them in that order with the environment of env.sh, which holds
every setting. trial.sh and shaped_trial.sh ask the node that `load` leaves.

SearchBench's adapter `datadog-byoc` (at commit 1c980fe) is the one its
publisher ran Datadog BYOC with, a fork of Quickwit; the published run set has
no column for Quickwit itself. Its loader (client/, Rust), its index
configuration (config/index_config.json) and its node configuration
(config/quickwit_s3.yaml) are used here, with the settings of that run
(env.sh). Its own ./install, ./start and ./load are not run, because of what
differs from them:

  * no clustering of documents: the node configuration's section
    docs_clustering is a key Quickwit 0.9.3 does not know and refuses to start
    with;
  * splits are built on the machine's disk. The published run built them in
    memory (QW_ENABLE_IN_MEMORY_INDEXING), which 0.9.3 has no setting for. That
    variable and the adapter's others that 0.9.3 does not read are not set
    (UNREAD below);
  * timestamps to the microsecond and not to the millisecond (patch 0004), so
    the loader is built from a checkout of this run's own;
  * a memory limit on the container, and 127.0.0.1 as its only address;
  * ready without a search. The adapter's ./start waits for ./check, which asks
    the index one, and a cold request after it finds less left to read.
    engines.py waits for the node's own word that its searcher is ready;
  * the corpus's files are sent one after another in arrival order, each by a
    loader of its own. The adapter gives all of its files to one loader (the
    published run had one file).

What `load` prints is what load.sh takes the times from: "[load] searchable"
when a count of the index gives every row, "[load] settled" when no merge has
run and the published splits have been the same for QW_QUIET_SECONDS, that wait
included. Both are counted from the start of `load`.
"""
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import engines  # noqa: E402

INDEX = "otel_logs"
PATCH = "0004-quickwit-adapter-microsecond-timestamps.patch"
THREADS, BATCH = 16, 2000
# What the adapter's ./start gives its container and the program of the 0.9.3 image does not hold the name of.
UNREAD = ("QW_ENABLE_IN_MEMORY_INDEXING", "QW_DISABLE_DOCS_CLUSTERING", "QW_DISABLE_TELEMETRY", "CP_ENABLE_REVERSE_CONNECTION")


def setting(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is not set: env.sh sets it")
    return value


def say(text):
    print(text, flush=True)


def save(name, value):
    with open(os.path.join(setting("TRIAL_DIR"), name), "w") as f:
        f.write(value if isinstance(value, str) else json.dumps(value, indent=1) + "\n")


def node_configuration(text):
    """SearchBench's config/quickwit_s3.yaml as this run uses it."""
    kept, marker, _ = text.partition("# Document clustering")
    if not marker or "\ndocs_clustering:" in kept or "\ndocs_clustering:" not in text:
        raise SystemExit("SearchBench's node configuration is not the one this was written against")
    for old, new in (("ingest_api:\n", f"ingest_api:\n  shard_throughput_limit: {setting('QW_SHARD_THROUGHPUT_LIMIT')}\n"),
                     ("max_queue_disk_usage: 64GiB", f"max_queue_disk_usage: {setting('QW_INGEST_QUEUE_DISK')}")):
        if kept.count(old) != 1:
            raise SystemExit(f"SearchBench's node configuration has no single {old.strip()!r}")
        kept = kept.replace(old, new)
    return kept.rstrip("\n") + "\n"


def index_configuration(mapping):
    """SearchBench's config/index_config.json as this run uses it."""
    precision = [f.get("fast_precision") for f in mapping["doc_mapping"]["field_mappings"] if f["name"] == "Timestamp"]
    if precision != ["microseconds"]:
        raise SystemExit(f"the index does not keep microseconds ({precision}): patch 0004 is not applied")
    mapping["ingest_settings"] = {"min_shards": int(setting("QW_MIN_SHARDS")), "validate_docs": False}
    mapping["indexing_settings"].update(
        commit_timeout_secs=int(setting("QW_COMMIT_TIMEOUT_SECS")), split_num_docs_target=int(setting("QW_SPLIT_NUM_DOCS")),
        merge_policy={"type": setting("QW_MERGE_POLICY")})
    return mapping


def loader():
    return os.path.join(setting("SEARCHBENCH_DIR"), "datadog-byoc", "client", "target", "release", "qw-parquet-ingest")


def install():
    image, checkout = setting("QW_IMAGE"), setting("SEARCHBENCH_DIR")
    engines.docker("pull", "--quiet", image, timeout=1800)
    if not os.path.isdir(checkout):
        subprocess.run(["bash", os.path.join(HERE, "..", "searchbench", "fetch.sh"), checkout, PATCH], check=True)
    adapter = os.path.join(checkout, "datadog-byoc")
    if not os.access(loader(), os.X_OK):
        subprocess.run(["bash", os.path.join(adapter, "client", "build.sh")], check=True)
    # It was built in another system's image. That it runs on this one is seen from its answer to an argument it does not have.
    said = subprocess.run([loader(), "--runs-here"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
    if "unknown argument --runs-here" not in said:
        raise SystemExit(f"the loader does not run here: {said[-1000:]}")
    with open(os.path.join(adapter, "config", "quickwit_s3.yaml")) as f:
        save("node.yaml", node_configuration(f.read()))
    with open(os.path.join(adapter, "config", "index_config.json")) as f:
        save("index.json", index_configuration(json.load(f)))
    say(f"installed {image}")


def launch(services=None):
    """The node's container: with every service, or with those named."""
    region, data = setting("AWS_REGION"), setting("QW_DATA_DIR")
    environment = {
        "AWS_REGION": region, "AWS_DEFAULT_REGION": region, "QW_S3_ROOT": setting("QW_S3_ROOT"),
        "QW_LISTEN_ADDRESS": "127.0.0.1", "QW_DISABLE_DOCUMENT_VALIDATION": "true",
    }
    if services:
        environment["QW_ENABLED_SERVICES"] = services
    os.makedirs(data, exist_ok=True)
    os.chmod(data, 0o777)
    given = [part for name, value in environment.items() for part in ("-e", f"{name}={value}")]
    engines.docker(
        "run", "-d", "--name", setting("QW_CONTAINER"), "--network", "host", "--ulimit", "nofile=65535:65535",
        "--memory", setting("QW_MEMORY"), "--memory-swap", setting("QW_MEMORY"), *given, "-v", f"{data}:/quickwit/qwdata",
        "-v", f"{setting('TRIAL_DIR')}/node.yaml:/quickwit/config/quickwit.yaml:ro", setting("QW_IMAGE"), "run")


def ready(node):
    until = time.monotonic() + 180
    while time.monotonic() < until:
        try:
            node.get("/health/readyz", 3)
            return
        except OSError:
            time.sleep(1)
    raise SystemExit("Quickwit was not ready within 180 s")


def start():
    node = engines.Quickwit()
    launch()
    ready(node)
    with open(os.path.join(setting("TRIAL_DIR"), "index.json")) as f:
        # An index of an earlier load under this prefix is refused by Quickwit itself: a load takes a new label.
        made = node.post("/api/v1/indexes", json.load(f), 120)
    save("created.json", made)
    say(f"index made: {made['index_uid']}")


def splits(node, keep=False):
    """The published splits: one name for the set of them, how many, and the rows they hold."""
    listed = node.published_splits()
    if keep:
        save("published-splits.json", listed)
    ids = sorted(s["split_id"] for s in listed["splits"])
    return {"set": hashlib.sha256("\n".join(ids).encode()).hexdigest(), "splits": len(ids),
            "rows": sum(s["num_docs"] for s in listed["splits"])}


def load():
    node, quiet_wanted = engines.Quickwit(), int(setting("QW_QUIET_SECONDS"))
    parts = setting("SEARCHBENCH_DATA_DIR")
    with open(os.path.join(parts, "..", "oracle.json")) as f:
        rows = json.load(f)["rows"]
    count = lambda: node.post(f"/api/v1/{INDEX}/search", {"query": "*", "max_hits": 0}, 120)["num_hits"]  # noqa: E731
    if count() != 0:
        raise SystemExit("the index holds rows already: a load takes a new label")
    sent = 0
    for path in sorted(glob.glob(os.path.join(parts, "part_*.parquet"))):
        done = subprocess.run([loader(), "--url", node.url, "--index", INDEX, "--threads", str(THREADS), "--batch-size", str(BATCH),
                               "--file", path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        total = re.search(r"^Grand total: (\d+) docs in ", done.stdout, re.MULTILINE)
        if done.returncode or not total:
            raise SystemExit(f"the loader did not confirm {os.path.basename(path)} ({done.returncode}): {done.stdout[-2000:]}")
        sent += int(total[1])
        say(f"[load] sent {os.path.basename(path)}, {sent} rows so far")
    if sent != rows:
        raise SystemExit(f"{sent} rows were sent, the corpus has {rows}")
    until = time.monotonic() + 1800
    while (found := count()) != rows:
        if found > rows or time.monotonic() > until:
            raise SystemExit(f"{found} rows can be searched, {rows} were sent")
        time.sleep(3)
    say(f"[load] searchable rows={rows}")
    seen, quiet_since = None, time.monotonic()
    while True:
        now, state, merging = time.monotonic(), splits(node), node.merges_running()
        if state["rows"] != rows:
            raise SystemExit(f"the published splits hold {state['rows']} rows, expected {rows}")
        if merging or seen != state["set"]:
            quiet_since = now
        seen = state["set"]
        if not merging and now - quiet_since >= quiet_wanted:
            break
        time.sleep(3)
    say(f"[load] settled splits={state['splits']} quiet={now - quiet_since:.0f}")
    if splits(node, keep=True) != state:
        raise SystemExit("the published splits changed after they had settled")
    # The questions are answered by a fresh node with the searcher and the metastore alone, as the records' were.
    # The one that loaded is kept, stopped, under another name.
    name = setting("QW_CONTAINER")
    engines.docker("stop", "-t", "60", name)
    engines.docker("rename", name, name + "-load")
    launch(services="searcher,metastore")
    ready(node)
    say("[load] a searcher and a metastore answer from here on")


if __name__ == "__main__":
    steps = {"install": install, "start": start, "load": load}
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        raise SystemExit(__doc__)
    steps[sys.argv[1]]()
