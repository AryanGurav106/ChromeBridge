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
        check("PN2 the Steer card exists", await pg.locator("details[data-fold='steer']").count() == 1)
        check("PN3 composer + send button are present",
              await pg.locator("#steer_text").count() == 1 and await pg.locator("#steer_send").count() == 1)
        check("PN4 the limit is stated up front, not hidden",
              "next browser action" in (await pg.locator("#steer_when").text_content()))
        check("PN5 the note list starts hidden", await pg.locator("#steer_list").is_hidden())
        check("PN6 Clear is hidden while there is nothing to clear",
              await pg.locator("#clear_steer").is_hidden())

        # open the card and send one
        await pg.locator("details[data-fold='steer'] summary").click()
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
        async def fresh(seed):
            p2 = await b.new_page()
            errs = []
            p2.on("pageerror", lambda e: errs.append(str(e)))
            await p2.add_init_script(STUB + seed)
            await p2.goto((ROOT / "extension" / "panel.html").as_uri())
            await p2.wait_for_timeout(350)
            return p2, errs

        RECENT = ('window.__storage.bridge_last_action = '
                  '{op:"fill_form", tab_title:"t", tab_url:"https://e.test/x", ts: Date.now()-3000};')
        OLD = ('window.__storage.bridge_last_action = '
               '{op:"fill_form", tab_title:"t", tab_url:"https://e.test/x", ts: Date.now()-600000};')

        p2, e2 = await fresh(RECENT)
        check("PN16 the overlay switch defaults ON when nothing is stored",
              await p2.locator("#overlay_on").get_attribute("aria-checked") == "true")
        check("PN17 a recent action lights the live dot",
              await p2.locator("#live_dot").is_visible())
        await p2.click("#overlay_on")
        await p2.wait_for_timeout(150)
        stored = await p2.evaluate("() => window.__storage.bridge_overlay")
        check("PN18 turning it off writes bridge_overlay=false, which is what the worker reads",
              stored is False and
              await p2.locator("#overlay_on").get_attribute("aria-checked") == "false",
              f"stored={stored!r}")
        check("PN19 no page errors on the seeded panel", not e2, "; ".join(e2[:2]))
        await p2.close()

        # CONTROL. Without this, "always show the dot" and "always default ON"
        # would both satisfy the three checks above and mean nothing.
        p3, _ = await fresh(OLD + "window.__storage.bridge_overlay = false;")
        check("PN20 CONTROL: a 10-minute-old action does NOT light the live dot",
              await p3.locator("#live_dot").is_hidden())
        check("PN21 CONTROL: a stored false is reflected, so the switch is not painted ON blindly",
              await p3.locator("#overlay_on").get_attribute("aria-checked") == "false")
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

        await b.close()

    print(f"\n{TOTAL[0] - len(fails)}/{TOTAL[0]} panel checks passed."
          + (f"  FAILED: {', '.join(fails)}" if fails else ""))
    return 1 if fails else 0

sys.exit(asyncio.run(main()))
