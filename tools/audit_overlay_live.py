"""The on-page overlay, driven through the REAL extension, bridge and op router.

WHY A LIVE PROBE AND NOT JUST tools/test_overlay.py
---------------------------------------------------
That suite extracts `_agentOverlayPage` and calls it directly, which is exactly
the shape PRINCIPLES 13 says hides a dead feature: `detail="brief"`, `delta` and
the readiness probe's declarative signals all shipped inert behind green suites
because nothing crossed the `chrome.scripting` boundary or the op router. The
overlay has the same exposure — `highlightInTab` reads a storage key, resolves a
frame selector and injects, and none of that is reachable from a fixture.

So this drives the MCP tool, in a real Chrome, with the real unpacked extension,
over a real WebSocket bridge, and then asks the PAGE what is there. It reuses
`run_flows`'s launch path (throwaway profile, bridge on a port outside every
default span, grant written into that profile — never the user's Chrome).

WHAT IT ASSERTS

  L1  acting through the real tool puts the overlay in the page
  L2  ...and `read_page`, through the real router, does not mention it
  L3  the host is aria-hidden and pointer-events:none in the live DOM
  L4  CONTROL: with bridge_overlay=false the SAME action draws NOTHING
      (both halves of the switch — without this, "always draw" passes L1)
  L5  CONTROL: the action still SUCCEEDS with the overlay off, so the switch
      cannot be silently breaking the op it decorates

Run:  python tools/audit_overlay_live.py
      python tools/audit_overlay_live.py --selftest
"""

import asyncio
import json
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import audit_frames_live as AFL  # noqa: E402  (its Rig IS run_flows' launch path)

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>overlay live</title></head>
<body><h1>Overlay live probe</h1>
<form><input id="who" name="who" value=""><button id="go" type="submit">Create</button></form>
</body></html>"""

HOSTQ = """() => {
  const h = document.getElementById('__chromebridge_agent_overlay__');
  if (!h) return null;
  const cs = getComputedStyle(h);
  return { aria: h.getAttribute('aria-hidden'), pe: cs.pointerEvents,
           shadow: h.shadowRoot === null };
}"""

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  - {detail}" if detail else ""))


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


async def main():
    with TemporaryDirectory() as td:
        (Path(td) / "p.html").write_text(PAGE, encoding="utf-8")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=td))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        origin = f"http://127.0.0.1:{port}"
        url = origin + "/p.html"

        async with AFL.Rig([origin]) as rig:
            tab = await rig.new_tab()
            await rig.goto(tab, url)

            # Through the REAL tool, which is the whole point: fill_form is a
            # highlightInTab call site, so this exercises storage read ->
            # resolveFrameSelector -> runInTab -> the injected function.
            res_on = await rig.tool("fill_form")(
                fields=[{"selector": "#who", "value": "live-probe"}], tabId=tab)
            await asyncio.sleep(0.4)
            pg = rig.page_for("/p.html")
            seen_on = await pg.evaluate(HOSTQ) if pg else None
            check("L1 acting through the real MCP tool puts the overlay in the page",
                  bool(seen_on), json.dumps(seen_on))

            listing = str(await rig.tool("read_page")(tabId=tab))
            check("L2 read_page, through the real router, does not mention it",
                  "chromebridge_agent_overlay" not in listing
                  and "__chromebridge" not in listing,
                  f"listing {len(listing)} chars")

            check("L3 the live host is aria-hidden and pointer-events:none",
                  bool(seen_on) and seen_on.get("aria") == "true"
                  and seen_on.get("pe") == "none" and seen_on.get("shadow") is True,
                  json.dumps(seen_on))

            # ---- the switch, both halves ------------------------------------
            # Written into the EXTENSION's storage the way the panel writes it.
            sw = rig.ctx.service_workers[0]
            await sw.evaluate("() => chrome.storage.local.set({bridge_overlay: false})")
            await asyncio.sleep(0.2)
            tab2 = await rig.new_tab()
            await rig.goto(tab2, url)
            res_off = await rig.tool("fill_form")(
                fields=[{"selector": "#who", "value": "switch-off"}], tabId=tab2)
            await asyncio.sleep(0.4)
            pg2 = [p for p in rig.ctx.pages if "/p.html" in p.url]
            seen_off = None
            for p in pg2:
                v = await p.evaluate(HOSTQ)
                if v and p is not pg:
                    seen_off = v
            check("L4 CONTROL: with bridge_overlay=false the same action draws NOTHING",
                  seen_off is None, json.dumps(seen_off))
            check("L5 CONTROL: the action still succeeds with the overlay off",
                  "live-probe" not in str(res_off) and "NOT DONE" not in str(res_off),
                  str(res_off)[:110])

            await sw.evaluate("() => chrome.storage.local.set({bridge_overlay: true})")

        srv.shutdown()

    bad = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} live overlay checks passed."
          + (f"  FAILED: {', '.join(bad)}" if bad else ""))

    if "--selftest" in sys.argv:
        # A probe that cannot fire asserts nothing is wrong (PRINCIPLES 15). L1
        # and L4 are each other's firing proof: if the overlay never drew, L1
        # fails; if it always drew, L4 fails. Both passing means both states
        # were observed, which is the only thing that makes either worth
        # printing.
        print("\n=== SELFTEST ===")
        on = [ok for n, ok, _ in results if n.startswith("L1")][0]
        off = [ok for n, ok, _ in results if n.startswith("L4")][0]
        print("  PASS  both states observed — the probe distinguishes drawn from not-drawn"
              if on and off else
              "  FAIL  the probe did not observe BOTH states, so neither result is evidence")
        if not (on and off):
            return 1
    return 1 if bad else 0


sys.exit(asyncio.run(main()))
