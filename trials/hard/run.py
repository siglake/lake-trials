#!/usr/bin/env python3
"""Ask an engine the sixteen operations of the hard corpus by the hard corpus's rule.

    run.py answers --engine E --truth oracle.json --out DIR
    run.py timed   --engine E --truth oracle.json --out DIR [--rounds 3] [--warm 5]

answers  every operation once on the running engine, each answer set beside the
         oracle's. Nothing is timed. The smoke: exit 0 only when all that are
         asked are equal.
timed    the rule the hard corpus's other records were taken by: for each
         operation the engine's process is stopped, the host's page cache
         dropped, the engine started and ready, then one cold request and five
         warm ones; three rounds, the operations' order turned from round to
         round. A request has 60 seconds from when it is sent. Every answer is
         compared with the oracle's.

A sample's ms is the request's time: from its sending until the reply's body
had been read whole (engines.py: read_seconds). Its whole_ms is the whole of
the call that asked, with the decoding of the reply and whatever account of
the request the engine or the asker keeps (the first records held that as ms).

Each request is a line of DIR/samples.jsonl; record.py turns the lines into a
record. The environment is the one env.sh exports for the engine.
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engines  # noqa: E402
import ops  # noqa: E402

DEADLINE = 60.0


def same(got, expected):
    return json.loads(json.dumps(got)) == json.loads(json.dumps(expected))


def drop_page_cache():
    subprocess.run(["sudo", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"], check=True)


def one(engine, name, truth):
    """One request: its time by this process's clock, its outcome, what the engine says of it."""
    cpu_before = engine.cpu()
    sent = time.time()
    begin = time.perf_counter()
    whole = None
    try:
        rows, extra = engine.ask(name, DEADLINE)
        whole = time.perf_counter() - begin
        elapsed = extra.pop("read_seconds", whole)
        if elapsed > DEADLINE:
            status, detail = "timeout", None
        elif same(rows, truth["answers"][name]):
            status, detail = "passed", None
        else:
            status, detail = "wrong_answer", {"got": rows[:30], "expected": truth["answers"][name][:30]}
    except (socket.timeout, TimeoutError) as late:
        elapsed, extra, status, detail = time.perf_counter() - begin, {}, "timeout", str(late)[:800] or None
    except engines.Refused as refusal:
        elapsed, extra, status, detail = time.perf_counter() - begin, {}, "refused", str(refusal)[:800]
    except OSError as error:
        if isinstance(getattr(error, "reason", None), (socket.timeout, TimeoutError)):
            elapsed, extra, status, detail = time.perf_counter() - begin, {}, "timeout", None
        else:
            elapsed, extra, status, detail = time.perf_counter() - begin, {}, "failed", repr(error)[:800]
    cpu_after = engine.cpu()
    sample = {"name": name, "id": ops.IDS[name], "sent": sent, "ms": elapsed * 1000, "status": status}
    if whole is not None:
        sample["whole_ms"] = whole * 1000
    if detail is not None:
        sample["detail"] = detail
    if cpu_before is not None and cpu_after is not None and status != "timeout":
        sample["cpu_seconds"] = cpu_after - cpu_before
    sample.update(extra)
    return sample


def answers(engine, truth, out):
    results, asked, equal = [], 0, 0
    for name in ops.QUERIES:
        if name in ops.UNSUPPORTED.get(engine.name, {}):
            results.append({"name": name, "id": ops.IDS[name], "status": "unsupported",
                            "detail": ops.UNSUPPORTED[engine.name][name]})
            print(f"{ops.IDS[name]} {name:22s} not asked: {ops.UNSUPPORTED[engine.name][name]}", flush=True)
            continue
        sample = one(engine, name, truth)
        results.append(sample)
        asked += 1
        equal += sample["status"] == "passed"
        expected = truth["answers"][name]
        shown = expected[0][0] if len(expected) == 1 and len(expected[0]) == 1 else f"{len(expected)} rows"
        print(f"{ops.IDS[name]} {name:22s} {sample['status']:13s} {sample['ms']:10.1f} ms  oracle {shown}"
              + (f"  {json.dumps(sample.get('detail'))[:400]}" if sample["status"] != "passed" else ""), flush=True)
    with open(os.path.join(out, "answers.json"), "w") as f:
        json.dump({"engine": engine.name, "rows": truth["rows"], "asked": asked, "equal": equal,
                   "about": engine.describe(), "results": results}, f, indent=1)
    print(f"{engine.name}: {equal} of {asked} asked equal the oracle's, {len(ops.QUERIES) - asked} not asked", flush=True)
    return 0 if equal == asked else 1


def timed(engine, truth, out, rounds, warm, only=None):
    active = [name for name in ops.QUERIES if name not in ops.UNSUPPORTED.get(engine.name, {})
              and (not only or name in only)]
    path = os.path.join(out, "samples.jsonl")
    if os.path.exists(path):
        raise SystemExit(f"{path} exists: a run writes into a new directory")
    with open(path, "w") as log:
        for rnd in range(rounds):
            shift = rnd * 5 % len(active)
            for name in active[shift:] + active[:shift]:
                engine.stop()
                drop_page_cache()
                began = time.perf_counter()
                engine.start()
                ready = time.perf_counter() - began
                block = []
                for seq in range(1 + warm):
                    sample = one(engine, name, truth)
                    sample.update(round=rnd, seq=seq, phase="cold" if seq == 0 else "warm")
                    if seq == 0:
                        sample["ready_seconds"] = ready
                    block.append(sample)
                    if sample["status"] == "timeout":
                        break   # the engine may still be at it; the next block restarts it
                try:
                    accounts = engine.account([s["query_id"] for s in block if "query_id" in s])
                except Exception as error:   # the account is beside the measurement, never part of it
                    accounts = {}
                    print(f"account failed: {error!r}", flush=True)
                for sample in block:
                    sample.update(accounts.get(sample.get("query_id"), {}))
                    log.write(json.dumps(sample) + "\n")
                log.flush()
                cold = block[0]
                warm_ms = sorted(s["ms"] for s in block[1:])
                print(f"round {rnd} {ops.IDS[name]} {name:22s} ready {ready:6.1f}s cold {cold['ms']:9.1f} ms"
                      f" ({cold['status']}) warm median {warm_ms[len(warm_ms) // 2] if warm_ms else float('nan'):9.1f} ms"
                      f" gets {cold.get('gets')}", flush=True)
    with open(os.path.join(out, "about.json"), "w") as f:
        json.dump({"engine": engine.name, "about": engine.describe(), "rounds": rounds, "warm": warm,
                   "deadline_seconds": DEADLINE, "finished": time.time()}, f, indent=1)
    print("TIMED-DONE", flush=True)
    return 0


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("action", choices=["answers", "timed"])
    cli.add_argument("--engine", required=True, choices=ops.ENGINES)
    cli.add_argument("--truth", required=True)
    cli.add_argument("--out", required=True)
    cli.add_argument("--rounds", type=int, default=3)
    cli.add_argument("--warm", type=int, default=5)
    cli.add_argument("--only", nargs="+", choices=ops.QUERIES, help="a trial of the runner, not a record")
    args = cli.parse_args()
    with open(args.truth) as f:
        truth = json.load(f)
    os.makedirs(args.out, exist_ok=True)
    engine = engines.engine(args.engine)
    if args.action == "answers":
        engine.start()
        return answers(engine, truth, args.out)
    return timed(engine, truth, args.out, args.rounds, args.warm, args.only)


if __name__ == "__main__":
    sys.exit(main())
