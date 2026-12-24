# Hard log corpus over 90 days

The production corpus contains ten complete passes over the original billion-row Parquet file. Shard 0 begins with global arrival ordinal 0. Shard 999 ends with ordinal 9,999,999,999. Each of the 1,000 shards contains 10,000,000 events and can be generated independently. An ordinal selects the source row modulo one billion. Each logical event has a distinct span ID, written as a 16-digit lowercase hexadecimal representation of its ordinal plus one. Nonempty trace IDs in later passes are namespaced by pass. Nine physical fields and the original bodies are retained. The generated schema has the same sixteen fields, nested types and nullability as the source.

Event time covers September 23 through December 21, 2025 UTC. The clock runs across the full period at each calibration scale. Three quarters of each day's normal arrivals fall between 08:00 and 20:00. A short ordinary delay, occasional delays of up to seven days, and concentrated export backlogs of up to 45 days separate event time from arrival order. At the beginning of the fixture, delay is reduced into the available history. Arrival order is encoded by shard and row position. A week of event time can be ingested faster than a week of wall time.

The synthetic tenant is stored in ScopeName. Half of rows belong to one tenant, 28% to the next 15, and the remainder to up to 4,080 more. A hot service and 4,096 other stable services span weeks. Another 1,024 names rotate each week. Rare terms have equal frequencies per complete 65,536-row cycle in scattered and clustered layouts. An exact two-word phrase appears alongside a nonconsecutive control. A small fraction of bodies include deployment changes or a multilingual diagnostic with a unique identifier and a sentinel after word 64. The original body follows any added text. The rest of the resource and log attribute maps carry real source values.

## Reproduce a shard

Use PyArrow 25.0.1 and DuckDB 1.5.5. The registered generation hosts run Linux ARM64. The writer uses Parquet 2.6 and Zstandard level 1. Source SHA-256, Python module digests and both library versions are included in the cohort identity. A 100M or 1M calibration uses a separate prefix. The calibration sources are prefixes of original events and the event-time range is the full 90 days.

```sh
python -m pip install 'duckdb==1.5.5' 'pyarrow==25.0.1' 'boto3==1.40.72'
python bench/hippodrome_stress/scale_corpus.py generate \
  --source /bench/source.parquet --scratch /bench/generator-scratch \
  --dest /bench/hard-v1 --first 0 --stop 1 --workers 1
```

A destination can also be a dedicated S3 bucket prefix. The writer checks the original source SHA-256 before starting workers. Every generated file is reopened, and its physical schema, complete ordered span ID interval, companion timestamps and event-time bounds are validated. The independent oracle scans the finished Parquet for the registered query answers. A conditional S3 upload uses the SHA-256 checksum and verifies the stored length and checksum before publishing a separate receipt. Replaying a shard checks its existing receipt and content checksum. A mismatching immutable object fails the job.

When all shards have receipts, `finish` verifies every object and checks that ordinal intervals cover the full target. It writes the rolled-up query oracle to `oracle.json` and publishes `manifest.json` last. The manifest records the SHA-256 of every file, receipt and the merged oracle. Rows should be submitted in increasing shard order to preserve the arrival schedule. [Frozen query definitions](scale_query_contract.py) · [Independent query oracle](scale_query_oracle.py) · [Each size's command, its bytes and the manifest to check them against](../../trials/hard/CORPUS.md)
