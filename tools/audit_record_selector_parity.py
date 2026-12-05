"""ONE RECORD NOTION, SPELLED TWO WAYS — what closing the gap would buy and cost.

#121 widened `recordAtoms`' record selector to ARIA's half of the list and
recorded that `_obsSig` keeps the HTML-only spelling, needing its own
both-halves measurement before being touched:

    recordAtoms   tr,li,dl,article,figure,fieldset,
                  [role="row"],[role="listitem"],[role="article"]
    _obsSig x2    tr,li,dl,article,figure,fieldset

`_obsSig` is the observe-to-act signature: it hashes the nearest declared
RECORD's text so that acting on a ref can notice the element is not the one
that was read. On a `div[role=row]` grid the narrow spelling finds NO record,
so that component of the signature is simply absent — the same grid built from
`<tr>` gets it. #121's own rank-2 finding is this asymmetry one layer over.

PRINCIPLES 17 is why this is not a style question: #111 measured a published
43.9% that described nothing which ran, because a probe and the code spelled
"record" differently. And `_obsSig`'s own comment claims it is "the same record
notion `_climbTo` uses", which is now false.

TWO HALVES, because widening a signature makes it MORE sensitive and the
action path is where a false positive costs a refused click:

  gain  elements with NO record under the narrow spelling that HAVE one under
        the wide one — where the guard currently has no record component
  cost  elements whose WIDE record hash differs between two reads of a settled
        page while the NARROW one is stable — a false positive the current
        spelling does not have

Run:  python tools/audit_record_selector_parity.py --sites 30
      python tools/audit_record_selector_parity.py --selftest
"""
from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
FROZEN = ROOT / "temp" / "frozen"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _extract import extract  # noqa: E402

BG = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
COLLECT = extract("_collectInteractivePage", BG, verify=True)
TAG = str(ROOT / "extension" / "listener_tag.js")
VIEWPORT = {"width": 1280, "height": 1600}

NARROW = "tr,li,dl,article,figure,fieldset"
WIDE = NARROW + ',[role="row"],[role="listitem"],[role="article"]'

# Both spellings on the SAME element at the SAME instant, so nothing about the
# page can line up with the arm (#19).
PROBE = r"""
(a) => {
  const h = (x) => { let v = 5381; for (let i = 0; i < x.length; i++) v = ((v << 5) + v + x.charCodeAt(i)) | 0; return v; };
  const norm = (x) => (x || '').replace(/\s+/g, ' ').trim();
  const reg = window.__mmidReg;
  const out = [];
  for (const mm of a.mmids) {
    const el = reg && reg.get(mm);
    if (!el || !el.isConnected) continue;
    let rn = null, rw = null;
    try { rn = el.closest(a.narrow); } catch (e) {}
    try { rw = el.closest(a.wide); } catch (e) {}
    out.push({ mm,
      n: rn ? h(norm(rn.innerText)) : 0,
      w: rw ? h(norm(rw.innerText)) : 0,
      nTag: rn ? rn.tagName.toLowerCase() : '',
      wTag: rw ? (rw.tagName.toLowerCase() + (rw.getAttribute('role') ? '[' + rw.getAttribute('role') + ']' : '')) : '' });
  }
  return out;
}
"""

SELFTEST_HTML = """<!doctype html><meta charset=utf-8><body>
<div role="row"><span>INV-1001</span><button id=a>Delete</button></div>
<div role="row"><span>INV-1002</span><button id=b>Delete</button></div>
<table><tbody><tr><td>INV-2001</td><td><button id=c>Delete</button></td></tr></tbody></table>
</body>"""


def load_sites():
    src = (ROOT / "tools" / "capture_listings.py").read_text(encoding="utf-8")
    body = src[src.index("SITES = ["):src.index("\nOUT = ")]
    return re.findall(r'\(\s*"([a-z_0-9]+)"\s*,\s*"(https?://[^"]+)"', body)


async def sample(pg):
    rows = await pg.evaluate("(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
    ents = rows if isinstance(rows, list) else rows.get("entries", rows)
    mm = [str(e.get("mmid")) for e in ents if e.get("mmid") is not None]
    if not mm:
        return []
    return await pg.evaluate(PROBE, {"mmids": mm, "narrow": NARROW, "wide": WIDE})


async def selftest() -> int:
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport=VIEWPORT)
        await ctx.add_init_script(path=TAG)
        pg = await ctx.new_page()
        await pg.goto("about:blank")
        await pg.set_content(SELFTEST_HTML)
        await pg.wait_for_timeout(60)
        got = await sample(pg)
        await b.close()
    by = {}
    for r in got:
        by.setdefault(r["wTag"] or "(none)", []).append(r)
    gained = [r for r in got if r["n"] == 0 and r["w"] != 0]
    tr = [r for r in got if r["nTag"] == "tr"]
    bad = 0

    def say(label, ok, detail):
        nonlocal bad
        bad += 0 if ok else 1
        print("  %-52s %-5s %s" % (label, "OK" if ok else "WRONG", detail))

    # A detector nobody has seen fire asserts nothing (PRINCIPLES 5).
    say("an ARIA row GAINS a record under the wide spelling",
        len(gained) >= 2, "%d gained, tags=%s" % (len(gained), sorted({r['wTag'] for r in gained})))
    # CONTROL: the HTML half is unchanged, or this would be measuring a rewrite
    # rather than a widening.
    say("CONTROL a <tr> row is unaffected — same hash both ways",
        bool(tr) and all(r["n"] == r["w"] for r in tr),
        "%d tr-backed, identical=%s" % (len(tr), all(r["n"] == r["w"] for r in tr)))
    print("\nSELFTEST", "PASS" if not bad else "FAIL (%d)" % bad)
    return 0 if not bad else 1


async def run(n: int) -> int:
    sites = [(s, u) for s, u in load_sites() if (FROZEN / f"{s}.har").exists()][:n]
    tot = {"els": 0, "gain": 0, "cost": 0, "narrow_only": 0}
    hot = []
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for name, url in sites:
            ctx = await b.new_context(viewport=VIEWPORT)
            try:
                await ctx.add_init_script(path=TAG)
                await ctx.route_from_har(str(FROZEN / f"{name}.har"), not_found="abort")
                pg = await ctx.new_page()
                await pg.goto(url, wait_until="domcontentloaded", timeout=40000)
                await pg.wait_for_timeout(1200)
                s1 = {r["mm"]: r for r in await sample(pg)}
                await pg.wait_for_timeout(600)
                s2 = {r["mm"]: r for r in await sample(pg)}
                g = c = no = 0
                for mm, a in s1.items():
                    bb = s2.get(mm)
                    if not bb:
                        continue
                    tot["els"] += 1
                    if a["n"] == 0 and a["w"] != 0:
                        g += 1
                    if a["n"] != 0 and a["w"] == 0:
                        no += 1
                    # A FALSE POSITIVE the narrow spelling does not have: the
                    # wide hash moved between two reads of a settled page while
                    # the narrow one held.
                    if a["n"] == bb["n"] and a["w"] != bb["w"]:
                        c += 1
                tot["gain"] += g; tot["cost"] += c; tot["narrow_only"] += no
                if g or c:
                    hot.append((name, g, c, len(s1)))
            except Exception as e:
                print("  SKIP %-20s %s" % (name, str(e)[:45]))
            finally:
                await ctx.close()
        await b.close()
    els = max(1, tot["els"])
    print("\n%d sites, %d elements compared\n" % (len(sites), tot["els"]))
    print("  GAIN  no record narrow -> has one wide   %5d  (%.2f%%)" % (tot["gain"], 100.0 * tot["gain"] / els))
    print("  COST  wide hash unstable, narrow stable  %5d  (%.2f%%)" % (tot["cost"], 100.0 * tot["cost"] / els))
    print("  (control) record narrow but NOT wide     %5d  — must be 0; the wide set is a superset"
          % tot["narrow_only"])
    print("\n  sites where either fires:")
    for nm, g, c, n_ in sorted(hot, key=lambda x: -x[1])[:14]:
        print("    %-22s gain=%-5d cost=%-4d of %d" % (nm, g, c, n_))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", type=int, default=30)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return asyncio.run(selftest() if a.selftest else run(a.sites))


if __name__ == "__main__":
    sys.exit(main())
