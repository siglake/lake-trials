#!/usr/bin/env python3
"""Fetch a dataset from the Hugging Face hub at one revision and check every file.

    fetch.py --dataset nvidia/Open-SWE-Traces --out DIR [--revision COMMIT] [--jobs 8]

Without --revision the dataset's current commit is taken and printed, so that
it can be pinned. Every file the hub stores with a SHA-256 is hashed after it
is fetched and compared with the hub's own value; a file that differs stops
the run. A manifest.json is written beside the files: the dataset, the commit,
the licence the hub records, and each file's path, size and SHA-256.

Needs the package huggingface_hub. No sign-in is needed for an open dataset.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import sys


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(8 << 20)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--revision")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()

    from huggingface_hub import HfApi, hf_hub_download

    api = HfApi()
    info = api.dataset_info(args.dataset, revision=args.revision, files_metadata=True)
    revision = info.sha
    if args.revision and not revision.startswith(args.revision):
        sys.exit("asked for %s, the hub answered %s" % (args.revision, revision))
    card = info.card_data.to_dict() if info.card_data is not None else {}
    files = []
    for sibling in info.siblings:
        lfs = sibling.lfs
        expected = None
        if lfs is not None:
            expected = lfs.get("sha256") if isinstance(lfs, dict) else getattr(lfs, "sha256", None)
        files.append({"path": sibling.rfilename, "bytes": sibling.size or 0, "sha256": expected})
    files.sort(key=lambda entry: entry["path"])
    total = sum(entry["bytes"] for entry in files)
    print("%s at %s: %d files, %.2f GB" % (args.dataset, revision, len(files), total / 1e9), flush=True)
    os.makedirs(args.out, exist_ok=True)

    def fetch(entry):
        path = hf_hub_download(args.dataset, entry["path"], revision=revision, repo_type="dataset", local_dir=args.out)
        size = os.path.getsize(path)
        if entry["bytes"] and size != entry["bytes"]:
            raise RuntimeError("%s is %d bytes, the hub says %d" % (entry["path"], size, entry["bytes"]))
        found = sha256_of(path)
        if entry["sha256"] is not None and found != entry["sha256"]:
            raise RuntimeError("%s hashes to %s, the hub says %s" % (entry["path"], found, entry["sha256"]))
        return dict(entry, bytes=size, sha256=found, checked=entry["sha256"] is not None)

    done = []
    fetched = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for result in pool.map(fetch, files):
            done.append(result)
            fetched += result["bytes"]
            if len(done) % 25 == 0 or len(done) == len(files):
                print("%d of %d files, %.2f of %.2f GB" % (len(done), len(files), fetched / 1e9, total / 1e9), flush=True)
    manifest = {
        "dataset": args.dataset,
        "revision": revision,
        "license": card.get("license"),
        "files": done,
        "bytes": fetched,
        "checked_against_hub": sum(1 for entry in done if entry["checked"]),
    }
    with open(os.path.join(args.out, "manifest.json"), "w") as handle:
        json.dump(manifest, handle, indent=1)
        handle.write("\n")
    print("FETCH-DONE %s %s: %d files, %d checked against the hub's SHA-256" % (args.dataset, revision, len(done), manifest["checked_against_hub"]), flush=True)


if __name__ == "__main__":
    main()
