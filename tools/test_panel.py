"""The side panel, rendered under Playwright with chrome.* stubbed.

WHY THIS SUITE EXISTS
---------------------
The panel is the only surface in this project with no automated coverage, and it
is where every grant, every pause and now every steering note is produced. A
syntax check says nothing about a listener bound to an id that does not exist, a
render that throws on first paint, or a button that silently does nothing.
CLAUDE.md already names this technique — "render it under Playwright with chrome.*
stubbed" — as the way to iterate on the panel without a load-unpacked cycle; it
had just never been turned into a test.

It opened with the STEERING composer because that is what it was written for, and
three of its first assertions were wrong about the PROBE rather than the product:
`.steer-state` is `text-transform: uppercase`, so inner_text() returns WAITING,
and a closed <details> yields empty inner_text() for everything inside it. Both
are recorded here because the next person writing a panel check will hit them.

WHAT IS FAKED
-------------
`chrome.runtime`, `chrome.storage` and `chrome.tabs`. The stub mimics the one
behaviour that matters: background.js is the only writer of `bridge_steer`, and
the panel learns about a state change through storage.onChanged — so the stub
writes storage and fires the listener rather than answering the panel directly.

Run:  python tools/test_panel.py
"""
import asyncio, json, sys
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
STUB = """
window.__sent = [];
window.__storage = {};
window.__listeners = [];
window.chrome = {
  runtime: {
    sendMessage: async (msg) => {
      window.__sent.push(msg);
      if (msg.kind === "get_status") return { status: { connected: true, since: Date.now() } };
      if (msg.kind === "steer") {
        const note = { id: "id-" + window.__sent.length, text: msg.text, ts: Date.now(), state: "sent" };
        const cur = window.__storage.bridge_steer || [];
        cur.push(note);
        window.__storage.bridge_steer = cur;
        // mimic the service worker's storage write landing back here
        setTimeout(() => window.__listeners.forEach(f =>
          f({ bridge_steer: { newValue: cur } }, "local")), 0);
        return { ok: true, note, connected: true };
      }
      if (msg.kind === "clear_steer") { window.__storage.bridge_steer = []; return { ok: true }; }
      return { ok: true };
    },
    onMessage: { addListener: () => {} },
  },
  storage: {
    local: {
      get: async (keys) => {
        const out = {};
        for (const k of (Array.isArray(keys) ? keys : [keys])) if (k in window.__storage) out[k] = window.__storage[k];
        return out;
      },
      set: async (o) => { Object.assign(window.__storage, o); },
      remove: async () => {},
    },
    onChanged: { addListener: (f) => window.__listeners.push(f) },
  },
  tabs: { onActivated: { addListener: () => {} }, onUpdated: { addListener: () => {} },
          query: async () => [{ id: 1, url: "https://example.test/x", active: true }] },
};
"""

async def main():
    fails = []
    TOTAL = [0]
    def check(name, ok, detail=""):
        TOTAL[0] += 1
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  - {detail}" if detail else ""))
        if not ok: fails.append(name)

    # GUARDED, because this suite is also run against OLDER copies of the
    # extension to prove a check can fail. A bare .click() on a selector that
    # does not exist there waits out the 30s timeout and then THROWS, so the
    # whole ablated run reports nothing at all -- untested rather than broken,
    # which is the one outcome this file exists to avoid.
    async def tap(pg, sel):
        if await pg.locator(sel).count() == 0:
            return False
        try:
            await pg.click(sel, timeout=2500)
            return True
        except Exception:
            return False

    # Same reason as `tap`: get_attribute on a locator matching NOTHING waits
    # out the timeout and throws, which ends the run instead of failing a
    # check.
    async def text(pg, sel):
        if await pg.locator(sel).count() == 0:
            return None
        try:
            return (await pg.locator(sel).first.inner_text()).strip()
        except Exception:
            return None

    async def rows_text(loc):
        try:
            return await loc.all_inner_texts()
        except Exception:
            return []

    async def attr(pg, sel, name):
        if await pg.locator(sel).count() == 0:
            return None
        return await pg.locator(sel).first.get_attribute(name)

    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        await pg.add_init_script(STUB)
        await pg.goto((ROOT / "extension" / "panel.html").as_uri())
        await pg.wait_for_timeout(400)

        check("PN1 the panel renders with no page error", not errors, "; ".join(errors[:2]))

        # This page has no stored token, so the panel opens ON SETUP — which is
        # the product being right (a chat box you can type into that silently
        # cannot send is worse than a setup screen). Close it before driving
        # anything else; PNL20-PNL22 assert that behaviour deliberately.
        await tap(pg, "#settings_close")
        await pg.wait_for_timeout(200)

        # REWRITTEN with the layout. It asserted `details[data-fold='steer']`,
        # which was the accordion card Steer used to live in — an
        # implementation, not a claim. The claim is that the Steer composer is
        # REACHABLE: one tap from wherever the reader is, and actually on
        # screen once taken. Encoding the container is how a check survives a
        # redesign while testing nothing (PRINCIPLES 11, and TR8d's precedent).
        await tap(pg, "[data-seg='activity']")
        await pg.wait_for_timeout(200)
        check("PN2 the Steer composer is reachable in one tap and visible once there",
              await pg.locator("#steer_text").is_visible()
              and await pg.locator("#steer_send").is_visible())
        check("PN3 composer + send button are present",
              await pg.locator("#steer_text").count() == 1 and await pg.locator("#steer_send").count() == 1)
        check("PN4 the limit is stated up front, not hidden",
              "next browser action" in (await pg.locator("#steer_when").text_content()))
        # PN5/PN6 are only worth anything with the view ALREADY open: on the
        # Chat segment every element in Activity is hidden for a second reason
        # and both would pass vacuously.
        check("PN5 the note list starts hidden", await pg.locator("#steer_list").is_hidden())
        check("PN6 Clear is hidden while there is nothing to clear",
              await pg.locator("#clear_steer").is_hidden())

        await pg.fill("#steer_text", "the filter is in the left sidebar")
        await pg.click("#steer_send")
        await pg.wait_for_timeout(300)

        sent = await pg.evaluate("window.__sent.filter(m => m.kind === 'steer')")
        check("PN7 clicking Send hands the text to the worker",
              len(sent) == 1 and sent[0]["text"] == "the filter is in the left sidebar", json.dumps(sent))
        check("PN8 the composer is cleared", (await pg.input_value("#steer_text")) == "")
        check("PN9 the note appears in the list with its state",
              await pg.locator("#steer_list li").count() == 1
              and "waiting" in (await pg.locator(".steer-state").first.inner_text()).lower(),
              await pg.locator("#steer_list").inner_text())
        check("PN10 Clear appears once there is something to clear",
              await pg.locator("#clear_steer").is_visible())

        # Enter sends; Shift+Enter must not.
        await pg.fill("#steer_text", "second note")
        await pg.press("#steer_text", "Enter")
        await pg.wait_for_timeout(250)
        n_after_enter = len(await pg.evaluate("window.__sent.filter(m => m.kind === 'steer')"))
        check("PN11 Enter sends", n_after_enter == 2, f"n={n_after_enter}")

        await pg.fill("#steer_text", "a draft")
        await pg.press("#steer_text", "Shift+Enter")
        await pg.wait_for_timeout(250)
        n_after_shift = len(await pg.evaluate("window.__sent.filter(m => m.kind === 'steer')"))
        check("PN12 CONTROL: Shift+Enter does NOT send (it is a newline)",
              n_after_shift == 2, f"n={n_after_shift}")
        check("PN12b ...and the draft is still in the box",
              "a draft" in (await pg.input_value("#steer_text")))

        # an empty send must do nothing
        await pg.fill("#steer_text", "   ")
        await pg.click("#steer_send")
        await pg.wait_for_timeout(200)
        n_blank = len(await pg.evaluate("window.__sent.filter(m => m.kind === 'steer')"))
        check("PN13 CONTROL: a blank note is not sent", n_blank == 2, f"n={n_blank}")

        # a delivered note must read differently from a waiting one
        await pg.evaluate("""() => {
          const cur = window.__storage.bridge_steer;
          cur[0].state = 'delivered'; cur[0].delivered_ts = Date.now();
          window.__listeners.forEach(f => f({ bridge_steer: { newValue: cur } }, 'local'));
        }""")
        await pg.wait_for_timeout(200)
        txt = await pg.locator("#steer_list").inner_text()
        check("PN14 an acknowledged note reads 'delivered', not 'waiting'",
              "delivered" in txt.lower() and "waiting" in txt.lower(), txt.replace("\n", " | "))

        check("PN15 still no page errors after driving it", not errors, "; ".join(errors[:2]))

        # ---- the on-page overlay switch, and the live dot -------------------
        # A SECOND page, because both need seeded storage BEFORE first paint and
        # the panel reads it once in init(). The live dot in particular cannot be
        # tested on the page above: with no bridge_last_action, paintAction()
        # returns early and the dot is never painted either way.
        # A token is seeded on every one of these: without one the panel opens
        # on Setup by design, which hides the views, and a check about the chat
        # would then be failing for a reason that has nothing to do with the
        # chat. PNL20 is where the tokenless case is asserted on purpose.
        async def fresh(seed):
            p2 = await b.new_page()
            errs = []
            p2.on("pageerror", lambda e: errs.append(str(e)))
            await p2.add_init_script(STUB + 'window.__storage.bridge_token = "t";' + seed)
            await p2.goto((ROOT / "extension" / "panel.html").as_uri())
            await p2.wait_for_timeout(350)
            return p2, errs

        RECENT = ('window.__storage.bridge_last_action = '
                  '{op:"fill_form", tab_title:"t", tab_url:"https://e.test/x", ts: Date.now()-3000};')
        OLD = ('window.__storage.bridge_last_action = '
               '{op:"fill_form", tab_title:"t", tab_url:"https://e.test/x", ts: Date.now()-600000};')

        p2, e2 = await fresh(RECENT)
        check("PN16 the overlay switch defaults ON when nothing is stored",
              await attr(p2, "#overlay_on", "aria-checked") == "true")
        check("PN17 a recent action lights the live dot",
              await p2.locator("#live_dot").is_visible())
        # The overlay switch is configuration, so it moved into Setup with the
        # rest of it. The check's claim is unchanged — turning it off writes
        # the key the worker reads — only the route to the control is longer.
        # Reached by opening #settings rather than by clicking the gear: that
        # is a <details> in every version of this panel, so this line is about
        # the switch and not about how Setup is opened (PNL20/PNL21 drive the
        # gear and Escape).
        await p2.evaluate("() => { const d = document.getElementById('settings');"
                          " if (d) d.open = true; }")
        await p2.wait_for_timeout(200)
        await tap(p2, "#overlay_on")
        await p2.wait_for_timeout(150)
        stored = await p2.evaluate("() => window.__storage.bridge_overlay")
        check("PN18 turning it off writes bridge_overlay=false, which is what the worker reads",
              stored is False and
              await attr(p2, "#overlay_on", "aria-checked") == "false",
              f"stored={stored!r}")
        check("PN19 no page errors on the seeded panel", not e2, "; ".join(e2[:2]))
        await p2.close()

        # CONTROL. Without this, "always show the dot" and "always default ON"
        # would both satisfy the three checks above and mean nothing.
        p3, _ = await fresh(OLD + "window.__storage.bridge_overlay = false;")
        check("PN20 CONTROL: a 10-minute-old action does NOT light the live dot",
              await p3.locator("#live_dot").is_hidden())
        check("PN21 CONTROL: a stored false is reflected, so the switch is not painted ON blindly",
              await attr(p3, "#overlay_on", "aria-checked") == "false")
        await p3.close()

        # ---- the chat pane --------------------------------------------------
        # THE SHARPEST RULE IN THIS DOCUMENT IS textContent, and the chat is
        # where it earns its keep: a chat line carries whatever the agent READ
        # off a page -- titles, URLs, body text -- into a document with
        # EXTENSION privileges. PN25 is that check, and it is the reason the
        # seeded message below is a `<img onerror>` payload rather than prose.
        CHAT = ('window.__storage.bridge_chat = ['
                '{id:"1", role:"user", text:"what is on this page?", ts:Date.now()},'
                '{id:"2", role:"tool", text:"navigate https://example.test", ts:Date.now()},'
                '{id:"3", role:"assistant",'
                ' text:"<img src=x onerror=\\"window.__XSS=1\\">the title is Foo", ts:Date.now()}'
                '];')
        p4, e4 = await fresh(CHAT + "window.__storage.bridge_chat_busy = true;")
        check("PN22 a stored conversation is rendered",
              await p4.locator("#chat_log li").count() == 3,
              str(await p4.locator("#chat_log li").count()))
        check("PN23 the user's line and the agent's are told apart by class, "
              "which is what puts them on opposite sides",
              await p4.locator("#chat_log li.is-user").count() == 1
              and await p4.locator("#chat_log li.is-assistant").count() == 1
              and await p4.locator("#chat_log li.is-tool").count() == 1)
        check("PN24 `busy` shows a working line, because a chat with no answer "
              "yet and a chat that is broken look identical without one",
              await p4.locator("#chat_busy").is_visible())
        xss = await p4.evaluate("() => window.__XSS === 1")
        html_in = await p4.evaluate(
            "() => document.querySelectorAll('#chat_log img').length")
        check("PN25 chat text goes in as textContent — markup from a page the "
              "agent read must never become DOM in a privileged document",
              xss is False and html_in == 0, f"xss={xss} imgs={html_in}")
        check("PN26 no page errors with a conversation on screen", not e4,
              "; ".join(e4[:2]))
        # Stop: the one affordance "Working…" has to offer. Driven, not read
        # off the markup, because the defect that matters is the button being
        # on screen and wired to nothing.
        _stop_there = await p4.locator("#chat_stop").count() > 0
        check("PN32 the Stop button is on screen while a turn is in flight",
              _stop_there and await p4.locator("#chat_stop").is_visible())
        # Guarded: without it a missing button throws and PN33-35 report
        # NOTHING, which reads as untested rather than as broken.
        if _stop_there:
            await p4.click("#chat_stop")
            await p4.wait_for_timeout(150)
        stops = await p4.evaluate(
            "() => (window.__sent || []).filter(m => m.kind === 'stop_chat').length") if _stop_there else 0
        check("PN33 ...and pressing it asks the WORKER to stop — the panel never "
              "touches the socket itself", stops == 1, f"sent={stops}")
        check("PN34 ...and it disables itself, so a second press cannot send a "
              "second interrupt for a turn that is already ending",
              _stop_there and await p4.locator("#chat_stop").is_disabled())
        # The panel must NOT clear `working` on its own: the agent decides when
        # its turn is over, and a panel that went quiet by itself would be
        # claiming something nobody told it.
        check("PN35 CONTROL: Stop does not clear the working line by itself",
              await p4.locator("#chat_busy").is_visible())

        # A FAILED TOOL AND WHAT THE TURN COST. Both seeded, both rendered by
        # the same path a live event takes.
        p6, e6 = await fresh(
            'window.__storage.bridge_chat = ['
            '{id:"1", role:"user", text:"open the admin page", ts:Date.now()},'
            '{id:"2", role:"tool", text:"navigate https://admin.test", ts:Date.now()},'
            '{id:"3", role:"tool_error",'
            ' text:"Permission required: not allowed on https://admin.test", ts:Date.now()}'
            '];'
            'window.__storage.bridge_chat_spend = 0.0825;')
        check("PN36 a FAILED tool is rendered as its own kind, not as the agent "
              "speaking — a gate refusal that reads like prose is a refusal "
              "nobody acts on",
              await p6.locator("#chat_log li.is-tool_error").count() == 1
              and await p6.locator("#chat_log li.is-assistant").count() == 0,
              f"err={await p6.locator('#chat_log li.is-tool_error').count()} "
              f"asst={await p6.locator('#chat_log li.is-assistant').count()}")
        check("PN37 what the conversation has cost is on screen, because a panel "
              "chat is far easier to start than a terminal session",
              await p6.locator("#chat_spend").is_visible()
              and "0.08" in (await p6.locator("#chat_spend").inner_text()),
              await p6.locator("#chat_spend").inner_text())
        await p6.close()

        # WHEN. `ts` was written on every entry from the day the chat shipped
        # and read by nothing, which is why the pane looked like it kept no
        # history when it keeps 200 messages across panel closes.
        p8, e8 = await fresh(
            'window.__storage.bridge_chat = ['
            '{id:"1", role:"user", text:"a question", ts: Date.now() - 3600000},'
            '{id:"2", role:"tool", text:"navigate https://x.test", ts: Date.now() - 3500000},'
            '{id:"3", role:"assistant", text:"an answer", ts: Date.now() - 3400000}'
            '];')
        _whens = p8.locator("#chat_log .chat-when")
        _n = await _whens.count()
        # Guarded: inner_text() on a locator matching NOTHING waits out the
        # full 30s timeout and then THROWS, so the ablated arm crashed and
        # PN40/PN41 reported nothing at all -- untested rather than broken,
        # which is the shape this suite exists to avoid.
        _first = await _whens.first.inner_text() if _n else ""
        check("PN39 a message says WHEN it was said — the ts was stored from the "
              "first day and rendered by nothing",
              _n == 2 and "ago" in _first, f"n={_n} first={_first!r}")
        check("PN40 CONTROL a tool line carries none — it is a compact status "
              "under the turn that caused it, and a time on each would double "
              "the pane's height to date something already dated",
              await p8.locator("#chat_log li.is-tool .chat-when").count() == 0)
        check("PN41 ...and the exact time is on `title`, so it costs no space",
              bool(await p8.locator("#chat_log li").first.get_attribute("title")))
        await p8.close()

        p7, e7 = await fresh("window.__storage.bridge_chat = [];")
        check("PN38 CONTROL: a chat that has cost nothing shows no figure — "
              "'$0.00' reads as a measurement when it means 'nothing yet'",
              await p7.locator("#chat_spend").is_hidden())
        await p7.close()
        await p4.close()

        # CONTROLS. Without these, "always show the log" and "always show the
        # working line" would satisfy PN22 and PN24 and mean nothing.
        p5, _ = await fresh("")
        check("PN27 CONTROL: with no conversation the log is hidden and the "
              "invitation is shown instead",
              await p5.locator("#chat_log").is_hidden()
              and await p5.locator("#chat_empty").is_visible())
        check("PN28 CONTROL: nothing in flight, so no working line",
              await p5.locator("#chat_busy").is_hidden())
        check("PN29 CONTROL: nothing to clear, so no Clear button",
              await p5.locator("#clear_chat").is_hidden())
        # Asking is the thing the pane exists for, so it is driven rather than
        # asserted from the markup.
        await p5.fill("#chat_text", "hello there")
        await p5.click("#chat_send")
        await p5.wait_for_timeout(150)
        sent = await p5.evaluate(
            "() => (window.__sent || []).filter(m => m.kind === 'chat').map(m => m.text)")
        check("PN30 pressing Ask sends the question to the worker, which is the "
              "only thing that touches the socket",
              sent == ["hello there"], str(sent))
        check("PN31 ...and the box is cleared, so a second press cannot resend it",
              await p5.input_value("#chat_text") == "", )
        await p5.close()

        # ===================================================================
        # THE LAYOUT
        # ===================================================================
        # It was seven stacked <details> cards. Measured in a 400x820 panel,
        # the document ran 1,149-1,707px -- 1.4 to 2.1 screens -- and the
        # conversation never got more than 34% of it; on the longest chat the
        # ACTIVITY FEED took 26.2% while the 15-message conversation sat in a
        # 340px inner scroller. Every check below is about that, and every one
        # of them fails against the stacked layout.
        #
        # These use a REAL PANEL VIEWPORT. The pages above run at Playwright's
        # 1280x720 default, where a 1,700px document still scrolls but nothing
        # about a 400px side panel is being measured.
        async def panel(seed, w=400, h=820):
            pp = await b.new_page(viewport={"width": w, "height": h})
            errs = []
            pp.on("pageerror", lambda e: errs.append(str(e)))
            await pp.add_init_script(STUB + 'window.__storage.bridge_token = "t";' + seed)
            await pp.goto((ROOT / "extension" / "panel.html").as_uri())
            await pp.wait_for_timeout(400)
            return pp, errs

        LONGCHAT = ("window.__storage.bridge_chat = (function(){ const o=[];"
                    "for (let i=0;i<9;i++){"
                    "o.push({id:'u'+i, role:'user', text:'question number '+i, ts:Date.now()-((9-i)*60000)});"
                    "o.push({id:'t'+i, role:'tool', text:'read_page', ts:Date.now()-((9-i)*60000)+2000});"
                    "o.push({id:'a'+i, role:'assistant',"
                    " text:'A reply long enough to take a couple of lines in a narrow panel, number '+i,"
                    " ts:Date.now()-((9-i)*60000)+4000});"
                    "} return o; })();")
        PENDING = ('window.__storage.bridge_pending_origin = '
                   '{origin:"https://mail.google.com", op:"get_interactive_elements", ts:Date.now()-3000};')
        BLOCKED = ('window.__storage.bridge_debugger_block = '
                   '{tabId:7, url:"https://app.test/login", extensions:["Passbolt"], ts:Date.now()-9000};')

        # Is this element's box inside the viewport the reader is looking at?
        IN_VIEW = """(sel) => {
          const el = document.querySelector(sel);
          if (!el) return null;
          const r = el.getBoundingClientRect();
          if (r.width < 1 || r.height < 1) return false;
          return r.top >= 0 && r.bottom <= window.innerHeight;
        }"""

        # 640 high, not the 820 the screenshots use: a Chrome side panel is as
        # tall as the window's content area, and on a laptop that is routinely
        # 600-700px. MEASURED on the stacked layout, the composer sat at
        # 648..710 whatever the panel height, so it was off screen at 600 and
        # 640 and on screen at 720+. A check run only at 820 would pass on
        # both layouts and prove nothing.
        pL, eL = await panel(LONGCHAT, h=640)
        doc_h = await pL.evaluate("() => document.documentElement.scrollHeight")
        vp_h = await pL.evaluate("() => window.innerHeight")
        check("PNL1 the panel is a FIXED FRAME — the document itself does not "
              "scroll, so nothing above the conversation can push the composer "
              "off the bottom",
              doc_h <= vp_h + 1, f"doc={doc_h} viewport={vp_h}")

        # One scroller, and it is the conversation. Two nested scrollers is
        # what bounded a 15-message chat to a 340px window while the page
        # around it grew to 1,707px.
        scrollers = await pL.evaluate("""() => {
          const out = [];
          document.querySelectorAll('body *').forEach(el => {
            if (!el.checkVisibility || !el.checkVisibility()) return;
            if (el.scrollHeight - el.clientHeight > 4) {
              const ov = getComputedStyle(el).overflowY;
              if (ov === 'auto' || ov === 'scroll') out.push(el.id || el.className);
            }
          });
          if (document.scrollingElement.scrollHeight
              - document.scrollingElement.clientHeight > 4) out.push('<document>');
          return out;
        }""")
        check("PNL2 exactly ONE thing scrolls, and it is the conversation",
              len(scrollers) == 1 and "chat_scroll" in str(scrollers[0]), str(scrollers))

        check("PNL3 the composer is on screen with a long conversation open — "
              "it is docked, not the last item of a 1,700px stack",
              await pL.evaluate(IN_VIEW, "#chat_text") is True)
        check("PNL3b ...and so is the newest message, because the conversation "
              "is pinned to the bottom rather than the top",
              await pL.evaluate(IN_VIEW, "#chat_log li:last-child") is True)
        check("PNL4 no page errors on the framed layout", not eL, "; ".join(eL[:2]))

        # CONTROL. Without this, a layout that simply clipped everything would
        # satisfy PNL1-PNL3 while showing the reader nothing.
        # Intersected with every SCROLLING ANCESTOR, not just the viewport: a
        # message inside a 340px inner scroller sits at a viewport coordinate
        # while being clipped out of sight, and counting it made the stacked
        # layout score 12 of 15 visible where it showed 7.
        shown = await pL.evaluate("""() => {
          const vh = window.innerHeight;
          return [...document.querySelectorAll('#chat_log li')].filter(el => {
            const r = el.getBoundingClientRect();
            let top = r.top, bot = r.bottom;
            for (let a = el.parentElement; a; a = a.parentElement) {
              const ov = getComputedStyle(a).overflowY;
              if (ov === 'auto' || ov === 'scroll' || ov === 'hidden') {
                const ar = a.getBoundingClientRect();
                top = Math.max(top, ar.top); bot = Math.min(bot, ar.bottom);
              }
            }
            return Math.min(bot, vh) - Math.max(top, 0) > 4;
          }).length;
        }""")
        check("PNL5 CONTROL: the frame SHOWS more of the conversation, it does "
              "not just hide the overflow — a 27-entry thread puts several on "
              "screen at once", shown >= 5, f"visible={shown} of 27")
        await pL.close()

        # ---- the hard constraint -------------------------------------------
        # A refused permission must be impossible to miss. The panel has no
        # scrollIntoView and no auto-open, so in the stacked layout the card's
        # visibility depended entirely on where the reader happened to be
        # scrolled — and a reader with a conversation open is scrolled DOWN.
        pP, eP = await panel(LONGCHAT + PENDING)
        check("PNL6 a refused permission is on screen",
              await pP.evaluate(IN_VIEW, "#perm_req") is True)
        # Drive the reader to the bottom of everything that can move.
        await pP.evaluate("""() => {
          window.scrollTo(0, 1e6);
          document.querySelectorAll('*').forEach(el => { try { el.scrollTop = 1e6; } catch (e) {} });
        }""")
        await pP.wait_for_timeout(250)
        check("PNL7 ...and it is STILL on screen after the reader has scrolled "
              "to the end of the conversation — it is pinned above the views, "
              "not the first card of a scroll",
              await pP.evaluate(IN_VIEW, "#perm_req") is True)
        check("PNL8 ...and Allow is on screen with it, so granting is one tap "
              "from wherever the reader was",
              await pP.evaluate(IN_VIEW, "#perm_allow") is True)
        check("PNL9 ...and the Sites segment is marked too, so the request is "
              "still findable after 'Not now'",
              await pP.locator("#seg_sites_dot").is_visible())
        await pP.close()

        # CONTROL for all four, and keyed on the CLAIM rather than on the new
        # element: with nothing blocking, nothing is spent on a banner. Keyed
        # on `.pinned` it could only ever fail against a layout that has no
        # such band, which would make it a second assertion about the fix
        # rather than a control. Without this, "pin a 220px card always" would
        # satisfy PNL6-PNL9 and make the panel worse.
        pQ, _ = await panel(LONGCHAT)
        blocking_h = await pQ.evaluate("""() => {
          let h = 0;
          for (const id of ['perm_req', 'paused_banner']) {
            const el = document.getElementById(id);
            if (el && el.checkVisibility && el.checkVisibility())
              h += el.getBoundingClientRect().height;
          }
          return Math.round(h);
        }""")
        check("PNL10 CONTROL: nothing blocking, so no banner takes any height",
              blocking_h == 0, f"h={blocking_h}")

        # Pause is the kill switch and must be reachable while the agent works.
        # In the stacked layout that was a `position: sticky` promise; here it
        # is structural, so check it on every segment rather than once.
        pause_ok = []
        for seg in ("chat", "activity", "sites"):
            await tap(pQ, f"[data-seg='{seg}']")
            await pQ.wait_for_timeout(120)
            pause_ok.append(await pQ.evaluate(IN_VIEW, "#pause_btn") is True)
        check("PNL11 Pause is on screen from every segment", all(pause_ok), str(pause_ok))

        views = await pQ.evaluate(
            "() => [...document.querySelectorAll('[data-view]')]"
            ".filter(v => !v.hidden).map(v => v.dataset.view)")
        check("PNL12 a segment shows exactly one view", views == ["sites"], str(views))
        check("PNL13 ...and the pre-grant Allow is there, so a site can be "
              "allowed WITHOUT waiting to be refused first",
              await pQ.evaluate(IN_VIEW, "#pre_grant") is True)
        await pQ.close()

        # CONTROL: the panel opens on Chat, not on whatever was last poked.
        # Safe as a control because each file:// page gets its own opaque
        # origin, so pQ's "sites" above cannot leak into here -- measured, not
        # assumed.
        pR, _ = await panel("")
        # PNL14 and PNL15 control EACH OTHER rather than the old layout,
        # which has no view to default to: without PNL15 a panel hard-wired to
        # Chat passes PNL14, and without PNL14 one that restores anything
        # passes PNL15.
        check("PNL14 the panel opens on Chat — the conversation is "
              "the product, and the layout has to say so",
              await attr(pR, "[data-seg='chat']", "aria-selected") == "true"
              and await pR.locator("#view_chat").is_visible())

        # ...but a reader who chose Activity gets Activity back. A side panel
        # is reopened dozens of times a day, and a view that resets every time
        # is a tap every time (keyline layout law 9, product dial).
        await tap(pR, "[data-seg='activity']")
        await pR.wait_for_timeout(150)
        await pR.reload()
        await pR.wait_for_timeout(450)
        check("PNL15 the chosen view survives reopening the panel",
              await attr(pR, "[data-seg='activity']", "aria-selected") == "true",
              await pR.evaluate("() => { try { return localStorage.getItem('cb_view'); } catch (e) { return 'n/a'; } }"))
        await pR.close()

        # ---- a non-blocking notice is not a banner -------------------------
        # Keyline patterns law 22: a banner is for a state that blocks the
        # whole screen. Trusted input being refused on one tab does not.
        pB, _ = await panel(BLOCKED)
        pinned_ids = await pB.evaluate(
            "() => document.querySelector('.pinned')"
            " ? [...document.querySelectorAll('.pinned [id]')].map(e => e.id)"
            " : ['<no pinned band>']")
        check("PNL16 a non-blocking notice is NOT pinned over the work",
              "dbg_block" not in pinned_ids, str(pinned_ids))
        check("PNL17 ...it is marked on the segment that holds it, so it is "
              "not merely hidden",
              await pB.locator("#seg_act_dot").is_visible()
              and "is-warn" in (await attr(pB, "#seg_act_dot", "class") or ""))
        await tap(pB, "[data-seg='activity']")
        await pB.wait_for_timeout(150)
        check("PNL18 ...and one tap puts it on screen in full",
              await pB.evaluate(IN_VIEW, "#dbg_text") is True)
        await pB.close()

        # CONTROL: no notice, no mark. Without it "always warn" passes PNL17.
        pC, _ = await panel("")
        check("PNL19 CONTROL: nothing blocked, so no mark on Activity",
              await pC.locator("#seg_act_dot").is_hidden())
        await pC.close()

        # ---- setup ---------------------------------------------------------
        # A panel with no token cannot send anything. Opening on a chat box
        # that silently fails is worse than opening on the one field that
        # fixes it; `$("settings").open = true` is the line that does it and
        # the <details> is kept so that line still works.
        pS = await b.new_page(viewport={"width": 400, "height": 820})
        await pS.add_init_script(STUB + """
          (function () { const base = window.chrome.runtime.sendMessage;
            window.chrome.runtime.sendMessage = async (m) =>
              (m && m.kind === "get_status")
                ? { status: { connected: false, last_error: "", since: 0 } }
                : base(m); })();""")
        await pS.goto((ROOT / "extension" / "panel.html").as_uri())
        await pS.wait_for_timeout(400)
        check("PNL20 with no token the panel opens on Setup, with the token "
              "field on screen",
              await pS.evaluate(IN_VIEW, "#token") is True
              and await pS.locator("#view_chat").is_hidden())
        await pS.keyboard.press("Escape")
        await pS.wait_for_timeout(200)
        check("PNL21 ...Escape closes it and hands the panel back",
              await pS.locator("#view_chat").is_visible()
              and await pS.locator("#token").is_hidden())
        await pS.close()

        # CONTROL: a configured panel does NOT open on Setup. Without this,
        # "always open Setup" satisfies PNL22 and buries the product.
        pT, _ = await panel("")
        check("PNL22 CONTROL: with a token stored, setup is NOT on screen — "
              "without this, 'always open Setup' satisfies PNL20 and buries "
              "the product behind its own settings",
              await pT.locator("#token").is_hidden())
        await pT.close()

        # ---- the chat LIST --------------------------------------------------
        # Until now the panel held ONE conversation in one storage slot, so
        # "where did my history go" had no answer and no list to look in. The
        # archive is the worker's; this document renders it. The claim that
        # matters most is NOT that the list renders -- it is that a chat which
        # CANNOT be resumed says so, because the whole value of a session id
        # is the difference between the agent remembering a conversation and
        # merely being shown one.
        CHATS = ("window.__storage.bridge_chat_cur = 'c2';"
                 "window.__storage.bridge_chats = ["
                 "{id:'c1', session_id:null, title:'oldest, pre-sessions',"
                 " started:Date.now()-864e5, last:Date.now()-864e5, msgs:[], legacy:true},"
                 "{id:'c2', session_id:'sid-bb', title:'newest and current',"
                 " started:Date.now()-7200e3, last:Date.now()-120e3, msgs:[]},"
                 "{id:'c3', session_id:'sid-cc', title:'middle one',"
                 " started:Date.now()-3600e3, last:Date.now()-3600e3, msgs:[]}];")
        pL, eL = await panel(CHATS)
        check("CL1 CONTROL: with the picker shut the conversation is on screen "
              "and the list is not — the list REPLACES it, so a bug that left "
              "both visible would look fine in a screenshot of either",
              await pL.locator("#chat_list").is_hidden()
              and not await pL.locator("#chat_scroll").is_hidden())
        check("CL2 the header names the CURRENT conversation, not the newest "
              "or the first",
              await text(pL, "#chat_name") == "newest and current",
              str(await text(pL, "#chat_name")))
        await tap(pL, "#chat_pick")
        await pL.wait_for_timeout(200)
        rows = pL.locator("#chat_list li")
        check("CL3 every stored conversation is listed", await rows.count() == 3,
              str(await rows.count()))
        titles = [t.strip().split("\n")[0] for t in await rows_text(rows)]
        # Indexed only after a length test: with no rows this is the empty
        # list, and `titles[0]` would raise and take CL5-CL10 down with it.
        check("CL4 most recently spoken-in first, which is the order you look "
              "for one in",
              len(titles) == 3 and titles[0] == "newest and current"
              and titles[-1] == "oldest, pre-sessions", str(titles))
        # THE ONE CLAIM THAT MUST NOT BE WRONG.
        legacy = [t for t in await rows_text(rows) if "pre-sessions" in t]
        check("CL5 a conversation with no session id is marked as unresumable "
              "— it predates persisted sessions, so opening it can show the "
              "text and can NOT give the agent back its memory of it",
              bool(legacy) and "cannot resume" in legacy[0], str(legacy))
        live = [t for t in await rows_text(rows) if "middle one" in t]
        # NOT A CONTROL, and labelling it one would be wrong: it FAILS in the
        # ablated arm, because with no rows at all there is nothing to be
        # unmarked. CL5 and CL6 are a MUTUALLY-CONTROLLING PAIR instead --
        # marking every row passes CL5 and fails this; marking none passes
        # this and fails CL5. Neither alone says anything. Same shape as
        # PNL14/PNL15, and for the same reason: the pre-change panel has no
        # list, so no cross-arm control over its rows can exist.
        check("CL6 a conversation that CAN be resumed carries no such mark",
              bool(live) and "cannot resume" not in live[0], str(live))
        # Driven, not read off the markup: the defect that matters is a row
        # that looks right and is wired to nothing.
        if await rows.count() > 2:
            await rows.nth(2).click()
        await pL.wait_for_timeout(200)
        opens = await pL.evaluate(
            "() => (window.__sent || []).filter(m => m.kind === 'open_chat')")
        check("CL7 clicking a row asks the WORKER to open that conversation — "
              "the panel never switches the agent itself",
              len(opens) == 1 and opens[0].get("id") == "c1", str(opens))
        await pL.close()

        pN, _ = await panel(CHATS)
        await tap(pN, "#chat_new")
        await pN.wait_for_timeout(200)
        news = await pN.evaluate(
            "() => (window.__sent || []).filter(m => m.kind === 'new_chat').length")
        check("CL8 New starts a fresh conversation through the worker", news == 1,
              f"sent={news}")
        await pN.close()

        pD, _ = await panel(CHATS)
        await tap(pD, "#chat_pick")
        await pD.wait_for_timeout(200)
        await tap(pD, "#chat_list li .x")
        await pD.wait_for_timeout(200)
        dels = await pD.evaluate(
            "() => (window.__sent || []).filter(m => m.kind === 'delete_chat')")
        also_opened = await pD.evaluate(
            "() => (window.__sent || []).filter(m => m.kind === 'open_chat').length")
        check("CL9 the delete control deletes and does NOT also open the row it "
              "sits on — the click must not reach the row behind it",
              len(dels) == 1 and also_opened == 0,
              f"del={dels} opened={also_opened}")
        await pD.close()

        # A TITLE IS TEXT THE AGENT READ OFF A PAGE, carried into a document
        # with extension privileges. Same rule and same reason as PN25.
        XSS = ("window.__storage.bridge_chat_cur = 'x1';"
               "window.__storage.bridge_chats = [{id:'x1', session_id:'s',"
               " title:'<img src=x onerror=\"window.__XSS2=1\">pwn',"
               " started:Date.now(), last:Date.now(), msgs:[]}];")
        pX, _ = await panel(XSS)
        await tap(pX, "#chat_pick")
        await pX.wait_for_timeout(250)
        xss2 = await pX.evaluate("() => window.__XSS2 === 1")
        imgs2 = await pX.evaluate(
            "() => document.querySelectorAll('#chat_list img, #chat_name img').length")
        check("CL10 a conversation title goes in as textContent — a title is "
              "page text the agent read, and this document is privileged",
              xss2 is False and imgs2 == 0, f"xss={xss2} imgs={imgs2}")
        await pX.close()

        await b.close()

    print(f"\n{TOTAL[0] - len(fails)}/{TOTAL[0]} panel checks passed."
          + (f"  FAILED: {', '.join(fails)}" if fails else ""))
    return 1 if fails else 0

sys.exit(asyncio.run(main()))
