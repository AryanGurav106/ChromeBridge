#!/usr/bin/env python3
"""The eval-15 task slice, derived rather than listed.

#48's lesson: six live head-to-heads were reported from scratchpads under /tmp
and died with the session, so a result nobody can re-derive is an anecdote with
a p-value. This prints the slice from the benchmark's own committed subset with
a fixed seed, so the selection is reproducible on a fresh checkout.

Stratified by (library x difficulty_bucket) because the three libraries render
the SAME ontology slot -- types within a library are not independent, which is
also why any leave-one-out must be leave-one-LIBRARY-out rather than
leave-one-type-out.

    python tools/bench_componentbench/slice.py <recording-subset-278.json> [n]
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

SEED = 1511            # fixed before any task was run
LIBS = ("antd", "mantine", "mui")
BUCKETS = ("easy", "mid", "hard")


def slice_tasks(subset_path: Path, n: int = 12) -> list[dict]:
    tasks = json.loads(subset_path.read_text())["tasks"]
    rng = random.Random(SEED)
    by: dict[tuple, list] = {}
    for t in tasks:
        by.setdefault((t["library"], t["difficulty_bucket"]), []).append(t)

    picked: list[dict] = []
    seen: set[str] = set()
    # One per (library, bucket) first: every library and every difficulty is
    # represented before any library gets a second of anything.
    for lib in LIBS:
        for b in BUCKETS:
            pool = sorted(by.get((lib, b), []), key=lambda x: x["task_id"])
            if pool:
                c = rng.choice(pool)
                picked.append(c)
                seen.add(c["task_id"])
    # Then top up round-robin by library so the extra tasks stay balanced.
    i = 0
    while len(picked) < n:
        lib = LIBS[i % len(LIBS)]
        pool = sorted([t for t in tasks if t["library"] == lib and t["task_id"] not in seen],
                      key=lambda x: x["task_id"])
        if pool:
            c = rng.choice(pool)
            picked.append(c)
            seen.add(c["task_id"])
        i += 1
        if i > 50:
            break
    picked.sort(key=lambda t: (t["library"], t["difficulty_bucket"], t["task_id"]))
    return picked


def main() -> int:
    p = Path(sys.argv[1])
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 12
    picked = slice_tasks(p, n)
    print(f"# eval-15 slice: n={len(picked)}, seed={SEED}, from {p.name}")
    for t in picked:
        print(f"{t['task_id']:34} {t['library']:8} {t['difficulty_bucket']:5} "
              f"{t['tier']:3} {t['family']:26} {t['task_template']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
