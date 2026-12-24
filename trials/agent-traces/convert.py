#!/usr/bin/env python3
"""nvidia/Open-SWE-Traces as OpenTelemetry spans, the same every run.

    convert.py sizes    --corpus DIR --select K/N --out FILE.json [--jobs N]
    convert.py spans    --corpus DIR --select K/N --carry HOW --out DIR [--days D] [--slice-days D] [--jobs N]
    convert.py requests --spans DIR --out FILE [--request-bytes B] [--request-spans S] [--encoding zstd|none]
                        [--bucket-seconds T] [--jobs N] [--gather-jobs M]
    convert.py manifest --spans DIR [--requests FILE] [--corpus DIR] --out FILE

A trajectory of the corpus is a list of messages. It becomes one trace:

    invoke_agent <agent>            the run, INTERNAL, the root
      chat <model>                  one for each assistant message, CLIENT
      execute_tool <tool>           one for each tool call, INTERNAL

named and attributed by OpenTelemetry's semantic conventions for generative
AI (semantic-conventions-genai v0.1.0; the root's in-process form is the one
on that repository's main at be91a29). README.md says which of a span's
values are the corpus's own and which this converter adds: the corpus has no
times, no token counts and no provider.

--carry says what each model call's span holds of the conversation:

    whole        the whole conversation so far, and the tool definitions, on
                 every call: what the exporter of the real spans we read does
    new          only the messages since the call before, and the tool
                 definitions on the first call alone
    cut:CHARS    as whole, with every text attribute cut to CHARS characters,
                 as an SDK's limit on an attribute's length cuts it

`sizes` builds every way for the chosen trajectories and counts what each
weighs as OTLP protobuf, writing nothing else. `spans` writes one way as
Parquet, a row a span: the rendering the truth is computed from. `requests`
puts those spans in the order they end into OTLP export requests, in a file
`siglake loadgen --payloads` replays. A request closes at --request-spans
spans (512) or before its protobuf would pass --request-bytes (4 MiB),
whichever comes first; a span that is larger than that alone is a request by
itself, and the file's .json counts those. A request holds spans of one hour
alone. The command works through the runs a slice of days at a time (the
slices `spans` wrote them in, --slice-days), an hour of the spans' time
(--bucket-seconds) held in memory by each of --gather-jobs processes, and
keeps the spans of about one slice once more on the disk while it works.
`manifest` writes what a made corpus is: every file's size and SHA-256, and
what the spans hold, counted.

--select K/N takes the trajectories whose id's SHA-256 falls in K parts of N.
--days is the span of time the runs begin in: unless said, the same part of
ninety days as the part of the corpus taken, so that as many runs are under
way at once as the whole corpus has in ninety days.

Needs pyarrow, zstandard and opentelemetry-proto.
"""
import argparse
import glob
import hashlib
import json
import multiprocessing
import os
import re
import struct
import sys

import pyarrow as pa
import pyarrow.parquet as pq

VERSION = "1"
SCOPE = "siglake-benchmarks/agent-traces"

# 2026-09-01T00:00:00Z in microseconds, and the ninety days a run may begin in.
BASE_US = 1_788_220_800_000_000
SPREAD_US = 90 * 86_400 * 1_000_000

AGENTS = {
    "openhands": "openhands",
    "sweagent": "swe-agent",
    "minisweagent": "mini-swe-agent",
    "opencode": "opencode",
    "claudecode": "claude-code",
}

# What a tool's result says of how its command ended, in each harness's own words.
EXIT_CODES = {
    "minisweagent": re.compile(r'\A(?:<returncode>(-?\d+)</returncode>|\{\s*"returncode":\s*(-?\d+),)'),
    "openhands": re.compile(r"\[(?:Command finished|The command completed) with exit code (-?\d+)\.?\]\s*\Z"),
    "claudecode": re.compile(r"\AExit code (-?\d+)\b"),
}

KIND_INTERNAL, KIND_CLIENT = 1, 3
STATUS_UNSET, STATUS_ERROR = 0, 2

CARRIES = ("whole", "new", "cut:8192", "cut:32768", "cut:131072", "whole+reasoning")

SPAN_SCHEMA = pa.schema([
    ("trace_id", pa.string()), ("span_id", pa.string()), ("parent_span_id", pa.string()),
    ("name", pa.string()), ("kind", pa.int32()), ("start_us", pa.int64()), ("end_us", pa.int64()),
    ("status_code", pa.int32()), ("status_message", pa.string()),
    ("service_name", pa.string()), ("service_instance_id", pa.string()),
    ("operation", pa.string()), ("agent_name", pa.string()), ("conversation_id", pa.string()), ("model", pa.string()),
    ("finish_reasons", pa.string()), ("input_messages", pa.string()), ("output_messages", pa.string()),
    ("tool_definitions", pa.string()), ("input_characters", pa.int64()), ("output_characters", pa.int64()),
    ("tool_name", pa.string()), ("tool_call_id", pa.string()), ("tool_type", pa.string()),
    ("tool_arguments", pa.string()), ("tool_result", pa.string()), ("exit_code", pa.int64()), ("error_type", pa.string()),
    ("instance_id", pa.string()), ("repository", pa.string()), ("repository_license", pa.string()),
    ("language", pa.string()), ("category", pa.string()), ("task_set", pa.string()), ("resolved", pa.int64()),
    ("thinking", pa.bool_()), ("reasoning_effort", pa.string()),
    ("patch_files", pa.int64()), ("patch_lines", pa.int64()), ("reference_files", pa.int64()), ("reference_lines", pa.int64()),
])

# The attribute each column is sent as, and the map of the type it is kept in.
STRING_ATTRIBUTES = [
    ("operation", "gen_ai.operation.name"), ("agent_name", "gen_ai.agent.name"), ("conversation_id", "gen_ai.conversation.id"),
    ("model", "gen_ai.request.model"), ("input_messages", "gen_ai.input.messages"), ("output_messages", "gen_ai.output.messages"),
    ("tool_definitions", "gen_ai.tool.definitions"), ("tool_name", "gen_ai.tool.name"), ("tool_call_id", "gen_ai.tool.call.id"),
    ("tool_type", "gen_ai.tool.type"), ("tool_arguments", "gen_ai.tool.call.arguments"), ("tool_result", "gen_ai.tool.call.result"),
    ("error_type", "error.type"), ("instance_id", "swe.instance.id"), ("repository", "swe.repository"),
    ("repository_license", "swe.repository.license"), ("language", "swe.language"), ("category", "swe.category"),
    ("task_set", "swe.task_set"), ("reasoning_effort", "swe.reasoning_effort"),
]
INT_ATTRIBUTES = [
    ("input_characters", "agent_traces.input.characters"), ("output_characters", "agent_traces.output.characters"),
    ("exit_code", "process.exit.code"), ("resolved", "swe.resolved"), ("patch_files", "swe.patch.files"),
    ("patch_lines", "swe.patch.lines"), ("reference_files", "swe.reference_patch.files"), ("reference_lines", "swe.reference_patch.lines"),
]
BOOL_ATTRIBUTES = [("thinking", "swe.thinking")]
# The values a limit on an attribute's length cuts: the long ones.
CUT_COLUMNS = ("input_messages", "output_messages", "tool_definitions", "tool_arguments", "tool_result")


def selected(trajectory_id, select):
    take, of = select
    return int.from_bytes(hashlib.sha256(trajectory_id.encode()).digest()[:8], "big") % of < take


def parse_select(text):
    take, of = text.split("/")
    return int(take), int(of)


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def arguments_of(text):
    """A call's arguments as the object they say, or as the text when they are no JSON object."""
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return text or ""
    return value if isinstance(value, dict) else (text or "")


def span_id_of(trajectory_id, ordinal):
    digest = hashlib.sha256(("%s/%d" % (trajectory_id, ordinal)).encode()).digest()
    return digest[:8].hex() if any(digest[:8]) else digest[8:16].hex()


def jitter(span_id, low, width):
    return low + int(span_id[:8], 16) % width


def trajectory_spans(row, harness, carry, spread_us=SPREAD_US):
    """The spans of one trajectory, as rows of SPAN_SCHEMA, in the order they begin."""
    trajectory_id = row["trajectory_id"]
    trace_id = trajectory_id.replace("-", "")
    agent = AGENTS.get(harness, harness)
    metadata = row.get("metadata") or {}
    teacher = metadata.get("teacher_model") or {}
    model = teacher.get("name")
    messages = row["messages"]
    with_reasoning = carry == "whole+reasoning"
    cut = int(carry.split(":")[1]) if carry.startswith("cut:") else None

    # Every message once, as it stands in a later call's input: an assistant's
    # own reasoning is in the output of the call that made it, and is not sent
    # back with the conversation unless asked (whole+reasoning).
    encoded = []
    pending = []
    for message in messages:
        role = message["role"]
        parts = []
        if role == "tool":
            call_id = pending.pop(0) if pending else None
            part = {"type": "tool_call_response", "response": message["content"] or ""}
            if call_id is not None:
                part["id"] = call_id
            parts.append(part)
        else:
            if role == "assistant":
                pending = [call["id"] for call in (message["tool_calls"] or [])]
                if with_reasoning and message["reasoning_content"]:
                    parts.append({"type": "reasoning", "content": message["reasoning_content"]})
            if message["content"] or role != "assistant":
                parts.append({"type": "text", "content": message["content"] or ""})
            for call in (message["tool_calls"] or []):
                function = call["function"] or {}
                parts.append({"type": "tool_call", "id": call["id"], "name": function.get("name"), "arguments": arguments_of(function.get("arguments"))})
        encoded.append(dumps({"role": role, "parts": parts}))

    tools = row.get("tools") or []
    try:
        for text in tools:
            json.loads(text)
        definitions = "[" + ",".join(tools) + "]"
    except (TypeError, ValueError):
        definitions = dumps(tools)

    start_us = BASE_US + int.from_bytes(hashlib.sha256(("start " + trajectory_id).encode()).digest()[:8], "big") % spread_us
    common = {name: None for name in SPAN_SCHEMA.names}
    common.update(trace_id=trace_id, service_name=agent, service_instance_id=trajectory_id, conversation_id=trajectory_id,
                  status_code=STATUS_UNSET)
    root_id = span_id_of(trajectory_id, 0)
    spans = []
    ordinal = 0
    cursor = start_us + 1_000
    carried_from = 0
    lengths = 0
    first_call = True
    index = 0
    count = len(messages)
    while index < count:
        message = messages[index]
        if message["role"] != "assistant":
            lengths += len(encoded[index]) + 1
            index += 1
            continue
        # One model call: its input is every message before this one.
        ordinal += 1
        span_id = span_id_of(trajectory_id, ordinal)
        calls = message["tool_calls"] or []
        output_parts = []
        if message["reasoning_content"]:
            output_parts.append({"type": "reasoning", "content": message["reasoning_content"]})
        if message["content"]:
            output_parts.append({"type": "text", "content": message["content"]})
        for call in calls:
            function = call["function"] or {}
            output_parts.append({"type": "tool_call", "id": call["id"], "name": function.get("name"), "arguments": arguments_of(function.get("arguments"))})
        finish = "tool_calls" if calls else "stop"
        output = dumps([{"role": "assistant", "parts": output_parts, "finish_reason": finish}])
        input_characters = lengths + 1 if index else 2
        if carry == "new":
            carried = "[" + ",".join(encoded[carried_from:index]) + "]"
        else:
            carried = "[" + ",".join(encoded[:index]) + "]"
        span = dict(common)
        duration = (250_000 + 5 * input_characters + 3_000 * len(output)) * jitter(span_id, 750, 501) // 1_000
        span.update(span_id=span_id, parent_span_id=root_id, name="chat %s" % model, kind=KIND_CLIENT,
                    start_us=cursor, end_us=cursor + duration, operation="chat", agent_name=agent, model=model,
                    finish_reasons=dumps([finish]), input_messages=carried, output_messages=output,
                    tool_definitions=definitions if (carry != "new" or first_call) else None,
                    input_characters=input_characters, output_characters=len(output))
        spans.append(span)
        cursor += duration + 2_000
        first_call = False
        lengths += len(encoded[index]) + 1
        carried_from = index + 1
        index += 1
        # The results of its calls follow it, one message a call, in the calls' order.
        for call in calls:
            function = call["function"] or {}
            result = None
            if index < count and messages[index]["role"] == "tool":
                result = messages[index]["content"] or ""
                lengths += len(encoded[index]) + 1
                index += 1
            ordinal += 1
            tool_id = span_id_of(trajectory_id, ordinal)
            arguments = function.get("arguments") or ""
            duration = (20_000 + 20 * len(arguments) + 50 * len(result or "")) * jitter(tool_id, 500, 1_501) // 1_000
            span = dict(common)
            span.update(span_id=tool_id, parent_span_id=root_id, name="execute_tool %s" % function.get("name"), kind=KIND_INTERNAL,
                        start_us=cursor, end_us=cursor + duration, operation="execute_tool", agent_name=agent,
                        tool_name=function.get("name"), tool_call_id=call["id"], tool_type=call.get("type") or "function",
                        tool_arguments=arguments, tool_result=result)
            pattern = EXIT_CODES.get(harness)
            found = pattern.search(result) if (pattern is not None and result) else None
            if found:
                code = int(next(group for group in found.groups() if group is not None))
                span["exit_code"] = code
                if code != 0:
                    span.update(status_code=STATUS_ERROR, status_message="exit code %d" % code, error_type="exit_code")
            spans.append(span)
            cursor += duration + 2_000

    reference = metadata.get("reference_patch") or {}
    patch = metadata.get("model_patch") or {}
    root = dict(common)
    root.update(span_id=root_id, parent_span_id=None, name="invoke_agent %s" % agent, kind=KIND_INTERNAL,
                start_us=start_us, end_us=cursor, operation="invoke_agent", agent_name=agent, model=model,
                instance_id=row.get("instance_id"), repository=row.get("repo"), repository_license=row.get("license"),
                language=row.get("language"), category=metadata.get("category"), task_set=row.get("hf_dataset_name"),
                resolved=row.get("resolved"), thinking=teacher.get("enable_thinking"), reasoning_effort=teacher.get("reasoning_effort"),
                patch_files=patch.get("num_modified_files"), patch_lines=patch.get("num_modified_lines"),
                reference_files=reference.get("num_modified_files"), reference_lines=reference.get("num_modified_lines"))
    spans.insert(0, root)
    if cut is not None:
        for span in spans:
            for column in CUT_COLUMNS:
                if span[column] is not None and len(span[column]) > cut:
                    span[column] = span[column][:cut]
    return spans


def otlp():
    from opentelemetry.proto.collector.trace.v1 import trace_service_pb2
    from opentelemetry.proto.trace.v1 import trace_pb2
    return trace_service_pb2, trace_pb2


def span_message(trace_pb2, row):
    """A row of SPAN_SCHEMA as an OTLP span."""
    span = trace_pb2.Span()
    span.trace_id = bytes.fromhex(row["trace_id"])
    span.span_id = bytes.fromhex(row["span_id"])
    if row["parent_span_id"]:
        span.parent_span_id = bytes.fromhex(row["parent_span_id"])
    span.name = row["name"]
    span.kind = row["kind"]
    span.start_time_unix_nano = row["start_us"] * 1_000
    span.end_time_unix_nano = row["end_us"] * 1_000
    if row["status_code"]:
        span.status.code = row["status_code"]
        span.status.message = row["status_message"] or ""
    for column, key in STRING_ATTRIBUTES:
        if row[column] is not None:
            span.attributes.add(key=key).value.string_value = row[column]
    if row["finish_reasons"] is not None:
        values = span.attributes.add(key="gen_ai.response.finish_reasons").value.array_value
        for reason in json.loads(row["finish_reasons"]):
            values.values.add().string_value = reason
    for column, key in INT_ATTRIBUTES:
        if row[column] is not None:
            span.attributes.add(key=key).value.int_value = row[column]
    for column, key in BOOL_ATTRIBUTES:
        if row[column] is not None:
            span.attributes.add(key=key).value.bool_value = row[column]
    return span


def corpus_files(corpus):
    return sorted(glob.glob(os.path.join(corpus, "data", "**", "*.parquet"), recursive=True))


def chosen_rows(corpus, path, select):
    """The chosen trajectories of one file, with the harness its directory names."""
    harness = os.path.relpath(path, os.path.join(corpus, "data")).split(os.sep)[0]
    source = pq.ParquetFile(path)
    for group in range(source.metadata.num_row_groups):
        ids = source.read_row_group(group, columns=["trajectory_id"]).column(0).to_pylist()
        keep = [i for i, trajectory_id in enumerate(ids) if selected(trajectory_id, select)]
        if not keep:
            continue
        # A patch of the corpus can be gigabytes: only the patches' counts are read.
        table = source.read_row_group(group, columns=[
            "trajectory_id", "instance_id", "repo", "license", "language", "messages", "tools", "resolved", "hf_dataset_name",
            "metadata.category", "metadata.teacher_model.name", "metadata.teacher_model.enable_thinking",
            "metadata.teacher_model.reasoning_effort", "metadata.reference_patch.num_modified_files",
            "metadata.reference_patch.num_modified_lines", "metadata.model_patch.num_modified_files",
            "metadata.model_patch.num_modified_lines"]).take(keep)
        for row in table.to_pylist():
            yield harness, row


def sizes_of_file(job):
    corpus, path, select = job
    _, trace_pb2 = otlp()
    found = {carry: {"chat": [], "execute_tool": [], "invoke_agent": []} for carry in CARRIES}
    trajectories = 0
    for harness, row in chosen_rows(corpus, path, select):
        trajectories += 1
        for carry in CARRIES:
            for span in trajectory_spans(row, harness, carry):
                found[carry][span["operation"]].append(span_message(trace_pb2, span).ByteSize())
    return os.path.relpath(path, corpus).split(os.sep)[1], trajectories, found


def quantile(ordered, share):
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))] if ordered else None


def run_sizes(args):
    select = parse_select(args.select)
    jobs = [(args.corpus, path, select) for path in corpus_files(args.corpus)]
    total = {carry: {"chat": [], "execute_tool": [], "invoke_agent": []} for carry in CARRIES}
    trajectories = 0
    by_harness = {}
    with multiprocessing.Pool(args.jobs) as pool:
        for done, (harness, count, found) in enumerate(pool.imap_unordered(sizes_of_file, jobs), 1):
            trajectories += count
            mine = by_harness.setdefault(harness, {"trajectories": 0, "spans": 0, "bytes": {carry: 0 for carry in CARRIES}})
            mine["trajectories"] += count
            mine["spans"] += sum(len(values) for values in found[CARRIES[0]].values())
            for carry in CARRIES:
                for operation, values in found[carry].items():
                    total[carry][operation].extend(values)
                    mine["bytes"][carry] += sum(values)
            if done % 60 == 0 or done == len(jobs):
                print("%d of %d files, %d trajectories" % (done, len(jobs), trajectories), flush=True)
    result = {"select": args.select, "trajectories": trajectories, "by_harness": by_harness, "ways": {}}
    for carry in CARRIES:
        every = sorted(value for values in total[carry].values() for value in values)
        entry = {"spans": len(every), "bytes": sum(every), "median": quantile(every, 0.5), "p95": quantile(every, 0.95),
                 "p99": quantile(every, 0.99), "max": every[-1] if every else None, "operations": {}}
        for operation, values in total[carry].items():
            values.sort()
            entry["operations"][operation] = {"spans": len(values), "bytes": sum(values), "median": quantile(values, 0.5),
                                              "p95": quantile(values, 0.95), "p99": quantile(values, 0.99), "max": values[-1] if values else None}
        result["ways"][carry] = entry
        print("%-16s spans %d  bytes %d  a span: median %s  p95 %s  p99 %s  max %s" % (
            carry, entry["spans"], entry["bytes"], entry["median"], entry["p95"], entry["p99"], entry["max"]), flush=True)
    with open(args.out, "w") as handle:
        json.dump(result, handle, indent=1)
        handle.write("\n")


def spans_of_file(job):
    corpus, path, select, carry, out, spread_us, slice_us = job
    relative = os.path.relpath(path, os.path.join(corpus, "data"))[:-len(".parquet")] + ".spans.parquet"
    slices = {}
    counted = {"written": 0}

    def flush(which):
        state = slices[which]
        if not state["rows"]:
            return
        if state["writer"] is None:
            target = os.path.join(out, "slice-%04d" % which, relative)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            state["writer"] = pq.ParquetWriter(target, SPAN_SCHEMA, compression="zstd")
        state["writer"].write_table(pa.Table.from_pylist(state["rows"], schema=SPAN_SCHEMA))
        counted["written"] += len(state["rows"])
        state["rows"], state["characters"] = [], 0

    trajectories = 0
    for harness, row in chosen_rows(corpus, path, select):
        trajectories += 1
        spans = trajectory_spans(row, harness, carry, spread_us)
        # A run is written whole to the slice it begins in.
        which = (spans[0]["start_us"] - BASE_US) // slice_us
        state = slices.setdefault(which, {"writer": None, "rows": [], "characters": 0})
        for span in spans:
            state["rows"].append(span)
            state["characters"] += sum(len(span[column]) for column in CUT_COLUMNS if span[column] is not None)
            # A row group of at most 2,000 spans and about 128 million characters.
            if len(state["rows"]) >= 2_000 or state["characters"] >= 128_000_000:
                flush(which)
        # What waits to be written, all slices of this file together, is kept under about 384 million characters.
        while sum(state["characters"] for state in slices.values()) >= 384_000_000:
            flush(max(slices, key=lambda key: slices[key]["characters"]))
    for which in sorted(slices):
        flush(which)
        if slices[which]["writer"] is not None:
            slices[which]["writer"].close()
    return trajectories, counted["written"]


def run_spans(args):
    select = parse_select(args.select)
    if args.carry not in ("whole", "new", "whole+reasoning") and not re.fullmatch(r"cut:\d+", args.carry):
        sys.exit("--carry is whole, new, cut:CHARS or whole+reasoning")
    # Unless said, a part of the corpus begins within the same part of ninety days.
    days = args.days if args.days is not None else 90.0 * select[0] / select[1]
    spread_us = int(days * 86_400 * 1_000_000)
    slice_us = int(args.slice_days * 86_400 * 1_000_000)
    jobs = [(args.corpus, path, select, args.carry, args.out, spread_us, slice_us) for path in corpus_files(args.corpus)]
    trajectories = spans = 0
    with multiprocessing.Pool(args.jobs) as pool:
        for done, (count, written) in enumerate(pool.imap_unordered(spans_of_file, jobs), 1):
            trajectories += count
            spans += written
            if done % 60 == 0 or done == len(jobs):
                print("%d of %d files, %d trajectories, %d spans" % (done, len(jobs), trajectories, spans), flush=True)
    with open(os.path.join(args.out, "spans.json"), "w") as handle:
        json.dump({"version": VERSION, "select": args.select, "carry": args.carry, "days": days, "slice_days": args.slice_days,
                   "base_us": BASE_US, "trajectories": trajectories, "spans": spans}, handle, indent=1)
        handle.write("\n")
    print("SPANS-DONE %d trajectories, %d spans, carry %s, %s days" % (trajectories, spans, args.carry, days), flush=True)


def varint(number):
    out = bytearray()
    while number > 0x7F:
        out.append(number & 0x7F | 0x80)
        number >>= 7
    out.append(number)
    return bytes(out)


# A span on its way to a request: when it ends, its trace and id, the lengths of its service's name, of its
# service's instance and of the span as OTLP, and then those three.
RECORD = struct.Struct("<q16s8sHHI")


def scatter(job):
    """The spans of one file, each as OTLP, into the files of the hours they end in."""
    path, buckets, bucket_us = job
    _, trace_pb2 = otlp()
    handles = {}
    count = 0
    for batch in pq.ParquetFile(path).iter_batches(batch_size=128):
        for row in batch.to_pylist():
            body = span_message(trace_pb2, row).SerializeToString()
            service, instance = row["service_name"].encode(), row["service_instance_id"].encode()
            bucket = row["end_us"] // bucket_us
            handle = handles.get(bucket)
            if handle is None:
                directory = os.path.join(buckets, "%012d" % bucket)
                os.makedirs(directory, exist_ok=True)
                handle = handles[bucket] = open(os.path.join(directory, "%d.bin" % os.getpid()), "ab")
            handle.write(RECORD.pack(row["end_us"], bytes.fromhex(row["trace_id"]), bytes.fromhex(row["span_id"]), len(service), len(instance), len(body)))
            handle.write(service)
            handle.write(instance)
            handle.write(body)
            count += 1
    for handle in handles.values():
        handle.close()
    return count


def varint_length(number):
    length = 1
    while number > 0x7F:
        number >>= 7
        length += 1
    return length


def framed(length):
    """A field of that many bytes with its tag and its length before it."""
    return 1 + varint_length(length) + length


def resource_of(key, resources):
    from opentelemetry.proto.resource.v1 import resource_pb2
    resource = resources.get(key)
    if resource is None:
        message = resource_pb2.Resource()
        message.attributes.add(key="service.name").value.string_value = key[0].decode()
        message.attributes.add(key="service.instance.id").value.string_value = key[1].decode()
        resource = resources[key] = message.SerializeToString()
    return resource


def share_of(resource, scope, spans):
    """What one resource's spans add to a request's bytes: `spans` is the sum of framed() of each."""
    return framed(framed(len(resource)) + framed(framed(len(scope)) + spans))


def request_of(held, scope, resources):
    """An ExportTraceServiceRequest of spans already encoded: those of one resource together, the resources as they first come."""
    groups = {}
    for service, instance, body in held:
        groups.setdefault((service, instance), []).append(body)
    out = []
    for key, bodies in groups.items():
        resource = resource_of(key, resources)
        scope_spans = b"".join([b"\x0a", varint(len(scope)), scope] + [part for body in bodies for part in (b"\x12", varint(len(body)), body)])
        resource_spans = b"".join((b"\x0a", varint(len(resource)), resource, b"\x12", varint(len(scope_spans)), scope_spans))
        out.append(b"".join((b"\x0a", varint(len(resource_spans)), resource_spans)))
    return b"".join(out)


def gather(job):
    """The spans of one hour in the order they end, as the frames of requests."""
    import mmap
    import zstandard
    from opentelemetry.proto.common.v1 import common_pb2

    directory, target, request_bytes, request_spans, encoding = job
    trace_service_pb2, _ = otlp()
    scope = common_pb2.InstrumentationScope(name=SCOPE, version=VERSION).SerializeToString()
    compressor = zstandard.ZstdCompressor(level=3)
    records = []
    maps = []
    for name in sorted(os.listdir(directory)):
        with open(os.path.join(directory, name), "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        maps.append(data)
        position = 0
        while position < len(data):
            end_us, trace, span, a, b, c = RECORD.unpack_from(data, position)
            position += RECORD.size
            records.append((end_us, trace, span, data[position:position + a], data[position + a:position + a + b], len(maps) - 1, position + a + b, c))
            position += a + b + c
    records.sort(key=lambda record: record[:3])
    state = {"requests": 0, "spans": 0, "raw": 0, "sent": 0, "raws": [], "sents": [], "counts": [], "alone_over": 0, "alone_largest": 0}
    resources = {}
    held = []
    # What the request held so far will be in bytes, exactly: each resource's spans and the whole.
    sums = {}
    size = 0
    with open(target, "wb") as out:
        def flush():
            raw = request_of(held, scope, resources)
            assert len(raw) == size, (len(raw), size)
            if state["requests"] == 0:
                # The first request of every hour is read back, as a check of the encoding by hand.
                parsed = trace_service_pb2.ExportTraceServiceRequest.FromString(raw)
                assert sum(len(s.spans) for r in parsed.resource_spans for s in r.scope_spans) == len(held)
            if request_bytes and len(raw) > request_bytes:
                # Only a span that is over the limit alone makes such a request.
                assert len(held) == 1
                state["alone_over"] += 1
                state["alone_largest"] = max(state["alone_largest"], len(raw))
            body = compressor.compress(raw) if encoding == 2 else raw
            out.write(struct.pack("<III", len(body), len(held), len(raw)))
            out.write(body)
            state["requests"] += 1
            state["spans"] += len(held)
            state["raw"] += len(raw)
            state["sent"] += len(body)
            state["raws"].append(len(raw))
            state["sents"].append(len(body))
            state["counts"].append(len(held))

        for _, _, _, service, instance, which, position, length in records:
            key = (service, instance)
            resource = resource_of(key, resources)
            before = sums.get(key)
            grown = size - (share_of(resource, scope, before) if before is not None else 0) + share_of(resource, scope, (before or 0) + framed(length))
            # A request closes at its most spans, or before its bytes would pass the limit.
            if held and (len(held) >= request_spans or (request_bytes and grown > request_bytes)):
                flush()
                held, sums = [], {}
                grown = share_of(resource, scope, framed(length))
            held.append((service, instance, maps[which][position:position + length]))
            sums[key] = sums.get(key, 0) + framed(length)
            size = grown
        if held:
            flush()
    return state


def sizes_of(values):
    ordered = sorted(values)
    return {"median": quantile(ordered, 0.5), "p99": quantile(ordered, 0.99), "largest": ordered[-1] if ordered else None}


def run_requests(args):
    import shutil

    encoding = {"none": 0, "zstd": 2}[args.encoding]
    with open(os.path.join(args.spans, "spans.json")) as handle:
        about = json.load(handle)
    slice_us = int(about["slice_days"] * 86_400 * 1_000_000)
    slices = sorted(name for name in os.listdir(args.spans) if name.startswith("slice-"))
    buckets = args.out + ".hours"
    if os.path.exists(buckets):
        sys.exit("%s is in the way: it is this command's own working directory" % buckets)
    os.makedirs(buckets)
    bucket_us = args.bucket_seconds * 1_000_000
    total = {"requests": 0, "spans": 0, "raw": 0, "sent": 0, "alone_over": 0}
    raws, sents, counts = [], [], []
    largest_alone = [0]
    scattered = hours = 0
    with open(args.out, "wb") as out, multiprocessing.Pool(args.gather_jobs) as gatherers:
        out.write(b"SIGLAKE2" + bytes([encoding]) + bytes(7))

        def gathered(names):
            jobs = [(os.path.join(buckets, name), os.path.join(buckets, name + ".frames"), args.request_bytes, args.request_spans, encoding) for name in names]
            # imap keeps the hours in their order.
            for job, state in zip(jobs, gatherers.imap(gather, jobs)):
                for key in ("requests", "spans", "raw", "sent", "alone_over"):
                    total[key] += state[key]
                raws.extend(state["raws"])
                sents.extend(state["sents"])
                counts.extend(state["counts"])
                largest_alone[0] = max(largest_alone[0], state["alone_largest"])
                with open(job[1], "rb") as part:
                    shutil.copyfileobj(part, out, 16 << 20)
                os.remove(job[1])
                shutil.rmtree(job[0])
            return len(jobs)

        # The runs that begin in one slice of days at a time: once they are scattered, every hour before the
        # slice's end has all its spans, whatever slice their runs began in, and is gathered and let go.
        for name in slices:
            files = sorted(glob.glob(os.path.join(args.spans, name, "**", "*.spans.parquet"), recursive=True))
            with multiprocessing.Pool(args.jobs) as pool:
                scattered += sum(pool.imap_unordered(scatter, [(path, buckets, bucket_us) for path in files]))
            edge = (about["base_us"] + (int(name[len("slice-"):]) + 1) * slice_us) // bucket_us
            hours += gathered(sorted(hour for hour in os.listdir(buckets) if int(hour) < edge))
            print("%s: %d spans read, %d hours written" % (name, scattered, hours), flush=True)
        hours += gathered(sorted(os.listdir(buckets)))
    shutil.rmtree(buckets)
    if total["spans"] != scattered:
        sys.exit("%d spans read and %d written" % (scattered, total["spans"]))
    total.update(raw_bytes_a_request=sizes_of(raws), sent_bytes_a_request=sizes_of(sents), spans_a_request=sizes_of(counts),
                 alone_over_largest=largest_alone[0], hours=hours,
                 request_bytes=args.request_bytes, request_spans=args.request_spans, encoding=args.encoding)
    with open(args.out + ".json", "w") as handle:
        json.dump(total, handle, indent=1)
        handle.write("\n")
    print("REQUESTS-DONE %s" % json.dumps(total), flush=True)


def facts_of_file(job):
    """One file of spans: its size, its SHA-256 and what it holds, without its text."""
    import pyarrow.compute as pc

    root, path = job
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    table = pq.read_table(path, columns=["operation", "service_name", "model", "status_code", "exit_code", "start_us", "end_us"])
    counts = lambda column: {item["values"]: item["counts"] for item in pc.value_counts(column).to_pylist()}
    runs = table.filter(pc.equal(table["operation"], "invoke_agent"))
    tools = table.filter(pc.equal(table["operation"], "execute_tool"))
    return {
        "file": {"path": os.path.relpath(path, root), "bytes": os.path.getsize(path), "sha256": digest.hexdigest(), "spans": table.num_rows},
        "spans": counts(table["operation"]), "runs_by_agent": counts(runs["service_name"]), "runs_by_model": counts(runs["model"]),
        "tool_calls_with_exit_code": tools.num_rows - tools["exit_code"].null_count,
        "tool_calls_failed": pc.sum(pc.equal(tools["status_code"], STATUS_ERROR)).as_py() or 0,
        "first_start_us": pc.min(table["start_us"]).as_py(), "last_end_us": pc.max(table["end_us"]).as_py(),
    }


def run_manifest(args):
    import datetime

    files = sorted(glob.glob(os.path.join(args.spans, "**", "*.spans.parquet"), recursive=True))
    with multiprocessing.Pool(args.jobs) as pool:
        found = pool.map(facts_of_file, [(args.spans, path) for path in files])
    facts = {"spans": {}, "runs_by_agent": {}, "runs_by_model": {}, "tool_calls_with_exit_code": 0, "tool_calls_failed": 0}
    for one in found:
        for key in ("spans", "runs_by_agent", "runs_by_model"):
            for name, count in one[key].items():
                facts[key][name] = facts[key].get(name, 0) + count
        facts["tool_calls_with_exit_code"] += one["tool_calls_with_exit_code"]
        facts["tool_calls_failed"] += one["tool_calls_failed"]
    for key in ("spans", "runs_by_agent", "runs_by_model"):
        facts[key] = dict(sorted(facts[key].items()))
    when = lambda us: datetime.datetime.fromtimestamp(us / 1e6, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    facts.update(runs=facts["spans"].get("invoke_agent", 0), spans_in_all=sum(facts["spans"].values()),
                 first_start=when(min(one["first_start_us"] for one in found)), last_end=when(max(one["last_end_us"] for one in found)))
    with open(os.path.join(args.spans, "spans.json")) as handle:
        about = json.load(handle)
    out = {"converter": {"name": SCOPE, "version": VERSION}, "made": about, "facts": facts,
           "spans_files": {"files": len(found), "bytes": sum(one["file"]["bytes"] for one in found), "list": [one["file"] for one in found]}}
    if args.corpus:
        with open(os.path.join(args.corpus, "manifest.json")) as handle:
            corpus = json.load(handle)
        out["corpus"] = {key: corpus.get(key) for key in ("dataset", "revision", "license")}
    if args.requests:
        digest = hashlib.sha256()
        with open(args.requests, "rb") as handle:
            for block in iter(lambda: handle.read(8 << 20), b""):
                digest.update(block)
        with open(args.requests + ".json") as handle:
            out["requests"] = dict(json.load(handle), file={"bytes": os.path.getsize(args.requests), "sha256": digest.hexdigest()})
    with open(args.out, "w") as handle:
        json.dump(out, handle, indent=1)
        handle.write("\n")
    print("MANIFEST-DONE %s" % json.dumps(facts), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    sizes = commands.add_parser("sizes")
    sizes.add_argument("--corpus", required=True)
    sizes.add_argument("--select", required=True)
    sizes.add_argument("--out", required=True)
    sizes.add_argument("--jobs", type=int, default=os.cpu_count())
    spans = commands.add_parser("spans")
    spans.add_argument("--corpus", required=True)
    spans.add_argument("--select", required=True)
    spans.add_argument("--carry", default="whole")
    spans.add_argument("--days", type=float)
    spans.add_argument("--slice-days", type=float, default=1.0)
    spans.add_argument("--out", required=True)
    spans.add_argument("--jobs", type=int, default=os.cpu_count())
    requests = commands.add_parser("requests")
    requests.add_argument("--spans", required=True)
    requests.add_argument("--out", required=True)
    requests.add_argument("--request-bytes", type=int, default=4 << 20)
    requests.add_argument("--request-spans", type=int, default=512)
    requests.add_argument("--encoding", choices=("zstd", "none"), default="zstd")
    requests.add_argument("--jobs", type=int, default=os.cpu_count())
    requests.add_argument("--gather-jobs", type=int, default=4)
    requests.add_argument("--bucket-seconds", type=int, default=3600)
    manifest = commands.add_parser("manifest")
    manifest.add_argument("--spans", required=True)
    manifest.add_argument("--requests")
    manifest.add_argument("--corpus")
    manifest.add_argument("--out", required=True)
    manifest.add_argument("--jobs", type=int, default=os.cpu_count())
    args = parser.parse_args()
    {"sizes": run_sizes, "spans": run_spans, "requests": run_requests, "manifest": run_manifest}[args.command](args)


if __name__ == "__main__":
    main()
