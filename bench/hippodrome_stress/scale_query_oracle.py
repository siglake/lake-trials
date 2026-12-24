"""Read finished Parquet, independently answer the registered predicates, and merge disjoint shards."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import duckdb
from scale_query_contract import COUNTS, MAX_SERVICES, MAX_TENANTS, contract_hash


def predicates(clauses):
    expressions = []
    for op, *args in clauses:
        if op in ("term", "phrase"):
            # Registered probe words are lowercase ASCII and never contain regex metacharacters.
            # Boundaries exclude letters and digits. Match the full stored body, including long tails.
            words = args[0].split()
            pattern = "(^|[^[:alnum:]])" + "[^[:alnum:]]+".join(words) + "($|[^[:alnum:]])"
            expressions.append("regexp_matches(Body, '" + pattern + "', 'i')")
        elif op == "equal":
            field, value = args
            expressions.append(f"{field} = '{value}'")
        elif op == "window":
            begin, end = [int(dt.timestamp()) * 1_000_000 for dt in args]
            expressions.append(f"(epoch_us(Timestamp) >= {begin} AND epoch_us(Timestamp) < {end})")
        else:
            raise ValueError(op)
    return " AND ".join(expressions) or "TRUE"


def shard_oracle(parquet, *, file_sha256=None, threads=1):
    parquet = Path(parquet)
    if file_sha256 is None:
        with parquet.open("rb") as f:
            file_sha256 = hashlib.file_digest(f, "sha256").hexdigest()
    with duckdb.connect(config={"threads": threads}) as db:
        db.read_parquet(str(parquet)).create_view("logs")
        fields = [f"count(*) FILTER (WHERE {predicates(clauses)})" for clauses in COUNTS.values()]
        row = db.sql("SELECT " + ", ".join(fields) + ", min(SpanId), max(SpanId) FROM logs").fetchone()
        counts = dict(zip(COUNTS, row))
        services = dict(db.sql("SELECT ServiceName, count(*) FROM logs GROUP BY ServiceName").fetchall())
        tenants = [name for name, in db.sql("SELECT DISTINCT ScopeName FROM logs ORDER BY ScopeName").fetchall()]
        latest = db.sql("SELECT epoch_us(Timestamp), SpanId FROM logs ORDER BY Timestamp DESC, SpanId ASC LIMIT 25").fetchall()
    if not counts["all_rows"] or len(services) > MAX_SERVICES or len(tenants) > MAX_TENANTS:
        raise ValueError("Empty shard or population beyond registered caps")
    return {"contract_sha256": contract_hash(), "file_sha256": file_sha256, "counts": counts,
            "min_span_id": row[-2], "max_span_id": row[-1], "services": services,
            "tenants": tenants, "latest_25": [list(pair) for pair in latest]}


def merge(oracles, expected_rows, first_ordinal=0, *, expected_intervals=None):
    counts, services = Counter(), Counter()
    tenants, digests = set(), set()
    latest, intervals = [], []
    for oracle in oracles:
        if oracle["contract_sha256"] != contract_hash() or set(oracle["counts"]) != set(COUNTS):
            raise ValueError("Different query contract")
        digest = oracle["file_sha256"]
        if digest in digests or len(digest) != 64:
            raise ValueError("Duplicate or invalid shard digest")
        digests.add(digest)
        counts.update(oracle["counts"])
        if sum(oracle["services"].values()) != oracle["counts"]["all_rows"]:
            raise ValueError("Service histogram and row count differ")
        intervals.append((int(oracle["min_span_id"],16)-1,int(oracle["max_span_id"],16),oracle["counts"]["all_rows"]))
        tenants.update(oracle["tenants"])
        services.update(oracle["services"])
        latest = sorted(latest + oracle["latest_25"], key=lambda x: (-x[0], x[1]))[:25]
    bounds = sorted(intervals)
    if expected_intervals is not None:
        registered = sorted(expected_intervals)
        if [(a, b) for a, b, _ in bounds] != registered:
            raise ValueError("Shard ordinals differ from the registered holdout")
    stop = first_ordinal
    for start, end, n in bounds:
        if start < stop or (expected_intervals is None and start != stop) or end - start != n:
            raise ValueError(f"Gap, overlap or bad row count at {start}:{end} (expected {stop})")
        stop = end
    if counts["all_rows"] != expected_rows or len(services) > MAX_SERVICES or len(tenants) > MAX_TENANTS:
        raise ValueError("Total rows or capacity differs from registration")
    if counts["absent_word"] != 0:
        raise ValueError("Registered absent-word control occurs in the source")
    answers = {name: [[value]] for name, value in counts.items()}
    answers["latest_25"] = latest
    answers["distinct_tenants"] = [[len(tenants)]]
    answers["top_services"] = [[key, n] for key, n in sorted(services.items(), key=lambda x: (-x[1], x[0]))[:20]]
    return {"contract_sha256": contract_hash(), "rows": expected_rows, "shards": len(digests),
            "shard_digests_sha256": hashlib.sha256("\n".join(sorted(digests)).encode()).hexdigest(),
            "answers": answers}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    shard = commands.add_parser("shard")
    shard.add_argument("parquet", type=Path)
    shard.add_argument("--threads", type=int, default=1)
    rollup = commands.add_parser("merge")
    rollup.add_argument("receipts", type=Path, nargs="+")
    rollup.add_argument("--rows", required=True, type=int)
    rollup.add_argument("--first-ordinal", type=int, default=0)
    for command in (shard, rollup):
        command.add_argument("-o", "--output", type=Path, required=True)
    args = cli.parse_args()
    if args.action == "shard":
        result = shard_oracle(args.parquet, threads=args.threads)
    else:
        def records():
            for path in args.receipts:
                content = json.loads(path.read_bytes())
                yield content.get("query_oracle", content)
        result = merge(records(), args.rows, args.first_ordinal)
    with args.output.open("x") as out:
        json.dump(result, out, sort_keys=True, separators=(",", ":"))
        out.write("\n")


if __name__ == "__main__":
    main()
