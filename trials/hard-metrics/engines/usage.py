#!/usr/bin/env python3
"""usage.py: the memory and processor time of named programs, read from /proc once a second.

    usage.py --name clickhouse-serv --name otelcol-contrib --out usage.jsonl

A line a second: for each name (a process's `comm`, as `ps -o comm` shows it)
its resident memory now (`rss`), the most it has been since that process
started as the kernel keeps it (`peak`, VmHWM), and the processor seconds it
has used (`cpu`). A name with no process is left out of the line; a name with
several is the one that started first.
"""
import argparse
import json
import os
import time

TICK = os.sysconf("SC_CLK_TCK")


def find(names):
    found = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/stat") as f:
                stat = f.read()
        except OSError:
            continue
        comm = stat[stat.index("(") + 1:stat.rindex(")")]
        rest = stat[stat.rindex(")") + 2:].split()
        if comm in names and (comm not in found or int(rest[19]) < found[comm][1]):
            found[comm] = (pid, int(rest[19]), (int(rest[11]) + int(rest[12])) / TICK)
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", action="append", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.out, "a") as out:
        while True:
            began = time.time()
            line = {"t": round(began, 2)}
            for comm, (pid, _, cpu) in find(set(args.name)).items():
                try:
                    with open(f"/proc/{pid}/status") as f:
                        status = dict(l.split(":", 1) for l in f.read().splitlines() if ":" in l)
                    line[comm] = dict(pid=int(pid), rss=int(status["VmRSS"].split()[0]) * 1024, peak=int(status["VmHWM"].split()[0]) * 1024, cpu=round(cpu, 2))
                except (OSError, KeyError):
                    pass
            out.write(json.dumps(line) + "\n")
            out.flush()
            time.sleep(max(0.0, 1.0 - (time.time() - began)))


if __name__ == "__main__":
    main()
