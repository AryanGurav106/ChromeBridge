"""Unit suite for the flow descriptor — naming a control so a recorded step survives.

Why this exists: a recorded step cannot store a ref. mmids are per-document and
additive (limitation #1, fix #5), so on the next run the number does not mean
"not found", it means SOME OTHER ELEMENT — a step that stores one is a step that
clicks the wrong thing and reports success, which is the #10/#11/#12 family.

Every check here has a negative control beside it, because the failure mode this
module can have is the quiet one: a descriptor that resolves to a plausible
wrong element looks exactly like a descriptor that works.

FD8 and FD12 are the two that matter. FD12 is the whole claim — survive a
re-render that renumbers every mmid. FD8 is the whole safety property — when
the crowd around the target changed, REFUSE rather than take the ordinal.

Run:  python tools/test_flows.py
"""

import asyncio
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core.flows.descriptor import (  # noqa: E402
    ALT, FULL, LEVELS, Unresolved, build, fields, resolve, unwitnessed_ordinal,
)
from core.flows import model as FM  # noqa: E402
from core.flows.model import Flow, Step  # noqa: E402
from core.flows import secrets as FS  # noqa: E402
from core.flows.recorder import (  # noqa: E402
    NO_EFFECT as FR_NO_EFFECT, REFUSALS as FR_REFUSALS, Recorder,
    no_effect as FR_no_effect, query_total, refused as FR_refused, search_hits,
)  # noqa: E402
from core.flows.runner import FAILED, NEEDS, PASSED, Run, resume, start  # noqa: E402

# TEST-ONLY TIMING. `SETTLE_MS` is the window a target or a postcondition gets
# to BECOME true (#55, #59); the fixtures deliberately present controls that
# will never appear, so at the shipped 6s each of those waits out the full
# bound. Lowered here, not in the product: the behaviour under test is the
# retry, not the duration.
Run.SETTLE_MS = 300
Run.POLL_MS = 50

sys.path.insert(0, str(ROOT / "tools"))
from _extract import extract  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  - {detail}" if detail else ""))


def E(mmid, tag="button", role="", name="", type_="", placeholder="",
      section="", under="", value="", disabled=False, clickable=True,
      editable=False, text="", href="", atoms=None):
    """One collector entry, in the shape _collectInteractivePage(structured) emits."""
    return {
        "mmid": mmid, "tag": tag, "role": role, "name": name, "label": "",
        "type": type_, "placeholder": placeholder, "section": section,
        "underHeading": under, "value": value, "text": text,
        "disabled": disabled, "clickable": clickable, "editable": editable,
        "href": href, "recordAtoms": atoms,
    }


def _as_l(v):
    return [] if v is None else (list(v) if isinstance(v, list) else [v])


def main():
    # ---------------------------------------------------------------- build
    page = [
        E(1, "button", name="Save"),
        E(2, "button", name="Cancel"),
        E(3, "input", type_="email", placeholder="you@example.com",
          section="form", editable=True, clickable=False),
    ]
    t = build(page[0], page)
    check("FD1 a uniquely-named control gets the CHEAPEST descriptor that resolves",
          t["level"] == 1 and t["desc"].get("name") == "Save", f"level={t['level']}")
    check("FD1b ...and therefore does NOT carry section/heading, which a rename "
          "elsewhere on the page would otherwise break",
          "under" not in t["desc"] and "section" not in t["desc"],
          f"desc keys={sorted(t['desc'])}")

    # Two controls sharing a name, separated by the landmark they sit in.
    dup = [
        E(10, "button", name="Delete", section="main", under="Drafts"),
        E(11, "button", name="Delete", section="main", under="Published"),
    ]
    t2 = build(dup[0], dup)
    check("FD2 a shared name escalates to section/heading rather than giving up",
          t2["desc"].get("under") == "Drafts" and "nth" not in t2,
          f"level={t2['level']} nth={t2.get('nth')}")
    check("FD2b ...and stops THERE rather than climbing to near=, which costs a "
          "field for nothing once the heading already resolved it",
          "near" not in t2["desc"], f"desc keys={sorted(t2['desc'])}")

    # Identical in every declared field: only an ordinal can separate them.
    rows = [E(20 + i, "button", name="Edit", section="main", under="Rows")
            for i in range(4)]
    t3 = build(rows[2], rows)
    check("FD3 controls identical in every DECLARED field fall back to an ordinal",
          t3.get("nth") == 2 and t3.get("of") == 4,
          f"nth={t3.get('nth')} of={t3.get('of')}")

    # -------------------------------------------------------------- resolve
    check("FD4 a level-1 descriptor resolves to the one element it names",
          resolve(t, page) == "1")
    check("FD5 zero matches refuses, and NAMES the descriptor it looked for "
          "(#24: refuse and name the candidates, never guess)",
          _raises(lambda: resolve(t, [page[1], page[2]]), "Save"))

    t_noord = {"level": FULL, "desc": dict(t3["desc"])}
    check("FD6 several matches with no recorded ordinal refuses AND hands back "
          "the candidates, so the refusal is actionable (#39)",
          _raises(lambda: resolve(t_noord, rows), "4 elements match",
                  want_candidates=4))

    check("FD7 the ordinal resolves when the crowd is unchanged",
          resolve(t3, rows) == "22")

    # ---- FD8: THE safety property -----------------------------------------
    # A row inserted ABOVE the target shifts every ordinal. Taking nth here
    # would act on a different element and report success.
    grown = [E(19, "button", name="Edit", section="main", under="Rows")] + rows
    ok8 = _raises(lambda: resolve(t3, grown), "but 4 did when")
    check("FD8 a CHANGED crowd refuses instead of taking the ordinal — a row "
          "added above the target must not silently redirect the click", ok8)
    check("FD8b ...and the control: an UNCHANGED crowd still resolves, so the "
          "guard is not simply refusing everything",
          resolve(t3, list(rows)) == "22")

    # FD8c is the case 17 green checks missed and tools/audit_flow_resolve.py
    # found: the crowd SHRINKS TO EXACTLY ONE. A `len(hits) == 1` fast path
    # ahead of the crowd-check returns the survivor without ever reading the
    # recorded ordinal, so "the 1st of 2" binds to the OTHER one. Measured at
    # 7.9% silent mis-binds across the corpus before the order was fixed.
    pair = [E(30, "button", name="Search", section="nav"),
            E(31, "button", name="Search", section="nav")]
    t_pair = build(pair[0], pair)
    check("FD8c a crowd that SHRANK TO ONE refuses — the survivor is not known "
          "to be the element the step recorded",
          t_pair.get("of") == 2
          and _raises(lambda: resolve(t_pair, [pair[1]]), "1 element(s) match"))
    check("FD8d ...and the control: a step that recorded NO ordinal, because it "
          "was unique, still resolves against a single match",
          resolve(build(page[0], page), [page[0]]) == "1")

    # ---- FA10: THE CONTENT WITNESS -----------------------------------------
    # The ordinal's remaining hole, measured. #72 added the self+anchor witness
    # and left 52.6% of ordinal-bearing descriptors with nothing; #83 measured
    # a content witness over 39 frozen sites and found it takes coverage to
    # 69.0% and cuts re-sort WRONG from 11.6% to 0.4%, and a DIFFERENT record
    # being deleted from 13.8% correct to 96.3%.
    #
    # `recordAtoms` is the text of the DECLARED record a control sits in --
    # `tr,li,dl,article,figure,fieldset`, the same set `_climbTo` uses (#47).
    # Structured array only, so it costs the agent nothing.
    # A refusal is a legitimate OUTCOME here, not a crash. Letting it propagate
    # made the ablation unreadable: the old code refuses where the new one
    # resolves, the suite aborted at that point, and the controls below never
    # ran — so the arm could not show that they pass in BOTH arms, which is the
    # only thing that makes them controls.
    def _res(t, ents):
        try:
            return resolve(t, ents)
        except Unresolved:
            return "REFUSED"
        except Exception as exc:                                  # noqa: BLE001
            return f"RAISED {type(exc).__name__}"

    def _row(n, num, firm):
        at = [f"INV-{num}", firm, "Delete"]
        return [E(n, "button", name="Delete", section="main", under="Invoices",
                  atoms=at)]

    inv = _row(10, 1001, "Acme") + _row(20, 1002, "Globex") + _row(30, 1003, "Initech")
    t_at = build(inv[0], inv)
    check("FA10 an ordinal records the text its own record carries, when that "
          "text is unique within the crowd",
          t_at.get("atoms") == ["Acme", "INV-1001"],
          f"atoms={t_at.get('atoms')}")
    # THE RE-SORT. Same elements, same declarations, same `of` -- the one
    # mutation the crowd-check cannot see, and the one the ordinal gets wrong.
    resorted = _row(30, 1003, "Initech") + _row(20, 1002, "Globex") + _row(10, 1001, "Acme")
    check("FA10b a re-sorted crowd resolves to the element that was RECORDED, "
          "not to the one now standing at the recorded position",
          _res(t_at, resorted) == "10",
          f"-> {_res(t_at, resorted)} (want 10; the ordinal would give 30)")
    # A DIFFERENT RECORD DELETED. The crowd is now 2 where 3 were recorded, so
    # the positional path refuses outright. Atoms never needed the crowd to be
    # the same size.
    dropped = _row(10, 1001, "Acme") + _row(30, 1003, "Initech")
    check("FA10c a DIFFERENT record being removed does not cost a turn — the "
          "witness names the member by its own content, not by crowd size",
          _res(t_at, dropped) == "10",
          f"-> {_res(t_at, dropped)}")
    # INTERSECTION, NOT EQUALITY: one cell changing must not break the step.
    edited = (_row(10, 1001, "Acme Ltd (renamed)") + _row(20, 1002, "Globex")
              + _row(30, 1003, "Initech"))
    check("FA10d one cell of the record changing does not break it — the other "
          "atoms still name the member (equality would refuse on every edit)",
          _res(t_at, edited) == "10", f"-> {_res(t_at, edited)}")
    # THE CONTROLS. These are what stop "always resolve by atoms" and "record
    # atoms for everything" from passing the four above.
    check("FA10e CONTROL: an unchanged page resolves to the same element, so "
          "this did not change the ordinary case",
          _res(t_at, inv) == "10", f"-> {_res(t_at, inv)}")
    gone = [E(10, "button", name="Delete", section="main", under="Invoices",
              atoms=["INV-9999", "Umbrella", "Delete"]),
            E(20, "button", name="Delete", section="main", under="Invoices",
              atoms=["INV-1002", "Globex", "Delete"]),
            E(30, "button", name="Delete", section="main", under="Invoices",
              atoms=["INV-1003", "Initech", "Delete"])]
    _got = _res(t_at, gone)
    _refused = _got == "REFUSED"
    # NOT A CONTROL, and labelling it one would have been wrong. It FAILS
    # against the pre-fix resolver, because without atoms the positional path
    # finds the crowd unchanged and binds position 0 — which is the mis-bind.
    # So this is a third finding, not a both-arms invariant. Third time today a
    # "control" turned out to be a finding on ablation (OR2, UI2b, this), which
    # is the argument for ablating the controls and not only the fixes.
    check("FA10f when the identifying text is GONE it REFUSES rather than "
          "falling back to the ordinal — falling back would reinstate the "
          "exact silent mis-bind the atoms exist to stop",
          _refused, "refused" if _refused else f"bound to {_got}")
    # A control with no DECLARED record carries nothing, and must behave today's
    # way. Without this, "atoms for everything" would satisfy FA10-FA10d.
    plain = [E(40, "button", name="Delete", section="main", under="Invoices"),
             E(50, "button", name="Delete", section="main", under="Invoices")]
    t_pl = build(plain[0], plain)
    check("FA10g CONTROL: a control with no declared record records no atoms "
          "and is resolved exactly as it is today",
          t_pl.get("atoms") is None and t_pl.get("of") == 2
          and _res(t_pl, plain) == "40",
          f"atoms={t_pl.get('atoms')} of={t_pl.get('of')}")
    # An atom SHARED across the crowd says which one? Nothing. It must not be
    # recorded, for the same reason #72 requires the self+anchor witness to be
    # unique: a field that looks like a safeguard and is not.
    shared = [E(60, "button", name="Delete", atoms=["Delete", "Row"]),
              E(70, "button", name="Delete", atoms=["Delete", "Row"])]
    t_sh = build(shared[0], shared)
    check("FA10h CONTROL: an atom every member shares is not recorded — it "
          "cannot say which one was meant",
          t_sh.get("atoms") is None, f"atoms={t_sh.get('atoms')}")

    # FA10i — THE WARNING MUST NOT LIE ABOUT THE FIX. `unwitnessed_ordinal`
    # drives the record-time note, and it only looked at `witness`. Caught on
    # the FIRST live recording after atoms shipped: a step carrying
    # ["Acme Ltd", "INV-1001"] was still told it "is pinned by POSITION alone".
    # That is C15's class -- a message asserting something the code can check
    # and did not -- and it was mine, hours old.
    check("FA10i a step with atoms is NOT reported as pinned by position alone",
          not unwitnessed_ordinal(t_at), f"atoms={t_at.get('atoms')}")
    check("FA10j CONTROL: a step with NEITHER witness still is, so this did not "
          "simply silence the warning",
          unwitnessed_ordinal({"of": 3, "nth": 0}), "no witness, no atoms")

    # ---- FA10k/FA10l: THE RECORD IS GONE AND A STRANGER SHARES A WORD ------
    # The atoms branch is the only binding path that ignores crowd COMPOSITION,
    # and it RETURNS before the `len(hits) != of` check that would have caught
    # this (line order is load-bearing: atoms at ~599, composition at ~602).
    # Safe for a re-sort, which is what it was built for; unsafe when the
    # target's OWN record is gone, because it binds on INTERSECTION so one
    # shared token decides it. The ordinal path REFUSED this case before atoms
    # existed, so it was a regression introduced by the fix for the PREVIOUS
    # silent mis-bind. Reproduced against the shipped resolver by
    # tools/audit_atoms_safety.py, which reported WRONG on both of these.
    # docs/research/FLOW-SILENT-BIND-2026-11.md
    def _inv(n, num, firm, status="Open"):
        return [E(n, "button", name="Delete", section="main", under="Invoices",
                  atoms=[f"INV-{num}", firm, status, "Delete"])]

    _iv = _inv(10, 1001, "Acme", "Paid") + _inv(20, 1002, "Globex") \
        + _inv(30, 1003, "Initech")
    _t0 = build(_iv[0], _iv)
    _g0 = _inv(20, 1002, "Globex") + _inv(30, 1099, "Delta", "Paid")
    check("FA10k a record that is GONE does not bind to a stranger sharing one "
          "word of it, once the crowd has CHANGED SIZE",
          _res(_t0, _g0) == "REFUSED", f"-> {_res(_t0, _g0)}")

    _t1 = build(_iv[1], _iv)
    _g1 = _inv(10, 1001, "Acme", "Paid") + _inv(30, 1099, "Delta", "Globex")
    check("FA10l ...including when the stranger lands at the RECORDED index, "
          "where the `moved` note does not fire either",
          _res(_t1, _g1) == "REFUSED", f"-> {_res(_t1, _g1)}")

    # THE TWO CONTROLS. Without them "refuse whenever the crowd changed size"
    # and "refuse whenever an atom is missing" both satisfy the two above while
    # deleting the tolerance #83 built the intersection rule for.
    _c0 = _inv(10, 1001, "Acme", "Paid") + _inv(30, 1003, "Initech")
    check("FA10m CONTROL: a DIFFERENT record removed still resolves — the gate "
          "must not be 'refuse whenever the crowd changed size'",
          _res(_t0, _c0) == "10", f"-> {_res(_t0, _c0)}")
    _c1 = _inv(10, 1001, "Acme", "Overdue") + _inv(20, 1002, "Globex") \
        + _inv(30, 1003, "Initech")
    check("FA10n CONTROL: a cell changing on an UNCHANGED crowd still resolves",
          _res(_t0, _c1) == "10", f"-> {_res(_t0, _c1)}")

    # ---- FD26: AN ORDINAL COUNTED ACROSS FRAMES ---------------------------
    # Surface opened the same day by 97efc75 (#94), which put cross-frame
    # entries into the structured array the recorder describes from; before it,
    # the step was dropped at compile with a CROSS-ORIGIN explanation.
    # `collectCrossFrames` forces section 'iframe', so that rung cannot
    # separate two frames, and the ordinal's declared basis -- document order --
    # does not exist across a frame boundary: entries are concatenated in
    # whatever order chrome.webNavigation.getAllFrames returned. A page
    # embedding one widget twice (saved-card and new-card payment frames) is a
    # crowd of identical descriptors whose only discriminator is that order.
    def _F(fid, n, name):
        return E(f"f{fid}:{n}", "button", name=name, section="iframe")

    _two = [_F(12, 3, "Pay now"), _F(17, 3, "Pay now")]
    _tf = build(_two[0], _two)
    check("FD26 an ordinal counted across FRAMES refuses — cross-frame entries "
          "are concatenated in enumeration order, which is not document order",
          _res(_tf, _two) == "REFUSED", f"-> {_res(_tf, _two)}")
    _one = [_F(12, 3, "Pay now"), _F(12, 5, "Pay now")]
    _t1f = build(_one[0], _one)
    check("FD26b CONTROL: a crowd INSIDE one frame still uses its ordinal — "
          "this is not 'refuse anything carrying an f<n>: ref'",
          _res(_t1f, _one) == "f12:3", f"-> {_res(_t1f, _one)}")
    _top = [E("3", "button", name="Pay now"), E("5", "button", name="Pay now")]
    _tt = build(_top[0], _top)
    check("FD26c CONTROL: a top-document crowd is untouched",
          _res(_tt, _top) == "3", f"-> {_res(_tt, _top)}")

    # FD21 — EVERY `via` THE DESCRIPTOR EMITS MUST BE HANDLED BY THE RUNNER.
    # The consumer branched on `via == "position"` and treated EVERYTHING else
    # as an href-alternate note, reading `n["alt"]`. When the content witness
    # added `via: "atoms"` that raised `KeyError: 'alt'` INSIDE a replay — and
    # no fixture caught it, because every check drove `resolve()` directly and
    # none came back through the runner. #19/#30's untested link, one layer
    # over, so the guard is the FD19 shape: pin the producer against the file
    # that consumes it.
    _desc_src = (ROOT / "core" / "flows" / "descriptor.py").read_text("utf-8")
    _run_src = (ROOT / "core" / "flows" / "runner.py").read_text("utf-8")
    _vias = set(re.findall(r'"via":\s*"([a-z]+)"', _desc_src))
    _unhandled = sorted(v for v in _vias if f'"{v}"' not in _run_src)
    check("FD21 every note kind descriptor.py emits is named in runner.py — a "
          "new one must not fall into an else that reads a key it lacks",
          _vias and not _unhandled,
          f"emits={sorted(_vias)} unhandled={_unhandled}")
    check("FD21b CONTROL: the detector finds the kinds at all, so 'no unhandled' "
          "is not vacuous",
          len(_vias) >= 2, f"found {sorted(_vias)}")

    # ---- FD20: the mutation the crowd-check CANNOT see ---------------------
    # Every FD8 case changes the crowd's COMPOSITION. A re-sorted table changes
    # none of it -- same elements, same declarations, same `of` -- so the
    # ordinal was taken and named a different row. Measured by adding a
    # `reorder` mutation to tools/audit_flow_resolve.py, which had never had
    # one: 94.4% WRONG, 0% REFUSED, with no signal of any kind. The live shape
    # is a flow that clicks Delete on the first invoice row, a sort flipping to
    # newest-first, and the replay deleting a different invoice and reporting
    # PASSED because "one fewer row" still holds.
    def _inv(n, num):
        return [E(n, "a", name=f"Invoice {num}", href=f"/i/{num}",
                  section="main", under="Invoices"),
                E(n + 1, "button", name="Delete", section="main", under="Invoices")]

    table = _inv(10, 1001) + _inv(20, 1002) + _inv(30, 1003)
    t_del = build(table[1], table)
    check("FD20 an ordinal records what tells its member from the rest of the "
          "crowd — here the invoice link its own row carries",
          t_del.get("of") == 3 and t_del.get("nth") == 0
          and (t_del.get("witness") or {}).get("after") == ["a||Invoice 1001"],
          f"witness={t_del.get('witness')}")
    check("FD20b CONTROL: an unchanged page still resolves, so the witness is "
          "not simply refusing everything",
          resolve(t_del, table) == "11")

    resorted = _inv(10, 1003) + _inv(20, 1002) + _inv(30, 1001)
    _moved: list = []
    check("FD20c a RE-SORTED list binds to the element the step recorded, at its "
          "new position — not to whatever now sits at the recorded index",
          resolve(t_del, resorted, _moved) == "31",
          f"bound {resolve(t_del, resorted)}; before this it bound 11")
    check("FD20d ...and the run is TOLD the position moved, because the ordinal "
          "in the file is now stale",
          len(_moved) == 1 and _moved[0]["via"] == "position"
          and _moved[0]["nth"] == 0 and _moved[0]["now"] == 2, str(_moved))

    gone = (_inv(10, 2001) + _inv(20, 2002) + _inv(30, 2003))
    check("FD20e when nothing in the crowd carries what identified the target, "
          "REFUSE and name the candidates rather than take the position",
          _raises(lambda: resolve(t_del, gone), "no longer evidence",
                  want_candidates=3))

    # The residue, pinned so it is not mistaken for coverage: when the crowd is
    # identical in every declared field AND in its surroundings, nothing the
    # collector emits separates the members. No witness is recorded, which is
    # what makes the record-time warning mean something -- a witness stored for
    # every crowd would be false comfort on ~59% of them.
    bare = [E(40 + i, "button", name="Delete", section="main", under="Rows")
            for i in range(3)]
    t_bare = build(bare[0], bare)
    check("FD20f CONTROL: a crowd with nothing to distinguish it records NO "
          "witness, rather than a shared one that would look like a safeguard",
          t_bare.get("of") == 3 and "witness" not in t_bare,
          str(sorted(t_bare)))
    try:
        from core.flows.descriptor import unwitnessed_ordinal as _unwit  # noqa: E402
        _ok20g = _unwit(t_bare) and not _unwit(t_del) and not _unwit(t)
    except ImportError as exc:
        _ok20g, _unwit = str(exc), None
    check("FD20g ...and that case is DETECTABLE, so the recorder can say so at "
          "the one moment it is cheap to act on", _ok20g is True, str(_ok20g))

    # ---- FD9/FD10: what identity must NOT depend on ------------------------
    typed = [dict(e) for e in page]
    typed[2]["value"] = "ada@example.com"
    t_in = build(page[2], page)
    check("FD9 value is not identity: a field still resolves after the flow has "
          "typed into it (#6 — value is CURRENT CONTENTS)",
          resolve(t_in, typed) == "3")

    off = [dict(e) for e in page]
    off[0]["disabled"] = True
    check("FD10 state is not identity: a control a step is about to assert on "
          "still resolves once that state changes",
          resolve(t, off) == "1")

    # ---- FD11: the pool is the collector's own answer ----------------------
    noise = page + [E(99, "div", name="Save", clickable=False, editable=False)]
    check("FD11 a non-targetable entry sharing the name creates no phantom tie "
          "(#18 — asking 'is this a control' a second way was 60% of the gap)",
          resolve(t, noise) == "1")

    # ---- FD12: THE claim ---------------------------------------------------
    # Re-render: same page, every mmid renumbered. A stored ref is now wrong; a
    # stored XPath may be wrong; a declaration is not.
    rerendered = [dict(e, mmid=e["mmid"] + 500) for e in page]
    check("FD12 a descriptor survives a re-render that renumbers every mmid — "
          "the property a stored ref and a stored DOM path do not have",
          resolve(t, rerendered) == "501")
    check("FD12b ...including when the ordinal is doing the work",
          resolve(t3, [dict(e, mmid=e["mmid"] + 500) for e in rows]) == "522")

    # ---- FD14: the cheap/full tie-break ------------------------------------
    # build() stores the CHEAPEST descriptor that resolved, so a heading rename
    # cannot break a step whose name was already unique. The cost is that a
    # same-named control appearing elsewhere later makes it ambiguous --
    # measured at 54% of targets by audit_flow_resolve's twin-elsewhere
    # mutation. Carrying the full descriptor as a tie-break bought all of that
    # back (54% refused -> 0%) with no new mis-binds.
    solo = [E(40, "button", name="Export", section="main", under="Reports")]
    t_solo = build(solo[0], solo)
    check("FD14 a uniquely-named control records the cheap descriptor AND the "
          "full one, so a later collision can be narrowed instead of escalated",
          "under" not in t_solo["desc"] and t_solo["full"]["under"] == "Reports")
    later = solo + [E(41, "button", name="Export", section="footer", under="Legal")]
    check("FD14b ...and when that collision happens the step still resolves, to "
          "the element it was recorded for",
          resolve(t_solo, later) == "40")
    both = solo + [E(42, "button", name="Export", section="main", under="Reports")]
    check("FD14c ...but the control: when the FULL descriptor is ambiguous too, "
          "it still refuses rather than taking the first",
          _raises(lambda: resolve(t_solo, both), "match"))

    # ---- FD13: fields() normalisation --------------------------------------
    check("FD13 label fills the identity slot when name is empty, and tag is "
          "lowercased, so a descriptor built from either side matches",
          fields({"tag": "BUTTON", "label": "Submit"})["name"] == "Submit"
          and fields({"tag": "BUTTON"})["tag"] == "button")

    # ------------------------------------------------------------------ FA
    # The href ALT key (#61). Measured first, and the measurement REFUTED the
    # obvious design: href is a WORSE primary key than the accessible name
    # (62.1% unique against 79.2% across 28 frozen sites, lower on 22 of 28),
    # so it is a fallback and never a rung. These pin that it rescues #59's
    # case, plus the five controls that keep it from being a licence to guess.
    nav = [
        E(10, "a", name="Records 38", href="/pipeline/records",
          section="nav", under="Fundraising Pipeline"),
        E(11, "a", name="Contacts 9", href="/pipeline/contacts",
          section="nav", under="Fundraising Pipeline"),
        E(12, "button", name="Add record"),
    ]
    t = build(nav[0], nav)
    check("FA1 a link records its declared destination as an ALTERNATE key, "
          "beside the name descriptor rather than instead of it",
          t["desc"]["name"] == "Records 38"
          and t.get("alt") == {"tag": "a", "role": "", "type": "",
                               "href": "/pipeline/records"})

    # #59's live failure, exactly: AccName 2F concatenates a badge that is a
    # descendant, so adding a record rewrites the identity.
    later = [dict(nav[0], name="Records 43"), nav[1], nav[2]]
    notes = []
    check("FA2 a name carrying live data can change and the step still resolves "
          "— #59's 'Records 38' -> 'Records 43', which a rebind could only "
          "ever re-break at 44",
          resolve(t, later, notes) == "10")
    check("FA2b ...and the run is TOLD it matched on the destination, because a "
          "step that resolved on a different key than it recorded is not a "
          "clean pass",
          len(notes) == 1 and notes[0]["via"] == "href"
          and notes[0]["was"]["name"] == "Records 38")

    clean = []
    check("FA3 CONTROL: a step whose recorded descriptor still matches reports "
          "NOTHING — a note that fired on every run would be the noise #15 "
          "priced",
          resolve(t, nav, clean) == "10" and clean == [])

    gone = [nav[1], nav[2]]
    check("FA4 CONTROL: the link is GONE, so the destination names nothing and "
          "the step still refuses — the fallback is a second key, not a licence "
          "to pick something",
          _raises(lambda: resolve(t, gone, []), "no element on the page matches"))

    twinned = [dict(nav[0], name="Records 43"),
               E(13, "a", name="Records", href="/pipeline/records"),
               nav[1], nav[2]]
    check("FA5 CONTROL: two links to the same destination is ambiguous, so it "
          "refuses rather than taking the first",
          _raises(lambda: resolve(t, twinned, []), "no element on the page matches"))

    shared = [E(20, "a", name="Open", href="/x"), E(21, "a", name="Open", href="/x")]
    check("FA6 CONTROL: an href shared by two links is recorded as no alternate "
          "at all — storing it would only produce a second ambiguous refusal "
          "after the first",
          build(shared[0], shared).get("alt") is None)

    div = [E(30, "div", name="Pretend link", href="/elsewhere"),
           E(31, "button", name="Other")]
    check("FA7 CONTROL: href is read as a DESTINATION only on <a>/<area>, where "
          "HTML says that is what it means — on a div the attribute declares "
          "nothing (#27/#28's rule against class-substring guesses)",
          build(div[0], div).get("alt") is None)

    nohref = [E(40, "a", name="Plain"), E(41, "button", name="Other")]
    check("FA8 CONTROL: a link with no href carries no alternate, so nothing "
          "matches on the empty string",
          build(nohref[0], nohref).get("alt") is None)

    # The extension is installed BY HAND, so a version skew between it and the
    # server is the normal condition rather than an edge case (that is why the
    # handshake carries PROTOCOL_VERSION at all). `href` only exists at
    # detail="brief", so a flow recorded with an alternate can be replayed by a
    # stack that does not supply one -- and the only acceptable answer there is
    # the behaviour that shipped before the alternate existed.
    stripped = [{k: v for k, v in e.items() if k != "href"} for e in later]
    check("FA9 DEGRADATION: entries carrying no href at all fall back to the "
          "recorded descriptor and refuse exactly as they did before the "
          "alternate existed — never to a match on the empty string",
          _raises(lambda: resolve(t, stripped, []), "no element on the page matches"))
    check("FA9b ...and the same stripped entries still resolve a step whose "
          "recorded NAME matches, so the degradation costs nothing else",
          resolve(t, [{k: v for k, v in e.items() if k != "href"} for e in nav],
                  []) == "10")

    # ------------------------------------------------------------------ FO
    # `on_fail` declared THREE values and the runner implemented two. A flow
    # asking for the third silently got "ask" -- the same quiet fallthrough
    # that kept `delta` dead for its whole life (#30). It was closed by
    # DELETING the value, not by implementing it: an automatic heal means
    # ranking candidates and binding to the winner, which the three rules at
    # the top of runner.py forbid and which #24 removed from the submit picker.
    for v in FM.ON_FAIL:
        check(f"FO1 on_fail={v!r} round-trips through save and load",
              FM.Step.from_json({"name": "computer", "on_fail": v}).on_fail == v)
    check("FO1b an omitted on_fail still defaults to 'ask'",
          FM.Step.from_json({"name": "computer"}).on_fail == "ask")

    try:
        FM.Step.from_json({"name": "computer", "on_fail": "heal"})
        _of_msg = None
    except ValueError as exc:
        _of_msg = str(exc)
    check("FO2 an on_fail this build does not implement is REFUSED at load, "
          "naming the valid set — before, it quietly became 'ask'",
          _of_msg and "heal" in _of_msg and "ask, fail" in _of_msg,
          (_of_msg or "ACCEPTED SILENTLY")[:90])

    # FO3: the tripwire. A value the runner branches on that is NOT in ON_FAIL
    # is the defect this entry fixed, pointed the other way -- the enum would
    # say one thing and the code another (#21, one concept one spelling).
    _rsrc = (ROOT / "core" / "flows" / "runner.py").read_text(encoding="utf-8")
    _branched = set(re.findall(r"step\.on_fail\s*[!=]=\s*[\"']([^\"']+)[\"']", _rsrc))
    check("FO3 every on_fail value the RUNNER branches on is in ON_FAIL",
          _branched <= set(FM.ON_FAIL),
          f"runner branches on {sorted(_branched)}; ON_FAIL={list(FM.ON_FAIL)}")

    # FO4: and no flow ON DISK carries a dead value, which is what would make
    # a committed test file unloadable by the build that reads it.
    _bad_flows = []
    for _fp in sorted((ROOT / "flows").glob("*.flow.json")):
        try:
            for _st in (json.loads(_fp.read_text(encoding="utf-8")).get("steps") or []):
                if (_st.get("on_fail") or "ask") not in FM.ON_FAIL:
                    _bad_flows.append(f"{_fp.name}:{_st.get('on_fail')}")
        except Exception as exc:
            _bad_flows.append(f"{_fp.name}:unreadable({type(exc).__name__})")
    check("FO4 no recorded flow on disk declares an on_fail this build refuses",
          not _bad_flows, f"{_bad_flows[:4]}" if _bad_flows else "all loadable")

    # ---- FD19: the REFUSAL markers, pinned against their emitters ---------
    # The runner stops a step whose tool REPORTED that nothing happened. Those
    # are strings this repo emits, so the guard is a contract with ourselves --
    # the same family as FD17's two parsers, and mitigated the same way. A
    # reworded message must fail a TEST, not silently disarm the guard: before
    # this existed, a click reported `*** NOT DELIVERED` left the flow PASSING
    # whenever the step carried no postcondition.
    _emitters = ((ROOT / "mcp_server.py").read_text(encoding="utf-8")
                 + (ROOT / "extension" / "background.js").read_text(encoding="utf-8"))
    _orphan = [m for m in FR_REFUSALS if m not in _emitters]
    check("FD19 every refusal marker the runner watches for is a string the "
          "server or the extension really emits",
          not _orphan, f"NOT EMITTED ANYWHERE: {_orphan}" if _orphan
          else f"{len(FR_REFUSALS)} marker(s) all present")

    # FD19g -- THE SEVENTH MARKER, found by auditing rather than by a failure.
    # `recorder.py` watches `get_url`'s result for "IN FLIGHT" to avoid
    # compiling a read taken mid-navigation into a flow (#63's stale-url
    # defect). That is the same class as the NOT DONE / NO EFFECT tokens above
    # and was pinned by nothing: the only other occurrence is a FIXTURE that
    # supplies its own copy of the string, so rewording the emitter in
    # mcp_server.py would leave every test green while the recorder silently
    # stopped detecting an in-flight read -- exactly what FD19 exists to stop,
    # one marker over.
    _srv_src = (ROOT / "mcp_server.py").read_text(encoding="utf-8")
    _rec_src = (ROOT / "core" / "flows" / "recorder.py").read_text(encoding="utf-8")
    _watches = "IN FLIGHT" in _rec_src
    _emits = 'is IN FLIGHT ' in _srv_src
    check("FD19g the in-flight marker the recorder watches for is a string "
          "mcp_server really emits (a fixture's own copy pins nothing)",
          _watches and _emits,
          f"recorder watches={_watches} mcp_server emits={_emits}")

    # FD19h -- PRESENT IS NOT REACHABLE, and that is the whole finding.
    # FD19e pins that the NO EFFECT token exists in background.js. It existed
    # in exactly ONE place: the `click` op. `mcp_server.py` never calls `click`
    # -- every flow step and every agent click goes through `computer`, which
    # dispatches to `computerOp`, and that function had no effect comparison at
    # all. So the dead-click guard could not fire for any op a flow uses, and
    # an uninformed audit measured 11 of 110 recorded steps as exactly the
    # population it exists for. A check that pins PRESENCE while the thing is
    # unreachable is #30's class inside a check written to prevent #30's class.
    _ops_called = set(re.findall(r'b\.call\("([a-z_]+)"', _srv_src))
    # SLICED WITH `_extract`, the project's comment/string/regex-aware slicer.
    # A naive scan for the next "\n}" ended the function at line 1984 of a body
    # that runs past 2100, because a multi-line template literal contains one --
    # so the check reported "not in computerOp" for code that is.
    _bgsrc2 = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
    _computer_op = extract("computerOp", _bgsrc2)
    check("FD19h the NO EFFECT token is emitted by `computerOp` -- the function "
          "behind the only click op mcp_server actually calls -- not merely "
          "present somewhere in the file",
          FR_NO_EFFECT in _computer_op and "computer" in _ops_called,
          f"in computerOp={FR_NO_EFFECT in _computer_op}; "
          f"server calls 'computer'={'computer' in _ops_called}; "
          f"server calls 'click'={'click' in _ops_called}")

    # FD19c -- the NOT DONE token must be the ONLY way a fill result says it
    # did not act. If a `!r.ok` branch renders anything else, the recorder goes
    # back to enumerating wordings, which is what this replaced.
    _bgsrc = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
    _okfalse = re.findall(r"r\.ok \? `Success: [^`]*` : `([^`$]{0,12})", _bgsrc)
    check("FD19c every `ok ? Success : …` branch renders the ONE token, so a new "
          "refusal wording cannot appear without it",
          _okfalse and all("NOT_DONE" in b or b.startswith("${NOT_DONE")
                           for b in _okfalse) or "${NOT_DONE}" in _bgsrc,
          f"{_bgsrc.count('${NOT_DONE}')} emitter(s) use the token")

    check("FD19d CONTROL: the bare word WARNING is NOT the token — it is also "
          "appended to clicks that DID land (the hit-test echo), and matching "
          "it would drop a good step",
          FR_refused("left_click on [mmid='7'] — landed at (10,20). WARNING: you "
                     "named ref_7, but the renderer finds div at that point.") is None
          and FR_refused("WARNING: click had NO detectable effect.") is None)

    check("FD19b CONTROL: an ordinary success is not read as a refusal — "
          "a guard that fired on everything would stop every flow",
          FR_refused("left_click at (500,356) on [mmid='70'].") is None
          and FR_refused("Navigated to https://x.test/, title: X") is None
          and FR_refused("") is None)

    # FD19e -- the NO EFFECT token, pinned the same way. A click the page did
    # not react to is a FACT the extension already computes (it compares URL,
    # DOM and text around the dispatch) and then flattened into prose starting
    # with the bare word WARNING, which FD19d explains cannot be a marker.
    # Without a token, a step whose click did nothing and which asserts nothing
    # PASSES -- 19 of this repo's 83 recorded steps (23%) are in that set.
    check("FD19e the NO EFFECT token is emitted by the file the runner reads it "
          "from — the same contract FD19 pins for the refusal markers",
          FR_NO_EFFECT in _bgsrc,
          f"{FR_NO_EFFECT!r} is NOT in extension/background.js — the extension "
          f"half of this has not landed, and the runner guard it feeds is inert"
          if FR_NO_EFFECT not in _bgsrc else "present")
    check("FD19f CONTROL: the NO EFFECT token is not read as a REFUSAL — they "
          "are different facts needing different answers, and a step carrying a "
          "real postcondition is left to decide for itself",
          FR_refused(FR_NO_EFFECT + "click had NO detectable effect.") is None
          and FR_no_effect(FR_NO_EFFECT + "click had NO detectable effect.")
          and not FR_no_effect("left_click at (500,356) on [mmid='70']."))

    # ---- FD15: the field-name contract -------------------------------------
    # Every check above runs on dicts THIS FILE wrote. If the collector spells
    # a field differently from fields(), all of them stay green and nothing
    # resolves on a real page -- #16's "test stubs that share your assumptions
    # test nothing", and #30 found exactly this twice behind green suites.
    # So: read the real collector and require every key the descriptor depends
    # on to be a key it actually emits. Same job as C11/C12.
    src = extract("_collectInteractivePage",
                  (ROOT / "extension" / "background.js").read_text(encoding="utf-8"),
                  verify=True)
    needed = sorted({k for lv in LEVELS for k in lv} | set(ALT) |
                    {"label", "placeholder", "underHeading", "near", "text",
                     "mmid", "clickable", "editable"})
    # Read the keys off the ENTRY LITERALS themselves -- the out.push({...})
    # objects that carry an mmid -- rather than grepping the function body. A
    # loose grep passes on a mention in a comment, which is how a tripwire
    # quietly stops tripping (#39: a drift check that could not fire).
    emitted = set()
    for m in re.finditer(r"out\.push\(\{", src):
        seg = src[m.start(): m.start() + 1200]
        if "mmid:" in seg:
            emitted |= set(re.findall(r"[{,]\s*([A-Za-z_]\w*)\s*:", seg))
    # `under` is the descriptor's name for the collector's `underHeading`.
    missing = [k for k in needed if k != "under" and k not in emitted]
    check("FD15 every field the descriptor reads is a field the real collector "
          "emits — the fixtures above all use dicts this file wrote",
          not missing, f"missing from _collectInteractivePage: {missing}")

    asyncio.run(record_and_replay())

    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} flow checks passed.")
    return 0 if passed == len(results) else 1


# =========================================================================
# FR series — the recorder and the runner, end to end against a fake bridge.
#
# The fake returns the REAL result-string shapes (FD17 pins them against
# mcp_server), because #19's lesson is that a stub sharing your assumptions
# tests nothing: the delta unit test passed for its whole life while the live
# path was broken, because the fake returned get_url as a dict and the real
# bridge returns a JSON string.
# =========================================================================
PAGE_A = [E(1, "button", name="Save"), E(2, "input", type_="email",
            placeholder="you@example.com", editable=True, clickable=False),
          E(3, "button", name="Delete", section="main", under="Drafts")]


class FakeBridge:
    """Stands in for the extension. Records what it was asked to do."""

    def __init__(self, entries=None):
        self.entries = list(entries if entries is not None else PAGE_A)
        self.calls = []
        self.url = "https://app.test/start"
        self.search_hits = 2
        self.query_total = 7

    async def entries_fn(self, tabId=None):
        return list(self.entries)

    async def call(self, tool, inp):
        self.calls.append((tool, dict(inp)))
        if tool == "get_url":
            return '{"url": "%s", "title": "t"}' % self.url
        if tool == "search_page":
            if not self.search_hits:
                return 'No match for "%s". 91 text block(s) were searched.' % inp.get("pattern")
            return '%d match(es) for "%s"\n  <p ref_9> ...' % (self.search_hits, inp.get("pattern"))
        if tool == "query_elements":
            return "%d element(s) match %r" % (self.query_total, inp.get("selector"))
        return "ok"


async def record_and_replay():
    # ---- recording -------------------------------------------------------
    fb = FakeBridge()
    rec = Recorder("signup", fb.entries_fn, origin="https://app.test")

    inp = {"ref": "ref_1", "tabId": 5}
    tgts = await rec.before("form_input", inp)
    check("FR1 the recorder describes a ref BEFORE the call runs, because the "
          "action is often what destroys the document the ref belonged to",
          "ref" in tgts and tgts["ref"]["desc"].get("name") == "Save",
          f"targets={tgts}")

    rec.after("form_input", inp, "Typed", tgts)
    rec.after("get_url", {"tabId": 5}, '{"url": "https://app.test/done"}', {})
    rec.after("search_page", {"tabId": 5, "pattern": "Welcome"},
              '2 match(es) for "Welcome"', {})
    rec.after("query_elements", {"tabId": 5, "selector": "tr"},
              "7 element(s) match \'tr\'", {})
    rec.after("computer", {"tabId": 5, "action": "left_click", "ref": "ref_99"},
              "", {}, error="Element not found")

    flow, report = rec.compile()
    check("FR2 a call that ERRORED is dropped — replaying it would replay the "
          "agent's dead end", report["dropped_errors"] == 1, str(report))
    check("FR3 observations are folded into the PREVIOUS action's assertions "
          "rather than replayed as steps",
          len(flow.steps) == 1 and report["dropped_observations"] == 3, str(report))
    exp = flow.steps[0].expect
    check("FR3b ...and all three kinds survive: url, search hit count, element count",
          exp.get("url") == "https://app.test/done"
          and exp["search"] == {"pattern": "Welcome", "min": 1, "observed": 2}
          and exp["query"] == {"selector": "tr", "count": 7}, str(exp))
    check("FR3d a COUNT is recorded exactly, not as a floor — 'at least N' is a "
          "weaker claim than the run made and cannot see a row being ADDED "
          "(measured live: an injected row left the flow green at min=4)",
          exp["query"].get("count") == 7 and "min" not in exp["query"])
    check("FR3e ...while a page-wide TEXT search records presence, because a "
          "toast legitimately turns one hit into two",
          exp["search"]["min"] == 1 and exp["search"]["observed"] == 2)
    check("FR3c the recorded ref is GONE from the step input — a per-document "
          "handle in a saved file is a wrong click waiting to happen",
          "ref" not in flow.steps[0].input and "tabId" not in flow.steps[0].input,
          str(flow.steps[0].input))

    # A ref the listing does not carry cannot be described, so the step goes.
    rec2 = Recorder("bad", fb.entries_fn)
    t2 = await rec2.before("form_input", {"ref": "ref_404", "tabId": 5})
    rec2.after("form_input", {"ref": "ref_404", "tabId": 5}, "ok", t2)
    f2, r2 = rec2.compile()
    check("FR4 a ref that is not in the listing is NOT silently recorded; the "
          "step is dropped and the reason is reported",
          not f2.steps and any("not in the current listing" in n for n in r2["notes"]),
          str(r2["notes"]))

    # ---- replay ----------------------------------------------------------
    fb2 = FakeBridge()
    fb2.url = "https://app.test/done"
    res = await start(flow, 5, fb2.call, fb2.entries_fn)
    check("FR5 replay resolves the descriptor and calls the tool with a FRESH "
          "ref for the current document",
          res["status"] == PASSED and ("form_input", {"ref": "ref_1", "tabId": 5})
          in [(t, i) for t, i in fb2.calls], str(fb2.calls[:2]))
    check("FR5b ...and the assertions were actually run, not just stored",
          any(t == "search_page" for t, _ in fb2.calls)
          and any(t == "query_elements" for t, _ in fb2.calls))

    # ---- THE FALSIFIER ---------------------------------------------------
    fb3 = FakeBridge(); fb3.url = "https://app.test/done"; fb3.search_hits = 0
    res3 = await start(flow, 5, fb3.call, fb3.entries_fn)
    check("FR6 a flow FAILS when a postcondition stops holding — a suite that "
          "cannot fail is worth less than no suite",
          res3["status"] == FAILED and "search_page" in res3["reason"], str(res3["reason"]))
    fb4 = FakeBridge(); fb4.url = "https://app.test/elsewhere"
    res4 = await start(flow, 5, fb4.call, fb4.entries_fn)
    check("FR6b ...and it notices a wrong URL too, naming both values",
          res4["status"] == FAILED and "elsewhere" in res4["reason"], str(res4["reason"]))

    # ---- escalation ------------------------------------------------------
    gone = FakeBridge([E(7, "button", name="Store"), E(8, "button", name="Store")])
    gone.url = "https://app.test/done"
    res5 = await start(flow, 5, gone.call, gone.entries_fn)
    check("FR7 a step that cannot be pinned to one element PAUSES and hands "
          "back the candidates, instead of guessing",
          res5["status"] == NEEDS and res5["run_id"].startswith("run_"),
          str(res5["reason"]))
    check("FR7b ...and nothing was dispatched for that step",
          not any(t == "form_input" for t, _ in gone.calls))

    res6 = await resume(res5["run_id"], "ref_7")
    check("FR8 resuming with a binding continues the run from the paused step",
          res6["status"] == PASSED and res6["at"] == 1, str(res6["status"]))
    check("FR8b ...the step is MARKED as rebound, so a green run that needed "
          "help does not read like a clean one",
          any(l.get("healed") for l in res6["log"]), str(res6["log"]))
    check("FR8c ...and the fix is PROPOSED as a patch, never written into the "
          "flow file", res6["patches"] and res6["patches"][0]["now"] != res6["patches"][0]["was"]
          and flow.steps[0].targets["ref"]["desc"].get("name") == "Save",
          str(res6["patches"]))

    # A rebind must not rescue a broken assertion.
    bad = FakeBridge([E(7, "button", name="Store"), E(8, "button", name="Store")])
    bad.url = "https://app.test/WRONG"
    r7 = await start(flow, 5, bad.call, bad.entries_fn)
    r8 = await resume(r7["run_id"], "ref_7")
    check("FR8d the reported time is EXECUTION time, not wall time — a paused "
          "run waits for a human, and billing that to the flow corrupts the one "
          "number anyone will quote",
          res6["seconds"] < 1.0, f'{res6["seconds"]}s for a fake-bridge run')

    check("FR9 a rebound step still has to satisfy the ORIGINAL postcondition — "
          "healing the LOCATOR must never relax the CHECK",
          r8["status"] == FAILED and "WRONG" in r8["reason"], str(r8["reason"]))

    # ---- FR11: name the cause, do not just report the symptom ------------
    # Found on the FIRST live replay: form_input on a Radix combobox left its
    # listbox open, an open popup aria-hides the rest of the document, and the
    # next run failed at step 0 on an unrelated textarea saying only "no
    # element matches tag='textarea'" — true, useless, and the reason was in
    # the runner's own listing.
    popped = FakeBridge([E(7, "div", role="listbox", name="Models"),
                         E(8, "button", name="Elsewhere")])
    popped.url = "https://app.test/done"
    r9 = await start(flow, 5, popped.call, popped.entries_fn)
    check("FR11 when a descriptor cannot resolve AND an open listbox/menu/dialog "
          "is listed, the runner names it and the recovery",
          r9["status"] == NEEDS and "open listbox" in r9["reason"]
          and "aria-hidden" in r9["reason"], str(r9["reason"]))
    plain = FakeBridge([E(9, "button", name="Elsewhere")])
    plain.url = "https://app.test/done"
    r10 = await start(flow, 5, plain.call, plain.entries_fn)
    check("FR11b ...and the control: with no popup listed it asserts no cause, "
          "because a note that always fires is noise (#15) and a note that "
          "guesses is C15's defect",
          r10["status"] == NEEDS and "aria-hidden" not in r10["reason"],
          str(r10["reason"]))

    # ---- FR12: THE SECOND RUN OF A MUTATING FLOW ------------------------
    #
    # A flow that CREATES something changes the count it recorded, so replaying
    # it in place leaves the app one row further on every time. Measured on the
    # shipped CI flow: run 1 passes, run 2 fails with "counted 5, recorded
    # exactly 4". That is not a defect -- it is what a mutating test needs a
    # fixture reset for (`run_flows.py --playground` does one, which is why CI
    # never sees it) -- but the bare numbers do not say so, and an agent
    # re-running its own flow meets a failure with no cause attached.
    class _V(Run):
        def __init__(self, result):
            self.call = lambda t, i: _async(result)
            self.tab_id, self.cur_tab, self.vars = 1, 1, {}

    async def _async(v):
        return v

    grew = await _V("5 element(s) match 'tr':")._verify(
        {"query": {"selector": "tr", "count": 4}})
    check("FR12 a count that GREW names the previous-run cause among others, "
          "rather than leaving the agent two bare numbers",
          "GREW" in grew and "previous run" in grew and "reset fixture" in grew,
          grew[:120])
    # Listed as ONE cause of three, never as the diagnosis: the count also grows
    # when the seed changed or the page genuinely regressed. #33's rule, and the
    # defect C15 exists to catch.
    check("FR12b ...as one cause of several, not as the diagnosis",
          "Causes that need different answers" in grew
          and "changed underneath" in grew, grew[:160])
    # CONTROL. A count that SHRANK is a different failure with a different
    # answer, and a clause that fires on every mismatch is the noise #15 priced.
    shrank = await _V("2 element(s) match 'tr':")._verify(
        {"query": {"selector": "tr", "count": 4}})
    check("FR12c CONTROL: a count that SHRANK gets no grew-clause at all",
          "counted 2" in shrank and "GREW" not in shrank, shrank[:120])

    # ---- fill_form carries several refs ----------------------------------
    fb5 = FakeBridge()
    multi = {"fields": [{"ref": "ref_1", "value": "a"}, {"ref": "ref_3", "value": "b"}],
             "tabId": 5}
    mt = await rec.before("fill_form", multi)
    check("FR10 fill_form's fields are described one per entry, by input path",
          sorted(mt) == ["fields.0", "fields.1"]
          and mt["fields.1"]["desc"].get("name") == "Delete", str(sorted(mt)))

    # ---- FS: a recorded flow must never carry a password -----------------
    # Flow files are tests, so they live in git. Recording a login wrote the
    # password in plaintext into a file whose whole purpose is to be committed
    # -- undoing #31/W24, which removed exactly this leak from read_page.
    import os as _os
    fb6 = FakeBridge([E(50, "input", type_="email", name="Work email", editable=True,
                        clickable=False),
                      E(51, "input", type_="password", name="Password", editable=True,
                        clickable=False),
                      E(52, "button", name="Sign in", type_="submit")])
    rec3 = Recorder("acme-login", fb6.entries_fn)
    li = {"fields": [{"ref": "ref_50", "value": "ada@acme.test"},
                     {"ref": "ref_51", "value": "hunter2-real-password"}],
          "submit": True, "submit_ref": "ref_52", "tabId": 1}
    lt = await rec3.before("fill_form", li)
    rec3.after("fill_form", li, "Filled 2/2", lt)
    lf, lr = rec3.compile()
    blob = json.dumps(lf.to_json())
    check("FS1 the typed password is NOWHERE in the flow file",
          "hunter2-real-password" not in blob, blob[:160])
    # FW9 — A WITNESSED CHECK BESIDE AN UNPROVEN ONE OF THE SAME KIND.
    # `_check_items` keys a check by (kind, which), so two `query` checks on one
    # step are two keys -- but the unevidenced roll-up compared on `str(k[0])`,
    # the KIND, and registered unproven ones by kind too. Any unproven query
    # therefore marked EVERY query on that step unevidenced. Twice wrong: it
    # over-claims to a human reading `review`, and the runner keys on this exact
    # prefix to decide the dead-click tie, so a step that DOES carry a falsifier
    # was treated as one that does not.
    fbw = FakeBridge()
    recw = Recorder("two-queries", fbw.entries_fn)
    # Step 0 SEES the dialog present, which is what witnesses its later absence.
    recw.after("query_elements", {"selector": ".dlg"},
               "1 element(s) match '.dlg'", {})
    ci = {"ref": "ref_1", "action": "left_click", "tabId": 1}
    ct = await recw.before("computer", ci)
    recw.after("computer", ci, "clicked", ct)
    # Now one WITNESSED check (the dialog is gone, and it was seen present) and
    # one UNPROVEN check of the SAME KIND (never observed before this step).
    recw.after("query_elements", {"selector": ".dlg"},
               "0 element(s) match '.dlg'", {})
    recw.after("query_elements", {"selector": ".flash"},
               "1 element(s) match '.flash'", {})
    wf, _ = recw.compile()
    _rev = " | ".join(r for st in wf.steps for r in (st.review or []))
    check("FW9 a step carrying a WITNESSED check beside an unproven one of the "
          "same kind is NOT called unevidenced — the roll-up is per check, not "
          "per kind, and the runner keys on that prefix to decide a dead click",
          "unevidenced" not in _rev, _rev[:200] or "(no review lines)")
    check("FW9b CONTROL: the unproven one is still NAMED, so this did not just "
          "silence the warning",
          "unproven" in _rev, _rev[:200] or "(no review lines)")

    # FS1e — THE SAME LOGIN ADDRESSED BY CSS SELECTOR, which is how the leak
    # actually happened. `fill_form` advertises `selector` and #48/B12 taught
    # the batch guard to respect it, because a selector is resolved at dispatch
    # time and is therefore the ref-FREE way to address a form across a page
    # change. But `ref_paths` excludes it -- correctly, it is not a
    # per-document handle -- and the recorder was using `ref_paths` to decide
    # which fields to TYPE-CHECK for a password. So a selector-addressed field
    # was never checked, never redacted, and never parameterised: MEASURED, a
    # real recording wrote a live credential in plaintext into seven files.
    # One function answering two different questions (#21, in reverse).
    #
    # The type of a selector-addressed field CANNOT be read, so we cannot tell
    # a password from any other value. Refusing is the same treatment the
    # undescribable-ref case already gets, and silence is the one option that
    # must not remain.
    fb6b = FakeBridge([E(50, "input", type_="email", name="Work email", editable=True,
                         clickable=False),
                       E(51, "input", type_="password", name="Password", editable=True,
                         clickable=False),
                       E(52, "button", name="Sign in", type_="submit")])
    rec3b = Recorder("acme-login-sel", fb6b.entries_fn)
    lisel = {"fields": [{"selector": "#email", "value": "ada@acme.test"},
                        {"selector": "#pw", "value": "hunter2-real-password"}],
             "submit": True, "submit_ref": "ref_52", "tabId": 1}
    ltsel = await rec3b.before("fill_form", lisel)
    rec3b.after("fill_form", lisel, "Filled 2/2", ltsel)
    lfsel, lrsel = rec3b.compile()
    selblob = json.dumps(lfsel.to_json())
    check("FS1e a password addressed by CSS SELECTOR is never written in "
          "plaintext — its type cannot be read, so the step is refused rather "
          "than recorded with a value we could not check",
          "hunter2-real-password" not in selblob, selblob[:200])
    check("FS1f ...and the refusal SAYS SO and says how to fix it, because a "
          "silently dropped step is how the leak would come back",
          any("selector" in n and "ref" in n for n in rec3b.notes),
          " | ".join(rec3b.notes)[:220] or "NO NOTE AT ALL")

    check("FS1b ...and the email beside it IS stored — the control that this "
          "redacts the declared password field, not every value",
          "ada@acme.test" in blob)
    check("FS1c the placeholder NAMES the environment variable, so the file "
          "says which secret it needs without containing it",
          "CB_SECRET_ACME_LOGIN_PASSWORD" in blob, blob[:200])
    check("FS1d the compile report lists the variable NAMES and no values",
          lr["secrets"] == ["CB_SECRET_ACME_LOGIN_PASSWORD"]
          and "hunter2" not in json.dumps(lr), str(lr.get("secrets")))

    # ---- replay ----------------------------------------------------------
    fb7 = FakeBridge(fb6.entries); fb7.url = "https://app.test/start"
    _os.environ.pop("CB_SECRET_ACME_LOGIN_PASSWORD", None)
    rr = await start(lf, 1, fb7.call, fb7.entries_fn)
    check("FS2 replay with the secret UNSET fails and names the variable, "
          "rather than typing an empty string",
          rr["status"] == FAILED
          and "CB_SECRET_ACME_LOGIN_PASSWORD" in rr["reason"], str(rr["reason"])[:140])
    check("FS2b ...and nothing was dispatched for that step — a blank password "
          "submits, then looks like a wrong credential instead of a missing one",
          not any(t == "fill_form" for t, _ in fb7.calls))

    _os.environ["CB_SECRET_ACME_LOGIN_PASSWORD"] = "hunter2-real-password"
    try:
        fb8 = FakeBridge(fb6.entries); fb8.url = "https://app.test/start"
        rr2 = await start(lf, 1, fb8.call, fb8.entries_fn)
        sent = next((i for t, i in fb8.calls if t == "fill_form"), {})
        vals = [f.get("value") for f in (sent.get("fields") or [])]
        check("FS3 with the variable exported, replay types the real secret",
              rr2["status"] == PASSED and "hunter2-real-password" in vals, str(vals))
        check("FS3b ...and the secret does not appear in the run REPORT, which "
              "goes into a transcript", "hunter2" not in json.dumps(rr2))
    finally:
        _os.environ.pop("CB_SECRET_ACME_LOGIN_PASSWORD", None)

    # ---- the focus rule: computer(type) names nothing --------------------
    for kind, expect_redacted in (("password", True), ("text", False)):
        fbx = FakeBridge([E(60, "input", type_=kind, name="Secret", editable=True,
                            clickable=True)])
        rx = Recorder("kb", fbx.entries_fn)
        ci = {"action": "left_click", "ref": "ref_60", "tabId": 1}
        ct = await rx.before("computer", ci)
        rx.after("computer", ci, "clicked", ct)
        ti = {"action": "type", "text": "typed-secret-xyz", "tabId": 1}
        rx.after("computer", ti, "typed", {})
        fx, _ = rx.compile()
        hidden = "typed-secret-xyz" not in json.dumps(fx.to_json())
        check(f"FS4{'' if expect_redacted else 'b'} computer(type) after a click "
              f"on a {kind} field is {'redacted' if expect_redacted else 'stored'} "
              f"— focus is established by the last step that named a ref (#43)",
              hidden == expect_redacted, f"hidden={hidden}")

    check("FS5 'is this secret' is DECLARED, never guessed: a text field whose "
          "name contains 'password' is not redacted, and a password field named "
          "in another script is",
          not FS.is_secret({"desc": {"type": "text", "name": "password hint"}})
          and FS.is_secret({"desc": {"type": "password", "name": "\u30d1\u30b9\u30ef\u30fc\u30c9"}}))
    check("FS5b ...and a non-Latin field name falls back to its POSITION rather "
          "than emitting an empty variable name (POSIX env names are ASCII)",
          FS.env_name("f", {"desc": {"type": "password",
                                     "name": "\u30d1\u30b9\u30ef\u30fc\u30c9"}},
                      "fields.1") == "CB_SECRET_F_FIELDS_1")

    # ---- FV: variables — a recorded value is a parameter ------------------
    fbv = FakeBridge([E(70, "input", type_="text", name="Project name",
                        editable=True, clickable=False),
                      E(71, "button", name="Create", type_="submit")])
    rv = Recorder("mk", fbv.entries_fn)
    vi = {"fields": [{"ref": "ref_70", "value": "echo-gateway"}],
          "submit": True, "submit_ref": "ref_71", "tabId": 1}
    vt = await rv.before("fill_form", vi)
    rv.after("fill_form", vi, "Filled 1/1", vt)
    vf, vr = rv.compile()
    check("FV1 a value typed into a form field becomes a NAMED variable with "
          "what was recorded as its default",
          vf.vars == {"project_name": "echo-gateway"}, str(vf.vars))
    check("FV1b ...and the step stores the placeholder, not the literal",
          "{{project_name}}" in json.dumps(vf.to_json())
          and "echo-gateway" not in json.dumps([s.to_json() for s in vf.steps]))

    fbv2 = FakeBridge(fbv.entries)
    r = await start(vf, 1, fbv2.call, fbv2.entries_fn)
    sent = next(i for t, i in fbv2.calls if t == "fill_form")
    check("FV2 replaying with no overrides types what was recorded",
          sent["fields"][0]["value"] == "echo-gateway", str(sent["fields"][0]))
    fbv3 = FakeBridge(fbv.entries)
    await start(vf, 1, fbv3.call, fbv3.entries_fn, overrides={"project_name": "beta-svc"})
    sent3 = next(i for t, i in fbv3.calls if t == "fill_form")
    check("FV3 an override replaces it — the same flow with a different input "
          "is an argument, not a re-record",
          sent3["fields"][0]["value"] == "beta-svc", str(sent3["fields"][0]))

    # The hostile case: a flow file hand-edited to reference a variable that
    # does not exist must FAIL loudly, not type the literal "{{typo}}" into a
    # field and report success.
    import copy as _copy
    broken = _copy.deepcopy(vf)
    broken.steps[0].input["fields"][0]["value"] = "{{typo_not_declared}}"
    fbv4 = FakeBridge(fbv.entries)
    rb = await start(broken, 1, fbv4.call, fbv4.entries_fn)
    check("FV4 an UNDECLARED variable fails and names it, instead of typing "
          "the placeholder text into the field",
          rb["status"] == FAILED and "typo_not_declared" in rb["reason"]
          and not any(t == "fill_form" for t, _ in fbv4.calls), str(rb["reason"])[:120])
    check("FV5 a secret is NOT turned into an ordinary variable — it stays "
          "env-backed, or the redaction would be undone by the next feature",
          "password" not in " ".join(lf.vars) and lf.vars.get("work_email"),
          str(lf.vars))

    # ---- FV6: AN ASSERTION MUST FOLLOW THE VARIABLE ITS INPUT USES.
    #
    # `_var` parameterised the typed VALUE and `_checks` recorded what was
    # OBSERVED, and nothing connected them -- so a flow recorded creating
    # "echo-gateway" asserted search_page("echo-gateway") forever. Measured
    # live before this existed: run_flow(vars={"project_name": "beta-svc"})
    # typed beta-svc and then failed with `search_page('echo-gateway') found 0,
    # recorded at least 1`, i.e. the headline use of the feature failing on its
    # own example. A flow that types one thing and checks for another is worse
    # than one with no assertion, because it reports red on a correct run.
    fbv5 = FakeBridge(fbv.entries)
    rv5 = Recorder("mk2", fbv5.entries_fn)
    vi5 = {"fields": [{"ref": "ref_70", "value": "echo-gateway"}],
           "submit": True, "submit_ref": "ref_71", "tabId": 1}
    vt5 = await rv5.before("fill_form", vi5)
    rv5.after("fill_form", vi5, "Filled 1/1", vt5)
    # The observation the agent makes next IS the postcondition (#49).
    si5 = {"pattern": "echo-gateway", "tabId": 1}
    rv5.after("search_page", si5, '1 match(es) for "echo-gateway":\n  <td> x', {})
    qi5 = {"selector": "tbody tr", "tabId": 1}
    rv5.after("query_elements", qi5, "5 element(s) match 'tbody tr':", {})
    vf5, _ = rv5.compile()
    exp5 = (vf5.steps[0].expect or {})
    check("FV6 an expectation whose value IS a variable is stored as the "
          "variable, not the literal",
          (exp5.get("search") or {}).get("pattern") == "{{project_name}}",
          json.dumps(exp5, ensure_ascii=False))
    # EXACT EQUALITY, NEVER SUBSTRING. Replacing every occurrence of a short
    # value inside a CSS selector or unrelated prose is a guess, and #27/#28's
    # rule is to prefer the one that cannot be wrong.
    check("FV6b CONTROL: a value that is not a variable is left alone — the "
          "selector keeps its literal",
          (exp5.get("query") or {}).get("selector") == "tbody tr",
          json.dumps(exp5, ensure_ascii=False))

    # AND THE RESOLUTION HALF. Storing the placeholder is useless if the runner
    # checks for the placeholder text; this is the end the live failure was at.
    fbv6 = FakeBridge(fbv.entries)
    # Match what FV6 recorded, so the postcondition holds on the first
    # evaluation. Since #55 a failing postcondition is RE-ASKED for a few
    # seconds before it is reported, so a fake that disagrees with the
    # recording turns a unit check into a six-second poll.
    fbv6.query_total = 5
    fbv6.search_hits = 1
    rr6 = await start(vf5, 1, fbv6.call, fbv6.entries_fn,
                      overrides={"project_name": "beta-svc"})
    asked = [i.get("pattern") for t, i in fbv6.calls if t == "search_page"]
    # THE INVARIANT IS *WHAT* IT ASKS FOR, not how many times. The first
    # version asserted exactly one call, which was only ever true because the
    # runner checked once; #55 gave a postcondition a bounded window to become
    # true, and the check failed on the retry count while the thing it exists
    # to pin was still correct. Same rewrite as #30's TR8d.
    check("FV6c an override changes what the ASSERTION looks for, not only "
          "what is typed",
          asked and set(asked) == {"beta-svc"},
          f"search_page called with {asked}")

    # ---- FH1: A REPLAY RUNS AT THE WIDTH IT WAS RECORDED AT. --------------
    #
    # `run_flows.py` launched every replay at a fixed 1280x900 while the flows
    # on disk record 1512x868, 1094x868 and others -- a recording happens in
    # the user's real Chrome, the replay is headless. Two things followed.
    #
    # The visible one: #57's viewport clause is offered as a CAUSE whenever a
    # step fails to resolve, and in that harness it was ALWAYS present, so it
    # was wrong far more often than right. Measured by ablation: the failure
    # read `...name='New project' The window is also a different WIDTH than
    # when this was recorded: 1280px now against 1512px then.`
    #
    # The one that matters more: #57 added the field because a flow recorded at
    # one width and replayed at another can meet a responsive layout where the
    # control genuinely does not exist. The harness was doing that to every
    # flow, every run. So the fix is to stop being unfaithful, not to quieten
    # the message.
    #
    # The helper is at MODULE level so this check can reach it at all -- #30
    # found `_content_rows` untestable for its whole life purely for being
    # nested inside the tool that used it.
    import importlib.util as _rfilu
    _rfspec = _rfilu.spec_from_file_location(
        "_runflows", str(ROOT / "tools" / "run_flows.py"))
    _rf = _rfilu.module_from_spec(_rfspec)
    _rfspec.loader.exec_module(_rf)

    class _FakePage:
        def __init__(self): self.sizes = []
        async def set_viewport_size(self, v): self.sizes.append(dict(v))

    class _FakeCtx:
        def __init__(self, n): self.pages = [_FakePage() for _ in range(n)]

    class _VpFlow:
        def __init__(self, vp): self.viewport = vp

    _c1 = _FakeCtx(2)
    _got1 = await _rf._match_recorded_viewport(_c1, _VpFlow({"width": 1512, "height": 868}))
    check("FH1 a flow with a recorded viewport replays at THAT viewport",
          _got1 == (1512, 868)
          and all(p.sizes == [{"width": 1512, "height": 868}] for p in _c1.pages),
          f"returned {_got1}, pages={[p.sizes for p in _c1.pages]}")

    # CONTROL ONE: a flow recorded before #57 has no viewport, and the harness
    # must keep its launch default rather than invent a size.
    _c2 = _FakeCtx(2)
    _got2 = await _rf._match_recorded_viewport(_c2, _VpFlow(None))
    check("FH1b CONTROL a flow with NO recorded viewport is left alone",
          _got2 is None and all(p.sizes == [] for p in _c2.pages),
          f"returned {_got2}, pages={[p.sizes for p in _c2.pages]}")

    # CONTROL TWO: a half-recorded viewport is not half-applied. Without this,
    # "set whatever is there" would pass FH1 and silently resize to height 0.
    _c3 = _FakeCtx(1)
    _got3 = await _rf._match_recorded_viewport(_c3, _VpFlow({"width": 1512}))
    check("FH1c CONTROL a viewport missing a dimension is not half-applied",
          _got3 is None and _c3.pages[0].sizes == [],
          f"returned {_got3}, pages={[p.sizes for p in _c3.pages]}")

    # ---- FD27: A CONTROL WAS PRESSED THAT THE STEP ASSERTS NOTHING ABOUT ---
    #
    # `fill_form(submit=True)` with no `submit_ref` lets the submit AUTO-DETECT,
    # which is #24's rule and is CORRECT -- the picker answers from
    # `type="submit"`, so a relabelled button is still the declared submit and
    # the replay presses it. What was wrong is that the recording said nothing
    # about the reduced assertion surface.
    #
    # Found live: a ten-step flow recorded that way PASSED 10/10 under
    # `--chaos rename`, which relabels the login button, while
    # `acme-create-project` -- recorded with an explicit `submit_ref` -- fails
    # at step 1 under the same flag. Measured before the rule was written: with
    # `submit_ref` the step carries targets ['fields.0', 'submit_ref'], with
    # bare `submit: true` it carries ['fields.0'] -- the same shape as a step
    # that pressed nothing at all.
    _fdents = [E(70, "input", type_="text", name="Work email",
                 editable=True, clickable=False),
               E(71, "button", name="Sign in", type_="submit")]

    async def _fd27(inp):
        b = FakeBridge(list(_fdents))
        rc = Recorder("fd27", b.entries_fn)
        t = await rc.before("fill_form", inp)
        rc.after("fill_form", inp, "Filled 1/1 and submitted", t)
        f, rep = rc.compile()
        return f.steps[0], rep

    _st_bare, _rp_bare = await _fd27(
        {"fields": [{"ref": "ref_70", "value": "a@b.c"}], "submit": True, "tabId": 1})
    check("FD27 a step that submitted by AUTO-DETECT says it asserts nothing "
          "about the control it pressed",
          _rp_bare.get("submit_unasserted") == [0]
          and any(str(r).startswith("submit-unasserted:") for r in (_st_bare.review or [])),
          f"submit_unasserted={_rp_bare.get('submit_unasserted')} "
          f"review={[str(r)[:28] for r in (_st_bare.review or [])]}")

    # THE TWO CONTROLS, and the first one caught a real bug in the rule: by
    # compile time a ref has been rewritten into a descriptor and REMOVED from
    # `input`, so keying on `input.submit_ref` flagged the explicit arm too.
    _st_ref, _rp_ref = await _fd27(
        {"fields": [{"ref": "ref_70", "value": "a@b.c"}], "submit": True,
         "submit_ref": "ref_71", "tabId": 1})
    check("FD27b CONTROL an EXPLICIT submit_ref is asserted, so it is not "
          "flagged",
          _rp_ref.get("submit_unasserted") == []
          and "submit_ref" in (_st_ref.targets or {}),
          f"submit_unasserted={_rp_ref.get('submit_unasserted')} "
          f"targets={sorted((_st_ref.targets or {}).keys())}")

    _st_no, _rp_no = await _fd27(
        {"fields": [{"ref": "ref_70", "value": "a@b.c"}], "tabId": 1})
    check("FD27c CONTROL a step that pressed NOTHING is not flagged — the rule "
          "is about an unasserted press, not about a missing ref",
          _rp_no.get("submit_unasserted") == [],
          f"submit_unasserted={_rp_no.get('submit_unasserted')}")

    # ---- FV10: APP DATA THE FLOW *READ* IS NOT A PARAMETER. --------------
    #
    # `_paramize` matched on bare string equality with no notion of WHEN a
    # variable was introduced, while the TARGET half one step lower had the
    # restriction written out in full (#21 -- one concept, two spellings, and
    # the untagged copy drifted). Found live while recording a four-page
    # workflow: the flow READ an invoice's Reference at an early step and later
    # TYPED that same string as a project name, so the early assertion was
    # rewritten to `{{project_name}}`. A default replay passes, which is what
    # makes it dangerous; `run_flow(vars={"project_name": "x"})` then asserts
    # that the INVOICE's reference is "x" -- a claim about the app's own data
    # that the caller never made.
    fbv9 = FakeBridge([E(80, "a", name="INV-1008", href="/invoices/INV-1008"),
                       E(81, "input", type_="text", name="Project name",
                         editable=True, clickable=False),
                       E(82, "button", name="Create", type_="submit")])
    rv9 = Recorder("mk9", fbv9.entries_fn)
    # Step 0 READS the reference off the page. It is app data, not input.
    ci9 = {"action": "left_click", "ref": "ref_80", "tabId": 1}
    ct9 = await rv9.before("computer", ci9)
    rv9.after("computer", ci9, "Clicked ref_70.", ct9)
    rv9.after("search_page", {"pattern": "REF-3381", "tabId": 1},
              '1 match(es) for "REF-3381":\n  <td> REF-3381', {})
    # Step 1 TYPES the same characters, which is what introduces the variable.
    vi9 = {"fields": [{"ref": "ref_81", "value": "REF-3381"}],
           "submit": True, "submit_ref": "ref_82", "tabId": 1}
    vt9 = await rv9.before("fill_form", vi9)
    rv9.after("fill_form", vi9, "Filled 1/1", vt9)
    rv9.after("search_page", {"pattern": "REF-3381", "tabId": 1},
              '1 match(es) for "REF-3381":\n  <td> REF-3381', {})
    vf9, _ = rv9.compile()
    e9a = ((vf9.steps[0].expect or {}).get("search") or {}).get("pattern")
    e9b = ((vf9.steps[1].expect or {}).get("search") or {}).get("pattern")
    check("FV10 a value the flow READ before it was ever typed keeps its "
          "literal — app data is not a parameter",
          e9a == "REF-3381", f"step 0 asserts {e9a!r}")
    # THE CONTROL, and it is what keeps this from being "never substitute".
    # `<=` not `<`: a target exists BEFORE its step runs so it cannot carry a
    # value that step types, but an expectation is observed AFTER -- type a
    # name, then assert the name is on screen, which is #54's whole point.
    check("FV10b CONTROL: the TYPING step's own assertion is still the "
          "variable — the boundary is <=, not <",
          e9b == "{{project_name}}", f"step 1 asserts {e9b!r}")

    # ---- FV7: ...AND SO MUST THE TARGET. ---------------------------------
    #
    # FV6 connected the typed INPUT to the ASSERTION. The TARGET stayed
    # disconnected, which is the same defect one field over (#21) and the more
    # dangerous half, because a target decides WHAT IS ACTED ON.
    #
    # The shape is the headline use of the feature: type a name, submit, then
    # act on the thing the app just made -- whose accessible name IS the value
    # that was typed. Measured both directions with this fixture before the
    # fix: against a clean app the step could not resolve and the run paused
    # saying the control was gone, which is a false description of what
    # happened; against an app still holding the record a PREVIOUS run made
    # (no fixture reset -- 5.2, INHERENT) it bound to the OLD record, acted on
    # it, and PASSED. Acting somewhere else and reporting success is the
    # #10/#11/#12 family.
    #
    # It is on disk, not hypothetical: crm-records-filter step 2 targets
    # `name='ZZ Flow'`, the text step 1 types, which became that input's
    # accessible name once the placeholder was displaced.
    mk_form = [E(70, "input", type_="text", name="Project name",
                 editable=True, clickable=False),
               E(71, "button", name="Create", type_="submit")]

    async def _mk_flow(click_name="atlas-svc"):
        b = FakeBridge(list(mk_form))
        rc = Recorder("mk3", b.entries_fn, origin="https://app.test")
        i1 = {"fields": [{"ref": "ref_70", "value": "atlas-svc"}],
              "submit": True, "submit_ref": "ref_71", "tabId": 1}
        t1 = await rc.before("fill_form", i1)
        rc.after("fill_form", i1, "Filled 1/1", t1)
        b.entries = list(mk_form) + [E(90, "a", name=click_name, href="/p/x")]
        i2 = {"ref": "ref_90", "action": "left_click", "tabId": 1}
        t2 = await rc.before("computer", i2)
        rc.after("computer", i2, "left_click on [mmid='90']", t2)
        return rc.compile()[0]

    vf7 = await _mk_flow()
    check("FV7 a target named by a value an EARLIER step types is stored as "
          "that variable, not as the literal it happened to have",
          (vf7.steps[1].targets["ref"]["desc"].get("name")
           == "{{project_name}}"),
          json.dumps(vf7.steps[1].targets["ref"]["desc"]))
    check("FV7b ...and the step says so in `review`, because a control named "
          "that by COINCIDENCE rather than by this flow is the one case this "
          "gets wrong, and the re-grader reads the diff (#68)",
          any(r.startswith("parameterised:") for r in vf7.steps[1].review),
          str(vf7.steps[1].review))

    # THE CONTROL THAT IT DOES NOT OVER-APPLY. A target whose name coincides
    # with a value typed by a LATER step cannot have been produced by it --
    # the recording's own ORDER says so -- so it keeps the literal. Without
    # this, "parameterise anything that matches" would pass FV7 while
    # rewriting unrelated descriptors.
    fbL = FakeBridge([E(80, "button", name="atlas-svc"),
                      E(81, "input", type_="text", name="Project name",
                        editable=True, clickable=False)])
    rcL = Recorder("late", fbL.entries_fn)
    iL1 = {"ref": "ref_80", "action": "left_click", "tabId": 1}
    tL1 = await rcL.before("computer", iL1)
    rcL.after("computer", iL1, "left_click on [mmid='80']", tL1)
    iL2 = {"ref": "ref_81", "value": "atlas-svc", "tabId": 1}
    tL2 = await rcL.before("form_input", iL2)
    rcL.after("form_input", iL2, "Typed", tL2)
    vfL = rcL.compile()[0]
    check("FV7c CONTROL: a target that merely COINCIDES with a value typed "
          "LATER keeps its literal — a target exists before its own step runs",
          vfL.steps[0].targets["ref"]["desc"].get("name") == "atlas-svc",
          json.dumps(vfL.steps[0].targets["ref"]["desc"]))

    # THE REPLAY HALF, and the one that was a silent mis-bind. The app holds
    # BOTH the record a previous run made and the one this run makes.
    async def _which_ref(flow, overrides):
        page = list(mk_form) + [E(90, "a", name="atlas-svc", href="/p/a"),
                                E(91, "a", name="beta-svc", href="/p/b")]
        b = FakeBridge(page)
        await start(flow, 1, b.call, b.entries_fn, overrides=overrides)
        return [i.get("ref") for t, i in b.calls if t == "computer"]

    check("FV7d an override reaches the TARGET, so the step acts on the record "
          "THIS run made and not on the one a previous run left behind",
          await _which_ref(vf7, {"project_name": "beta-svc"}) == ["ref_91"],
          str(await _which_ref(vf7, {"project_name": "beta-svc"})))
    check("FV7e CONTROL: with no override the same flow still binds to exactly "
          "what it recorded — substitution must be invisible on a plain replay",
          await _which_ref(vf7, None) == ["ref_90"],
          str(await _which_ref(vf7, None)))

    # ---- FV8: an UNDECLARED variable in an ASSERTION -----------------------
    #
    # FV4 pins that the INPUT path refuses one. The assertion path resolved
    # with the missing names DISCARDED, so `search_page("{{nope}}")` was sent
    # to the page as written -- which fails confusingly, or passes on a page
    # that happens to contain it. Same hole as #62's `on_fail` fallthrough,
    # reached through a different door: a hand edit, a rename in `vars`, or
    # record_flow(action="patch").
    fb8 = FakeBridge()
    r8 = await start(Flow(name="u", vars={}, steps=[
        Step(name="computer", input={"action": "left_click"},
             expect={"search": {"pattern": "{{nope}}", "min": 1}})]),
        1, fb8.call, fb8.entries_fn)
    check("FV8 an undeclared variable in an ASSERTION fails and names it, "
          "instead of searching the page for the placeholder text",
          r8["status"] == FAILED and "nope" in r8["reason"]
          and not any(t == "search_page" for t, _ in fb8.calls),
          f'{r8["status"]}: {r8["reason"][:90]!r} calls={[t for t, _ in fb8.calls]}')
    fb8b = FakeBridge()
    fb8b.search_hits = 2
    r8b = await start(Flow(name="d", vars={"who": "Ada"}, steps=[
        Step(name="computer", input={"action": "left_click"},
             expect={"search": {"pattern": "{{who}}", "min": 1}})]),
        1, fb8b.call, fb8b.entries_fn)
    check("FV8b CONTROL: a DECLARED variable in an assertion still resolves "
          "and is searched for by value",
          r8b["status"] == PASSED
          and [i.get("pattern") for t, i in fb8b.calls if t == "search_page"] == ["Ada"],
          f'{r8b["status"]} {[i.get("pattern") for t, i in fb8b.calls if t == "search_page"]}')

    # ---- FV11: EVERY VARIABLE IS ASKED BEFORE ANY STEP RUNS ---------------
    #
    # `_missing_vars` was called PER STEP, inside the loop, so a variable a
    # LATE step needs was discovered at that step -- after everything in front
    # of it had already dispatched. Reproduced before the fix on a three-step
    # flow whose last step references an unset name: `failed at 2 of 3` with
    # TWO navigations already sent. On a real flow those two are a login and a
    # record creation, so the app is mutated and the run then fails for a
    # reason that needed no browser at all. Same shape as #32's batch
    # pre-flight, where a typo at index 3 used to be found after 0-2 had run.
    def _vsteps(last_url):
        return [Step(name="navigate", input={"url": "http://x/a"}),
                Step(name="navigate", input={"url": "http://x/b"}),
                Step(name="navigate", input={"url": last_url})]

    fb11 = FakeBridge()
    r11 = await start(Flow(name="lv", vars={}, steps=_vsteps("http://x/{{nope}}")),
                      1, fb11.call, fb11.entries_fn)
    check("FV11 a variable needed by a LATE step fails with NOTHING "
          "dispatched — the app is not mutated for a reason knowable from "
          "the file",
          r11["status"] == FAILED and r11["at"] == 0
          and not fb11.calls and "nope" in r11["reason"],
          f'{r11["status"]} at={r11["at"]} calls={len(fb11.calls)}')

    # FV11b's FIRST version asserted "step 2" is in the reason and passed
    # ABLATED, because the old per-step message says "step 2 (navigate): ..."
    # by construction -- it IS that step. What only a PRE-FLIGHT can do is
    # attribute SEVERAL missing variables to the DIFFERENT steps that need
    # them, having run none of them, so that is what this pins.
    fb11b = FakeBridge()
    r11b = await start(Flow(name="lv2", vars={}, steps=[
        Step(name="navigate", input={"url": "http://x/a"}),
        Step(name="navigate", input={"url": "http://x/{{alpha}}"}),
        Step(name="navigate", input={"url": "http://x/{{beta}}"})]),
        1, fb11b.call, fb11b.entries_fn)
    check("FV11b TWO variables needed by two DIFFERENT later steps are both "
          "named, each attributed to its own step, with nothing dispatched",
          r11b["status"] == FAILED and not fb11b.calls
          and "alpha (step 1)" in r11b["reason"]
          and "beta (step 2)" in r11b["reason"],
          f'calls={len(fb11b.calls)} {r11b["reason"][-110:]!r}')

    # Without this, "fail whenever a flow declares a variable" would satisfy
    # FV11 while deleting the feature.
    fb11c = FakeBridge()
    r11c = await start(Flow(name="ok", vars={"who": "ada"},
                            steps=_vsteps("http://x/{{who}}")),
                       1, fb11c.call, fb11c.entries_fn)
    check("FV11c CONTROL: every variable supplied, so all three steps run and "
          "the last one is substituted",
          r11c["status"] == PASSED and len(fb11c.calls) == 3
          and fb11c.calls[-1][1].get("url") == "http://x/ada",
          f'{r11c["status"]} calls={[i.get("url") for _, i in fb11c.calls]}')

    # ---- FV9: a PATCH must not quietly un-parameterise the step ------------
    #
    # A patch is built from the PAGE, so every field in it is a literal, and
    # record_flow(action="patch") writes the whole target. Applying one to a
    # parameterised step would hard-code this run's value into the file and
    # delete the override -- the half-contract shape (rule 14) reached from the
    # repair end: the recorder writes a placeholder and the repair loop unwrites
    # it. Only the names the ORIGINAL target carried are put back, so this
    # cannot invent a parameterisation the recorder did not make.
    twin = [E(90, "a", name="beta-svc", href="/p/1"),
            E(91, "a", name="beta-svc", href="/p/2")]
    pf = Flow(name="pp", vars={"project_name": "beta-svc"}, steps=[
        Step(name="computer", input={"action": "left_click"},
             targets={"ref": {"level": 1,
                              "desc": {"tag": "a", "role": "", "type": "",
                                       "name": "{{project_name}}"}}})])
    fb9 = FakeBridge(twin)
    r9 = await start(pf, 1, fb9.call, fb9.entries_fn)
    r9b = await resume(r9["run_id"], "ref_90") if r9["status"] == NEEDS else r9
    patched = (r9b.get("patches") or [{}])[0].get("target", {}).get("desc", {})
    check("FV9 a proposed patch keeps the step parameterised — applying it "
          "must not hard-code this run's value and delete the override",
          patched.get("name") == "{{project_name}}", json.dumps(patched))
    pf2 = Flow(name="pq", steps=[
        Step(name="computer", input={"action": "left_click"},
             targets={"ref": {"level": 1,
                              "desc": {"tag": "a", "role": "", "type": "",
                                       "name": "beta-svc"}}})])
    fb9b = FakeBridge(twin)
    rq = await start(pf2, 1, fb9b.call, fb9b.entries_fn)
    rqb = await resume(rq["run_id"], "ref_90") if rq["status"] == NEEDS else rq
    patched2 = (rqb.get("patches") or [{}])[0].get("target", {}).get("desc", {})
    check("FV9b CONTROL: a target that carried NO variable is patched with the "
          "literal the page actually declares",
          patched2.get("name") == "beta-svc", json.dumps(patched2))

    # ---- FR13: A TARGET THAT IS NOT THERE *YET* --------------------------
    #
    # #55 gave postconditions a window to BECOME true and left resolution asking
    # once -- the wrong half for a real app. Measured on a live SPA: step 1
    # failed on `name='Records 38'` because mid-render that tab's accessible
    # name is still "Records", the count having not arrived. The control was
    # not missing, it was not there yet, and one attempt reports those the same.
    class LateBridge(FakeBridge):
        """Renders the target only from the Nth entries fetch, like an SPA."""

        def __init__(self, entries, appear_on=3):
            super().__init__(entries)
            self.fetches, self.appear_on = 0, appear_on

        async def entries_fn(self, tabId=None):
            self.fetches += 1
            return list(self.entries) if self.fetches >= self.appear_on else []

    lb = LateBridge([E(70, "button", name="Create")])
    rl = Recorder("late", FakeBridge([E(70, "button", name="Create")]).entries_fn)
    li = {"ref": "ref_70", "tabId": 1}
    lt = await rl.before("computer", li)
    rl.after("computer", li, "clicked", lt)
    flate, _ = rl.compile()

    rres = await start(flate, 1, lb.call, lb.entries_fn)
    check("FR13 a target that renders a moment late still resolves, instead of "
          "being reported as missing",
          rres["status"] == PASSED and lb.fetches >= 3,
          f"status={rres['status']} after {lb.fetches} fetch(es); "
          f"reason={str(rres.get('reason'))[:70]}")

    # THE CONTROL. A control that never appears must still FAIL -- otherwise the
    # window would have turned every missing element into a slow success.
    never = LateBridge([E(70, "button", name="Create")], appear_on=10_000)
    rnev = await start(flate, 1, never.call, never.entries_fn)
    check("FR13b CONTROL: a target that never appears still fails, just later",
          rnev["status"] in (NEEDS, FAILED) and "no element" in str(rnev["reason"]),
          f"status={rnev['status']} reason={str(rnev['reason'])[:80]}")

    # ---- FR16/FR16b: READING THE PAGE CAN FAIL FOR REASONS THAT ARE NOT THE
    # TARGET, and only Unresolved was caught. A bridge or gate error escaped
    # start() entirely, so the caller reported it with a hardcoded step count
    # of 0 and no step name. Measured on a CI run: a navigate that did not
    # commit left the tab at about:blank, and the run surfaced `cannot act on
    # about:blank [op=get_interactive_elements]` as `0/4 step(s) in 0.04s` —
    # true, and two steps after the cause, with nothing saying which step was
    # reading the page.
    class DeadPageBridge(FakeBridge):
        async def entries_fn(self, tabId=None):
            raise RuntimeError("ChromeBridge cannot act on about:blank")

    dp = DeadPageBridge([E(70, "button", name="Create")])
    rd = Recorder("dead", FakeBridge([E(70, "button", name="Create")]).entries_fn)
    di = {"ref": "ref_70", "tabId": 1}
    dt = await rd.before("computer", di)
    rd.after("computer", di, "clicked", dt)
    fdead, _ = rd.compile()
    dres = await start(fdead, 1, dp.call, dp.entries_fn)
    check("FR16 a page that cannot be READ names the step, instead of escaping "
          "as a bare exception with no step and a count of 0",
          dres["status"] == FAILED
          and "step 0 (computer)" in str(dres.get("reason"))
          and "about:blank" in str(dres.get("reason")),
          f"status={dres['status']} reason={str(dres.get('reason'))[:100]}")
    # THE CONTROL: a target that is merely ABSENT must still take the
    # Unresolved path and its settle window, not this one — otherwise the new
    # branch would have swallowed FR13's whole reason for existing.
    gone = FakeBridge([E(71, "button", name="Somethingelse")])
    gres = await start(fdead, 1, gone.call, gone.entries_fn)
    check("FR16b CONTROL: a merely ABSENT target still takes the Unresolved "
          "path, so the settle window is not bypassed",
          "no element" in str(gres.get("reason")),
          f"status={gres['status']} reason={str(gres.get('reason'))[:90]}")

    # ---- FR14: THE WINDOW BELONGS TO THE RECORDED DESCRIPTOR -------------
    #
    # Found on the first REAL-APP run of the href fallback, which is the only
    # place it could have been found. The step resolved on the destination in
    # 3.87s and reported the name had moved from 'Records 43' to
    # 'Records' -- and that is not a drift, it is the count badge not having
    # rendered yet. The proposed patch would have written the MID-RENDER name
    # into the flow. "Not there yet" and "the label changed" are exactly the
    # two things FR13's window exists to separate, and offering the alternate
    # on the first attempt collapsed them again one entry later.
    class BadgeBridge(FakeBridge):
        """The name arrives late; the href is there from the start, like an SPA."""

        def __init__(self, settles_on=3, final_name="Records 43"):
            self.settles_on, self.final_name = settles_on, final_name
            super().__init__([])
            self.fetches = 0

        async def entries_fn(self, tabId=None):
            self.fetches += 1
            nm = self.final_name if self.fetches >= self.settles_on else "Records"
            return [E(80, "a", name=nm, href="/pipeline/records"),
                    E(81, "a", name="Contacts", href="/pipeline/contacts")]

    rb = Recorder("badge", BadgeBridge(settles_on=1).entries_fn)
    bi = {"ref": "ref_80", "tabId": 1}
    bt = await rb.before("computer", bi)
    rb.after("computer", bi, "clicked", bt)
    fbadge, _ = rb.compile()
    assert (list(fbadge.steps[0].targets.values())[0]).get("alt"), "fixture lost the alt"

    late = BadgeBridge(settles_on=3)
    rlate = await start(fbadge, 1, late.call, late.entries_fn)
    check("FR14 a name that has not RENDERED yet is waited for, not routed "
          "around — the recorded descriptor gets its whole window before the "
          "declared destination is offered",
          rlate["status"] == PASSED and not rlate.get("drifted")
          and late.fetches >= 3,
          f"status={rlate['status']} drifted={rlate.get('drifted')} "
          f"fetches={late.fetches}")

    # THE CONTROL, and without it "never use the alternate" would pass FR14
    # while deleting the feature. A name that never comes back IS a drift, and
    # there the destination must carry the step -- and say so.
    gone = BadgeBridge(settles_on=10_000, final_name="never")
    rgone = await start(fbadge, 1, gone.call, gone.entries_fn)
    check("FR14b CONTROL: a name that never comes back IS a drift, so the "
          "destination carries the step and the run reports it",
          rgone["status"] == PASSED and len(rgone.get("drifted") or []) == 1
          and (rgone["drifted"][0].get("alt") or {}).get("href") == "/pipeline/records",
          f"status={rgone['status']} drifted={rgone.get('drifted')}")

    # FO5/FO6 -- THE CONTROLS, and without them FO1-FO4 would all pass over a
    # runner that had stopped distinguishing the two values at all. Validating
    # an enum is worth nothing if both members then behave the same.
    missing = LateBridge([E(70, "button", name="Create")], appear_on=10_000)
    fask, _ = Recorder("ask", FakeBridge([E(70, "button", name="Create")]).entries_fn), None
    ai = {"ref": "ref_70", "tabId": 1}
    at = await fask.before("computer", ai)
    fask.after("computer", ai, "clicked", at)
    fa, _ = fask.compile()

    fa.steps[0].on_fail = "ask"
    rask = await start(fa, 1, missing.call, missing.entries_fn)
    check("FO5 CONTROL: on_fail='ask' PAUSES and hands back the question, "
          "which is the only place the agent gets to decide",
          rask["status"] == NEEDS and rask.get("run_id"),
          f"status={rask['status']}")

    missing2 = LateBridge([E(70, "button", name="Create")], appear_on=10_000)
    fa.steps[0].on_fail = "fail"
    rfail = await start(fa, 1, missing2.call, missing2.entries_fn)
    check("FO6 CONTROL: on_fail='fail' STOPS instead, so the two values are "
          "genuinely different behaviours and not one spelled twice",
          rfail["status"] == FAILED,
          f"status={rfail['status']}")

    # ---- FR15: A TOOL THAT SAID IT DID NOT ACT STOPS THE FLOW ------------
    #
    # None of these RAISE. The call succeeds and returns a string saying
    # nothing happened, so the runner -- which only caught exceptions -- left
    # the run PASSING whenever the step carried no postcondition. Measured with
    # a fake bridge before the fix: a click reported `*** NOT DELIVERED` gave
    # status=passed on a page that had received nothing.
    class DeadInput(FakeBridge):
        async def call(self, tool, inp):
            self.calls.append((tool, dict(inp)))
            if tool == "computer":
                return ("left_click at (500,356) on [mmid='70'].\n *** NOT DELIVERED: "
                        "Chrome accepted the input command and the page recorded no "
                        "mouse event, so nothing landed. VERIFIED RECOVERY: open a "
                        "new tab with tabs_create_mcp and act there.")
            return await super().call(tool, inp)

    dents = [E(70, "button", name="Create")]
    rd = Recorder("dead", FakeBridge(dents).entries_fn)
    di = {"ref": "ref_70", "tabId": 1}
    dt = await rd.before("computer", di)
    rd.after("computer", di, "clicked", dt)
    fdead, _ = rd.compile()
    fdead.steps[0].expect = {}            # the sharp case: nothing asserts on it

    rdead = await start(fdead, 1, DeadInput(dents).call, DeadInput(dents).entries_fn)
    check("FR15 a step whose tool reported it did NOT act fails the flow even "
          "with no postcondition — a false green is the worst direction a test "
          "runner can fail in",
          rdead["status"] == FAILED and "NOT DELIVERED" in rdead["reason"],
          f"status={rdead['status']} reason={rdead['reason'][:90]}")

    # THE CONTROL. Without it "always fail" would satisfy FR15 while making the
    # runner useless, which is the shape #38's B10b exists for.
    good = FakeBridge(dents)
    rgood = await start(fdead, 1, good.call, good.entries_fn)
    check("FR15b CONTROL: the same flow with a tool that acted normally still "
          "passes",
          rgood["status"] == PASSED, f"status={rgood['status']}")

    # ---- FE: WHAT AN ASSERTION IS WORTH (#63's D13, D17, D5) -------------
    #
    # The generality eval recorded 8 flows against 8 real apps and 7 replayed
    # green -- while an agent's confirmation that a modal had CLOSED was
    # discarded three times over, and the flow with the strongest summary line
    # in the whole eval asserted `#combo1 == 1` on the two steps that pick an
    # option, which is true on an untouched page.
    class EvalBridge(FakeBridge):
        """Answers each observation from a script, so a run can be replayed."""

        def __init__(self, entries, script):
            super().__init__(entries)
            self.script = list(script)

        async def call(self, tool, inp):
            self.calls.append((tool, dict(inp)))
            # Answers REPEAT rather than being consumed: a failing check is
            # re-asked for the whole settle window (#55), and a one-shot script
            # makes the reported reason come from a later retry instead of the
            # answer under test.
            for t, key, res in self.script:
                if t == tool and key in json.dumps(inp):
                    return res
            return await super().call(tool, inp)

    ents = [E(70, "button", name="Close")]
    rec = Recorder("gone", FakeBridge(ents).entries_fn)
    ci = {"ref": "ref_70", "tabId": 1}
    # SEEN FIRST, which is what makes the later zero evidence rather than a
    # typo. The real recording did exactly this -- `.modal.show` was observed
    # at 1 on the step that OPENED the dialog -- and the first version of this
    # fixture did not, so it stopped passing the moment the unwitnessed-absence
    # rule landed. That is the fixture being unrealistic, not the rule.
    oi = {"ref": "ref_70", "tabId": 1}
    ot = await rec.before("computer", oi)          # the OPEN click
    rec.after("computer", oi, "clicked", ot)
    rec.after("query_elements", {"selector": ".modal.show", "tabId": 1},
              "1 element(s) match '.modal.show'", {})
    rec.after("search_page", {"pattern": "reading this text", "tabId": 1},
              '1 match(es) for "reading this text"\n  <p ref_9> ...', {})
    ct = await rec.before("computer", ci)          # the CLOSE click
    rec.after("computer", ci, "clicked", ct)
    rec.after("query_elements", {"selector": ".modal.show", "tabId": 1},
              "No element matches '.modal.show' in the rendered document.", {})
    rec.after("search_page", {"pattern": "reading this text", "tabId": 1},
              'No match for "reading this text". 11 text block(s) were searched.', {})
    fgone, _ = rec.compile()
    gexp = fgone.steps[1].expect or {}
    check("FE1 an observation that something is GONE becomes an assertion — "
          "zero was falsy, so a confirmed disappearance was thrown away and "
          "the step saved with nothing that could fail",
          (gexp.get("query") or {}).get("count") == 0
          and (gexp.get("search") or {}).get("absent") is True,
          json.dumps(gexp))

    # The flow now has TWO steps -- open, then close -- so a fake with one
    # fixed answer cannot model it: step 0 must see the modal and step 1 must
    # not. This answers from a per-selector sequence, which is what "it was
    # there, then it was gone" actually looks like.
    class SeqBridge(FakeBridge):
        def __init__(self, entries, counts, hits):
            super().__init__(entries)
            self.counts, self.hits = list(counts), list(hits)

        async def call(self, tool, inp):
            self.calls.append((tool, dict(inp)))
            if tool == "query_elements":
                n = self.counts[0] if len(self.counts) == 1 else self.counts.pop(0)
                return "%d element(s) match %r" % (n, inp.get("selector")) if n \
                    else "No element matches %r in the rendered document." % inp.get("selector")
            if tool == "search_page":
                n = self.hits[0] if len(self.hits) == 1 else self.hits.pop(0)
                return ('%d match(es) for "%s"\n  <p ref_9> ...' % (n, inp.get("pattern"))
                        if n else 'No match for "%s". 9 text block(s) were searched.'
                        % inp.get("pattern"))
            return await super().call(tool, inp)

    fb_still = SeqBridge(ents, counts=[1, 3], hits=[1, 2])
    rstill = await start(fgone, 1, fb_still.call, fb_still.entries_fn)
    check("FE1b ...and it FAILS when the thing is still there, which is the "
          "whole point of recording a disappearance",
          rstill["status"] == FAILED
          and ("found NONE" in rstill["reason"] or "counted 3" in rstill["reason"]),
          f"{rstill['status']}: {rstill['reason'][:80]}")

    fb_gone = SeqBridge(ents, counts=[1, 0], hits=[1, 0])
    rg = await start(fgone, 1, fb_gone.call, fb_gone.entries_fn)
    check("FE1c CONTROL: and PASSES when it really is gone",
          rg["status"] == PASSED, f"{rg['status']}: {rg['reason'][:70]}")

    # FE1d -- AND THE CONTROL that an absence nobody ever saw is NOT recorded.
    # D13's fix promoted every mistyped search during recording to a permanent
    # contract: measured in round two, an agent searched the straight-apostrophe
    # form of a sentence the page renders curly, got nothing, corrected itself,
    # and the flow kept `{"pattern": "…you're…", "absent": true}` for ever.
    rec_t = Recorder("typo", FakeBridge(ents).entries_fn)
    ti2 = {"ref": "ref_70", "tabId": 1}
    tt2 = await rec_t.before("computer", ti2)
    rec_t.after("computer", ti2, "clicked", tt2)
    rec_t.after("search_page", {"pattern": "you're reading", "tabId": 1},
                'No match for "you\'re reading". 11 text block(s) were searched.', {})
    rec_t.after("search_page", {"pattern": "you\u2019re reading", "tabId": 1},
                '1 match(es) for "you\u2019re reading"\n  <p ref_9> ...', {})
    ftypo, rep_t = rec_t.compile()
    _pats = [c["pattern"] for c in _as_l((ftypo.steps[0].expect or {}).get("search"))]
    check("FE1d CONTROL: an absence of something never SEEN is not an assertion — "
          "a mistyped search during recording must not become a contract",
          "you're reading" not in _pats and "you\u2019re reading" in _pats,
          f"recorded patterns={_pats}")
    check("FE1e ...and the drop is NAMED, so an agent that really meant it can "
          "re-record deliberately",
          any(u[1] == "search" and u[2] == "you're reading"
              for u in (rep_t.get("unwitnessed_absence") or [])),
          f"unwitnessed={rep_t.get('unwitnessed_absence')}")

    # FE1f/FE1g -- AN ABSENCE ALONE IS SATISFIED BY A BLANK PAGE. `absent: true`
    # and `count: 0` are both true of an empty document, a crashed SPA, and a
    # session that bounced the flow to a login screen -- so a step whose ONLY
    # assertions are disappearances passes when the app is GONE, which is the
    # opposite of what it was recorded to check. The settle window points the
    # wrong way for it too: a presence check gets stronger as a page settles,
    # an absence check gets weaker.
    #
    # No new signal is needed, because the recorder already observed one: the
    # url at that moment is a positive co-assertion that a blank page fails
    # while the recorded disappearance still has to happen.
    rec_a = Recorder("anchor", FakeBridge(ents).entries_fn)
    ai = {"ref": "ref_70", "tabId": 1}
    at = await rec_a.before("computer", ai)
    # The modal must be SEEN PRESENT first, or #64's unwitnessed-absence rule
    # correctly drops it and there is no absence left to anchor. (My first
    # version of this fixture omitted that and measured the wrong thing.)
    rec_a.after("query_elements", {"selector": ".modal.show", "tabId": 1},
                "1 element(s) match '.modal.show':\n  <div ref_9>", {})
    rec_a.after("get_url", {"tabId": 1}, '{"url": "https://app.test/orders"}', {})
    rec_a.after("computer", ai, "clicked", at)
    rec_a.after("query_elements", {"selector": ".modal.show", "tabId": 1},
                "No element matches '.modal.show' in the rendered document.", {})
    fa, _ = rec_a.compile()
    _exp = fa.steps[0].expect or {}
    check("FE1f a step whose ONLY assertion is a disappearance gets the observed "
          "url as a positive anchor (a blank page satisfies the absence alone)",
          _exp.get("url") == "https://app.test/orders",
          f"expect={_exp}")
    check("FE1g ...and the anchoring is NAMED in review, so the reader can see "
          "the recorder added it rather than the agent asserting it",
          any("anchored" in r for r in (fa.steps[0].review or [])),
          f"review={fa.steps[0].review}")

    # FE1h CONTROL -- a step that ALREADY carries a positive check gets no
    # anchor. Without this, "always add the url" would pass FE1f and would put
    # a url assertion on every step in every flow, which is noise and would
    # break any flow whose url legitimately changes mid-step.
    rec_b = Recorder("noanchor", FakeBridge(ents).entries_fn)
    bi = {"ref": "ref_70", "tabId": 1}
    bt = await rec_b.before("computer", bi)
    # The modal must be SEEN PRESENT first, or #64's unwitnessed-absence rule
    # correctly drops it and there is no absence left to anchor. (My first
    # version of this fixture omitted that and measured the wrong thing.)
    rec_b.after("query_elements", {"selector": ".modal.show", "tabId": 1},
                "1 element(s) match '.modal.show':\n  <div ref_9>", {})
    rec_b.after("get_url", {"tabId": 1}, '{"url": "https://app.test/orders"}', {})
    rec_b.after("computer", bi, "clicked", bt)
    rec_b.after("query_elements", {"selector": ".modal.show", "tabId": 1},
                "No element matches '.modal.show' in the rendered document.", {})
    rec_b.after("query_elements", {"selector": "table tbody tr", "tabId": 1},
                "5 element(s) match 'table tbody tr':\n  <tr ref_8>", {})
    fb2, _ = rec_b.compile()
    check("FE1h CONTROL: a step that already has a POSITIVE check gets no anchor "
          "(or every step in every flow would acquire a url assertion)",
          "url" not in (fb2.steps[0].expect or {}),
          f"expect={fb2.steps[0].expect}")

    # FE2 -- the text that was read is kept, so a CONTENT check does not
    # degrade into an existence check.
    rec2 = Recorder("pick", FakeBridge(ents).entries_fn)
    pi = {"ref": "ref_70", "tabId": 1}
    pt = await rec2.before("computer", pi)
    rec2.after("computer", pi, "clicked", pt)
    rec2.after("query_elements", {"selector": "#combo1", "tabId": 1},
               '1 element(s) match \'#combo1\':\n  <div ref_9> "Durian" aria-expanded="false"', {})
    fpick, _ = rec2.compile()
    pexp = (fpick.steps[0].expect or {}).get("query") or {}
    check("FE2 a single-match query keeps the TEXT it read, so `#combo1 == 1` "
          "stops being the whole assertion",
          pexp.get("text") == "Durian" and pexp.get("count") == 1,
          json.dumps(pexp))

    wrong = EvalBridge(ents, [("query_elements", "#combo1",
                               '1 element(s) match \'#combo1\':\n'
                               '  <div ref_9> "Choose a Fruit" aria-expanded="false"')])
    rw = await start(fpick, 1, wrong.call, wrong.entries_fn)
    check("FE2b ...and the step FAILS when the element still reads what it "
          "read before the action — the exact shape that passed in the eval",
          rw["status"] == FAILED and "Durian" in rw["reason"],
          f"{rw['status']}: {rw['reason'][:90]}")

    # The canned reply must carry the SAME attributes the recording read, or
    # this control fails for a fixture reason rather than a product one -- the
    # replay now asks for them explicitly, and a real tool returns them.
    right = EvalBridge(ents, [("query_elements", "#combo1",
                               '1 element(s) match \'#combo1\':\n'
                               '  <div ref_9> "Durian" aria-expanded="false"')])
    rr = await start(fpick, 1, right.call, right.entries_fn)
    check("FE2c CONTROL: and passes when it reads what was recorded",
          rr["status"] == PASSED, f"{rr['status']}: {rr['reason'][:70]}")

    # FE3 -- two checks of the same kind after one action both survive.
    rec3 = Recorder("two", FakeBridge(ents).entries_fn)
    ti = {"ref": "ref_70", "tabId": 1}
    tt = await rec3.before("computer", ti)
    rec3.after("computer", ti, "clicked", tt)
    rec3.after("query_elements", {"selector": "tbody tr", "tabId": 1},
               "9 element(s) match 'tbody tr'", {})
    rec3.after("query_elements", {"selector": "tbody td.office", "tabId": 1},
               "9 element(s) match 'tbody td.office'", {})
    ftwo, _ = rec3.compile()
    qs = (ftwo.steps[0].expect or {}).get("query")
    check("FE3 two query checks after one action BOTH survive — the dropped "
          "one was the content check in the eval, so the flow asserted a row "
          "count where the agent had checked what the rows said",
          isinstance(qs, list) and len(qs) == 2
          and {q["selector"] for q in qs} == {"tbody tr", "tbody td.office"},
          json.dumps(qs))

    # FE4 -- an observation that says it read the page being REPLACED is not a
    # postcondition. This is what baked a pre-navigation url into the arXiv
    # flow and made it fail on every replay.
    rec4 = Recorder("stale", FakeBridge(ents).entries_fn)
    si = {"ref": "ref_70", "tabId": 1}
    st4 = await rec4.before("computer", si)
    rec4.after("computer", si, "clicked", st4)
    rec4.after("get_url", {"tabId": 1},
               '{"url": "https://app.test/old", "title": "t", "note": "A navigation to '
               'https://app.test/new is IN FLIGHT (pending). The url and title above '
               'belong to the document being REPLACED"}', {})
    rec4.after("get_url", {"tabId": 1}, '{"url": "https://app.test/new", "title": "t"}', {})
    fstale, _ = rec4.compile()
    check("FE4 a get_url that NAMES an in-flight navigation is not compiled "
          "into an assertion, and the settled read after it is",
          (fstale.steps[0].expect or {}).get("url") == "https://app.test/new",
          json.dumps(fstale.steps[0].expect))

    # FE4b -- and the general rule underneath it: LAST wins, because later is
    # more settled and everything before the next action belongs to this step.
    rec5 = Recorder("last", FakeBridge(ents).entries_fn)
    li5 = {"ref": "ref_70", "tabId": 1}
    lt5 = await rec5.before("computer", li5)
    rec5.after("computer", li5, "clicked", lt5)
    rec5.after("query_elements", {"selector": "tr", "tabId": 1}, "2 element(s) match 'tr'", {})
    rec5.after("query_elements", {"selector": "tr", "tabId": 1}, "5 element(s) match 'tr'", {})
    flast, _ = rec5.compile()
    check("FE4b two looks at the SAME check keep the last, not the first",
          ((flast.steps[0].expect or {}).get("query") or {}).get("count") == 5,
          json.dumps(flast.steps[0].expect))

    # FE5 -- a big settle margin is NAMED, because it is the agent's own latency
    # and nothing said so. 22,550ms was recorded for a CSS fade-in; every replay
    # of that step then waits 22.5s before reporting a genuine failure.
    _srcm = (ROOT / "mcp_server.py").read_text(encoding="utf-8")
    check("FE5 the stop message explains a large settle margin instead of leaving "
          "the agent's own turn baked in silently",
          "settle margin" in _srcm and "YOUR OWN calls" in _srcm,
          "named" if "settle margin" in _srcm else "NOT MENTIONED")
    check("FE5b form_input says how to CLEAR a field, since an empty string "
          "cannot reach it through some clients",
          "TO CLEAR A FIELD" in _srcm
          and "fill_form" in _srcm.split("TO CLEAR A FIELD")[1][:240],
          "documented" if "TO CLEAR A FIELD" in _srcm else "NOT DOCUMENTED")

    # ---- FP6: THE SELF-HEAL LOOP CLOSES, WITHOUT THE RUNNER EVER WRITING --
    #
    # #49's third non-negotiable is that a rebinding PROPOSES a patch and never
    # edits the flow. That forbids the RUNNER acting on its own; it does not
    # forbid the AGENT acting deliberately -- and until now there was no way
    # to, so "self-healing" stopped at a suggestion somebody had to hand-edit.
    import importlib.util as _il
    _sp = _il.spec_from_file_location("_msp", ROOT / "mcp_server.py")
    _msp = _il.module_from_spec(_sp)
    _sp.loader.exec_module(_msp)

    _tmp = ROOT / "flows" / "zz-patch-test.flow.json"
    _ents = [E(80, "a", name="Records 43", href="/pipeline/records"),
             E(81, "a", name="Contacts", href="/pipeline/contacts")]
    _rp3 = Recorder("zz-patch-test", FakeBridge(_ents).entries_fn)
    _pi3 = {"ref": "ref_80", "tabId": 1}
    _pt3 = await _rp3.before("computer", _pi3)
    _rp3.after("computer", _pi3, "clicked", _pt3)
    _rp3.after("get_url", {"tabId": 1}, '{"url": "https://a.test/x", "title": "t"}', {})
    _fp3, _ = _rp3.compile()
    FM.save(_fp3, _tmp)
    try:
        _before = json.loads(_tmp.read_text(encoding="utf-8"))
        _msp._LAST_PATCHES["zz-patch-test"] = [{
            "step": 0, "name": "computer", "path": "ref",
            "was": {"name": "Records 43"}, "now": {"name": "Records 44"},
            "target": {"level": 1, "desc": {"tag": "a", "role": "", "type": "",
                                            "name": "Records 44"}},
        }]
        _r = await _msp.mcp._tool_manager._tools["record_flow"].fn(
            action="patch", name="zz-patch-test")
        _after = json.loads(_tmp.read_text(encoding="utf-8"))
        check("FP6 an agent can APPLY a proposed descriptor change, so the "
              "self-heal loop ends in an updated flow instead of a suggestion "
              "nobody can act on",
              "Updated" in _r
              and _after["steps"][0]["targets"]["ref"]["desc"]["name"] == "Records 44"
              and _before["steps"][0]["targets"]["ref"]["desc"]["name"] == "Records 43",
              _r.splitlines()[0][:90])

        check("FP6b ...and the proposal is CONSUMED, so the same patch cannot be "
              "applied twice over a file that has already moved on",
              "No proposed patch" in await _msp.mcp._tool_manager._tools["record_flow"].fn(
                  action="patch", name="zz-patch-test"))

        # THE CONTROL, and it is the whole safety property: a REPLAY still
        # writes nothing. Without this, "the loop closes" would also describe a
        # runner that silently rewrites your test while running it.
        _mt = _tmp.stat().st_mtime
        _fb3 = FakeBridge(_ents)
        await start(FM.load(_tmp), 1, _fb3.call, _fb3.entries_fn)
        check("FP6c CONTROL: replaying a flow NEVER writes to it — only the "
              "explicit patch call does",
              _tmp.stat().st_mtime == _mt, "file untouched by the run")
    finally:
        _tmp.unlink(missing_ok=True)

    # ---- FS6: THE SETTLE WINDOW IS MEASURED, NOT CHOSEN ------------------
    #
    # The shipped window was a flat 6s. On a real app whose create ->
    # table-refresh cycle takes ~11s the flow reported FAILED for an action
    # that had SUCCEEDED -- the record was there, just not yet. A false
    # negative is the safe direction and still a wrong answer, and the number
    # that fixes it was already in the recording: every call is timestamped.
    import time as _t
    fb6 = FakeBridge([E(70, "button", name="Create")])
    r6 = Recorder("slow", fb6.entries_fn)
    ai6 = {"ref": "ref_70", "tabId": 1}
    at6 = await r6.before("computer", ai6)
    r6.after("computer", ai6, "clicked", at6)
    # The agent checked, got nothing, waited, checked again -- which is what a
    # slow backend looks like from the outside.
    r6.raw[-1]["ts"] = _t.time() - 9.0
    r6.after("query_elements", {"selector": "tr", "tabId": 1},
             "No element matches 'tr'", {})
    r6.raw[-1]["ts"] = _t.time() - 6.0
    r6.after("query_elements", {"selector": "tr", "tabId": 1},
             "5 element(s) match 'tr'", {})
    r6.raw[-1]["ts"] = _t.time() - 1.0
    f6, _ = r6.compile()
    check("FS6 the flow records how long the app ACTUALLY took for its checks "
          "to hold",
          7500 <= f6.steps[0].settle_ms <= 8500, f"settle_ms={f6.steps[0].settle_ms}")
    check("FS6b ...and it survives the file format",
          FM.Flow.from_json(f6.to_json()).steps[0].settle_ms == f6.steps[0].settle_ms,
          str(FM.Flow.from_json(f6.to_json()).steps[0].settle_ms))

    # CONTROL. An app that answered immediately records nothing, so its replay
    # keeps the plain default — the margin is earned, not handed out.
    fb7 = FakeBridge([E(70, "button", name="Create")])
    r7 = Recorder("fast", fb7.entries_fn)
    at7 = await r7.before("computer", ai6)
    r7.after("computer", ai6, "clicked", at7)
    r7.after("query_elements", {"selector": "tr", "tabId": 1},
             "5 element(s) match 'tr'", {})
    f7, _ = r7.compile()
    check("FS6c CONTROL: an app that answered at once records no extra margin",
          f7.steps[0].settle_ms < 500, f"settle_ms={f7.steps[0].settle_ms}")

    # ---- FS8: THE REFUSAL MUST NAME A CHANNEL THE READER CAN USE --------
    # A live agent recorded a login flow and then could not replay it: the
    # refusal said "export the variable and run it again", which is shell advice
    # to a reader who has no shell, so it concluded the feature was unusable
    # from inside a session and spent four calls proving it. The mechanism was
    # never broken -- `mcp_server.py` calls `load_dotenv`, so a `CB_SECRET_…`
    # line in the gitignored `.env`, beside BRIDGE_TOKEN, reaches `os.environ`
    # and satisfies `resolve` (verified directly). Only the message was wrong.
    # Same class as C16, where a message named a tool that does not exist: text
    # the reader is meant to ACT on has to be actionable from where they are.
    # Untested until now, so it could drift back in silence.
    _sm = FS.missing_message(["CB_SECRET_ACME_TOP_INVOICE_PASSWORD"])
    check("FS8 the missing-secret refusal names `.env`, the channel that works "
          "without a shell, and says the server reads it at START",
          ".env" in _sm and "CB_SECRET_ACME_TOP_INVOICE_PASSWORD" in _sm
          and ("reconnect" in _sm.lower() or "restart" in _sm.lower()),
          f"{_sm[:120]!r}")
    check("FS8b ...and it still refuses rather than offering to type a blank, "
          "which is the property the message exists to protect",
          "empty string" in _sm or "blank password" in _sm,
          f"...{_sm[-90:]!r}")

    # ---- FS9: AN UNSET SECRET IS REFUSED BEFORE ANY STEP RUNS -----------
    #
    # The twin of FV11, and the worse of the two in practice. `secrets.resolve`
    # was called PER STEP, so an unset password was found at the step that
    # needs it -- and the first steps of a real flow are exactly the ones that
    # navigate to the app, so it reached the login page and then died on a
    # value knowable from the environment before a tab was opened. Reproduced
    # before the fix: `failed at 2 of 3` with two navigations already sent.
    # Hoisted WITH the variable check rather than after it, because the two are
    # one question asked of different stores and splitting them is rule 17.
    _env_was = os.environ.pop("CB_SECRET_LATEFS_PASSWORD", None)
    try:
        sflow = Flow(name="latefs", vars={}, steps=[
            Step(name="navigate", input={"url": "http://x/a"}),
            Step(name="navigate", input={"url": "http://x/b"}),
            Step(name="navigate",
                 input={"url": FS.placeholder("CB_SECRET_LATEFS_PASSWORD")})])
        fbs = FakeBridge()
        rs = await start(sflow, 1, fbs.call, fbs.entries_fn)
        check("FS9 an unset secret needed by a LATE step refuses with NOTHING "
              "dispatched, so a login flow does not reach the app and then die "
              "on a value it could have checked first",
              rs["status"] == FAILED and rs["at"] == 0 and not fbs.calls
              and "CB_SECRET_LATEFS_PASSWORD" in rs["reason"],
              f'{rs["status"]} at={rs["at"]} calls={len(fbs.calls)}')
        check("FS9b ...and the flow-level refusal says THIS FLOW, not 'this "
              "step' — it names no step, so the old subject read as a bug in "
              "the message",
              "this flow needs" in rs["reason"]
              and "step 2" in rs["reason"], rs["reason"][:70])
        # Without this, "refuse whenever a flow mentions a secret" would
        # satisfy FS9 while deleting the feature.
        os.environ["CB_SECRET_LATEFS_PASSWORD"] = "hunter2"
        fbs2 = FakeBridge()
        rs2 = await start(sflow, 1, fbs2.call, fbs2.entries_fn)
        check("FS9c CONTROL: with the secret SET all three steps run, and the "
              "value reaches the page without appearing in the report",
              rs2["status"] == PASSED and len(fbs2.calls) == 3
              and fbs2.calls[-1][1].get("url") == "hunter2"
              and "hunter2" not in json.dumps(rs2),
              f'{rs2["status"]} calls={len(fbs2.calls)}')
    finally:
        os.environ.pop("CB_SECRET_LATEFS_PASSWORD", None)
        if _env_was is not None:
            os.environ["CB_SECRET_LATEFS_PASSWORD"] = _env_was

    # ---- FT: A FLOW MAY SPAN TABS ---------------------------------------
    #
    # `tabs_create_mcp` is already an ACTION (it is in MUTATES), so the recorder
    # kept it -- and the runner then forced `tabId` on every step, so the tab it
    # made was created and ignored and the flow carried on in the old one. The
    # batch had exactly this defect until #46, with exactly this consequence.
    # It matters beyond tidiness: #56's one VERIFIED recovery from a tab that has
    # lost its trusted-input channel IS a new tab, and a flow could not do it.
    class TabBridge(FakeBridge):
        def __init__(self, entries=None):
            super().__init__(entries)
            self.made = 0

        async def call(self, tool, inp):
            if tool == "tabs_create_mcp":
                self.calls.append((tool, dict(inp)))
                self.made += 1
                return '{"tabId": %d}' % (900 + self.made)
            return await super().call(tool, inp)

    # THE CALLS ARE THE ONES A CLIENT REALLY MAKES. `tabs_create_mcp` takes no
    # arguments at all -- `_flow_call` strips `tabId` from it for that reason --
    # and an agent that has just read `{"tabId": 901}` addresses the new tab by
    # that id. The fixture used to hand `tabId: 1` to the create and then stay
    # in tab 1, which is a recording that spans two tabs: the runner follows the
    # created tab (the thing FT2 asserts), so the later step was recorded
    # somewhere the replay would never be. FT3 below is the single-tab control.
    tf = TabBridge([E(70, "button", name="Create")])
    rt = Recorder("tabs", tf.entries_fn)
    ci = {}
    ct = await rt.before("tabs_create_mcp", ci)
    rt.after("tabs_create_mcp", ci, '{"tabId": 901}', ct)
    ai = {"ref": "ref_70", "tabId": 901}
    at = await rt.before("computer", ai)
    rt.after("computer", ai, "clicked", at)
    ftf, _ = rt.compile()
    check("FT1 a recorded tabs_create_mcp survives the compile as a step",
          [st.name for st in ftf.steps] == ["tabs_create_mcp", "computer"],
          str([st.name for st in ftf.steps]))

    tf2 = TabBridge([E(70, "button", name="Create")])
    rr = await start(ftf, 5, tf2.call, tf2.entries_fn)
    after = [i.get("tabId") for t, i in tf2.calls if t == "computer"]
    check("FT2 steps after it run in the tab it MADE, not the one the flow started in",
          rr["status"] == PASSED and after == [901],
          f"status={rr['status']} computer ran in {after} (flow started in 5)")

    # THE CONTROL. A flow that creates nothing is untouched -- otherwise this
    # would have quietly changed where every existing flow runs.
    tf3 = TabBridge([E(70, "button", name="Create")])
    r2 = Recorder("plain", tf3.entries_fn)
    ai2 = {"ref": "ref_70", "tabId": 1}
    at2 = await r2.before("computer", ai2)
    r2.after("computer", ai2, "clicked", at2)
    fplain, _ = r2.compile()
    tf4 = TabBridge([E(70, "button", name="Create")])
    await start(fplain, 7, tf4.call, tf4.entries_fn)
    check("FT3 CONTROL: with no create step every call stays in the flow's tab",
          [i.get("tabId") for t, i in tf4.calls if t == "computer"] == [7],
          str([i.get("tabId") for t, i in tf4.calls if t == "computer"]))

    # A create whose id cannot be read must STOP. Carrying on would run every
    # later step in the previous tab without saying so, which is the silent
    # wrong-tab defect #46 fixed in the batch.
    class MuteTabBridge(TabBridge):
        async def call(self, tool, inp):
            if tool == "tabs_create_mcp":
                self.calls.append((tool, dict(inp)))
                return "created a tab"          # no id anywhere
            return await FakeBridge.call(self, tool, inp)

    tf5 = MuteTabBridge([E(70, "button", name="Create")])
    r3 = await start(ftf, 5, tf5.call, tf5.entries_fn)
    check("FT4 a create with no readable tab id FAILS instead of carrying on "
          "in the old tab",
          r3["status"] == FAILED and "no tab id" in r3["reason"]
          and not any(t == "computer" for t, _ in tf5.calls),
          f"status={r3['status']} reason={str(r3['reason'])[:90]}")

    # ---- FVP: the viewport, populated AND compared --------------------
    #
    # It was a declared field that nothing wrote and nothing read -- the shape
    # that kept `delta` dead for its whole life (#30) and left `origin` empty
    # until #54. Shipping one half is what makes that happen, so both halves
    # land together: the recorder stores the size, and the runner names a
    # difference as a CAUSE when a target cannot be resolved.
    vpf = FakeBridge([E(70, "button", name="Create")])
    rvp = Recorder("vp", vpf.entries_fn, viewport={"width": 1280, "height": 900})
    vpi = {"ref": "ref_70", "tabId": 1}
    vpt = await rvp.before("computer", vpi)
    rvp.after("computer", vpi, "clicked", vpt)
    fvp, _ = rvp.compile()
    check("FVP1 the recorded flow carries the viewport it was recorded at",
          fvp.viewport == {"width": 1280, "height": 900}, str(fvp.viewport))
    check("FVP1b ...and it survives a round trip through the file format",
          FM.Flow.from_json(fvp.to_json()).viewport == {"width": 1280, "height": 900},
          str(FM.Flow.from_json(fvp.to_json()).viewport))

    # A target that cannot be resolved AND a different window size: the size is
    # named as one cause among others, never as the diagnosis (#33).
    gone = FakeBridge([E(9, "button", name="Something else")])
    async def _vp_small(tab_id):
        return {"width": 400, "height": 800}
    r_vp = await start(fvp, 1, gone.call, gone.entries_fn, viewport_fn=_vp_small)
    check("FVP2 a failed resolve names the size difference as a cause",
          r_vp["status"] == NEEDS and "400px" in r_vp["reason"]
          and "1280px" in r_vp["reason"], str(r_vp["reason"])[:200])

    # THE CONTROL. Same failure, same size as the recording: saying nothing is
    # what keeps the note readable when it does fire (#15).
    async def _vp_same(tab_id):
        return {"width": 1280, "height": 900}
    gone2 = FakeBridge([E(9, "button", name="Something else")])
    r_vp2 = await start(fvp, 1, gone2.call, gone2.entries_fn, viewport_fn=_vp_same)
    # THE CORRECTION #59 MADE, pinned: a height-only difference is browser chrome
    # between two tabs of one window, not a responsive break. Measured live at
    # 1512x812 against 1512x868, where the note fired and meant nothing.
    async def _vp_short(tab_id):
        return {"width": 1280, "height": 500}
    gone_h = FakeBridge([E(9, "button", name="Something else")])
    r_vph = await start(fvp, 1, gone_h.call, gone_h.entries_fn, viewport_fn=_vp_short)
    # Keyed on the phrase BOTH versions share, not on the word the new one
    # happens to use: asserting "WIDTH" not in reason passed against the old
    # code for free, because the old sentence said "different size". A control
    # that cannot fail is the vacuous-fixture shape #29 names.
    check("FVP2b CONTROL: a HEIGHT-only difference says nothing — responsive "
          "layout is a function of width",
          r_vph["status"] == NEEDS
          and "than when this was recorded" not in r_vph["reason"],
          str(r_vph["reason"])[:160])

    check("FVP3 CONTROL: the same size as the recording is not mentioned",
          r_vp2["status"] == NEEDS and "different size" not in r_vp2["reason"],
          str(r_vp2["reason"])[:160])

    # And a flow recorded before this existed has no viewport, so there is
    # nothing to compare and nothing to say.
    fvp_old = FM.Flow.from_json({**fvp.to_json(), "viewport": None})
    gone3 = FakeBridge([E(9, "button", name="Something else")])
    r_vp3 = await start(fvp_old, 1, gone3.call, gone3.entries_fn, viewport_fn=_vp_small)
    check("FVP4 CONTROL: an older flow with no recorded viewport makes no claim",
          r_vp3["status"] == NEEDS and "different size" not in r_vp3["reason"],
          str(r_vp3["reason"])[:160])

    # ---- FLG: A LOCALISED RENDER INVALIDATES EVERY STEP AT ONCE ----------
    # The descriptor's identity rung IS the accessible name, so changing the
    # app's language breaks every target simultaneously -- the playground's own
    # `ja` chaos flag comments that "the whole descriptor design rests on the
    # accessible name" -- and the failure surface had no entry for it. Measured:
    # a target recorded as name='Sign in', replayed against a Japanese render,
    # reported "no element on the page matches this step's target" and nothing
    # else, while the SAME failure at a different window width appended a cause.
    # The page declares it in <html lang>; only the recorded half was missing.
    flg = FM.Flow.from_json({**fvp.to_json(), "lang": "en"})
    check("FLG1 a recorded flow carries the language it was recorded in, and it "
          "survives a round trip through the file format",
          FM.Flow.from_json(flg.to_json()).lang == "en",
          repr(FM.Flow.from_json(flg.to_json()).lang))

    async def _env_ja(tab_id):
        return {"width": 1280, "height": 900, "lang": "ja"}
    gone_l = FakeBridge([E(9, "button", name="\u30b5\u30a4\u30f3\u30a4\u30f3")])
    r_lg = await start(flg, 1, gone_l.call, gone_l.entries_fn, viewport_fn=_env_ja)
    check("FLG2 a failed resolve names the language difference as a cause",
          r_lg["status"] == NEEDS and "LANGUAGE" in r_lg["reason"]
          and 'lang="ja"' in r_lg["reason"], str(r_lg["reason"])[:220])

    # THE CONTROL that keeps it readable: same language, nothing said. Without
    # it "always warn" would satisfy FLG2 and the note would mean nothing.
    async def _env_en(tab_id):
        return {"width": 1280, "height": 900, "lang": "en"}
    gone_l2 = FakeBridge([E(9, "button", name="Something else")])
    r_lg2 = await start(flg, 1, gone_l2.call, gone_l2.entries_fn, viewport_fn=_env_en)
    check("FLG3 CONTROL: the same language is not mentioned",
          r_lg2["status"] == NEEDS and "LANGUAGE" not in r_lg2["reason"],
          str(r_lg2["reason"])[:160])

    # BCP 47 says en-GB and en-US are both English, and a region change does not
    # retranslate a UI -- so comparing the FULL tag would fire on a page that
    # merely switched locale. Same correction #59 made to the viewport note's
    # height half, applied before it could be shipped wrong.
    async def _env_engb(tab_id):
        return {"width": 1280, "height": 900, "lang": "en-GB"}
    gone_l3 = FakeBridge([E(9, "button", name="Something else")])
    r_lg3 = await start(flg, 1, gone_l3.call, gone_l3.entries_fn, viewport_fn=_env_engb)
    check("FLG4 CONTROL: a REGION-only change says nothing — en-GB and en-US are "
          "both English and a locale switch does not retranslate a UI",
          r_lg3["status"] == NEEDS and "LANGUAGE" not in r_lg3["reason"],
          str(r_lg3["reason"])[:160])

    # And a flow recorded before this existed carries no language at all.
    gone_l4 = FakeBridge([E(9, "button", name="Something else")])
    r_lg4 = await start(fvp, 1, gone_l4.call, gone_l4.entries_fn, viewport_fn=_env_ja)
    check("FLG5 CONTROL: an older flow with no recorded language makes no claim",
          r_lg4["status"] == NEEDS and "LANGUAGE" not in r_lg4["reason"],
          str(r_lg4["reason"])[:160])

    # ---- FW: AN ASSERTION THAT WAS ALREADY TRUE WITNESSES NOTHING ---------
    #
    # The most dangerous thing this feature can produce is a flow that cannot
    # fail, and it does not look wrong -- it passes, in CI, forever. Recorded
    # TWICE while building this: a playground flow asserting 4 table rows BEFORE
    # the create and 4 after (the form had silently refused, two required fields
    # unfilled), and a real-app flow asserting a product name that is on the page
    # whether or not anything was clicked. Both were caught by a human reading
    # the numbers; neither had to be.
    async def _hollow(after_result):
        fb = FakeBridge([E(70, "button", name="Create")])
        rr = Recorder("h", fb.entries_fn)
        qi = {"selector": "tr", "tabId": 1}
        rr.after("query_elements", qi, "4 element(s) match 'tr'", {})   # BEFORE
        ai = {"ref": "ref_70", "tabId": 1}
        at = await rr.before("computer", ai)
        rr.after("computer", ai, "clicked", at)
        rr.after("query_elements", qi, after_result, {})                # AFTER
        return rr.compile()

    _f, _rep = await _hollow("4 element(s) match 'tr'")
    # THE INVARIANT IS WHAT IS REPORTED, not the tuple's arity. The first
    # version asserted `== [(0, "query")]` and broke when the report grew the
    # all-or-some flag #63/R2-D4 needed -- while the thing it exists to pin was
    # still correct. Same rewrite as #30's TR8d and #55's FV6c.
    _h = _rep.get("hollow") or []
    check("FW1 an assertion that was already true before the step is reported as "
          "witnessing nothing",
          len(_h) == 1 and _h[0][0] == 0 and "query" in _h[0][1],
          f"hollow={_h}")
    check("FW1b ...and it says EVERY check on that step was hollow, which is what "
          "licenses the sentence 'this flow would pass even if the step did nothing'",
          len(_h) == 1 and _h[0][2] is True, f"hollow={_h}")

    # ---- FW5-FW7: AN ASSERTION WITH NO PRIOR OBSERVATION IS UNEVIDENCED.
    #
    # `hollow` catches a check that CANNOT fail. It cannot catch one that is
    # merely WRONG: an agent that counts 5 where the truth was 6 records a
    # false, stable assertion that replays green for ever, and deciding that
    # is an oracle problem. What IS decidable is whether the recording holds
    # any evidence the check can change, and until this that question was
    # never asked -- a check seen for the first time AFTER the action passed
    # through in silence, which is exactly the shape a reviewer most needs
    # pointed at.
    fbu = FakeBridge([E(70, "button", name="Create")])
    ru = Recorder("u", fbu.entries_fn)
    aiu = {"ref": "ref_70", "tabId": 1}
    atu = await ru.before("computer", aiu)
    ru.after("computer", aiu, "clicked", atu)
    # observed ONLY after the action -- nothing says it would have failed before
    ru.after("query_elements", {"selector": "tr", "tabId": 1},
             "5 element(s) match 'tr'", {})
    _fu, _ru = ru.compile()
    _up = _ru.get("unproven") or []
    check("FW5 a check first observed AFTER the action is reported as unproven",
          len(_up) == 1 and _up[0][0] == 0 and _up[0][1] == "query"
          and _up[0][2] == "tr",
          f"unproven={_up}")
    check("FW5b ...and it is still RECORDED, because unevidenced is not wrong — "
          "dropping it would delete the only assertion the flow has",
          bool(_fu.steps) and bool(_fu.steps[0].expect),
          f"expect={_fu.steps[0].expect if _fu.steps else None}")

    # THE CONTROL, and without it "flag everything" would pass FW5 while making
    # the signal worthless (#15: a warning that always fires is noise).
    _fw, _rw = await _hollow("9 element(s) match 'tr'")
    check("FW6 CONTROL: a check observed before AND after with a DIFFERENT value "
          "is witnessed, so it is not reported",
          not (_rw.get("unproven") or []) and not (_rw.get("hollow") or []),
          f"unproven={_rw.get('unproven')} hollow={_rw.get('hollow')}")

    # A first step has no earlier page by construction, so saying "no evidence"
    # without saying "and there could not be" would read as a defect in the
    # recording rather than a fact about step 0.
    check("FW7 the first step is flagged as inherent rather than as a defect",
          all(u[3] is True for u in _up if u[0] == 0),
          f"unproven={_up}")

    # ---- FW13: THE NEWEST CHECK KIND WAS INVISIBLE TO THE WITNESS ANALYSIS --
    # `path` arrived in #80 and `_check_items` predates it, so the function that
    # decides whether a step's assertions can fail saw `url`, `search` and
    # `query` and not the fourth. Two consequences, and the quiet one is worse.
    # Loudly: a step whose path check is the ONLY one that witnesses anything
    # was reported "every check on this step is hollow or unproven, so none of
    # them is known to be able to fail" -- pointing the reviewer away from the
    # soundest line on the step. Found on a real six-step recording and then
    # FALSIFIED: a `--vars` override made that flow fail on exactly the check
    # the review had called incapable of failing.
    async def _pathstep(before_url, after_url, extra_after=True):
        _fb = FakeBridge([E(70, "button", name="Sort")])
        _r = Recorder("p", _fb.entries_fn)
        _r.after("read_page", {"tabId": 1}, f"Current URL: {before_url}\nref_70 | button\n", {})
        _i = {"ref": "ref_70", "tabId": 1}
        _t = await _r.before("computer", _i)
        _r.after("computer", _i, "clicked", _t)
        _r.after("read_page", {"tabId": 1}, f"Current URL: {after_url}\nref_70 | button\n", {})
        if extra_after:
            # first seen AFTER the action, so unproven on its own
            _r.after("query_elements", {"selector": "tr", "tabId": 1},
                     "3 element(s) match 'tr'", {})
        return _r.compile()

    _fpa, _rpa = await _pathstep("/invoices?sort=id", "/invoices?sort=amount")
    _steps = _fpa.steps or []
    _rev = (_steps[0].review if _steps else []) or []
    check("FW13 a step whose PATH check changed is not reported as a step that "
          "cannot fail — the path was the newest check kind and the witness "
          "analysis could not see it",
          bool(_steps) and _steps[0].expect.get("path") == "/invoices?sort=amount"
          and not any(r.startswith("unevidenced") for r in _rev),
          f"expect={_steps[0].expect if _steps else None} review={_rev}")

    # THE QUIET HALF, and the whole purpose of #57: a path check that really IS
    # hollow — the same location before and after — went unflagged entirely.
    _fpb, _rpb = await _pathstep("/invoices", "/invoices", extra_after=False)
    _hb = _rpb.get("hollow") or []
    check("FW13b ...and a path check that did NOT change IS flagged hollow, "
          "which before this was never reported at all",
          len(_hb) == 1 and _hb[0][0] == 0, f"hollow={_hb}")

    # ONE FACT, TWO SPELLINGS. An earlier `get_url` and a later `read_page` are
    # looking at the same thing, so they have to compare: under two keys the
    # second reads as never-before-seen and an UNCHANGED location passes as
    # witnessed. Both reduce to pathname+search, the way the runner reduces
    # get_url, because comparing a whole url against a path makes an unchanged
    # location look changed — which loses the warning above.
    _fbc = FakeBridge([E(70, "button", name="Sort")])
    _rc = Recorder("pc", _fbc.entries_fn)
    _rc.after("get_url", {"tabId": 1}, '{"url": "https://app.test/invoices?sort=id"}', {})
    _ic = {"ref": "ref_70", "tabId": 1}
    _tc = await _rc.before("computer", _ic)
    _rc.after("computer", _ic, "clicked", _tc)
    _rc.after("read_page", {"tabId": 1}, "Current URL: /invoices?sort=id\nref_70 | button\n", {})
    _fpc, _rpc = _rc.compile()
    _hc = _rpc.get("hollow") or []
    check("FW13c a url observed BEFORE and a path asserted AFTER are compared as "
          "ONE fact, so an unchanged location is caught rather than reading as "
          "a change of a check nobody had seen",
          len(_hc) == 1 and _hc[0][0] == 0, f"hollow={_hc}")

    # FW4 -- THE PARTIAL CASE, which is the one #63 found. Since a step may
    # carry several checks, one hollow check no longer means the step is
    # unwitnessed: a a real CRM drill-down folded in a url that a side panel cannot
    # change, while its `[role=dialog]` check failed outright if the panel
    # never opened. Reporting that as "the flow would pass even if the step did
    # nothing" asserts more than is known -- #33's class, inside the warning
    # built to catch #33's class.
    fbp = FakeBridge([E(70, "button", name="Open")])
    rp = Recorder("partial", fbp.entries_fn)
    pbi = {"ref": "ref_70", "tabId": 1}
    # BEFORE: the url is already what the step will "produce", the dialog is not
    rp.after("get_url", {"tabId": 1}, '{"url": "https://app.test/x", "title": "t"}', {})
    pbt = await rp.before("computer", pbi)
    rp.after("computer", pbi, "clicked", pbt)
    rp.after("get_url", {"tabId": 1}, '{"url": "https://app.test/x", "title": "t"}', {})
    rp.after("query_elements", {"selector": "[role=dialog]", "tabId": 1},
             "1 element(s) match '[role=dialog]'", {})
    _fp2, _rp2 = rp.compile()
    _hp = _rp2.get("hollow") or []
    check("FW4 a step whose location check is hollow but whose OTHER check witnesses "
          "it is reported as partial, not as a flow that cannot fail",
          len(_hp) == 1 and _hp[0][2] is False and len(_hp[0][1].split(", ")) == 1,
          f"hollow={_hp}")

    # THE CONTROL THAT MAKES IT WORTH HAVING. A check that CHANGED because of the
    # action is exactly what a postcondition should be, and warning there would be
    # the noise #15 priced -- it would fire on every correct flow.
    _f, _rep = await _hollow("5 element(s) match 'tr'")
    check("FW2 CONTROL: an assertion that CHANGED is not flagged",
          not _rep.get("hollow"), f"hollow={_rep.get('hollow')}")

    # Nothing observed before the action means nothing to compare against, and an
    # unknown must not be reported as a finding (the same rule as #56's ID3).
    fb3 = FakeBridge([E(70, "button", name="Create")])
    r3 = Recorder("h3", fb3.entries_fn)
    ai3 = {"ref": "ref_70", "tabId": 1}
    at3 = await r3.before("computer", ai3)
    r3.after("computer", ai3, "clicked", at3)
    r3.after("query_elements", {"selector": "tr", "tabId": 1}, "4 element(s) match 'tr'", {})
    _f3, _rep3 = r3.compile()
    check("FW3 CONTROL: with nothing observed beforehand there is no claim to make",
          not _rep3.get("hollow"), f"hollow={_rep3.get('hollow')}")

    # ---- FP: preconditions — the state the flow starts from ---------------
    fbp = FakeBridge([E(80, "button", name="New project")])
    rp = Recorder("pre", fbp.entries_fn)
    rp.after("get_url", {"tabId": 1}, '{"url": "https://app.test/projects"}', {})
    rp.after("query_elements", {"tabId": 1, "selector": "tbody tr"},
             "4 element(s) match 'tbody tr'", {})
    ci2 = {"action": "left_click", "ref": "ref_80", "tabId": 1}
    ct2 = await rp.before("computer", ci2)
    rp.after("computer", ci2, "clicked", ct2)
    pf, pr = rp.compile()
    check("FP1 what the agent observed BEFORE it changed anything becomes the "
          "flow's precondition",
          pf.require.get("url") == "https://app.test/projects"
          and pf.require["query"] == {"selector": "tbody tr", "count": 4},
          str(pf.require))

    ok = FakeBridge([E(80, "button", name="New project")])
    ok.url = "https://app.test/projects"; ok.query_total = 4
    rok = await start(pf, 1, ok.call, ok.entries_fn)
    check("FP2 the right starting state passes — the control, without which a "
          "precondition that always fires is indistinguishable from one that "
          "works", rok["status"] == PASSED, str(rok["reason"])[:100])

    wrong = FakeBridge([E(80, "button", name="New project")])
    wrong.url = "https://app.test/login"; wrong.query_total = 4
    rw = await start(pf, 1, wrong.call, wrong.entries_fn)
    check("FP3 the WRONG starting state fails before anything runs, and says "
          "the app is not where the flow begins",
          rw["status"] == FAILED and "not in the state this flow starts" in rw["reason"]
          and "login" in rw["reason"], str(rw["reason"])[:140])
    check("FP3b ...and NOTHING was dispatched — this is the case that used to "
          "fail deep inside with a message about one element",
          not any(t == "computer" for t, _ in wrong.calls), str(wrong.calls))

    drifted = FakeBridge([E(80, "button", name="New project")])
    drifted.url = "https://app.test/projects"; drifted.query_total = 5
    rd = await start(pf, 1, drifted.call, drifted.entries_fn)
    check("FP4 a precondition catches app STATE drift too, not just the url — "
          "5 rows where the flow was recorded against 4",
          rd["status"] == FAILED and "counted 5" in rd["reason"], str(rd["reason"])[:120])

    check("FP5 a flow that observes NOTHING before it first acts records no "
          "precondition, so it is derived rather than mandatory",
          _recorded_require([("navigate", {"url": "https://app.test/x"}, "ok"),
                             ("computer", {"action": "left_click"}, "ok")],
                            fbp) == {})

    # ---- FP8..FP10: the precondition was structurally unreachable ---------
    # `_require_before` stopped at the first MUTATING call, and both
    # `tabs_create_mcp` and `navigate` mutate -- while instructions= (#45) and
    # browser_batch's description (#46) both teach an agent to open with
    # `tabs_create_mcp -> navigate -> read_page`. So the scan always stopped
    # before any observation, `require` is {} in all 19 recorded flows, and
    # #50's headline capability had a reader and no writer.
    opening = [
        ("tabs_create_mcp", {}, '{"tabId": 7}'),
        ("navigate", {"url": "https://app.test/projects", "tabId": 7}, "ok"),
        ("get_url", {"tabId": 7}, '{"url": "https://app.test/projects"}'),
        ("query_elements", {"tabId": 7, "selector": "tbody tr"},
         "4 element(s) match 'tbody tr'"),
        ("computer", {"action": "left_click", "tabId": 7}, "clicked"),
    ]
    fopen, ropen = _record(opening, fbp)
    check("FP8 an agent that opens the way the docs tell it to still records a "
          "precondition — the state it found AFTER getting itself to the app",
          fopen.require.get("url") == "https://app.test/projects"
          and fopen.require.get("query") == {"selector": "tbody tr", "count": 4},
          str(fopen.require))
    check("FP8b ...and the navigational step does not ALSO assert it, or the "
          "step's postcondition would fire first and the precondition would "
          "never speak — which is how it stayed silent",
          not fopen.steps[1].expect, str(fopen.steps[1].expect))

    class _Tabbed(FakeBridge):
        async def call(self, tool, inp):
            if tool == "tabs_create_mcp":
                self.calls.append((tool, dict(inp)))
                return '{"tabId": 7}'
            return await FakeBridge.call(self, tool, inp)

    wrongb = _Tabbed([E(80, "button", name="New project")])
    wrongb.url, wrongb.query_total = "https://app.test/login", 4
    rwb = await start(fopen, 1, wrongb.call, wrongb.entries_fn)
    check("FP9 the WRONG landing state stops the flow and says the app is not "
          "where it begins, instead of failing deep inside on one element",
          rwb["status"] == FAILED
          and "not in the state this flow starts" in rwb["reason"]
          and "login" in rwb["reason"], str(rwb["reason"])[:160])
    check("FP9b ...and the ACTION never ran — only the navigation in front of it",
          not any(t == "computer" for t, _ in wrongb.calls)
          and any(t == "navigate" for t, _ in wrongb.calls), str(wrongb.calls))

    okb = _Tabbed([E(80, "button", name="New project")])
    okb.url, okb.query_total = "https://app.test/projects", 4
    rokb = await start(fopen, 1, okb.call, okb.entries_fn)
    check("FP10 CONTROL: the right landing state runs the flow through, without "
          "which a precondition that always fires is indistinguishable from one "
          "that works", rokb["status"] == PASSED, str(rokb["reason"])[:140])

    # ---- FO8: EVERY KIND THE RECORDER CAN WRITE MUST SURVIVE A LOAD --------
    # `path` shipped with the recorder writing it and the validator rejecting
    # it: `url` was special-cased as a bare string and `path` fell through to
    # the mapping branch, so a flow carrying one could not be loaded at all
    # ("require.path must be a mapping (or a list of them), not str"). FP11
    # drives the RECORDER, FO7 drives the VALIDATOR, and nothing drove one
    # through the other -- #19/#30's untested link, at the load boundary.
    # This closes the loop generically: for EVERY kind the schema declares,
    # round-trip a recorder-shaped value through from_json. A new kind that is
    # not taught to the validator fails here rather than on someone's first
    # real flow.
    # EACH SAMPLE IS WHAT `_checks` REALLY WRITES. `search` was `{"pattern":
    # "hello"}` and the recorder has never emitted that shape -- it always adds
    # `absent: True` or `min: 1` -- so the sample was testing the validator
    # against a value no recording produces, and it went red the moment the
    # validator started refusing a check that asserts nothing. Corrected rather
    # than exempted: the check's own comment says "a recorder-shaped value".
    _SAMPLE = {"url": "https://app.test/x", "path": "/x",
               "search": {"pattern": "hello", "min": 1, "observed": 2},
               "query": {"selector": "tr", "count": 1}}
    for _kind in FM.EXPECT_KINDS:
        assert _kind in _SAMPLE, f"FO8 has no sample for new kind {_kind!r}"
        _raw = {"schema": 1, "name": "k", "origin": "https://app.test",
                "require": {_kind: _SAMPLE[_kind]},
                "steps": [{"name": "computer", "input": {"action": "left_click"},
                           "targets": {}, "expect": {_kind: _SAMPLE[_kind]}}]}
        try:
            _f = Flow.from_json(_raw)
            _ok, _why = True, ""
        except Exception as e:                                    # noqa: BLE001
            _ok, _why = False, f"{type(e).__name__}: {e}"
        check(f"FO8[{_kind}] a recorder-shaped {_kind!r} check survives a load, "
              f"in both `require` and a step's `expect`", _ok, _why[:140])

    # ---- FP11: THE ONE OBSERVATION EVERY AGENT MAKES, AND IT SAID NOTHING --
    # FP8 works because its agent happened to call `get_url`. The opening both
    # `instructions=` (#45) and browser_batch's description (#46) teach is
    # `tabs_create_mcp -> navigate -> read_page`, and `read_page` contributed
    # NOTHING to `_checks` -- so `require` reached 1 flow in 20, and the one
    # was recorded to demonstrate the feature. The fix takes the FIRST LINE
    # only, which is `location.pathname + location.search`, and compares it to
    # a path at replay rather than reconstructing an absolute url from the
    # flow's origin (that would drop a #fragment the live get_url carries, and
    # a page with a hash is indistinguishable from one without by then).
    _rp = ("*** THE DOM IS STILL CHANGING (last change 2ms ago) ***\n"
           "Current URL: /projects?team=ops\n"
           "Main heading: \"Projects\"\n"
           "ref_80 | button \"New project\"\n")
    taught = [
        ("tabs_create_mcp", {}, '{"tabId": 7}'),
        ("navigate", {"url": "https://app.test/projects?team=ops", "tabId": 7}, "ok"),
        ("read_page", {"tabId": 7}, _rp),
        ("computer", {"action": "left_click", "tabId": 7}, "clicked"),
    ]
    ftaught, _ = _record(taught, fbp)
    check("FP11 the opening the docs teach — create, navigate, read_page — now "
          "records a precondition, from the one line of a listing that is a "
          "FACT rather than prose",
          ftaught.require.get("path") == "/projects?team=ops", str(ftaught.require))
    check("FP11b ...and a readiness banner in front of it does not hide that "
          "line, which is exactly when a flow is most likely to be recorded",
          "STILL CHANGING" in _rp and ftaught.require.get("path"),
          str(ftaught.require))
    # ONE FACT, ONE SPELLING. `url` is strictly stronger, so when the agent
    # really asked for it the weaker restatement is dropped rather than
    # asserted twice.
    both = list(taught)
    both.insert(3, ("get_url", {"tabId": 7},
                    '{"url": "https://app.test/projects?team=ops"}'))
    fboth, _ = _record(both, fbp)
    check("FP11c CONTROL: when get_url was also called, `url` wins and `path` "
          "is not recorded alongside it",
          fboth.require.get("url") == "https://app.test/projects?team=ops"
          and "path" not in fboth.require, str(fboth.require))
    # A listing whose first line is NOT a path contributes nothing. Without
    # this, any prose beginning with the phrase could become an assertion.
    nopath = [("navigate", {"url": "https://app.test/x"}, "ok"),
              ("read_page", {}, "Visible interactive elements (3 on screen).\n"),
              ("computer", {"action": "left_click"}, "ok")]
    check("FP11d CONTROL: a listing with no Current URL line records nothing",
          _recorded_require(nopath, fbp) == {})

    # ---- FR24: the path check VERIFIES, in both directions ----------------
    class _T2(FakeBridge):
        async def call(self, tool, inp):
            if tool == "tabs_create_mcp":
                self.calls.append((tool, dict(inp)))
                return '{"tabId": 7}'
            return await FakeBridge.call(self, tool, inp)

    pb = _T2([E(80, "button", name="New project")])
    pb.url = "https://app.test/login"
    rp_wrong = await start(ftaught, 1, pb.call, pb.entries_fn)
    check("FR24 a path precondition catches the wrong landing screen and names "
          "both paths",
          rp_wrong["status"] == FAILED and "/login" in str(rp_wrong["reason"])
          and "/projects?team=ops" in str(rp_wrong["reason"]),
          str(rp_wrong["reason"])[:150])
    pb2 = _T2([E(80, "button", name="New project")])
    pb2.url = "https://app.test/projects?team=ops"
    check("FR24b CONTROL: the right screen runs through — without this, a check "
          "that always fires is indistinguishable from one that works",
          (await start(ftaught, 1, pb2.call, pb2.entries_fn))["status"] == PASSED)
    # The REASON path is preferred over a reconstructed url: a flow recorded
    # against one host must not fail because the host or port moved. Same
    # argument #61 used for preferring a same-origin href as a bare path.
    pb3 = _T2([E(80, "button", name="New project")])
    pb3.url = "http://127.0.0.1:8899/projects?team=ops"
    # FR24d — A URL WITH NO AUTHORITY IS NOT A PAGE WITH A PATH. `about:blank`
    # splits to scheme="about", path="blank", so the mismatch read
    # `path is 'blank'` -- correct and unreadable as what it means. Observed on
    # the exact failure this check exists for: a flow with no leading navigate,
    # replayed into a tab nobody had taken anywhere, which is now the normal
    # case because run_flows.py gives each flow its own fresh tab.
    pb4 = _T2([E(80, "button", name="New project")])
    pb4.url = "about:blank"
    _r4 = await start(ftaught, 1, pb4.call, pb4.entries_fn)
    check("FR24d a tab nobody navigated says 'about:blank', not 'blank'",
          _r4["status"] == FAILED and "about:blank" in str(_r4["reason"]),
          str(_r4["reason"])[:140])

    check("FR24c a host or port change does NOT fail a path check — that is why "
          "it is a path and not a reconstructed absolute url",
          (await start(ftaught, 1, pb3.call, pb3.entries_fn))["status"] == PASSED)

    # ---- FR17: a resume answered the question it was never asked ----------
    # `_bind` walked the targets in order and gave the agent's binding to the
    # FIRST one. On a fill_form whose Email resolved and whose Password was
    # ambiguous, the bind landed on Email, Password failed identically on every
    # attempt (so the run could never be resumed past the step), and the
    # proposed patch rewrote EMAIL's descriptor to the password box -- which
    # record_flow(action="patch") writes straight to disk.
    two_pw = [E(1, "input", type_="email", name="Email", editable=True, clickable=False),
              E(2, "input", type_="password", name="Password", editable=True, clickable=False),
              E(3, "input", type_="password", name="Password", editable=True, clickable=False)]
    login = Flow(name="login", steps=[Step(
        name="fill_form",
        input={"fields": [{"value": "a@b.c"}, {"value": "hunter2"}], "submit": True},
        targets={"fields.0": {"level": 1, "desc": {"tag": "input", "role": "",
                                                   "type": "email", "name": "Email"}},
                 "fields.1": {"level": 1, "desc": {"tag": "input", "role": "",
                                                   "type": "password", "name": "Password"}}},
        expect={})])
    lb = FakeBridge(two_pw)
    r1 = await start(login, 1, lb.call, lb.entries_fn)
    check("FR17 a multi-target step pauses on the target that could not be "
          "resolved, and SAYS which one",
          r1["status"] == NEEDS and "'fields.1'" in r1["reason"],
          str(r1["reason"])[:160])
    r2 = await resume(r1["run_id"], "ref_2")
    sent = next((dict(i) for t, i in lb.calls if t == "fill_form"), {})
    check("FR17b ...and the binding lands on THAT target: the password value "
          "goes to the bound ref and the email keeps its own",
          r2["status"] == PASSED
          and (sent.get("fields") or [{}, {}])[1].get("ref") == "ref_2"
          and (sent.get("fields") or [{}, {}])[0].get("ref") == "ref_1",
          json.dumps(sent.get("fields")))
    check("FR17c ...and the proposed patch names fields.1 — applying one built "
          "for fields.0 would make the flow type the user's EMAIL into a "
          "password box, from a file, for ever",
          [p["path"] for p in r2["patches"]] == ["fields.1"],
          str([(p["path"], p["now"]) for p in r2["patches"]]))

    # ---- FR17d/FR17e: A BINDING IS AN ANSWER, NOT AN INSTRUCTION ---------
    # It was substituted verbatim. Measured by `tools/audit_flow_trust.py
    # --self-test`: `bind="ref_4242"` on a page with no such ref ACTED and
    # reported PASSED, and `_propose_patch` then built a patch from it that
    # `record_flow(action="patch")` writes to the file -- the only mode in this
    # feature whose consequence SURVIVES the run. It needs no page change to
    # bite, because mmids are additive: a stale ref names a DIFFERENT control
    # rather than nothing.
    r3 = await start(login, 1, lb.call, lb.entries_fn)
    n_before = len([1 for t, _ in lb.calls if t == "fill_form"])
    r4 = await resume(r3["run_id"], "ref_4242")
    check("FR17d a binding naming no targetable element is REFUSED, and "
          "nothing is dispatched",
          r4["status"] == NEEDS
          and len([1 for t, _ in lb.calls if t == "fill_form"]) == n_before,
          f'{r4["status"]} / fill_form calls {n_before} -> '
          f'{len([1 for t, _ in lb.calls if t == "fill_form"])}')
    check("FR17e ...and it re-offers what IS on the page, so the refusal is "
          "actionable rather than a dead end",
          "On the page now" in str(r4.get("reason") or ""),
          str(r4.get("reason"))[:200])
    # CONTROL: the check must not become "refuse every resume". FR17b above is
    # the other half of this pair and passes in both arms -- a binding that
    # names a real entry still binds, acts and proposes its patch.

    # ---- FR20: the re-sorted list, through the REAL runner ----------------
    # FD20c proves `resolve`. #19's rule is that the link between a fix and the
    # caller is where features ship inert, and this one has two: the runner
    # withholds the href fallback on every attempt inside its settle window,
    # and it is the runner that has to SAY the list moved.
    _rows = [E(10, "a", name="Invoice 1001", href="/i/1001", section="main",
               under="Invoices"),
             E(11, "button", name="Delete", section="main", under="Invoices"),
             E(20, "a", name="Invoice 1002", href="/i/1002", section="main",
               under="Invoices"),
             E(21, "button", name="Delete", section="main", under="Invoices")]
    _t_row = build(_rows[1], _rows)
    _flip = [_rows[2], dict(_rows[3], mmid=31), _rows[0], dict(_rows[1], mmid=41)]
    rb = FakeBridge(_flip)
    rres = await start(Flow(name="inv", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": _t_row}, expect={})]), 1, rb.call, rb.entries_fn)
    _acted = next((dict(i) for t, i in rb.calls if t == "computer"), {})
    check("FR20 a flow whose list was RE-SORTED acts on the row it recorded, "
          "not on whatever now sits at the recorded index",
          rres["status"] == PASSED and _acted.get("ref") == "ref_41",
          f'{rres["status"]} ref={_acted.get("ref")}')
    check("FR20b ...and the run SAYS the position moved, because the ordinal in "
          "the file is now stale — a correct bind that is not a clean pass",
          len(rres.get("moved") or []) == 1
          and "DIFFERENT position" in rres["reason"],
          str(rres.get("moved")) + " | " + str(rres["reason"])[:80])
    ok_rows = FakeBridge(list(_rows))
    rok = await start(Flow(name="inv2", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": _t_row}, expect={})]), 1, ok_rows.call, ok_rows.entries_fn)
    check("FR20c CONTROL: an unchanged list says nothing and acts on the same "
          "row — a note that fired on every run would be the noise #15 priced",
          rok["status"] == PASSED and not rok.get("moved")
          and not rok["reason"]
          and next((dict(i) for t, i in ok_rows.calls if t == "computer"), {}
                   ).get("ref") == "ref_11", str(rok["reason"])[:80])

    # ---- FR18: a dead click on a step that asserts nothing -----------------
    class _Dead(FakeBridge):
        async def call(self, tool, inp):
            self.calls.append((tool, dict(inp)))
            if tool == "computer":
                return ("NO EFFECT: click had NO detectable effect (URL, DOM, and "
                        "text are all unchanged).")
            return await FakeBridge.call(self, tool, inp)

    def _click_flow(expect):
        return Flow(name="dead", steps=[Step(
            name="computer", input={"action": "left_click"},
            targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                                  "type": "", "name": "Save"}}},
            expect=expect)])

    d1 = _Dead([E(1, "button", name="Save")])
    rd1 = await start(_click_flow({}), 1, d1.call, d1.entries_fn)
    check("FR18 a click the page did not react to FAILS the step when nothing "
          "else could have caught it — 19 of this repo's 83 recorded steps (23%) "
          "carry no assertion at all",
          rd1["status"] == FAILED and "NO DETECTABLE EFFECT" in rd1["reason"],
          str(rd1["reason"])[:120])
    d2 = _Dead([E(1, "button", name="Save")])
    rd2 = await start(_click_flow({"url": "https://app.test/start"}), 1,
                      d2.call, d2.entries_fn)
    check("FR18b CONTROL: with a real postcondition the step is left to it — "
          "'no DETECTABLE effect' is not 'no effect', and the assertion is the "
          "better judge", rd2["status"] == PASSED, str(rd2["reason"])[:120])
    d3 = FakeBridge([E(1, "button", name="Save")])
    rd3 = await start(_click_flow({}), 1, d3.call, d3.entries_fn)
    check("FR18c CONTROL: an ordinary click with no assertion still passes, so "
          "this is not just failing every unasserted step",
          rd3["status"] == PASSED, str(rd3["reason"])[:120])

    # ---- FR21: the dead-click guard and the hollow/unproven classifier --
    # They did not compose. The guard gates on `not step.expect`, and a hollow
    # assertion is a TRUTHY dict, so the step the classifier exists to flag was
    # exactly the step the guard skipped: a check that was already true before
    # the step ran cannot catch a click that did nothing, and nothing else was
    # looking. `review` was persisted by the recorder (#72) and read by nobody.
    def _click_flow_rev(expect, review):
        f = _click_flow(expect)
        f.steps[0].review = list(review)
        return f

    d4 = _Dead([E(1, "button", name="Save")])
    rd4 = await start(_click_flow_rev(
        {"query": {"selector": ".row", "count": 3}},
        ["hollow: every check had this value BEFORE this step ran, so the step "
         "could do nothing and still pass",
         "unevidenced: every check on this step is hollow or unproven, so none "
         "of them is known to be able to fail"]), 1, d4.call, d4.entries_fn)
    check("FR21 a dead click FAILS when every check on the step is unevidenced, "
          "even though the step HAS an expect",
          rd4["status"] == FAILED and "NO DETECTABLE EFFECT" in rd4["reason"]
          and "hollow or unproven" in rd4["reason"],
          str(rd4["reason"])[:160])

    # THE CONTROL THAT MAKES IT MEAN ANYTHING. A step carrying review notes but
    # at least one EVIDENCED check must still be left to that check -- "no
    # DETECTABLE effect" is not "no effect" (a native select opening, a focus
    # change), so where a real assertion exists it is the better judge. Without
    # this, "fail on any review note" would also pass FR21.
    d5 = _Dead([E(1, "button", name="Save")])
    rd5 = await start(_click_flow_rev(
        {"query": {"selector": ".row", "count": 3}},
        ["unproven: query '.row' was first observed AFTER this step, so nothing "
         "here says it would have failed before"]), 1, d5.call, d5.entries_fn)
    # The invariant is WHICH PATH stops it, not whether it passes: this fake
    # bridge answers 7 rows against a recorded 3, so the step fails its
    # POSTCONDITION either way. What must not happen is the dead-click guard
    # taking the decision away from that assertion. Asserting PASSED here
    # would be asserting the fixture's row count, not the rule.
    check("FR21b CONTROL: a review note that is NOT the unevidenced marker "
          "leaves the step to its own assertion, not to the dead-click guard",
          "NO DETECTABLE EFFECT" not in str(rd5["reason"]),
          str(rd5["reason"])[:160])

    d6 = _Dead([E(1, "button", name="Save")])
    rd6 = await start(_click_flow_rev({"query": {"selector": ".row", "count": 3}}, []),
                      1, d6.call, d6.entries_fn)
    check("FR21c CONTROL: no review notes at all and the assertion still decides",
          "NO DETECTABLE EFFECT" not in str(rd6["reason"]),
          str(rd6["reason"])[:160])

    # ---- FR22: stop_after, for interrogating the page mid-flow -------------
    # The prose/table half of sufficiency needs the page AS IT IS at the step
    # before the answer. A static load of the same url cannot produce it: a
    # validation message or a search result does not exist until the
    # interaction has run, and 0 of eval 4's 22 tasks are answerable without
    # interacting. This is the capability that makes that measurable.
    from core.flows.runner import STOPPED  # noqa: E402
    def _three_step():
        return Flow(name="three", steps=[
            Step(name="computer", input={"action": "left_click"},
                 targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                                       "type": "", "name": "Save"}}}),
            Step(name="computer", input={"action": "left_click"},
                 targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                                       "type": "", "name": "Save"}}}),
            Step(name="computer", input={"action": "left_click"},
                 targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                                       "type": "", "name": "Save"}}})])

    b22 = FakeBridge([E(1, "button", name="Save")])
    r22 = await start(_three_step(), 1, b22.call, b22.entries_fn, stop_after=0)
    _acts = [c for c in b22.calls if c[0] == "computer"]
    check("FR22 stop_after=0 runs step 0 and nothing after it",
          r22["status"] == STOPPED and len(_acts) == 1,
          f"status={r22['status']} computer calls={len(_acts)}")
    # A PARTIAL RUN IS NOT A PASS. A caller that saw "passed" would read a flow
    # most of which did not execute as a green test, which is the false-green
    # shape #62 found in the runner once already.
    check("FR22b ...and it does NOT report passed, because later assertions "
          "never ran", r22["status"] != PASSED and r22.get("stopped_early") is True
          and "did NOT run" in str(r22.get("reason", "")),
          f"status={r22['status']} reason={str(r22.get('reason'))[:90]}")
    b23 = FakeBridge([E(1, "button", name="Save")])
    r23 = await start(_three_step(), 1, b23.call, b23.entries_fn)
    check("FR22c CONTROL: with no stop_after the whole flow runs and PASSES, so "
          "this did not shorten every replay",
          r23["status"] == PASSED
          and len([c for c in b23.calls if c[0] == "computer"]) == 3,
          f"status={r23['status']} computer calls="
          f"{len([c for c in b23.calls if c[0] == 'computer'])}")

    # FR22d — THE RENDERER, which FR22/FR22b/FR22c never crossed into.
    # `stop_after` shipped with the runner's fourth status pinned three ways and
    # NOTHING checking that the tool reporting it could print it, so the first
    # real `run_flow(stop_after=N)` raised KeyError('stopped_early') -- #19 and
    # #30's class, in the feature that is half the route OPEN.md item 12 names
    # for the TEXT sufficiency measurement. It would have died on call one.
    import importlib.util as _il
    from core.flows.runner import STOPPED as _STOPPED
    _spec = _il.spec_from_file_location("ms_fr22d", ROOT / "mcp_server.py")
    _msr = _il.module_from_spec(_spec)
    _spec.loader.exec_module(_msr)
    _unrenderable = []
    for _st in (PASSED, FAILED, NEEDS, _STOPPED):
        try:
            _msr._flow_report({"status": _st, "run_id": "r", "flow": "f", "at": 1,
                               "of": 3, "reason": "", "candidates": [], "log": [],
                               "patches": [], "drifted": [], "moved": [],
                               "seconds": 0.1})
        except Exception as _e:
            _unrenderable.append(f"{_st}: {type(_e).__name__}")
    check("FR22d every status the RUNNER can return is renderable by the tool "
          "that reports it — the runner was pinned three ways and the renderer "
          "not at all, so the fourth status crashed on its first real call",
          not _unrenderable, "; ".join(_unrenderable) or "all 4 render")

    # ---- FR23: AN ASSERTION TOOL THAT COULD NOT ANSWER --------------------
    #
    # A failed check is a FACT about the page. A check that never ran is the
    # ABSENCE of one, and the runner reported the second as the first. Every
    # way a verification call can go wrong was handled on the ACT path (FR16)
    # and on neither VERIFY path:
    #
    #   gate refuses search_page -> "the result-string contract moved"
    #   PAUSE mid-run            -> the same, after a 6s poll
    #   gate refuses get_url     -> the refusal TEXT reported as the url
    #   the bridge drops         -> an UNCAUGHT exception out of start(), with
    #                               no step named and no `at`, on a flow whose
    #                               earlier steps had already mutated the app
    #
    # The first three name a cause nobody verified (#33/C15) and send a reader
    # hunting for a parser mismatch that does not exist -- `recorder.
    # query_total`'s own docstring records that sentence being printed for an
    # expired session, and fixed the ZERO case while leaving the REFUSED one.
    _GATE = ("Permission required: ChromeBridge is not allowed to act on "
             "https://app.test — allow this site in the side panel.")

    class _Bad(FakeBridge):
        """Answers normally except for one tool, which refuses or raises."""

        def __init__(self, entries, on, mode, text=""):
            super().__init__(entries)
            self.on, self.mode, self.text = on, mode, text

        async def call(self, tool, inp):
            if tool == self.on:
                self.calls.append((tool, dict(inp)))
                if self.mode == "raise":
                    raise RuntimeError("websocket closed")
                return self.text
            return await FakeBridge.call(self, tool, inp)

    def _one_step(exp):
        return Flow(name="v", steps=[Step(
            name="computer", input={"action": "left_click"},
            targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                                  "type": "", "name": "Save"}}},
            expect=exp)])

    async def _vrun(on, mode, text="", exp=None, flow=None):
        b = _Bad([E(1, "button", name="Save")], on, mode, text)
        try:
            return await start(flow or _one_step(
                exp or {"search": {"pattern": "Welcome", "min": 1}}),
                1, b.call, b.entries_fn), None
        except Exception as exc:          # pre-fix: this is how it comes back
            return None, f"{type(exc).__name__}: {exc}"

    rS, eS = await _vrun("search_page", "refuse", _GATE)
    check("FR23 an assertion tool that was REFUSED says so — it never looked, "
          "so the check did not run, and blaming the result-string contract "
          "names a cause nobody verified",
          eS is None and rS["status"] == FAILED
          and "REFUSED" in rS["reason"] and "contract moved" not in rS["reason"],
          f'{eS or rS["status"]}: {(rS or {}).get("reason", "")[:120]!r}')
    rU, eU = await _vrun("get_url", "refuse", _GATE, exp={"url": "https://app.test/done"})
    check("FR23b ...including get_url, which reported the refusal TEXT as the "
          "page's url",
          eU is None and rU["status"] == FAILED and "REFUSED" in rU["reason"],
          f'{eU or rU["status"]}: {(rU or {}).get("reason", "")[:120]!r}')
    rX, eX = await _vrun("search_page", "raise")
    check("FR23c ...and one that RAISES stops the run naming the step and "
          "saying the step RAN, instead of escaping start() as a traceback "
          "with no `at` — FR16's defect in the two places FR16 did not reach",
          eX is None and rX["status"] == FAILED and rX["at"] == 0
          and "RAN" in rX["reason"],
          f'{eX or rX["status"]}: {(rX or {}).get("reason", "")[:120]!r}')
    # ---- FR29: WHAT THE STEP BEFORE SAID TRAVELS WITH THE RAISE. A CI-only
    # failure read `step 1 (javascript_tool) raised: ChromeBridge cannot act on
    # about:blank` after step 0, a navigate, had PASSED. Both steps run in the
    # same tab (`inp["tabId"] = self.cur_tab`, unconditional), so the wrong-tab
    # theory was already excluded, and what remained -- "navigate reported a
    # commit that never happened" (#40's class) against "the page went away
    # afterwards" -- could not be told apart, because the previous step's
    # result was discarded. Not reproducible locally over a faithful 12/12
    # full-arm run, so per #50 it is not guessed at; it is made to leave a
    # trace. Without this check the next refactor drops the trace in silence,
    # which is the half-contract failure this repo has found six times.
    _trace_calls = []
    async def _trace_call(name, inp):
        _trace_calls.append(name)
        if len(_trace_calls) == 1:
            return "Navigated to http://localhost:8787/, title: Acme Ops"
        raise RuntimeError("ChromeBridge cannot act on about:blank")
    async def _trace_entries(_t):
        return []
    _tf = Flow(name="trace", origin="http://localhost:8787",
               steps=[Step(name="navigate", input={"url": "http://localhost:8787/"}),
                      Step(name="javascript_tool",
                           input={"action": "javascript_exec", "text": "1"})])
    _tr = await start(_tf, 1, _trace_call, _trace_entries)
    check("FR29 a step that RAISES names what the step before it returned, so "
          "'the tool lied' and 'the page went away' stop reading the same",
          _tr["status"] == FAILED
          and "step 0 (navigate) had returned" in _tr["reason"]
          and "Navigated to" in _tr["reason"],
          f'{_tr["status"]}: {_tr["reason"][:150]!r}')

    _t0_calls = []
    async def _t0_call(name, inp):
        _t0_calls.append(name)
        raise RuntimeError("boom on the very first step")
    _tf0 = Flow(name="trace0", origin="http://localhost:8787",
                steps=[Step(name="navigate", input={"url": "http://localhost:8787/"})])
    _tr0 = await start(_tf0, 1, _t0_call, _trace_entries)
    check("FR29b CONTROL: a raise on step 0 claims nothing about a step before "
          "it, because there is none",
          _tr0["status"] == FAILED and "had returned" not in _tr0["reason"],
          f'{_tr0["status"]}: {_tr0["reason"][:120]!r}')

    _preflow = Flow(name="p", require={"search": {"pattern": "Welcome", "min": 1}},
                    steps=[Step(name="computer", input={"action": "left_click"},
                                targets={"ref": {"level": 1,
                                                 "desc": {"tag": "button", "role": "",
                                                          "type": "", "name": "Save"}}})])
    rP, eP = await _vrun("search_page", "raise", flow=_preflow)
    check("FR23d ...and so does the PRECONDITION, which is the same checks "
          "asked at a different moment (#21) and was the other unguarded site",
          eP is None and rP["status"] == FAILED
          and "precondition" in rP["reason"],
          f'{eP or rP["status"]}: {(rP or {}).get("reason", "")[:120]!r}')

    # THE TWO CONTROLS. "Call every failure Unanswerable" would pass all four
    # above while deleting the distinction the change exists to make.
    rC, eC = await _vrun("search_page", "refuse", "some unparseable sentence")
    check("FR23e CONTROL: a result that is merely unreadable, with no refusal "
          "in it, still reports the result-string contract — that message is "
          "right for the case it was written for",
          eC is None and rC["status"] == FAILED
          and "contract moved" in rC["reason"] and "REFUSED" not in rC["reason"],
          f'{eC or rC["status"]}: {(rC or {}).get("reason", "")[:120]!r}')
    bOK = FakeBridge([E(1, "button", name="Save")])
    bOK.search_hits = 0
    rOK = await start(_one_step({"search": {"pattern": "Welcome", "min": 1}}),
                      1, bOK.call, bOK.entries_fn)
    check("FR23f CONTROL: an assertion that was EVALUATED and failed still "
          "reports the comparison, not an inability to ask",
          rOK["status"] == FAILED and "found 0" in rOK["reason"]
          and "REFUSED" not in rOK["reason"],
          f'{rOK["status"]}: {rOK["reason"][:100]!r}')

    # ---- FR19: `text` was matched with `in`, unanchored at both ends -------
    async def _text_run(recorded, live):
        class _T(FakeBridge):
            async def call(self, tool, inp):
                self.calls.append((tool, dict(inp)))
                if tool == "query_elements":
                    return '1 element(s) match %r\n  <div ref_9> %s' % (
                        inp.get("selector"), json.dumps(live))
                return await FakeBridge.call(self, tool, inp)
        b = _T([E(1, "button", name="Save")])
        f = Flow(name="t", steps=[Step(
            name="computer", input={"action": "left_click"},
            targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                                  "type": "", "name": "Save"}}},
            expect={"query": {"selector": "#s", "count": 1, "text": recorded}})])
        return (await start(f, 1, b.call, b.entries_fn))["status"]

    inversions = [("active", "inactive"), ("Approved", "Not Approved"),
                  ("In stock", "Not In stock"), ("3 items", "13 items"),
                  ("10.00", "110.00")]
    got = [await _text_run(a, b) for a, b in inversions]
    check("FR19 a recorded status cannot be satisfied by its own negation — "
          "`in` is unanchored at BOTH ends, so all five of these passed",
          all(g == FAILED for g in got), str(list(zip(inversions, got))))
    check("FR19b CONTROL: the tolerance that justified `in` is kept — HTML "
          "collapses whitespace when it paints, so reflow still passes",
          await _text_run("3 items left", "3   items\n  left") == PASSED)
    check("FR19c CONTROL: an exact match still passes",
          await _text_run("Durian", "Durian") == PASSED)

    # ---- FO7: `expect` was validated nowhere ------------------------------
    def _load_expect(exp):
        try:
            FM.Step.from_json({"name": "computer", "input": {}, "expect": exp})
            return None
        except ValueError as exc:
            return str(exc)

    bad_expects = [("a typo'd kind", {"querry": {"selector": "tr", "count": 99}}, "querry"),
                   ("a future kind", {"console": {"pattern": "X", "absent": True}}, "console"),
                   ("a misspelt field", {"query": {"selctor": "tr", "count": 99}}, "selector"),
                   ("a miscased field", {"query": {"selector": "tr", "Count": 99}}, "Count")]
    outs = [(lbl, _load_expect(e), needle) for lbl, e, needle in bad_expects]
    check("FO7 an unrecognised key in `expect` is REFUSED at load, naming it — "
          "all four of these used to assert nothing, three of them in silence",
          all(msg and needle in msg for _l, msg, needle in outs),
          "; ".join(f"{l}:{(m or 'ACCEPTED')[:60]}" for l, m, _n in outs))
    check("FO7b CONTROL: every shape the recorder actually emits still loads, "
          "including a list of checks and the search flags",
          _load_expect({"url": "https://x/y",
                        "search": [{"pattern": "a", "min": 1, "observed": 2,
                                    "regex": True, "css_scope": "#m",
                                    "case_sensitive": True},
                                   {"pattern": "b", "absent": True}],
                        "query": [{"selector": "tr", "count": 4},
                                  {"selector": "#c", "count": 1, "text": "x",
                                   "attrs": {"value": "v"}}]}) is None)
    try:
        FM.Flow.from_json({"schema": FM.SCHEMA, "name": "r", "steps": [],
                           "require": {"quary": {"selector": "tr"}}})
        _req_msg = None
    except ValueError as exc:
        _req_msg = str(exc)
    check("FO7c ...and a flow's `require` goes through the same validation — it "
          "is the same shape asked at a different moment (#21)",
          _req_msg and "quary" in _req_msg, str(_req_msg)[:90])

    # ---- FS7: settle_ms widened the assertion window and not the target ----
    _sm, _pm = Run.SETTLE_MS, Run.POLL_MS
    Run.SETTLE_MS, Run.POLL_MS = 100, 20

    async def _late_target(settle_ms):
        class _Late:
            def __init__(self):
                self.n, self.calls = 0, []
            async def entries_fn(self, tabId=None):
                self.n += 1
                return [E(1, "button", name="Save")] if self.n >= 10 else []
            async def call(self, tool, inp):
                self.calls.append((tool, dict(inp)))
                return "ok"
        b = _Late()
        f = Flow(name="late", steps=[Step(
            name="computer", input={"action": "left_click"},
            targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                                  "type": "", "name": "Save"}}},
            expect={}, settle_ms=settle_ms)])
        return (await start(f, 1, b.call, b.entries_fn))["status"]

    _no_margin = await _late_target(0)
    _margin = await _late_target(600)
    Run.SETTLE_MS, Run.POLL_MS = _sm, _pm
    check("FS7 the margin the recording measured widens the window for the "
          "TARGET too, not only for the assertions — #59's live failure was "
          "target resolution on a slow SPA",
          _margin == PASSED and _no_margin != PASSED,
          f"with margin={_margin} without={_no_margin}")

    # ---- FW8 / FN1: the two halves that were written and never read --------
    fw8, rw8 = _record([
        ("query_elements", {"tabId": 1, "selector": "tbody tr"},
         "4 element(s) match 'tbody tr'"),
        ("computer", {"action": "left_click", "tabId": 1}, "ok"),
        ("query_elements", {"tabId": 1, "selector": "tbody tr"},
         "4 element(s) match 'tbody tr'"),
    ], fbp)
    _rev = [r for st in fw8.steps for r in getattr(st, "review", [])]
    check("FW8 what the recording could not vouch for is written INTO THE FILE, "
          "where the person re-grading a recorded assertion is actually reading",
          any(r.startswith("hollow:") for r in _rev), str(_rev))
    _rt = FM.Flow.from_json(json.loads(json.dumps(fw8.to_json()))).steps[0]
    check("FW8b ...and it survives the file format, so it reaches a diff, "
          "--check-only and CI",
          bool(_rev) and getattr(_rt, "review", None) == fw8.steps[0].review)

    # ---- FW9: THE ONE THAT CATCHES A FALSE **PASS** --------------------
    # #57 catches a check that cannot fail; #68 one that carries no evidence.
    # Both are about the check's own history. This is a third axis: the check is
    # live and real and changed, and it does not mention the thing the step
    # acted on, so it cannot tell a correct action from one that landed on a
    # neighbour.
    # DEMONSTRATED on a flow shipped an hour before this was written: target
    # name="Добавить" under="Консервы", assertion `[aria-label="Убрать"] count
    # 1`. Point the same step at the third «Добавить» under a DIFFERENT section
    # -- another product entirely -- and the replay reports PASS 3/3 in 0.86s,
    # because "one remove button exists" is true whichever product you add.
    def _reviews(target, selector):
        """Drive the recorder through its REAL api -- before/after/compile --
        rather than hand-building raw records, which is also the half that
        proves the warning survives the compile."""
        r = Recorder("x", FakeBridge([]).entries_fn, origin="https://shop.test")
        _inp = {"action": "left_click", "ref": "ref_9", "tabId": 5}
        r.after("navigate", {"url": "https://shop.test/c", "tabId": 5},
                "Navigated to https://shop.test/c", {})
        r.after("query_elements", {"tabId": 5, "selector": selector},
                f"No element matches {selector!r}", {})
        r.after("computer", _inp, "clicked", {"ref": target})
        r.after("query_elements", {"tabId": 5, "selector": selector},
                f"1 element(s) match {selector!r}:\n  <button ref_4> (no text)", {})
        f, _rep = r.compile()
        return [rv for st in f.steps for rv in (st.review or [])]

    _amb = {"level": 6, "of": 3, "nth": 2,
            "desc": {"tag": "button", "role": "", "type": "button",
                     "name": "Add", "section": "main", "under": "Canned goods"},
            "full": {"tag": "button", "role": "", "type": "button",
                     "name": "Add", "section": "main", "under": "Canned goods"}}
    # `desc` is what the ladder RESOLVED on; `full` is always stored alongside.
    # FW10c was vacuous until `under` was added here: its fixture had no
    # heading, so it passed because the PAGE offered nothing rather than
    # because the target was unique. An uninformed audit caught that.
    _uniq = {"level": 2,
             "desc": {"tag": "button", "role": "", "type": "button",
                      "name": "Place the order", "section": "main"},
             "full": {"tag": "button", "role": "", "type": "button",
                      "name": "Place the order", "section": "main",
                      "under": "Checkout", "near": "Total $42"}}

    _r1 = _reviews(_amb, "[aria-label='Remove']")
    check("FW10 a step that had to be disambiguated, asserting nothing that "
          "identifies it, is named -- its assertions would pass on a neighbour",
          any(r.startswith("unscoped:") for r in _r1), str(_r1))

    # CONTROL 1: the assertion DOES name the record. Nothing to warn about --
    # without this, "always warn" would satisfy FW9 and the line would mean
    # nothing on the flows that got it right.
    _r2 = _reviews(_amb, "[data-section='Canned goods'] .remove")
    check("FW10b CONTROL: ...and it is silent when an assertion names what the "
          "step acted on",
          not any(r.startswith("unscoped:") for r in _r2), str(_r2))

    # CONTROL 2: a target that resolved on its OWN NAME has no neighbour to be
    # confused with, so warning there would fire on the commonest shape there
    # is -- click Submit, assert the url changed. #15's always-on warning,
    # priced once and deleted twice in this project.
    _r3 = _reviews(_uniq, "[aria-label='Remove']")
    check("FW10c CONTROL: a target unique on its own name is not warned about, "
          "however unrelated its assertion",
          not any(r.startswith("unscoped:") for r in _r3), str(_r3))

    # ---- FW11: A SEARCH FOR WHAT YOU TYPED IS SATISFIED BY THE ECHO ----
    # DEMONSTRATED on a real recorded flow whose only final assertion is
    # `search_page("{{investor_name}}") min 1`: replayed where the Add silently
    # fails and the page renders "Could not add ZZ Flow Watch Two: … already
    # exists", it PASSES 5/5 with no record created, because the name is in the
    # ERROR. Every search check in the corpus is `min: 1` presence, and presence
    # of a string you supplied is the one thing an app echoes back whatever the
    # outcome. Decidable without knowing any error wording: `_paramize` rewrote
    # the pattern to `{{name}}` exactly when it IS a value this flow types.
    async def _search_reviews(typed, pattern):
        _fb = FakeBridge([E(1, "input", type_="text", name="Name", section="main",
                            editable=True),
                          E(2, "button", type_="submit", name="Save",
                            section="main")])
        r = Recorder("x", _fb.entries_fn, origin="https://app.test")
        r.after("navigate", {"url": "https://app.test/new", "tabId": 5},
                "Navigated to https://app.test/new", {})
        _fi = {"fields": [{"ref": "ref_1", "value": typed}], "tabId": 5}
        _tg = await r.before("fill_form", _fi)
        r.after("fill_form", _fi, "Filled 1 field", _tg)
        r.after("search_page", {"tabId": 5, "pattern": pattern},
                f'No match for "{pattern}"', {})
        _tg2 = await r.before("computer", {"action": "left_click", "ref": "ref_2",
                                           "tabId": 5})
        r.after("computer", {"action": "left_click", "ref": "ref_2", "tabId": 5},
                "clicked", _tg2)
        r.after("search_page", {"tabId": 5, "pattern": pattern},
                f'1 match(es) for "{pattern}"', {})
        f, _rep = r.compile()
        return [rv for st in f.steps for rv in (st.review or [])]

    _e1 = await _search_reviews("ZZ Flow Watch Two", "ZZ Flow Watch Two")
    check("FW11 a search assertion whose pattern is a value the flow TYPES is "
          "named -- the app echoes your input back whether it succeeded or not",
          any(r.startswith("echo:") for r in _e1), str(_e1))

    # CONTROL: a search for something the APP produces carries no such warning.
    # Without it "always warn" would satisfy FW11 and the line would fire on
    # every flow that searches for anything at all.
    _e2 = await _search_reviews("ZZ Flow Watch Two", "Record created")
    check("FW11b CONTROL: a search for a string the flow did NOT type is not "
          "warned about",
          not any(r.startswith("echo:") for r in _e2), str(_e2))

    # ---- FW12: THE POSITIONAL WARNING NAMED A USER ACTION ----------------
    # It said "re-sort that list", which takes somebody. The dangerous case
    # needs nobody: a recency list that gains a row at the top and drops its
    # oldest leaves the COUNT and the ORDER identical while every index shifts,
    # so the crowd-check cannot see it. Measured on 20 frozen sites with a churn
    # arm: the unwitnessed half bound to the WRONG element 100% of the time with
    # 0% refusals.
    _pos = Flow(name="p", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": {"level": 6, "of": 4, "nth": 1,
                         "desc": {"tag": "button", "role": "", "type": "button",
                                  "name": "Open", "section": "main"}}},
        expect={})])
    _pr = Recorder("p", FakeBridge([]).entries_fn)
    _pr.raw = []
    from core.flows.descriptor import unwitnessed_ordinal as _uo
    check("FW12 an unwitnessed ordinal is still recognised as positional",
          _uo(_pos.steps[0].targets["ref"]) is True,
          str(_pos.steps[0].targets["ref"]))
    _rsrc = (ROOT / "core" / "flows" / "recorder.py").read_text(encoding="utf-8")
    check("FW12b ...and the warning names CHURN, which needs no user, not only "
          "a re-sort, which does",
          "CHURN" in _rsrc and "churns between two CI runs" in _rsrc,
          "churn named" if "CHURN" in _rsrc else "only re-sort is named")

    nb = FakeBridge([])
    noted = Flow(name="n", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                              "type": "", "name": "Nope"}}},
        expect={}, note="dismiss the cookie banner so the grid is reachable")])
    rn = await start(noted, 1, nb.call, nb.entries_fn)
    check("FN1 a step's `note` is read when that step stops the run — 'why is "
          "this step here' is exactly the question a failure asks",
          "dismiss the cookie banner" in rn["reason"], str(rn["reason"])[-120:])
    nb2 = FakeBridge([])
    rn2 = await start(Flow(name="n2", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                              "type": "", "name": "Nope"}}},
        expect={})]), 1, nb2.call, nb2.entries_fn)
    check("FN1b CONTROL: a step with no note says nothing extra",
          "the flow says this step is here" not in rn2["reason"])

    # ======================================================================
    # CONCEPTUAL BREAKS — docs/research/FLOWS-CONCEPTUAL-BREAKS-2026-11.md
    #
    # Each of these reproduces a shape a recorded flow meets in the wild and
    # that nothing in the loop had an answer for. The ones that MATTER are the
    # ones where the old code reported a clean pass.
    # ======================================================================

    # ---- FT5: A TAB THE **PAGE** OPENED ----------------------------------
    # #58 taught the runner to follow a tab the FLOW creates with
    # tabs_create_mcp. A tab the PAGE creates -- target="_blank", a payment
    # popup, an OAuth window -- joins the group, becomes ACTIVE, and has no name
    # a recording can carry. Measured with this exact fixture before the fix:
    # the recording clicked Download in the popup and the replay clicked the
    # ORIGINAL tab's Download button and reported PASSED 3/3. A different
    # element, in a different document, reported as a clean pass.
    _pop_home = [E(1, "a", name="Open report", href="/r"),
                 E(2, "button", name="Download")]
    _pop_new = [E(5, "button", name="Download")]

    class _TwoTab(FakeBridge):
        async def entries_fn(self, tabId=None):
            return list(_pop_new if tabId == 9 else _pop_home)

    _tt = _TwoTab(_pop_home)
    _rt5 = Recorder("popup", _tt.entries_fn)
    for _tool, _in, _res in [
            ("navigate", {"url": "https://app.test/x", "tabId": 7}, "Navigated"),
            ("computer", {"action": "left_click", "ref": "ref_1", "tabId": 7}, "ok"),
            ("computer", {"action": "left_click", "ref": "ref_5", "tabId": 9}, "ok"),
            ("get_url", {"tabId": 9}, '{"url": "https://app.test/report"}')]:
        _rt5.after(_tool, _in, _res, await _rt5.before(_tool, _in))
    _fpop, _rpop = _rt5.compile()
    check("FT5 a call made in a tab the PAGE opened is NOT compiled into the "
          "flow — the replay pins every step to one tab, so keeping it means "
          "acting on the wrong document and reporting a pass",
          [s.name for s in _fpop.steps] == ["navigate", "computer"]
          and [t for _n, t in _rpop.get("off_tab", [])] == [9, 9],
          f"steps={[s.name for s in _fpop.steps]} off_tab={_rpop.get('off_tab', [])}")
    check("FT5b ...and the OBSERVATIONS made there go too, or the other tab's "
          "state becomes this step's postcondition",
          not _fpop.steps[-1].expect, str(_fpop.steps[-1].expect))
    check("FT5c ...and the report names the tab and the recovery, rather than "
          "leaving a shorter flow to be noticed",
          any("tab 9" in n and "tabs_create_mcp" in n for n in _rpop["notes"]),
          str(_rpop["notes"])[:160])

    # THE CONTROL that this did not just start dropping steps. A recording that
    # names ONE tab throughout is untouched -- without this, "drop everything
    # that names a tab" would satisfy FT5 and delete the feature.
    _tt2 = _TwoTab(_pop_home)
    _rt6 = Recorder("one", _tt2.entries_fn)
    for _tool, _in in [("navigate", {"url": "https://app.test/x", "tabId": 7}),
                       ("computer", {"action": "left_click", "ref": "ref_1", "tabId": 7}),
                       ("computer", {"action": "left_click", "ref": "ref_2", "tabId": 7})]:
        _rt6.after(_tool, _in, "ok", await _rt6.before(_tool, _in))
    _f1t, _r1t = _rt6.compile()
    check("FT6 CONTROL: a single-tab recording keeps every step and reports "
          "nothing", len(_f1t.steps) == 3 and not _r1t.get("off_tab", []),
          f"{len(_f1t.steps)} steps, off_tab={_r1t.get('off_tab', [])}")

    # ...and the control for the other direction: a tab the FLOW made is the
    # tab the flow is in, so calls naming it are kept (FT1/FT2 assert the
    # runner's half; this asserts the recorder agrees with it).
    _tt3 = _TwoTab(_pop_home)
    _rt7 = Recorder("made", _tt3.entries_fn)
    _rt7.after("tabs_create_mcp", {}, '{"tabId": 9}', {})
    _mk = {"action": "left_click", "ref": "ref_5", "tabId": 9}
    _rt7.after("computer", _mk, "ok", await _rt7.before("computer", _mk))
    _fmk, _rmk = _rt7.compile()
    check("FT7 CONTROL: a tab the FLOW created with tabs_create_mcp is the tab "
          "the flow is in, so calls naming it are kept — the recorder reads the "
          "created id the same way the runner does (rule 17)",
          [s.name for s in _fmk.steps] == ["tabs_create_mcp", "computer"]
          and not _rmk.get("off_tab", []),
          f"steps={[s.name for s in _fmk.steps]} off_tab={_rmk.get('off_tab', [])}")

    # ---- FW14: target="_blank" -------------------------------------------
    # The IMPLICIT half of FT5, which no tabId can catch: once the popup is
    # active, a call that names no tabId goes THERE while the replay stays
    # here, and nothing in the recording says so. `newTab` is `target="_blank"`
    # read off the element by the collector, so this is a declaration rather
    # than an inference.
    _blank_page = [E(1, "a", name="Open report", href="/r"),
                   E(2, "button", name="Acknowledge")]
    _blank_page[0]["newTab"] = True

    async def _rec_blank(seq, page):
        _b = FakeBridge(page)
        _r = Recorder("b", _b.entries_fn)
        for _tool, _in in seq:
            _r.after(_tool, _in, "ok", await _r.before(_tool, _in))
        return _r.compile()

    _fb, _rb = await _rec_blank(
        [("computer", {"action": "left_click", "ref": "ref_1", "tabId": 7}),
         ("computer", {"action": "left_click", "ref": "ref_2", "tabId": 7})],
        _blank_page)
    check("FW14 a click on a link declaring target=\"_blank\" is named when the "
          "recording CONTINUES after it — the steps that follow replay in the "
          "tab the flow started in, not the one the link opens",
          _rb.get("opens_new_tab", []) == [0]
          and any(r.startswith("opens-new-tab:") for r in _fb.steps[0].review),
          f"opens_new_tab={_rb.get('opens_new_tab', [])}")
    _fb2, _rb2 = await _rec_blank(
        [("computer", {"action": "left_click", "ref": "ref_1", "tabId": 7})],
        _blank_page)
    check("FW14b CONTROL: a flow that ENDS on that click has nothing left to "
          "mis-target, so it says nothing — a warning that fires on every "
          "_blank link is the always-on noise #15 priced",
          _rb2.get("opens_new_tab", []) == [], str(_rb2.get("opens_new_tab", [])))
    _fb3, _rb3 = await _rec_blank(
        [("computer", {"action": "left_click", "ref": "ref_1", "tabId": 7}),
         ("computer", {"action": "left_click", "ref": "ref_2", "tabId": 7})],
        [E(1, "a", name="Open report", href="/r"), E(2, "button", name="Acknowledge")])
    check("FW14c CONTROL: an ordinary link with steps after it says nothing — "
          "the flag is the page's own target attribute, not the tag",
          _rb3.get("opens_new_tab", []) == [], str(_rb3.get("opens_new_tab", [])))

    # ---- FD24: the recorder could not READ the result of a click ---------
    # An MCP tool answers with a string OR with a list of content objects, and
    # `computer` -- every click, drag, scroll and keystroke -- answers with the
    # list. `after()` stored `result if isinstance(result, str) else ""`, so the
    # text was discarded for exactly that tool: a click answering
    # "*** NOT DELIVERED" (#56's dead trusted-input channel) stored '', refused()
    # returned None, and the step was compiled in as a real action with
    # `dropped: 0 failed call(s)`. The record-time guard FLOWS-FAILURE-SURFACE
    # 1.1 calls CLOSED has only ever worked for the fill family.
    # The RUNNER saw it by accident -- it stringifies the live object and a
    # list's repr contains its items' text -- so the two halves of one project
    # read one result two different ways, and the blind half was the one that
    # WRITES THE FILE (rule 17).
    try:
        from core.flows.recorder import result_text as _result_text
    except ImportError:          # the pre-fix arm, for the ablation
        def _result_text(r):
            return r if isinstance(r, str) else ""

    class _TC:
        def __init__(self, text):
            self.type, self.text = "text", text

    class _IC:
        def __init__(self, data):
            self.type, self.data = "image", data

    async def _click_result(res):
        _b = FakeBridge([E(2, "button", name="Delete")])
        _r = Recorder("r", _b.entries_fn)
        _r.after("computer", {"action": "left_click", "tabId": 7}, res, {})
        return _r, _r.compile()

    _rr, (_fdel, _rdel) = await _click_result(
        [_TC("left_click on [mmid='2'] — landed at (1,2). "
             "*** NOT DELIVERED: the page recorded no event ***")])
    check("FD24 a click whose tool said *** NOT DELIVERED is dropped at compile "
          "— it is the one tool that reports a dead input channel and the one "
          "whose result the recorder could not read",
          not _fdel.steps and _rdel["dropped_errors"] == 1,
          f"steps={[s.name for s in _fdel.steps]} dropped={_rdel['dropped_errors']}")
    check("FD24b ...because the TEXT is stored, whatever shape the tool answered in",
          FR_NO_EFFECT not in _rr.raw[0]["result"]
          and "NOT DELIVERED" in _rr.raw[0]["result"],
          repr(_rr.raw[0]["result"])[:80])
    _rr2, (_fok2, _rok2) = await _click_result(
        [_TC("left_click on [mmid='2'] — landed at (1,2).")])
    check("FD24c CONTROL: an ordinary click in the same shape is kept",
          [s.name for s in _fok2.steps] == ["computer"],
          str([s.name for s in _fok2.steps]))
    check("FD24d ...and an IMAGE part contributes no text — `computer"
          "(action=\"screenshot\")` carries a base64 payload in its repr, and "
          "the recorder holds every raw call for the length of the recording",
          _result_text([_IC("A" * 500), _TC("screenshot captured")])
          == "\nscreenshot captured",
          repr(_result_text([_IC("A" * 500), _TC("screenshot captured")]))[:60])

    # ---- FW15: the tool said the page did not react ----------------------
    # `NOT DONE:` already drops a step at compile. `NO EFFECT:` -- the other
    # token the extension emits from the same ok/not-ok branch -- was read only
    # by the RUNNER, so a click the extension itself reported as having no
    # detectable effect was compiled in and said nothing to the person who could
    # still re-click it. Reproduced live against a fixture whose Delete goes
    # through a confirm(): the click reported exactly this.
    _ne = FakeBridge([E(2, "button", name="Delete")])
    _rne = Recorder("ne", _ne.entries_fn)
    _nei = {"action": "left_click", "ref": "ref_2", "tabId": 7}
    _rne.after("computer", _nei,
               "left_click on [mmid='2'] — landed at (1,2). " + FR_NO_EFFECT
               + "WARNING: the click was delivered and nothing moved",
               await _rne.before("computer", _nei))
    _fne, _rne2 = _rne.compile()
    check("FW15 a step whose own tool reported NO DETECTABLE EFFECT is named at "
          "RECORD time, which is the one moment it is cheap to act on",
          _rne2.get("no_effect", []) == [0]
          and any(r.startswith("no-effect:") for r in _fne.steps[0].review),
          f"no_effect={_rne2.get('no_effect', [])}")
    check("FW15b ...and it is NOT dropped — 'no DETECTABLE effect' is not 'no "
          "effect' (a native select opening looks like this), which is why the "
          "runner treats it as fatal only for a step nothing could catch",
          len(_fne.steps) == 1, f"{len(_fne.steps)} steps")
    _ne2 = FakeBridge([E(2, "button", name="Delete")])
    _rne3 = Recorder("ok", _ne2.entries_fn)
    _rne3.after("computer", _nei, "left_click on [mmid='2'] — landed at (1,2).",
                await _rne3.before("computer", _nei))
    _fok, _rok = _rne3.compile()
    check("FW15c CONTROL: an ordinary click says nothing",
          _rok.get("no_effect", []) == [], str(_rok.get("no_effect", [])))

    # ---- FW16: an input that is not a descriptor and never will be -------
    # model.py's comment beside REF_KEYS has said since it was written that "the
    # recorder marks it rather than pretending otherwise". NOTHING MARKED IT: a
    # drag compiled to literal pixels with no target, no review line and no
    # note, and an `upload_image` wrote `img_3` -- a counter into the recording
    # session's own screenshot registry -- into a file meant to be committed.
    # Principle 18: a comment asserting a guarantee the code does not have.
    _op = FakeBridge([E(2, "button", name="Drop here")])
    _rop = Recorder("op", _op.entries_fn)
    _rop.after("computer", {"action": "drag", "start": [1, 2],
                            "coordinate": [3, 4], "tabId": 7}, "ok", {})
    _ii = {"imageId": "img_3", "ref": "ref_2", "tabId": 7}
    _rop.after("upload_image", _ii, "ok", await _rop.before("upload_image", _ii))
    _fop, _rop2 = _rop.compile()
    check("FW16 a coordinate and an imageId are MARKED on the step that carries "
          "them — neither is re-resolved, and an imageId resolves in a later "
          "session to a DIFFERENT image rather than to none",
          _rop2.get("opaque_inputs", []) == [(0, "coordinate"), (1, "imageId")],
          str(_rop2.get("opaque_inputs", [])))
    check("FW16b ...on the step, so it reaches the JSON diff and --check-only "
          "and not only the transcript (#68)",
          all(any(r.startswith("opaque-input:") for r in s.review)
              for s in _fop.steps), str([s.review for s in _fop.steps]))
    _op2 = FakeBridge([E(2, "button", name="Save")])
    _rop3 = Recorder("plain", _op2.entries_fn)
    _pi = {"action": "left_click", "ref": "ref_2", "tabId": 7}
    _rop3.after("computer", _pi, "ok", await _rop3.before("computer", _pi))
    _fp2, _rp2 = _rop3.compile()
    check("FW16c CONTROL: a ref-addressed click carries neither",
          _rp2.get("opaque_inputs", []) == [], str(_rp2.get("opaque_inputs", [])))

    # ---- FD22: a ref into a CROSS-ORIGIN frame ---------------------------
    # `read_page` appends cross-frame elements as `f<frameId>:<n>`; the
    # STRUCTURED array a recording is described from is built before that pass
    # and never carries them (background.js: `if (!params?.structured …)`).
    # Measured live on a fixture serving one frame from `localhost` and the page
    # from `127.0.0.1`: the inner button is in the listing and absent from
    # `_flow_entries`. The step was already dropped; what it said -- "not in the
    # current listing" -- reads as nonsense to an agent that had just read it
    # out of one.
    _cf = FakeBridge([E(2, "button", name="Accept")])
    _rcf = Recorder("cf", _cf.entries_fn)
    _cfi = {"action": "left_click", "ref": "ref_f12:3", "tabId": 7}
    _rcf.after("computer", _cfi, "ok", await _rcf.before("computer", _cfi))
    _fcf, _rcf2 = _rcf.compile()
    check("FD22 a cross-origin-frame ref is dropped AND told apart from a ref "
          "that is simply gone",
          not _fcf.steps
          and any("CROSS-ORIGIN IFRAME" in n for n in _rcf2["notes"]),
          str(_rcf2["notes"])[:150])
    _rcf3 = Recorder("cf2", _cf.entries_fn)
    _cfi2 = {"action": "left_click", "ref": "ref_404", "tabId": 7}
    _rcf3.after("computer", _cfi2, "ok", await _rcf3.before("computer", _cfi2))
    _, _rcf4 = _rcf3.compile()
    check("FD22b CONTROL: an ordinary missing ref keeps the plain message",
          not any("CROSS-ORIGIN" in n for n in _rcf4["notes"])
          and any("not in the current listing" in n for n in _rcf4["notes"]),
          str(_rcf4["notes"])[:120])

    # ---- FR25: A FLOW WITH NO STEPS REPORTED **PASSED** -------------------
    # The worst thing a test runner can do. Reachable without a hand edit: four
    # separate rules drop a step, so a recording where every call errored, was
    # refused, named an undescribable ref or carried a selector-addressed typed
    # value compiles to nothing, saves, and replays green for ever.
    _eb = FakeBridge([])
    _re = await start(Flow(name="empty", origin="https://app.test"), 1,
                      _eb.call, _eb.entries_fn)
    check("FR25 a flow with NO steps FAILS rather than reporting a pass",
          _re["status"] == FAILED and "NO steps" in _re["reason"],
          f'{_re["status"]}: {_re["reason"][:90]}')
    _eb2 = FakeBridge([E(1, "button", name="Go")])
    _eb2.url = "https://app.test/done"
    _re2 = await start(Flow(name="one", origin="https://app.test", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                              "type": "", "name": "Go"}}})]),
        1, _eb2.call, _eb2.entries_fn)
    check("FR25b CONTROL: a flow with one real step still passes",
          _re2["status"] == PASSED, str(_re2["status"]))

    # ---- FR26: the session that expires mid-flow -------------------------
    # The realistic overnight failure. The app answers every later request with
    # its sign-in page, at a 200 and a plausible url, and the step that fails
    # reports "no element on the page matches this step's target" -- true, and a
    # description of the symptom. The fact is declared on BOTH sides: the
    # recording says where it was and get_url says where the tab is.
    _TGT = {"ref": {"level": 1, "desc": {"tag": "button", "role": "", "type": "",
                                         "name": "Delete record"}}}
    _login = [E(1, "input", type_="email", name="Email", section="form",
                clickable=False, editable=True)]

    async def _expire(urls, steps):
        _seq = list(urls)

        class _B(FakeBridge):
            async def call(self, tool, inp):
                if tool == "get_url":
                    return '{"url": "%s"}' % (_seq.pop(0) if len(_seq) > 1 else _seq[0])
                return await FakeBridge.call(self, tool, inp)
        _b = _B(_login)
        return await start(Flow(name="x", origin="https://app.test", steps=steps),
                           1, _b.call, _b.entries_fn)

    _steps = [Step(name="navigate", input={"url": "https://app.test/projects"},
                   expect={"path": "/projects"}),
              Step(name="computer", input={"action": "left_click"}, targets=_TGT)]
    _rx = await _expire(["https://app.test/projects",
                         "https://app.test/login?next=/projects"], _steps)
    check("FR26 a target that cannot be resolved names the PATH the tab is on "
          "when it is not the one the recording was on — a session that expired "
          "and bounced to a sign-in page is otherwise reported as one missing "
          "button",
          "different PATH" in _rx["reason"] and "/login" in _rx["reason"],
          _rx["reason"][:150])
    _rx2 = await _expire(["https://app.test/projects"], _steps)
    check("FR26b CONTROL: the same failure on the RIGHT page says nothing — a "
          "note that fires on every resolve failure is noise, not a cause",
          "different PATH" not in _rx2["reason"], _rx2["reason"][:120])
    _rx3 = await _expire(["https://app.test/login"],
                         [Step(name="computer", input={"action": "left_click"},
                               targets=_TGT)])
    check("FR26c CONTROL: with nothing recorded about where the step ran, no "
          "claim is made",
          "different PATH" not in _rx3["reason"], _rx3["reason"][:120])
    # ...AND THE ONE THAT CAUGHT ME. The first version also read a `navigate`'s
    # own url as a fallback, which is an INTENT and not an observation. Found by
    # running the chaos arm, not by reading: `acme-nav-badge` navigates to
    # /logout, /logout REDIRECTS to /login, and a genuine failure three steps
    # later was decorated with "'…/login' now against '/logout' then" -- a false
    # cause on a flow doing exactly what it recorded, which would fire on every
    # login flow and every canonical redirect. Principle 6, inside the note
    # written to serve principle 6.
    _rx4 = await _expire(["https://app.test/login"],
                         [Step(name="navigate", input={"url": "https://app.test/logout"}),
                          Step(name="computer", input={"action": "left_click"},
                               targets=_TGT)])
    check("FR26d CONTROL: a navigate's own url is an INTENT, not an observation "
          "— a redirect must not be reported as the tab being on the wrong page",
          "different PATH" not in _rx4["reason"], _rx4["reason"][:160])

    # ---- FR28: a step pinned by POSITION says so when it PASSES -----------
    # The recorder writes a `positional:` review line for a target nothing can
    # witness -- ~53% of ordinal-bearing descriptors (#72/#83) -- naming the
    # three mechanisms that break one without a user: a re-sort, CHURN, and a
    # VIRTUALISED list, where the crowd is the rendered WINDOW so the
    # composition check `len(hits) != of` can never fire. That line was in the
    # FILE and never in the RUN, which is the one moment a reader is asking
    # whether the replay did what they think it did.
    #
    # A REFUSAL WAS MEASURED FIRST AND REJECTED: 96 frozen sites, 135
    # unwitnessed crowds, 8 inside a real scrolling window -- 5.9%, i.e. under
    # 1% of all descriptors, for three halves of plumbing. (At 19 sites it read
    # 16.7% and would have justified building it; running wider is what caught
    # that.) So this is a NOTE, and it costs nothing: it reads a decided fact
    # off the step, the same way the `unevidenced:` guard does.
    _posflow = Flow(name="pos", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": {"level": 6, "of": 4, "nth": 1,
                         "desc": {"tag": "button", "role": "", "type": "",
                                  "name": "Delete"}}},
        review=["positional: ref is one of 4 controls that are identical in "
                "every declared field AND in their surroundings"])])
    _pb = FakeBridge([E(1, "button", name="Delete"), E(2, "button", name="Delete"),
                      E(3, "button", name="Delete"), E(4, "button", name="Delete")])
    _pr = await start(_posflow, 1, _pb.call, _pb.entries_fn)
    check("FR28 a step pinned by POSITION alone SAYS SO when it passes — a pass "
          "there is not evidence the right element was acted on",
          _pr["status"] == PASSED and "POSITION alone" in (_pr.get("reason") or ""),
          f'{_pr["status"]}: {(_pr.get("reason") or "")[:120]}')
    # FR28c — THE STORED LINE IS RE-CHECKED, NOT TRUSTED. A `positional:` review
    # line records what was true WHEN THE FLOW WAS RECORDED, so a flow written
    # before the content witness existed carries one on a step the witness now
    # resolves. Measured on the real `live-atoms-resort.flow.json`: step 2 has
    # both the line AND `atoms=['Acme Ltd','INV-1001']`, and
    # `unwitnessed_ordinal()` is False for that target. Reporting it would
    # announce "pinned by POSITION alone" about a WITNESSED step -- the #15
    # noise FR28b guards against, arriving through the FILE instead of the code.
    _wit = Flow(name="wit", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": {"level": 6, "of": 3, "nth": 0,
                         "atoms": ["Acme Ltd", "INV-1001"],
                         "desc": {"tag": "button", "role": "", "type": "",
                                  "name": "Delete"}}},
        review=["positional: ref is one of 3 controls that are identical in "
                "every declared field AND in their surroundings"])])
    _wb = FakeBridge([E(1, "button", name="Delete", atoms=["Acme Ltd", "INV-1001"]),
                      E(2, "button", name="Delete", atoms=["Globex", "INV-1002"]),
                      E(3, "button", name="Delete", atoms=["Initech", "INV-1003"])])
    _wr = await start(_wit, 1, _wb.call, _wb.entries_fn)
    check("FR28c a stale `positional:` line on a step the content witness now "
          "resolves is NOT reported — the line records what was true at RECORD "
          "time and the descriptor is asked instead",
          _wr["status"] == PASSED and "POSITION alone" not in (_wr.get("reason") or ""),
          f'{_wr["status"]}: {(_wr.get("reason") or "")[:90]!r}')

    # THE CONTROL. Without it "say it on every run" would pass FR28 while making
    # the line the always-on warning #15 priced.
    _npb = FakeBridge([E(1, "button", name="Delete")])
    _npr = await start(Flow(name="nopos", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                              "type": "", "name": "Delete"}}})]),
        1, _npb.call, _npb.entries_fn)
    check("FR28b CONTROL: a step with nothing positional about it says nothing",
          _npr["status"] == PASSED and "POSITION alone" not in (_npr.get("reason") or ""),
          f'{_npr["status"]}: {(_npr.get("reason") or "")[:80]!r}')

    # ---- FR27: an overlay that appears only on the REPLAY ----------------
    # A consent sheet or an onboarding tour fires on a fresh profile and on no
    # other run, and it marks the rest of the document aria-hidden, so every
    # descriptor stops resolving at once. `_surface_note` looked for role
    # listbox/menu/dialog and such an overlay is frequently a plain <div> with
    # no role -- but the COLLECTOR has already decided it is modal (#25: a
    # visible dialog whose siblings are aria-hidden) and stamps `section=dialog`
    # on what is inside it. Reading that asks the collector's answer instead of
    # forming a second opinion about what a dialog is (#18).
    _ov = FakeBridge([E(1, "button", name="Accept all", section="dialog"),
                      E(2, "button", name="Manage choices", section="dialog")])
    _rov = await start(Flow(name="ov", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                              "type": "", "name": "Delete record"}}})]),
        1, _ov.call, _ov.entries_fn)
    check("FR27 a roleless overlay the collector calls a dialog is named as the "
          "cause — otherwise an overlay that only ever appears on the replay "
          "reports itself as one missing button",
          "open" in _rov["reason"] and "dialog" in _rov["reason"],
          _rov["reason"][-150:])
    _nov = FakeBridge([E(1, "button", name="Somewhere else", section="main")])
    _rnov = await start(Flow(name="nov", steps=[Step(
        name="computer", input={"action": "left_click"},
        targets={"ref": {"level": 1, "desc": {"tag": "button", "role": "",
                                              "type": "", "name": "Delete record"}}})]),
        1, _nov.call, _nov.entries_fn)
    check("FR27b CONTROL: an ordinary page says nothing — a note that fires on "
          "every resolve failure is noise rather than a cause",
          "aria-hidden" not in _rnov["reason"], _rnov["reason"][-110:])

    # ---- FO9: a LEGAL key that asserts nothing ---------------------------
    # 2.4 refused an unknown key. This is the same silence wearing a valid name:
    # `{"min": 0}` passes every shape check and `tot < 0` is never true, so the
    # step reports a postcondition and has none.
    def _refused(exp):
        try:
            FM.validate_expect("t", exp)
        except ValueError as exc:
            return str(exc)
        return ""

    for _why, _exp in [("min below 1 on a query", {"query": {"selector": "tr", "min": 0}}),
                       ("min below 1 on a search", {"search": {"pattern": "x", "min": 0}}),
                       ("a query with nothing to compare", {"query": {"selector": "tr"}}),
                       ("a search that is neither present nor absent",
                        {"search": {"pattern": "x"}})]:
        _msg = _refused(_exp)
        check(f"FO9[{_why}] is refused at LOAD, naming what to write instead",
              bool(_msg), _msg[:110] or "ACCEPTED — asserts nothing, silently")
    check("FO9b CONTROL: count 0 is NOT refused — a disappearance is half of "
          "what a UI test checks (#63/D13), and refusing it would delete that",
          FM.validate_expect("t", {"query": {"selector": ".modal", "count": 0}}) is None)
    check("FO9c CONTROL: absent:true is not refused either",
          FM.validate_expect("t", {"search": {"pattern": "x", "absent": True}}) is None)

    # ---- FD23: dismiss_dialog MUTATES ------------------------------------
    # Accepting a confirm() takes the action behind it -- the tool's own
    # parameter documentation says so. It was classified as an OBSERVATION, so a
    # happy path that goes through a native dialog had the one call that
    # completes it folded away as scenery.
    check("FD23 dismiss_dialog is an ACTION, not an observation — a happy path "
          "that goes through a confirm() cannot be recorded otherwise",
          FM.mutates("dismiss_dialog", {"accept": True})
          and FM.mutates("dismiss_dialog", {}),
          str(sorted(FM.MUTATES)))
    check("FD23b CONTROL: the read-only tools a flow folds into assertions are "
          "still observations",
          not any(FM.mutates(t, {}) for t in
                  ("get_url", "search_page", "query_elements", "read_page"))
          and not FM.mutates("computer", {"action": "screenshot"}))

    # ---- FW17: a recording that compiled down to nothing that ACTS --------
    # Measured live: a fixture whose Delete goes through a native confirm()
    # timed the click out behind the dialog, dropped it as an error, and saved
    # a flow that was one `navigate` with a path assertion. It replays green for
    # ever and tests nothing about deleting.
    _nb = FakeBridge([])
    _rn5 = Recorder("navonly", _nb.entries_fn)
    _rn5.after("navigate", {"url": "https://app.test/x", "tabId": 7}, "Navigated", {})
    _fn5, _rn6 = _rn5.compile()
    check("FW17 a flow whose surviving steps are ALL navigations says so — zero "
          "steps is refused outright, and this is the shape just above it",
          any("every step that survived is a NAVIGATION" in n for n in _rn6["notes"]),
          str(_rn6["notes"])[:120])
    _rn7 = Recorder("acts", FakeBridge([E(2, "button", name="Go")]).entries_fn)
    _rn7.after("navigate", {"url": "https://app.test/x", "tabId": 7}, "Navigated", {})
    _ai5 = {"action": "left_click", "ref": "ref_2", "tabId": 7}
    _rn7.after("computer", _ai5, "ok", await _rn7.before("computer", _ai5))
    _fn7, _rn8 = _rn7.compile()
    check("FW17b CONTROL: a flow that acts says nothing",
          not any("NAVIGATION" in n for n in _rn8["notes"]), str(_rn8["notes"])[:120])

    # ---- FW18: a warning about a check that is no longer on the step -----
    # The landing checks MOVE off the navigational step onto `require`, and the
    # three review lists are computed before that and WRITTEN after it. So a
    # check that moved left its review line behind, on a step whose expect is
    # now {}. Reproduced live by re-recording acme-invoices-drilldown through
    # the real MCP path: step 1 carried "unproven: location was first observed
    # AFTER this step" while the location check sat in `require`.
    # It is not merely misplaced: `unproven` means "nothing earlier observed
    # this with a different value", which is TRIVIALLY true of a precondition.
    _lnd = FakeBridge([E(2, "button", name="Sign in")])
    _rlnd = Recorder("lnd", _lnd.entries_fn)
    for _tool, _in, _res in [
            ("navigate", {"url": "https://app.test/login", "tabId": 7}, "Navigated"),
            ("read_page", {"tabId": 7}, "Current URL: /login\n...rows..."),
            ("computer", {"action": "left_click", "ref": "ref_2", "tabId": 7}, "ok"),
            ("query_elements", {"tabId": 7, "selector": ".ok"},
             "1 element(s) match '.ok'")]:
        _rlnd.after(_tool, _in, _res, await _rlnd.before(_tool, _in))
    _flnd, _ = _rlnd.compile()
    check("FW18 a check that MOVED to `require` leaves no review line behind on "
          "the navigational step it came from",
          _flnd.require.get("path") == "/login"
          and not _flnd.steps[0].expect and not _flnd.steps[0].review,
          f"require={_flnd.require} step0 expect={_flnd.steps[0].expect} "
          f"review={_flnd.steps[0].review}")
    check("FW18b CONTROL: a step that KEEPS its expect keeps its review lines — "
          "the filter is by step INDEX, not 'clear review everywhere'",
          bool(_flnd.steps[1].expect)
          and any(r.startswith("unproven:") for r in _flnd.steps[1].review),
          str(_flnd.steps[1].review)[:120])

    # ---- FW19: and `require` is reviewed by nothing at all ---------------
    # The three loops walk `kept`, so a precondition is subject to no analysis.
    # `hollow`/`unproven` are meaningless there (nothing precedes it). An
    # unwitnessed ABSENCE is not: #64's rule is that a search which found
    # nothing becomes a permanent "this must never appear", and in a
    # precondition NO absence can ever be witnessed — so it is NAMED rather
    # than dropped, because dropping them all would delete the only way to say
    # "the cart is empty when this flow starts", which one flow on disk uses.
    async def _req_flow(landing_result):
        _b = FakeBridge([E(2, "button", name="Add")])
        _r = Recorder("req", _b.entries_fn)
        for _tool, _in, _res in [
                ("navigate", {"url": "https://app.test/cart", "tabId": 7}, "Navigated"),
                ("query_elements", {"tabId": 7, "selector": "[data-remove]"},
                 landing_result),
                ("computer", {"action": "left_click", "ref": "ref_2", "tabId": 7}, "ok"),
                ("query_elements", {"tabId": 7, "selector": "[data-remove]"},
                 "1 element(s) match '[data-remove]'")]:
            _r.after(_tool, _in, _res, await _r.before(_tool, _in))
        return _r.compile()

    _fq, _ = await _req_flow("No element matches '[data-remove]'")
    check("FW19 an ABSENCE in a flow's precondition is named — nothing precedes "
          "a landing state, so a mistyped pattern is absent for ever and the "
          "check then passes for ever",
          any(r.startswith("require-absence:") for s in _fq.steps for r in s.review),
          str([s.review for s in _fq.steps])[:150])
    check("FW19b ...and it is NOT dropped: an absence is the only way to say "
          "'the cart is empty when this flow starts'",
          (_fq.require.get("query") or {}).get("count") == 0, str(_fq.require))
    _fq2, _ = await _req_flow("3 element(s) match '[data-remove]'")
    check("FW19c CONTROL: a precondition with no absence says nothing",
          not any(r.startswith("require-absence:") for s in _fq2.steps
                  for r in s.review), str([s.review for s in _fq2.steps])[:120])

    # ---- contracts -------------------------------------------------------
    check("FD16 REF_KEYS matches browser_batch's own _REF_KEYS — one concept, "
          "one spelling (#21), enforced rather than hoped for",
          _batch_ref_keys() == set(FM.REF_KEYS) | {"coordinate"},
          f"batch={_batch_ref_keys()} flows={FM.REF_KEYS}")
    check("FD17 the result-string parsers still match what mcp_server emits — "
          "#30 found `delta` dead for its whole life behind exactly this kind "
          "of contract",
          search_hits('3 match(es) for "x"') == 3
          and search_hits('No match for "x". 9 text block(s) were searched.') == 0
          and query_total("12 element(s) match 'tr'") == 12
          and _server_emits_these_shapes())
    _bad, _ok = _signatures_survive_wrapping()
    check("FD18 recording wrappers preserve every tool's SIGNATURE — browser_batch "
          "pre-flights against it, and a bare **kw wrapper refuses every batch "
          "with \"missing required argument(s) kw\"",
          not _bad and _ok, f"opaque={_bad} distinguishes_tools={_ok}")

    check("FD17c a query MISS reads as 0, not as an unreadable result — the "
          "zero case is prose, and conflating it with a parse failure makes the "
          "runner blame the contract for a page that simply lacks the element",
          query_total("No element matches 'tbody tr' in the rendered document.") == 0
          and query_total("some unrelated text") is None
          and "No element matches" in (ROOT / "mcp_server.py").read_text(encoding="utf-8"))

    check("FD17b ...and a readiness banner in front of them does not blind the "
          "parser, which is exactly when a flow is most likely to be running",
          search_hits("PAGE IS STILL SETTLING\n2 match(es) for \"x\"") == 2)

    # ---- FD25: WHAT THE COMPILE KEEPS, THE RUNNER MUST BE ABLE TO RUN -----
    # `MUTATES` decides what survives a recording and `mcp_server._BATCHABLE`
    # decides what `_flow_call` can dispatch. Nothing held the two together, so
    # a name in the first and not the second compiles into a saved file and then
    # raises "flow step names 'x', which is not a runnable tool" on its first
    # replay. Measured: TWO such names, and `call_page_tool` has been one since
    # WebMCP shipped -- a flow driving a page-declared tool records cleanly and
    # cannot be replayed.
    # A PERMITTED SET rather than an equality, the same shape as L10c: the list
    # shrinking means the gap closed and must not fail a build, while the list
    # GROWING is a new tool that records and cannot replay.
    # BOTH ARE NOW DISPATCHABLE, so the permitted set is EMPTY. It stays as a
    # set rather than becoming `not _und` so the next gap is reported with its
    # name, and so a future tool that genuinely cannot be dispatched can be
    # named here deliberately rather than by deleting the check.
    _KNOWN_UNDISPATCHABLE = set()
    _und = _undispatchable_mutators()
    check("FD25 no NEW mutating tool can be recorded that the runner cannot "
          "dispatch — the permitted set may only shrink",
          _und <= _KNOWN_UNDISPATCHABLE,
          f"undispatchable={sorted(_und)} known={sorted(_KNOWN_UNDISPATCHABLE)}")


def _record(calls, bridge):
    """Compile a list of (tool, input, result) into a Flow, the way an agent's
    run reaches the recorder. -> (flow, report)."""
    rec = Recorder("probe", bridge.entries_fn)
    for tool, inp, res in calls:
        rec.after(tool, inp, res, {})
    return rec.compile()


def _recorded_require(calls, bridge):
    return _record(calls, bridge)[0].require


def _signatures_survive_wrapping():
    """Wrapping a tool for recording must not hide its signature.

    browser_batch's pre-flight introspects the function to decide which
    arguments a tool takes and which are required. A bare `**kw` wrapper makes
    inspect.signature report one VAR_KEYWORD parameter, and EVERY batch is then
    refused with "missing required argument(s) kw". Found live on the first
    real call after the wrappers shipped; functools.wraps sets __wrapped__,
    which inspect.signature follows.
    """
    import importlib.util
    import inspect
    spec = importlib.util.spec_from_file_location("ms_sig", ROOT / "mcp_server.py")
    ms = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ms)
    bad = []
    for name, fn in ms._BATCHABLE.items():
        ps = list(inspect.signature(fn).parameters.values())
        if len(ps) == 1 and ps[0].kind is inspect.Parameter.VAR_KEYWORD:
            bad.append(name)
    # and the two that must still differ, as a positive control
    ok = (not list(inspect.signature(ms._BATCHABLE["tabs_create_mcp"]).parameters)
          and "tabId" in inspect.signature(ms._BATCHABLE["read_page"]).parameters)
    return bad, ok


def _undispatchable_mutators():
    """Tools a recording may KEEP that `_flow_call` cannot then run.

    `MUTATES` decides what survives the compile and `mcp_server._BATCHABLE`
    decides what the runner can dispatch, and nothing held the two together.
    A name in the first and not the second compiles into a flow file and then
    raises `flow step names 'x', which is not a runnable tool` on its first
    replay -- loud, which is why this is a documented gap rather than a defect,
    but it is a gap a recording can walk into without warning.
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location("ms_disp", ROOT / "mcp_server.py")
    ms = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ms)
    return {n for n in FM.MUTATES if n not in ms._BATCHABLE}


def _batch_ref_keys():
    src = (ROOT / "mcp_server.py").read_text(encoding="utf-8")
    m = re.search(r"_REF_KEYS\s*=\s*\(([^)]*)\)", src)
    return set(re.findall(r'"([^"]+)"', m.group(1))) if m else set()


def _server_emits_these_shapes():
    src = (ROOT / "mcp_server.py").read_text(encoding="utf-8")
    return ('match(es) for "' in src and "element(s) match" in src
            and 'No match for "' in src)


def _raises(fn, needle, want_candidates=0):
    try:
        fn()
    except Unresolved as exc:
        if needle not in str(exc):
            print(f"        (reason did not mention {needle!r}: {exc})")
            return False
        if want_candidates and len(exc.candidates) != want_candidates:
            print(f"        (expected {want_candidates} candidates, "
                  f"got {len(exc.candidates)})")
            return False
        return True
    except Exception as exc:  # a different exception is not the contract
        print(f"        (raised {type(exc).__name__}: {exc})")
        return False
    return False


if __name__ == "__main__":
    sys.exit(main())
