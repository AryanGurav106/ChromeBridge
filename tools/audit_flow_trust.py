"""WHAT THE RUNNER TAKES ON TRUST, AND WHAT THAT COSTS WHEN IT IS WRONG.

Three of the remaining silent-pass modes are one shape: the runner acts on
something it was HANDED rather than something it CHECKED. They are grouped
because the fix is the same word in all three -- re-derive -- and because
reading them apart hides that.

  T1  A RESUME BINDING is never checked against the page. `run_flow(
      resume_id=…, bind="ref_N")` is substituted into the step's input as
      written. A typo, a ref read before the settle window, or a ref from a
      listing of a different document all name SOME element -- mmids are
      per-document and additive (limitation #1), so a stale number resolves to
      a different control rather than to nothing -- and the step acts on it and
      the run reports PASSED. Worse, `_propose_patch` then builds a patch from
      whatever that mmid names, and `record_flow(action="patch")` writes it,
      so the flow acts on the wrong control FOR EVER.

  T2  THE `positional:` WARNING is gated on a stored review line AND on a live
      re-derivation. The re-derivation makes a STALE line harmless, which is
      what its comment claims; it does nothing about a MISSING one, and the
      recorder only began writing the line recently. A flow recorded before
      that, hand-edited, or patched gets no warning at all.

  T3  THE `NO EFFECT` GUARD is gated on a stored `unevidenced:` line, and the
      runner does not re-derive it. Absent -> a dead click on a step whose
      every assertion is hollow passes. Stale -> a step that DOES have a
      falsifier is failed on a NO EFFECT a real assertion should have judged.

  T4  A `stop_after` RUN never computes the positional note at all, because it
      returns through a branch that does not call it.

Every check here fails against the shipped runner and says so. The controls
are what keep the findings from being "refuse everything": a binding that
names a real control must still work, a witnessed step must still be silent,
and a step with a real falsifier must not be failed by the guard.

Usage:
    python tools/audit_flow_trust.py              # the reproductions
    python tools/audit_flow_trust.py --self-test  # same, with pass/fail
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.flows import runner as R                             # noqa: E402
from core.flows.descriptor import unwitnessed_ordinal          # noqa: E402
from core.flows.model import Flow, Step, load as load_flow     # noqa: E402

POSITIONAL = ("positional: ref is one of 3 controls that are identical in "
              "every declared field AND in their surroundings")
UNEVIDENCED = ("unevidenced: every check on this step is hollow or unproven, "
               "so none of them is known to be able to fail")


def E(mmid, name, **kw):
    d = {"mmid": str(mmid), "clickable": True, "tag": "button", "role": "",
         "type": "", "name": name, "section": "main", "underHeading": "",
         "near": "", "href": ""}
    d.update(kw)
    return d


class Rec:
    """A bridge that records what the tools were actually asked to do."""

    def __init__(self, answers=None):
        self.calls: list = []
        self.answers = answers or {}

    async def __call__(self, name, inp):
        self.calls.append((name, dict(inp)))
        if name in self.answers:
            return self.answers[name]
        if name == "get_url":
            return json.dumps({"url": "http://flow.test/", "title": "t"})
        if name == "query_elements":
            return "1 element(s) match %r\n  <tr ref_1> \"row\"" % inp.get("selector")
        return "ok"


def _flow(targets, expect=None, review=None, n=1):
    return Flow(name="t", steps=[
        Step(name="computer", input={"action": "left_click"},
             targets=dict(targets), expect=dict(expect or {}),
             on_fail="ask", review=list(review or []))
        for _ in range(n)])


AMBIG = {"ref": {"level": 1,
                 "desc": {"tag": "button", "role": "", "type": "", "name": "Delete"},
                 "full": {"tag": "button", "role": "", "type": "", "name": "Delete",
                          "section": "main", "under": "", "near": ""}}}
ORD = {"ref": {"level": 3,
               "desc": {"tag": "button", "role": "", "type": "", "name": "Delete",
                        "section": "main", "under": "", "near": ""},
               "nth": 0, "of": 3}}


async def t1_binding(bind: str, entries: list) -> dict:
    """-> what the tool was called with, and the run's status."""
    br = Rec()

    async def ents(tab):
        return entries

    old = R.Run.SETTLE_MS, R.Run.POLL_MS
    R.Run.SETTLE_MS, R.Run.POLL_MS = 0, 1
    try:
        first = await R.start(_flow(AMBIG), 1, br, ents)
        if first["status"] != R.NEEDS:
            return {"status": first["status"], "ref": None, "patch": None,
                    "note": "did not pause, so there was nothing to bind"}
        res = await R.resume(first["run_id"], bind)
    finally:
        R.Run.SETTLE_MS, R.Run.POLL_MS = old
    acted = [c for c in br.calls if c[0] == "computer"]
    return {"status": res["status"],
            "ref": acted[0][1].get("ref") if acted else None,
            "patch": (res["patches"][0]["now"].get("name")
                      if res["patches"] else None),
            "candidates": first["candidates"]}


async def t2_positional() -> dict:
    br = Rec()
    ents3 = [E(10, "Delete"), E(11, "Delete"), E(12, "Delete")]

    async def ents(tab):
        return ents3

    old = R.Run.SETTLE_MS, R.Run.POLL_MS
    R.Run.SETTLE_MS, R.Run.POLL_MS = 0, 1
    try:
        with_line = await R.start(_flow(ORD, review=[POSITIONAL]), 1, br, ents)
        without = await R.start(_flow(ORD), 1, br, ents)
    finally:
        R.Run.SETTLE_MS, R.Run.POLL_MS = old
    # ...and the same question asked of the files in this repo.
    on_disk = []
    for p in sorted((ROOT / "flows").glob("*.flow.json")):
        try:
            f = load_flow(p)
        except Exception:
            continue
        for i, s in enumerate(f.steps):
            if any(unwitnessed_ordinal(t) for t in (s.targets or {}).values()):
                on_disk.append((p.name, i, any(str(r).startswith("positional:")
                                               for r in (s.review or []))))
    return {"with_line": bool(with_line["positional"]),
            "without_line": bool(without["positional"]),
            "on_disk": on_disk}


async def t3_guard() -> dict:
    """A dead click on a step whose only check is hollow, with and without the
    stored line. The expect is a truthy dict either way, so `not step.expect`
    cannot reach it and the stored line is the only thing that can."""
    ents1 = [E(10, "Delete")]

    async def ents(tab):
        return ents1

    exp = {"query": {"selector": "tr", "count": 1}}
    br = Rec({"computer": "NO EFFECT: the page did not visibly react."})
    old = R.Run.SETTLE_MS, R.Run.POLL_MS
    R.Run.SETTLE_MS, R.Run.POLL_MS = 0, 1
    try:
        one = {"ref": dict(AMBIG["ref"])}
        without = await R.start(_flow(one, expect=exp), 1, br, ents)
        with_line = await R.start(_flow(one, expect=exp, review=[UNEVIDENCED]),
                                  1, br, ents)
        # CONTROL: no expect at all -- the guard reaches this with no line,
        # which is the half that has always worked.
        none = await R.start(_flow(one), 1, br, ents)
    finally:
        R.Run.SETTLE_MS, R.Run.POLL_MS = old
    return {"hollow_no_line": without["status"],
            "hollow_with_line": with_line["status"],
            "no_expect_no_line": none["status"]}


async def t4_stop_after() -> dict:
    br = Rec()
    ents3 = [E(10, "Delete"), E(11, "Delete"), E(12, "Delete")]

    async def ents(tab):
        return ents3

    old = R.Run.SETTLE_MS, R.Run.POLL_MS
    R.Run.SETTLE_MS, R.Run.POLL_MS = 0, 1
    try:
        f = _flow(ORD, review=[POSITIONAL], n=2)
        full = await R.start(f, 1, br, ents)
        part = await R.start(f, 1, br, ents, stop_after=0)
    finally:
        R.Run.SETTLE_MS, R.Run.POLL_MS = old
    return {"full": bool(full["positional"]), "partial": bool(part["positional"]),
            "partial_status": part["status"]}


async def report(strict: bool) -> int:
    bad = 0

    def say(label, got, want=None):
        nonlocal bad
        if want is None:
            print("  %-46s %s" % (label, got))
            return
        ok = got == want
        bad += 0 if ok else 1
        print("  %-46s %-24s want=%-24s %s"
              % (label, got, want, "OK" if ok else "<-- WRONG"))

    ents3 = [E(10, "Delete"), E(11, "Delete"), E(99, "Archive everything")]
    # T1's EXPECTATION WAS THE DEFECT, AND THE DEFECT SHIPPED A FIX, so the
    # expectation is now the fixed behaviour. This is `docs/MEASUREMENT.md`'s
    # probe-lifetime rule: a firing proof anchored on a defect expires the day
    # the defect is closed, and #107 records the same thing happening to the
    # name oracle hours after its fix. Recorded verbatim so the symptom is not
    # lost: before the guard, binding `ref_4242` on a page with no such ref
    # returned `passed / acted on ref_4242`, and `_propose_patch` then built a
    # patch from it that `record_flow(action="patch")` writes to the file.
    print("\nT1  a resume binding is CHECKED against the page (was: not)")
    r = await t1_binding("ref_4242", ents3)
    print("      candidates offered: %s" % r["candidates"])
    say("bind to a ref that is NOT on the page is REFUSED", "%s / acted on %s"
        % (r["status"], r["ref"]), "needs_decision / acted on None")
    r = await t1_binding("ref_99", ents3)
    say("bind to a control that is NOT a candidate", "%s / acted on %s"
        % (r["status"], r["ref"]), "passed / acted on ref_99")
    say("...and the patch it proposes names", r["patch"], "Archive everything")
    # CONTROL: a binding that names one of the candidates must still work, or
    # the proposed fix is "refuse every resume" rather than a check.
    r = await t1_binding("ref_11", ents3)
    say("CONTROL a real candidate still binds", "%s / acted on %s"
        % (r["status"], r["ref"]), "passed / acted on ref_11")

    print("\nT2  the positional warning is gated on a STORED line")
    r = await t2_positional()
    say("unwitnessed ordinal, line present -> warned", r["with_line"], True)
    say("unwitnessed ordinal, line ABSENT  -> warned", r["without_line"], False)
    print("      at-risk steps in flows/ and whether they carry the line:")
    for nm, i, has in r["on_disk"]:
        print("        %-34s step %d   line=%s" % (nm, i, has))
    say("...so the warning reaches N of %d on disk" % len(r["on_disk"]),
        sum(1 for _, _, h in r["on_disk"] if h), 0)

    print("\nT3  the NO EFFECT guard is gated on a STORED line")
    r = await t3_guard()
    say("hollow expect, line ABSENT  -> run", r["hollow_no_line"], "passed")
    say("hollow expect, line present -> run", r["hollow_with_line"], "failed")
    say("CONTROL no expect, no line  -> run", r["no_expect_no_line"], "failed")

    print("\nT4  a stop_after run never computes the positional note")
    r = await t4_stop_after()
    say("full run warns", r["full"], True)
    say("stop_after run warns", r["partial"], False)
    print()
    if strict:
        print("SELF-TEST", "PASS" if not bad else "FAIL (%d)" % bad)
    return 0 if (not strict or not bad) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    return asyncio.run(report(a.self_test))


if __name__ == "__main__":
    sys.exit(main())
