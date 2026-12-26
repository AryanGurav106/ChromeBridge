"""What a "these options are not clickable" notation on a native <select> costs.

THE QUESTION. A native `<select>`'s option list is drawn by the OPERATING
SYSTEM, not the page: the `<option>` elements have no box and no pixels, so
there is nothing in the DOM to click and setting the value is the only
mechanism there is. The listing already tells an agent WHAT the options are
(`count=` / `options=`, CLAUDE.md #31) and does not tell it that they cannot be
clicked -- so an agent asked to "click things" reports the only correct action
as a workaround. Seen live in a panel chat, which scored its own correct step
as a workaround against the user's instruction.

Priced before it is built, both halves, because #41/#44 are explicit that a
cost measured without its benefit cannot tell a targeted rule from an
indiscriminate one.

WHAT IS MEASURED
  prevalence  rendered native <select> per site, and how many reach a PRINTED
              row -- a select swallowed by a fold could not carry a per-row
              notation at all, so it is counted separately rather than assumed.
  cost        notation chars as a share of listing chars, from the SAME
              population (#22: a ratio whose halves come from different
              populations once reported markers at 78.7% of a payload).

Run:  python tools/audit_native_select_cost.py [--n 40] [--note-len 51]
"""

import argparse
import asyncio
import re
import statistics
import sys
from pathlib import Path

from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _extract import extract as _extract_fn  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FROZEN = ROOT / "temp" / "frozen"
TAG_JS = ROOT / "extension" / "listener_tag.js"
BG = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
COLLECT = _extract_fn("_collectInteractivePage", BG)
VIEWPORT = {"width": 1280, "height": 900}
ROW_RE = re.compile(r"^\s*ref_(\S+) \|", re.M)


async def one(browser, name, url, note_len):
    ctx = await browser.new_context(viewport=VIEWPORT)
    try:
        await ctx.add_init_script(path=TAG_JS)
        har = FROZEN / f"{name}.har"
        if not har.exists():
            return None
        await ctx.route_from_har(str(har), not_found="abort")
        page = await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=40000)
        try:
            await page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass
        await page.wait_for_timeout(700)

        listing = await page.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(false); })()")
        entries = await page.evaluate(
            "(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
        if not isinstance(listing, str) or not listing.strip():
            return None

        # GROUND TRUTH, AND THE FIRST VERSION OF IT WAS WRONG IN THE DIRECTION
        # THAT DAMNS THE COLLECTOR -- it reported 43 rendered selects against
        # 11 the collector had, which reads as 32 dropped controls. Re-derived
        # (#16) and the probe was at fault twice over:
        #   * chakra's 23 are ALL 1x1 px -- the hidden native <select> a styled
        #     component library keeps behind a div-based listbox. checkVisibility
        #     says visible (it has layout and opacity 1) and nobody can see or
        #     click one. They are BACKING ELEMENTS, not controls.
        #   * react_aria's are real size AND carry mmids, so the walk stamped
        #     them -- they collapse with their visible wrapper (#28's same-box
        #     rule) and the surviving row is the wrapper. Not a loss.
        # So a bare querySelectorAll("select") counts neither population an
        # agent can act on. `actionable` is the number this probe is about.
        dom = await page.evaluate("""() => {
            const vis = (e) => { try { return e.checkVisibility({
                opacityProperty: true, visibilityProperty: true }); } catch (x) { return false; } };
            const all = Array.from(document.querySelectorAll("select"));
            const r = all.filter(vis);
            // 4px is the sr-only bound this codebase already uses elsewhere.
            const big = (e) => { const b = e.getBoundingClientRect();
                                 return b.width > 4 && b.height > 4; };
            return { total: all.length, rendered: r.length,
                     actionable: r.filter(big).length,
                     backing: r.filter(e => !big(e)).length,
                     multiple: r.filter(e => e.multiple).length };
        }""")

        printed = {m.group(1) for m in ROW_RE.finditer(listing)}
        sel_entries = [e for e in entries if str(e.get("tag") or "").lower() == "select"]
        sel_printed = [e for e in sel_entries if str(e.get("mmid")) in printed]
        return {
            "name": name,
            "chars": len(listing),
            "dom_rendered": dom["rendered"],
            "dom_actionable": dom["actionable"],
            "dom_backing": dom["backing"],
            "dom_multiple": dom["multiple"],
            "entries": len(sel_entries),
            "printed_rows": len(sel_printed),
            "folded": len(sel_entries) - len(sel_printed),
            "cost": note_len * len(sel_printed),
            "pct": 100.0 * note_len * len(sel_printed) / max(1, len(listing)),
        }
    except Exception:
        return None
    finally:
        await ctx.close()


def sites():
    src = (ROOT / "tools" / "capture_listings.py").read_text(encoding="utf-8")
    body = src[src.index("SITES = ["):src.index("\nOUT = ")]
    # Two capture groups only: SITES holds 2- AND 3-tuples, and indexing past
    # the second field is what broke four descriptor probes at site 60 (#111).
    return re.findall(r'\(\s*"([a-z_0-9]+)"\s*,\s*"(https?://[^"]+)"', body)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--note-len", type=int, default=51,
                    help="length of the notation, e.g. "
                         "'(native select — set it, options are not clickable)'")
    a = ap.parse_args()

    rows = []
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for name, url in sites()[:a.n]:
            r = await one(b, name, url, a.note_len)
            if r:
                rows.append(r)
                flag = " <-- has one" if r["dom_rendered"] else ""
                print(f"  {r['name']:22s} actionable={r['dom_actionable']:2d} "
                      f"backing(1x1)={r['dom_backing']:2d} "
                      f"rows={r['printed_rows']:2d} folded={r['folded']:2d} "
                      f"pct={r['pct']:.3f}%{flag}")
        await b.close()

    if not rows:
        print("no usable sites -- is temp/frozen/ populated?")
        return
    withsel = [r for r in rows if r["dom_rendered"]]
    pcts = [r["pct"] for r in rows]
    print(f"\nsites measured            {len(rows)}")
    print(f"sites with a rendered select  {len(withsel)}  "
          f"({100.0*len(withsel)/len(rows):.1f}%)")
    print(f"rendered selects, total   {sum(r['dom_rendered'] for r in rows)}"
          f"   (multiple= {sum(r['dom_multiple'] for r in rows)})")
    print(f"  ...of which ACTIONABLE   {sum(r['dom_actionable'] for r in rows)}")
    print(f"  ...1x1 BACKING elements  {sum(r['dom_backing'] for r in rows)}"
          "   (a styled widget's hidden native select -- NOT a control)")
    print(f"reaching a PRINTED row    {sum(r['printed_rows'] for r in rows)}")
    print(f"swallowed by a fold       {sum(r['folded'] for r in rows)}"
          "   (a fold member cannot carry a per-row notation)")
    print(f"cost  median {statistics.median(pcts):.3f}%  "
          f"mean {statistics.mean(pcts):.3f}%  max {max(pcts):.3f}%")
    print(f"sites paying 0            {sum(1 for r in rows if r['pct'] == 0)}")


if __name__ == "__main__":
    asyncio.run(main())
