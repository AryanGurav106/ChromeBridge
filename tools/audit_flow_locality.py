"""WHEN A STEP ACTS ON THE WRONG ROW, DOES ANYTHING IN THE FLOW NOTICE?

The resolver has three probes (`audit_flow_resolve`, `audit_record_witness`,
`audit_atoms_safety`) and all three stop at `resolve()`: they score the mmid it
returns as CORRECT / REFUSED / WRONG. None of them runs the step, and none of
them asks the question a user asks, which is whether the REPLAY reports a pass.

That gap matters because the two answers can differ in both directions. A WRONG
bind is harmless if a postcondition catches it; a CORRECT bind is no comfort if
the flow would have passed either way. `OPEN.md` item 2 and #83 both end with
the sentence *"a step with no postcondition would have reported PASSED"* --
which is true, and understates it: this probe measures what happens when the
step DOES carry the postcondition an agent typically records.

THE SHAPE IS THE ONE THE PAPERS KEEP NAMING: a list of records, each with a
Delete, and a flow that deletes one of them. It is the canonical case because
the assertion an agent records after a deletion is a COUNT, and a count is
INVARIANT UNDER WHICH ROW WAS DELETED. The postcondition is satisfied by the
wrong answer by construction, not by accident.

THE PAGE IS A MODEL, NOT A MOCK. The bridge holds a list of rows; a click
REMOVES the row the resolved mmid belongs to; `query_elements` and
`search_page` answer from the list afterwards. So "which row was deleted" is a
fact the harness observes rather than infers, and the verdict is taken from
that fact and from the runner's own status together:

  CORRECT      PASSED and the recorded row is the one that went
  SILENT       PASSED and a DIFFERENT row went -- the defect class
  REFUSED      the runner stopped and named candidates (needs_decision)
  DETECTED     the runner stopped for any other reason

ARMS (what the page does between recording and replay), each a change a real
app makes without anybody editing the flow:

  base         nothing changes.                        CONTROL: must be CORRECT
  resort       the rows are re-ordered.
  churn        one row arrives at the top and the oldest drops off -- a
               recency list, an inbox, an audit log. THE COUNT AND THE ORDER
               ARE IDENTICAL while every index shifts by one, so no
               composition check can see it. The shipped `positional:` warning
               NAMES this mechanism and nothing in the repo measures it.
  drop-other   a different row is removed.
  drop-target  the recorded row itself is gone. The only correct outcome is a
               refusal: anything bound is bound to something else.
  insert-above a row is added in front of the target.

DESCRIPTOR POPULATIONS, which is the axis the measurement is really about:

  witnessed    the rows carry their own distinguishing text, so `recordAtoms`
               gives the descriptor a content witness (#83).
  bare         the rows carry nothing but the button -- the 52.6% of
               ordinal-bearing descriptors `OPEN.md` item 2 leaves on position
               alone, and the shape #90 measured on a virtualised list.

ASSERTION POPULATIONS, which is this probe's own axis:

  count        `query_elements('tr', count=N-1)` -- what an agent records.
  none         no postcondition, the 23% the recorder reports.
  identity     `search_page('<the row's own text>', absent=true)` -- the
               assertion that CAN localise, recorded only when the agent
               thought to look for the specific row's disappearance.

Usage:
    python tools/audit_flow_locality.py
    python tools/audit_flow_locality.py --self-test    # the firing proof
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.flows import runner as R                         # noqa: E402
from core.flows.descriptor import build                    # noqa: E402
from core.flows.model import Flow, Step                    # noqa: E402

CORRECT, SILENT, REFUSED, DETECTED = "CORRECT", "SILENT", "REFUSED", "DETECTED"
# PASSED, acted on the wrong row, AND SAID SO. #83 shipped `_positional_note`
# for exactly this, and a probe that scored it as SILENT would be reporting a
# mitigation as absent. It is not a detection -- the flow is still green and
# the wrong invoice is still gone -- so it gets its own value rather than
# being folded into either neighbour.
ANNOUNCED = "ANNOUNCED"
NA = "n/a"


# --------------------------------------------------------------------------
class Page:
    """A list of records. `rows` is the live order; each row is a dict with an
    id and, when `witnessed`, its own rendered text."""

    def __init__(self, ids: list, atoms: bool, texty: bool = None):
        self.rows = [{"id": i} for i in ids]
        # TWO INDEPENDENT FACTS, and separating them is the point. `texty` is
        # whether the row RENDERS its identifier, which is what `search_page`
        # can assert on. `atoms` is whether the COLLECTOR puts that text in
        # `recordAtoms`, which is what the descriptor can be witnessed by.
        # They come apart on a div-built grid: `background.js` fills the field
        # from `el.closest('tr,li,dl,article,figure,fieldset')`, and #111
        # measured that tag list covering 18.6% of ordinal-bearing descriptors
        # against 41.0% for a structural record rule. So "the identifier is on
        # the screen and the descriptor cannot use it" is the majority shape,
        # not an edge case.
        self.atoms = atoms
        self.texty = atoms if texty is None else texty
        self.deleted: list = []

    def entries(self) -> list:
        """What `read_page(structured=True)` would hand the recorder.

        The row's own text becomes `recordAtoms`, which is the field
        `background.js` fills from `el.closest('tr,li,…')` -- so the bare arm
        is not a crippled page, it is a page whose rows render only a button,
        which is exactly what #90 measured.
        """
        out = []
        for n, r in enumerate(self.rows):
            e = {"mmid": str(100 + n), "clickable": True, "tag": "button",
                 "role": "", "type": "", "name": "Delete", "section": "main",
                 "underHeading": "Invoices", "near": "", "href": ""}
            if self.atoms:
                e["recordAtoms"] = [r["id"], "Acme"]
                e["near"] = r["id"]
            out.append(e)
        return out

    def click(self, mmid: str) -> Optional[str]:
        n = int(mmid) - 100
        if not 0 <= n < len(self.rows):
            return None
        gone = self.rows.pop(n)
        self.deleted.append(gone["id"])
        return gone["id"]

    def count(self) -> int:
        return len(self.rows)

    def has(self, text: str) -> int:
        return sum(1 for r in self.rows
                   if text in (r["id"] if self.texty else ""))


class Bridge:
    def __init__(self, page: Page):
        self.page = page

    async def __call__(self, name: str, inp: dict):
        if name == "query_elements":
            n = self.page.count()
            if not n:
                return "No element matches %r on this page." % inp.get("selector")
            return "%d element(s) match %r\n  <tr ref_1> \"row\"" % (n, inp.get("selector"))
        if name == "search_page":
            h = self.page.has(inp.get("pattern") or "")
            if not h:
                return "No match for %r on this page." % inp.get("pattern")
            return "%d match(es) for %r\n  <td ref_1> \"x\"" % (h, inp.get("pattern"))
        if name == "get_url":
            return json.dumps({"url": "http://flow.test/invoices", "title": "t"})
        if name == "computer":
            ref = str(inp.get("ref") or "").replace("ref_", "")
            got = self.page.click(ref)
            return "ok" if got else "NO EFFECT: nothing there."
        return "ok"


# --------------------------------------------------------------------------
IDS = ["INV-1001", "INV-1002", "INV-1003", "INV-1004"]
ARMS = ("base", "resort", "churn", "drop-other", "drop-target", "insert-above")
ASSERTS = ("count", "none", "identity")

# WHAT THE RECORDER WOULD HAVE WRITTEN on an unwitnessed ordinal. Carried so
# the probe measures the SHIPPED build rather than a flow assembled by hand:
# `_positional_note` requires both this line AND a live re-derivation, so a
# harness that omits it would report the mitigation as missing.
POSITIONAL_LINE = ("positional: ref is one of N controls that are identical in "
                   "every declared field AND in their surroundings, so this "
                   "step is pinned by POSITION alone")


def mutate(page: Page, arm: str) -> None:
    if arm == "resort":
        page.rows = list(reversed(page.rows))
    elif arm == "churn":
        # ONE IN AT THE TOP, THE OLDEST OUT. Count identical, order identical,
        # every index shifted by one.
        page.rows = [{"id": "INV-1005"}] + page.rows[:-1]
    elif arm == "drop-other":
        page.rows = [r for r in page.rows if r["id"] != "INV-1004"]
    elif arm == "drop-target":
        page.rows = [r for r in page.rows if r["id"] != "INV-1002"]
    elif arm == "insert-above":
        page.rows.insert(0, {"id": "INV-0999"})


# THE THREE ROW SHAPES. `pop` names one; `Page` takes the two facts apart.
POPS = {
    "witnessed": (True, True),    # <tr> rows carrying their own text
    "texty":     (False, True),   # a DIV grid: the text is on screen, and the
                                  # collector's record tag list does not reach
                                  # it, so `recordAtoms` is empty (#111)
    "bare":      (False, False),  # rows that render nothing but the button
}


def record(pop: str, target_ix: int, kind: str, line: bool = True) -> tuple:
    """Build the flow the way `Recorder.compile` would: a descriptor from the
    live entries, the postcondition the agent observed after the click, and
    the review line the recorder writes for an unwitnessed ordinal."""
    from core.flows.descriptor import unwitnessed_ordinal
    page = Page(IDS, *POPS[pop])
    ents = page.entries()
    tgt = build(ents[target_ix], ents)
    want = IDS[target_ix]
    page.click(str(100 + target_ix))
    exp: dict = {}
    if kind == "count":
        exp = {"query": {"selector": "#invoices tbody tr", "count": page.count()}}
    elif kind == "identity":
        exp = {"search": {"pattern": want, "absent": True},
               "url": "http://flow.test/invoices"}
    flow = Flow(name="loc", origin="http://flow.test", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": tgt}, expect=exp, on_fail="ask",
        review=[POSITIONAL_LINE] if (line and unwitnessed_ordinal(tgt)) else [])])
    return flow, tgt, want


async def one(pop: str, arm: str, kind: str, target_ix: int = 1,
              line: bool = True) -> dict:
    # A ROW THAT RENDERS NOTHING CANNOT BE ASSERTED ABOUT BY NAME, and scoring
    # that cell would be the vacuous-fixture trap (principle 11): the `absent`
    # check passes because the page has no text at all, not because the flow
    # was blind. The two facts -- no text to witness the descriptor, no text to
    # assert on -- are the same fact.
    if kind == "identity" and not POPS[pop][1]:
        return {"verdict": NA, "pop": pop, "arm": arm, "line": line,
                "assert": kind, "wanted": None, "deleted": [],
                "status": "", "reason": "rows render no text to assert on"}
    flow, tgt, want = record(pop, target_ix, kind, line)
    page = Page(IDS, *POPS[pop])
    mutate(page, arm)
    br = Bridge(page)

    async def call(name, inp):
        return await br(name, inp)

    async def entries_fn(tab):
        return page.entries()

    old_s, old_p = R.Run.SETTLE_MS, R.Run.POLL_MS
    R.Run.SETTLE_MS, R.Run.POLL_MS = 0, 1
    try:
        res = await R.start(flow, 1, call, entries_fn)
    finally:
        R.Run.SETTLE_MS, R.Run.POLL_MS = old_s, old_p

    said = bool(res.get("positional")) or "POSITION alone" in (res.get("reason") or "")
    if res["status"] == R.PASSED:
        got = page.deleted[0] if page.deleted else None
        v = CORRECT if got == want else (ANNOUNCED if said else SILENT)
    elif res["status"] == R.NEEDS:
        v = REFUSED
    else:
        v = DETECTED
    return {"verdict": v, "pop": pop, "arm": arm, "line": line,
            "assert": kind,
            "wanted": want, "deleted": list(page.deleted), "announced": said,
            "has_atoms": bool(tgt.get("atoms")), "has_ordinal": tgt.get("of"),
            "status": res["status"], "reason": res.get("reason", "")[:150]}


async def sweep() -> list:
    out = []
    for pop in POPS:
        for line in (True, False):
            # The witnessed population never carries the line (the recorder
            # writes it only for an unwitnessed ordinal), so running both arms
            # there would double-count one cell under two labels.
            if pop == "witnessed" and not line:
                continue
            for arm in ARMS:
                for kind in ASSERTS:
                    out.append(await one(pop, arm, kind, line=line))
    return out


def table(rows: list) -> None:
    print("\n%-11s %-12s %-9s %-9s  %s"
          % ("rows", "arm", "assert", "verdict", "deleted (wanted INV-1002)"))
    for r in rows:
        if r["verdict"] == NA:
            continue
        print("%-11s %-12s %-9s %-9s  %s"
              % (r["pop"] + ("" if r["pop"] == "witnessed"
                             else ("+line" if r["line"] else "")),
                 r["arm"], r["assert"], r["verdict"], r["deleted"] or "-"))
    print()
    VS = (CORRECT, ANNOUNCED, SILENT, REFUSED, DETECTED)

    def line(label, sub):
        sub = [r for r in sub if r["verdict"] != NA]
        if not sub:
            return
        print("%-12s %s" % (label, {v: sum(1 for r in sub if r["verdict"] == v)
                                    for v in VS}))
    for pop in POPS:
        for ln in (True, False):
            if pop == "witnessed" and not ln:
                continue
            line(pop + ("" if pop == "witnessed" else ("+line" if ln else "")),
                 [r for r in rows if r["pop"] == pop and r["line"] == ln])
    print()
    for kind in ASSERTS:
        line(kind, [r for r in rows if r["assert"] == kind])
    print()
    for arm in ARMS:
        line(arm, [r for r in rows if r["arm"] == arm])


# --------------------------------------------------------------------------
async def self_test() -> int:
    """THE FIRING PROOF, in BOTH directions.

    A probe of this shape fails two ways. It can report SILENT where nothing is
    wrong -- so the base arm must come back CORRECT, or every other row means
    nothing. And it can be unable to report SILENT at all, which a clean sweep
    would be indistinguishable from -- so the bare/resort/count cell, which the
    papers predict IS silent, must come back SILENT. Neither is assumed here:
    both are asserted, and a change that made the probe blind fails this.
    """
    bad = 0
    base = await one("witnessed", "base", "count")
    ok = base["verdict"] == CORRECT
    bad += 0 if ok else 1
    print("  CONTROL  base/witnessed/count -> %-9s want=CORRECT  %s"
          % (base["verdict"], "OK" if ok else "<-- WRONG"))
    fire = await one("bare", "resort", "count", line=False)
    ok = fire["verdict"] == SILENT
    bad += 0 if ok else 1
    print("  FIRING   resort/bare/count    -> %-9s want=SILENT   %s   deleted=%s"
          % (fire["verdict"], "OK" if ok else "<-- WRONG", fire["deleted"]))
    # ...and the SHIPPED mitigation must be visible, or the probe would report
    # a warning that exists as missing. The two differ by the review line
    # alone, which is finding C.
    ann = await one("bare", "resort", "count", line=True)
    ok = ann["verdict"] == ANNOUNCED
    bad += 0 if ok else 1
    print("  MITIG    resort/bare+line     -> %-9s want=ANNOUNCED %s"
          % (ann["verdict"], "OK" if ok else "<-- WRONG"))
    # ...and the harness must be able to see a REFUSAL, or "nothing refuses"
    # would read as a property of the runner rather than of the probe.
    ref = await one("witnessed", "insert-above", "count")
    ok = ref["verdict"] in (REFUSED, DETECTED, CORRECT)
    bad += 0 if ok else 1
    print("  REACH    insert-above/witnessed -> %-9s (any non-SILENT)  %s"
          % (ref["verdict"], "OK" if ok else "<-- WRONG"))
    print("SELF-TEST", "PASS" if not bad else "FAIL (%d)" % bad)
    return 0 if not bad else 1


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    if a.self_test:
        return await self_test()
    rows = await sweep()
    table(rows)
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print("wrote", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
