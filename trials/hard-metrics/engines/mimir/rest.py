#!/usr/bin/env python3
"""rest.py: wait until Mimir's compactor is at rest, and say when it was.

    rest.py TIMELINE SHIPPED_UNIX [WAIT_SECONDS]

TIMELINE is watch.py's. The compactor is at rest when a run of it that began
at least WAIT_SECONDS after the ingester's last block was shipped (1,560 if
not given: the 25 minutes Mimir's compactor leaves a block an ingester has
just uploaded, -compactor.first-level-compaction-wait-period, and a minute)
has ended with no compaction made in it. Prints one JSON line: when the last
compaction was seen, when the quiet run began and ended, and how many runs and
compactions there had been. The blocks the compactor has replaced are by then
marked for deletion and are deleted twelve hours later (-compactor.deletion-delay).
"""
import json
import sys
import time

path, shipped = sys.argv[1], float(sys.argv[2])
wait = float(sys.argv[3]) if len(sys.argv) > 3 else 1560.0
S, C, G = "cortex_compactor_runs_started_total", "cortex_compactor_runs_completed_total", "cortex_compactor_group_compactions_total"


def state():
    lines = []
    with open(path) as f:
        for line in f:
            try:
                x = json.loads(line)
            except ValueError:
                continue
            if S in x:
                lines.append(x)
    last_compaction, run_began, quiet = None, {}, None
    prev = None
    for x in lines:
        if prev is not None:
            if x[G] != prev[G]:
                last_compaction = x["t"]
            if x[S] != prev[S]:
                run_began[x[S]] = (x["t"], x[G])
            if x[C] != prev[C] and x[S] == x[C] and x[C] in run_began:
                began, g = run_began[x[C]]
                if began >= shipped + wait and x[G] == g:
                    quiet = dict(quiet_run_began_unix=began, quiet_run_ended_unix=x["t"])
                    break
        prev = x
    return quiet, last_compaction, (lines[-1] if lines else {})


while True:
    quiet, last_compaction, now = state()
    if quiet:
        print(json.dumps(dict(quiet, last_compaction_seen_unix=last_compaction, shipped_unix=shipped, wait_seconds=wait,
                              runs=now.get(C), compactions=now.get(G), failed_runs=now.get("cortex_compactor_runs_failed_total"))))
        break
    time.sleep(20)
