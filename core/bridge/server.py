"""Local WebSocket bridge between the Python agent and the Chrome extension.

Architecture: the Chrome extension's service worker connects as a client to
ws://127.0.0.1:<port>. The Python side issues requests
(`get_interactive_elements`, `click`, `enter_text`, `screenshot`, `navigate`,
...) keyed by a unique `id`; the extension processes them on the user's active
tab and replies. Each request is awaited as a Future, so the call site looks
synchronous (`result = await bridge.call("click", mmid="42")`).

The bridge is bound to 127.0.0.1 only and accepts at most one EXTENSION — plus
any number of CONTROLLERS, which are other processes issuing ops to that one
extension (a second Claude Code session, and in time a panel-driven agent). The
`role` field of the hello frame says which, ABSENT MEANS EXTENSION, and the two
get opposite policies: newer-wins for the extension, because MV3 respawns
service workers and the prior socket is a zombie; never for a controller,
because there the loser keeps a socket it believes is live.

A shared token (from BRIDGE_TOKEN, pasted once into the extension's side panel)
gates the handshake so other local processes cannot drive Chrome through this
port — and it is doing more work than it used to, because before controllers
existed the extension was the only thing that could connect at all.

This is the dev-friendly transport. The same protocol can later be moved behind
chrome.runtime.connectNative (no exposed TCP port) without touching call sites.
"""

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Awaitable, Callable, Optional

# The modern (asyncio) websockets API. The legacy `websockets.server.
# WebSocketServerProtocol` path this used to import is deprecated since 14.0 and
# scheduled for removal, and requirements.txt has no upper bound — so a routine
# `pip install` on a fresh machine is what would have broken the build.
from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from core.utils.logger import Logger

logger = Logger()

# The asyncio websockets server narrates "server listening on ...", "server
# closing", "server closed" at INFO — a less informative duplicate of the line
# start() emits, on the same stderr stream a user reads to diagnose a failed
# connection. Keep its warnings and errors, drop the narration.
logging.getLogger("websockets.server").setLevel(logging.WARNING)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

# Port 8765 is a single bind but every Claude Code session defaults to it, so a
# second project opened at the same time used to die with OSError before it
# served a single tool. start() walks DEFAULT_PORT .. DEFAULT_PORT+PORT_RANGE_SPAN-1
# and takes the first free one.
#
# KEEP IN SYNC WITH THE EXTENSION: the extension probes the SAME span when it
# looks for a server, so widening or narrowing it here silently strands sessions
# on ports the extension will never try.
PORT_RANGE_SPAN = 10

# Wire-protocol version, exchanged in the handshake (see _handle). The extension
# is installed by hand ("Load unpacked"), so a stale extension against a newer
# server is the NORMAL condition, not an edge case — without this it showed up as
# mysterious per-op failures long after the connection looked healthy. Bump this
# whenever an op's request/response shape changes incompatibly.
PROTOCOL_VERSION = 1

# Reported to the extension in the welcome frame, purely so a human debugging a
# mismatch can see both halves' versions. Mirrors extension/manifest.json.
SERVER_VERSION = "0.1.0"

DEFAULT_REQUEST_TIMEOUT_SEC = 30.0

# ---- roles -----------------------------------------------------------------
# The hello frame gained an OPTIONAL `role`. Two things connect to this server
# and they want opposite policies:
#
#   EXTENSION  - the thing that RUNS ops. Exactly one, and newer-wins is
#                CORRECT: MV3 evicts service workers constantly and the prior
#                socket is usually a zombie.
#   CONTROLLER - a thing that ISSUES ops (a second mcp_server.py, and in time a
#                panel-driven agent). Many, and newer-wins is exactly the bug:
#                the loser goes silently dead while still holding a socket.
#
# ABSENT MEANS EXTENSION, which is why this needs NO PROTOCOL BUMP. The shipped
# extension sends no `role` at all, so it keeps working unchanged; a newer
# extension sending role="extension" against an older server is ignored as an
# unknown hello field. The frames the EXTENSION sees are byte-identical either
# way, because the hub keeps its own id namespace toward it (see _from_
# controller). PROTOCOL_VERSION is duplicated in three files that must agree and
# a bump forces every user to hand-reload the extension -- #17 records that a
# stale extension is the NORMAL condition -- so a bump for a field that degrades
# correctly is a cost paid by everyone for nothing.
ROLE_EXTENSION = "extension"
ROLE_CONTROLLER = "controller"

# An UNRECOGNISED role is refused rather than defaulted. A silent default is how
# a future third role would quietly become a second executor and evict the real
# extension.
CLOSE_BAD_ROLE = 4003

# The owner key the hub uses for its OWN calls, so tab ownership is symmetric:
# a controller may not drive a tab the hub made, exactly as the hub may not
# drive a tab a controller made.
HUB_CLIENT_KEY = "hub"


class ExtensionBridge:
    """One-extension WebSocket server with request/response correlation.

    Also the HUB: it accepts any number of CONTROLLER connections and routes
    their ops to the one extension, so two Claude Code sessions (or a terminal
    session and a panel-driven agent) share one browser instead of evicting each
    other. With zero controllers every path here behaves exactly as it did
    before that existed, which is what keeps the diag harnesses and run_flows.py
    -- all of which construct this class directly -- unchanged.
    """

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                 token: Optional[str] = None,
                 request_timeout: float = DEFAULT_REQUEST_TIMEOUT_SEC):
        self.host = host
        # The port we START looking at. start() overwrites self.port with the one
        # actually bound, so every reader (log lines, user-facing "not connected"
        # text) reports reality rather than the constant.
        self.requested_port = port
        self.port = port
        if not token or not str(token).strip():
            # This used to fall back to secrets.token_urlsafe(16), which meant an
            # unset BRIDGE_TOKEN produced a DIFFERENT random token on every launch:
            # the extension got close code 1008 forever while the only copy of the
            # correct token scrolled past in a stderr line nobody reads. Refusing
            # here makes that failure impossible to reach.
            raise ValueError(
                "ExtensionBridge requires a shared token. Set BRIDGE_TOKEN in .env "
                "(mcp_server.py generates and persists one for you if it is empty) "
                "and paste the same value into the extension's side panel."
            )
        self.token = str(token).strip()
        self.request_timeout = request_timeout

        self._server: Optional[Server] = None
        self._client: Optional[ServerConnection] = None
        self._pending: dict[str, asyncio.Future] = {}
        self._connected_event = asyncio.Event()
        self._on_event: Optional[Callable[[dict], Awaitable[None]]] = None
        # Handshake facts about the currently connected extension. First thing to
        # check when ops misbehave after an extension update.
        self.client_version: Optional[str] = None
        self.client_name: Optional[str] = None
        # Most recent op's WS round-trip duration; read by per-tool timing.
        self.timeouts: list = []
        # ---- hub state (empty, and therefore inert, until a controller
        # connects). `_routed` maps an id WE allocated toward the extension
        # back to the controller that asked, which is why a controller's own
        # id never reaches the extension and two controllers can never collide
        # on one. `_tab_owner` is a DECLARATION, not a guess: we routed the
        # tabs_create and the extension told us which tab appeared.
        self._controllers: dict[str, dict] = {}
        self._routed: dict[str, tuple] = {}
        self._tab_owner: dict[int, str] = {}
        self._controller_seq = 0
        self.last_call_ms: float = 0.0
        # Cumulative WS round-trip time since the bridge started; per-tool
        # timing subtracts before/after to get the bridge time inside a tool,
        # which is accurate even when a tool makes several bridge calls.
        self.total_bridge_ms: float = 0.0

    # ---- lifecycle --------------------------------------------------------
    @property
    def is_hub(self) -> bool:
        """True: this object OWNS the port and the extension's socket.

        Read by shutdown, which must detach the debugger exactly once and from
        the owner -- a controller doing it on exit would pull the debugger out
        from under a terminal session that is still working.
        """
        return True

    async def start(self, span: int = PORT_RANGE_SPAN) -> None:
        """Bind the first free port in [requested_port, requested_port+span).

        Raises OSError naming the whole range if every one of them is taken —
        the old single-bind OSError said only "address in use" and killed the
        session's entire tool surface with no hint that a second Claude Code
        window was the cause.

        `span` exists for attach_bridge(), which has to try ONE port at a time
        so it can fall back to connecting as a controller before moving on.
        Defaulting it to the full span keeps every existing caller (run_flows,
        the diag harnesses, the live probes) byte-identical.
        """
        first = self.requested_port
        last = first + max(1, span) - 1
        last_err: Optional[OSError] = None
        for candidate in range(first, last + 1):
            try:
                self._server = await serve(
                    self._handle, self.host, candidate,
                    ping_interval=20, ping_timeout=20,
                    max_size=64 * 1024 * 1024,  # 64MB — accommodate full-page screenshots
                )
            except OSError as e:
                last_err = e
                logger.debug(f"port {candidate} unavailable ({e}); trying the next one")
                continue
            self.port = candidate
            if candidate != first:
                logger.info(f"port {first} was busy; using {candidate} instead "
                            f"(another ChromeBridge session is probably running)")
            logger.info(f"Extension bridge listening on ws://{self.host}:{self.port} "
                        f"(protocol {PROTOCOL_VERSION}, token: {self.token})")
            return
        # The count comes from the span we actually walked, not the constant:
        # attach_bridge() walks one port at a time, and "all 10 ports 8765-8765
        # are in use" is a sentence that sends the reader somewhere false.
        raise OSError(
            f"all {last - first + 1} bridge ports {first}-{last} on {self.host} are in "
            f"use (last error: {last_err}). Close some ChromeBridge sessions, or set "
            f"BRIDGE_PORT in .env to a different starting port — note the extension "
            f"probes the same {PORT_RANGE_SPAN}-port span, so it must be moved too."
        )

    async def stop(self) -> None:
        # Tell the controllers before the socket dies under them. A hub exiting
        # is the one case a controller cannot work out for itself fast enough,
        # and the alternative is N tool calls failing with a bare close.
        await self._fail_routed("the ChromeBridge hub process is shutting down")
        for key, c in list(self._controllers.items()):
            try:
                await c["ws"].close(code=1001, reason="hub shutting down")
            except Exception:
                pass
            self._controllers.pop(key, None)
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(ConnectionError("bridge stopped"))
        self._pending.clear()

    async def wait_until_connected(self, timeout: float = 60.0) -> None:
        await asyncio.wait_for(self._connected_event.wait(), timeout=timeout)

    @property
    def connected(self) -> bool:
        if self._client is None:
            return False
        # websockets>=13 dropped .closed; .state may be an IntEnum. Be tolerant.
        try:
            state = getattr(self._client, "state", None)
            if state is not None:
                return getattr(state, "name", str(state)).upper() == "OPEN"
            return not self._client.closed  # legacy fallback
        except Exception:
            return True

    def set_event_handler(self, handler: Callable[[dict], Awaitable[None]]) -> None:
        """Register an async callback for unsolicited events from the extension
        (e.g. user clicked Cancel on the debugger bar, active tab changed)."""
        self._on_event = handler

    # ---- request / response ---------------------------------------------
    async def call(self, op: str, *, request_timeout: Optional[float] = None,
                   **params: Any) -> Any:
        """Issue an op to the extension and await its result.

        `request_timeout` overrides the default for THIS call. Needed because some
        ops are legitimately long: fill_form is a single op that can spend ~5s per
        combobox (open poll 1.2s -> trusted retry 1.2s -> search-type 1.0s -> settle
        -> verify 0.8s) plus up to 4s of submit settling. With the flat 30s default a
        10-dropdown form timed out on the PYTHON side while the extension kept going
        and submitted, so the model saw failure, retried, and DOUBLE-SUBMITTED.
        Keyword-only so it can never collide with an op's own params.
        """
        if not self.connected:
            raise ConnectionError("Chrome extension is not connected to the bridge.")
        # SYMMETRIC with the controller path. The hub is a client of its own
        # browser too, so it may not drive a tab a controller created, exactly
        # as a controller may not drive one of ours. With no controllers
        # attached nothing is ever owned by anyone else, so this cannot fire
        # and the single-client path is unchanged.
        refusal = self._ownership_refusal(HUB_CLIENT_KEY, params)
        if refusal:
            # RuntimeError, matching what a CONTROLLER is raised for the same
            # condition, so one rule produces one exception type wherever it
            # fires. PermissionError reads better and is a subclass of OSError,
            # which this file already catches in several places for ports and
            # files -- a refusal that can be swallowed by an unrelated handler
            # is worse than a slightly duller name.
            raise RuntimeError(refusal)
        timeout = request_timeout if request_timeout is not None else self.request_timeout
        req_id = uuid.uuid4().hex
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending[req_id] = fut
        payload = json.dumps({"id": req_id, "op": op, "params": params})
        t0 = time.monotonic()
        await self._client.send(payload)
        try:
            result = await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            self._pending.pop(req_id, None)
            # LEAVE A TRACE. Three stalls were observed in one session and none
            # reproduced, so there is nothing to fix -- but "it hung once" is
            # not evidence and an intermittent that leaves no record cannot be
            # diagnosed on the next occurrence either. sw_info reports this, so
            # the next one arrives with its op, its age and how many came
            # before it instead of a memory.
            self.timeouts.append({"op": op, "after_s": round(timeout, 1),
                                  "ts": time.time()})
            del self.timeouts[:-10]
            # NAME THE RECOVERY THAT WAS SEEN TO WORK, and only that one.
            # Observed live: ops that INJECT into the page (read_page,
            # fill_form, computer, javascript_tool) all hung together, while
            # get_url, sw_info and navigate kept answering in milliseconds --
            # the signature of a blocked page main thread rather than a dead
            # extension, which the old wording could not distinguish. Steering
            # the reader to `read_page` first is the one thing that cannot
            # work in that state, because read_page is one of the ops that is
            # stuck. navigate recovered the tab on the spot. #33's rule: the
            # advice has to be a recovery that has been verified, not a
            # plausible one (and no cause is asserted here that was not seen).
            raise TimeoutError(
                f"extension did not respond to {op} within {timeout:.0f}s. "
                "IMPORTANT: the extension may still be executing this op — for a "
                "mutating op (fill_form, click, computer) do NOT simply retry; "
                "re-observe FIRST to see what actually landed, or you risk "
                "duplicating the action. Use get_url or sw_info to re-observe, "
                "NOT read_page: if the page's own main thread is blocked (a "
                "modal dialog, or a script loop) then every op that injects "
                "into the page is stuck too, while get_url/sw_info/navigate "
                "still answer. The two causes need DIFFERENT answers and there "
                "is a tool that tells them apart: dismiss_dialog reports "
                "no_dialog when none is open, and clears the page when one is. "
                "A script loop is the other case, and navigating the tab clears "
                "that one."
            )
        finally:
            # Record the most recent op's round-trip so callers (e.g. the per-
            # tool TimingTracker) can attribute extension/network time precisely.
            self.last_call_ms = (time.monotonic() - t0) * 1000.0
            self.total_bridge_ms += self.last_call_ms
            # Demoted to DEBUG: Windows console writes here (PowerShell + UTF-8
            # stream reconfigure) consistently added ~500ms to the call's wall
            # time, manifesting as a "ghost gap" between bridge's measured 30ms
            # and driver.click's measured 500-something. Run with LOG_LEVEL=DEBUG
            # to see per-op bridge timings; cumulative timing lives in
            # TimingTracker.bridge_ms anyway.
            logger.debug(f"[bridge] op={op} dt={self.last_call_ms:.0f}ms")
        return self._apply_ownership(HUB_CLIENT_KEY, op, params, result)

    # ---- ingress sanitation ------------------------------------------------
    @staticmethod
    def _scrub_surrogates(obj):
        # RAW, AND THAT IS NOT COSMETIC. This docstring SPELLS the escape it is
        # about, so as an ordinary string it did not describe a lone surrogate,
        # it CONTAINED one -- and from Python 3.13 `compile()` refuses a
        # docstring holding one outright (it encodes while dedenting), so every
        # suite that imports mcp_server died at this import with
        # `UnicodeEncodeError ... position 312`. Green on 3.12, red on the 3.13
        # floor `pyproject.toml` advertises and CI exists to check, for three
        # days, because the failure is invisible to the version I run. An
        # ordinary string constant elsewhere is still fine -- C41's own dirty
        # fixture is one -- so the rule is about docstrings, and C42 enforces it.
        r"""Replace UNPAIRED UTF-16 surrogates with U+FFFD, everywhere, once.

        A LONE SURROGATE IN ANY TOOL RESULT KILLED THIS PROCESS. Measured end to
        end: a JS string is UTF-16 and may legally hold an unpaired surrogate, a
        page keeps them (`textContent` and `document.title` both preserve
        `\ud83d` in Chromium), `JSON.stringify` emits the escape, and Python's
        `json.loads` faithfully reconstructs it. Then every downstream encoder
        refuses: `TextContent.model_dump_json()` raises
        `PydanticSerializationError`, `json.dumps(..., ensure_ascii=False)`
        raises `UnicodeEncodeError`, and over real stdio the failure surfaces as
        `ExceptionGroup: unhandled errors in a TaskGroup` -- the server dies and
        the next `tools/call` is never answered.

        HERE, NOT AT THE CUT SITES. #71 fixed the fold-label slicer for exactly
        this class (backing off one UTF-16 code unit at a time can terminate
        inside a pair) and there are ~21 other bounded-string sites, but none of
        that covers the PAGE-NATIVE case: the page simply contains one. One
        scrub at the single door every message comes through does, and it cannot
        be forgotten by a new cut site.

        U+FFFD RATHER THAN DELETION, deliberately. Dropping the code unit would
        shorten the string silently, which is the class #22 removed from this
        codebase; the replacement character makes the damage visible and keeps
        every offset the caller may already hold.

        The fast path is a plain `encode` that allocates nothing on success, so
        a clean listing pays one UTF-8 encode. A VALID astral pair round-trips
        byte-identical (checked), as does every non-Latin string.
        """
        if isinstance(obj, str):
            try:
                obj.encode("utf-8")
                return obj
            except UnicodeEncodeError:
                return obj.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
        if isinstance(obj, dict):
            return {ExtensionBridge._scrub_surrogates(k):
                    ExtensionBridge._scrub_surrogates(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [ExtensionBridge._scrub_surrogates(v) for v in obj]
        return obj

    # ---- connection handler ----------------------------------------------
    async def _handle(self, ws: ServerConnection) -> None:
        # Handshake, in this order:
        #   {"hello": <token>, "protocol": 1, "client": ..., "version": ...}
        #   -> {"welcome": true, "server_time": <t>, "protocol": 1, "version": ...}
        # Token is checked FIRST: an unauthenticated peer learns nothing about the
        # protocol version it failed to match.
        try:
            hello_raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
            hello = self._scrub_surrogates(json.loads(hello_raw))
            if not isinstance(hello, dict):
                raise ValueError("hello frame is not an object")
        except Exception as e:
            # Quietly drop incomplete/aborted handshakes — usually a transient
            # MV3 service-worker respawn racing the old socket.
            logger.debug(f"bridge handshake aborted: {e}")
            try: await ws.close(code=1002, reason="handshake")
            except Exception: pass
            return

        if hello.get("hello") != self.token:
            logger.warn("bridge handshake failed: bad token")
            try: await ws.close(code=1008, reason="bad token")
            except Exception: pass
            return

        # A hello with NO `protocol` field is a pre-versioning extension; report it
        # as client=0 rather than as a malformed frame, because that is exactly the
        # case this check exists for.
        client_protocol = hello.get("protocol", 0)
        client_version = str(hello.get("version") or "unknown")
        client_name = str(hello.get("client") or "unknown")
        if client_protocol != PROTOCOL_VERSION:
            reason = f"protocol mismatch (server={PROTOCOL_VERSION}, client={client_protocol})"
            logger.warn(
                f"bridge handshake rejected: {reason}. The extension (version "
                f"{client_version}) is out of step with mcp_server.py — reload it at "
                "chrome://extensions (Load unpacked / the reload arrow) from this repo."
            )
            try: await ws.close(code=4001, reason=reason)
            except Exception: pass
            return

        # ROLE BRANCH. Absent means extension (see ROLE_EXTENSION's comment):
        # that is the whole backward-compatibility story, and it is why the
        # shipped extension needs no reload for any of this.
        role = hello.get("role") or ROLE_EXTENSION
        if role == ROLE_CONTROLLER:
            await self._serve_controller(ws, client_name, client_version)
            return
        if role != ROLE_EXTENSION:
            reason = f"unknown role {role!r}"
            logger.warn(f"bridge handshake rejected: {reason}")
            try: await ws.close(code=CLOSE_BAD_ROLE, reason=reason)
            except Exception: pass
            return

        # Newer-authenticated-wins: if an old client is still tracked, evict it.
        # MV3 service workers get evicted and respawn often; the prior socket is
        # usually a zombie. Aborting in-flight requests is the right move — they
        # would have hung waiting for a worker that no longer exists.
        if self._client is not None:
            old = self._client
            self._client = None
            for rid, fut in list(self._pending.items()):
                if not fut.done():
                    fut.set_exception(ConnectionError("extension reconnected; request aborted"))
            self._pending.clear()
            try: await old.close(code=1000, reason="replaced by newer connection")
            except Exception: pass
            logger.info("replaced an older extension connection with the new one")

        # Send welcome only after we've claimed the slot.
        try:
            await ws.send(json.dumps({
                "welcome": True,
                "server_time": time.time(),
                "protocol": PROTOCOL_VERSION,
                "version": SERVER_VERSION,
            }))
        except Exception as e:
            logger.warn(f"bridge welcome failed: {e}")
            try: await ws.close(code=1011, reason="welcome failed")
            except Exception: pass
            return

        self._client = ws
        self.client_version = client_version
        self.client_name = client_name
        self._connected_event.set()
        # A controller's `connected` must mean "can I actually drive the
        # browser", not "is my socket to the hub open" -- mcp_server's _bridge()
        # gates every tool on it. So extension state is PUSHED rather than
        # polled, here and in the finally block below.
        await self._broadcast_bridge_state()
        # Version first in the line: when an op starts failing after a hand-reload
        # of the extension, this is the fact you want without re-running anything.
        logger.info(f"Chrome extension connected to bridge on port {self.port} "
                    f"(client={client_name} version={client_version} "
                    f"protocol={client_protocol}; server version={SERVER_VERSION})")
        # Keep the MV3 service worker alive with periodic app-level pings.
        # Chrome evicts idle SWs in ~30s; protocol PING frames don't count, but
        # a JS-level WS message exchange does.
        keepalive_task = asyncio.create_task(self._keepalive_loop())
        try:
            async for raw in ws:
                try:
                    msg = self._scrub_surrogates(json.loads(raw))
                except Exception as e:
                    logger.warn(f"bridge: malformed message: {e}")
                    continue
                await self._dispatch(msg)
        except ConnectionClosed:
            pass
        except Exception as e:
            logger.error(f"bridge: connection error: {e}")
        finally:
            keepalive_task.cancel()
            # Only clear global state if we're still the current client — a
            # newer connection may have taken over (newer-wins) and we must
            # not stomp on its reference.
            if self._client is ws:
                self._client = None
                self.client_version = None
                self.client_name = None
                self._connected_event.clear()
                # EVERY in-flight request dies with the extension, the hub's own
                # and every controller's alike. A controller whose request can
                # never be answered must be TOLD; leaving it to time out turns
                # one disconnect into N silent 30s stalls.
                await self._fail_routed("the Chrome extension disconnected")
                await self._broadcast_bridge_state()
            logger.info("Chrome extension disconnected from bridge")

    # ---- hub: controllers -------------------------------------------------
    async def _serve_controller(self, ws: ServerConnection, name: str, version: str) -> None:
        """Hold one CONTROLLER socket and forward its ops to the extension.

        No eviction. That is the entire point: newer-wins is right for the
        extension and is the bug for controllers, because the loser keeps a
        socket it believes is live and every tool it offers fails somewhere
        else.
        """
        self._controller_seq += 1
        key = f"c{self._controller_seq}"
        try:
            await ws.send(json.dumps({
                "welcome": True,
                "server_time": time.time(),
                "protocol": PROTOCOL_VERSION,
                "version": SERVER_VERSION,
                "role": ROLE_CONTROLLER,
                "client_key": key,
                # The one fact a controller cannot work out for itself.
                "extension_connected": self.connected,
            }))
        except Exception as e:
            logger.warn(f"bridge welcome to controller failed: {e}")
            try: await ws.close(code=1011, reason="welcome failed")
            except Exception: pass
            return

        self._controllers[key] = {"ws": ws, "name": name, "version": version,
                                  "since": time.time()}
        logger.info(f"controller {key} attached to the bridge hub "
                    f"(client={name} version={version}); "
                    f"{len(self._controllers)} controller(s) now attached")
        try:
            async for raw in ws:
                try:
                    msg = self._scrub_surrogates(json.loads(raw))
                except Exception as e:
                    logger.warn(f"bridge: malformed controller message: {e}")
                    continue
                await self._from_controller(key, msg)
        except ConnectionClosed:
            pass
        except Exception as e:
            logger.error(f"bridge: controller {key} connection error: {e}")
        finally:
            self._controllers.pop(key, None)
            # Drop its routes. A late answer from the extension then finds no
            # entry and is logged as unmatched, which is the existing path.
            for hid in [h for h, r in self._routed.items() if r[0] == key]:
                self._routed.pop(hid, None)
            # RULE 4: a disconnected client's tabs become UNOWNED. A dead
            # session must not leave tabs permanently locked, and nothing can
            # be corrupted by a client that no longer exists.
            for tid in [t for t, o in self._tab_owner.items() if o == key]:
                self._tab_owner.pop(tid, None)
            logger.info(f"controller {key} detached from the bridge hub")

    async def _send_to_controller(self, key: str, payload: dict) -> None:
        c = self._controllers.get(key)
        if not c:
            return
        try:
            await c["ws"].send(json.dumps(payload))
        except Exception as e:
            logger.debug(f"bridge: send to controller {key} failed: {e}")

    async def _broadcast_bridge_state(self) -> None:
        for key in list(self._controllers):
            await self._send_to_controller(key, {
                "event": "bridge_state", "extension_connected": self.connected})

    async def _fail_routed(self, why: str) -> None:
        for hid, route in list(self._routed.items()):
            self._routed.pop(hid, None)
            await self._send_to_controller(route[0], {
                "id": route[1], "ok": False, "error": why})

    async def _from_controller(self, key: str, msg: dict) -> None:
        cid = msg.get("id")
        if not cid:
            logger.warn(f"bridge: controller {key} sent a frame with no id")
            return
        # A controller that timed out locally says so, so the route does not
        # leak until it disconnects. Its own timeout is the only number here,
        # and it belongs to the caller rather than to us.
        if msg.get("cancel"):
            for hid, route in list(self._routed.items()):
                if route[0] == key and route[1] == cid:
                    self._routed.pop(hid, None)
            return
        op = msg.get("op")
        if not op:
            await self._send_to_controller(key, {
                "id": cid, "ok": False, "error": "frame carries no op"})
            return
        params = msg.get("params") or {}

        refusal = self._ownership_refusal(key, params)
        if refusal:
            await self._send_to_controller(key, {"id": cid, "ok": False, "error": refusal})
            return

        if not self.connected:
            # Answer rather than drop. A controller must never be left to time
            # out on a fact the hub already knows.
            await self._send_to_controller(key, {
                "id": cid, "ok": False,
                "error": "Chrome extension is not connected to the bridge."})
            return

        # OUR id toward the extension, never the controller's. Two controllers
        # cannot collide on an id they never send, and the reverse map is
        # needed anyway to know where the answer goes -- one map, both jobs.
        hid = uuid.uuid4().hex
        self._routed[hid] = (key, cid, op, params)
        try:
            await self._client.send(json.dumps({"id": hid, "op": op, "params": params}))
        except Exception as e:
            self._routed.pop(hid, None)
            await self._send_to_controller(key, {
                "id": cid, "ok": False, "error": f"bridge send failed: {e}"})

    # ---- hub: tab ownership ------------------------------------------------
    #
    # Multiplexing the socket is necessary and NOT sufficient. #39 records six
    # parallel agents corrupting each other's tab groups badly enough that an
    # eval was thrown away: every op takes a `tabId` and nothing checked who
    # created that tab, so one client could navigate or close another's tab
    # silently.
    #
    # The group stays ONE -- it is a user-facing object in their tab strip and N
    # groups is a worse experience -- and the isolation is per TAB, which is
    # also the only thing we can state from a declaration rather than a guess.
    @staticmethod
    def _tab_param(params: dict) -> Optional[int]:
        v = (params or {}).get("tabId")
        if v is None:
            return None
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    def _ownership_refusal(self, who: str, params: dict) -> Optional[str]:
        """The message, or None when the op may proceed.

        Refuses ONLY when another still-connected client positively created
        this tab. An UNOWNED tab stays usable by anyone -- the user's own tabs
        and any tab in the group from before land there, and refusing those
        would break every existing workflow to enforce a guess about who should
        own them.
        """
        tid = self._tab_param(params)
        if tid is None:
            return None
        owner = self._tab_owner.get(tid)
        if owner is None or owner == who:
            return None
        other = self._controllers.get(owner)
        label = f"{other['name']}" if other else "the terminal session"
        # NOT a permission refusal, and it must not read like one. A gate
        # refusal means "ask the user to allow this origin"; this means "that
        # tab belongs to someone else -- make your own".
        return (f"tab {tid} belongs to another ChromeBridge session ({label}); "
                f"this session may not act on it. This is NOT a site-permission "
                f"refusal. Call tabs_create_mcp to get a tab of your own, or "
                f"tabs_context_mcp to see which tabs are yours.")

    def _apply_ownership(self, who: str, op: str, params: dict, result: Any) -> Any:
        """Record what a tab op did, and annotate what tabs_context returns.

        Called on the hub's own calls AND on controller-routed answers, from
        one place each, because two spellings of "who owns this tab" is exactly
        the drift PRINCIPLES 17 is about.
        """
        try:
            if op == "tabs_create" and isinstance(result, dict):
                tid = result.get("tabId")
                if tid is not None:
                    self._tab_owner[int(tid)] = who
            elif op == "tabs_close":
                tid = self._tab_param(params)
                if tid is not None:
                    self._tab_owner.pop(tid, None)
            elif op == "tabs_context" and isinstance(result, dict):
                # RULE 5: never refused -- a client that cannot list anything
                # cannot even name the origin it needs permission for, and
                # CLAUDE.md keeps the tab ops ungated for exactly that. It is
                # ANNOTATED instead, and only where the annotation is true, so
                # a single-client listing is byte-identical to before.
                for t in (result.get("tabs") or []):
                    if not isinstance(t, dict):
                        continue
                    owner = self._tab_owner.get(t.get("id"))
                    if owner is not None and owner != who:
                        t["other_session"] = True
        except Exception as e:
            logger.debug(f"bridge: ownership bookkeeping skipped: {e}")
        return result

    async def _keepalive_loop(self) -> None:
        """Send a lightweight ping every 20s while the extension is connected.
        This keeps Chrome's MV3 service worker from being evicted for idleness."""
        try:
            while self.connected:
                await asyncio.sleep(20)
                if not self.connected:
                    return
                try:
                    await asyncio.wait_for(self.call("ping"), timeout=5.0)
                except Exception as e:
                    logger.debug(f"keepalive ping failed: {e}")
        except asyncio.CancelledError:
            pass

    async def _dispatch(self, msg: dict) -> None:
        # Either a response to one of our requests, or an unsolicited event.
        rid = msg.get("id")
        if rid and rid in self._routed:
            key, cid, op, params = self._routed.pop(rid)
            if msg.get("ok"):
                self._apply_ownership(key, op, params, msg.get("result"))
            await self._send_to_controller(key, {
                "id": cid, "ok": bool(msg.get("ok")),
                "result": msg.get("result"), "error": msg.get("error")})
            return
        if rid and rid in self._pending:
            fut = self._pending.pop(rid)
            if msg.get("ok"):
                fut.set_result(msg.get("result"))
            else:
                fut.set_exception(RuntimeError(msg.get("error", "extension error")))
            return
        # Unsolicited event from the extension.
        if msg.get("event"):
            # BROADCAST, and that is the honest answer rather than a tidy one.
            # Routing a steering note to ONE controller means guessing which
            # agent the user meant, and PRINCIPLES 7 takes a refusal over a
            # guess; a note that reaches nobody is strictly worse than one that
            # reaches both. #69's dedupe by note id already stops the same
            # controller delivering it twice. The residue -- two different
            # agents each see it once -- is addressed in the panel, which is
            # the only place that knows who is being spoken to.
            for key in list(self._controllers):
                await self._send_to_controller(key, msg)
            if self._on_event:
                try:
                    await self._on_event(msg)
                except Exception as e:
                    logger.error(f"bridge: event handler raised: {e}")
            return
        logger.warn(f"bridge: ignoring unmatched message {msg}")
