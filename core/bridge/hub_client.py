"""The CONTROLLER half of the bridge hub.

ONE CHROME HOLDS ONE EXTENSION HOLDING ONE SOCKET, and the extension's port
sweep stops at the first server that answers. So a second `mcp_server.py` that
binds its own port gets a healthy bridge nobody talks to (#17) -- which is why
the fix cannot be "run two servers". It is this: the second process does not
bind at all. It CONNECTS to the one that did, as a controller, and the hub
forwards its ops to the extension and routes the answers back.

WHY THIS CLASS EXISTS RATHER THAN A FLAG ON ExtensionBridge
-----------------------------------------------------------
`mcp_server.py` touches a bridge through a small surface -- `call`, `connected`,
`wait_until_connected`, `set_event_handler`, `stop`, `port`, `last_call_ms`,
`total_bridge_ms`, `timeouts`, `is_hub` -- and 45 of its ~50 uses are `call`.
Presenting the same surface from a separate class keeps every tool in that file
ignorant of which half it is talking to, and keeps the hub's own code free of
"am I a controller?" branches. `attach_bridge()` is the only thing that knows.

WHAT `connected` MEANS HERE, AND WHY IT IS NOT "MY SOCKET IS OPEN"
------------------------------------------------------------------
`mcp_server._bridge()` gates every tool on `connected`, so for a controller it
has to mean "can I actually drive the browser". A controller cannot see the
extension, so the hub PUSHES that fact: in the welcome frame, and again on
every change, as a `bridge_state` event. Reporting socket liveness instead
would make every tool fail deep inside an op rather than at the gate -- the
silent-starvation shape this whole design is built to avoid.
"""

import asyncio
import json
import time
import uuid
from typing import Any, Awaitable, Callable, Optional

from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed

from core.bridge.server import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_REQUEST_TIMEOUT_SEC,
    PROTOCOL_VERSION,
    ROLE_CONTROLLER,
    SERVER_VERSION,
)
from core.utils.logger import Logger

logger = Logger()

# How long to wait for a hub's welcome before deciding this port is not a hub.
# NOT a tuning knob and not a guess about the network: both ends are on
# 127.0.0.1 and the hub answers from memory, so this only has to exceed process
# scheduling. It exists so attach_bridge() cannot hang forever on a port held
# by something that accepted a TCP connection and then said nothing.
HANDSHAKE_TIMEOUT_SEC = 5.0


class HubAttachRefused(Exception):
    """This port did not turn out to be a ChromeBridge hub we may join.

    Carries the reason so attach_bridge() can tell "that is somebody else's
    server, walk on" from "that is our hub and it rejected us", which need
    opposite responses.
    """


class HubClient:
    """Issues ops to an ExtensionBridge running in another process.

    Mirrors the slice of ExtensionBridge that mcp_server.py uses. Anything this
    does not implement is something no tool calls; `getattr` defaults are not
    relied on anywhere, because a surface that silently degrades is the
    half-contract class this codebase has deleted five times.
    """

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                 token: Optional[str] = None,
                 request_timeout: float = DEFAULT_REQUEST_TIMEOUT_SEC,
                 client_name: str = "chromebridge-controller"):
        if not token or not str(token).strip():
            # Same refusal as ExtensionBridge, for the same reason (#17): an
            # empty token here would fail the handshake and look like "the hub
            # is not running", sending the reader to debug the wrong process.
            raise ValueError(
                "HubClient requires the same BRIDGE_TOKEN the hub was started with."
            )
        self.host = host
        self.port = port
        self.token = str(token).strip()
        self.request_timeout = request_timeout
        self.client_name = client_name

        self._ws = None
        self._reader: Optional[asyncio.Task] = None
        self._pending: dict[str, asyncio.Future] = {}
        self._on_event: Optional[Callable[[dict], Awaitable[None]]] = None
        # Pushed by the hub. Starts False so a controller that somehow never
        # hears cannot report a browser it does not have.
        self._extension_connected = False
        self._connected_event = asyncio.Event()
        self.client_key: Optional[str] = None
        self.hub_version: Optional[str] = None

        self.timeouts: list = []
        self.last_call_ms: float = 0.0
        self.total_bridge_ms: float = 0.0

    # ---- lifecycle --------------------------------------------------------
    @property
    def is_hub(self) -> bool:
        """False: we borrow someone else's extension.

        Read by shutdown. A controller must NOT detach the debugger on exit --
        the hub and every other controller may still be mid-task, and pulling
        the debugger out from under them is a silent cross-session failure of
        exactly the kind this design exists to prevent.
        """
        return False

    async def connect(self) -> None:
        """Attach to a hub on self.port, or raise HubAttachRefused."""
        url = f"ws://{self.host}:{self.port}"
        try:
            ws = await asyncio.wait_for(ws_connect(url, max_size=64 * 1024 * 1024),
                                        timeout=HANDSHAKE_TIMEOUT_SEC)
        except Exception as e:
            raise HubAttachRefused(f"no listener answering at {url}: {e}") from e
        try:
            await ws.send(json.dumps({
                "hello": self.token,
                "protocol": PROTOCOL_VERSION,
                "role": ROLE_CONTROLLER,
                "client": self.client_name,
                "version": SERVER_VERSION,
            }))
            raw = await asyncio.wait_for(ws.recv(), timeout=HANDSHAKE_TIMEOUT_SEC)
            msg = json.loads(raw)
            if not isinstance(msg, dict) or not msg.get("welcome"):
                raise HubAttachRefused(f"{url} answered but did not welcome us")
        except HubAttachRefused:
            try: await ws.close()
            except Exception: pass
            raise
        except Exception as e:
            # A ChromeBridge hub that REFUSES us closes with a code whose
            # meaning is already documented (1008 bad token, 4001 protocol,
            # 4003 unknown role). Anything else is not our hub.
            try: await ws.close()
            except Exception: pass
            raise HubAttachRefused(f"{url} did not complete a hub handshake: {e}") from e

        self._ws = ws
        self.client_key = msg.get("client_key")
        self.hub_version = msg.get("version")
        self._set_extension_connected(bool(msg.get("extension_connected")))
        self._reader = asyncio.create_task(self._read_loop())
        logger.info(f"attached to the ChromeBridge hub at {url} as controller "
                    f"{self.client_key} (hub version {self.hub_version}; "
                    f"extension {'connected' if self._extension_connected else 'NOT connected'})")

    async def stop(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
            self._reader = None
        if self._ws is not None:
            try: await self._ws.close()
            except Exception: pass
            self._ws = None
        self._fail_pending("controller stopped")

    @property
    def connected(self) -> bool:
        """Both halves, because either one alone is a lie to the caller."""
        if self._ws is None or not self._extension_connected:
            return False
        try:
            state = getattr(self._ws, "state", None)
            if state is not None:
                return getattr(state, "name", str(state)).upper() == "OPEN"
            return True
        except Exception:
            return True

    async def wait_until_connected(self, timeout: float = 60.0) -> None:
        await asyncio.wait_for(self._connected_event.wait(), timeout=timeout)

    def set_event_handler(self, handler: Callable[[dict], Awaitable[None]]) -> None:
        self._on_event = handler

    # ---- request / response ----------------------------------------------
    async def call(self, op: str, *, request_timeout: Optional[float] = None,
                   **params: Any) -> Any:
        if self._ws is None:
            raise ConnectionError(
                "not attached to a ChromeBridge hub (the hub process may have exited)."
            )
        if not self._extension_connected:
            raise ConnectionError("Chrome extension is not connected to the bridge.")
        timeout = request_timeout if request_timeout is not None else self.request_timeout
        cid = uuid.uuid4().hex
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending[cid] = fut
        t0 = time.monotonic()
        await self._ws.send(json.dumps({"id": cid, "op": op, "params": params}))
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            self._pending.pop(cid, None)
            # TELL THE HUB. Without this the hub holds the route until we
            # disconnect, and a long-lived controller that times out often
            # leaks one entry per timeout. The number is the caller's own
            # timeout, not one chosen here.
            try:
                await self._ws.send(json.dumps({"id": cid, "cancel": True}))
            except Exception:
                pass
            self.timeouts.append({"op": op, "after_s": round(timeout, 1), "ts": time.time()})
            del self.timeouts[:-10]
            raise TimeoutError(
                f"the ChromeBridge hub did not answer {op} within {timeout:.0f}s. "
                "IMPORTANT: the extension may still be executing this op — for a "
                "mutating op (fill_form, click, computer) do NOT simply retry; "
                "re-observe FIRST with get_url or sw_info to see what landed."
            )
        finally:
            self.last_call_ms = (time.monotonic() - t0) * 1000.0
            self.total_bridge_ms += self.last_call_ms

    # ---- plumbing ---------------------------------------------------------
    def _set_extension_connected(self, value: bool) -> None:
        self._extension_connected = value
        if value:
            self._connected_event.set()
        else:
            self._connected_event.clear()

    def _fail_pending(self, why: str) -> None:
        for cid, fut in list(self._pending.items()):
            self._pending.pop(cid, None)
            if not fut.done():
                fut.set_exception(ConnectionError(why))

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    msg = json.loads(raw)
                except Exception as e:
                    logger.warn(f"hub client: malformed frame: {e}")
                    continue
                await self._dispatch(msg)
        except (ConnectionClosed, asyncio.CancelledError):
            pass
        except Exception as e:
            logger.error(f"hub client: read loop error: {e}")
        finally:
            # THE HUB WENT AWAY. Say so once, loudly, and fail everything
            # in flight rather than letting each call discover it by timing
            # out 30s later.
            self._ws = None
            self._set_extension_connected(False)
            self._fail_pending(
                "the ChromeBridge hub process went away (the session that owned "
                "the browser exited). Start a new session to take the bridge over."
            )
            logger.warn("detached from the ChromeBridge hub")

    async def _dispatch(self, msg: dict) -> None:
        rid = msg.get("id")
        if rid and rid in self._pending:
            fut = self._pending.pop(rid)
            if fut.done():
                return
            if msg.get("ok"):
                fut.set_result(msg.get("result"))
            else:
                fut.set_exception(RuntimeError(msg.get("error", "hub error")))
            return
        ev = msg.get("event")
        if ev == "bridge_state":
            self._set_extension_connected(bool(msg.get("extension_connected")))
            return
        if ev:
            if self._on_event:
                try:
                    await self._on_event(msg)
                except Exception as e:
                    logger.error(f"hub client: event handler raised: {e}")
            return
        logger.warn(f"hub client: ignoring unmatched message {msg}")
