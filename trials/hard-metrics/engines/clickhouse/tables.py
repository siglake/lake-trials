#!/usr/bin/env python3
"""tables.py: the metric tables of the OpenTelemetry Collector's ClickHouse exporter, made in a running ClickHouse.

    tables.py [--url http://127.0.0.1:8123] [--tag v0.167.0] [--database default] [--policy s3_main] [--keep FILE]

The DDL is the exporter's own, fetched from its repository at the tag
(exporter/clickhouseexporter/internal/sqltemplates/metrics_*_table.sql) and
filled in as the exporter fills it in with its defaults: the database, the
table's default name, no cluster, the engine MergeTree(), no TTL. One setting
is added: storage_policy, which says what disk the table is on. The exporter
is then run with create_schema: false and finds its tables there.
"""
import argparse
import hashlib
import json
import urllib.request

KINDS = {"gauge": "gauge", "sum": "sum", "summary": "summary", "histogram": "histogram", "exp_histogram": "exponential_histogram"}
RAW = "https://raw.githubusercontent.com/open-telemetry/opentelemetry-collector-contrib/{tag}/exporter/clickhouseexporter/internal/sqltemplates/metrics_{kind}_table.sql"
SETTINGS = "SETTINGS index_granularity=8192, ttl_only_drop_parts = 1"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8123")
    ap.add_argument("--tag", default="v0.167.0")
    ap.add_argument("--database", default="default")
    ap.add_argument("--policy", default="s3_main")
    ap.add_argument("--keep", help="write what was fetched and what was run here, as JSON")
    args = ap.parse_args()
    kept = {}
    for kind, name in KINDS.items():
        url = RAW.format(tag=args.tag, kind=kind)
        template = urllib.request.urlopen(urllib.request.Request(url, headers={"user-agent": "tables.py"}), timeout=60).read().decode()
        assert template.count("%s") == 5 and template.count(SETTINGS) == 1, f"{url} is not the template this was written for"
        ddl = template
        for value in (args.database, f"otel_metrics_{name}", "", "MergeTree()", ""):   # as fmt.Sprintf fills it: database, table, cluster, engine, TTL
            ddl = ddl.replace("%s", value, 1)
        ddl = ddl.replace(SETTINGS, f"{SETTINGS}, storage_policy = '{args.policy}'")
        urllib.request.urlopen(urllib.request.Request(args.url + "/", data=ddl.encode(), method="POST"), timeout=120).read()
        kept[f"otel_metrics_{name}"] = dict(template=url, template_sha256=hashlib.sha256(template.encode()).hexdigest(), ddl=ddl)
        print(f"otel_metrics_{name}: made from {url}")
    if args.keep:
        with open(args.keep, "w") as f:
            json.dump(kept, f, indent=1)


if __name__ == "__main__":
    main()
