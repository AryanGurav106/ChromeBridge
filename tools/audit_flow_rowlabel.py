"""IS `OPEN.md` ITEM 22 A BREAK PATH FOR RECORD AND REPLAY?

Item 22 is a LISTING defect: a `<tr>` whose row prints no identity because one
of its cells is interactive, while "the collector KNOWS the label -- the
structured entry carries `'Gamma Unassigned Pending'`". Its third sighting is
sharper and is the one that reaches this feature: an MUI invoices table whose
row-action buttons list as

    ref_24 | button (unlabeled-icon) near="$250.00"
    ref_30 | button (unlabeled-icon) near="$175.00"

-- so the task names a row by INVOICE NUMBER and the listing disambiguates by
AMOUNT.

A flow descriptor is NOT built from the printed row. `descriptor.fields()`
reads the STRUCTURED entry, and `_name_of` takes name / label / placeholder /
text in that order. So the question item 22 raises for a recorded flow is a
different one from the one it raises for an agent reading a listing, and it has
three parts, each of which this probe answers by running the real collector
over the markup item 22 names:

  Q1  Does the `<tr>`'s STRUCTURED entry carry a name the descriptor can use?
      If yes, the printing defect does not reach record/replay at all, and
      saying so is as useful as finding that it does.
  Q2  What does a row-action BUTTON's descriptor end up keyed on? An icon-only
      button has no name, so the ladder falls to `near` -- a field the legend
      explicitly disclaims as identity.
  Q3  Is that key STABLE and DISCRIMINATING? A descriptor keyed on an amount
      breaks when the amount changes, and ties when two rows share one. Both
      are measured here rather than argued: a refusal is a cost, a tie that
      falls through to an ordinal is the #83 silent-mis-bind population.

Usage:
    python tools/audit_flow_rowlabel.py
    python tools/audit_flow_rowlabel.py --self-test
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT))

from playwright.async_api import async_playwright          # noqa: E402

from _extract import extract                               # noqa: E402
from core.flows.descriptor import (                        # noqa: E402
    FULL, Unresolved, build, fields, resolve, unwitnessed_ordinal,
)

BG = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
COLLECT = extract("_collectInteractivePage", BG, verify=True)
TAG_JS = str(ROOT / "extension" / "listener_tag.js")

# ITEM 22's OWN MARKUP for the three-row case, plus the invoices table its
# third sighting describes. Both are written as the item records them rather
# than as something that would make a point.
THREE_ROWS = """<!doctype html><meta charset=utf-8><body style="margin:0">
<h1>Orders</h1>
<table><tbody>
<tr onclick="void 0"><td>Alpha</td><td>J. Smith</td><td>Shipped</td></tr>
<tr onclick="void 0"><td>Beta</td><td>K. Johnson</td><td>Processing</td></tr>
<tr onclick="void 0"><td>Gamma</td>
  <td><div onclick="void 0"><span>Unassigned</span><span role="img"
      aria-label="edit" onclick="void 0">&#9998;</span></div></td>
  <td>Pending</td></tr>
</tbody></table></body>"""

INVOICES = """<!doctype html><meta charset=utf-8><body style="margin:0">
<h1>Invoices</h1>
<table><tbody>
%s
</tbody></table></body>"""
ROW = ('<tr><td>Invoice #%(no)s</td><td>%(who)s</td><td>$%(amt)s</td>'
       '<td><button onclick="void 0"><svg width="16" height="16">'
       '<rect width="16" height="16"/></svg></button></td></tr>')
# THE SAME TABLE BUILT FROM DIVS, which is what MUI's DataGrid, AG Grid and
# every virtualised grid emit. `recordAtoms` comes from
# `el.closest('tr,li,dl,article,figure,fieldset')` (background.js), so the
# content witness #83 ships is available on the <tr> shape and absent on this
# one -- #111 measured that tag list reaching 18.6% of ordinal-bearing
# descriptors against 41.0% for a structural record rule.
DIVROW = ('<div role="row"><div role="cell">Invoice #%(no)s</div>'
          '<div role="cell">%(who)s</div><div role="cell">$%(amt)s</div>'
          '<div role="cell"><button onclick="void 0">'
          '<svg width="16" height="16"><rect width="16" height="16"/></svg>'
          '</button></div></div>')
DIVTABLE = """<!doctype html><meta charset=utf-8><body style="margin:0">
<h1>Invoices</h1>
<div role="table">
%s
</div></body>"""


def invoices(rows, div=False) -> str:
    if div:
        return DIVTABLE % "\n".join(DIVROW % r for r in rows)
    return INVOICES % "\n".join(ROW % r for r in rows)


ROWS_A = [{"no": "1042", "who": "Acme Ltd", "amt": "250.00"},
          {"no": "1043", "who": "Globex", "amt": "175.00"},
          {"no": "1044", "who": "Initech", "amt": "900.00"}]
# THE SAME TABLE WITH TWO ROWS AT ONE AMOUNT. Not a contrivance: a price list,
# a subscription tier or a flat fee puts several rows on one figure, and the
# invoice NUMBER is what a human means.
ROWS_TIE = [{"no": "1042", "who": "Acme Ltd", "amt": "250.00"},
            {"no": "1043", "who": "Globex", "amt": "250.00"},
            {"no": "1044", "who": "Initech", "amt": "900.00"}]
# ...and the same table after one amount is corrected, which is an edit a
# finance app makes without anybody touching the UI.
ROWS_EDIT = [{"no": "1042", "who": "Acme Ltd", "amt": "255.00"},
             {"no": "1043", "who": "Globex", "amt": "175.00"},
             {"no": "1044", "who": "Initech", "amt": "900.00"}]


async def collect(ctx, html: str) -> list:
    page = await ctx.new_page()
    # add_init_script only affects documents created AFTER it, and set_content
    # reuses the existing about:blank -- so a fixture written the obvious way
    # runs the tagger on nothing (C14). goto first.
    await page.goto("about:blank")
    await page.set_content(html)
    await page.wait_for_timeout(120)
    out = await page.evaluate(
        "(function(){ " + COLLECT
        + "; return _collectInteractivePage(true, null, 'brief'); })()") or []
    await page.close()
    return out


def row_of(entries, tag="tr"):
    return [e for e in entries if (e.get("tag") or "").lower() == tag]


def btns(entries):
    return [e for e in entries if (e.get("tag") or "").lower() == "button"]


async def run(strict: bool) -> int:
    bad = 0

    def say(label, got, want=None):
        nonlocal bad
        if want is None:
            print("    %-52s %s" % (label, got))
            return
        ok = got == want
        bad += 0 if ok else 1
        print("    %-52s %-22s want=%-22s %s"
              % (label, got, want, "OK" if ok else "<-- WRONG"))

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 1280, "height": 1600})
        await ctx.add_init_script(path=TAG_JS)
        try:
            print("\nQ1  item 22's three-row table: does the <tr> entry carry a NAME?")
            ents = await collect(ctx, THREE_ROWS)
            trs = row_of(ents)
            for e in trs:
                f = fields(e)
                print("      mmid=%-4s printed-name=%-34r descriptor-name=%r"
                      % (e.get("mmid"), (e.get("name") or ""), f["name"]))
            gamma = [e for e in trs if "Gamma" in json.dumps(e, ensure_ascii=False)]
            say("the editable row is collected as a <tr>", bool(gamma), True)
            if gamma:
                g = gamma[0]
                say("...and its descriptor has a non-empty name",
                    bool(fields(g)["name"]), True)
                t = build(g, ents)
                say("...which resolves back to it",
                    (resolve(t, ents) == str(g.get("mmid"))), True)
                say("...at level", t.get("level"), 1)

            print("\nQ2  the invoices table: what is a row-action button keyed on?")
            ea = await collect(ctx, invoices(ROWS_A))
            ba = btns(ea)
            say("buttons collected", len(ba), 3)
            keyed = []
            for e in ba:
                t = build(e, ea)
                f = fields(e)
                keyed.append((e, t))
                print("      mmid=%-4s name=%-8r near=%-34r level=%s nth/of=%s/%s"
                      % (e.get("mmid"), f["name"], f["near"], t.get("level"),
                         t.get("nth"), t.get("of")))
            uses_near = [t for _, t in keyed
                         if t.get("level") == FULL and (t.get("desc") or {}).get("near")]
            say("descriptors whose KEY includes near=", len(uses_near), 3)
            say("...and none fell to an unwitnessed ordinal",
                sum(1 for _, t in keyed if unwitnessed_ordinal(t)), 0)
            print("      near= names the %s cell"
                  % ("AMOUNT" if "$" in (fields(ba[0])["near"] or "")
                     else "INVOICE NUMBER / something else"))

            print("\nQ3a is that key STABLE? one amount is corrected")
            ee = await collect(ctx, invoices(ROWS_EDIT))
            outcome = []
            for e, t in keyed:
                try:
                    r = resolve(t, ee)
                    hit = next((x for x in ee if str(x.get("mmid")) == r), None)
                    outcome.append("CORRECT" if hit is not None else "WRONG")
                except Unresolved:
                    outcome.append("REFUSED")
            say("row 1042 (the edited one)", outcome[0], "REFUSED")
            say("CONTROL rows 1043/1044 (untouched)",
                outcome[1:], ["CORRECT", "CORRECT"])

            print("\nQ3b does it DISCRIMINATE? two rows at the same amount")
            et = await collect(ctx, invoices(ROWS_TIE))
            bt = btns(et)
            tied = [build(e, et) for e in bt]
            for e, t in zip(bt, tied):
                print("      mmid=%-4s near=%-30r level=%s nth/of=%s/%s atoms=%s"
                      % (e.get("mmid"), fields(e)["near"], t.get("level"),
                         t.get("nth"), t.get("of"), bool(t.get("atoms"))))
            say("descriptors that fell to an ORDINAL",
                sum(1 for t in tied if t.get("of") is not None), 2)
            say("...of those, UNWITNESSED (nothing confirms the position)",
                sum(1 for t in tied if unwitnessed_ordinal(t)), 0)

            print("\nQ3c THE SAME TABLE BUILT FROM DIVS (MUI DataGrid, AG Grid)")
            ed = await collect(ctx, invoices(ROWS_TIE, div=True))
            bd = btns(ed)
            td = [build(e, ed) for e in bd]
            for e, t in zip(bd, td):
                print("      mmid=%-4s near=%-30r level=%s nth/of=%s/%s "
                      "recordAtoms=%s"
                      % (e.get("mmid"), fields(e)["near"], t.get("level"),
                         t.get("nth"), t.get("of"),
                         (e.get("recordAtoms") or [])[:3]))
            say("buttons collected", len(bd), 3)
            say("descriptors that fell to an ORDINAL",
                sum(1 for t in td if t.get("of") is not None), 2)
            say("...of those, UNWITNESSED  <-- the #83 silent population",
                sum(1 for t in td if unwitnessed_ordinal(t)), 2)
        finally:
            await ctx.close()
            await browser.close()
    print()
    if strict:
        print("SELF-TEST", "PASS" if not bad else "FAIL (%d)" % bad)
    return 0 if (not strict or not bad) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    return asyncio.run(run(a.self_test))


if __name__ == "__main__":
    sys.exit(main())
