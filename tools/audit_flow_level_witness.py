"""THE CHEAP DESCRIPTOR GOES AMBIGUOUS AND `full` PICKS A TWIN. Measured.

`build()` stores the CHEAPEST descriptor that resolves, plus the FULL one as a
tie-break. That choice is measured: `audit_flow_resolve`'s `twin-elsewhere`
arm put 54% of cheap descriptors into ambiguity, they all REFUSED rather than
mis-binding, and the full descriptor buys those refusals back for nothing.

THE ARM THAT MUTATION DOES NOT MODEL is the target MOVING while a same-named
control takes the place it left. Reproduced in pure Python before this probe
was written, so the probe measures PREVALENCE rather than existence:

    recorded   <button "Save">  section=dialog  under="Edit profile"   level 1
    replay     the app stopped using a modal, so the real Save is now in
               `main`, and the dialog grew a Save of its own
    resolve()  -> the TWIN, silently

The cheap key matches both; the full key matches only the twin, because the
twin inherited the coordinates the recording wrote down. Nothing the resolver
reads can separate them -- which is the point: this is NOT a bug in the narrow
rule, it is the narrow rule having nothing to work with.

AND THE RECORDING HELD SOMETHING IT CHOSE NOT TO STORE. `build()` attaches
`atoms` (the record-text witness, #83) ONLY on the ordinal path. A descriptor
that resolved at level 1 -- ~59.5% of them per `audit_descriptors` -- carries no
content witness at all, even when the element has `recordAtoms` sitting on it.
So the tie-break is decided by declarations while the file could have carried
the one fact that distinguishes a control from its namesake.

THE VARIANT IS DELIBERATELY THE CONSERVATIVE ONE. Atoms BREAK A TIE and never
override a unique match:

    cheap descriptor matches >1, and the recorded atoms name exactly one of
    them  ->  take it.   Otherwise behave exactly as today.

The aggressive variant (atoms as a primary key at every level, as they already
are on the ordinal path) would also cover the case where the cheap key names
exactly one element and that element is the wrong one -- and it has no `of` to
gate it, so #99's stranger-bind hazard would come back with no composition
signal to catch it. Not measured here, and not recommended without one.

ARMS, all scored on the SAME entries in the SAME pass so run-order drift cannot
align with the arm (#19):

  base              nothing changes.  CONTROL: both resolvers must be CORRECT.
  move-and-twin     the target's landmark changes and a twin appears in the
                    one it left.
  twin-elsewhere    re-run from the shipped probe, as the CONTROL that the
                    variant does not make the narrow worse.
  rename-neighbour  CONTROL: something unrelated changes.

Usage:
    python tools/audit_flow_level_witness.py --sites 40
    python tools/audit_flow_level_witness.py --self-test
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT))

from playwright.async_api import async_playwright          # noqa: E402

import audit_flow_resolve as AFR                           # noqa: E402
from capture_listings import SITES                         # noqa: E402
from core.flows.descriptor import (                        # noqa: E402
    FULL, Unresolved, build, matches, resolve, _targetable,
)

gt = AFR.gt


# --------------------------------------------------------------------------
def atoms_page_unique(entry: dict, pool: list) -> list:
    """The element's record text, when NO OTHER targetable control shares it.

    UNIQUE PAGE-WIDE, not within a crowd, and the difference is the whole
    reason this is well defined. On the ordinal path the crowd exists at record
    time and `atoms_map` tests uniqueness inside it. Here the descriptor was
    UNIQUE at record time, so its crowd has one member and "unique within the
    crowd" is vacuously true of every token. The tie this witness has to break
    does not exist yet, so the only honest test is against everything it could
    ever be confused with.
    """
    mine = set(entry.get("recordAtoms") or [])
    if not mine:
        return []
    others: set = set()
    for e in pool:
        if str(e.get("mmid")) != str(entry.get("mmid")):
            others |= set(e.get("recordAtoms") or [])
    uniq = mine - others
    return sorted(uniq)


def build_v(entry: dict, entries: list) -> dict:
    """`build`, plus a content witness on a NON-ordinal descriptor."""
    t = build(entry, entries)
    if t.get("of") is None and "atoms" not in t:
        a = atoms_page_unique(entry, [e for e in entries if _targetable(e)])
        if a:
            t = dict(t, atoms=a)
    return t


def resolve_v(target: dict, entries: list) -> str:
    """The variant. Identical to `resolve` except on a non-ordinal TIE.

    THE ATOMS ARE STRIPPED ON FALLTHROUGH, and the first version did not do
    that. `_resolve_recorded` takes its ATOMS BRANCH whenever the field is
    present -- it was written for the ordinal path, where it refuses on zero
    or several carriers -- so simply attaching atoms to a non-ordinal target
    made every such step REFUSE the moment its record text changed. Measured
    before this line existed: `twin-elsewhere` went from 100.0% CORRECT to
    88.9% CORRECT / 11.1% REFUSED, a pure cost caused by the harness rather
    than by the idea. A tie-break that changes behaviour when there is no tie
    is not a tie-break.
    """
    if target.get("of") is None and target.get("atoms"):
        pool = [e for e in entries if _targetable(e)]
        desc = target.get("desc") or {}
        hits = [e for e in pool if matches(desc, e)]
        if len(hits) > 1:
            want = set(target["atoms"])
            cand = [e for e in hits if want & set(e.get("recordAtoms") or [])]
            if len(cand) == 1:
                return str(cand[0].get("mmid"))
        return resolve({k: v for k, v in target.items() if k != "atoms"}, entries)
    return resolve(target, entries)


def resolve_v2(target: dict, entries: list) -> str:
    """THE AGGRESSIVE VARIANT: the content witness as a PRIMARY key.

    Where the conservative one only breaks a tie among the cheap descriptor's
    hits, this asks the whole pool -- which is the only thing that reaches the
    half of `move-and-twin` where the recorded key already carries `section`,
    so the twin is the ONLY match and there is no tie to break.

    FULL CONTAINMENT, not intersection. #99 measured the intersection rule
    binding to a STRANGER that shared one token once the target's own record
    was gone, and gated it on the crowd's composition having changed. There is
    no crowd here and therefore no composition signal, so the strict form is
    the only defensible default: a record that carries only PART of the
    recorded text is as consistent with a different record sharing a word as
    it is with this one having changed a cell.

    `drop-target` is the arm that prices what that costs.
    """
    if target.get("of") is None and target.get("atoms"):
        pool = [e for e in entries if _targetable(e)]
        want = set(target["atoms"])
        carriers = [e for e in pool if want <= set(e.get("recordAtoms") or [])]
        if len(carriers) == 1:
            return str(carriers[0].get("mmid"))
        # STRIPPED ONLY ON THE PATH THIS ARM ADDED. The first version stripped
        # unconditionally, so an ORDINAL target lost the witness #83 ships --
        # which read as this arm IMPROVING `edit-cell` from 92.2% to 100%,
        # when what it had done was turn off a safeguard. A probe bug in the
        # flattering direction for the arm I was most inclined to recommend
        # (#16), and the third of mine this session.
        return resolve({k: v for k, v in target.items() if k != "atoms"},
                       entries)
    return resolve(target, entries)


def verdict(target, want, entries, fn=resolve) -> str:
    try:
        ref = fn(target, entries)
    except Unresolved:
        return "REFUSED"
    hit = next((e for e in entries if str(e.get("mmid")) == ref), None)
    if hit is None:
        return "WRONG"
    if want is None:                 # the target was removed: any bind is wrong
        return "WRONG"
    return "CORRECT" if gt(hit) == gt(want) else "WRONG"


# --------------------------------------------------------------------------
def mut_move_and_twin(entries, tgt):
    """The target changes landmark; a twin appears in the one it left.

    Both halves are needed and neither alone reproduces it: a move alone makes
    the full key miss and the cheap key still resolve, and a twin alone is
    `twin-elsewhere`, which refuses. A target already at the FULL level is
    skipped -- its descriptor carries the section, so this is a different
    failure (the recorded key simply stops matching) and pooling the two would
    make the number unreadable.
    """
    if not (tgt.get("section") or tgt.get("underHeading")):
        return None, tgt
    out = []
    for e in entries:
        if str(e.get("mmid")) == str(tgt.get("mmid")):
            e = dict(e, section="main", underHeading="Moved here")
        out.append(e)
    # THE TWIN IS A DIFFERENT CONTROL, so it renders its own record text. The
    # first version copied the target's entry wholesale, `recordAtoms` and
    # all -- which made the content witness unusable BY CONSTRUCTION and sent
    # the variant's gain to zero on the corpus while the pure-Python firing
    # proof passed. #72's lesson arriving on this harness: when an arm reports
    # no effect, the next question is what the mutation models.
    twin = dict(tgt, mmid=f"twin-{tgt.get('mmid')}",
                _logical=f"twin-{tgt.get('mmid')}",
                recordAtoms=[f"twin-row-{tgt.get('mmid')}"])
    moved = next(e for e in out if str(e.get("mmid")) == str(tgt.get("mmid")))
    return out + [twin], moved


def mut_base(entries, tgt):
    return list(entries), tgt


def mut_drop_target(entries, tgt):
    """The target is GONE. The only correct outcome is a refusal."""
    return ([e for e in entries
             if str(e.get("mmid")) != str(tgt.get("mmid"))], None)


def mut_edit_cell(entries, tgt):
    """The target's own record TEXT changes; the control does not.

    THE CONTROL FOR THE COST OF THE PROPOSAL. A content witness is a second
    thing that can go stale, so a variant that resolves more under
    `move-and-twin` and less here has bought nothing.
    """
    if not (tgt.get("recordAtoms") or []):
        return None, tgt
    out = []
    for e in entries:
        if str(e.get("mmid")) == str(tgt.get("mmid")):
            e = dict(e, recordAtoms=["zzz-cell-changed"])
        out.append(e)
    return out, next(e for e in out
                     if str(e.get("mmid")) == str(tgt.get("mmid")))


MUTS = [("base", mut_base), ("move-and-twin", mut_move_and_twin),
        ("edit-cell", mut_edit_cell), ("drop-target", mut_drop_target),
        ("twin-elsewhere", AFR.mut_twin_elsewhere),
        ("rename-neighbour", AFR.mut_rename_neighbour)]
ARMS_FN = {"shipped": resolve, "tiebreak": resolve_v, "primary": resolve_v2}


async def run_site(browser, name, url, rng):
    got = await AFR.two_passes(browser, name, url)
    if not got:
        return None
    a, b = got
    if len(a) < 5 or len(b) < 5:
        return None
    ma = {str(e.get("mmid")) for e in a if _targetable(e)}
    mb = {str(e.get("mmid")) for e in b if _targetable(e)}
    if ma != mb:
        return {"name": name, "ruler_valid": False}
    targets = [e for e in a if _targetable(e)]
    if len(targets) > AFR.PER_SITE:
        targets = rng.sample(targets, AFR.PER_SITE)

    row = {"name": name, "ruler_valid": True, "sampled": len(targets),
           "cheap": 0, "cheap_with_atoms": 0, "any_atoms": 0,
           "tie_eligible": 0, "tie_eligible_with_atoms": 0}
    cnt = {m: {a: Counter() for a in ARMS_FN} for m, _ in MUTS}
    # SPLIT BY WHETHER THE TIE-BREAK CAN FIRE AT ALL. A descriptor whose
    # recorded key already carries `section` does not go AMBIGUOUS when a twin
    # appears in the landmark it left -- the twin becomes the only match, so
    # there is no tie and no witness can break one. Pooling the two halves
    # would hide that the proposal is about one of them.
    split = {m: {True: {a: Counter() for a in ARMS_FN},
                 False: {a: Counter() for a in ARMS_FN}}
             for m, _ in MUTS}
    for e in targets:
        t = build(e, a)
        tv = build_v(e, a)
        if e.get("recordAtoms"):
            row["any_atoms"] += 1
        if t.get("of") is None and t.get("level", FULL) < FULL:
            row["cheap"] += 1
            if tv.get("atoms"):
                row["cheap_with_atoms"] += 1
        tie = (t.get("of") is None
               and not (t.get("desc") or {}).get("section")
               and not (t.get("desc") or {}).get("under"))
        if tie:
            row["tie_eligible"] += 1
            if tv.get("atoms"):
                row["tie_eligible_with_atoms"] += 1
        for mname, fn in MUTS:
            mb_, want = fn(b, e)
            if mb_ is None:
                continue
            for aname, fn2 in ARMS_FN.items():
                v = verdict(t if aname == "shipped" else tv, want, mb_, fn2)
                cnt[mname][aname][v] += 1
                split[mname][tie][aname][v] += 1
    row["muts"] = {m: {k: dict(v) for k, v in d.items()} for m, d in cnt.items()}
    row["split"] = {m: {str(k): {a: dict(c) for a, c in d.items()}
                        for k, d in dd.items()} for m, dd in split.items()}
    return row


def pct(c, k):
    tot = sum(c.values()) or 1
    return 100.0 * c.get(k, 0) / tot


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--json", default="")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()

    rng = random.Random(args.seed)
    rows = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            for name, *rest in list(SITES)[: args.sites]:
                url = rest[0]
                try:
                    r = await run_site(browser, name, url, rng)
                except Exception as exc:                   # noqa: BLE001
                    print("  !! %s: %s" % (name, exc))
                    continue
                if r:
                    rows.append(r)
                    print("  %-22s %s" % (name, "ok" if r["ruler_valid"] else
                                          "UNSCORED (non-deterministic replay)"))
        finally:
            await browser.close()

    good = [r for r in rows if r.get("ruler_valid")]
    tot = {m: {a: Counter() for a in ARMS_FN} for m, _ in MUTS}
    for r in good:
        for m, d in r["muts"].items():
            for arm in ARMS_FN:
                tot[m][arm].update(d[arm])
    tie = sum(r["tie_eligible"] for r in good)
    tie_at = sum(r["tie_eligible_with_atoms"] for r in good)
    cheap = sum(r["cheap"] for r in good)
    with_at = sum(r["cheap_with_atoms"] for r in good)
    anyat = sum(r["any_atoms"] for r in good)
    samp = sum(r["sampled"] for r in good)
    print("\nsites scored %d (of %d attempted) | targets %d"
          % (len(good), len(rows), samp))
    print("targets carrying recordAtoms at all      : %d (%.1f%%)"
          % (anyat, 100.0 * anyat / max(samp, 1)))
    print("CHEAP descriptors (level<FULL, no ordinal): %d (%.1f%% of targets)"
          % (cheap, 100.0 * cheap / max(samp, 1)))
    print("  ...of those, a page-unique content witness exists: %d (%.1f%%)"
          % (with_at, 100.0 * with_at / max(cheap, 1)))
    print("TIE-ELIGIBLE (no ordinal, no section in the key): %d (%.1f%%)"
          % (tie, 100.0 * tie / max(samp, 1)))
    print("  ...of those, a page-unique content witness exists: %d (%.1f%%)"
          % (tie_at, 100.0 * tie_at / max(tie, 1)))
    print("\n%-18s %-8s %8s %8s %8s" % ("mutation", "arm", "CORRECT", "REFUSED",
                                        "WRONG"))
    for m, _ in MUTS:
        for arm in ARMS_FN:
            c = tot[m][arm]
            n = sum(c.values())
            print("%-18s %-8s %7.1f%% %7.1f%% %7.1f%%   n=%d"
                  % (m if arm == "shipped" else "", arm, pct(c, "CORRECT"),
                     pct(c, "REFUSED"), pct(c, "WRONG"), n))
    print("\nSPLIT on whether the tie-break CAN fire (move-and-twin only)")
    for tie_k in ("True", "False"):
        for arm in ARMS_FN:
            c = Counter()
            for r in good:
                c.update(r["split"]["move-and-twin"][tie_k][arm])
            n = sum(c.values())
            print("  tie=%-5s %-8s %7.1f%% CORRECT %7.1f%% REFUSED %7.1f%% WRONG  n=%d"
                  % (tie_k, arm, pct(c, "CORRECT"), pct(c, "REFUSED"),
                     pct(c, "WRONG"), n))
    if args.json:
        Path(args.json).write_text(json.dumps(
            {"rows": rows,
             "totals": {m: {a: dict(c) for a, c in d.items()}
                        for m, d in tot.items()}}, indent=2), encoding="utf-8")
        print("\nwrote", args.json)
    return 0


# --------------------------------------------------------------------------
def self_test() -> int:
    """PLANT THE DEFECT AND WATCH BOTH ARMS.

    Needs no browser: the hazard is in the resolver, so it is reproducible in
    pure Python, and a firing proof that needs a 1GB corpus is a firing proof
    nobody runs.
    """
    def E(mmid, name, section="main", under="", atoms=None):
        return {"mmid": str(mmid), "clickable": True, "tag": "button", "role": "",
                "type": "", "name": name, "section": section,
                "underHeading": under, "near": "", "href": "",
                "recordAtoms": atoms or []}

    rec = [E(1, "Save", "dialog", "Edit profile", ["Jane Doe", "jane@x.io"]),
           E(2, "Cancel", "dialog", "Edit profile")]
    now = [E(9, "Save", "main", "Moved here", ["Jane Doe", "jane@x.io"]),
           E(8, "Save", "dialog", "Edit profile", ["Other Person"]),
           E(2, "Cancel", "dialog", "Edit profile")]
    t, tv = build(rec[0], rec), build_v(rec[0], rec)
    bad = 0

    def chk(label, got, want):
        nonlocal bad
        ok = got == want
        bad += 0 if ok else 1
        print("  %-34s %-8s want=%-8s %s" % (label, got, want,
                                             "OK" if ok else "<-- WRONG"))

    chk("shipped / move-and-twin",
        "CORRECT" if resolve(t, now) == "9" else "WRONG", "WRONG")
    chk("variant / move-and-twin",
        "CORRECT" if resolve_v(tv, now) == "9" else "WRONG", "CORRECT")
    # CONTROL 1: on an UNCHANGED page both arms are correct, or an improvement
    # elsewhere means nothing.
    chk("shipped / base",
        "CORRECT" if resolve(t, rec) == "1" else "WRONG", "CORRECT")
    chk("variant / base",
        "CORRECT" if resolve_v(tv, rec) == "1" else "WRONG", "CORRECT")
    # CONTROL 2: with NO atoms on the element the variant must be byte-for-byte
    # the shipped rule -- otherwise it is a different resolver, not a widening.
    rec2 = [E(1, "Save", "dialog", "Edit profile"), E(2, "Cancel")]
    now2 = [E(9, "Save", "main", "Moved here"), E(8, "Save", "dialog",
                                                  "Edit profile")]
    t2, tv2 = build(rec2[0], rec2), build_v(rec2[0], rec2)
    chk("no-atoms: variant == shipped",
        "SAME" if resolve_v(tv2, now2) == resolve(t2, now2) else "DIFFERENT",
        "SAME")
    # CONTROL 3: atoms that are NOT page-unique are not recorded, so they
    # cannot offer false comfort.
    rec3 = [E(1, "Save", "dialog", "x", ["Shared"]), E(2, "Other", "main", "",
                                                      ["Shared"])]
    chk("shared atoms are not recorded",
        "none" if not build_v(rec3[0], rec3).get("atoms") else "stored", "none")
    print("SELF-TEST", "PASS" if not bad else "FAIL (%d)" % bad)
    return 0 if not bad else 1


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    sys.exit(asyncio.run(main()))
