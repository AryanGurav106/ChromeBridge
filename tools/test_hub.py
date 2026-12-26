"""The bridge HUB — several clients on one browser, and who owns which tab.

WHY THIS SUITE EXISTS
---------------------
Until now the bridge held ONE client and evicted any second one with close code
1000. That is correct for the EXTENSION (MV3 respawns service workers
constantly and the prior socket is a zombie) and it is the bug for everything
else: a second Claude Code session, or a panel-driven agent, got its socket
closed under it and every tool it offered failed somewhere far from the cause.

Three things can go wrong and only one is visible by reading:

  - TWO CONTROLLERS EVICT EACH OTHER. The loser keeps a socket it believes is
    live. H1 is the whole feature in one check, and it fails the moment the
    role branch is removed.
  - AN ANSWER GOES TO THE WRONG CONTROLLER. The hub allocates its own id
    toward the extension and maps back; forwarding the controller's id instead
    would work right up until two controllers collided on one. H2/H3.
  - ONE CLIENT DRIVES ANOTHER'S TAB. #39 records six parallel agents
    corrupting each other's tab groups badly enough that an eval was thrown
    away. Every op takes a `tabId` and nothing checked who created it. H7-H12.

WHAT IS REAL HERE AND WHAT IS FAKED
-----------------------------------
The sockets are REAL: a real ExtensionBridge on a real ephemeral port, real
websocket clients, real handshakes, real close codes. That matters because the
role branch, the close codes and the welcome frame are protocol, and a stub
would simply agree with whatever this file assumed (#19's "test stubs that
share your assumptions test nothing").

The EXTENSION is faked — a websocket client that speaks the extension's
handshake and answers ops from a scripted table. Nothing here needs Chrome:
every property under test is in the hub's routing and bookkeeping, and the
extension's own wire shape is deliberately UNCHANGED by this work, which H14
pins.

Run:  python tools/test_hub.py
"""

import asyncio
import json
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from websockets.asyncio.client import connect as ws_connect   # noqa: E402

from core.bridge.attach import attach_bridge                   # noqa: E402
from core.bridge.hub_client import HubAttachRefused, HubClient  # noqa: E402
from core.bridge.server import (                               # noqa: E402
    CLOSE_BAD_ROLE,
    PROTOCOL_VERSION,
    ROLE_CONTROLLER,
    ExtensionBridge,
)

TOKEN = "hub-suite-token"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  - {detail}" if detail else ""))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class FakeExtension:
    """Speaks the extension's half of the wire. Its frames are the SHIPPED
    shape, with no `role` field at all — which is what makes H14 a real test of
    the no-protocol-bump claim rather than a restatement of it."""

    def __init__(self, port, handler=None):
        self.port = port
        self.ws = None
        self.task = None
        self.seen = []
        self.handler = handler or (lambda op, params: {"ok": True, "result": {"echo": op}})

    async def start(self):
        self.ws = await ws_connect(f"ws://127.0.0.1:{self.port}")
        await self.ws.send(json.dumps({
            "hello": TOKEN, "protocol": PROTOCOL_VERSION,
            "client": "chromebridge-extension", "version": "test",
        }))
        await asyncio.wait_for(self.ws.recv(), timeout=5)   # welcome
        self.task = asyncio.create_task(self._loop())
        return self

    async def _loop(self):
        try:
            async for raw in self.ws:
                m = json.loads(raw)
                if not m.get("op"):
                    continue
                self.seen.append(m)
                if m["op"] == "ping":
                    await self.ws.send(json.dumps({"id": m["id"], "ok": True, "result": {}}))
                    continue
                out = self.handler(m["op"], m.get("params") or {})
                if out is None:
                    continue                      # deliberately never answer
                await self.ws.send(json.dumps({"id": m["id"], **out}))
        except Exception:
            pass

    async def emit(self, payload):
        await self.ws.send(json.dumps(payload))

    async def stop(self):
        if self.task:
            self.task.cancel()
        try: await self.ws.close()
        except Exception: pass


class RawClient:
    """A websocket peer we drive by hand.

    Needed for two properties HubClient structurally cannot test. It guards its
    own calls — it will not send an op while it believes the extension is away,
    and it allocates its own ids — so a suite that only drives HubClient
    measures the CLIENT's guards and never reaches the HUB's. Both were found
    vacuous exactly that way: the id check passed with the mapping ablated
    (both ids are 32-hex, so "looks like a uuid" distinguishes nothing), and
    the extension-absent check passed with the hub's answer ablated.
    """

    def __init__(self, port):
        self.port = port
        self.ws = None

    async def hello(self, **extra):
        self.ws = await ws_connect(f"ws://127.0.0.1:{self.port}")
        frame = {"hello": TOKEN, "protocol": PROTOCOL_VERSION,
                 "client": "raw", "version": "test"}
        frame.update(extra)
        await self.ws.send(json.dumps(frame))
        return self

    async def send(self, **frame):
        await self.ws.send(json.dumps(frame))

    async def recv(self, timeout=5):
        return json.loads(await asyncio.wait_for(self.ws.recv(), timeout=timeout))

    async def recv_id(self, want, timeout=5):
        """Next frame carrying this id, skipping pushed events."""
        while True:
            m = await self.recv(timeout=timeout)
            if m.get("id") == want:
                return m

    async def closed_code(self, timeout=5):
        try:
            while True:
                await asyncio.wait_for(self.ws.recv(), timeout=timeout)
        except Exception:
            pass
        return self.ws.close_code

    async def stop(self):
        try: await self.ws.close()
        except Exception: pass


async def attempt(coro):
    """Run it and report rather than crash. An ablation arm that takes the
    whole suite down reports nothing about the checks after it."""
    try:
        return True, await coro
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


async def hub_on(port, **kw):
    b = ExtensionBridge(host="127.0.0.1", port=port, token=TOKEN, **kw)
    await b.start(span=1)
    return b


async def controller(port, name="ctl"):
    c = HubClient(host="127.0.0.1", port=port, token=TOKEN, client_name=name)
    await c.connect()
    return c


# ---------------------------------------------------------------------------
async def main():
    print("\nBridge hub\n" + "-" * 70)

    # == H1: TWO CONTROLLERS COEXIST ========================================
    # The feature, in one check. Pre-change there was no role branch at all, so
    # the second authenticated socket hit newer-wins and evicted the first.
    port = free_port()
    hub = await hub_on(port)
    ext = await FakeExtension(port).start()
    a = await controller(port, "A")
    b = await controller(port, "B")
    await asyncio.sleep(0.1)
    check("H1 two controllers are BOTH attached (no newer-wins eviction)",
          a.connected and b.connected and len(hub._controllers) == 2,
          f"a={a.connected} b={b.connected} n={len(hub._controllers)}")

    # == H2/H3: ROUTING =====================================================
    # Each controller's answer must come back to IT. The ids are the hub's own,
    # so a controller's id never reaches the extension and two controllers
    # cannot collide on one.
    oka, ra = await attempt(a.call("echo_a", v=1))
    okb, rb = await attempt(b.call("echo_b", v=2))
    check("H2 a controller's answer returns to that controller",
          oka and okb and ra == {"echo": "echo_a"} and rb == {"echo": "echo_b"},
          f"{ra} / {rb}")

    # H3 drives a RAW controller so the id it sent is KNOWN. Asserting the
    # extension-visible id merely "looks like a uuid" passed with the mapping
    # ablated, because a controller's own id is a uuid too — the only property
    # that distinguishes the arms is that the two ids DIFFER.
    raw = await RawClient(port).hello(role=ROLE_CONTROLLER)
    await raw.recv()                                   # welcome
    before = len(ext.seen)
    await raw.send(id="CONTROLLER-CHOSEN-ID", op="echo_raw", params={})
    answer = await raw.recv_id("CONTROLLER-CHOSEN-ID")
    fwd = ext.seen[before:]
    check("H3 the hub allocates its OWN id toward the extension",
          len(fwd) == 1 and fwd[0]["id"] != "CONTROLLER-CHOSEN-ID",
          f"extension saw id={fwd[0]['id'] if fwd else '<none>'}")
    check("H3b CONTROL the controller still gets ITS id back",
          answer.get("id") == "CONTROLLER-CHOSEN-ID" and answer.get("ok") is True,
          json.dumps(answer)[:90])
    await raw.stop()

    # == H4 CONTROL: the hub's own path is unchanged ========================
    # Without this, "break the single-client path" would pass everything above.
    own = await hub.call("echo_hub")
    check("H4 CONTROL the hub's own call still works alongside controllers",
          own == {"echo": "echo_hub"}, str(own))

    # == H16: events reach every controller =================================
    got_a, got_b = [], []
    a.set_event_handler(lambda m: got_a.append(m) or asyncio.sleep(0))
    b.set_event_handler(lambda m: got_b.append(m) or asyncio.sleep(0))
    await ext.emit({"event": "user_note", "text": "hi"})
    await asyncio.sleep(0.2)
    check("H16 an unsolicited event is broadcast to every controller",
          len(got_a) == 1 and len(got_b) == 1,
          f"a={len(got_a)} b={len(got_b)}")

    await a.stop(); await b.stop(); await ext.stop(); await hub.stop()

    # == H5: the extension is absent ========================================
    # The controller must be TOLD, immediately, not left to time out.
    port = free_port()
    hub = await hub_on(port)
    c = await controller(port)
    check("H5 with no extension, a controller reports itself not connected",
          not c.connected)
    ok, told = await attempt(c.call("read_page"))
    check("H5b the client-side refusal names the extension",
          not ok and "extension is not connected" in told, told[:70])

    # H5c reaches the HUB's answer, which H5b cannot: HubClient refuses before
    # sending, so with the hub's branch ablated H5/H5b both still passed. The
    # hub's branch is not redundant — a controller can legitimately send in the
    # window between the extension dropping and bridge_state arriving — and a
    # raw frame is the only way to put a request into that window on purpose.
    raw = await RawClient(port).hello(role=ROLE_CONTROLLER)
    await raw.recv()
    await raw.send(id="orphan-1", op="read_page", params={})
    ok2, ans = await attempt(raw.recv_id("orphan-1", timeout=3))
    check("H5c the HUB answers an op it cannot forward, rather than dropping it",
          ok2 and ans.get("ok") is False
          and "extension is not connected" in str(ans.get("error")),
          (str(ans) if ok2 else ans)[:90])
    await raw.stop(); await c.stop(); await hub.stop()

    # == H6: the extension drops mid-flight =================================
    port = free_port()
    hub = await hub_on(port)
    ext = await FakeExtension(port, handler=lambda op, p: None).start()  # never answers
    c = await controller(port)
    await asyncio.sleep(0.1)
    task = asyncio.create_task(c.call("slow_op", request_timeout=10))
    await asyncio.sleep(0.2)
    await ext.stop()
    try:
        await asyncio.wait_for(task, timeout=5)
        outcome = "returned"
    except Exception as e:
        outcome = f"{type(e).__name__}: {e}"
    check("H6 an extension disconnect fails a controller's in-flight request",
          "disconnected" in outcome, outcome[:80])
    await c.stop(); await hub.stop()

    # == H22: a timed-out controller releases its route ====================
    # Both halves of a contract. The hub holds a route until the answer comes
    # back, so a controller that gives up locally must SAY so or the entry
    # lives until it disconnects — one leak per timeout on a long-lived
    # session. The number is the caller's own timeout, never one chosen here.
    port = free_port()
    hub = await hub_on(port)
    ext = await FakeExtension(port, handler=lambda op, p: None).start()  # never answers
    c = await controller(port)
    await asyncio.sleep(0.1)
    await attempt(c.call("never_answered", request_timeout=0.4))
    await asyncio.sleep(0.3)
    check("H22 a controller that times out releases the hub's route",
          len(hub._routed) == 0, f"routed={len(hub._routed)}")
    await c.stop(); await ext.stop(); await hub.stop()

    # == TAB OWNERSHIP ======================================================
    # The hub learns the owner from the op's own RESULT: it routed the request
    # so it knows who asked, and the extension said which tab appeared. A
    # declaration, not a guess.
    def tab_handler(op, params):
        if op == "tabs_create":
            return {"ok": True, "result": {"tabId": 101, "groupId": 7}}
        if op == "tabs_context":
            return {"ok": True, "result": {"groupId": 7, "tabIds": [101, 999],
                                           "tabs": [{"id": 101, "url": "a"},
                                                    {"id": 999, "url": "b"}]}}
        return {"ok": True, "result": {"echo": op, "tabId": params.get("tabId")}}

    port = free_port()
    hub = await hub_on(port)
    ext = await FakeExtension(port, handler=tab_handler).start()
    a = await controller(port, "session-A")
    b = await controller(port, "session-B")
    await asyncio.sleep(0.1)

    await a.call("tabs_create")
    ok, refused = await attempt(b.call("navigate", tabId=101, url="https://example.com"))
    refused = "" if ok else refused
    check("H7 one client may NOT drive another's tab",
          "belongs to another ChromeBridge session" in refused, refused[:80])
    check("H7b the refusal is not mistakable for a permission refusal",
          "NOT a site-permission refusal" in refused and "tabs_create_mcp" in refused,
          refused[:110])

    ok, own = await attempt(a.call("navigate", tabId=101, url="https://example.com"))
    check("H9 CONTROL the OWNER may act on its own tab",
          ok and own.get("tabId") == 101, str(own)[:70])

    ok, free = await attempt(b.call("navigate", tabId=999, url="https://example.com"))
    check("H8 CONTROL an UNOWNED tab stays usable by anyone",
          ok and free.get("tabId") == 999,
          "the user's own tabs and pre-existing group tabs land here")

    ok, ctx_b = await attempt(b.call("tabs_context"))
    marked = {t["id"]: t.get("other_session") for t in ctx_b["tabs"]} if ok else ctx_b
    check("H11 tabs_context is annotated, never refused",
          marked == {101: True, 999: None}, str(marked))

    # H10: rule 4 — a disconnected client's tabs become unowned. A dead session
    # must not leave tabs locked for the life of the browser, and nothing can
    # be corrupted by a client that no longer exists.
    await a.stop()
    await asyncio.sleep(0.2)
    ok, now_free = await attempt(b.call("navigate", tabId=101, url="https://example.com"))
    check("H10 a disconnected client's tabs become UNOWNED",
          ok and now_free.get("tabId") == 101, str(now_free)[:80])

    # H20: closing a tab clears its owner.
    await b.call("tabs_create")
    await attempt(b.call("tabs_close", tabId=101))
    check("H20 closing a tab clears its ownership record",
          101 not in hub._tab_owner, str(hub._tab_owner))

    await b.stop(); await ext.stop(); await hub.stop()

    # == H12 CONTROL: a single client sees byte-identical output ============
    # The annotation must not appear when there is nobody to be annotated
    # about, or every existing single-session listing changes shape.
    port = free_port()
    hub = await hub_on(port)
    ext = await FakeExtension(port, handler=tab_handler).start()
    await asyncio.sleep(0.05)
    await hub.call("tabs_create")
    solo = await hub.call("tabs_context")
    check("H12 CONTROL with one client, tabs_context carries no annotation",
          all("other_session" not in t for t in solo["tabs"]), json.dumps(solo["tabs"]))
    await ext.stop(); await hub.stop()

    # == H13/H14/H15: the handshake =========================================
    port = free_port()
    hub = await hub_on(port)

    bad = await RawClient(port).hello(role="executor-2")
    code = await bad.closed_code()
    check("H13 an UNKNOWN role is refused rather than defaulted",
          code == CLOSE_BAD_ROLE, f"close={code}")

    # The no-protocol-bump claim, made testable: the SHIPPED extension sends no
    # `role` at all. If absent did not mean extension, every user would need a
    # hand-reload — and #17 records that a stale extension is the normal case.
    noroles = await RawClient(port).hello()
    w = await noroles.recv()
    check("H14 CONTROL a hello with NO role still connects as the extension",
          w.get("welcome") is True and hub.connected, json.dumps(w)[:80])
    await noroles.stop()
    await asyncio.sleep(0.1)

    try:
        await HubClient(host="127.0.0.1", port=port, token="wrong").connect()
        tok = "accepted"
    except HubAttachRefused as e:
        tok = str(e)
    check("H15 a controller with the WRONG token is refused",
          tok != "accepted", tok[:70])
    await hub.stop()

    # == H17/H18/H19: attach_bridge, the election ===========================
    # The port IS the election: first to bind is the hub, everyone else joins.
    # That is what closes the 8766 trap — a second mcp_server.py no longer
    # binds a port of its own, so the extension's sweep stopping at the first
    # answer becomes correct rather than a hazard.
    port = free_port()
    first = await attach_bridge(host="127.0.0.1", port=port, token=TOKEN, span=1)
    check("H18 attach_bridge BINDS when the port is free", first.is_hub is True)
    second = await attach_bridge(host="127.0.0.1", port=port, token=TOKEN, span=1)
    check("H18b attach_bridge JOINS when the port is a hub",
          second.is_hub is False and second.port == port,
          f"is_hub={second.is_hub} port={second.port}")

    ext = await FakeExtension(port).start()
    await asyncio.sleep(0.15)
    r = await second.call("echo_through_hub")
    check("H17 a controller from attach_bridge drives the extension end to end",
          r == {"echo": "echo_through_hub"}, str(r))
    await ext.stop(); await second.stop(); await first.stop()

    # H19: a port held by something that is NOT a hub must be WALKED PAST, not
    # treated as a refusal. This is the reason the span survives the change.
    blocker = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    bport = blocker.sockets[0].getsockname()[1]
    walked = await attach_bridge(host="127.0.0.1", port=bport, token=TOKEN, span=2)
    check("H19 CONTROL a non-ChromeBridge listener is walked past, not joined",
          walked.is_hub is True and walked.port == bport + 1,
          f"is_hub={walked.is_hub} port={walked.port} (blocked {bport})")
    await walked.stop()
    blocker.close()

    # == H21: the hub exiting tells its controllers ========================
    # #6.3 of the design: the re-attach is deliberately NOT built, so the bar
    # is that the degradation is TODAY's behaviour plus an honest message.
    port = free_port()
    hub = await hub_on(port)
    ext = await FakeExtension(port).start()
    c = await controller(port)
    await asyncio.sleep(0.1)
    await hub.stop()
    await asyncio.sleep(0.3)
    try:
        await c.call("anything")
        said = "no error"
    except Exception as e:
        said = str(e)
    check("H21 a controller whose hub exited is told, not left hanging",
          "hub" in said.lower() and not c.connected, said[:80])
    await c.stop(); await ext.stop()

    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} hub checks passed.")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
