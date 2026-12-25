"""What the on-page highlight costs the representation, and what the agent's tab can animate.

WHY THIS EXISTS
---------------
`_highlightPage` (background.js) WAS the only on-page feedback ChromeBridge
had; `_agentOverlayPage` replaced it on the strength of what is measured below.
This probe measures whichever of the two the tree carries, and names it.
It writes TWO attributes on the TARGET ELEMENT itself:

    el.style.setProperty('--ab-color', color);   // -> @style
    el.classList.add('__ab_highlight__');        // -> @class
    setTimeout(() => el.classList.remove(...), 1000);

Both are writes to a page element that the rest of this project treats as
read-only. Three claims follow and none of them had ever been measured:

  A. FOLD SHATTERING. `shapeOf` (background.js, the tree formatter) keys a fold
     group on tag + role + type + **the sorted class list**. #27 records the
     exact defect: "the chosen option's extra state class split three siblings
     into runs of 2 and 1". Adding a class to ONE member of a group of identical
     siblings should therefore split that group.

  B. READINESS POLLUTION. listener_tag.js's mutation ring excludes `mmid` by
     name and collapses net-zero attribute writes WITHIN ONE BATCH. The
     highlight's add and remove are 1000ms apart, i.e. two different batches, so
     the net-zero rule cannot reach them. #70 records this exact class of defect
     being fixed for `get_page_text`'s hide-read-restore ("24 `style` records
     whose net effect on the DOM is exactly nothing"), one attribute over.

  C. ANIMATION IN A HIDDEN TAB. CLAUDE.md #12 makes the agent's tab hidden BY
     DESIGN and #76/#84 record a `setInterval` ticker stopping dead in it. If
     `document.visibilityState` reports `hidden` there, every animation design
     is decided by that one fact, and a cursor that tweens between points is
     ruled out before it is written.

Arms are computed from ONE page load wherever both can be (MEASUREMENT.md R3),
and the fixture is served over HTTP rather than `page.set_content`, because
`add_init_script` only affects documents created AFTER it and `set_content`
reuses the existing about:blank (C14 / #31).

Run:  python tools/audit_highlight_cost.py
      python tools/audit_highlight_cost.py --selftest
"""

import asyncio
import json
import re
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _extract import extract as _shared_extract  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BG = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
TAGJS = (ROOT / "extension" / "listener_tag.js").read_text(encoding="utf-8")

COLLECT = _shared_extract("_collectInteractivePage", BG, verify=True)

# BOTH ANCHORS, because an A/B probe that patches or extracts ONE source anchor
# expires the moment that anchor ships (MEASUREMENT.md, "An A/B probe that
# patches a source anchor has a LIFETIME"). This one broke on its own fix within
# the hour. It now measures WHICHEVER on-page feedback the tree has and says
# which, so the numbers stay attributable in either direction.
for _fn in ("_agentOverlayPage", "_highlightPage"):
    try:
        HILITE = _shared_extract(_fn, BG, verify=True)
        HILNAME = _fn
        break
    except ValueError:
        continue
else:
    raise SystemExit("neither _agentOverlayPage nor _highlightPage is in background.js")

# Twelve identical sibling buttons: the shape #27 says a class write shatters.
# Plus an aria-hidden host holding an <svg>, because <svg> IS in the admitting
# set (PRINCIPLES 1) and `aria-hidden` IS a permitted delete reason — so whether
# an overlay built that way is invisible to the collector is a fact to measure,
# not to assume.
FIXTURE = """<!doctype html><html><head><meta charset="utf-8"><title>hl</title>
<style>body{font:14px system-ui;margin:0;padding:12px}
.row button{display:block;width:160px;height:28px;margin:2px 0}</style></head>
<body>
<div class="row">
  <button class="item">Alpha</button><button class="item">Bravo</button>
  <button class="item">Charlie</button><button class="item">Delta</button>
  <button class="item">Echo</button><button class="item">Foxtrot</button>
  <button class="item">Golf</button><button class="item">Hotel</button>
  <button class="item">India</button><button class="item">Juliett</button>
  <button class="item">Kilo</button><button class="item">Lima</button>
</div>
<div id="ovl" aria-hidden="true" style="position:fixed;inset:0;pointer-events:none">
  <svg width="24" height="24" viewBox="0 0 24 24"><path d="M4 2l14 8-6 2-2 6z"/></svg>
  <div>OVERLAYCANARY</div>
</div>
<p id="prose">ordinary page text</p>
</body></html>"""


def serve(directory):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(directory)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/f.html"


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def fold_groups(listing: str) -> int:
    """How many fold lines the tree printed. A fold line states its own size."""
    return len(re.findall(r"^\s*\d+\u00d7 ", listing, re.M))


def biggest_fold(listing: str) -> int:
    sizes = [int(m) for m in re.findall(r"^\s*(\d+)\u00d7 ", listing, re.M)]
    return max(sizes) if sizes else 0


async def measure(pw, selftest=False):
    out = {}
    with TemporaryDirectory() as td:
        (Path(td) / "f.html").write_text(FIXTURE, encoding="utf-8")
        srv, url = serve(td)
        browser = await pw.chromium.launch()
        ctx = await browser.new_context()
        await ctx.add_init_script(TAGJS)
        page = await ctx.new_page()
        await page.goto(url)
        await page.wait_for_timeout(250)

        # NOT %-formatted: the extracted source contains CSS percentages and
        # regex quantifiers, so `%` interpolation dies inside the payload.
        def collect(arg):
            return "(function(){ " + COLLECT + "; return _collectInteractivePage(" + arg + "); })()"

        def hil(sel):
            return ("(function(){ " + HILITE + "; return " + HILNAME + "("
                        + sel + ", 'click', null, null, 'click', null); })()")

        # ---- A. FOLD. Both arms from ONE page load, highlight applied between.
        before = await page.evaluate(collect("false"))
        out["fold_before"] = {"groups": fold_groups(before), "biggest": biggest_fold(before)}

        # Target the 4th button, mid-group, so a split is unambiguous.
        await page.evaluate(
            "() => document.querySelectorAll('.item')[3].setAttribute('mmid','probe')")
        applied = await page.evaluate(hil("\"[mmid='probe']\""))
        out["highlight_applied"] = bool(applied)
        after = await page.evaluate(collect("false"))
        out["fold_after"] = {"groups": fold_groups(after), "biggest": biggest_fold(after)}

        # ---- B. READINESS. Ask the ring what it attributes to the page.
        #     The highlight's REMOVE lands ~1000ms later, in a second batch, so
        #     the ring is read twice: once after the add, once after the remove.
        ring = "() => { const m = window.__abMut; return m ? m.query(null, 3000) : null; }"
        await page.evaluate("() => window.__abMut && window.__abMut.query(null, 1)")  # warm
        await page.wait_for_timeout(60)

        probe = """(ms) => new Promise(r => setTimeout(() => r(
            window.__abMut ? window.__abMut.query(null, 3000) : null), ms))"""
        # Quiet baseline: nothing touched for a moment.
        await page.wait_for_timeout(1400)
        out["ring_quiet"] = await page.evaluate(probe, 10)

        await page.evaluate(hil("\"[mmid='probe']\""))
        out["ring_after_add"] = await page.evaluate(probe, 120)
        out["ring_after_remove"] = await page.evaluate(probe, 1200)

        # THE RING IS ALIVE, proven with a mutation that is unambiguously the
        # PAGE's. The selftest used to prove this by asserting the highlight
        # moved the ring — which was the DEFECT, so the proof inverted the hour
        # the defect was fixed. MEASUREMENT.md's probe-lifetime rule, one level
        # down: a firing proof anchored on a defect expires with the defect, and
        # one anchored on the instrument does not.
        await page.evaluate("() => document.getElementById('prose')"
                            ".setAttribute('data-canary', String(Date.now()))")
        out["ring_after_real_change"] = await page.evaluate(probe, 120)

        # ---- C. OVERLAY VISIBILITY to the collector.
        raw = await page.evaluate(collect("true"))
        names = json.dumps(raw, ensure_ascii=False)
        out["overlay_in_structured"] = "OVERLAYCANARY" in names
        out["overlay_in_listing"] = "OVERLAYCANARY" in after
        out["overlay_svg_listed"] = any(
            (e or {}).get("tag") == "svg" for e in raw if isinstance(e, dict))

        # ---- D. CLOSED SHADOW ROOT: is our own collector able to pierce one?
        #     open-claude-in-chrome hides its overlay in a closed root because
        #     ITS reader cannot pierce one. #31 says ours can. Measure it.
        await page.evaluate("""() => {
            const h = document.createElement('div');
            h.id = 'closedhost';
            document.documentElement.appendChild(h);
            const r = h.attachShadow({mode: 'closed'});
            r.innerHTML = '<button>CLOSEDCANARY</button>';
        }""")
        raw2 = await page.evaluate(collect("true"))
        out["closed_root_pierced"] = "CLOSEDCANARY" in json.dumps(raw2, ensure_ascii=False)

        # ---- E. VISIBILITY + ANIMATION in a background tab.
        #     A second page in the same context puts the first in the background,
        #     which is exactly the agent's tab's condition (#12).
        other = await ctx.new_page()
        await other.goto("about:blank")
        await other.bring_to_front()
        await page.wait_for_timeout(200)
        out["agent_tab_visibility"] = await page.evaluate("() => document.visibilityState")
        out["agent_tab_hasFocus"] = await page.evaluate("() => document.hasFocus()")

        # rAF and CSS-animation progress over a fixed wall-clock window, hidden.
        anim = """(ms) => new Promise(res => {
            let frames = 0; let stop = false;
            const tick = () => { if (stop) return; frames++; requestAnimationFrame(tick); };
            requestAnimationFrame(tick);
            const el = document.createElement('div');
            el.setAttribute('aria-hidden','true');
            el.style.cssText = 'position:fixed;left:0;top:0;width:8px;height:8px;'
                             + 'transition:transform 400ms linear;transform:translateX(0px)';
            document.documentElement.appendChild(el);
            requestAnimationFrame(() => { el.style.transform = 'translateX(400px)'; });
            setTimeout(() => {
                stop = true;
                const tx = new DOMMatrixReadOnly(getComputedStyle(el).transform).m41;
                el.remove();
                res({ frames, translated: Math.round(tx) });
            }, ms);
        })"""
        out["hidden_anim"] = await page.evaluate(anim, 700)

        await page.bring_to_front()
        await page.wait_for_timeout(200)
        out["visible_tab_visibility"] = await page.evaluate("() => document.visibilityState")
        out["visible_anim"] = await page.evaluate(anim, 700)

        await browser.close()
        srv.shutdown()
    return out


async def main():
    selftest = "--selftest" in sys.argv
    async with async_playwright() as pw:
        r = await measure(pw, selftest)

    print(f"\n  measuring: {HILNAME}()")
    print("\n=== A. FOLD (does a class write split a group of identical siblings?) ===")
    print(f"  highlight applied            : {r['highlight_applied']}")
    print(f"  before : {r['fold_before']['groups']} fold group(s), biggest {r['fold_before']['biggest']}")
    print(f"  after  : {r['fold_after']['groups']} fold group(s), biggest {r['fold_after']['biggest']}")
    shattered = r["fold_after"]["biggest"] < r["fold_before"]["biggest"]
    print(f"  -> FOLD SHATTERED: {shattered}")

    print("\n=== B. READINESS RING (does our own highlight read as page churn?) ===")
    for k in ("ring_quiet", "ring_after_add", "ring_after_remove"):
        v = r[k] or {}
        kinds = v.get("kinds") or v.get("attrs") or {}
        print(f"  {k:18s}: total={v.get('total')} since={v.get('since')} {json.dumps(kinds)[:90]}")

    print("\n=== C/D. IS AN OVERLAY INVISIBLE TO THE COLLECTOR? ===")
    print(f"  aria-hidden host in structured array : {r['overlay_in_structured']}")
    print(f"  aria-hidden host in string listing   : {r['overlay_in_listing']}")
    print(f"  its <svg> listed as an entry         : {r['overlay_svg_listed']}")
    print(f"  CLOSED shadow root pierced by us     : {r['closed_root_pierced']}"
          "   <- open-claude-in-chrome hides its overlay here; ours would still see it")

    print("\n=== E. WHAT A *VISIBLE* TAB CAN ANIMATE (control arm only) ===")
    print("  NOTE: headless Chromium reports every page `visible`, so this probe")
    print("  CANNOT produce the agent's condition. Both rows below are a visible")
    print("  tab, and they are here as the CONTROL. The hidden numbers were")
    print("  measured in the user's real Chrome through the shipped extension")
    print("  (see docs/research/UI-AGENT-FEEDBACK-2026-12.md):")
    print("    hidden agent tab, 7s: vis=hidden focus=0 rAF frames=0 per 600ms,")
    print("    CSS transition 0 of 300px, setTimeout clamped 600ms -> 1000ms.")
    print(f"  second-page visibilityState    : {r['agent_tab_visibility']}  hasFocus={r['agent_tab_hasFocus']}")
    print(f"    rAF frames in 700ms          : {r['hidden_anim']['frames']}")
    print(f"    CSS transition progress      : {r['hidden_anim']['translated']}px of 400px")
    print(f"  foreground tab visibilityState : {r['visible_tab_visibility']}")
    print(f"    rAF frames in 700ms          : {r['visible_anim']['frames']}")
    print(f"    CSS transition progress      : {r['visible_anim']['translated']}px of 400px")

    if selftest:
        # A probe that cannot fire asserts that nothing is wrong (PRINCIPLES 15).
        # Each of these is a claim this probe MUST be able to make, shown making it.
        fails = []
        if not r["highlight_applied"]:
            fails.append(f"the real {HILNAME} did not resolve the target — "
                         "every arm downstream of it is vacuous")
        if r["fold_before"]["biggest"] < 12:
            fails.append(f"the fixture did not fold ({r['fold_before']['biggest']}/12): "
                         "the fold arm cannot detect a split it never had")
        if (r["ring_after_real_change"] or {}).get("total", 0) <= (r["ring_after_remove"] or {}).get("total", 0):
            fails.append("a REAL page mutation did not move the ring — the ring "
                         "arm is dead, so its reading for the overlay means nothing")
        if r["visible_anim"]["frames"] < 10:
            fails.append("a FOREGROUND tab produced almost no rAF frames: the "
                         "animation arm cannot tell throttling from a broken probe")
        print("\n=== SELFTEST ===")
        for f in fails:
            print(f"  FAIL  {f}")
        if not fails:
            print("  PASS  every arm was shown able to produce a non-trivial answer")
        return 1 if fails else 0
    return 0


sys.exit(asyncio.run(main()))
