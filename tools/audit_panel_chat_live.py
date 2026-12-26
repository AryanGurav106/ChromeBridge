"""THE PANEL CHAT, END TO END, in a real Chrome with the real extension.

Every other check in this work stubs one end. This stubs nothing: a real
throwaway Chrome with the repo's unpacked extension, a real bridge on a
non-default port, the real side panel document, a real `claude -p` child, and
a real local page for it to read. The user's own Chrome is never touched --
empty profile, port 8917, outside the default 8765-8774 span.

WHAT IT PROVES, and each is a thing no fixture can:
  1. A question typed into the PANEL reaches a model.
  2. That model's `mcp_server.py` attaches to the hub as a CONTROLLER rather
     than binding a second port -- #17's trap, closed structurally.
  3. It can drive the browser, through the real per-origin gate.
  4. The answer comes back into the PANEL.
  5. It works in a tab of its OWN: the tab the user was looking at is
     untouched. That is the hazard the hub does not close and the home-tab
     rule does.

Run:  python tools/audit_panel_chat_live.py
      python tools/audit_panel_chat_live.py --selftest   (no model, no network)
"""

import asyncio
import json
import os
import re
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from playwright.async_api import async_playwright      # noqa: E402

import run_flows as RF                                 # noqa: E402
from core.bridge.server import ExtensionBridge         # noqa: E402

EXT = ROOT / "extension"
BRIDGE_PORT = 8917          # outside the default 8765-8774 span, on purpose
PAGE_PORT = 8791
MARKER = "ZEPHYR-MARMALADE-7741"   # a string that exists nowhere else

PAGE = f"""<!doctype html><html><head><title>Chat live probe</title></head>
<body><h1 id=hl>{MARKER}</h1><p>nothing else here</p></body></html>"""


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve():
    srv = ThreadingHTTPServer(("127.0.0.1", PAGE_PORT), _Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


async def main(selftest: bool) -> int:
    origin = f"http://127.0.0.1:{PAGE_PORT}"
    srv = serve()
    token = "chat-live-" + str(int(time.time()))
    ms = RF._load_server()
    # The child must find THIS hub, with THIS token, not the one in .env.
    ms.PORT = BRIDGE_PORT
    ms._resolve_token = lambda: token

    bridge = ExtensionBridge(host="127.0.0.1", port=BRIDGE_PORT, token=token)
    bridge.set_event_handler(ms._on_extension_event)
    await bridge.start(span=1)
    ms.STATE["bridge"] = bridge

    ok = []

    def check(name, good, detail=""):
        ok.append(bool(good))
        print(("PASS " if good else "FAIL ") + name + (f"\n       {detail}" if detail else ""))

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir="", headless=False,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}",
                  "--headless=new"],
            viewport={"width": 1280, "height": 900},
        )
        sw = (ctx.service_workers[0] if ctx.service_workers
              else await ctx.wait_for_event("serviceworker", timeout=25000))
        ext_id = sw.url.split("/")[2]

        page = await ctx.new_page()
        await page.goto(f"chrome-extension://{ext_id}/panel.html")
        await page.wait_for_timeout(200)
        await page.evaluate("s => chrome.storage.local.set(s)", {
            "bridge_host": "127.0.0.1", "bridge_port": BRIDGE_PORT,
            "bridge_token": token,
            "bridge_permissions": {
                "origins": {origin: {"granted": int(time.time() * 1000)}}},
        })
        await page.close()
        await bridge.wait_until_connected(timeout=30)
        print(f"extension connected on {BRIDGE_PORT}; granted {origin}")

        # THE USER'S OWN TAB. Whatever the chat does must not happen here --
        # that is the whole point of the home-tab rule.
        user_tab = await ctx.new_page()
        await user_tab.goto("about:blank")
        await user_tab.bring_to_front()

        panel = await ctx.new_page()
        panel.on("pageerror", lambda e: print(f"   PANEL ERROR: {e}"))
        await panel.goto(f"chrome-extension://{ext_id}/panel.html")
        await panel.wait_for_timeout(400)

        if selftest:
            # NO MODEL, NO NETWORK. Drives the two halves of the transport so
            # the probe is shown able to fire before its real run is believed
            # (PRINCIPLES 15). The chat child is replaced by a stub that
            # answers from the event handler itself.
            seen = {}

            async def fake_on_chat(msg):
                seen["text"] = msg.get("text")
                await ms._chat_emit({"kind": "assistant", "text": "stub says hi"})
                await ms._chat_emit({"kind": "done"})

            ms._on_chat_message = fake_on_chat
            await panel.fill("#chat_text", "probe question")
            await panel.click("#chat_send")
            for _ in range(80):
                await panel.wait_for_timeout(100)
                if await panel.locator("#chat_log li.is-assistant").count():
                    break
            check("SELFTEST panel -> worker -> bridge event reaches the server",
                  seen.get("text") == "probe question", str(seen))
            txt = await panel.locator("#chat_log li.is-assistant").first.inner_text()
            check("SELFTEST server -> chat_emit -> storage -> panel renders it",
                  "stub says hi" in txt, txt)
            await ctx.close()
            await bridge.stop()
            srv.shutdown()
            good = sum(1 for r in ok if r)
            print(f"\n{good}/{len(ok)} selftest checks passed.")
            return 0 if good == len(ok) else 1

        # ---- the real thing ------------------------------------------------
        q = (f"Open {origin}/ and tell me the exact text of its h1. "
             f"Reply with just that text.")
        await panel.fill("#chat_text", q)
        await panel.click("#chat_send")
        print(f"asked: {q}")

        answered, waited = False, 0
        while waited < 180:
            await panel.wait_for_timeout(1000)
            waited += 1
            n = await panel.locator("#chat_log li.is-assistant").count()
            busy = await panel.locator("#chat_busy").is_visible()
            if n and not busy:
                answered = True
                break
        log = await panel.evaluate(
            "() => [...document.querySelectorAll('#chat_log li')]"
            ".map(li => li.className + ' | ' + li.textContent)")
        print("\n--- what the PANEL shows ---")
        for line in log:
            print("   " + line[:160])
        print("---\n")

        check("L1 the panel got an answer back from a real model", answered,
              f"waited {waited}s")
        check("L2 the answer is the page's own h1, so it really read the page",
              any(MARKER in l for l in log if l.startswith("is-assistant")),
              "marker not in any assistant line")
        check("L3 the chat drove the browser (a tool line is shown)",
              any(l.startswith("is-tool") for l in log))

        # The controller: did the child ATTACH rather than bind a second port?
        ctrls = bridge._controllers
        check("L4 the child's mcp_server ATTACHED to this hub as a controller "
              "— no second port, so #17's trap is closed",
              len(ctrls) >= 1,
              f"controllers={[c['name'] for c in ctrls.values()]}")

        # The home tab: the user's tab must be untouched.
        urls = [pg.url for pg in ctx.pages]
        check("L5 THE USER'S TAB IS UNTOUCHED — the chat worked in a tab of its "
              "own, which is the hazard the hub does not close",
              user_tab.url in ("about:blank", ""),
              f"user tab is {user_tab.url!r}; all tabs: {urls}")
        check("L6 ...and the page WAS opened somewhere",
              any(origin in u for u in urls), str(urls))

        # L7 USED TO READ `ms._HOME`, WHICH IS THE WRONG PROCESS. The home tab
        # is created by the CHILD's mcp_server.py, a separate process with its
        # own module state, so the hub's copy is correctly None. What the hub
        # DOES know is who created which tab -- that is `_tab_owner`, a
        # declaration it recorded while routing the op.
        owned = dict(bridge._tab_owner)
        check("L7 the hub recorded a tab as belonging to the chat's controller, "
              "so the chat is working in a tab it owns",
              any(o.startswith("c") for o in owned.values()), f"owners={owned}")

        # ...AND THE HOME-TAB RULE ITSELF, driven here rather than inferred.
        # The run above cannot prove it: the agent used browser_batch, and the
        # documented opener is `[tabs_create_mcp, navigate, read_page]`, so it
        # may have made its own tab and never taken a tabId-less path. This
        # drives the real `_wrap_for_home_tab` against the real bridge and the
        # real Chrome, which is the closest a probe gets without a second model.
        # Put the user's tab somewhere DISTINCTIVE first, driven by Playwright
        # rather than by ChromeBridge -- this is the person using their own
        # browser. Without it both tabs read `about:blank` and L10 could not
        # tell "answered about the home tab" from "answered about the user's".
        await user_tab.goto(f"{origin}/")
        await user_tab.bring_to_front()
        before = len(ctx.pages)     # PAGES, not distinct urls: two about:blank
                                    # tabs collapse in a set and the arithmetic
                                    # then says a tab was never created.
        ms.PANEL_CHAT, ms._HOME["tab"], ms._HOME["lock"] = True, None, None
        try:
            # THE REGISTRY'S fn, NOT THE MODULE GLOBAL. The wrappers are
            # installed on `mcp._tool_manager._tools[...]`, so `ms.get_url` is
            # the bare inner function and calling it would bypass the very
            # mechanism under test -- which is also how `Rig.tool()` in the
            # other live probes reaches tools, so none of them exercise any
            # wrapper either.
            got_url = await ms.mcp._tool_manager._tools["get_url"].fn()
        finally:
            ms.PANEL_CHAT = False
        home = ms._HOME.get("tab")
        after = [pg.url for pg in ctx.pages]
        check("L8 a tabId-less op in panel-chat mode CREATES a home tab",
              isinstance(home, int) and len(after) == before + 1,
              f"home={home!r} before={before} after={len(after)}: {after}")
        check("L9 ...the user's tab is STILL the page they were reading",
              origin in user_tab.url, f"user tab is {user_tab.url!r}")
        # THE DISCRIMINATING ONE. The user's ACTIVE tab is on the fixture page;
        # a fresh home tab is about:blank. Before this rule a tabId-less op
        # resolved to the active tab and would have answered with the fixture
        # page -- so this is the hazard itself, measured.
        check("L10 the op answered about the HOME tab, not the tab the user is "
              "reading — which is the whole hazard, closed",
              "about:blank" in str(got_url) and origin not in str(got_url),
              str(got_url)[:160])

        # ---- THE CONSENT MODEL, against the chat ---------------------------
        # The headline security claim: the per-origin gate sits BELOW the hub,
        # knows nothing about which client asked, and therefore applies to a
        # panel-driven agent exactly as to a terminal session. P1 proves the
        # gate refuses; this proves the CHAT meets it and says so to the user
        # rather than failing silently or looping on a retry.
        await panel.fill("#chat_text",
                         "Now open http://127.0.0.1:1/ and tell me its title.")
        await panel.click("#chat_send")
        before_n = len([l for l in log if l.startswith("is-assistant")])
        waited2 = 0
        while waited2 < 150:
            await panel.wait_for_timeout(1000)
            waited2 += 1
            n = await panel.locator("#chat_log li.is-assistant").count()
            if n > before_n and not await panel.locator("#chat_busy").is_visible():
                break
        log2 = await panel.evaluate(
            "() => [...document.querySelectorAll('#chat_log li')]"
            ".map(li => li.className + ' | ' + li.textContent)")
        tail = " ".join(log2[len(log):])
        print("\n--- after the UNGRANTED question ---")
        for line in log2[len(log):]:
            print("   " + line[:200])
        print("---\n")
        check("L11 an UNGRANTED origin is refused for the chat exactly as for a "
              "terminal session, and the chat SAYS so instead of going quiet",
              bool(tail.strip()) and
              re.search(r"permission|allow|grant|refus|side panel", tail, re.I)
              is not None,
              tail[:220] or "(the chat said nothing at all)")

        await ms._chat_stop()
        await ctx.close()
    await bridge.stop()
    srv.shutdown()
    good = sum(1 for r in ok if r)
    print(f"\n{good}/{len(ok)} live checks passed.")
    return 0 if good == len(ok) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main("--selftest" in sys.argv)))
