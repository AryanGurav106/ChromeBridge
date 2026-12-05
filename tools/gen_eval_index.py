"""Generate tools/bench_turns/INDEX.md from the filesystem, so it cannot drift.

Seventeen eval directories live under tools/bench_turns/ and docs/README.md
routed THREE. These are the most load-bearing artefacts in the repo: every
comparative claim this project makes comes from one, and `bench_turns/` exists
at all because #48 records six earlier head-to-heads living in /tmp and dying
with the session -- "a result nobody can re-derive is an anecdote with a
p-value".

Suites have C28, research papers have C47, probes have C49. Evals had nothing.

THE COLUMN THAT MATTERS IS `outcome`. Six of the seventeen carry a
pre-registration and NO closeout in their own directory. That does not mean
they produced nothing -- several are written up in CLAUDE.md instead, and this
checks for that by name -- but a prereg with no recorded outcome anywhere is
the shape that lets an eval which went badly quietly disappear, and a reader
cannot tell the two apart without this column.

Headlines are each closeout's own first line, so an eval and its index entry
cannot say different things.

    python tools/gen_eval_index.py           # print
    python tools/gen_eval_index.py --write   # write tools/bench_turns/INDEX.md
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BT = ROOT / "tools" / "bench_turns"
OUT = BT / "INDEX.md"
# WHERE A RESULT MAY LIVE. The first version searched CLAUDE.md alone and so
# reported eval15 as having no recorded outcome -- its result is in
# docs/research/COMPONENTBENCH-ARM-2026-11.md, which cites its prereg by path.
# A generated file making a false claim about an artefact is worse than no
# file, so this searches every place a write-up is kept.
# ...AND docs/README.md IS EXCLUDED, because it is a ROUTER rather than a
# write-up. The row that routes to this very index names eval5 and eval8 while
# saying they are unaccounted for, which made the generator classify them as
# "written up elsewhere" on the strength of being called unwritten. C51 caught
# it within a minute of the route being added.
LOG_PATHS = [ROOT / "CLAUDE.md"] + sorted((ROOT / "docs" / "research").glob("*.md")) \
    + [f for f in sorted((ROOT / "docs").glob("*.md")) if f.name != "README.md"]


def evals() -> list[Path]:
    ds = [p for p in BT.iterdir() if p.is_dir() and re.fullmatch(r"eval\d+", p.name)]
    return sorted(ds, key=lambda p: int(p.name[4:]))


def row(p: Path, log: str) -> tuple[str, str]:
    """-> (what the DIRECTORY contains, headline)

    FACTS, NOT A VERDICT. Three attempts at a verdict column each produced a
    false claim about a real artefact, and a generated file that defames its
    own corpus is worse than no file:

      1. searching CLAUDE.md alone called eval15 unaccounted; its result is in
         COMPONENTBENCH-ARM-2026-11.md, which cites its prereg by path
      2. the same test called eval10 unaccounted while its prereg opens
         "STATUS 2026-11-19 — UNRUN" -- the directory documenting itself
      3. keying on "is this name mentioned" is CIRCULAR: the route added to
         docs/README.md, and then the CLAUDE.md entry describing this index,
         both NAME eval5 and eval8 while saying they are unaccounted, so both
         reclassified them as written-up on the strength of being called
         unwritten. That one went out in a push with C51 red.

    And classifying by local run data is wrong too -- eval15 ran, with its rows
    under temp/componentbench/. There is no rule here that is both automatic
    and correct, so this reports what is ON DISK and leaves the judgement to
    the reader, which is #33's rule applied to a file I generate.
    """
    bits = []
    head = ""
    for name in ("CLOSEOUT.md", "VERDICT.md", "BLOCKED.md"):
        f = p / name
        if f.exists():
            bits.append(name.replace(".md", "").lower())
            if not head:
                for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.strip():
                        head = line.strip().lstrip("#").strip()
                        break
    pre = p / "PREREG.md"
    if pre.exists():
        bits.append("prereg")
        for line in pre.read_text(encoding="utf-8", errors="replace").splitlines()[:12]:
            if "STATUS" in line and line.lstrip().startswith(">"):
                bits.append("**status line**")
                if not head:
                    head = line.lstrip("> ").strip()
                break
    rows = 0
    for f in list(p.glob("*.tsv")) + list(p.glob("*.jsonl")):
        try:
            n = sum(1 for ln in f.read_text(encoding="utf-8",
                                            errors="replace").splitlines()
                    if ln.strip())
        except Exception:
            n = 0
        rows = max(rows, (n - 1) if f.suffix == ".tsv" else n)
    if rows:
        bits.append("%d run row(s)" % rows)
    if p.name in log:
        bits.append("named in a write-up")
    return (", ".join(bits) or "(empty)",
            head or "— no closeout in this directory; see the column at left")


def render() -> str:
    log = "\n".join(f.read_text(encoding="utf-8", errors="replace")
                     for f in LOG_PATHS if f.exists())
    L = ["# Head-to-head evals",
         "",
         "**Generated by `tools/gen_eval_index.py`. Do not edit by hand — C51",
         "fails when this file and the filesystem disagree.**",
         "",
         "Each headline is the eval's own closeout first line, so an eval and its",
         "index entry cannot say different things.",
         "",
         "**The middle column is what the directory CONTAINS**, not a verdict about",
         "it. An eval with a pre-registration and no recorded result is the shape that",
         "lets one which went badly disappear, and that is worth seeing — but three",
         "attempts to decide it automatically each produced a false claim about a real",
         "artefact, so this reports the artefacts and leaves the call to you.",
         "",
         "| eval | the directory contains | headline |", "|---|---|---|"]
    n_none = 0
    for p in evals():
        contains, head = row(p, log)
        if "closeout" not in contains and "verdict" not in contains:
            n_none += 1
        L.append("| `%s` | %s | %s |" % (p.name, contains,
                                          head.replace("|", "\\|")[:130]))
    L += ["",
          "---",
          "",
          "%d evals; **%d carry a closeout or verdict in their own directory**, "
          "%d do not. For those %d, what the row shows is literally what is on "
          "disk — a prereg, a status line, run rows, or nothing — and whether a "
          "write-up names the eval. Judging from that is the reader's job; three "
          "attempts to automate the judgement each produced a false claim about a "
          "real artefact, and the generator's docstring records all three."
          % (len(evals()), len(evals()) - n_none, n_none, n_none),
          ""]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    t = render()
    if a.write:
        OUT.write_text(t, encoding="utf-8")
        print("wrote %s (%d bytes)" % (OUT, len(t)))
    else:
        sys.stdout.write(t)
    return 0


if __name__ == "__main__":
    sys.exit(main())
