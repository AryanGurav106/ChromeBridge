"""A CONTROL CLIPPED TO NOTHING IS LISTED, CALLED VISIBLE, AND CLICKED ELSEWHERE.

`docs/OPEN.md` item 23 records a residue as "a control that only exists while
hovered has a zero-width box, so act on that ref cannot reach it". Running the
four real hover-hiding patterns refutes that sentence -- `display:none`,
`visibility:hidden` and a zero-size control are all correctly NOT COLLECTED (no
ref exists to act on), and `opacity:0` is collected AND clicks fine. What the
reproduction found instead is the opposite shape, and it is worse:

    .rail { width:0; height:0; overflow:hidden }   <- the row-hover rail idiom

The BUTTON inside keeps its own 72x21 box, so `checkVisibility()` says visible,
the collector lists it, `_rectForPage` reports `visible:true blockedBy:''` --
and `elementsFromPoint` at the coordinate we are about to dispatch at returns
`[td, table, body, html]`. The button is not painted there. The trusted click
lands on the clipping ancestor AND THE TOOL REPORTS SUCCESS, which is the
#10/#11/#12 family with a new cause.

The occlusion pre-flight cannot catch it by construction: its loop breaks
"clear" on the first stack entry that is an ancestor of the target, which is
right for the ordinary case (you are painted over your own ancestor) and wrong
here (that ancestor is what clipped you out).

WHAT THIS MEASURES, and why it is the half that decides anything. The candidate
refusal is "after scrollIntoView, the target is absent from its own hit stack at
its own centre". Its danger is firing on innocent controls -- #30 priced the
strict-occlusion rule at 98% of one real page and rejected it on exactly that.
So the number that matters is not how many clipped controls exist, it is how
many ordinary ones would be refused.

Arms, both from ONE page load so run-order drift cannot align with the arm (#19):
  no-scroll   hit-test at the element's own centre as it sits
  scrolled    scrollIntoView({block:'center'}) first, which is what the real
              action path does (fix #11) and which should rescue every control
              that is merely scrolled out of an inner panel

Run:  python tools/audit_clipped_click.py --sites 40
      python tools/audit_clipped_click.py --selftest     # proves it can fire
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
FROZEN = ROOT / "temp" / "frozen"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _extract import extract  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BG = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
COLLECT = extract("_collectInteractivePage", BG, verify=True)
TAG_JS = str(ROOT / "extension" / "listener_tag.js")
VIEWPORT = {"width": 1280, "height": 1600}

# The classifier, in the page. It reproduces the pre-flight's own walk (same
# ancestor/descendant test, same pointer-events and opacity skips) and then asks
# the one extra question the pre-flight never asks: is the target anywhere in
# the stack at all?
PROBE = r"""
(opts) => {
  const q = (s) => { try { const m = /mmid=['"]?([^'"\]]+)/.exec(s || ''); const r = window.__mmidReg;
      if (m && r) { const n = r.get(m[1]); if (n && n.isConnected) return n; } } catch (e) {}
    return document.querySelector(s); };
  const up = (n) => n.parentElement || (n.getRootNode && n.getRootNode().host) || null;
  const rel = (a, b) => { let n = b; while (n) { if (n === a) return true; n = up(n); } return false; };
  const out = [];
  for (const mm of opts.mmids) {
    const el = q("[mmid='" + mm + "']");
    if (!el) { out.push({ mm, cls: 'gone' }); continue; }
    if (opts.scroll) {
      try { el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' }); } catch (e) {}
    }
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (!(r.width > 0 && r.height > 0)) { out.push({ mm, cls: 'zero' }); continue; }
    if (cx < 0 || cy < 0 || cx > innerWidth || cy > innerHeight) { out.push({ mm, cls: 'offscreen' }); continue; }
    const od = el.ownerDocument || document;
    const stack = od.elementsFromPoint(cx, cy) || [];
    if (!stack.length) { out.push({ mm, cls: 'empty' }); continue; }
    // Is the target anywhere in the stack (itself or via a descendant)?
    let present = false;
    for (const t of stack) { if (t === el || rel(el, t)) { present = true; break; } }
    // ...and what the SHIPPED pre-flight concludes, verbatim in shape.
    let blockedBy = '', verdict = 'reached';
    for (const t of stack) {
      if (t === el || rel(el, t) || rel(t, el)) break;
      let cs2; try { cs2 = getComputedStyle(t); } catch (e2) { break; }
      if (cs2.pointerEvents === 'none') continue;
      if (parseFloat(cs2.opacity || '1') === 0) continue;
      if (t.tagName === 'LABEL' && (t.control === el || (el.id && t.getAttribute('for') === el.id))) break;
      blockedBy = t.tagName.toLowerCase();
      break;
    }
    // "absent from the stack" is FAR too broad and the corpus said so: 8.31%
    // of all controls, 55.6% on one site, and nearly every example was an
    // <svg> inside its own <button> -- where the ancestor being hit-tested is
    // the NORMAL case the shipped `rel(t, el)` break already calls clear.
    // The defect is geometric and is checkable exactly: an ancestor with
    // overflow != visible whose box does not INTERSECT the target's.
    let clipper = null;
    if (!present) {
      let n = up(el);
      // NOT <body>/<html>: the document scroller's box is the VIEWPORT, so any
      // element below the fold fails to intersect it. That is being off-screen,
      // which scrollIntoView answers, not being clipped out. All 6 hits of the
      // first run were this, on one site.
      while (n && n !== document.documentElement && n !== document.body) {
        let cs3; try { cs3 = getComputedStyle(n); } catch (e) { break; }
        if (cs3.overflow !== 'visible' && cs3.overflow !== '') {
          const nr = n.getBoundingClientRect();
          const ix = Math.min(r.right, nr.right) - Math.max(r.left, nr.left);
          const iy = Math.min(r.bottom, nr.bottom) - Math.max(r.top, nr.top);
          if (!(ix > 0 && iy > 0)) {
            clipper = { tag: n.tagName.toLowerCase(), ov: cs3.overflow,
                        w: Math.round(nr.width), h: Math.round(nr.height) };
            break;
          }
        }
        n = up(n);
      }
    }
    if (blockedBy) verdict = 'blocked';
    else if (clipper) verdict = 'clipped';
    else if (!present) verdict = 'ancestor-hit';
    const rec = { mm, cls: verdict };
    if (verdict === 'clipped') {
      // Enough to inspect it by hand: a count with no examples is not a finding.
      const ov = clipper;
      rec.tag = el.tagName.toLowerCase();
      rec.name = ((el.getAttribute('aria-label') || el.innerText || el.value || el.title || '') + '')
                   .replace(/\s+/g, ' ').trim().slice(0, 36);
      rec.box = Math.round(r.width) + 'x' + Math.round(r.height);
      rec.top = stack[0] ? stack[0].tagName.toLowerCase() : '';
      rec.clipper = ov;
    }
    out.push(rec);
  }
  return out;
}
"""

SELFTEST_HTML = """<!doctype html><meta charset=utf-8><style>
body{margin:0;font:14px sans-serif}
.rail{width:0;height:0;overflow:hidden;display:inline-block}
tr:hover .rail{width:auto;height:auto}
.panel{height:40px;overflow:auto;border:1px solid #ccc;width:200px}
.spacer{height:300px}
</style>
<table><tbody><tr><td>INV-1001</td><td><span class=rail><button id=clipped>Delete</button></span></td></tr></tbody></table>
<button id=plain>Plain</button>
<div class=panel><div class=spacer></div><button id=scrolled>Deep in a scroller</button></div>
"""


def load_sites() -> list[tuple[str, str]]:
    src = (ROOT / "tools" / "capture_listings.py").read_text(encoding="utf-8")
    body = src[src.index("SITES = ["):src.index("\nOUT = ")]
    return re.findall(r'\(\s*"([a-z_0-9]+)"\s*,\s*"(https?://[^"]+)"', body)


async def classify(page, scroll: bool) -> list[dict]:
    rows = await page.evaluate("(function(){ " + COLLECT + "; return _collectInteractivePage(true); })()")
    ents = rows if isinstance(rows, list) else rows.get("entries", rows)
    mmids = [str(e.get("mmid")) for e in ents if e.get("mmid") is not None]
    if not mmids:
        return []
    return await page.evaluate(PROBE, {"mmids": mmids, "scroll": scroll})


async def selftest() -> int:
    """A detector nobody has seen fire is worth nothing (PRINCIPLES 5)."""
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport=VIEWPORT)
        await ctx.add_init_script(path=TAG_JS)
        page = await ctx.new_page()
        await page.goto("about:blank")
        await page.set_content(SELFTEST_HTML)
        await page.wait_for_timeout(60)
        bad = 0
        for scroll in (False, True):
            got = await classify(page, scroll)
            by = {}
            for r in got:
                nm = await page.evaluate(
                    "(mm)=>{const n=window.__mmidReg&&window.__mmidReg.get(mm);return n?(n.id||n.tagName):''}", r["mm"])
                by[nm] = r["cls"]
            arm = "scrolled" if scroll else "no-scroll"
            # The clipped control must be caught in BOTH arms: there is nowhere
            # to scroll it to, which is exactly what separates it from a control
            # inside a scroller.
            want = {"clipped": "clipped", "plain": "reached",
                    "scrolled": "clipped" if not scroll else "reached"}
            for k, w in want.items():
                g = by.get(k, "MISSING")
                ok = g == w
                bad += 0 if ok else 1
                print("  %-9s %-9s %-10s want=%-9s %s" % (arm, k, g, w, "OK" if ok else "<-- WRONG"))
        await b.close()
        print("\nSELFTEST", "PASS" if not bad else "FAIL (%d)" % bad)
        return 0 if not bad else 1


async def run(n: int) -> int:
    sites = [(nm, u) for nm, u in load_sites() if (FROZEN / f"{nm}.har").exists()][:n]
    if not sites:
        print("no frozen recordings — run tools/freeze_corpus.py first")
        return 1
    tot = {"no-scroll": {}, "scrolled": {}}
    examples, per_site = [], []
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for nm, url in sites:
            ctx = await b.new_context(viewport=VIEWPORT)
            try:
                await ctx.add_init_script(path=TAG_JS)
                await ctx.route_from_har(str(FROZEN / f"{nm}.har"), not_found="abort")
                page = await ctx.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=40000)
                await page.wait_for_timeout(900)
                site = {}
                for scroll in (False, True):
                    got = await classify(page, scroll)
                    arm = "scrolled" if scroll else "no-scroll"
                    for r in got:
                        tot[arm][r["cls"]] = tot[arm].get(r["cls"], 0) + 1
                    site[arm] = sum(1 for r in got if r["cls"] == "clipped")
                    site[arm + "_n"] = len(got)
                    if scroll:
                        for r in got:
                            if r["cls"] == "clipped" and len(examples) < 40:
                                examples.append((nm, r))
                per_site.append((nm, site.get("no-scroll", 0), site.get("scrolled", 0),
                                 site.get("scrolled_n", 0)))
            except Exception as e:
                per_site.append((nm, -1, -1, 0))
                print("  %-22s SKIP %s" % (nm, str(e)[:60]))
            finally:
                await ctx.close()
        await b.close()

    print("\n%d sites\n" % len([x for x in per_site if x[1] >= 0]))
    for arm in ("no-scroll", "scrolled"):
        d = tot[arm]
        n_all = sum(d.values()) or 1
        print("  %-10s %s" % (arm, "  ".join(
            "%s=%d (%.2f%%)" % (k, v, 100.0 * v / n_all) for k, v in sorted(d.items(), key=lambda kv: -kv[1]))))
    print("\n  sites where the candidate refusal would fire (scrolled arm):")
    hot = [(nm, a, s, n) for nm, a, s, n in per_site if s > 0]
    for nm, a, s, n in sorted(hot, key=lambda x: -x[2])[:15]:
        print("    %-22s %4d of %4d entries (%.1f%%)   no-scroll %d" % (nm, s, n, 100.0 * s / (n or 1), a))
    print("    %d of %d sites fire at all" % (len(hot), len([x for x in per_site if x[1] >= 0])))
    print("\n  examples (inspect these; a count with no examples is not a finding):")
    for nm, r in examples[:20]:
        c = r.get("clipper")
        print("    %-18s <%s> %-28r box=%-9s top=%-8s clipper=%s" % (
            nm, r.get("tag"), r.get("name"), r.get("box"), r.get("top"),
            ("%s overflow:%s %sx%s" % (c["tag"], c["ov"], c["w"], c["h"])) if c else "none found"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", type=int, default=40)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return asyncio.run(selftest() if a.selftest else run(a.sites))


if __name__ == "__main__":
    sys.exit(main())
