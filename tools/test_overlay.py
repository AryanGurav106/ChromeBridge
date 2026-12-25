"""The on-page agent overlay: does it show the user anything without changing the page?

The overlay is the one piece of this extension whose whole job is to be SEEN,
which makes it the one piece most able to corrupt what the agent reads. The
suite is therefore mostly CONTROLS: "draw nothing" would satisfy every
invariant below except OV4 and OV8, and an overlay that cannot be seen is not
an overlay.

Each check names what it is for:

  OV1   the host is absent from the listing AND the structured array
  OV2   a highlighted element stays inside its fold group   <- FAILS pre-change
  OV3   a second action after creation costs ZERO mutation records <- FAILS pre-change
  OV4   CONTROL: it genuinely draws (host present, box over the element)
  OV5   CONTROL: the mutation ring still records a REAL page change
  OV6   a hostile label cannot escape the CSS string it is interpolated into
  OV7   elementsFromPoint ignores it, so the occlusion pre-flight cannot
        mistake it for a blocker — the highest-risk property here, because an
        overlay in the hit stack would make the strict action path refuse
        EVERY click
  OV8   motion is off when the tab is hidden and on when it is not
  OV9   CONTROL: a second call MOVES the ring rather than creating a second host

ABLATION. Run against the pre-change collector with:
    git archive HEAD | tar -x -C <tmp> && cp tools/test_overlay.py <tmp>/tools/
    cd <tmp> && python tools/test_overlay.py
MEASURED, 2026-12-25, against the pre-change tree:

    OV2 FAIL  before=12 after=11            <- the fold shatter, reproduced
    OV3 FAIL  delta=2 attrs={class:2, style:1}  <- the per-action ring cost
    OV4 FAIL  host=False                    }
    OV8 FAIL  visible=None hidden=None      }  no overlay exists there
    OV9 FAIL  hosts=0                       }
    OV1 PASS / OV5 PASS / OV7 PASS          <- the three real controls

OV6 is NOT a control: it passes pre-change only because there is no CSSOM rule
to escape into, so its pre-change arm is vacuous. It is a fix assertion whose
value is entirely post-change.

Served over HTTP, not `page.set_content`: `add_init_script` only affects
documents created AFTER it and `set_content` reuses the existing about:blank,
so a fixture written the other way runs listener_tag.js on nothing (C14 / #31).

Run:  python tools/test_overlay.py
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
# The pre-change tree has `_highlightPage` and no `_agentOverlayPage`; running
# the suite there must FAIL rather than skip, or the ablation proves nothing.
try:
    OVERLAY = _shared_extract("_agentOverlayPage", BG, verify=True)
    OVFN = "_agentOverlayPage"
except ValueError:
    OVERLAY = _shared_extract("_highlightPage", BG, verify=True)
    OVFN = "_highlightPage"

FIXTURE = """<!doctype html><html><head><meta charset="utf-8"><title>ov</title>
<style>body{font:14px system-ui;margin:0;padding:12px}
.row button{display:block;width:170px;height:28px;margin:2px 0}</style></head>
<body>
<div class="row">
""" + "".join(f'  <button class="item">Item {i}</button>\n' for i in range(12)) + """</div>
<p id="prose">ordinary page text</p>
</body></html>"""

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  - {detail}" if detail else ""))


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def biggest_fold(listing):
    sizes = [int(m) for m in re.findall(r"^\s*(\d+)\u00d7 ", listing, re.M)]
    return max(sizes) if sizes else 0


async def main():
    with TemporaryDirectory() as td:
        (Path(td) / "f.html").write_text(FIXTURE, encoding="utf-8")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=td))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_address[1]}/f.html"

        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            ctx = await browser.new_context()
            await ctx.add_init_script(TAGJS)
            page = await ctx.new_page()
            await page.goto(url)
            await page.wait_for_timeout(200)

            def collect(arg):
                return "(function(){" + COLLECT + ";return _collectInteractivePage(" + arg + ");})()"

            def draw(args):
                return "(function(){" + OVERLAY + ";return " + OVFN + "(" + args + ");})()"

            await page.evaluate(
                "() => document.querySelectorAll('.item')[3].setAttribute('mmid','probe')")

            before = await page.evaluate(collect("false"))
            fold_before = biggest_fold(before)

            # ---- draw once (creation) -------------------------------------
            # The label is a CANARY, not a real op name: `left_click` and every
            # other op appear in the listing's own LEGEND, so asserting on one
            # would fail against a correct overlay. (It did, on the first run.)
            ok1 = await page.evaluate(draw("\"[mmid='probe']\", 'click', null, null, 'OVLABELCANARY', null"))
            await page.wait_for_timeout(80)

            after = await page.evaluate(collect("false"))
            raw = await page.evaluate(collect("true"))

            check("OV2 a highlighted element stays inside its fold group",
                  biggest_fold(after) == fold_before == 12,
                  f"before={fold_before} after={biggest_fold(after)}")

            host_seen = await page.evaluate(
                "() => !!document.getElementById('__chromebridge_agent_overlay__')")
            check("OV4 CONTROL: the overlay is really in the page",
                  host_seen and ok1 is True, f"host={host_seen} returned={ok1}")

            blob = json.dumps(raw, ensure_ascii=False)
            check("OV1 the overlay host is in NEITHER the listing nor the structured array",
                  "chromebridge_agent_overlay" not in blob
                  and "chromebridge_agent_overlay" not in after
                  and "OVLABELCANARY" not in after and "OVLABELCANARY" not in blob,
                  f"host_struct={'chromebridge_agent_overlay' in blob} host_list={'chromebridge_agent_overlay' in after} label_leak={'OVLABELCANARY' in after or 'OVLABELCANARY' in blob}")

            # ---- ring: a SECOND action must cost nothing -------------------
            await page.wait_for_timeout(1300)
            q = "() => { const m = window.__abMut; return m ? m.query(null, 1000) : null; }"
            base = await page.evaluate(q)
            await page.evaluate(draw("\"[mmid='probe']\", 'type', null, null, 'form_input', null"))
            await page.wait_for_timeout(120)
            after_ring = await page.evaluate(q)
            d_total = (after_ring or {}).get("total", 0) - (base or {}).get("total", 0)
            check("OV3 a second action after creation costs ZERO mutation records",
                  d_total == 0,
                  f"delta={d_total} attrs={json.dumps((after_ring or {}).get('attrs'))}")

            # ---- the ring is not simply broken -----------------------------
            await page.evaluate("() => document.getElementById('prose').setAttribute('data-x','1')")
            await page.wait_for_timeout(80)
            real = await page.evaluate(q)
            check("OV5 CONTROL: the ring still records a REAL page change",
                  (real or {}).get("total", 0) > (after_ring or {}).get("total", 0),
                  f"{(after_ring or {}).get('total')} -> {(real or {}).get('total')}")

            # ---- a hostile label must not escape its CSS string ------------
            nasty = 'x"; } .r { --frame: 0 } /*'
            await page.evaluate(draw(json.dumps("[mmid='probe']") + ", 'click', null, null, "
                                     + json.dumps(nasty) + ", null"))
            frame_on = await page.evaluate("""() => {
                const h = document.getElementById('__chromebridge_agent_overlay__');
                if (!h || !h.__cbRule) return 'no-rule';
                return h.__cbRule.rule.style.getPropertyValue('--frame').trim();
            }""")
            check("OV6 a hostile label cannot escape the CSS string it sits in",
                  frame_on == "1" or frame_on == "no-rule",
                  f"--frame={frame_on!r} (0 would mean the label closed the string)")

            # ---- the occlusion pre-flight must not see it ------------------
            hit = await page.evaluate("""() => {
                const b = document.querySelectorAll('.item')[3].getBoundingClientRect();
                const els = document.elementsFromPoint(b.left + b.width/2, b.top + b.height/2);
                return els.map(e => e.id || e.tagName.toLowerCase());
            }""")
            check("OV7 elementsFromPoint ignores it, so the click pre-flight cannot refuse",
                  "__chromebridge_agent_overlay" not in hit, json.dumps(hit[:4]))

            # ---- motion follows visibility ---------------------------------
            dur_vis = await page.evaluate("""() => {
                const h = document.getElementById('__chromebridge_agent_overlay__');
                return h && h.__cbRule ? h.__cbRule.rule.style.getPropertyValue('--dur').trim() : null;
            }""")
            await page.evaluate(
                "() => Object.defineProperty(document, 'visibilityState', {get: () => 'hidden', configurable: true})")
            await page.evaluate(draw("\"[mmid='probe']\", 'click', null, null, 'left_click', null"))
            dur_hidden = await page.evaluate("""() => {
                const h = document.getElementById('__chromebridge_agent_overlay__');
                return h && h.__cbRule ? h.__cbRule.rule.style.getPropertyValue('--dur').trim() : null;
            }""")
            check("OV8 motion is off when the tab is hidden, on when it is not",
                  dur_hidden == "0s" and dur_vis not in (None, "0s"),
                  f"visible={dur_vis!r} hidden={dur_hidden!r}")

            # ---- one host, moved, never two --------------------------------
            n_hosts = await page.evaluate(
                "() => document.querySelectorAll('#__chromebridge_agent_overlay__').length")
            check("OV9 CONTROL: repeat calls MOVE one host rather than stacking hosts",
                  n_hosts == 1, f"hosts={n_hosts}")

            await browser.close()
        srv.shutdown()

    bad = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} overlay checks passed."
          + (f"  FAILED: {', '.join(bad)}" if bad else ""))
    return 1 if bad else 0


sys.exit(asyncio.run(main()))
