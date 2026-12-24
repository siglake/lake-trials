# The hard log corpus: making it and checking it

The hard corpus is made from the public billion-row OpenTelemetry log file
that Hippodrome is run on. Every row keeps its body and its attributes and is
given a span id of its own, an event time in a span of ninety days, a tenant,
a service, an arrival that may be days late, and now and then a planted word
or phrase. Limnion wrote it and makes Siglake, which was developed against it.
[`scale_corpus.md`](../../bench/hippodrome_stress/scale_corpus.md) says what
the generator does to a row. This page says how to make each size and how to
know that the bytes are the ones the records in this repository were taken
on.

**The files are not yet published for download.** Until they are, a corpus is
made from the public source file with the commands below, and checked against
the manifest kept here.

## What it takes

* **The source file.** `part_000.parquet` of the TextBench bucket:
  40,991,166,725 bytes, SHA-256
  `7489ed3eb8b2a012ade92d11f7bd785f5cc322393c4e0414dce843fec9fa06fc`. It is
  public and needs no account. The generator reads the whole file's SHA-256
  before it starts and refuses any other file.

  ```bash
  aws s3 cp --no-sign-request --region eu-west-3 \
      s3://public-pme/text_bench/part_000.parquet /data/source/part_000.parquet
  ```

* **Python with `duckdb==1.5.5` and `pyarrow==25.0.1`.** The generator checks
  both versions and stops on any other: which row gets which word, tenant and
  time is decided by that DuckDB's hash function, so another version would
  make another corpus. [`node/boot.sh`](../node/boot.sh) makes such an
  environment at `/data/venv-gen` with Python 3.12. `boto3` is needed only to
  write a corpus straight to S3.

* **Three files of this repository, unchanged.**
  `bench/hippodrome_stress/scale_corpus.py` makes the files,
  `scale_query_oracle.py` counts the sixteen answers from the finished files,
  and `scale_query_contract.py` holds the sixteen operations. The SHA-256 of
  each is written into the manifest, so a changed file gives another
  manifest.

* **Linux and disk.** 41 GB for the source, the size's own bytes for the
  output, and room for one file being written by each worker.

## The command for each size

```bash
export SOURCE=/data/source/part_000.parquet PYTHON=/data/venv-gen/bin/python
bash trials/hard/corpus.sh /data/corpus/hard10m     10000000  1000000 10
bash trials/hard/corpus.sh /data/corpus/hard1b    1000000000 10000000 12
bash trials/hard/corpus.sh /data/corpus/hard10b  10000000000 10000000 12
```

The arguments are the directory to make, the rows, the rows of a file and the
number of worker processes. Each file is made by one worker on its own, so the
number of workers changes how long it takes and not what is written. The rows
and the rows of a file do change it: the ten million rows are the source's
first ten million spread over the whole ninety days, not the first ten
million rows of the billion.

`corpus.sh` writes `data/part-NNNNNN.parquet`, a receipt for each file under
`receipts/`, `oracle.json` and `manifest.json`, and `parts/part_NNN.parquet`,
which are the same files under the names the SearchBench adapters read (hard
links).

| Size | Rows | Files | Bytes of Parquet |
| --- | ---: | ---: | ---: |
| `hard10m` (the smoke) | 10,000,000 | 10 | 472,158,011 |
| `hard1b` | 1,000,000,000 | 100 | 45,487,836,263 |
| `hard10b` | 10,000,000,000 | 1,000 | 446,052,896,961 |

## Checking the bytes

The manifests of the three corpora the records here were taken on are kept
in [`corpus/`](corpus). A manifest lists every file with its bytes and its
SHA-256, the SHA-256 of every receipt and of `oracle.json`, and under
`identity` the source file's SHA-256, the two library versions and the
SHA-256 of the three generator files. Before it writes the manifest the
generator reads every file again and compares its size and SHA-256 with its
receipt, and at the end it prints the manifest's own SHA-256.

```bash
cmp /data/corpus/hard1b/manifest.json trials/hard/corpus/manifest-1b.json && echo "the same corpus"
```

| Size | Manifest kept here | SHA-256 of `manifest.json` | SHA-256 of `oracle.json` |
| --- | --- | --- | --- |
| `hard10m` | `corpus/manifest-10m.json` | `d04ce39eed00122d2936948e2d2b3909922e7653b63d7cc03598da182781246c` | `be3dc68047cd454498571c18903142a86f0c5c4fa3560be0c3f4f56dc982392a` |
| `hard1b` | `corpus/manifest-1b.json` | `9925a95d859a7a48e38b9ba762a5a372293f2752780c8311899d4d4eec09fca5` | `eb276d593ca8db81524f22166353c7480c59a26c8c5d35ed5cc1820b08fbfafd` |
| `hard10b` | `corpus/manifest-10b.json` | `e0b64787e0340ed1afaf5e87da266c62da88162bf7277af458e41d95c75139af` | `97dd7750757328711b73b989e226096e30c0e1cd895b8bc7267158050ca9c43a` |

A manifest that is byte for byte the one kept here says that every file is.
Where it is not, `shards[].sha256` of the two says which files differ.

`oracle.json` is kept as well, as `trials/records/oracle-10m.json`,
`oracle-1b.json` and `oracle-10b.json`. It holds the sixteen answers, counted
by DuckDB from the finished files, and `shard_digests_sha256`: the SHA-256 of
the files' own SHA-256 values, sorted and joined by line breaks. Two corpora
with the same `oracle.json` therefore hold the same files, whatever their
manifests say of the code that made them.

## What is known about making it twice

* **The same bytes on two machines of one kind.** The billion rows and the
  ten billion rows were each made twice, on different machines, all of them
  Linux on 64-bit Arm: once for the earlier runs of this corpus, whose
  `oracle.json` hashes were recorded on 10 December 2026, and once for the
  trials here, on 17 and 18 December. Both times `oracle.json` had the
  SHA-256 in the table above, so every file had the same SHA-256 both times.
* **The same answers on another kind of machine, at a small size.** One
  million rows made as one file on an x86-64 machine gave the same sixteen
  answers as the same million made as four files on 64-bit Arm. The files
  were not compared byte for byte, being cut differently.
* **Not shown.** That the files of a billion or of ten billion rows come out
  byte for byte the same on x86-64, on another operating system, or with a
  build of the two libraries other than the wheels `pip` installs on Linux.
  Nothing here says they would differ; it has not been tried. The check above
  settles it for any corpus that is made.
