"""Create restartable Lake Trials log shards and verify the immutable 90-day fixture."""

import argparse
import base64
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

SOURCE_SHA256 = "7489ed3eb8b2a012ade92d11f7bd785f5cc322393c4e0414dce843fec9fa06fc"
SOURCE_ROWS = 1_000_000_000
BASE_US = 1_758_585_600_000_000
DAYS = 90
DAY_US = 86_400_000_000
GROUP_ROWS = 131_072
FORMAT = "lake-trials-hard-logs-v1"
SEED = 20261210

# Sequential source rows give the fixture exactly ten complete passes over all physical
# records. Global arrival ordinals provide distinct identities in each pass. Hashes use
# the pinned DuckDB version. Event time and tenant/service churn are correlated with
# arrival time without making a delayed arrival occur before the start of this fixture.
OVERLAY_SQL = """
WITH ord AS (
  SELECT $start + row_number() OVER () - 1 AS i, Body AS original_body, TraceId AS original_trace
  FROM source_batch
), axes AS (
  SELECT *, hash(i::UBIGINT + $seed::UBIGINT) AS h,
         (i::HUGEINT * $days // $rows)::BIGINT AS arrival_day,
         ((i::HUGEINT * $days % $rows) * 86400000000 // $rows)::BIGINT AS phase
  FROM ord
), clocks AS (
  SELECT *,
    arrival_day * 86400000000 +
      CASE WHEN phase < 10800000000 THEN phase * 8 // 3
           WHEN phase < 75600000000 THEN 28800000000 + (phase - 10800000000) * 2 // 3
           ELSE 72000000000 + (phase - 75600000000) * 4 // 3 END AS arrival_us,
    i % 2048 = $seed % 2048 AS long_doc,
    ((i % 65536 >= 32768 AND i % 65536 < 33280) OR h % 2000 = 17) AS backfill,
    CASE WHEN h % 1000 < 500 THEN 0 WHEN h % 1000 < 780 THEN 1 + (h >> 10) % 15
         ELSE 16 + (h >> 10) % 4080 END AS tenant
  FROM axes
), events AS (
  SELECT *, CASE WHEN backfill THEN (86400000000 + ((h >> 8) % 3801600000000))::BIGINT
                 WHEN h % 100 < 3 THEN (60000000 + ((h >> 8) % 604800000000))::BIGINT
                 ELSE ((h >> 8) % 5000000)::BIGINT END AS lag_us
  FROM clocks
), calendar AS (
  SELECT *, arrival_us - (lag_us % (arrival_us + 1)) AS event_us
  FROM events
)
SELECT $base + event_us AS ts_us, lower(lpad(to_hex(i + 1), 16, '0')) AS span,
  CASE WHEN original_trace = '' OR i < $source_rows THEN original_trace
       ELSE md5(original_trace || '/' || cast(i // $source_rows AS VARCHAR)) END AS trace,
  'tenant-' || lpad(cast(tenant AS VARCHAR), 4, '0') AS scope,
  CASE WHEN (h >> 29) % 100 < 36 THEN 'svc-hot'
       WHEN (h >> 29) % 100 < 81 THEN 'svc-stable-' || lpad(cast((h >> 35) % 4096 AS VARCHAR),4,'0')
       ELSE 'svc-rotating-' || lpad(cast((event_us // 604800000000) * 1024 + (h >> 36) % 1024 AS VARCHAR),5,'0')
       END AS service,
  concat(CASE WHEN i % 8192 = $seed % 8192 THEN 'zxscatter ' ELSE '' END,
         CASE WHEN i % 65536 BETWEEN 901 AND 908 THEN 'zxburst ' ELSE '' END,
         CASE WHEN i % 521 = $seed % 521 THEN 'zxamber zxriver '
              WHEN i % 127 = $seed % 127 THEN 'zxamber zxgap zxriver ' ELSE '' END,
         CASE WHEN backfill THEN 'zxbackfill ' ELSE '' END,
         CASE WHEN i % 191 = 83 THEN 'deploy ' || cast(event_us // 604800000000 AS VARCHAR) || ' ' ELSE '' END,
         CASE WHEN long_doc THEN 'zxlongdoc ' || repeat('stage pipeline région petición latency ',32)
                            || lower(to_hex(h)) || ' zxtailword ' ELSE '' END,
         original_body) AS body
FROM calendar
"""


@dataclass(frozen=True)
class Config:
    rows: int = 10_000_000_000
    shard_rows: int = 10_000_000
    seed: int = SEED

    @property
    def shards(self):
        return (self.rows + self.shard_rows - 1) // self.shard_rows

    def bounds(self, shard):
        if self.rows <= 0 or self.rows > 100_000_000_000 or not 1 <= self.shard_rows <= 10_000_000:
            raise ValueError("Rows or shard size outside supported range")
        if not 0 <= shard < self.shards or not 0 <= self.seed < 2**31:
            raise ValueError("Invalid shard or seed")
        return shard * self.shard_rows, min(self.rows, (shard + 1) * self.shard_rows)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as src:
        while chunk := src.read(8 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def cohort_id(cfg):
    names = ("scale_corpus.py", "scale_query_oracle.py", "scale_query_contract.py")
    root = Path(__file__).resolve().parent
    return {"format": FORMAT, "parameters": asdict(cfg), "source_sha256": SOURCE_SHA256,
            "base_us": BASE_US, "days": DAYS, "group_rows": GROUP_ROWS,
            "software": {"duckdb": duckdb.__version__, "pyarrow": pa.__version__},
            "code_sha256": {n: digest(root / n) for n in names}}


def source_batches(src, start, stop):
    offsets = [0]
    for group in range(src.num_row_groups):
        offsets.append(offsets[-1] + src.metadata.row_group(group).num_rows)
    total = offsets[-1]
    while start < stop:
        pos = start % total
        group = bisect_right(offsets, pos) - 1
        skip = pos - offsets[group]
        count = min(stop - start, offsets[group + 1] - pos)
        remaining = count
        for batch in src.iter_batches(row_groups=[group], batch_size=GROUP_ROWS, use_threads=False):
            if skip >= len(batch):
                skip -= len(batch)
                continue
            take = min(len(batch) - skip, remaining)
            yield start + count - remaining, batch.slice(skip, take)
            remaining -= take
            skip = 0
            if remaining == 0:
                break
        if remaining:
            raise ValueError("Unexpected end of source group")
        start += count


def generate_file(source, path, shard, cfg):
    if pa.__version__ != "25.0.1" or duckdb.__version__ != "1.5.5":
        raise ValueError("Fixture requires pyarrow==25.0.1 and duckdb==1.5.5")
    start, end = cfg.bounds(shard)
    src = pq.ParquetFile(source)
    if src.metadata.num_rows != SOURCE_ROWS or len(src.schema_arrow) != 16:
        raise ValueError("Expected the original billion-row source and its 16 columns")
    fields = {"Timestamp": "ts_us", "TimestampTime": "ts_us", "ServiceName": "service",
              "ScopeName": "scope", "Body": "body", "SpanId": "span", "TraceId": "trace"}
    with duckdb.connect(config={"threads": 1}) as db, pq.ParquetWriter(
            path, src.schema_arrow, compression="zstd", compression_level=1,
            version="2.6", write_statistics=True) as writer:
        for offset, batch in source_batches(src, start, end):
            db.register("source_batch", pa.Table.from_batches([batch.select(["Body", "TraceId"])]))
            out = db.execute(OVERLAY_SQL, {"start": offset, "seed": cfg.seed, "days": DAYS,
                "rows": cfg.rows, "source_rows": SOURCE_ROWS, "base": BASE_US}).to_arrow_table()
            if out.num_rows != batch.num_rows:
                raise ValueError("Overlay changed cardinality")
            arrays = []
            for f, original in zip(batch.schema, batch.columns):
                if f.name not in fields:
                    arrays.append(original)
                    continue
                a = out[fields[f.name]].combine_chunks()
                if f.name == "Timestamp":
                    a = pc.multiply(a, pa.scalar(1000, pa.int64()))
                if f.name == "TimestampTime":
                    a = pc.multiply(pc.divide(a, pa.scalar(1_000_000, pa.int64())), pa.scalar(1000, pa.int64()))
                arrays.append(a.cast(f.type))
            writer.write_batch(pa.RecordBatch.from_arrays(arrays, schema=batch.schema), row_group_size=GROUP_ROWS)


def verify_file(source, path, shard, cfg):
    start, stop = cfg.bounds(shard)
    src = pq.ParquetFile(source)
    written = pq.ParquetFile(path)
    if written.metadata.num_rows != stop - start or not src.schema_arrow.equals(written.schema_arrow):
        raise ValueError("Written row count or schema differs")
    with duckdb.connect(config={"threads": 1}) as db:
        lo, hi, invalid = db.execute("""
          SELECT min(epoch_us(Timestamp)), max(epoch_us(Timestamp)),
                 count(*) FILTER (WHERE SpanId != lower(lpad(to_hex($start + file_row_number + 1),16,'0'))
                   OR epoch_us(TimestampTime) != (epoch_us(Timestamp) // 1000000) * 1000000)
          FROM read_parquet($path, file_row_number=true)""", {"start": start, "path": str(path)}).fetchone()
    if invalid or not BASE_US <= lo <= hi < BASE_US + DAYS * DAY_US:
        raise ValueError("Persisted row identity or event time differs")
    return {"min_time_us": lo, "max_time_us": hi, "row_groups": written.num_row_groups}


class Output:
    def __init__(self, dest):
        p = urlsplit(str(dest))
        self.remote = p.scheme == "s3"
        if self.remote:
            import boto3
            from botocore.config import Config as BotoConfig
            self.s3 = boto3.client("s3", config=BotoConfig(retries={"max_attempts": 10, "mode": "standard"}))
            self.bucket, self.prefix = p.netloc, p.path.strip("/")
            if not self.bucket or not self.prefix:
                raise ValueError("Use a dedicated bucket prefix")
        else:
            if p.scheme:
                raise ValueError("Expected a local directory or s3://bucket/prefix")
            self.root = Path(dest)

    def remote_key(self, key):
        return f"{self.prefix}/{key}"

    def get_json(self, key):
        if self.remote:
            from botocore.exceptions import ClientError
            try:
                res = self.s3.get_object(Bucket=self.bucket, Key=self.remote_key(key))
            except ClientError as e:
                if e.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                    return None
                raise
            with res["Body"] as body:
                return json.load(body)
        path = self.root / key
        return json.loads(path.read_bytes()) if path.exists() else None

    def verify(self, key, size, sha):
        if self.remote:
            head = self.s3.head_object(Bucket=self.bucket, Key=self.remote_key(key), ChecksumMode="ENABLED")
            return head["ContentLength"] == size and head.get("ChecksumSHA256") == base64.b64encode(bytes.fromhex(sha)).decode()
        f = self.root / key
        return f.is_file() and f.stat().st_size == size and digest(f) == sha

    def put(self, key, path, sha):
        size = path.stat().st_size
        if self.remote:
            from botocore.exceptions import ClientError
            with path.open("rb") as payload:
                try:
                    self.s3.put_object(Bucket=self.bucket, Key=self.remote_key(key), Body=payload,
                        ContentLength=size, IfNoneMatch="*", ChecksumSHA256=base64.b64encode(bytes.fromhex(sha)).decode())
                except ClientError as e:
                    if e.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                        raise
        else:
            final = self.root / key
            final.parent.mkdir(exist_ok=True, parents=True)
            with tempfile.NamedTemporaryFile(dir=final.parent, delete=False) as temp:
                local = Path(temp.name)
                try:
                    with path.open("rb") as payload:
                        import shutil
                        shutil.copyfileobj(payload, temp, 8 * 1024 * 1024)
                    temp.flush()
                    os.fsync(temp.fileno())
                    try:
                        os.link(local, final)
                    except FileExistsError:
                        pass
                finally:
                    local.unlink(missing_ok=True)
        if not self.verify(key, size, sha):
            raise ValueError(f"Stored content differs for {key}")


def build_job(params):
    source, dest, scratch, shard, cfg, identity = params
    from scale_query_oracle import shard_oracle
    start, stop = cfg.bounds(shard)
    name = f"part-{shard:06d}"
    data_key, receipt_key = f"data/{name}.parquet", f"receipts/{name}.json"
    output = Output(dest)
    saved = output.get_json(receipt_key)
    if saved is not None:
        if (saved.get("identity") != identity or saved.get("key") != data_key or saved.get("start") != start
                or saved.get("stop") != stop or not output.verify(data_key, saved["bytes"], saved["sha256"])):
            raise ValueError(f"Existing receipt mismatch for shard {shard}")
        return shard, saved["rows"], saved["bytes"], "verified"
    with tempfile.TemporaryDirectory(dir=scratch, prefix=f"{name}-") as tmp:
        path = Path(tmp) / f"{name}.parquet"
        generate_file(source, path, shard, cfg)
        checked = verify_file(source, path, shard, cfg)
        sha = digest(path)
        truth = shard_oracle(path, file_sha256=sha)
        receipt = {"shard": shard, "start": start, "stop": stop, "rows": stop - start,
                   "key": data_key, "bytes": path.stat().st_size, "sha256": sha,
                   "identity": identity, "physical": checked, "query_oracle": truth}
        output.put(data_key, path, sha)
        rp = Path(tmp) / "receipt.json"
        rp.write_bytes(encoded(receipt))
        output.put(receipt_key, rp, digest(rp))
    return shard, receipt["rows"], receipt["bytes"], "published"


def finish(dest, cfg, scratch):
    output = Output(dest)
    identity = cohort_id(cfg)
    receipts = []
    for n in range(cfg.shards):
        r = output.get_json(f"receipts/part-{n:06d}.json")
        a, b = cfg.bounds(n)
        if not r or (r["identity"], r["shard"], r["start"], r["stop"], r["rows"], r["key"]) != (
                identity, n, a, b, b-a, f"data/part-{n:06d}.parquet"):
            raise ValueError(f"Missing or inconsistent shard {n}")
        if not output.verify(r["key"], r["bytes"], r["sha256"]):
            raise ValueError(f"Content digest mismatch for shard {n}")
        receipts.append(r)
    from scale_query_oracle import merge
    answers = merge((r["query_oracle"] for r in receipts), cfg.rows)
    manifest = {"identity": identity, "oracle_key": "oracle.json",
                "oracle_sha256": hashlib.sha256(encoded(answers)).hexdigest(), "rows": sum(r["rows"] for r in receipts),
                "bytes": sum(r["bytes"] for r in receipts), "shard_count": len(receipts),
                "shards": [{k: r[k] for k in ("shard","start","stop","rows","key","bytes","sha256")}
                           | {"receipt_sha256": hashlib.sha256(encoded(r)).hexdigest()} for r in receipts]}
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        oracle_path = Path(tmp) / "oracle.json"
        oracle_path.write_bytes(encoded(answers))
        output.put("oracle.json", oracle_path, digest(oracle_path))
        p = Path(tmp) / "manifest.json"
        p.write_bytes(encoded(manifest))
        output.put("manifest.json", p, digest(p))
        print(f"Published {manifest['rows']} rows, {manifest['bytes']} bytes, manifest {digest(p)}", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["generate", "finish"])
    cli.add_argument("--source", type=Path)
    cli.add_argument("--dest", required=True)
    cli.add_argument("--scratch", type=Path, required=True)
    cli.add_argument("--rows", type=int, default=10_000_000_000)
    cli.add_argument("--shard-rows", type=int, default=10_000_000)
    cli.add_argument("--seed", type=int, default=SEED)
    cli.add_argument("--first", type=int, default=0)
    cli.add_argument("--stop", type=int)
    cli.add_argument("--stride", type=int, default=1)
    cli.add_argument("--workers", type=int, default=1)
    args = cli.parse_args()
    cfg = Config(args.rows, args.shard_rows, args.seed)
    cfg.bounds(0)
    args.scratch.mkdir(exist_ok=True, parents=True)
    if args.action == "finish":
        finish(args.dest, cfg, args.scratch)
        return
    if not args.source or digest(args.source) != SOURCE_SHA256:
        raise ValueError("Original source SHA-256 mismatch")
    stop = cfg.shards if args.stop is None else args.stop
    if not 0 <= args.first < stop <= cfg.shards or args.workers < 1 or args.stride < 1:
        raise ValueError("Invalid worker or shard range")
    identity = cohort_id(cfg)
    jobs = [(args.source, args.dest, args.scratch, i, cfg, identity) for i in range(args.first, stop, args.stride)]
    with ProcessPoolExecutor(max_workers=args.workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        for fut in as_completed([pool.submit(build_job, job) for job in jobs]):
            print(*fut.result(), flush=True)


if __name__ == "__main__":
    main()
