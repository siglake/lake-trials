#!/usr/bin/env python3
"""The corpus without its text: one row a trajectory, a message and a tool call.

    skeleton.py --corpus DIR --out DIR [--jobs N]

Reads every Parquet file of nvidia/Open-SWE-Traces under DIR/data and writes,
for each, three small files under --out with the same relative name:

    <file>.trajectories.parquet   ids, repository, licence, language, outcome,
                                  where the file stands (harness, model, task set)
    <file>.messages.parquet       for each message: its place, its role, and the
                                  lengths of its content and reasoning in bytes
                                  and in characters, and of its tool calls
    <file>.calls.parquet          for each tool call: the tool's name and the
                                  length of its arguments

No text of the corpus is copied. Everything the corpus's facts and the
converter's sizes are worked out from is in these files, which DuckDB reads
in seconds where the corpus takes minutes.

Needs pyarrow and numpy.
"""
import argparse
import glob
import multiprocessing
import os

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq


def zero(array):
    return pc.fill_null(array, 0)


def where_of(root, path):
    rel = os.path.relpath(path, os.path.join(root, "data"))
    parts = rel.split(os.sep)
    return rel, parts[0], parts[1], "/".join(parts[2:-1])


def one(job):
    root, out, index, path = job
    rel, harness, model, taskset = where_of(root, path)
    source = pq.ParquetFile(path)
    trajectories, messages, calls = [], [], []
    row = 0
    for batch in source.iter_batches(batch_size=64):
        count = batch.num_rows
        tids = np.arange(row, row + count, dtype=np.int64) + index * 10_000_000
        column = batch.column("messages")
        offsets = column.offsets.to_numpy()
        offsets = offsets - offsets[0]
        per = np.diff(offsets)
        flat = column.flatten()
        total = len(flat)
        seq = np.arange(total, dtype=np.int64) - np.repeat(offsets[:-1], per)
        tool_calls = flat.field("tool_calls")
        call_offsets = tool_calls.offsets.to_numpy()
        call_offsets = call_offsets - call_offsets[0]
        call_valid = tool_calls.is_valid().to_numpy(zero_copy_only=False)
        call_per = np.where(call_valid, np.diff(call_offsets), 0)
        call_flat = tool_calls.flatten()
        function = call_flat.field("function")
        arguments_bytes = zero(pc.binary_length(function.field("arguments"))).to_numpy(zero_copy_only=False).astype(np.int64)
        # The bytes of a message's calls together: a sum over each message's run of calls.
        starts = np.concatenate(([0], np.cumsum(call_per)))
        running = np.concatenate(([0], np.cumsum(arguments_bytes)))
        message_arguments = running[starts[1:]] - running[starts[:-1]]
        message_tid = np.repeat(tids, per)
        messages.append(pa.table({
            "tid": message_tid,
            "seq": seq.astype(np.int32),
            "role": flat.field("role").dictionary_encode(),
            "content_bytes": zero(pc.binary_length(flat.field("content"))),
            "content_chars": zero(pc.utf8_length(flat.field("content"))),
            "reasoning_bytes": zero(pc.binary_length(flat.field("reasoning_content"))),
            "reasoning_chars": zero(pc.utf8_length(flat.field("reasoning_content"))),
            "tool_calls": call_per.astype(np.int32),
            "arguments_bytes": message_arguments,
        }))
        if len(call_flat):
            calls.append(pa.table({
                "tid": np.repeat(message_tid, call_per),
                "seq": np.repeat(seq, call_per).astype(np.int32),
                "name": function.field("name"),
                "arguments_bytes": arguments_bytes,
                "id_bytes": zero(pc.binary_length(call_flat.field("id"))),
            }))
        tools = batch.column("tools")
        tool_offsets = tools.offsets.to_numpy()
        tool_offsets = tool_offsets - tool_offsets[0]
        tool_lengths = zero(pc.binary_length(tools.flatten())).to_numpy(zero_copy_only=False).astype(np.int64)
        tool_running = np.concatenate(([0], np.cumsum(tool_lengths)))
        metadata = batch.column("metadata")
        teacher = metadata.field("teacher_model")
        reference = metadata.field("reference_patch")
        patch = metadata.field("model_patch")
        trajectories.append(pa.table({
            "tid": tids,
            "file": pa.array([rel] * count),
            "harness": pa.array([harness] * count),
            "model": pa.array([model] * count),
            "taskset": pa.array([taskset] * count),
            "trajectory_id": batch.column("trajectory_id"),
            "instance_id": batch.column("instance_id"),
            "repo": batch.column("repo"),
            "license": batch.column("license"),
            "language": batch.column("language"),
            "resolved": batch.column("resolved"),
            "category": metadata.field("category"),
            "teacher": teacher.field("name"),
            "thinking": teacher.field("enable_thinking"),
            "reasoning_effort": teacher.field("reasoning_effort"),
            "hf_dataset_name": batch.column("hf_dataset_name"),
            "messages": per.astype(np.int32),
            "tools": np.diff(tool_offsets).astype(np.int32),
            "tools_bytes": tool_running[tool_offsets[1:]] - tool_running[tool_offsets[:-1]],
            "reference_patch_bytes": zero(pc.binary_length(reference.field("patch"))),
            "reference_files": reference.field("num_modified_files"),
            "reference_lines": reference.field("num_modified_lines"),
            "model_patch_bytes": zero(pc.binary_length(patch.field("patch"))),
            "model_files": patch.field("num_modified_files"),
            "model_lines": patch.field("num_modified_lines"),
        }))
        row += count
    base = os.path.join(out, rel[:-len(".parquet")])
    os.makedirs(os.path.dirname(base), exist_ok=True)
    pq.write_table(pa.concat_tables(trajectories), base + ".trajectories.parquet", compression="zstd")
    pq.write_table(pa.concat_tables(messages), base + ".messages.parquet", compression="zstd")
    if calls:
        pq.write_table(pa.concat_tables(calls), base + ".calls.parquet", compression="zstd")
    return rel, row


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--jobs", type=int, default=os.cpu_count())
    args = parser.parse_args()
    paths = sorted(glob.glob(os.path.join(args.corpus, "data", "**", "*.parquet"), recursive=True))
    jobs = [(args.corpus, args.out, index, path) for index, path in enumerate(paths)]
    # The largest files first, so that the last to end are small.
    jobs.sort(key=lambda job: -os.path.getsize(job[3]))
    done = rows = 0
    with multiprocessing.Pool(args.jobs) as pool:
        for rel, count in pool.imap_unordered(one, jobs):
            done += 1
            rows += count
            if done % 40 == 0 or done == len(jobs):
                print("%d of %d files, %d trajectories" % (done, len(jobs), rows), flush=True)
    print("SKELETON-DONE %d files, %d trajectories" % (done, rows), flush=True)


if __name__ == "__main__":
    main()
