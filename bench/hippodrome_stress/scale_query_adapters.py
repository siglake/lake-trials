"""Equivalent native queries and response normalization for the registered Lake Trials workload."""
from datetime import datetime, timezone
from scale_query_contract import COUNTS, MAX_SERVICES, MAX_TENANTS

SEARCH = "/api/v1/_elastic/otel_logs/_search"


def micros(value):
    if isinstance(value, int):
        return value
    when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    end = when - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return end.days * 86_400_000_000 + end.seconds * 1_000_000 + end.microseconds


def siglake_query(name):
    if name == "distinct_tenants":
        return 'SELECT count(DISTINCT "ScopeName") AS n FROM hippo'
    if name == "top_services":
        return 'SELECT "ServiceName" AS svc, count(*) AS n FROM hippo GROUP BY "ServiceName" ORDER BY n DESC, svc ASC LIMIT 20'
    if name == "latest_25":
        return 'SELECT "Timestamp" AS ts, "SpanId" AS span FROM hippo ORDER BY "Timestamp" DESC, "SpanId" ASC LIMIT 25'
    clauses = []
    for op, *values in COUNTS[name]:
        if op in ("term", "phrase"):
            func = "word_terms" if op == "term" else "word_phrase"
            clauses.append(f"""{func}("Body", '{values[0]}')""")
        elif op == "equal":
            clauses.append(f""""{values[0]}" = '{values[1]}'""")
        else:
            lo, hi = [v.strftime("%Y-%m-%d %H:%M:%S") for v in values]
            clauses.append(f""""Timestamp" >= TIMESTAMP '{lo}' AND "Timestamp" < TIMESTAMP '{hi}'""")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    return "SELECT count(*) AS n FROM hippo" + where


def siglake(name, post):
    result = post("/api/v1/sql", {"query": siglake_query(name), "exact": True, "default_order": False})
    if result.get("error") or result.get("partial") or result.get("truncated"):
        raise ValueError(str(result)[:1000])
    rows = result["rows"]
    if name == "latest_25":
        return [[micros(row["ts"]), row["span"]] for row in rows]
    if name == "top_services":
        return [[row["svc"], row["n"]] for row in rows]
    return [[row["n"]] for row in rows]


def elastic_filter(clauses):
    filters = []
    for op, *values in clauses:
        if op in ("term", "phrase"):
            key = "match" if op == "term" else "match_phrase"
            filters.append({key: {"Body": values[0]}})
        elif op == "equal":
            filters.append({"term": {values[0]: values[1]}})
        else:
            lo, hi = [int(x.timestamp()) * 1_000_000 for x in values]
            filters.append({"range": {"Timestamp": {"gte": lo, "lt": hi}}})
    if not filters:
        return {"match_all": {}}
    return filters[0] if len(filters) == 1 else {"bool": {"filter": filters}}


def total(response):
    value = response["hits"]["total"]
    if value["relation"] != "eq":
        raise ValueError("Incomplete hit count")
    return value["value"]


def elastic(name, post):
    def search(body, endpoint=SEARCH):
        value = post(endpoint, body)
        if value.get("timed_out") or value.get("error") or value.get("_shards", {}).get("failed", 0):
            raise ValueError(str(value)[:1000])
        return value

    if name in COUNTS:
        return [[total(search({"size": 0, "track_total_hits": True, "query": elastic_filter(COUNTS[name])}))]]
    if name in ("top_services", "distinct_tenants"):
        field, bound = ("ServiceName", MAX_SERVICES) if name == "top_services" else ("ScopeName", MAX_TENANTS)
        # Validate complete enumeration. Global top-k on per-split truncated histograms is not exact.
        agg = search({"size": 0, "aggs": {"v": {"terms": {"field": field, "order": {"_key": "asc"}, "size": bound}}}})["aggregations"]["v"]
        if agg["sum_other_doc_count"] or agg.get("doc_count_error_upper_bound", 0):
            raise ValueError("Truncated or approximate term histogram")
        buckets = agg["buckets"]
        if len({b["key"] for b in buckets}) != len(buckets):
            raise ValueError("Duplicate term bucket")
        if name == "distinct_tenants":
            return [[len(buckets)]]
        ranks = sorted(buckets, key=lambda x: (-x["doc_count"], x["key"]))[:20]
        return [[b["key"], b["doc_count"]] for b in ranks]
    if name != "latest_25":
        raise ValueError(name)
    source = ["Timestamp", "SpanId"]
    result = search({"size": 25, "track_total_hits": True, "sort": [{"Timestamp": "desc"}], "_source": source})
    hits = result["hits"]["hits"]
    if not hits:
        return []
    cutoff = hits[-1]["_source"]["Timestamp"]
    query = {"size": 1000, "track_total_hits": True, "sort": [{"_doc": "asc"}],
             "_source": source, "query": {"range": {"Timestamp": {"gte": cutoff}}}}
    page = search(query, SEARCH + "?scroll=2m")
    expected = total(page)
    pairs = []
    while True:
        for hit in page["hits"]["hits"]:
            pairs.append((micros(hit["_source"]["Timestamp"]), hit["_source"]["SpanId"]))
        if len(pairs) >= expected:
            break
        if not page["hits"]["hits"]:
            raise ValueError("Incomplete timestamp ties")
        page = search({"scroll": "2m", "scroll_id": page["_scroll_id"]}, "/api/v1/_elastic/_search/scroll")
    if len(pairs) != expected or len(set(pairs)) != expected:
        raise ValueError("Duplicate or missing latest event")
    return [list(pair) for pair in sorted(pairs, key=lambda x: (-x[0], x[1]))[:25]]
