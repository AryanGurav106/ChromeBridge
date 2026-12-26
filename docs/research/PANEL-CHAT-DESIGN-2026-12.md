# A two-way chat in the side panel: what it needs, and the hub that is its prerequisite

**2026-12-26.** Design, written before any code, for the thing the user asked
for: *ask questions and see the answers in the browser side panel*, as a real
conversation rather than the one-way Steer box (`CLAUDE.md` #69).

This paper is in two halves, and the second is deliberately much larger than the
first:

1. **The chat is reachable.** Phase 0 measured it rather than reasoned about it,
   and both gates pass.
2. **It is blocked on something with independent value** — the bridge holds one
   client, so a panel-driven agent and a terminal session would fight over the
   browser and the loser would go silently dead. That is the hub, and *two
   terminal sessions against one browser fail the same way today*.

Phase 2 of the work builds the hub only. The chat UI is Phase 3 and is
deliberately not built in the same pass, because a chat UI on an unreviewed hub
is two half-features.

---

## 1. Phase 0 — the gate, with the commands

The brief made this a hard gate: *if either leg fails, stop and report; do not
build a workaround.* A design built on a false premise is worse than no design.

### 1(a) Does a child Claude Code hold a MULTI-TURN session?

`claude -p --input-format stream-json` exists (`claude 2.1.358`). One-shot is
not enough — a chat needs turn N+1 to remember turn N on the same process.

Probe: `/private/tmp/.../p0/multiturn.py`. Turn 1 states a token and asks for
`OK`; turn 2 asks for the token back **without restating it**.

```
--- turn1 result: "OK"
--- turn2 result: "ZEBRA-4471"
=== exit code: 0
=== SAME session_id across turns: True f827bd32-... f827bd32-...
=== MULTI-TURN CONTEXT CARRIED: True
```

**PASS.** One process, one `session_id`, context carried. The invocation that
works:

```
claude -p --input-format stream-json --output-format stream-json --verbose \
       --model <m> --tools "" --strict-mcp-config --no-session-persistence
```

with each turn written to stdin as one line of
`{"type":"user","message":{"role":"user","content":[{"type":"text","text":...}]}}`
and the reply read until a `{"type":"result"}` frame.

`--verbose` is **required** with `--output-format stream-json`, not cosmetic.

### 1(b) Can the PARENT give that child its MCP servers?

This is the leg that decides whether the port trap applies at all, so it was
tested in the form that answers the question: `--mcp-config` as an **inline JSON
string**, `--strict-mcp-config` so nothing ambient leaks in, and a **cwd
containing no `.mcp.json`**. A dummy stdio MCP server stands in for
`mcp_server.py`, so the real bridge and the user's Chrome are untouched; it
appends to a marker file when its tool runs, so the call is verified from
**outside** the child's transcript rather than from its prose.

```
cwd for child: /var/folders/.../p0b-l8_s583i contains: []
--- init advertised probe tools: ['mcp__probe__probe_ping']
--- init mcp_servers: [{'name': 'probe', 'status': 'connected', 'source': 'dynamic'}]
--- result: "QUASAR-9915"
=== SERVER-SIDE MARKER: CALLED {"name": "probe_ping", "arguments": {}, ...}
=== PARENT-INJECTED MCP SERVER REACHED AND CALLED: True
```

**PASS**, and note `"source": "dynamic"` — the child itself reports the server
as parent-injected rather than discovered.

**Both gates pass, so the rest of this paper is worth writing.**

### What 1(b) means for the 8766 trap

The brief records the trap: if `mcp_server.py` spawns the chat agent, that inner
Claude Code gets its **own** `mcp_server.py`, which binds 8766 because 8765 is
taken, while the extension's sweep already stopped at 8765. A live bridge nobody
talks to — `CLAUDE.md` #17 reached by a new road.

1(b) does **not** by itself avoid the trap. Being able to inject a config only
means the parent chooses *which* server the child runs; if that server still
binds its own port, the trap is intact.

**What avoids it is §4: a second `mcp_server.py` no longer binds a second
port.** It finds the hub and attaches to it. The extension's sweep stopping at
the first server that answers then becomes *correct* rather than a hazard,
because the first server that answers is the hub and the hub is where every
controller already is.

So the trap is closed structurally, by the hub, and 1(b) is what makes the
spawn shape possible at all. Both are needed; neither is sufficient.

---

## 2. Why the other two routes are not revisited

Recorded so they are not re-derived (`CLAUDE.md` #69 has the detail):

- **MCP sampling.** Ruled out twice over: `client_sampling` reports `false`, and
  even where a client supports it a sampling call carries no tool access, so the
  agent on the other end could not touch the browser.
- **Steering.** Shipped, and structurally one-way. It cannot start a model turn,
  by design. It stays exactly as it is; the chat is a *second* channel, not a
  replacement.

---

## 3. The constraint everything else follows from

> The arrow points one way. Claude Code is the agent, `mcp_server.py` is a tool
> provider, the extension is the hands. **Nothing in a browser extension can
> start a model turn.**

A chat in the panel therefore cannot be "the extension asks Claude something".
It must be "something outside the browser holds a conversation, and the panel is
its front end". That something is a headless `claude -p` child, and it needs the
browser — which is where the hub comes in.

---

## 4. The hub

### 4.1 Shape: first-server-wins, not a separate daemon

`mcp_server.py` today walks ports 8765–8774 and binds the first free one. That
walk is why a second session does not crash, and also why it is useless: the
extension's sweep stops at the first server that answers, so session two gets a
healthy bridge nobody talks to.

**New rule for `mcp_server.py` only:**

1. Try to **bind** the port. Bound → we are the **hub**. Identical to today.
2. In use → try to **connect** to it as a **controller**, with the same token
   and `role: "controller"`.
   - Handshake accepted → we are a controller. Every `call()` goes over that
     socket; the hub forwards to the extension and routes the answer back.
   - Handshake refused (not a ChromeBridge hub, bad token, protocol mismatch) →
     walk to the next port and repeat from (1).
3. Every port exhausted → the existing `OSError`, which already names the range.

**Rejected: a standalone hub daemon.** Cleaner in the abstract and worse here.
It adds a process whose lifecycle nobody owns, a new first-run step
(`CLAUDE.md` states `mcp_server.py` is *the* entry point), a new failure mode
("the hub is not running"), and a race over who starts it. The port walk already
gives a free election: whoever binds first is the hub.

**Rejected: keep walking and teach the extension to hold N sockets.** That puts
fan-out in `background.js`, which is the permission gate and the file this
project is most careful with, and it multiplies the MV3 service worker's socket
count for no gain. One socket per browser is right; the fan-out belongs in
Python.

### 4.2 Roles, and why there is no protocol bump

The handshake already carries `client` / `version` / `protocol`. It gains one
optional field:

| `role` in hello | meaning | how many |
|---|---|---|
| absent, or `"extension"` | **executor** — the thing that runs ops | exactly one |
| `"controller"` | **controller** — a thing that issues ops | many |
| anything else | refused, close 4003, reason names the role | — |

**No `PROTOCOL_VERSION` bump.** Four reasons, and they all have to hold:

1. The change is purely additive. The shipped extension sends no `role`, and
   absent → executor makes it work unchanged.
2. A newer extension sending `role:"extension"` against an older server: unknown
   hello fields are ignored, so it works.
3. **The frames the extension sees are byte-identical.** The hub keeps its own
   id namespace toward the extension, exactly as today (§4.3), so nothing on the
   extension's wire changed and there is nothing for a version to guard.
4. `PROTOCOL_VERSION` is duplicated in three files that must agree, and a bump
   forces every user to hand-reload the extension. `CLAUDE.md` #17 records that
   a stale extension is the NORMAL condition, not an edge case. A bump with no
   behavioural gain is a cost paid by everyone.

An **unknown** role is refused rather than defaulted, because a silent default
is how a future third role would quietly become a second executor and evict the
real extension.

The controller↔hub conversation is a new peer, so it has nothing to be
compatible with. It reuses the same `PROTOCOL_VERSION` — one spelling
(PRINCIPLES 17) — and a mismatch closes 4001, which already names both halves.

### 4.3 Routing: an id map, not id forwarding

A controller sends the frame `ExtensionBridge.call` already builds:
`{"id": <cid>, "op": ..., "params": ...}`.

The hub:

- allocates its **own** `hid` toward the extension,
- records `hid -> (controller, cid)`,
- forwards `{"id": hid, ...}` — unchanged wire shape,
- on the answer, pops the map and sends `{"id": cid, "ok": ..., ...}` to that
  controller and only that controller.

**Rejected: forward the controller's id unchanged.** Two controllers can collide
on an id. `uuid4` makes that unlikely rather than impossible, and "unlikely" is
a chosen risk in a *routing* path, which this codebase does not accept. The hub
needs the reverse map anyway to know where to send the answer, so one map serves
both and the collision question never arises.

Failure cases, each of which must TELL rather than starve:

| situation | what the controller gets |
|---|---|
| extension not connected | an error naming that, immediately — not a timeout |
| extension disconnects mid-flight | every pending request fails, the hub's own and every controller's, with one `ConnectionError` |
| controller disconnects mid-flight | its map entries are dropped; the extension's eventual answer is logged as unmatched (already handled today) |
| op refused by the per-origin gate | unchanged — the gate's own message, verbatim |

### 4.4 Events, and the one honest answer

An unsolicited event (today: a Steer note) goes to the one MCP server. With N
controllers, where does one note go?

**Broadcast to every controller, and run the hub's own handler.** The
alternative — route it to one — requires guessing which agent the user meant,
and PRINCIPLES 7 refuses a guess in favour of a refusal. A note that reaches
nobody is strictly worse than a note that reaches both, and #69's server-side
dedupe by note id already prevents the same controller delivering it twice.

The honest residue: two *different* agents each see the note once. That is the
right behaviour today — the user typed into a panel that does not yet know which
session it is addressing. Phase 3's chat panel **does** know, and that is where
addressing belongs.

---

## 5. Who owns the browser

Multiplexing the socket is necessary and **not sufficient**. `CLAUDE.md` #39
records six parallel agents corrupting each other's tab groups badly enough that
an eval was thrown away, and `docs/ORCHESTRATION.md` rule 2 ("browser work is
SERIAL, always") exists because of it.

### 5.1 What is actually shared

`tabs_context_mcp` finds-or-creates one tab group titled "Claude". Today every
op takes a `tabId` and **nothing checks who created that tab**. So with two
controllers:

- both see the same group, including each other's tabs;
- A can `navigate` a tab B is mid-task on, destroying B's work, silently;
- A can `tabs_close_mcp` B's tab, since the only check is "is it in the group".

### 5.2 The rule: one group, per-tab ownership, refusal on conflict

1. **`tabs_create` records the owner** — the hub reads the op's own *result* and
   records `tabId -> controller`. This is a **declaration, not a guess**: the hub
   routed the request, so it knows who asked, and the extension told it which
   tab appeared.
2. **An op naming a tab owned by a different, still-connected client is
   REFUSED**, naming the owner. Never silently redirected, never silently
   allowed.
3. **An unowned tab is usable by anyone.** The user's own tabs and any tab in
   the group from before fall here, and that is today's behaviour unchanged.
   Refusing unowned tabs would break every existing workflow and would require
   guessing who *should* own them.
4. **A disconnected client's tabs become unowned.** A dead session must not
   leave tabs permanently locked, and nothing can be corrupted by a client that
   no longer exists.
5. **`tabs_context` is not refused.** It returns the whole group — the user sees
   one "Claude" group in their tab strip, which is what they want — and the hub
   **annotates** which tabs belong to someone else. Refusing it would leave a
   client unable to discover anything, and `CLAUDE.md` keeps the tab ops ungated
   precisely so an agent can name the origin it needs permission for.
6. **`tabs_close` is covered by rule 2**: closing another client's tab is
   refused like any other op on it.

**Rejected: a tab group per client.** The group is a user-facing object in their
tab strip; N groups is a worse experience than one, and the isolation actually
needed is per-tab. Per-tab is also the only thing we can state from a
declaration.

**Rejected: refuse the second `tabs_context_mcp`.** It makes the second client
useless and tells it nothing it can act on.

**Rejected: a global lock / serial token.** It turns the common safe case (two
clients on two different tabs) into a queue, and a lock needs a timeout, which
is a chosen number in a path that decides things (PRINCIPLES 1's sibling).

### 5.3 Where ownership lives: the hub, not the extension

- `background.js` is the permission gate. Teaching it about multiple controllers
  complicates the one file this project is most careful with, for no gain.
- The hub already routes by controller, so it already holds the fact.
- **It must never be confused with a permission refusal.** Different message,
  different cause, different recovery: a gate refusal means *ask the user to
  allow this origin*; an ownership refusal means *that tab belongs to another
  session — make your own*.

### 5.4 What this does NOT solve, stated rather than implied

Two clients issuing **tabId-less** ops both fall back to the user's ACTIVE tab
and can still interleave there. The hub cannot fix that without guessing which
client "owns" the active tab, and the user owns it. This is today's behaviour
for one client, unchanged; it is a reason the panel chat should create its own
tab, not a reason to add a rule.

---

## 6. Lifecycle

### 6.1 Spawning the chat agent (Phase 3)

The parent is the **hub** process. It spawns:

```
claude -p --input-format stream-json --output-format stream-json --verbose
       --mcp-config '<inline JSON naming THIS repo's mcp_server.py>'
       --strict-mcp-config
```

That child's `mcp_server.py` runs §4.1, finds the hub already bound, and
attaches as a **controller**. No second port, no second sweep, no 8766.
`--strict-mcp-config` matters here beyond hygiene: without it the child could
pick up an ambient `.mcp.json` and start a *second* chromebridge on another
port, which is the trap arriving by the back door.

### 6.2 Teardown

- Child exits or is killed → its controller socket closes → the hub drops its
  pending requests and un-owns its tabs (§5.2 rule 4).
- Panel closes → the panel is disposable by design (`CLAUDE.md`'s side-panel
  section); the child is supervised by the hub process, not by the panel.

### 6.3 The terminal session exits while a panel chat is live

The sharpest case, because the chat is meant to **outlive** the session that
started it.

- **(a) Controllers die with the hub.** Simple, and exactly backwards.
- **(b) Hub handoff with an election.** Costs an election protocol and a
  user-visible gap while the extension's 1s→15s backoff re-finds the port.
- **(c) Each orphaned controller re-runs `attach_bridge()`.** Whoever binds
  first becomes the new hub; the rest connect to it. This *is* (b), reached
  without writing an election — it reuses one mechanism rather than two
  (PRINCIPLES 17).

**Phase 2 implements the DETECTION and an honest message, and NOT the automatic
re-attach.** A re-attach loop needs a measured backoff and I do not have the
measurement; a half-built promotion that races is worse than a clear error. The
degradation is to *today's* behaviour — the tools fail with the existing "not
connected" text — which is the right bar. This goes in `docs/OPEN.md`.

### 6.4 The panel chat exits while the terminal session lives

Nothing happens. The hub loses one controller, drops its pending requests, and
un-owns its tabs. The terminal session is unaffected — which is the whole point
of the hub.

---

## 7. Security: what must not change, and what does

Every one of these is a constraint, not a preference. `CLAUDE.md`'s "Permission
model" is the source.

- **The per-origin gate applies to a panel-driven agent exactly as today.** It
  runs in `background.js`, *below* the hub, so every op from every controller
  passes through it unchanged. Default deny, fail closed, storage read on every
  gated op and never cached. The hub adds no bypass and cannot: it speaks the
  same op protocol as any other client.
- **Pause freezes a panel-driven agent too**, for the same reason — it is
  checked in `assertOpAllowed`, below the hub.
- **`background.js` still never writes `bridge_permissions`.** The panel remains
  the only thing that grants an origin. Nothing in this design gives any client
  a way to grant itself a site.
- **The token still gates the handshake.** A controller presents the same
  `BRIDGE_TOKEN` as the extension. This is what stops an arbitrary local process
  attaching as a controller and driving Chrome — and it is now doing more work
  than before, because before today the only thing that could connect was the
  extension.

### The thing that must be said rather than slipped in

**A panel chat lowers the bar for driving the browser from "has terminal access"
to "can reach the browser window".**

Today, starting an agent that can act in the user's Chrome requires a shell.
With a chat box in the side panel it requires the Chrome window — which an
unlocked, unattended machine, a screen-share with control, or anyone briefly at
the desk already has. The per-origin gate still applies to every op, so the
blast radius is bounded by what the user has already granted; but the *set of
people who can start a run* is strictly larger.

That is the user's call to make, and it is a real change in the threat model. It
is not mitigated by anything in Phase 2, and Phase 3 should not ship without the
user having said yes to that sentence specifically.

---

## 8. What this design cannot model

- **It does not make browser work parallel-safe in general.** Per-tab ownership
  stops one client destroying another's tab. It does nothing about two clients
  racing on page-global state — the debugger attachment, the MCP tab group's own
  membership, the user's active tab (§5.4), or `chrome.storage` keys the panel
  and the gate share. `ORCHESTRATION.md` rule 2 still stands; the hub narrows
  the failure, it does not delete it.
- **"Owner" is the client that called `tabs_create`, not the client that is
  using the tab.** A client that adopts an unowned tab and works in it for an
  hour still does not own it, so a second client may act on it. Fixing that
  needs a first-touch rule, which is a guess about intent.
- **Nothing here measures contention.** There is no number in this repo for how
  often two clients would actually collide, because until now two clients could
  not coexist. The refusals are built on the shape of the failure (#39), not on
  a frequency.
- **The re-attach question (§6.3) is designed and not built**, so a hub exiting
  under a live controller is a hard stop rather than a handoff.

---

## 9. Status

| | |
|---|---|
| Phase 0 | **PASS**, both legs, commands and output in §1 — and the CONJUNCTION, §10 |
| Phase 1 | this document |
| Phase 2 | the hub — see `CLAUDE.md` for what landed |
| Phase 3 | the chat UI — **SHIPPED**, §10–§12 |

---

## 10. Phase 0, part two: the CONJUNCTION

§1 verified two things **separately**: multi-turn context with `--tools ""`
(no tools at all), and a parent-injected MCP server reached in what looks like
a single turn. A panel chat is neither of those — it is **one process that
remembers turn N at turn N+1 AND can call MCP tools on both turns**, and that
had never been tested.

Probe: one child, an inline `--mcp-config`, a dummy MCP server that **appends
to a marker file** so the call is a fact on disk rather than the child's prose.
Turn 1 calls the tool and is told a token; turn 2 calls it again and is asked
for the token back **without it being restated**.

```
cwd for child: /var/folders/.../p0conj-xugdnysr contains: []
--- init advertised probe tools: ['mcp__probe__probe_ping']
--- init mcp_servers: [{'name': 'probe', 'status': 'connected', 'source': 'dynamic'}]
--- turn1 result: 'OK'          claimed tools: ['mcp__probe__probe_ping']
--- turn2 result: 'ZEBRA-0777'  claimed tools: ['mcp__probe__probe_ping']
=== SERVER-SIDE MARKER rows: [{'note': 'turn1', ...}, {'note': 'turn2', ...}]
=== SAME session_id across turns: True e18cab14-... e18cab14-...
=== MULTI-TURN CONTEXT CARRIED:   True
=== TOOL RAN ON TURN 1 (server):  True
=== TOOL RAN ON TURN 2 (server):  True
=== CONJUNCTION: PASS
```

**One thing was measured because it would have changed the design.** The
`init` frame is emitted **twice**, once per turn, which reads as the MCP server
being respawned — and if it were, the chat would attach as a NEW controller
every turn and lose its tab ownership between them. Re-run with the marker
recording `pid` and process boot time: **same pid, same boot, both turns.** The
server persists for the life of the child; the repeated `init` is cosmetic.

---

## 11. Phase 3, and where it departs from this paper

### 11.1 The hazard §5.4 names, closed

§5.4 says a `tabId`-less op falls back to the user's ACTIVE tab and that the
hub cannot fix it — true, and it ends *"it is a reason the panel chat should
create its own tab"*. That is now a rule rather than a recommendation.

A server spawned with `CHROMEBRIDGE_PANEL_CHAT=1` fills a **blank** `tabId`
with a home tab of its own, created lazily on first use.

- **Why a default and not a refusal.** PRINCIPLES 7 prefers a refusal to a
  guess, and this is not a guess: the home tab is a DECLARATION — this session
  created it, the same fact `_tab_owner` is built on. A refusal whose recovery
  is always the identical single action is a design that should take the
  action, and it would cost a model turn (~3.6s, #38) on every chat.
- **It fills a blank and never overrides**, which is #46's rule verbatim rather
  than a second spelling (PRINCIPLES 17). Whether a tool can take a `tabId` is
  asked of `_takes_tab` — the signature test the batch already uses — never a
  list of tool names (#42 deleted `_OBSERVES` for being such a list).
- **`browser_batch` is not given a second mechanism.** Its `_made_tab` seed is
  the home tab, so #46's threading carries it.
- **Single-client semantics are untouched**, and that is the check that decides
  whether this ships: `CH14` pins that outside a panel chat a missing `tabId`
  still means the user's active tab.

**One gate, not two.** The first version also tested `PANEL_CHAT` inside the
wrapper — and the ablation proved that redundant: removing it changed nothing,
because `_home_tab()` already returns `None`. A duplicate that cannot be
ablated is a duplicate nothing tests.

### 11.2 The two channels stay apart

Steering is unchanged and is NOT the chat. A note **rides** a turn that is
already happening and cannot start one; a message **starts** one. Collapsing
them would mean a note typed at an idle agent silently became a new run, which
is the opposite of what #69's "the message waits" promises.

They are also spelled differently on purpose: panel→agent is an unsolicited
`chat_msg` **event** (a process that is not asking has to be reached),
agent→panel is a `chat_emit` **op** (by then the server is talking).

### 11.3 A question is NOT queued for a disconnected bridge

A steering note typed while the bridge is down waits and goes out on reconnect
— late, not lost, and still useful because it corrects a run in flight. A
QUESTION must not: it would start a run minutes later, out of nowhere, against
a browser the person has moved on from. The panel says so.

### 11.4 Pause freezes what the chat can DO, not whether it can speak

Every op the chat issues against a page goes through `assertOpAllowed`
unchanged, below the hub, which is the freeze. `chat_emit` is pause-exempt for
`steer_ack`'s reason: gagging the agent on top of that leaves the user watching
a chat go silent the instant they hit Pause, with no way to be told why — and
the refusal is the message they most need to read. `P26`/`P27` are the controls
that this is one UI op being exempt, not the chat.

### 11.5 §6.3, applied to the child

The re-attach is still not built, so a hub exiting is a hard stop. The thing
that must not happen is an orphan `claude -p` holding the user's subscription
and a dead socket. The hub stops its child in the lifespan `finally` and tells
the panel first; a SIGKILLed hub is covered too, because the child's stdin pipe
closes with its parent and **5/5 measured trials show stdin EOF alone ends it**
(median 828ms).

### 11.6 What was NOT widened

`--tools ""`. The chat gets the ChromeBridge MCP tools and nothing else — no
Bash, no Edit, no Write, no Read, no WebFetch. §7's sentence is the escalation
the user accepted; a shell would make it "can reach the browser window →
arbitrary code execution", which is a different sentence. Phase 0 proved MCP
tools survive the flag, so the narrow version costs nothing.

---

## 12. The deadlock, which only a live pass could find

`_on_extension_event` runs **inside the bridge's socket read loop** —
`async for raw in ws` → `_dispatch` → the handler — and that loop is the only
thing that reads the extension's replies. `_on_chat_message` calls
`bridge.call("chat_emit")`, which sends an op and waits for a reply that can
only arrive through the loop now blocked on it.

Measured live, before the fix: **every emitted line took the full 30s request
timeout and then arrived as `ignoring unmatched message`** — while the panel
still painted correctly, because the extension HAD executed the op. A check
that watched only the panel would have called it working. `CH28` watches the
clock instead; `CH29` is the control that the STEERING path stays synchronous,
because a note must be queued before the tool result it rides on is built.

The fix is `asyncio.create_task`, which `_ack_steer` already does for exactly
this reason — one mechanism, not two.
