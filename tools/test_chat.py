"""The PANEL CHAT — the spawn shape, the child supervisor, and the home tab.

WHY THIS SUITE EXISTS
---------------------
Three things can go wrong here and only one of them is visible by reading.

  - THE SPAWN SHAPE IS THE SECURITY SURFACE. `--tools ""` is what keeps the
    escalation to the one the user agreed to: a panel chat moves the bar for
    STARTING a browser run from "has terminal access" to "can reach the browser
    window". Handing that same chat a shell would move it to arbitrary code
    execution, which is a different sentence nobody agreed to. And
    `--strict-mcp-config` is what stops the child picking up this repo's own
    `.mcp.json` and starting a SECOND chromebridge on 8766 -- #17's "a live
    bridge nobody talks to", arriving by the back door. CH1-CH6.

  - A `tabId`-LESS OP LANDS ON THE USER'S ACTIVE TAB. `_tab_param` returns None,
    `_ownership_refusal` returns None, and the op proceeds. A terminal user is
    sitting there watching; a panel-chat user may be reading something else.
    CH10-CH14, and CH11/CH12 are the controls that single-client semantics did
    NOT change -- CLAUDE.md #46 is explicit that outside a batch a missing
    tabId still means the user's active tab.

  - THE CHILD GOES SILENT AND THE PANEL SPINS FOREVER. A channel that cannot
    report its own silence is indistinguishable from a broken one (#69).
    CH20-CH24.

WHAT IS REAL HERE AND WHAT IS FAKED
-----------------------------------
The CHILD PROCESS is real: a real subprocess, real pipes, the real
`ChatSession` reader parsing real stream-json. It is a small Python script
rather than `claude`, because a suite that needs an API round trip is a suite
nobody runs -- but nothing about the frame handling is stubbed, which is what
#19's "test stubs that share your assumptions test nothing" is about.

`claude` ITSELF is never spawned. The spawn shape is asserted from
`build_child_argv`, which exists as a separate function for exactly that
reason: the flags are the security surface and a check that had to boot a real
agent to read them would be too slow to run.

Run:  python tools/test_chat.py
"""

import asyncio
import inspect
import json
import os
import re
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core.chat import session as chat   # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail else ""))


# ---------------------------------------------------------------------------
# a fake child: real pipes, real stream-json, no API
# ---------------------------------------------------------------------------
FAKE = textwrap.dedent('''
    import json, sys, os
    mode = os.environ.get("FAKE_MODE", "normal")
    sys.stdout.write(json.dumps({"type":"system","subtype":"init",
                                 "session_id":"fake-1"}) + "\\n")
    sys.stdout.flush()
    log = os.environ.get("FAKE_LOG")
    for line in sys.stdin:
        if not line.strip():
            continue
        # Record EVERY frame the parent wrote, so a check can assert what was
        # actually sent over stdin rather than what our own code believes it
        # sent. Off unless FAKE_LOG is set, so no existing mode changes.
        if log:
            with open(log, "a") as fh:
                fh.write(line)
        if mode == "hang":
            continue          # a turn that never finishes, so _busy stays set
        if mode == "toolfail":
            # What the child really sends back for a tool that failed: a USER
            # frame carrying a tool_result with is_error. Followed by a result
            # that reports a cost, because both land on the same turn.
            sys.stdout.write(json.dumps({"type":"user","message":{"content":[
                {"type":"tool_result","is_error":True,
                 "content":[{"type":"text","text":"Permission required: not allowed on https://x.test"}]}]}}) + "\\n")
            sys.stdout.write(json.dumps({"type":"user","message":{"content":[
                {"type":"tool_result","is_error":False,
                 "content":[{"type":"text","text":"a 40kb page listing nobody wants in the chat"}]}]}}) + "\\n")
            sys.stdout.write(json.dumps({"type":"result","result":"done",
                                         "is_error":False,
                                         "total_cost_usd":0.0275}) + "\\n")
            sys.stdout.flush()
            continue
        if mode == "die":
            sys.exit(3)
        if mode == "resultonly":
            sys.stdout.write(json.dumps({"type":"result","result":"only-the-result",
                                         "is_error":False}) + "\\n")
        elif mode == "error":
            sys.stdout.write(json.dumps({"type":"result","result":"it went wrong",
                                         "is_error":True}) + "\\n")
        else:
            sys.stdout.write(json.dumps({"type":"assistant","message":{"content":[
                {"type":"tool_use","name":"mcp__chromebridge__navigate",
                 "input":{"url":"https://example.com"}},
                {"type":"text","text":"the answer"}]}}) + "\\n")
            sys.stdout.write(json.dumps({"type":"result","result":"the answer",
                                         "is_error":False}) + "\\n")
        sys.stdout.flush()
''')


async def run_child(mode, prompts=("hello",)):
    """Drive a real ChatSession over real pipes. Returns the emitted events."""
    script = ROOT / "temp" / "_fake_chat_child.py"
    script.parent.mkdir(exist_ok=True)
    script.write_text(FAKE)
    got = []

    async def emit(ev):
        got.append(ev)

    env = dict(os.environ, FAKE_MODE=mode)
    s = chat.ChatSession([sys.executable, str(script)], str(ROOT), env, emit)
    await s.start()
    for p in prompts:
        await s.send(p)
        for _ in range(100):
            await asyncio.sleep(0.02)
            if any(e["kind"] == "done" for e in got):
                break
        if mode != "die":
            got_done = [e for e in got if e["kind"] == "done"]
            if not got_done:
                break
    await asyncio.sleep(0.05)
    await s.stop()
    return got, s


# ---------------------------------------------------------------------------
async def main():
    # ---- the spawn shape: the security surface ----------------------------
    cfg = chat.build_mcp_config("/py", "/repo/mcp_server.py", {"BRIDGE_PORT": "8765"})
    argv = chat.build_child_argv(cfg, "mcp__chromebridge__read_page")

    check("CH1 the child is spawned with --strict-mcp-config "
          "(without it an ambient .mcp.json starts a SECOND bridge on 8766)",
          "--strict-mcp-config" in argv)

    i = argv.index("--tools") if "--tools" in argv else -1
    check("CH2 the child gets NO built-in tools (--tools \"\"): no Bash, no Edit, "
          "no Read — the escalation stays the one the user agreed to",
          i >= 0 and argv[i + 1] == "")

    parsed = json.loads(cfg)
    srv = parsed.get("mcpServers", {})
    check("CH3 the injected config names exactly one server, THIS repo's mcp_server.py",
          list(srv) == ["chromebridge"]
          and srv["chromebridge"]["args"] == ["/repo/mcp_server.py"],
          str(list(srv)))

    check("CH4 CONTROL: the allowedTools list names only chromebridge tools",
          all(t.startswith("mcp__chromebridge__")
              for t in argv[argv.index("--allowedTools") + 1].split(",")))

    check("CH5 the server key in the config matches the allowedTools prefix "
          "(a mismatch silently allows nothing)",
          f"mcp__{list(srv)[0]}__" == "mcp__chromebridge__")

    # CH6 is checked LATER, against the real `_chat_start`, because the obvious
    # form of it here was VACUOUS: `env.get(KEY) is None or env[KEY] == "1"` is
    # satisfied by a fixture that never sets the key, which is this fixture.
    # Caught by reading it back rather than by it failing (PRINCIPLES 11).

    check("CH7 stream-json output REQUIRES --verbose (measured: the child refuses "
          "to start without it)",
          "--verbose" in argv)

    # REWRITTEN with the decision, not around it. This asserted
    # `--no-session-persistence`, which was right while nothing could read a
    # stored session back; the owner asked for resumable chats knowing the
    # consequence, so the flag is gone and the claim it encoded is false now.
    # Deleting the check instead would leave the REVERSAL unguarded, and a
    # privacy-relevant default that flips back by accident is exactly what a
    # check is for.
    #
    # BOTH HALVES, because persisting a conversation nothing can reopen is the
    # half-contract the deleted flag's own comment warned about (PRINCIPLES
    # 14): the child must be persisted AND `--resume` must be reachable.
    check("CH8 chats are PERSISTED, so a panel conversation can be resumed — "
          "and the reader exists, which is what makes writing it defensible",
          "--no-session-persistence" not in argv
          and "--resume" in chat.build_child_argv("{}", "a", resume="SID"))

    check("CH8b CONTROL: --resume is absent when no session was asked for, so "
          "an ordinary new chat starts clean rather than reopening whatever "
          "ran last",
          "--resume" not in argv)

    check("CH9 nobody is at a terminal, so anything that would prompt is denied "
          "rather than hanging the panel on 'Working…' for ever",
          "--permission-prompts" in argv
          and argv[argv.index("--permission-prompts") + 1] == "none")

    # ---- the home tab: the hazard the hub does NOT close -------------------
    # Imported here rather than at module scope: importing mcp_server reads the
    # environment for PANEL_CHAT, and these two arms need opposite answers.
    os.environ[chat.ENV_PANEL_CHAT] = "1"
    for m in [k for k in list(sys.modules) if k == "mcp_server"]:
        del sys.modules[m]
    import mcp_server as M   # noqa: E402

    check("CH10 PANEL_CHAT is read from the environment the hub sets",
          M.PANEL_CHAT is True)

    # ---- the batch pre-flight must not refuse a chat's own opener ----------
    # FOUND IN THE FIRST REAL USE, not by a fixture: the chat reported "the
    # batch form rejected opening tabs" and opened four tabs one call at a
    # time. `_will_have_tab` is true from step 0 in a panel chat, and it was
    # being folded into the UNKNOWN-argument check as well as the missing one
    # -- so `tabs_create_mcp`, which takes NO arguments, was refused for an
    # argument nobody passed.
    _preflight = [
        {"name": "tabs_create_mcp", "input": {}},
        {"name": "navigate", "input": {"url": "https://example.com"}},
        {"name": "read_page", "input": {}},
    ]
    out = await M.browser_batch.fn(_preflight) if hasattr(M.browser_batch, "fn") \
        else await M.browser_batch(_preflight)
    txt = "".join(getattr(c, "text", "") for c in out) if isinstance(out, list) else str(out)
    check("CH33 a panel chat's own opener survives the batch pre-flight — "
          "tabs_create_mcp takes no arguments, so a forced tabId made it an "
          "UNKNOWN one and every batch with a create was refused",
          "unexpected argument" not in txt, txt[:150])
    check("CH34 CONTROL a genuinely unknown argument is STILL refused, so the "
          "fix is not 'stop checking'",
          "unexpected argument" in "".join(
              getattr(c, "text", "") for c in (await (
                  M.browser_batch.fn if hasattr(M.browser_batch, "fn") else M.browser_batch)(
                  [{"name": "read_page", "input": {"nonsense": 1}}]))))

    M._HOME["tab"] = 4242
    M._HOME["lock"] = asyncio.Lock()
    seen = {}

    async def fake_tool(tabId: int = None, other: str = "x"):
        seen["tabId"] = tabId
        return "ok"

    homed = M._wrap_for_home_tab(fake_tool)
    await homed(tabId=None)
    check("CH11 a tabId-less op from a panel chat goes to the chat's OWN tab, "
          "not to whatever the user is reading",
          seen["tabId"] == 4242, str(seen))

    seen.clear()
    await homed(tabId=77)
    check("CH12 CONTROL: an explicit tabId is never overridden "
          "(#46's rule — it fills a blank, it does not make decisions)",
          seen["tabId"] == 77, str(seen))

    async def no_tab_tool(name: str = "x"):
        seen["called"] = True
        return "ok"

    seen.clear()
    try:
        await M._wrap_for_home_tab(no_tab_tool)()
        ch13 = seen.get("called") is True
    except TypeError as e:
        # This IS the failure, not an accident: filling a tabId into a tool
        # that has no such parameter turns a working call into an error.
        ch13, seen["err"] = False, str(e)
    check("CH13 a tool with no tabId parameter is not given one "
          "(asked of the SIGNATURE, never a list of tool names)",
          ch13, str(seen))

    # The control that decides whether this feature is safe to ship at all.
    M.PANEL_CHAT = False
    seen.clear()
    await M._wrap_for_home_tab(fake_tool)(tabId=None)
    check("CH14 CONTROL: OUTSIDE a panel chat a missing tabId still means the "
          "user's ACTIVE tab — single-client semantics are unchanged (#46)",
          seen["tabId"] is None, str(seen))
    M.PANEL_CHAT = True

    # ---- the guards against a chat spawning a chat -------------------------
    src = inspect.getsource(M._on_chat_message)
    check("CH15 the chat handler is guarded on PANEL_CHAT and on is_hub — the hub "
          "BROADCASTS events, so without both a chat child spawns a grandchild",
          "PANEL_CHAT" in src and "is_hub" in src)

    spawned = {"n": 0}

    class StubSession:
        alive = True
        busy = False

        async def send(self, text):
            return True

    async def never_start():
        spawned["n"] += 1
        # Stand in for a real session. Without this the handler, once the
        # guard is ablated, reaches `await sess.send()` on None and the whole
        # suite dies before CH16 can report -- which the ablation reads as
        # "this check does not protect anything".
        M._CHAT["session"] = StubSession()
        return None

    real_start, M._chat_start = M._chat_start, never_start
    real_state, M.STATE["bridge"] = M.STATE.get("bridge"), type(
        "B", (), {"is_hub": True, "connected": True})()
    await M._on_chat_message({"text": "hi"})
    check("CH16 a chat child never spawns a chat child "
          "(PANEL_CHAT is on, so this call must do nothing)",
          spawned["n"] == 0, str(spawned))

    M.PANEL_CHAT = False
    M.STATE["bridge"] = type("B", (), {"is_hub": False, "connected": True})()
    await M._on_chat_message({"text": "hi"})
    check("CH17 a CONTROLLER never spawns a chat child — only the hub owns one, "
          "or the user gets two agents answering one question",
          spawned["n"] == 0, str(spawned))
    M._chat_start, M.STATE["bridge"] = real_start, real_state
    M._CHAT["session"] = None
    M.PANEL_CHAT = True

    # ---- a REVIVED child must come back with its memory --------------------
    # The commonest way a child dies is not a crash: it is a /mcp reconnect,
    # which this workflow does constantly. The panel keeps showing the whole
    # transcript either way, so a child that comes back BLANK is a
    # conversation that looks continuous and has silently forgotten all of
    # it -- the same divergence between what is SHOWN and what is REMEMBERED
    # that the archive exists to close, arriving by the likeliest route.
    # Shipped without a guard, which is why it survived into the owner's
    # browser.
    seen = {}

    async def capture_start(resume=None):
        seen["resume"] = resume
        M._CHAT["session"] = StubSession()
        return None

    M.PANEL_CHAT = False
    real_start2, M._chat_start = M._chat_start, capture_start
    real_state2, M.STATE["bridge"] = M.STATE.get("bridge"), type(
        "B", (), {"is_hub": True, "connected": True})()
    M._CHAT["session"] = None
    await M._on_chat_message({"text": "hi", "session_id": "SID-7"})
    check("CH40 a message in a chat whose child has died RESUMES that chat's "
          "session instead of starting a blank agent",
          seen.get("resume") == "SID-7", str(seen))

    # CONTROL: without this, passing `--resume` unconditionally would satisfy
    # CH40 and make every brand-new chat reopen whatever ran last.
    seen.clear()
    M._CHAT["session"] = None
    await M._on_chat_message({"text": "hi"})
    check("CH41 CONTROL: a chat with no stored session starts clean",
          seen.get("resume") is None, str(seen))

    M._chat_start, M.STATE["bridge"] = real_start2, real_state2
    M._CHAT["session"] = None
    M.PANEL_CHAT = True

    # ---- the deadlock the live pass found ---------------------------------
    # `_on_extension_event` runs INSIDE the bridge's socket read loop, and that
    # loop is the only thing that reads the extension's replies. Awaiting a
    # `bridge.call` in here waits for a reply that can only arrive through the
    # loop now blocked on it. Measured live before this check existed: every
    # emitted line took the full 30s timeout and then arrived as "ignoring
    # unmatched message" -- WHILE THE PANEL STILL PAINTED, because the
    # extension had executed the op. A check that watched only the panel would
    # have called it working, which is why this one watches the CLOCK.
    slow = asyncio.Event()

    async def blocking_handler(_msg):
        await slow.wait()

    real_h, M._on_chat_message = M._on_chat_message, blocking_handler
    t0 = asyncio.get_event_loop().time()
    await M._on_extension_event({"event": "chat_msg", "text": "x"})
    dt = asyncio.get_event_loop().time() - t0
    slow.set()
    await asyncio.sleep(0.05)
    M._on_chat_message = real_h
    check("CH28 a chat message does NOT block the bridge's socket read loop "
          "(it deadlocks the reply it is waiting for)",
          dt < 0.2, f"returned in {dt*1000:.0f}ms")

    # CONTROL: the STEERING path must stay synchronous. It only appends to a
    # deque and must be on the queue before the tool result it rides on is
    # built -- making it a task too would be a race, not a fix.
    M._STEER.clear()
    await M._on_extension_event({"event": "user_note", "id": "n1", "text": "hi"})
    check("CH29 CONTROL: a STEERING note is still queued synchronously — it has "
          "to be there before the next tool result is assembled",
          len(M._STEER) == 1, str(list(M._STEER)))

    # ---- the wrapper order, which is load-bearing three ways ---------------
    msrc = Path(ROOT / "mcp_server.py").read_text()
    order = [msrc.index("_install_home_tab_wrappers()"),
             msrc.index("_install_recording_wrappers()"),
             msrc.index("_install_steering_wrappers()")]
    # The call sites, not the definitions: the definitions may sit anywhere.
    calls = [m.start() for m in re.finditer(
        r"^_install_(?:home_tab|recording|steering)_wrappers\(\)", msrc, re.M)]
    names = [re.match(r"^_install_(\w+?)_wrappers", msrc[c:]).group(1) for c in calls]
    check("CH18 home-tab fill is INNERMOST: the recorder and the steering banner "
          "both see the args the AGENT wrote, not the tab we defaulted",
          names == ["home_tab", "recording", "steering"], str(names))

    check("CH19 allowedTools is DERIVED from the registry, never restated — a "
          "list goes stale the first time a tool is added (#42, #16)",
          set(M._chat_allowed_tools().split(","))
          == {f"mcp__chromebridge__{n}" for n in M.mcp._tool_manager._tools})

    # ---- CH6, against the REAL spawn rather than a hand-built config ------
    # The first version of this read a config this file had just constructed,
    # which is a check that its own fixture was written correctly. What has to
    # be true is that `_chat_start` puts the flag in the env of the mcp_server
    # it actually launches.
    caught = {}

    class FakeSession:
        def __init__(self, argv, cwd, env, emit):
            caught.update(argv=argv, cwd=cwd, env=env)

        async def start(self):
            return None

        alive = True

    M.PANEL_CHAT = False
    real_cls, chat.ChatSession = chat.ChatSession, FakeSession
    try:
        await M._chat_start()
    finally:
        chat.ChatSession = real_cls
        M._CHAT["session"] = None
    inner = json.loads(caught["argv"][caught["argv"].index("--mcp-config") + 1])
    inner_env = inner["mcpServers"]["chromebridge"]["env"]
    check("CH6 the child's OWN mcp_server is told it is a panel chat, so it keeps "
          "its ops off the user's active tab",
          inner_env.get(chat.ENV_PANEL_CHAT) == "1", str(sorted(inner_env)))
    check("CH6b the child's mcp_server is given the hub's token, host and port, "
          "so it ATTACHES as a controller instead of binding a second bridge",
          inner_env.get("BRIDGE_TOKEN") and inner_env.get("BRIDGE_PORT"),
          str(sorted(inner_env)))
    check("CH6c the child's cwd holds no .mcp.json — --strict-mcp-config is not "
          "the only thing standing between us and a second bridge",
          os.path.isdir(caught["cwd"])
          and not os.path.exists(os.path.join(caught["cwd"], ".mcp.json")),
          caught["cwd"])
    chat.drop_workdir(M._CHAT.get("workdir"))
    M._CHAT["workdir"] = None
    M.PANEL_CHAT = True

    # ---- the child supervisor, over real pipes -----------------------------
    got, s = await run_child("normal")
    kinds = [e["kind"] for e in got]
    check("CH20 the agent's answer reaches the panel",
          any(e["kind"] == "assistant" and e["text"] == "the answer" for e in got),
          str(kinds))
    check("CH21 a tool call shows as progress, named and with its url, so a long "
          "browser task is visibly working rather than a spinner",
          any(e["kind"] == "tool" and e["text"] == "navigate https://example.com"
              for e in got), str([e for e in got if e["kind"] == "tool"]))
    check("CH22 the final `result` does NOT repeat text already said "
          "(it would read as the agent saying everything twice)",
          sum(1 for e in got if e["kind"] == "assistant") == 1, str(kinds))

    got, _ = await run_child("resultonly")
    check("CH23 CONTROL: a turn that said nothing but a result still shows it — "
          "suppressing the duplicate must not suppress the only answer",
          any(e["kind"] == "assistant" and e["text"] == "only-the-result"
              for e in got), str([e["kind"] for e in got]))

    got, _ = await run_child("error")
    check("CH24 a failed turn is reported as an error, not as an answer",
          any(e["kind"] == "error" for e in got), str([e["kind"] for e in got]))

    got, s = await run_child("die")
    check("CH25 a child that dies mid-answer SAYS so and ends the turn — a panel "
          "left on 'Working…' for ever is the silence this channel must not have",
          any(e["kind"] == "error" for e in got)
          and any(e["kind"] == "done" for e in got), str([e["kind"] for e in got]))
    # The fake child does `sys.exit(3)`, so the code is knowable and must be
    # SAID. Without this the exit code is computed and asserted by nothing --
    # the half-contract this codebase has deleted five times. Seen live: the
    # panel reported "exited mid-answer" and nothing else, because the child
    # wrote no stderr, so the one knowable fact went unreported.
    _died = [e for e in got if e["kind"] == "error"]
    check("CH35 ...and it says HOW it ended, because a clean exit, a crash and "
          "a kill are three different problems",
          bool(_died) and "exit code 3" in _died[-1]["text"],
          (_died[-1]["text"][:110] if _died else "no error event"))

    # ---- the hub-exit notice ----------------------------------------------
    # UNTESTED UNTIL NOW, which is how it went on naming the wrong recovery
    # after the recovery changed. It is emitted from `_lifespan`'s finally
    # block; no suite drives that, so the string drifted from the behaviour
    # with nothing to catch it. A user found it by ignoring the advice.
    import mcp_server as _ms

    _res = _ms._hub_exit_notice("28664e5c-aaaa-bbbb-cccc-000000000000")
    check("CH42 a resumable chat is told to send another message HERE, not to "
          "start a new one — the fix made one route keep the conversation and "
          "the other throw it away, and the notice named the thrower",
          "HERE" in _res and "picks up where it left off" in _res
          and "begin a fresh" not in _res, _res[:130])
    check("CH43 ...and it says what New does, because that is the button the "
          "old sentence sent people to",
          "New starts a blank" in _res, _res[-80:])
    _no = _ms._hub_exit_notice(None)
    # NOT a control -- it FAILS ablated, because the shipped sentence is
    # unconditional and so promises a resume to a chat that has none. It is the
    # half of the fix that stops "always say it resumes" being enough.
    check("CH44 a chat with no saved session is NOT promised a resume — the "
          "list already marks that row unresumable and two of our own "
          "surfaces must not disagree",
          "cannot be reopened" in _no and "picks up where it left off" not in _no,
          _no[:130])
    check("CH45 CONTROL: both say the same thing about WHY the chat ended, so "
          "the branch changes the recovery and not the diagnosis",
          "owned the browser exited" in _res and "owned the browser exited" in _no,
          f"{_res[:40]!r} / {_no[:40]!r}")

    # ---- serial by construction -------------------------------------------
    script = ROOT / "temp" / "_fake_chat_child.py"
    got2 = []

    async def emit2(ev):
        got2.append(ev)

    s2 = chat.ChatSession([sys.executable, str(script)], str(ROOT),
                          dict(os.environ, FAKE_MODE="normal"), emit2)
    await s2.start()
    first = await s2.send("one")
    second = await s2.send("two")
    # ---- a failed tool is said WHEN it fails, and the turn reports its cost
    gotF, _ = await run_child("toolfail")
    _terr = [e for e in gotF if e["kind"] == "tool_error"]
    _cost = [e for e in gotF if e["kind"] == "cost"]
    check("CH36 a tool that FAILED is reported as it happens, so a gate refusal "
          "mid-turn is readable before the turn ends",
          len(_terr) == 1 and "Permission required" in _terr[0]["text"],
          str([e["kind"] for e in gotF]))
    check("CH37 CONTROL a SUCCESSFUL tool result is NOT printed — it is the "
          "whole page listing, and it would drown the conversation",
          not any("40kb page listing" in str(e.get("text", "")) for e in gotF))
    check("CH38 the turn reports what it cost, because a panel chat is far "
          "easier to start than a terminal session",
          len(_cost) == 1 and abs(_cost[0]["turn_usd"] - 0.0275) < 1e-9
          and abs(_cost[0]["total_usd"] - 0.0275) < 1e-9,
          str(_cost))

    gotN, _ = await run_child("normal")
    check("CH39 CONTROL a turn that reports NO cost emits no cost line — a "
          "confident $0.00 that really means 'unknown' is the direction this "
          "codebase refuses everywhere else",
          not any(e["kind"] == "cost" for e in gotN),
          str([e["kind"] for e in gotN]))

    # ---- Stop: interrupt the turn, KEEP the conversation --------------------
    # Asserted from the frame the CHILD received, not from our return value.
    log = ROOT / "temp" / "chat_irq_log.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.unlink(missing_ok=True)
    gotI = []

    async def emitI(ev):
        gotI.append(ev)

    sI = chat.ChatSession([sys.executable, str(script)], str(ROOT),
                          dict(os.environ, FAKE_MODE="hang", FAKE_LOG=str(log)), emitI)
    await sI.start()
    idle_refused = await sI.interrupt()          # nothing in flight yet
    await sI.send("a question that never finishes")
    await asyncio.sleep(0.25)
    sent = await sI.interrupt()
    await asyncio.sleep(0.25)
    # Defensively: a wrong implementation (Stop wired to kill) writes no log at
    # all, and a check that CRASHES names nothing -- indistinguishable from
    # untested, which is the failure mode this suite exists to avoid.
    raw = log.read_text() if log.exists() else ""
    frames = [json.loads(x) for x in raw.splitlines() if x.strip()]
    irq = [f for f in frames if f.get("type") == "control_request"]
    alive_after = sI.alive
    await sI.stop()

    check("CH30 Stop writes a control_request interrupt to the child",
          sent is True and len(irq) == 1
          and irq[0].get("request", {}).get("subtype") == "interrupt",
          json.dumps(irq)[:120])
    check("CH31 CONTROL: the child is left ALIVE, because killing it would throw "
          "away the live child and pay a respawn on every Stop (the original "
          "reason, 'no resume', was reversed by #142 — the cost argument is "
          "what survives)",
          alive_after is True)
    check("CH32 CONTROL: Stop while IDLE sends nothing and says so — a Stop "
          "that silently no-ops is indistinguishable from a broken one",
          idle_refused is False and len(frames) >= 1
          and not any(f.get("type") == "control_request" for f in frames[:1]),
          f"idle={idle_refused}")

    check("CH26 turns are SERIAL: a second question while one is in flight is "
          "refused rather than queued — two prompts on one stdin make one "
          "conversation with two half-answers",
          first is True and second is False, f"{first}/{second}")
    pid2 = s2._proc.pid
    await s2.stop()
    # ASK THE OS, not our own field. `stop()` sets `self._proc = None`, so
    # `alive` is False whether or not the process actually died -- the first
    # version of this check asserted that a variable had been cleared.
    try:
        os.kill(pid2, 0)
        gone = False
    except OSError:
        gone = True
    check("CH27 stop() really ends the child process — a chat agent must never "
          "outlive its hub",
          gone, f"pid={pid2}")

    try:
        script.unlink()
    except Exception:
        pass

    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} chat checks passed.")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
