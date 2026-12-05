"""HOW OFTEN THE READINESS BANNER FIRES AT THE MOMENT AN AGENT ACTUALLY READS.

Eight independent live sightings now say the same thing in nearly the same
words: the banner fires on reads that look settled, and after a few of them the
agent starts skimming it -- which is #15's always-on warning, the failure mode
#43 deleted `readyState` as a trigger for. #80 measured 83% at DOMContentLoaded
and #102 fixed the WORDING (the headline asserted a present tense that its own
printed number contradicted). Nobody had measured the FIRING RATE since, nor at
the moment a read really happens: since #51 a batched `navigate -> read_page`
waits for the navigation to settle, and settle means DOMContentLoaded.

TWO QUESTIONS, and the second is the one that turns a complaint into a cause.

  1. At the read moment, how often does the STRONG tier fire?
  2. Is that because the page IS changing, or because the 3000ms lookback still
     contains the page's own initial render? `__abMut.query(scope, winMs)` takes
     the window as a parameter, so this is measurable rather than arguable.

WHAT IT FOUND (29 frozen sites):

    read at       250ms     500ms    1000ms    3000ms
    at-settle   100%      100%      100%      100%
    +1s           7%       10%       76%      100%
    +3s           0%        0%        0%       10%

At DOMContentLoaded every page is mutating within 250ms, so firing there is
CORRECT and unavoidable -- an agent reading at that moment is reading a page
that is genuinely still being built, which is exactly what the banner says.
One second later 93% of pages have been quiet for a quarter second (median 916ms
since the last mutation) while the shipped window still reports all of them.

So the complaint is explained without anything being wrong: agents read at the
one moment every page is mutating. The discriminator is the AGE, which #102 put
in the headline for this reason.

NARROWING THE WINDOW IS ALREADY PRICED AND REJECTED: #70's R23 measured 1000ms
at 50.7% FALSE-QUIET in a clamped tab, and a clamped tab is this project's
normal condition (#12 -- the agent's tab is hidden by design). A false quiet is
the worst direction this probe can fail in.

Run:  python tools/audit_readiness_rate.py --sites 29
      python tools/audit_readiness_rate.py --selftest
"""
from __future__ import annotations

import argparse
import asyncio
import re
import statistics
import sys
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
FROZEN = ROOT / "temp" / "frozen"
TAG = str(ROOT / "extension" / "listener_tag.js")
VIEWPORT = {"width": 1280, "height": 1600}
WINDOWS = [250, 500, 1000, 3000]
MOMENTS = (("at-settle", 0), ("+1s", 1000), ("+3s", 3000))

QUERY = ("(ws)=>{const o={};for(const w of ws){const q=window.__abMut?window.__abMut.query(null,w):null;"
         "o[w]=q?{s:q.structural,t:q.text,a:Object.values(q.attrs||{}).reduce((x,y)=>x+y,0),since:q.since}:null;}"
         "return o;}")

# A page that paints a burst, then stops. The burst must land INSIDE the wide
# window and OUTSIDE the narrow one by the time the probe reads, or the two
# columns cannot differ and the probe measures nothing.
SELFTEST_HTML = """<!doctype html><meta charset=utf-8><body>
<div id=host></div><script>
  let n = 0;
  const t = setInterval(() => {
    const d = document.createElement('div'); d.textContent = 'row ' + (++n);
    document.getElementById('host').appendChild(d);
    if (n >= 20) clearInterval(t);
  }, 10);
</script></body>"""


def load_sites() -> list[tuple[str, str]]:
    src = (ROOT / "tools" / "capture_listings.py").read_text(encoding="utf-8")
    body = src[src.index("SITES = ["):src.index("\nOUT = ")]
    return re.findall(r'\(\s*"([a-z_0-9]+)"\s*,\s*"(https?://[^"]+)"', body)


def _cell(rec, win):
    return (rec.get(str(win)) or rec.get(win) or {})


async def selftest() -> int:
    """A rate nobody has seen move is worth nothing (PRINCIPLES 5). This asserts
    the probe can report BOTH a firing and a quiet page, and that the window
    parameter actually reaches the ring -- if it did not, every column would be
    identical and the whole finding would be an artefact."""
    bad = 0
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport=VIEWPORT)
        await ctx.add_init_script(path=TAG)
        pg = await ctx.new_page()
        await pg.goto("about:blank")
        await pg.set_content(SELFTEST_HTML)
        await pg.wait_for_timeout(60)
        early = await pg.evaluate(QUERY, WINDOWS)
        await pg.wait_for_timeout(1400)
        late = await pg.evaluate(QUERY, WINDOWS)
        await b.close()

    def say(label, got, want):
        nonlocal bad
        ok = got == want
        bad += 0 if ok else 1
        print("  %-52s %-7s want=%-7s %s" % (label, got, want, "OK" if ok else "<-- WRONG"))

    say("while painting, the narrow window FIRES", _cell(early, 250).get("s", 0) > 0, True)
    say("while painting, the wide window FIRES", _cell(early, 3000).get("s", 0) > 0, True)
    # The discriminating pair: once it stops, the narrow window goes quiet and
    # the wide one does not. Without this the window parameter could be ignored
    # and every number in this probe would still look plausible.
    say("once stopped, the NARROW window is quiet", _cell(late, 250).get("s", 0) == 0, True)
    say("once stopped, the WIDE window still fires", _cell(late, 3000).get("s", 0) > 0, True)
    print("\nSELFTEST", "PASS" if not bad else "FAIL (%d)" % bad)
    return 0 if not bad else 1


async def run(n: int) -> int:
    sites = [(s, u) for s, u in load_sites() if (FROZEN / f"{s}.har").exists()][:n]
    if not sites:
        print("no frozen recordings — run tools/freeze_corpus.py first")
        return 1
    rows = []
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for name, url in sites:
            ctx = await b.new_context(viewport=VIEWPORT)
            try:
                await ctx.add_init_script(path=TAG)
                await ctx.route_from_har(str(FROZEN / f"{name}.har"), not_found="abort")
                pg = await ctx.new_page()
                # DOMContentLoaded is what #51's await_navigation settles on --
                # deliberately NOT 'complete', which waits on subresources and is
                # the trigger #43 deleted for firing on six settled pages.
                await pg.goto(url, wait_until="domcontentloaded", timeout=40000)
                rec = {"site": name}
                for label, wait in MOMENTS:
                    if wait:
                        await pg.wait_for_timeout(wait)
                    rec[label] = await pg.evaluate(QUERY, WINDOWS)
                rows.append(rec)
            except Exception as e:
                print("  SKIP %-20s %s" % (name, str(e)[:50]))
            finally:
                await ctx.close()
        await b.close()

    print("\n%d sites — STRONG-tier firing rate (structural > 0) by lookback window\n" % len(rows))
    print("  %-10s %s" % ("read at", "  ".join("%10dms" % w for w in WINDOWS)))
    for label, _ in MOMENTS:
        cells = []
        for w in WINDOWS:
            fired = sum(1 for r in rows if _cell(r[label], w).get("s", 0) > 0)
            cells.append("%3d/%2d %4.0f%%" % (fired, len(rows), 100.0 * fired / max(1, len(rows))))
        print("  %-10s %s" % (label, "  ".join(cells)))
    med = [_cell(r["+1s"], 3000).get("since", -1) for r in rows]
    med = [v for v in med if v >= 0]
    if med:
        print("\n  at +1s, median ms since the last mutation: %d" % statistics.median(med))
        print("  — the page had been quiet that long while the shipped window still reported it.")
    print("\n  READ THE DOCSTRING before quoting any of this: the 100%% at the read moment is")
    print("  CORRECT (every page is mutating within 250ms there), and narrowing the window is")
    print("  already measured and rejected (#70's R23: 50.7%% false-quiet at 1000ms in a clamped tab).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", type=int, default=29)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return asyncio.run(selftest() if a.selftest else run(a.sites))


if __name__ == "__main__":
    sys.exit(main())
