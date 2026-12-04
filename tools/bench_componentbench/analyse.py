#!/usr/bin/env python3
"""Score eval 15 from the DAEMON's record, never from an agent's self-report.

#47 found two scorer defects by noticing a self-report disagreeing with the
transcript, and #48's grader bug was caught only because a falsifier fired on
both arms. So the only input here is `runs/*.jsonl`, which the daemon writes at
`end` after re-reading the DOM oracle.

    python tools/bench_componentbench/analyse.py temp/componentbench/runs/eval15.jsonl
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path


def main() -> int:
    p = Path(sys.argv[1])
    if not p.is_file():
        print(f"no run file at {p}")
        return 1
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    if not rows:
        print("run file is empty")
        return 1

    # The run file also holds the smoke episodes used to prove the oracle fires
    # in BOTH directions before the eval began. Scoring them would be scoring my
    # own exploration, so the frozen slice is the denominator and anything
    # outside it is reported separately rather than silently dropped.
    slice_ids: set[str] | None = None
    if len(sys.argv) > 2:
        sp = Path(sys.argv[2])
        slice_ids = {l.split()[0] for l in sp.read_text().splitlines()
                     if l.strip() and not l.startswith("#")}
        extra = sorted({r["task_id"] for r in rows} - slice_ids)
        rows = [r for r in rows if r["task_id"] in slice_ids]
        if extra:
            print(f"(excluded {len(extra)} non-slice episode(s): {', '.join(extra)})\n")

    # A task re-run keeps only its LAST episode, and the fact that it was re-run
    # is printed -- silently collapsing a retry would hide the reason for it.
    seen: dict[str, dict] = {}
    repeats: dict[str, int] = {}
    for r in rows:
        repeats[r["task_id"]] = repeats.get(r["task_id"], 0) + 1
        seen[r["task_id"]] = r
    eps = list(seen.values())

    lib = lambda t: ("antd" if "-antd-" in t else "mantine" if "-mantine-" in t
                     else "mui" if "-mui-" in t else "other")

    ok = [e for e in eps if e["success"]]
    missing = sorted(slice_ids - set(seen)) if slice_ids else []
    print(f"EPISODES {len(eps)}"
          + (f" of {len(slice_ids)} in the slice" if slice_ids else "")
          + f"   (from {len(rows)} runs; "
          f"re-run: {[k for k, v in repeats.items() if v > 1] or 'none'})")
    if missing:
        # An episode that never called `end` writes no row. Saying so beats a
        # denominator that quietly shrinks to whatever finished.
        print(f"NOT RECORDED ({len(missing)}): {', '.join(missing)}")
    print()
    print(f"{'task':34} {'lib':8} {'ok':3} {'calls':>5} {'denied':>6} {'wall_s':>7}")
    for e in sorted(eps, key=lambda x: (lib(x["task_id"]), x["task_id"])):
        print(f"{e['task_id']:34} {lib(e['task_id']):8} "
              f"{'Y' if e['success'] else 'n':3} {e['calls']:5} {e['denied']:6} "
              f"{e['wall_s']:7.1f}")

    calls_ok = [e["calls"] for e in ok]
    print(f"\nM1 success        : {len(ok)}/{len(eps)}")
    for L in ("antd", "mantine", "mui"):
        sub = [e for e in eps if lib(e["task_id"]) == L]
        if sub:
            print(f"     {L:8}     : {sum(1 for e in sub if e['success'])}/{len(sub)}")
    print(f"M2 calls (success): median {statistics.median(calls_ok) if calls_ok else '-'}"
          f"  range {min(calls_ok) if calls_ok else '-'}-{max(calls_ok) if calls_ok else '-'}")
    print(f"M2 calls (all)    : total {sum(e['calls'] for e in eps)}, "
          f"median {statistics.median([e['calls'] for e in eps])}")
    denied = sum(e["denied"] for e in eps)
    names: dict[str, int] = {}
    for e in eps:
        for n in e.get("denied_names", []):
            names[n] = names.get(n, 0) + 1
    print(f"M3 fallback       : {denied} refusal(s) over {len(eps)} episodes "
          f"({denied/len(eps):.2f}/episode)  {names or ''}")
    print(f"M5 wall           : median {statistics.median([e['wall_s'] for e in eps]):.1f}s "
          f"(NOT a comparison -- #35/#41's drift floor is ~47s/task)")

    # M4, the falsifier. An episode that hit the budget without the banner is a
    # failure; an episode claiming success with no banner would be the harness
    # reading the agent instead of the DOM, and would void M1 entirely.
    hit_cap = [e["task_id"] for e in eps if not e["success"] and e["calls"] >= 20]
    print(f"M4 falsifier      : success is the DOM banner only; "
          f"{len(hit_cap)} episode(s) exhausted the 20-call budget {hit_cap or ''}")

    tools: dict[str, int] = {}
    for e in eps:
        for s in e.get("log", []):
            tools[s["tool"]] = tools.get(s["tool"], 0) + 1
    print("\ntool mix:", dict(sorted(tools.items(), key=lambda kv: -kv[1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
