"""Frozen query definitions for the 90-day Lake Trials log workload."""
from datetime import datetime, timedelta, timezone
import hashlib
import json

BASE = datetime(2025, 9, 23, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
DAY = 24 * HOUR
START = BASE + 7 * DAY + 12 * HOUR
END = BASE + 89 * DAY
TERM = lambda value: ("term", value)
PHRASE = lambda value: ("phrase", value)
HOT = ("equal", "ScopeName", "tenant-0000")

# Windows are half open and UTC. The two hour queries use the same time of day.
COUNTS = {
    "all_rows": (),
    "scattered_word": (TERM("zxscatter"),),
    "clustered_word": (TERM("zxburst"),),
    "exact_phrase": (PHRASE("zxamber zxriver"),),
    "hot_tenant_scattered": (HOT, TERM("zxscatter")),
    "archived_hour": (("window", START, START + HOUR),),
    "recent_hour": (("window", END + 12 * HOUR, END + 13 * HOUR),),
    "archived_tenant_day": (HOT, ("window", BASE + 7 * DAY, BASE + 8 * DAY)),
    "recent_tenant_day": (HOT, ("window", END, END + DAY)),
    "historical_backfill": (TERM("zxbackfill"), ("window", BASE, BASE + 45 * DAY)),
    "last_day_phrase": (PHRASE("zxamber zxriver"), ("window", END, END + DAY)),
    "long_document_tail": (TERM("zxtailword"),),
    "absent_word": (TERM("zxunobservedlattice"),),
}
QUERIES = [*COUNTS, "distinct_tenants", "top_services", "latest_25"]
MAX_SERVICES = 36_865
MAX_TENANTS = 4096


def window_text(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def definitions():
    return {
        "version": 1, "signal": "logs", "window": [window_text(BASE), window_text(BASE + 90 * DAY)],
        "counts": COUNTS,
        "distinct_tenants": "Exact count of distinct ScopeName",
        "top_services": "Exact top 20 ServiceName ordered by count DESC then ServiceName ASC",
        "latest_25": "Latest 25 Timestamp in microseconds DESC then SpanId lexically ASC",
        "tenant_cap": MAX_TENANTS, "service_cap": MAX_SERVICES,
        "negative_word": "zxunobservedlattice",
    }


def contract_hash():
    raw = json.dumps(definitions(), default=window_text, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()
